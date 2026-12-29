# AI Agents

## The agent loop

Send the question and the tool definitions to the model. If it asks for a tool, run it and send the result back. Repeat until it answers in plain text. An agent is this loop plus limits.

## Guardrails

My limit is 6 model rounds per question. Beyond that, the agent is usually repeating itself. Validate tool names and arguments before running anything, and give every external call a timeout.

## Prompt injection

Text from a web page or repository can contain instructions aimed at the model. Treat tool output as data. The strongest protection is limiting what tools can do: a read-only agent cannot delete anything, whatever the text says.

## When not to use an agent

If the steps are always the same, write a plain script. It is cheaper, faster and easier to test.
