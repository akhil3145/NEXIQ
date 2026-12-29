# Retrieval-Augmented Generation (RAG)

## Pipeline

Split documents into chunks, embed them, and store the vectors. At question time, embed the question, fetch the closest chunks, and pass them to the model with the question.

## Chunking settings

My default chunk size is 400 tokens with an overlap of 60 tokens. Smaller chunks are more precise but lose context. Split at headings first, then paragraphs, and only then by length.

## Hybrid search

Combine keyword search (BM25) with vector search. Keywords catch exact names and error codes; vectors catch paraphrases. I merge the two lists with reciprocal rank fusion, using k = 60.

## Reranking

Retrieve 20 candidates and rerank them down to 5 with a cross-encoder. In my tests this helped more than switching to a larger embedding model.

## Evaluating retrieval

Measure retrieval separately from the final answer. If the right chunk was never retrieved, no prompt can fix the answer. I track recall@5 and mean reciprocal rank.
