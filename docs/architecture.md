# Architecture

## Who does what

A question such as "What chunk size do I use for RAG?" passes through three parts:

1. **The LLM decides.** It sees the question and a list of tool descriptions, and replies with a request: call `search_notes` with `{"query": "RAG chunk size"}`. It cannot run anything itself.
2. **The MCP client carries.** It sends the request to the server and brings the result back. It does not know what the tool does.
3. **The MCP server does the work.** It validates the arguments, searches the notes and returns the result. It does not know which model asked, or why.

Because the server knows nothing about its caller, the Python agent with Gemini and Claude Desktop with Claude can use the same file.

## One question, step by step

```mermaid
sequenceDiagram
    actor U as User
    participant A as agent.py
    participant G as Gemini
    participant S as server.py

    A->>S: start process, connect (stdio)
    A->>S: tools/list
    S-->>A: names, descriptions, JSON Schemas
    U->>A: question
    loop at most 6 rounds
        A->>G: history + tool definitions
        alt the model wants tools
            G-->>A: function_call (id, name, arguments)
            A->>A: check name and arguments
            A->>S: tools/call
            S-->>A: result, or an error the model can read
            A->>A: add function_result with the same id
        else the model answers
            G-->>A: text
        end
    end
    A-->>U: answer
```

## Modules

| File | Knows about | Does not know about |
|---|---|---|
| `server.py` | MCP, the two tools | LLMs, the agent, API keys |
| `notes_search.py` | Markdown, ranking | MCP messages, GitHub |
| `github_reader.py` | GitHub's API, input validation | MCP messages, notes |
| `agent.py` | The MCP client, the loop, the terminal | Which tools exist, Gemini's formats |
| `llm.py` | Gemini | MCP |

`agent.py` talks to the LLM through a small interface, `Conversation`: `send`, `checkpoint`, `rollback`. Another provider needs one class with these methods, and one changed line in `open_agent()`. The tests use the same interface to script the LLM.

## Errors

| What happened | Who sees it | What follows |
|---|---|---|
| Bad arguments, missing file, rate limit | The model, as a result with an error flag | It can retry or explain |
| Unknown tool, arguments that are not an object, too many calls | The model, from the agent | Same |
| A bug inside a tool | The model gets a generic message, the log gets the details | The server keeps running |
| Gemini unavailable, bad key, quota | The user | The question ends and the conversation is rolled back |
| The server process stopped | The user | The agent has to be restarted |
| Round limit, two empty replies, cut-off tool call | The user | The question ends and the conversation is rolled back |

The rule: if the model could have avoided the error, the model gets to see it.

## Decisions

**Why stdio?** Both clients run on the same computer as the server. There is no port to open and no login to manage. HTTP would be needed for a remote server.

**Why BM25 and not embeddings?** There are seven short notes. BM25 needs no model, no index and no extra package, and its ranking can be explained. Embeddings would find synonyms, which matters for a larger collection.

**Why the GitHub API and not raw.githubusercontent.com?** The API is documented, reports rate limits in headers, and lets the tool tell a missing file from a missing repository. The price is the limit of 60 requests per hour.

**Why keep the conversation on this side?** Gemini can store it (`store=true`), but sending it each time makes rollback simple and leaves no stored conversation to manage. The model's own steps are sent back unchanged, as the API requires.

**Why read-only tools?** Text from a repository can try to give the model orders. A model that can only read has little to misuse.

**Why does the server not get the API key?** It does not need it. The SDK passes only a short list of safe environment variables to the child process, and the server never reads `.env`.
