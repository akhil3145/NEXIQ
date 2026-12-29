"""Each security claim in the README has a test here that tries to break it."""

import asyncio
import subprocess
import sys

import httpx2
import pytest
from mcp import Client

import config
import github_reader
import notes_search
from agent import _clean, server_parameters
from conftest import raw_file, text_of


async def read(client, repository="octo/demo", path="README.md"):
    return await client.call_tool("read_github_file", {"repository": repository, "path": path})


# --- No arbitrary URLs or hosts ---------------------------------------------


@pytest.mark.parametrize(
    "repository",
    [
        "",
        "   ",
        "octo",
        "octo/",
        "/demo",
        "octo/demo/extra",
        "octo/..",
        "../demo",
        "octo/demo\nx",
        "octo/demo?x=1",
        "octo/demo#x",
        "octo/de%2fmo",
        "octo/démo",
        "-octo/demo",
        "https://github.com/octo/demo",
        "http://localhost:8000/x",
        "127.0.0.1/admin",
        "169.254.169.254/latest",
        "user@evil.com/demo",
        "evil.com:80/demo",
        "[::1]/demo",
        "octo\\demo",
        "a" * 40 + "/demo",
    ],
)
async def test_bad_repository_is_rejected_before_any_request(client, github, repository):
    requests = github(lambda r: raw_file("should never be fetched"))
    assert (await read(client, repository)).is_error
    assert requests == []


@pytest.mark.parametrize(
    "path",
    [
        "",
        "  ",
        "..",
        "../README.md",
        "docs/../../../user",
        "docs/./x",
        "/etc/passwd",
        "docs//x",
        "docs/",
        "..\\..\\windows\\win.ini",
        "C:\\Windows\\win.ini",
        "http://localhost/x",
        "//evil.com/x",
        "a\nb",
        "a\x00b",
        "a" * 501,
    ],
)
async def test_bad_path_is_rejected_before_any_request(client, github, path):
    requests = github(lambda r: raw_file("should never be fetched"))
    assert (await read(client, path=path)).is_error
    assert requests == []


@pytest.mark.parametrize(
    "path", ["a?ref=x#y", "%2e%2e/%2e%2e/user", "C#/a b.md", "@evil.com", "a;b&c=d", "ü.md"]
)
async def test_odd_but_legal_paths_cannot_change_the_url(client, github, path):
    requests = github(lambda r: raw_file("ok"))
    assert not (await read(client, path=path)).is_error
    url = requests[0].url
    assert (url.scheme, url.host, url.query) == ("https", "api.github.com", b"")
    assert url.path == f"/repos/octo/demo/contents/{path}"  # decoded once: same text, no escape
    assert url.raw_path.startswith(b"/repos/octo/demo/contents/")


@pytest.mark.parametrize(
    "location",
    [
        "http://localhost/admin",
        "https://127.0.0.1/",
        "https://169.254.169.254/latest/meta-data",
        "https://10.0.0.5/",
        "https://evil.example/x",
        "https://api.github.com@evil.example/x",
        "https://api.github.com.evil.example/x",
        "http://api.github.com/x",
        "https://api.github.com:8443/x",
        "//evil.example/x",
        "file:///etc/passwd",
    ],
)
async def test_redirects_off_the_github_api_are_refused(client, github, location):
    requests = github(lambda r: httpx2.Response(302, headers={"location": location}))
    result = await read(client)
    assert result.is_error and "unexpected address" in text_of(result)
    assert len(requests) == 1


async def test_redirect_inside_the_github_api_is_followed(client, github):
    new = "https://api.github.com/repositories/1/contents/README.md"
    requests = github(
        lambda r: raw_file("moved")
        if r.url.path.startswith("/repositories/")
        else httpx2.Response(301, headers={"location": new})
    )
    assert (await read(client)).structured_content["content"] == "moved"
    assert len(requests) == 2


async def test_redirect_loop_stops(client, github):
    requests = github(lambda r: httpx2.Response(302, headers={"location": str(r.url)}))
    result = await read(client)
    assert result.is_error and "too many times" in text_of(result)
    assert len(requests) == github_reader.MAX_REDIRECTS + 1


# --- Resource limits --------------------------------------------------------


async def test_oversized_file_is_cut_and_the_download_stops(client, github):
    sent = 0

    async def endless():
        nonlocal sent
        while True:
            sent += 1000
            yield b"x" * 1000

    github(lambda r: raw_file(endless()))
    result = await read(client)
    assert result.structured_content["truncated"] is True
    assert len(result.structured_content["content"]) == github_reader.MAX_FILE_BYTES
    assert sent < github_reader.MAX_FILE_BYTES * 2


