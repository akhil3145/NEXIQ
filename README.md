# NEXIQ

**An AI agent that discovers its tools at run time through the Model Context Protocol (MCP), and one MCP server that any compatible client can use.**

![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-3776AB?logo=python&logoColor=white)
![MCP protocol 2026-07-28](https://img.shields.io/badge/MCP%20protocol-2026--07--28-444444)
![Tested on Windows 11](https://img.shields.io/badge/tested%20on-Windows%2011-444444)

[Quick start](#quick-start) · [How it works](#how-it-works) · [Why MCP](#why-mcp-and-not-hardcoded-functions) · [Tools](#tools) · [Add a tool](#add-a-tool) · [Security](#security) · [Tests](#tests) · [Evaluation](#evaluation)

NEXIQ answers questions from two sources a language model cannot see by itself: your local Markdown notes, and files in public GitHub repositories. The model decides which tool it needs, the agent calls it through MCP, and the answer names its source.

```text
> agent.py "What chunk size do my notes recommend for RAG?"

  [tool]   search_notes(query='RAG chunk size')
  [ok]     1,418 characters in 0.1s

According to `rag.md` (under *Chunking settings*), your default chunk size is **400 tokens**
with an **overlap of 60 tokens**. It also notes to split at headings first, then paragraphs,
and only then by length.
```

<sub>From a live run with `gemini-helium` on 29 December 2026. The startup lines are left out.</sub>

## Status

| Part | State |
|---|---|
| MCP server and both tools | **Verified** with MCP Inspector and real GitHub data |
| Agent with live Gemini | **Verified**: picks tools through MCP and answers from their results |
| Automated tests | **172 pass**, plus 5 that call the real GitHub API |
| 15-question evaluation | **In progress**: 3 of 15 questions have run, so there is no score yet |
| Claude Desktop | **Pending**: configured, and the configured command starts a working server, but not yet confirmed inside the app |

## The problem

A language model knows nothing about your files, and it cannot open them. The usual fix is to write tool functions inside the application. That works until a second application needs the same tools, or the model changes: the definitions, the validation and the error handling get copied and drift apart. M applications and N tools can end up as M × N integrations.

MCP splits this in two. Each application implements one client, and each group of tools is one server, so the work becomes M + N. NEXIQ is a small, complete example of both halves.

## Quick start

You need Python 3.11 or newer, Git, and a free [Gemini API key](https://aistudio.google.com/api-keys). The commands are for PowerShell.

**1. Install**

```powershell
git clone https://github.com/akhil3145/NEXIQ.git
cd NEXIQ
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

**2. Check the installation.** This needs no key and no internet.

```powershell
.\.venv\Scripts\python.exe -m pytest
```

**3. Add your key.** Paste it into `.env` in place of the example value, and save. Git ignores this file.

```powershell
Copy-Item .env.example .env
notepad .env
```

**4. Ask something**

```powershell
# One question
.\.venv\Scripts\python.exe agent.py "What chunk size do my notes recommend for RAG?"

# Chat. /new starts over, /exit quits
.\.venv\Scripts\python.exe agent.py
```

More questions to try:

| Question | What should happen |
|---|---|
| *What is the GitHub repository rasbt/LLMs-from-scratch about?* | Calls `read_github_file` |
| *Compare how my notes describe attention with the README of rasbt/LLMs-from-scratch.* | Calls both tools |
| *What is 17 multiplied by 23?* | Answers without a tool |

> [!NOTE]
> On Gemini's free tier, Google may use your prompts to improve its products. Keep private text out of your notes and questions. The free tier is also slow and small: see [Known limitations](#known-limitations).

On macOS or Linux, use `.venv/bin/python` instead. This has not been tested.

## How it works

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

Each host starts its own copy of the server as a child process and talks to it over stdin and stdout.

| Role | Here | Job |
|---|---|---|
| Host | `agent.py`, or Claude Desktop | The application the user talks to |
| MCP client | Inside the host, from the MCP SDK | Starts the server, lists its tools, calls them |
| MCP server | `server.py` | Offers the tools, validates input, does the work |
| Model | Gemini, or Claude | *Chooses* a tool and its arguments. It never runs anything |

### One question, step by step

```mermaid
sequenceDiagram
    actor U as User
    participant A as agent.py
    participant G as Gemini
    participant S as server.py

    A->>S: start the process, then tools/list
    S-->>A: 2 tools with descriptions and JSON Schemas
    U->>A: What chunk size do my notes recommend for RAG?
    A->>G: question + tool definitions
    G-->>A: call search_notes with query "RAG chunk size"
    A->>A: check the tool name and arguments
    A->>S: tools/call
    S->>S: validate, search notes/
    S-->>A: matching sections from rag.md
    A->>G: result, with the ID of the call
    G-->>A: 400 tokens, overlap 60 (rag.md)
    A-->>U: answer
```

The model can ask for several tools at once, or for another one after seeing a result. The loop ends when it answers in text, or after 6 rounds. If a question fails halfway, the conversation is rolled back, so the next one still works.

Errors follow one rule: **if the model could have avoided the error, the model gets to see it.** A misspelled path goes back to the model as a readable message, and it can try again. A rejected API key goes to the user.

Module boundaries, error handling and design decisions: [docs/architecture.md](docs/architecture.md).

## Why MCP, and not hardcoded functions?

Most model APIs, Gemini's included, accept function definitions directly. Here is what changes with MCP in between:

| | Functions inside the app | MCP, as used here |
|---|---|---|
| Where tools are defined | In the app, in the provider's format | In `server.py`, in a standard format |
| How the app learns about them | You write it into the app | It asks the server at startup |
| Adding a tool | Change the app | Change the server. `agent.py` stays the same |
| Using the tools in a second app | Copy or import the code | Add one config entry |
| Changing the model provider | Rewrite the definitions | Rewrite one adapter, `llm.py` |
| Secrets | Tools run in the process that holds the API key | Tools run in a separate process that never receives it |

This is tested, not only claimed: one test runs the agent against a server [it has never seen](tests/test_agent.py), with different tools.

MCP also has a price: a second process, a protocol layer and more concepts to learn. For one application with two private functions, plain function calling is simpler. MCP pays off when tools are shared between applications, and that is the case this project explores.

## Tools

Both tools are read-only. Their input schemas come from the Python type hints, and the MCP SDK checks arguments before a tool runs.

### `search_notes`

Finds the most relevant sections in a folder of Markdown notes.

| Argument | Type | Default | Rule |
|---|---|---|---|
| `query` | string | required | Up to 300 characters |
| `limit` | integer | `5` | 1 to 10 |

Notes are split at their headings, so a match points to one section and not to a whole file. Sections are ranked with BM25, a standard keyword-ranking formula, and scaled by how many of the query's words they contain. Case and simple plurals are ignored. No match gives an empty list, not an error.

<details>
<summary>Example result</summary>

```json
{
  "query": "RAG chunk size",
  "total_matches": 6,
  "matches": [
    {
      "filename": "rag.md",
      "heading": "Chunking settings",
      "snippet": "My default chunk size is 400 tokens with an overlap of 60 tokens. Smaller chunks are more precise but lose context. Split at headings first, then paragraphs, and only then by length.",
      "matched_terms": ["chunk", "rag", "size"],
      "score": 7.553
    }
  ]
}
```

This call used `limit: 1`.

</details>

### `read_github_file`

Reads one text file from the default branch of a public GitHub repository, through the REST API and without a login.

| Argument | Type | Default | Rule |
|---|---|---|---|
| `repository` | string | required | `owner/name`. URLs are rejected |
| `path` | string | `README.md` | Relative to the repository root. `..` is rejected |

Files over 40,000 bytes are cut and marked `truncated`. A missing repository, a missing file, a folder, a binary file, a rate limit, a network error and a timeout each give their own message, so the model can explain what went wrong.

## Configuration

Settings are read from `.env` or from environment variables. Only the agent and the evaluation need a key. The server, the tests and Claude Desktop do not.

| Setting | Default | Meaning |
|---|---|---|
| `GEMINI_API_KEY` | none | Required by the agent |
| `GEMINI_MODEL` | `gemini-helium` | A Gemini model that supports function calling |
| `AGENT_MAX_ROUNDS` | `6` | Model rounds per question, 1 to 20 |
| `MCP_NOTES_DIR` | `notes/` | Another folder of Markdown notes |

The server itself never reads `.env`. For Claude Desktop, put `MCP_NOTES_DIR` in an `env` object inside the `nexiq` entry of its config file.

## Use the server with other clients

An MCP client starts the server for you. If you run `server.py` yourself, it waits silently for protocol messages, and Ctrl+C stops it. The tests cover the current protocol version (2026-07-28) and the older handshake (2025-11-25).

### Claude Desktop

> [!IMPORTANT]
> Not yet confirmed inside the app. The setup script is tested, and the command it configures starts a working server.

```powershell
# Preview: shows the file and the entry, changes nothing
.\.venv\Scripts\python.exe scripts\setup_claude_desktop.py

# Back up the config, then add the server
.\.venv\Scripts\python.exe scripts\setup_claude_desktop.py --apply
```

Quit Claude Desktop fully (tray icon > **Quit**) and open it again. Manual setup, checks and troubleshooting: [docs/setup.md](docs/setup.md#claude-desktop).

### MCP Inspector

[MCP Inspector](https://modelcontextprotocol.io/docs/2026-07-28/tools/inspector.md) is the official tool for testing servers. It needs Node.js 22.23.4+, 24.22.1+ or 26.12.1+.

```powershell
# In the browser: open the address it prints
npx.cmd -y "@modelcontextprotocol/inspector@2.21.0" .\.venv\Scripts\python.exe server.py

# In the terminal
npx.cmd -y "@modelcontextprotocol/inspector@2.21.0" --cli .\.venv\Scripts\python.exe server.py --method tools/list
```

## Extend it

### Add a tool

Add a function to `server.py`, above the last two lines:

```python
@mcp.tool(
    title="List notes",
    annotations=ToolAnnotations(read_only_hint=True, open_world_hint=False),
)
def list_notes() -> list[str]:
    """List the filenames of the user's notes. Use this when the user asks which notes exist."""
    return sorted(path.name for path in config.notes_dir().glob("*.md"))
```

That is all. The type hints become the schema, the docstring tells the model when to use the tool, and the agent finds it the next time it starts. Then:

- Raise `ToolError` (from `mcp.server.mcpserver.exceptions`) for expected failures. The model sees the message and can react.
- Update the two tests in [`tests/test_server.py`](tests/test_server.py) that check the exact list of tools: `test_both_tools_are_discoverable_with_correct_schemas` and `test_works_over_real_stdio_in_both_protocol_eras`.
- Think twice before adding a tool that writes or deletes. Today's [security](#security) relies on both tools being read-only.

### Other changes

| To | Change |
|---|---|
| Use your own notes | Set `MCP_NOTES_DIR` |
| Support another note format | `load_sections()` in `notes_search.py` |
| Use another model provider | Write a class with the three methods of `Conversation` in `llm.py`, and create it in `open_agent()` in `agent.py` |

## Security

Tool arguments come from a model, and file contents come from strangers. Neither is trusted.

| Risk | Protection |
|---|---|
| Requests to other hosts (SSRF) | The host is fixed. Callers supply only a repository name and a path, both validated |
| Path traversal | `..`, backslashes, empty parts and control characters are rejected, the rest is percent-encoded. GitHub's API does resolve `..`, so this matters |
| Malicious redirects | Followed only over HTTPS to `api.github.com`, at most twice |
| Huge or slow responses | 40,000-byte cap while downloading, 10 s per read, 25 s in total, no compression |
| Endless tool loops | 6 rounds per question, 5 calls per round |
| Leaked API key | Stays in `.env`. The server process never receives it, and it is hidden in the settings' printed form |
| Files outside the notes folder | Links that lead out of it are skipped |
| Terminal control codes | Removed from the answers and tool details the agent prints |

> [!WARNING]
> **Prompt injection is reduced, not solved.** Retrieved text is labelled as untrusted and the model is told not to follow it, but a model can still be misled. The real protection is that both tools can only read.

## Tests

```powershell
# No key and no internet needed
.\.venv\Scripts\python.exe -m pytest

# Real GitHub API: internet, no key
.\.venv\Scripts\python.exe -m pytest -m live
```

Only the network edges are faked: GitHub's HTTP responses and the model. The MCP client, protocol and server are the real ones, and some tests start the server as a real process.

| File | Covers |
|---|---|
| `test_server.py` | Discovery, both tools, stdio in both protocol versions |
| `test_agent.py` | The loop, bad tool calls, limits, the Gemini adapter |
| `test_security.py` | Hosts, paths, redirects, size and time limits, secrets |
| `test_evaluation.py` | The question set and the scoring |
| `test_claude_desktop.py` | The setup script: backup, other settings kept, removal |

To check the tests themselves, 13 behaviours were broken one at a time, such as the path check, the redirect check and the size limit. The tests caught all 13.

## Evaluation

**There is no score yet: 3 of the 15 questions have run.** On 29 December 2026, `gemini-helium` used the right tool and answered correctly in all 3. They are all from the easiest category, a single fact from the notes, so they say little about the other 12. The free daily quota ran out before the rest.

[`evaluation/tasks.jsonl`](evaluation/tasks.jsonl) has 15 questions in 7 categories: notes (4), GitHub (3), both tools (2), no tool needed (2), missing information (1), ambiguous (1) and errors (2). Each gets two scores:

- **Tool selection:** the set of tools used must equal the expected set exactly.
- **Final answer:** required patterns are checked automatically, then each answer is read against written criteria. The manual verdict wins. No model acts as judge.

```powershell
.\.venv\Scripts\python.exe evaluation\evaluate.py

# Continue a run that hit the daily limit. Finished answers are kept
.\.venv\Scripts\python.exe evaluation\evaluate.py --resume evaluation\results\2026-12-29_094024.json
```

Questions that fail for technical reasons count as wrong. Each results file records the model, package versions, commit, tool calls and full answers. Even a complete run has limits: 15 questions are a small sample, answers vary between runs, the GitHub files can change, and the notes and the questions have the same author.

## Project structure

```text
server.py            MCP server: registers the two tools
notes_search.py      search_notes: splits notes at headings, ranks with BM25
github_reader.py     read_github_file: validation, limits, errors
agent.py             MCP client, tool-calling loop, command line
llm.py               Gemini adapter
config.py            settings
notes/               7 sample notes
tests/               automated tests
evaluation/          15 questions, the scorer, saved results
scripts/             Claude Desktop setup
docs/                architecture, setup, research notes, demo plan
```

| Package | Version | Used for |
|---|---|---|
| [mcp](https://github.com/modelcontextprotocol/python-sdk) | 2.4.1 | Official MCP SDK, server and client |
| [google-genai](https://pypi.org/project/google-genai/) | 3.12.0 | Official Gemini SDK, Interactions API |
| [httpx2](https://github.com/pydantic/httpx2) | 2.18.4 | HTTP. The maintained continuation of HTTPX |
| pydantic, anyio | 2.14.4, 4.16.0 | Schemas, timeouts |
| python-dotenv, pytest | 1.2.5, 9.2.0 | Settings, tests |

There is no agent framework. The loop is short enough to read in one sitting, and that is the point.

## Known limitations

- **Gemini's free tier is small and slow.** It allowed 20 requests per day for this model when tested, about 10 questions that need a tool. Single requests took 4 to 55 seconds.
- **Search matches words, not meaning.** It does not understand synonyms. Only unaccented Latin letters and digits are indexed, so notes in Hindi, for example, cannot be found.
- **GitHub files:** default branch only, one file at a time, first 40,000 bytes. GitHub allows 60 requests per hour without a login, and a missing file costs two.
- **Long chats** send their whole history each time. `/new` resets it.
- **Platform:** tested on Windows 11 with Python 3.12 only. The Claude Desktop script is for Windows.

## Roadmap

Planned, not built yet:

- [ ] Complete the evaluation and publish the score
- [ ] Confirm the server inside Claude Desktop
- [ ] Optional read-only GitHub token for a higher rate limit
- [ ] Branch or tag selection, and reading long files in parts
- [ ] Hybrid search with embeddings, if the notes outgrow keyword search
- [ ] Streamable HTTP transport, so the server can run remotely with authorization

## Documentation

- [Architecture](docs/architecture.md): modules, message flow, errors, design decisions
- [Setup](docs/setup.md): Windows installation, Claude Desktop, troubleshooting
- [Research notes](docs/research-notes.md): sources, and what testing revealed about the APIs

## License

No license has been chosen yet, so default copyright applies.
