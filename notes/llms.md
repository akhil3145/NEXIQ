# Large Language Models

## Tokens and context window

A token is about four characters of English text. The context window is the total number of tokens the model can read and write in one request. A long context costs more and can hide the relevant passage in the middle.

## Temperature

Temperature controls how random sampling is. I use 0.2 for extraction and factual answers, and 0.8 for brainstorming.

## Attention

Self-attention lets every token look at the other tokens and weigh how relevant each one is. Queries are compared with keys, and the result weights the values. Multi-head attention runs several of these in parallel.

## Hallucination

A model produces likely text, not verified facts. Ways to reduce it: ground answers in retrieved sources, ask for citations, and allow the answer "I don't know".

## Fine-tuning or RAG

Use RAG when knowledge changes often or must be cited. Use fine-tuning to change style, format or behaviour. Try prompting first, because it is the cheapest to change.