async def test_cut_in_the_middle_of_a_character_is_handled(client, github):
    github(lambda r: raw_file("x" + "é" * github_reader.MAX_FILE_BYTES))
    result = await read(client)
    assert not result.is_error
    assert set(result.structured_content["content"]) == {"x", "é"}


async def test_slow_drip_hits_the_total_timeout(client, github, monkeypatch):
    monkeypatch.setattr(github_reader, "TOTAL_TIMEOUT_SECONDS", 0.2)

    async def drip():
        while True:
            await asyncio.sleep(0.05)
            yield b"x"

    github(lambda r: raw_file(drip()))
    result = await read(client)
    assert result.is_error and "did not respond in time" in text_of(result)


def test_requests_ask_for_no_compression():
    assert github_reader.HEADERS["Accept-Encoding"] == "identity"


# --- Tool arguments ---------------------------------------------------------


@pytest.mark.parametrize(
    ("tool", "arguments"),
    [
        ("search_notes", {}),
        ("search_notes", {"query": ""}),
        ("search_notes", {"query": "   "}),
        ("search_notes", {"query": "what is the"}),
        ("search_notes", {"query": "!!! ???"}),
        ("search_notes", {"query": None}),
        ("search_notes", {"query": ["rag"]}),
        ("search_notes", {"query": "x" * 301}),
        ("search_notes", {"query": "rag", "limit": 0}),
        ("search_notes", {"query": "rag", "limit": 11}),
        ("search_notes", {"query": "rag", "limit": "many"}),
        ("read_github_file", {}),
        ("read_github_file", {"repository": 42}),
        ("read_github_file", {"repository": "octo/demo", "path": None}),
        ("no_such_tool", {}),
    ],
)
async def test_malformed_arguments_are_tool_errors_not_crashes(client, tool, arguments):
    assert (await client.call_tool(tool, arguments)).is_error


# --- Local files and secrets ------------------------------------------------


@pytest.mark.skipif(sys.platform != "win32", reason="uses a Windows junction")
def test_notes_search_does_not_follow_links_out_of_the_folder(tmp_path):
    import _winapi

    outside, notes = tmp_path / "outside", tmp_path / "notes"
    outside.mkdir()
    notes.mkdir()
    (outside / "secret.md").write_text("# Secret\nzebra password")
    _winapi.CreateJunction(str(outside), str(notes / "link"))
    assert notes_search.search_notes("zebra", 5, notes).matches == []


async def test_server_process_never_receives_the_api_key(monkeypatch, tmp_path):
    """Start a stand-in server with the agent's real launch settings and ask for its environment."""
    monkeypatch.setenv("GEMINI_API_KEY", "test-key-123")
    script = tmp_path / "env_server.py"
    script.write_text(
        "import os\nfrom mcp.server import MCPServer\nmcp = MCPServer('env')\n"
        "@mcp.tool()\ndef env() -> dict[str, str]:\n    return dict(os.environ)\n"
        "mcp.run()\n"
    )
    parameters = server_parameters().model_copy(update={"args": [str(script)]})
    async with Client(parameters) as env_client:
        environment = (await env_client.call_tool("env", {})).structured_content
    assert "PATH" in environment
    assert "GEMINI_API_KEY" not in environment
    assert "test-key-123" not in str(environment)


def test_importing_the_server_does_not_load_dotenv():
    """The key could also leak in through the .env file, so the server must never read it."""
    code = "import server, sys; print('dotenv' in sys.modules)"
    done = subprocess.run(
        [sys.executable, "-c", code], cwd=config.PROJECT_ROOT, capture_output=True, text=True, timeout=60
    )
    assert done.stdout.strip() == "False", done.stderr


def test_settings_do_not_reveal_the_key(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key-123")
    settings = config.load_agent_settings()
    assert settings.api_key == "test-key-123"
    assert "test-key-123" not in repr(settings)


def test_no_secret_is_tracked_by_the_ignore_rules():
    ignored = (config.PROJECT_ROOT / ".gitignore").read_text().splitlines()
    assert ".env" in ignored and "!.env.example" in ignored
    example = (config.PROJECT_ROOT / ".env.example").read_text()
    assert "GEMINI_API_KEY=your-gemini-api-key-here" in example


def test_terminal_control_codes_are_removed():
    assert _clean("a\x1b[2Jb\x9b31mc\x07\r\nd\te") == "a[2Jb31mc\nd\te"
