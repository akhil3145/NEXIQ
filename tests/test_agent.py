"""The agent loop, the Gemini adapter and the command line. No API key needed.

The LLM is scripted; its tool calls go through the real MCP client and server.
"""

import asyncio
import json
import os
import re
import subprocess
import sys

import anyio
import httpx2
import pytest
from google import genai
from google.genai import types
from mcp import Client
from mcp.server import MCPServer

import config
from agent import Agent, AgentError, ToolStarted, discover_tools, server_parameters
from conftest import raw_file
from llm import GeminiConversation, LLMError, ModelTurn, ToolCall, ToolOutput, ToolSpec, gemini_client


class ScriptedLLM:
    """Plays back turns and records what it was sent. An exception in the script is raised."""

    def __init__(self, *script):
        self.script = list(script)
        self.received = []
        self.history = []

    async def send(self, message):
        self.received.append(message)
        turn = self.script.pop(0) if len(self.script) > 1 else self.script[0]
        if isinstance(turn, Exception):
            raise turn
        self.history.append(message)
        return turn

    def checkpoint(self):
        return len(self.history)

    def rollback(self, checkpoint):
        del self.history[checkpoint:]


def calls(*items, text=""):
    return ModelTurn(text, tuple(ToolCall(f"id-{i}", *item) for i, item in enumerate(items)))


async def make_agent(client, llm, **options):
    names = {tool.name for tool in await discover_tools(client)}
    return Agent(llm, client, names, **options)


# --- Tool selection paths ---------------------------------------------------


async def test_question_answered_from_notes(client):
    llm = ScriptedLLM(calls(("search_notes", {"query": "chunk size"})), ModelTurn("400 tokens"))
    result = await (await make_agent(client, llm)).ask("What is my chunk size?")
    assert result.answer == "400 tokens"
    assert [e.name for e in result.executions] == ["search_notes"]
    assert "400 tokens" in llm.received[1][0].text  # the real tool output reached the model


async def test_question_answered_from_github(client, github):
    github(lambda r: raw_file("# Demo readme"))
    llm = ScriptedLLM(calls(("read_github_file", {"repository": "octo/demo"})), ModelTurn("A demo."))
    result = await (await make_agent(client, llm)).ask("What is octo/demo?")
    assert not result.executions[0].is_error
    assert "# Demo readme" in llm.received[1][0].text


async def test_parallel_calls_keep_their_ids(client, github):
    github(lambda r: raw_file("# Demo readme"))
    llm = ScriptedLLM(
        calls(("read_github_file", {"repository": "octo/demo"}), ("search_notes", {"query": "rag"})),
        ModelTurn("Both."),
    )
    result = await (await make_agent(client, llm)).ask("Compare them")
    first, second = llm.received[1]
    assert (first.call_id, first.name) == ("id-0", "read_github_file")
    assert (second.call_id, second.name) == ("id-1", "search_notes")
    assert "Demo readme" in first.text and "rag.md" in second.text
    assert result.rounds == 2


async def test_tools_can_be_used_one_after_another(client):
    llm = ScriptedLLM(
        calls(("search_notes", {"query": "rag"})),
        calls(("search_notes", {"query": "reranking"})),
        ModelTurn("Done."),
    )
    result = await (await make_agent(client, llm)).ask("Look twice")
    assert (len(result.executions), result.rounds) == (2, 3)


async def test_general_question_uses_no_tool(client):
    llm = ScriptedLLM(ModelTurn("Paris."))
    result = await (await make_agent(client, llm)).ask("Capital of France?")
    assert (result.answer, result.executions) == ("Paris.", [])


# --- Bad tool calls: returned to the model, which can correct itself --------


