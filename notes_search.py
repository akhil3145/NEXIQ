"""Keyword search over a folder of Markdown notes, ranked with BM25.

Each note is split at its headings, so a match points to one section instead of
a whole file. To support another format, change `load_sections()` only.
"""

import logging
import math
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from mcp.server.mcpserver.exceptions import ToolError
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)

MAX_NOTE_BYTES = 1_000_000
SNIPPET_CHARS = 600

# BM25 constants: K1 limits how much repeating a word helps, B corrects for length.
K1, B = 1.5, 0.75

STOP_WORDS = frozenset(
    """a about all an and any are as at be been but by can could did do does explain find for from
    get give had has have how i if in into is it its just me my no not of on or our please say says
    search should show so some tell than that the their them then there these they this to us was we
    were what when where which who why will with would write written wrote you your
    note notes""".split()
)

_WORD = re.compile(r"[a-z0-9]+")
_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*$")


class NoteMatch(BaseModel):
    filename: str
    heading: str
    snippet: str
    matched_terms: list[str] = Field(description="Query terms found in this section.")
    score: float = Field(description="Relevance. Only comparable within one search.")


class NotesSearchResult(BaseModel):
    query: str
    total_matches: int = Field(description="Matching sections before the limit was applied.")
    matches: list[NoteMatch]


@dataclass(frozen=True)
class Section:
    filename: str
    note_title: str
    heading: str
    body: str


def _normalize(word: str) -> str:
    """Treat simple plurals as the same word: 'embeddings' and 'embedding'."""
    return word[:-1] if len(word) > 3 and word.endswith("s") and not word.endswith("ss") else word


def _terms(text: str) -> list[str]:
    return [_normalize(w) for w in _WORD.findall(text.lower()) if w not in STOP_WORDS]


def _split_note(filename: str, text: str) -> list[Section]:
    title = heading = filename
    body: list[str] = []
    sections: list[Section] = []
    in_code = False

    def flush() -> None:
        content = "\n".join(body).strip()
        if content:
            sections.append(Section(filename, title, heading, content))
        body.clear()

    for line in text.splitlines():
        if line.lstrip().startswith("```"):
            in_code = not in_code
        match = None if in_code else _HEADING.match(line)  # '# x' in code is a comment
        if match:
            flush()
            heading = match.group(2)
            if len(match.group(1)) == 1:
                title = heading
        else:
            body.append(line)
    flush()
    return sections


def load_sections(notes_dir: Path) -> list[Section]:
    if not notes_dir.is_dir():
        logger.error("Notes directory not found: %s", notes_dir)
        raise ToolError("The notes directory does not exist on the server.")

    root = notes_dir.resolve()
    sections: list[Section] = []
    for path in sorted(root.rglob("*.md")):
        try:
            # A symlink inside notes/ must not expose files outside it.
            if not path.resolve().is_relative_to(root) or not path.is_file():
                logger.warning("Skipped a note outside the notes folder: %s", path.name)
                continue
            if path.stat().st_size > MAX_NOTE_BYTES:
                logger.warning("Skipped oversized note: %s", path.name)
                continue
            text = path.read_text(encoding="utf-8-sig", errors="replace")
        except OSError as exc:
            logger.warning("Skipped unreadable note %s: %s", path.name, exc)
            continue
        sections += _split_note(path.relative_to(root).as_posix(), text)
    return sections


def _snippet(body: str, wanted: set[str]) -> str:
    if len(body) <= SNIPPET_CHARS:
        return body
    hits = (m.start() for m in _WORD.finditer(body.lower()) if _normalize(m.group()) in wanted)
    start = max(0, next(hits, 0) - 120)
    if start:
        start = body.find(" ", start) + 1
    end = start + SNIPPET_CHARS
    return ("…" if start else "") + body[start:end].strip() + ("…" if end < len(body) else "")


def search_notes(query: str, limit: int, notes_dir: Path) -> NotesSearchResult:
    query = query.strip()
    if not query:
        raise ToolError("The query is empty. Provide one or more keywords.")
    wanted = set(_terms(query))
    if not wanted:
        raise ToolError("The query has no searchable keywords. Use specific terms, e.g. 'chunking'.")

    sections = load_sections(notes_dir)
    # A heading counts twice: a word there says more about the section than one in the body.
    counts = [
        Counter(_terms(f"{s.note_title} {s.heading} {s.heading} {s.body}")) for s in sections
    ]
    lengths = [sum(c.values()) for c in counts]
    average_length = sum(lengths) / len(lengths) if lengths else 1.0
    idf = {}
    for term in wanted:
        containing = sum(term in c for c in counts)
        idf[term] = math.log(1 + (len(sections) - containing + 0.5) / (containing + 0.5))

    matches = []
    for section, count, length in zip(sections, counts, lengths, strict=True):
        found = sorted(t for t in wanted if t in count)
        if not found:
            continue
        norm = K1 * (1 - B + B * length / average_length)
        bm25 = sum(idf[t] * count[t] * (K1 + 1) / (count[t] + norm) for t in found)
        matches.append(
            NoteMatch(
                filename=section.filename,
                heading=section.heading,
                snippet=_snippet(section.body, wanted),
                matched_terms=found,
                # Scale by coverage so matching every query term beats repeating one.
                score=round(bm25 * len(found) / len(wanted), 3),
            )
        )

    matches.sort(key=lambda m: (-m.score, m.filename, m.heading))
    return NotesSearchResult(query=query, total_matches=len(matches), matches=matches[:limit])
