# Demo recording plan

About three minutes. Record it only after the agent and Claude Desktop both work on camera. Close `.env` and hide notifications first.

| Time | Show | Say |
|---|---|---|
| 0:00 | The diagram in the README | One server, two clients. The model chooses, the client carries, the server works |
| 0:25 | `server.py` | Two tools. The type hints are the schema |
| 0:45 | `agent.py "What chunk size do my notes recommend for RAG?"` | The agent asked the server for its tools. Point at the `[tool]` line |
| 1:10 | A question that needs both tools | The model combines two sources |
| 1:35 | A repository that does not exist | The error goes back to the model, which explains it |
| 1:55 | Claude Desktop, same notes question | A different host and model, the same `server.py` |
| 2:25 | `git log --oneline -- server.py` | The server was not changed for the second client |
| 2:40 | `pytest`, then the evaluation summary | Give the real score and one limitation |

If something fails while recording, keep it or record again. Do not edit in a result that did not happen.
