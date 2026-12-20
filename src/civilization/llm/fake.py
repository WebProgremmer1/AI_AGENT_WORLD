"""A scripted LLM for tests and offline runs. Never touches the network."""

from collections.abc import Callable

from civilization.llm.types import LLMResponse, Message, ToolCall, ToolSpec

Responder = Callable[[str, list[Message], list[ToolSpec] | None], LLMResponse]


class FakeLLMClient:
    """Replays a list of responses, or delegates to a function.

    Every request is recorded in `requests` so tests can inspect prompts.
    """

    def __init__(self, responses: list[LLMResponse] | Responder) -> None:
        self._responses = responses
        self.requests: list[dict] = []

    def complete(
        self,
        system: str,
        messages: list[Message],
        tools: list[ToolSpec] | None = None,
        max_tokens: int = 4096,
    ) -> LLMResponse:
        self.requests.append({"system": system, "messages": list(messages), "tools": tools})
        if callable(self._responses):
            return self._responses(system, messages, tools)
        if not self._responses:
            raise AssertionError("FakeLLMClient ran out of scripted responses")
        return self._responses.pop(0)


def tool_response(name: str, call_id: str = "call_1", **arguments: object) -> LLMResponse:
    """Shorthand for a response that calls one tool."""
    return LLMResponse(
        tool_calls=[ToolCall(id=call_id, name=name, arguments=dict(arguments))],
        stop_reason="tool_use",
    )
