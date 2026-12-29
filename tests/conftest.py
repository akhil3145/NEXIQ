"""Shared fixtures. Only the network edges are faked: GitHub's HTTP and the LLM.
The MCP client, protocol and server are always the real ones."""

import httpx2
import pytest
from mcp import Client

import github_reader
from server import mcp


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
async def client():
    async with Client(mcp, raise_exceptions=True) as connected:
        yield connected


@pytest.fixture
def github(monkeypatch):
    """Answer GitHub requests with a handler. Returns the list of requests made."""

    def install(handler):
        requests = []

        def record(request):
            requests.append(request)
            return handler(request)

        monkeypatch.setattr(
            github_reader,
            "_new_client",
            lambda: httpx2.AsyncClient(
                headers=github_reader.HEADERS, transport=httpx2.MockTransport(record)
            ),
        )
        return requests

    return install


def raw_file(body, **headers):
    return httpx2.Response(
        200,
        content=body,
        headers={"content-type": "application/vnd.github.raw+json; charset=utf-8", **headers},
    )


def text_of(result):
    return result.content[0].text
