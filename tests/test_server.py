"""The MCP server: discovery, both tools, and a clean stdio stream."""

import json
import subprocess
import sys
import time

import httpx2
import pytest
from mcp import Client

import config
import notes_search
from agent import server_parameters
from conftest import raw_file, text_of


# --- Discovery --------------------------------------------------------------


async def test_both_tools_are_discoverable_with_correct_schemas(client):
    tools = {tool.name: tool for tool in (await client.list_tools()).tools}
    assert set(tools) == {"search_notes", "read_github_file"}

    notes = tools["search_notes"].input_schema
    assert notes["required"] == ["query"]
    assert notes["properties"]["limit"]["default"] == 5
    assert (notes["properties"]["limit"]["minimum"], notes["properties"]["limit"]["maximum"]) == (1, 10)

    github = tools["read_github_file"].input_schema
    assert github["required"] == ["repository"]
    assert github["properties"]["path"]["default"] == "README.md"

    for tool in tools.values():
        assert tool.description and tool.output_schema
        assert tool.annotations.read_only_hint is True


# --- search_notes -----------------------------------------------------------


async def test_search_returns_the_matching_section(client):
    result = await client.call_tool("search_notes", {"query": "What is my RAG chunk size?"})
    top = result.structured_content["matches"][0]
    assert (top["filename"], top["heading"]) == ("rag.md", "Chunking settings")
    assert "400 tokens" in top["snippet"]
    assert "400 tokens" in text_of(result)  # what the model reads


@pytest.mark.parametrize("query", ["PATIENCE", "patience", "Patience epochs"])
async def test_search_ignores_case_and_reads_contents_not_filenames(client, query):
    result = await client.call_tool("search_notes", {"query": query})
    assert result.structured_content["matches"][0]["filename"] == "machine-learning.md"


async def test_search_without_a_match_is_empty_and_not_an_error(client):
    result = await client.call_tool("search_notes", {"query": "kubernetes"})
    assert not result.is_error
    assert result.structured_content["matches"] == []


async def test_search_respects_the_limit(client):
    result = await client.call_tool("search_notes", {"query": "model", "limit": 2})
    assert len(result.structured_content["matches"]) == 2
    assert result.structured_content["total_matches"] > 2


async def test_missing_notes_folder_is_a_clear_error(client, monkeypatch, tmp_path):
    monkeypatch.setenv("MCP_NOTES_DIR", str(tmp_path / "missing"))
    result = await client.call_tool("search_notes", {"query": "rag"})
    assert result.is_error
    assert "does not exist" in text_of(result)
    assert str(tmp_path) not in text_of(result)  # local paths stay in the server log


def test_empty_notes_folder_returns_no_matches(tmp_path):
    assert notes_search.search_notes("rag", 5, tmp_path).matches == []


def test_long_sections_are_cut_around_the_match(tmp_path):
    (tmp_path / "long.md").write_text("# Long\n" + "filler " * 500 + "needle " + "filler " * 500)
    match = notes_search.search_notes("needle", 5, tmp_path).matches[0]
    assert "needle" in match.snippet
    assert len(match.snippet) <= notes_search.SNIPPET_CHARS + 2


def test_matching_every_term_beats_repeating_one(tmp_path):
    (tmp_path / "a.md").write_text("# A\nbudget budget budget budget budget")
    (tmp_path / "b.md").write_text("# B\nbudget for the garden")
    result = notes_search.search_notes("garden budget", 5, tmp_path)
    assert [m.filename for m in result.matches] == ["b.md", "a.md"]


def test_comments_in_code_blocks_are_not_headings(tmp_path):
    (tmp_path / "code.md").write_text("# Title\n```python\n# setup\nimport zebra\n```\n")
    assert notes_search.search_notes("zebra", 5, tmp_path).matches[0].heading == "Title"


# --- read_github_file -------------------------------------------------------


async def test_reads_a_file_and_defaults_to_the_readme(client, github):
    requests = github(lambda request: raw_file("# Hello ✓"))
    result = await client.call_tool("read_github_file", {"repository": "octo/demo"})
    assert result.structured_content["content"] == "# Hello ✓"
    assert result.structured_content["url"] == "https://github.com/octo/demo/blob/HEAD/README.md"
    assert result.structured_content["truncated"] is False
    assert str(requests[0].url) == "https://api.github.com/repos/octo/demo/contents/README.md"


