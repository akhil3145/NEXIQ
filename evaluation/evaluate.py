"""Run the 15 questions through the real agent and score the results.

    python evaluation/evaluate.py                      run (needs GEMINI_API_KEY and internet)
    python evaluation/evaluate.py --resume FILE        run only what failed for technical reasons
    python evaluation/evaluate.py --report FILE        recalculate after a manual review

Two scores, each out of 15:
  1. Tool selection: the set of tools called equals the expected set.
  2. Final answer:   every pattern in `answer_must_match` is found. This is only a first
     pass. Read each answer against `criteria` and set `manual_verdict` to true or false
     in the results file; a manual verdict overrides the automatic one.

A question that could not be run counts as wrong in both scores.
"""

import argparse
import asyncio
import json
import re
import subprocess
import sys
import time
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import config  # noqa: E402
from agent import AgentError, open_agent  # noqa: E402
from llm import LLMError  # noqa: E402

TASKS_FILE = ROOT / "evaluation" / "tasks.jsonl"
RESULTS_DIR = ROOT / "evaluation" / "results"


def load_tasks() -> list[dict]:
    lines = TASKS_FILE.read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def score(task: dict, tools_used: list[str], answer: str) -> dict:
    return {
        "tools_correct": set(tools_used) == set(task["expected_tools"]),
        "answer_auto": all(re.search(p, answer, re.IGNORECASE) for p in task["answer_must_match"]),
    }


def answer_correct(row: dict) -> bool:
    if row["error"]:
        return False
    return row["answer_auto"] if row["manual_verdict"] is None else row["manual_verdict"]


def summarize(rows: list[dict]) -> dict:
    return {
        "questions": len(rows),
        "tool_selection_correct": sum(r["tools_correct"] for r in rows),
        "answers_correct_automatic": sum(r["answer_auto"] for r in rows),
        "answers_correct_final": sum(answer_correct(r) for r in rows),
        "manually_reviewed": sum(r["manual_verdict"] is not None for r in rows),
        "technical_errors": sum(bool(r["error"]) for r in rows),
    }


async def run_task(new_agent, task: dict) -> dict:
    row = {**task, "tool_calls": [], "rounds": None, "seconds": None, "answer": "", "error": None}
    started = time.perf_counter()
    try:
        result = await new_agent().ask(task["question"])  # a fresh conversation every time
    except (AgentError, LLMError) as exc:
        row["error"] = str(exc)
        return {**row, "tools_correct": False, "answer_auto": False, "manual_verdict": None}
    row["answer"], row["rounds"] = result.answer, result.rounds
    row["seconds"] = round(time.perf_counter() - started, 1)
    row["tool_calls"] = [
        {"name": e.name, "arguments": e.arguments, "is_error": e.is_error, "output_start": e.output[:300]}
        for e in result.executions
    ]
    row |= score(task, [e.name for e in result.executions], result.answer)
    return {**row, "manual_verdict": None}


def git_commit() -> str | None:
    done = subprocess.run(
        ["git", "describe", "--always", "--dirty"], cwd=ROOT, capture_output=True, text=True
    )
    return done.stdout.strip() or None


def save(path: Path, report: dict) -> None:
    report["summary"] = summarize(report["results"])
    path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


async def run(resume: Path | None, parallel: int) -> Path:
    settings = config.load_agent_settings()
    started = datetime.now(UTC)
    earlier, first_run = {}, {}
    if resume:
        first_run = json.loads(resume.read_text(encoding="utf-8"))
        earlier = {row["id"]: row for row in first_run["results"] if not row["error"]}
    path = resume or RESULTS_DIR / f"{started:%Y-%m-%d_%H%M%S}.json"
    report = {
        "started_at": first_run.get("started_at", started.isoformat(timespec="seconds")),
        "resumed_at": first_run.get("resumed_at", []) + [started.isoformat(timespec="seconds")] * bool(resume),
        "model": settings.model,
        "max_rounds": settings.max_rounds,
        "commit": git_commit(),
        "versions": {name: version(name) for name in ("mcp", "google-genai", "httpx2")},
        "summary": {},
        "results": [],
    }
    tasks = load_tasks()
    done = dict(earlier)
    slots = asyncio.Semaphore(parallel)

    async def run_one(task: dict) -> None:
        async with slots:
            done[task["id"]] = row = await run_task(new_agent, task)
        # Saved after every answer, so an interrupted run keeps what it has.
        report["results"] = [done[t["id"]] for t in tasks if t["id"] in done]
        save(path, report)
        print_row(len(done), len(tasks), row)

    async with open_agent(settings) as (new_agent, _, _):
        await asyncio.gather(*(run_one(task) for task in tasks if task["id"] not in earlier))
    return path


def print_row(number: int, total: int, row: dict) -> None:
    mark = {True: "ok", False: "WRONG"}
    used = ", ".join(call["name"] for call in row["tool_calls"]) or "none"
    print(f"{number:>2}/{total} {row['id']:<12} tools {mark[row['tools_correct']]:<6}"
          f"answer {mark[answer_correct(row)]:<6} used: {used}" + (f"  ERROR: {row['error']}" if row["error"] else ""), flush=True)


def print_summary(path: Path) -> None:
    report = json.loads(path.read_text(encoding="utf-8"))
    save(path, report)
    s = report["summary"]
    total = s["questions"]
    print(f"\nModel:            {report['model']}")
    print(f"Tool selection:   {s['tool_selection_correct']}/{total}")
    print(f"Final answers:    {s['answers_correct_final']}/{total} "
          f"(automatic check alone: {s['answers_correct_automatic']}/{total})")
    print(f"Manual review:    {s['manually_reviewed']}/{total} answers reviewed")
    if s["technical_errors"]:
        print(f"Technical errors: {s['technical_errors']} (rerun them with --resume)")
    print(f"Saved:            {path}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--resume", type=Path, metavar="FILE")
    mode.add_argument("--report", type=Path, metavar="FILE")
    parser.add_argument("--parallel", type=int, choices=range(1, 6), default=3, help="questions at once (default 3)")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    try:
        path = args.report or asyncio.run(run(args.resume, args.parallel))
    except config.ConfigError as exc:
        print(f"Setup needed: {exc}", file=sys.stderr)
        return 2
    print_summary(path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
