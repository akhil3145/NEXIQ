"""LLM provider layer. Everything specific to Gemini lives in this file.

To add another provider, write a class with the methods of `Conversation` and
build it in `agent.py`. The MCP server and the agent loop do not change.
"""

import asyncio
import logging
from dataclasses import dataclass
from typing import Any, Protocol

import httpx2
from google import genai
from google.genai import types

logger = logging.getLogger(__name__)

# Generous, because measured waits on the free tier went from 4 to 55 seconds.
REQUEST_TIMEOUT_SECONDS = 180.0


class LLMError(Exception):
    """The model could not be used. The message is safe to show to the user."""


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    input_schema: dict[str, Any]


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: Any  # model output, so the agent must check that it is an object


@dataclass(frozen=True)
class ToolOutput:
    call_id: str
    name: str
    text: str
    is_error: bool


@dataclass(frozen=True)
class ModelTurn:
    text: str = ""
    tool_calls: tuple[ToolCall, ...] = ()
    reasoning: str = ""  # short summary from the provider, when it offers one
    truncated: bool = False


class Conversation(Protocol):
    async def send(self, message: str | list[ToolOutput]) -> ModelTurn:
        """Send a user message, or the results of the last tool calls."""
        ...

    def checkpoint(self) -> int: ...

    def rollback(self, checkpoint: int) -> None:
        """Forget everything after `checkpoint`, e.g. a question that failed halfway."""
        ...


def gemini_client(api_key: str) -> genai.Client:
    """A client that retries short outages but reports a rate limit at once.

    By default the SDK also retries HTTP 429 and waits as long as Google asks. For a
    used-up daily quota that is many hours.
    """
    retries = types.HttpRetryOptions(http_status_codes=[408, 500, 502, 503, 504])
    return genai.Client(api_key=api_key, http_options=types.HttpOptions(retry_options=retries))


class GeminiConversation:
    """A Gemini conversation through the Interactions API.

    `store=False` keeps the history on this side instead of on Google's servers,
    so each request carries the whole history, including the model's own steps.
    """

    def __init__(
        self, client: genai.Client, model: str, system_instruction: str, tools: list[ToolSpec]
    ) -> None:
        self._client = client
        self._model = model
        self._system_instruction = system_instruction
        self._tools = [
            {
                "type": "function",
                "name": tool.name,
                "description": tool.description,
                "parameters": tool.input_schema,
            }
            for tool in tools
        ]
        self._history: list[dict[str, Any]] = []

    def checkpoint(self) -> int:
        return len(self._history)

    def rollback(self, checkpoint: int) -> None:
        del self._history[checkpoint:]

    async def send(self, message: str | list[ToolOutput]) -> ModelTurn:
        pending = self._to_steps(message)
        try:
            # The SDK's own limit does not cover its waits between retries, and after a
            # rate-limit response it waits as long as Google asks, with no maximum.
            async with asyncio.timeout(REQUEST_TIMEOUT_SECONDS):
                interaction = await self._client.aio.interactions.create(
                    model=self._model,
                    store=False,
                    system_instruction=self._system_instruction,
                    tools=self._tools,
                    generation_config={"thinking_summaries": "auto"},
                    input=self._history + pending,
                    timeout=REQUEST_TIMEOUT_SECONDS,
                )
        except Exception as exc:  # the SDK's error classes are in a private module
            raise _to_llm_error(exc, self._model) from exc

        if interaction.status in ("failed", "cancelled", "budget_exceeded"):
            details = "; ".join(e.message for e in interaction.errors or [] if e.message)
            raise LLMError(f"Gemini did not finish the request ({interaction.status}). {details}".strip())

        steps = interaction.steps or []
        turn = ModelTurn(
            text=(interaction.output_text or "").strip(),
            tool_calls=tuple(
                ToolCall(s.id, s.name, s.arguments) for s in steps if s.type == "function_call"
            ),
            reasoning=" ".join(
                block.text.strip()
                for s in steps
                if s.type == "thought"
                for block in s.summary or []
                if block.type == "text" and block.text
            ),
            truncated=interaction.status == "incomplete",
        )
        if turn.text or turn.tool_calls:  # an empty turn is not kept, so it can be retried
            self._history += pending
            self._history += [step.model_dump() for step in steps]
        return turn

    @staticmethod
    def _to_steps(message: str | list[ToolOutput]) -> list[dict[str, Any]]:
        if isinstance(message, str):
            return [{"type": "user_input", "content": [{"type": "text", "text": message}]}]
        return [
            {
                "type": "function_result",
                "call_id": output.call_id,
                "name": output.name,
                "is_error": output.is_error,
                "result": [{"type": "text", "text": output.text}],
            }
            for output in message
        ]


def _to_llm_error(exc: Exception, model: str) -> LLMError:
    """Turn an SDK exception into a message that says what to do next."""
    status = getattr(exc, "status_code", None)
    logger.debug("Gemini request failed (status %s): %r", status, exc)
    if status in (401, 403) or "API_KEY_INVALID" in str(exc):
        return LLMError(
            "Gemini rejected the API key. Check GEMINI_API_KEY in your .env file. "
            "A new key can take about a minute to start working."
        )
    if status == 404:
        return LLMError(f"Gemini does not offer the model '{model}'. Check GEMINI_MODEL in .env.")
    if status == 429:
        return LLMError(
            "Gemini's rate limit or quota is used up. A per-minute limit clears within a minute, a "
            "daily one at midnight Pacific time. Your limits: https://aistudio.google.com/rate-limit"
        )
    if status is not None and status >= 500:
        return LLMError(f"Gemini is temporarily unavailable (HTTP {status}). Try again later.")
    if status is not None:
        return LLMError(f"Gemini refused the request (HTTP {status}). Run with --verbose for details.")
    # One level only: the SDK can raise exceptions whose chain loops back on itself.
    cause = exc.__cause__ or exc.__context__
    if isinstance(exc, TimeoutError) or isinstance(cause, httpx2.TimeoutException):
        return LLMError(
            f"Gemini did not answer within {REQUEST_TIMEOUT_SECONDS:.0f} seconds. It may be busy, or "
            "your rate limit may be used up. Try again later. Your limits: "
            "https://aistudio.google.com/rate-limit"
        )
    if isinstance(cause, httpx2.TransportError):
        return LLMError("Could not reach Gemini. Check your internet connection.")
    return LLMError(f"The Gemini request failed ({type(exc).__name__}). Run with --verbose for details.")