@pytest.mark.parametrize(
    ("name", "arguments", "expected"),
    [
        ("delete_everything", {}, "Unknown tool 'delete_everything'. Available tools: read_github"),
        ("search_notes", None, "must be a JSON object"),
        ("search_notes", '{"query": "rag"}', "must be a JSON object"),
        ("search_notes", ["rag"], "must be a JSON object"),
        ("search_notes", {}, "Field required"),
        ("search_notes", {"query": "rag", "limit": "many"}, "valid integer"),
        ("read_github_file", {"repository": "http://localhost/x"}, "Invalid repository"),
    ],
)
async def test_bad_tool_call_goes_back_as_an_error(client, name, arguments, expected):
    llm = ScriptedLLM(calls((name, arguments)), ModelTurn("Recovered."))
    result = await (await make_agent(client, llm)).ask("Go")
    output = llm.received[1][0]
    assert output.is_error and expected in output.text
    assert result.answer == "Recovered."


# --- Limits and failures ----------------------------------------------------


async def test_endless_tool_loop_is_stopped(client):
    llm = ScriptedLLM(calls(("search_notes", {"query": "rag"})))  # asks for a tool forever
    agent = await make_agent(client, llm, max_rounds=3)
    with pytest.raises(AgentError, match="Stopped after 3 rounds"):
        await agent.ask("Loop")
    assert len(llm.received) == 3
    assert llm.history == []


async def test_too_many_calls_in_one_round_are_not_run(client):
    llm = ScriptedLLM(calls(*[("search_notes", {"query": "rag"})] * 8), ModelTurn("Ok."))
    result = await (await make_agent(client, llm)).ask("Many")
    assert [e.is_error for e in result.executions] == [False] * 5 + [True] * 3
    assert len(llm.received[1]) == 8  # every call still gets an answer


async def test_one_empty_response_is_retried(client):
    llm = ScriptedLLM(ModelTurn(), ModelTurn("Second try."))
    assert (await (await make_agent(client, llm)).ask("Hi")).answer == "Second try."


async def test_two_empty_responses_are_an_error(client):
    with pytest.raises(AgentError, match="empty response twice"):
        await (await make_agent(client, ScriptedLLM(ModelTurn()))).ask("Hi")


async def test_cut_off_tool_call_is_not_run(client):
    turn = ModelTurn(tool_calls=(ToolCall("1", "search_notes", {"query": "r"}),), truncated=True)
    with pytest.raises(AgentError, match="cut off"):
        await (await make_agent(client, ScriptedLLM(turn))).ask("Hi")


async def test_failure_halfway_leaves_the_conversation_usable(client):
    llm = ScriptedLLM(
        ModelTurn("Hello."),
        calls(("search_notes", {"query": "rag"})),
        LLMError("quota"),
        ModelTurn("Back."),
    )
    agent = await make_agent(client, llm)
    await agent.ask("one")
    with pytest.raises(LLMError):
        await agent.ask("two")
    assert llm.history == ["one"]
    assert (await agent.ask("three")).answer == "Back."


async def test_dead_server_is_reported(tmp_path):
    script = tmp_path / "dying_server.py"
    script.write_text(
        "import os\nfrom mcp.server import MCPServer\nmcp = MCPServer('dying')\n"
        "@mcp.tool()\ndef die() -> str:\n    os._exit(1)\n"
        "mcp.run()\n"
    )
    parameters = server_parameters().model_copy(update={"args": [str(script)]})
    async with Client(parameters) as client:
        agent = await make_agent(client, ScriptedLLM(calls(("die", {}))))
        for _ in range(2):  # the second call finds the connection already closed
            with pytest.raises(AgentError, match="MCP server stopped"):
                await agent.ask("Go")


async def test_agent_works_with_a_server_it_has_never_seen():
    """The point of MCP: a new tool needs no change in the agent."""
    other = MCPServer("calculator")

    @other.tool()
    def add(a: int, b: int) -> int:
        """Add two numbers."""
        return a + b

    async with Client(other) as client:
        llm = ScriptedLLM(calls(("add", {"a": 2, "b": 3})), ModelTurn("5"))
        result = await (await make_agent(client, llm)).ask("2+3?")
    assert result.executions[0].output == "5"


