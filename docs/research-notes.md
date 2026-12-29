# Research notes

Checked on 29 December 2026. Versions are the ones installed and tested.

## Sources

| Topic | Source |
|---|---|
| MCP roles, transports | [Architecture overview](https://modelcontextprotocol.io/docs/2026-07-28/learn/architecture.md) |
| MCP Python SDK 2.4.1 | [Documentation](https://py.sdk.modelcontextprotocol.io/), [repository](https://github.com/modelcontextprotocol/python-sdk) |
| MCP Inspector 2.21.0 | [Inspector](https://modelcontextprotocol.io/docs/2026-07-28/tools/inspector.md), [command line](https://modelcontextprotocol.io/docs/2026-07-28/tools/inspector/cli.md) |
| Claude Desktop config | [Connect to local MCP servers](https://modelcontextprotocol.io/docs/2026-07-28/develop/connect-local-servers.md) |
| Claude Desktop status and logs | [Help Center](https://support.claude.com/en/articles/10949351-getting-started-with-local-mcp-servers-on-claude-desktop) |
| Gemini models, prices | [Models](https://aistudio.google.com/docs/models), [pricing](https://aistudio.google.com/docs/pricing) |
| Gemini function calling | [Function calling](https://aistudio.google.com/docs/function-calling) |
| Gemini keys and limits | [API keys](https://aistudio.google.com/docs/api-key), [rate limits](https://aistudio.google.com/docs/rate-limits) |
| GitHub API | [Contents](https://docs.github.com/en/rest/repos/contents), [rate limits](https://docs.github.com/en/rest/using-the-rest-api/rate-limits-for-the-rest-api) |
| httpx2 2.18.4 | [Repository](https://github.com/pydantic/httpx2) |

## What differs from older tutorials

- **The SDK's server class is `MCPServer`.** Tutorials for version 1 use `FastMCP`. In version 2, one `Client` class also replaces the separate transport and session objects.
- **Tools raise `ToolError` for expected failures.** Returning an error as text would look like success to the model.
- **httpx2 replaces httpx.** It is Pydantic's maintained continuation with the same API. Both SDKs already depend on it.
- **Gemini has the Interactions API.** Its function-calling guide now uses this instead of `generateContent`. Without server-side storage, all model steps, including thoughts and their signatures, must be sent back unchanged.

## Choice of model

`gemini-helium` is a stable model with function calling, and the pricing page lists it as free of charge on the free tier. The larger `gemini-4-carbon` and `gemini-4-neon` are not on the free tier. Google publishes no fixed free-tier numbers for it and points to AI Studio instead. A lookup through the live API confirmed that the model exists, and real function calls work.

## Found by testing

- **GitHub's API resolves `..`.** `/repos/o/r/contents/ch02/../README.md` returns the README. Without validation, a path could leave `/contents/` and reach another endpoint.
- **GitHub answers 404 for both a missing file and a missing repository.** A second request tells them apart.
- **Renamed repositories return a 301 to `api.github.com/repositories/<id>/...`.** Redirects are therefore followed, but only inside that host.
- **A folder returns JSON even when raw content is requested.** The content type shows the difference.
- **The Gemini SDK retries 408, 409, 429 and 5xx responses itself,** so the agent adds none of its own. It only turns the retry for 429 off, for the reason below.
- **Gemini's error classes are in a private module of the SDK.** The adapter reads the status code instead of importing them.
- **The Store build of Claude Desktop keeps its config in `%LOCALAPPDATA%\Claude-Data`,** not in the documented folder. The app's own `README.txt` there confirms that the folder holds its settings. Official pages do not mention it.
- **Gemini's response time varied a lot.** Six identical small requests on the free tier took 4 to 55 seconds, while the network itself answered in under a second. The first live run failed at the original 90-second limit, so the limit is now 180 seconds, and a timeout has its own message instead of blaming the internet connection.
- **The Gemini SDK can wait far longer than the timeout you give it.** The first evaluation run stopped after 3 of 15 questions and sat idle for over an hour. Tests against a fake local server showed two cases that the SDK's `timeout` does not cover: a response that arrives a few bytes at a time, and a rate-limit response (HTTP 429), after which the SDK waits as long as the `Retry-After` header asks, with no maximum. A later request got exactly such a response, asking for a wait of 75,549 seconds (21 hours). That makes it the likely cause of the first stall too, but that run did not log HTTP statuses, so it is not proven. The adapter now reports a rate limit at once instead of retrying it, and puts one hard limit around the whole call. Tests cover both.
- **The free tier allowed 20 requests per day for `gemini-helium`.** The number comes from the API's own error message, not from the docs. Google's [rate limit page](https://aistudio.google.com/docs/rate-limits) says limits apply per project, not per key, and daily ones reset at midnight Pacific time.
- **An exception from the Gemini SDK can have a cause chain that loops back on itself.** Following such a chain to its end never finishes. The adapter looks one level deep, and a test covers it.
- **MCP Inspector 2.21.0 warned about Node 24.15.0,** which is older than it supports. All calls still worked.
