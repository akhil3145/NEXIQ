# Software Engineering

## Testing

Most tests should be fast and run without a network. Mock the outside world at the HTTP boundary, not inside your own functions. Keep a few real end-to-end checks and label them clearly.

## Code review checklist

1. Does it do what the task asked?
2. What happens with empty, huge or malformed input?
3. Are errors handled, or hidden?
4. Could a new team member understand it?

## Git habits

Small commits, each with one purpose. I write commit subjects in the imperative and keep them under 50 characters. Secrets never go into a repository; if one does, rotate it, because deleting the commit is not enough.

## Error handling

Fail loudly at startup and gracefully at runtime. An error message should say what went wrong and what the user can do next.