async def test_events_show_the_tool_and_the_reason(client):
    events = []
    llm = ScriptedLLM(
        calls(("search_notes", {"query": "rag"}), text="Checking your notes."), ModelTurn("Ok.")
    )
    await (await make_agent(client, llm, on_event=events.append)).ask("Hi")
    assert events[0] == ToolStarted("search_notes", {"query": "rag"}, "Checking your notes.")
    assert events[1].name == "search_notes" and not events[1].is_error


# --- Gemini adapter: the real SDK against a fake HTTP server ----------------

TOOL = ToolSpec("lookup", "Look something up.", {"type": "object", "properties": {"q": {"type": "string"}}})


def gemini(*responses):
    """Returns a conversation and the list of JSON bodies it sends."""
    bodies, queue = [], list(responses)

    def handler(request):
        bodies.append(json.loads(request.content))
        response = queue.pop(0) if len(queue) > 1 else queue[0]
        if isinstance(response, Exception):
            raise response
        status, body = response
        # The SDK retries 429 and 5xx itself; this header keeps its waits short.
        return httpx2.Response(status, json=body, headers={"retry-after-ms": "1"})

    client = genai.Client(
        api_key="test-key-123",
        http_options=types.HttpOptions(
            httpx_async_client=httpx2.AsyncClient(transport=httpx2.MockTransport(handler))
        ),
    )
    return GeminiConversation(client, "test-model", "Be brief.", [TOOL]), bodies


def interaction(*steps, status="completed"):
    return 200, {"id": "x", "object": "interaction", "status": status, "model": "test-model", "steps": list(steps)}


def said(text):
    return {"type": "model_output", "content": [{"type": "text", "text": text}]}


THOUGHT = {"type": "thought", "signature": "c2ln", "summary": [{"type": "text", "text": "Need a lookup."}]}
CALL = {"type": "function_call", "id": "call-7", "name": "lookup", "arguments": {"q": "mcp"}}


async def test_gemini_tool_round_trip():
    conversation, bodies = gemini(
        interaction(THOUGHT, CALL, status="requires_action"), interaction(said("It is a protocol."))
    )
    turn = await conversation.send("What is MCP?")
    assert turn.tool_calls == (ToolCall("call-7", "lookup", {"q": "mcp"}),)
    assert turn.reasoning == "Need a lookup."

    turn = await conversation.send([ToolOutput("call-7", "lookup", "a protocol", False)])
    assert turn.text == "It is a protocol."

    first, second = bodies
    assert first["store"] is False
    assert first["system_instruction"] == "Be brief."
    assert first["tools"] == [
        {"type": "function", "name": "lookup", "description": TOOL.description, "parameters": TOOL.input_schema}
    ]
    assert [s["type"] for s in second["input"]] == ["user_input", "thought", "function_call", "function_result"]
    assert second["input"][1]["signature"] == "c2ln"  # must be sent back unchanged
    assert second["input"][2]["arguments"] == {"q": "mcp"}
    assert second["input"][3]["call_id"] == "call-7"


async def test_gemini_rollback_forgets_the_failed_exchange():
    conversation, bodies = gemini(interaction(said("Hi.")), interaction(CALL), interaction(said("Ok.")))
    await conversation.send("one")
    mark = conversation.checkpoint()
    await conversation.send("two")
    conversation.rollback(mark)
    await conversation.send("three")
    texts = [s["content"][0]["text"] for s in bodies[-1]["input"]]
    assert texts == ["one", "Hi.", "three"]


async def test_gemini_empty_and_cut_off_responses():
    conversation, bodies = gemini(interaction(), interaction(said("Part"), status="incomplete"))
    assert await conversation.send("one") == ModelTurn()
    assert conversation.checkpoint() == 0  # not kept, so it can be sent again
    assert (await conversation.send("one")).truncated is True
    assert len(bodies[1]["input"]) == 1


