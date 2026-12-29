# Model Context Protocol (MCP)

## Why it exists

Without a standard, M applications and N tools need M × N custom integrations. With MCP each application implements one client and each tool one server, so it becomes M + N.

## Roles

- The host is the application the user talks to, such as Claude Desktop.
- The client lives inside the host and holds one connection to one server.
- The server exposes tools, resources and prompts.

The model never runs a tool. It asks for a call, and the client executes it.

## stdio transport

The client starts the server as a child process. Messages are JSON-RPC, one per line, over stdin and stdout. A stray `print()` in the server can corrupt the stream, so all logging goes to stderr.

## Tool errors

A failed tool call is returned as a normal result with an error flag. The model can read the message and try again with better arguments. Protocol errors are for requests that are invalid as a whole.
