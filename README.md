# NEXIQ

An AI agent that finds and uses its tools through the Model Context Protocol (MCP), and one MCP server that works with any MCP client.

The server offers two read-only tools: search my local Markdown notes, and read a file from a public GitHub repository. Two independent clients connect to the same, unchanged `server.py`: the Python agent in this repository, and Claude Desktop.

## Status

| Part | State |
|---|---|
| MCP server and both tools | Working. Checked with MCP Inspector and real GitHub data |
| Agent loop and Gemini adapter | Working with the live Gemini API: it picks tools through MCP and answers from their results |
| Automated tests | 172 pass, plus 5 that call the real GitHub API |
| 15-question evaluation | **Partly run: 3 of 15 questions, so there is no score yet.** The free daily quota ran out |
| Claude Desktop | Configured, and the configured launch command works. **Not yet confirmed inside the app** |

## The problem

Every AI application needs access to outside data. Without a standard, connecting M applications to N tools takes M × N custom integrations, and each one has to be rewritten when the application or the model changes.

## What MCP is, and why it is used here

MCP is an open protocol between AI applications and tools. Each application implements one client and each tool one server, so M × N becomes M + N.

| Role | In this project | Job |
|---|---|---|
| Host | `agent.py`, or Claude Desktop | The application the user talks to |
| MCP client | Inside the host, from the MCP SDK | Starts the server, lists its tools, calls them |
| MCP server | `server.py` | Offers the tools, validates input, does the work |
| LLM | Gemini, or Claude | *Chooses* a tool and its arguments. It never runs anything |

## Features

- Tools are discovered at run time. The agent contains no tool definitions, and a test runs it against a server it has never seen.
- Several tool calls in one round, each result matched to its call ID.
- Failed tool calls go back to the model as readable errors, so it can correct itself.
- Limits on rounds, calls per round, time and download size.
- The provider code is in one file, so changing the LLM does not touch the server or the loop.
- The command line shows each tool call, its arguments and the reason, when the model gives one.

## Technology