@pytest.mark.parametrize(
    ("response", "expected"),
    [
        ((400, {"error": {"code": 400, "details": [{"reason": "API_KEY_INVALID"}]}}), "rejected the API key"),
        ((403, {"error": {"code": 403}}), "rejected the API key"),
        ((404, {"error": {"code": 404}}), "does not offer the model 'test-model'"),
        ((429, {"error": {"code": 429}}), "rate limit or quota"),
        ((503, {"error": {"code": 503}}), "temporarily unavailable"),
        ((400, {"error": {"code": 400}}), "HTTP 400"),
        (httpx2.ConnectError("no route"), "internet connection"),
        (interaction(status="failed"), "did not finish"),
    ],
)
async def test_gemini_failures_become_clear_messages(response, expected):
    conversation, _ = gemini(response)
    with pytest.raises(LLMError, match=expected) as caught:
        await conversation.send("Hi")
    assert "test-key-123" not in str(caught.value)
    assert conversation.checkpoint() == 0


@pytest.mark.parametrize(
    ("failure", "expected"),
    [
        (httpx2.ReadTimeout("slow"), "did not answer within 180 seconds"),
        (ValueError("unexpected"), "request failed"),
    ],
)
async def test_gemini_timeouts_and_bugs_do_not_blame_the_connection(failure, expected):
    conversation, _ = gemini(failure)
    with pytest.raises(LLMError, match=expected) as caught:
        await conversation.send("Hi")
    assert "internet" not in str(caught.value)


async def test_gemini_rate_limit_with_a_long_wait_does_not_hang(monkeypatch):
    """The SDK sleeps as long as `retry-after` asks, so the time limit must cover that too."""
    monkeypatch.setattr("llm.REQUEST_TIMEOUT_SECONDS", 0.5)
    transport = httpx2.MockTransport(
        lambda request: httpx2.Response(429, json={"error": {}}, headers={"retry-after": "3600"})
    )
    options = types.HttpOptions(httpx_async_client=httpx2.AsyncClient(transport=transport))
    client = genai.Client(api_key="test-key-123", http_options=options)
    conversation = GeminiConversation(client, "test-model", "Be brief.", [TOOL])
    with anyio.fail_after(5), pytest.raises(LLMError, match="rate limit"):
        await conversation.send("Hi")
    assert conversation.checkpoint() == 0


async def test_gemini_client_retries_outages_but_not_rate_limits(monkeypatch):
    """A used-up daily quota asks for a wait of many hours, so it is reported at once."""
    replies = ["503 Service Unavailable", "429 Too Many Requests", "200 OK"]
    served = []

    async def serve(reader, writer):
        head = await reader.readuntil(b"\r\n\r\n")
        length = re.search(rb"content-length: (\d+)", head, re.IGNORECASE)
        await reader.readexactly(int(length[1]))
        served.append(replies[len(served)])
        writer.write(f"HTTP/1.1 {served[-1]}\r\nretry-after-ms: 1\r\nconnection: close\r\n"
                     "content-type: application/json\r\ncontent-length: 2\r\n\r\n{}".encode())
        writer.close()

    async with await asyncio.start_server(serve, "127.0.0.1", 0) as server:
        port = server.sockets[0].getsockname()[1]
        monkeypatch.setenv("GOOGLE_GEMINI_BASE_URL", f"http://127.0.0.1:{port}")
        conversation = GeminiConversation(gemini_client("test-key-123"), "test-model", "Be brief.", [TOOL])
        with pytest.raises(LLMError, match="rate limit"):
            await conversation.send("Hi")
    assert served == ["503 Service Unavailable", "429 Too Many Requests"]


# --- Settings and command line ----------------------------------------------


@pytest.mark.parametrize("value", ["0", "21", "-1", "six", "1.5"])
def test_invalid_round_limit_is_rejected(monkeypatch, value):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key-123")
    monkeypatch.setenv("AGENT_MAX_ROUNDS", value)
    with pytest.raises(config.ConfigError, match="AGENT_MAX_ROUNDS"):
        config.load_agent_settings()


def test_command_line_without_a_key_explains_the_setup():
    done = subprocess.run(
        [sys.executable, str(config.PROJECT_ROOT / "agent.py"), "hi"],
        env={**os.environ, "GEMINI_API_KEY": ""},  # set but empty, so .env cannot fill it in
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert done.returncode == 2
    assert "GEMINI_API_KEY is not set" in done.stderr
    assert "Traceback" not in done.stderr
