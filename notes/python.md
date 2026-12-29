# Python

## Virtual environments

Every project gets its own `.venv` in the project folder. Never install project packages into the global interpreter. On Windows the interpreter is `.venv\Scripts\python.exe`, and calling it by full path avoids having to activate anything.

## Async rules I follow

Use `async def` for network calls and plain functions for CPU work. Never call a blocking function such as `time.sleep` or `requests.get` inside a coroutine, because it stops every other task on the event loop. My default HTTP timeout is 10 seconds.

## Type hints

Type hints are documentation that tools can check. Pydantic turns them into runtime validation, and the MCP SDK turns them into the JSON Schema that a model sees.

## Common mistakes

- Mutable default arguments such as `def f(items=[])` are shared between calls.
- `except Exception: pass` hides real bugs. Catch the narrowest exception and log it.
- Comparing to `None` with `==` instead of `is`.