| Package | Version | Used for |
|---|---|---|
| Python | 3.12 (3.11 or newer) | |
| [mcp](https://github.com/modelcontextprotocol/python-sdk) | 2.4.1 | Official MCP SDK, server and client |
| [google-genai](https://pypi.org/project/google-genai/) | 3.12.0 | Official Gemini SDK, Interactions API |
| [httpx2](https://github.com/pydantic/httpx2) | 2.18.4 | HTTP. The maintained continuation of HTTPX, and already required by both SDKs |
| python-dotenv, pytest | 1.2.5, 9.2.0 | Settings, tests |

## Architecture

```mermaid
flowchart LR
    User([User])

    subgraph Agent["agent.py (host)"]
        Loop[Tool-calling loop]
        LLM[llm.py<br/>Gemini adapter]
        C1[MCP client]
        Loop <--> LLM
        Loop <--> C1
    end

    subgraph Desktop["Claude Desktop (host)"]
        Claude[Claude]
        C2[MCP client]
        Claude <--> C2
    end

    subgraph Server["server.py (MCP server)"]
        T1[search_notes]
        T2[read_github_file]
    end

    User --> Loop
    User --> Claude
    LLM <-->|HTTPS| Gemini[(Gemini API)]
    C1 <-->|stdio| Server
    C2 <-->|stdio| Server
    T1 --> Notes[(notes/*.md)]
    T2 -->|HTTPS| GitHub[(api.github.com)]
```

Each host starts its own copy of the server. More detail: [docs/architecture.md](docs/architecture.md).

```text
server.py            MCP server: registers the two tools
notes_search.py      search_notes: splits notes at headings, ranks with BM25
github_reader.py     read_github_file: validation, limits, errors
agent.py             MCP client, tool-calling loop, command line
llm.py               Gemini adapter, the only provider-specific file
config.py            settings
notes/               7 sample notes
tests/               automated tests
evaluation/          15 questions and the scorer
scripts/             Claude Desktop setup
docs/                architecture, setup, research notes, demo plan
```

## The MCP server

`server.py` uses `MCPServer` from the official SDK. Input schemas come from the Python type hints, and the SDK checks arguments before a tool runs. It uses the stdio transport: the client starts the server as a child process and exchanges JSON-RPC messages over stdin and stdout. All logs go to stderr, because one stray `print()` could corrupt the protocol. The SDK serves both the current protocol version (2026-07-28) and the older handshake (2025-11-25), and the tests cover both.

### `search_notes(query, limit=5)`

Searches the text of the notes, ignoring case and simple plurals. Notes are split at their headings and ranked with BM25, scaled by how many of the query's words were found. Returns filename, heading, snippet (up to 600 characters) and matched terms. No match gives an empty list, not an error.

### `read_github_file(repository, path="README.md")`

Reads one text file from the default branch of a public repository through the GitHub REST API. Files over 40,000 bytes are cut and marked `truncated`. A missing repository, missing file, folder, binary file, rate limit, network error and timeout each give their own message.

## The tool-calling loop

1. Connect to the server and ask for its tools (`tools/list`).
2. Convert the tool definitions to the format the LLM expects.
3. Send the question and the tools to the LLM.
4. If it asks for tools, check the name and arguments, call them through MCP, and send the results back with their call IDs.
5. Repeat until it answers in text, or until 6 rounds are used.

If a question fails halfway, the conversation is rolled back, so the next question still works.

## Installation (Windows)

You need Python 3.11 or newer and Git.

```powershell
git clone https://github.com/akhil3145/NEXIQ.git
cd NEXIQ
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

## API key

Only the agent and the evaluation need a key. The server, the tests and Claude Desktop do not.

1. Create a key at [aistudio.google.com/api-keys](https://aistudio.google.com/api-keys).
2. Copy the template, then paste the key into `.env` and save:

```powershell
Copy-Item .env.example .env
notepad .env
```

`.env` is ignored by Git. `GEMINI_MODEL` (default `gemini-helium`) and `AGENT_MAX_ROUNDS` (default 6) are optional. On Gemini's free tier, Google may use your prompts to improve its products, so keep private text out of your notes and questions.

## Run

```powershell
# Chat. /new starts over, /exit quits
.\.venv\Scripts\python.exe agent.py

# One question
.\.venv\Scripts\python.exe agent.py "What chunk size do my notes recommend for RAG?"
```

An MCP client normally starts the server for you. `.\.venv\Scripts\python.exe server.py` runs it alone; it then waits silently for protocol messages, and Ctrl+C stops it.

## Inspect the server

[MCP Inspector](https://modelcontextprotocol.io/docs/2026-07-28/tools/inspector.md) is the official test tool. It needs Node.js 22.23.4+, 24.22.1+ or 26.12.1+.

```powershell
# In the browser: open the address it prints
npx.cmd -y "@modelcontextprotocol/inspector@2.21.0" .\.venv\Scripts\python.exe server.py

# In the terminal
npx.cmd -y "@modelcontextprotocol/inspector@2.21.0" --cli .\.venv\Scripts\python.exe server.py --method tools/list
```

## Claude Desktop

```powershell
# Preview: shows the file and the entry, changes nothing
.\.venv\Scripts\python.exe scripts\setup_claude_desktop.py

# Back up the config, then add the server
.\.venv\Scripts\python.exe scripts\setup_claude_desktop.py --apply
```

Quit Claude Desktop fully (tray icon > Quit) and open it again. Manual setup, checks and troubleshooting: [docs/setup.md](docs/setup.md#claude-desktop).

## Tests

```powershell
# No key and no internet needed
.\.venv\Scripts\python.exe -m pytest

# Real GitHub API: internet, no key
.\.venv\Scripts\python.exe -m pytest -m live
```

Only the network edges are faked, GitHub's HTTP responses and the LLM. The MCP client, protocol and server are real in every test, and some start the server as a real process. To check the tests themselves, I broke 13 behaviours one at a time, such as the path check, the redirect check and the size limit. The tests caught all 13.

## Evaluation

**There is no score yet: 3 of the 15 questions have run.** On 29 December 2026, `gemini-helium` used the right tool and answered correctly in all 3. They are all from the easiest category, a single fact from the notes, so they say little about the other 12. The free tier allows 20 requests per day for this model and a question that needs a tool takes at least two, so the full set needs more than one day.

```powershell
.\.venv\Scripts\python.exe evaluation\evaluate.py

# Continue a run that hit the daily limit. Finished answers are kept
.\.venv\Scripts\python.exe evaluation\evaluate.py --resume evaluation\results\2026-12-29_094024.json
```

[`evaluation/tasks.jsonl`](evaluation/tasks.jsonl) has 15 questions in 7 categories: notes (4), GitHub (3), both tools (2), no tool needed (2), missing information (1), ambiguous (1) and errors (2). There are two scores out of 15:

- **Tool selection:** the set of tools used must equal the expected set exactly.
- **Final answer:** required patterns are checked automatically, then each answer is read against written criteria. The manual verdict wins. No LLM acts as judge.

Questions that fail for technical reasons count as wrong. Each results file records the model, package versions, commit, tool calls and full answers. Limits: 15 questions are a small sample, answers vary between runs, the GitHub files can change, and I wrote both the notes and the questions.

## Security

| Risk | Protection |
|---|---|
| Requests to other hosts (SSRF) | The host is fixed. Users supply only a repository name and a path, both validated |
| Path traversal | `..`, backslashes, empty parts and control characters are rejected, the rest is percent-encoded. GitHub's API does resolve `..`, so this matters |
| Malicious redirects | Followed only over HTTPS to `api.github.com`, at most twice |
| Huge or slow responses | 40,000-byte cap while downloading, 10 s per read, 25 s in total, no compression |
| Endless tool loops | 6 rounds per question, 5 calls per round |
| Leaked API key | Stays in `.env`. The server process never receives it, and it is hidden in the settings' printed form |
| Files outside `notes/` | Links that lead out of the folder are skipped |
| Terminal control codes | Removed from everything the agent prints |

Each row has a test. **Prompt injection is reduced, not solved:** retrieved text is labelled as untrusted and the model is told not to follow it, but a model can still be misled. The real protection is that both tools are read-only.

## Known limitations

- Keyword search does not understand synonyms.
- Only the default branch, one file at a time, first 40,000 bytes.
- GitHub allows 60 requests per hour without a login, and a missing file costs two.
- Gemini's free tier allowed 20 requests per day for this model when tested, about 10 questions that need a tool. It can also be slow. Single requests took 4 to 55 seconds here, so an answer that needs a tool can take a minute or more.
- A long chat sends its whole history each time. `/new` resets it.
- Tested on Windows 11 with Python 3.12 only. The Claude Desktop script is for Windows.

## Future improvements

- Publish the evaluation score, and compare models.
- Optional read-only GitHub token for a higher rate limit.
- Branch or tag selection, and reading long files in parts.
- Hybrid search with embeddings, if the notes outgrow keyword search.
- Streamable HTTP transport, so the server can run remotely with authorization.