async def test_missing_file_and_missing_repository_are_told_apart(client, github):
    github(lambda r: httpx2.Response(404 if "/contents/" in r.url.path else 200, json={}))
    result = await client.call_tool("read_github_file", {"repository": "octo/demo", "path": "x.md"})
    assert result.is_error and "file 'x.md' does not exist" in text_of(result)

    github(lambda r: httpx2.Response(404, json={}))
    result = await client.call_tool("read_github_file", {"repository": "octo/none"})
    assert result.is_error and "octo/none does not exist or is not public" in text_of(result)


@pytest.mark.parametrize(
    "response",
    [
        lambda: httpx2.Response(
            403,
            headers={"x-ratelimit-remaining": "0", "x-ratelimit-reset": str(int(time.time()) + 590)},
        ),
        lambda: httpx2.Response(429, headers={"retry-after": "600"}),
    ],
)
async def test_rate_limit_says_when_to_retry(client, github, response):
    github(lambda r: response())
    result = await client.call_tool("read_github_file", {"repository": "octo/demo"})
    assert result.is_error
    assert "rate limit" in text_of(result) and "10 minute" in text_of(result)


def _raise(exc):
    def handler(request):
        raise exc

    return handler


@pytest.mark.parametrize(
    ("handler", "expected"),
    [
        (_raise(httpx2.ConnectTimeout("slow")), "did not respond in time"),
        (_raise(httpx2.ConnectError("getaddrinfo failed")), "network error"),
        (lambda r: httpx2.Response(503), "HTTP 503"),
        (lambda r: httpx2.Response(403, json={}), "HTTP 403"),
        (lambda r: httpx2.Response(200, json=[{"name": "a.py"}]), "folder"),
        (lambda r: raw_file(b"\x89PNG\r\n\x1a\n\x00\x00"), "not a UTF-8 text file"),
        (lambda r: raw_file("text with \x00 inside"), "not a UTF-8 text file"),
    ],
)
async def test_github_failures_are_readable_and_the_server_survives(client, github, handler, expected):
    github(handler)
    result = await client.call_tool("read_github_file", {"repository": "octo/demo"})
    assert result.is_error and expected in text_of(result)
    assert not (await client.call_tool("search_notes", {"query": "rag"})).is_error


# --- stdio ------------------------------------------------------------------


@pytest.mark.parametrize("mode", ["auto", "legacy"])
async def test_works_over_real_stdio_in_both_protocol_eras(mode):
    async with Client(server_parameters(), mode=mode) as stdio_client:
        names = {tool.name for tool in (await stdio_client.list_tools()).tools}
        result = await stdio_client.call_tool("search_notes", {"query": "chunk overlap"})
    assert names == {"search_notes", "read_github_file"}
    assert "60 tokens" in text_of(result)


def test_stdout_carries_only_protocol_messages():
    """Speak raw JSON-RPC, trigger an error log, and check every byte of stdout."""
    messages = [
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-11-25",
                "capabilities": {},
                "clientInfo": {"name": "raw-test", "version": "1"},
            },
        },
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {"name": "search_notes", "arguments": {"query": " "}},
        },
    ]
    process = subprocess.Popen(
        [sys.executable, str(config.SERVER_SCRIPT)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
    )
    try:
        for message in messages:
            process.stdin.write(json.dumps(message) + "\n")
        process.stdin.flush()
        replies = [json.loads(process.stdout.readline()) for _ in range(2)]
        rest, logs = process.communicate(timeout=20)  # closing stdin stops the server
    finally:
        process.kill()
    assert [reply["id"] for reply in replies] == [1, 2]
    assert replies[1]["result"]["isError"] is True
    assert rest == ""
    assert "search_notes" in logs  # logging works, and goes to stderr
    assert process.returncode == 0


# --- Real GitHub (pytest -m live) -------------------------------------------


@pytest.mark.live
@pytest.mark.parametrize(
    ("arguments", "is_error", "expected"),
    [
        ({"repository": "rasbt/LLMs-from-scratch"}, False, "Build a Large Language Model"),
        ({"repository": "rasbt/LLMs-from-scratch", "path": "no/such/file.md"}, True, "does not exist in"),
        ({"repository": "rasbt/this-repo-does-not-exist-000"}, True, "is not public"),
        ({"repository": "rasbt/LLMs-from-scratch", "path": "ch02"}, True, "folder"),
        ({"repository": "jlowin/fastmcp"}, False, "FastMCP"),  # renamed, so GitHub redirects
    ],
)
async def test_real_github(client, arguments, is_error, expected):
    result = await client.call_tool("read_github_file", arguments)
    assert result.is_error is is_error
    assert expected in text_of(result)
