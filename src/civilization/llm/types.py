"""Provider-neutral LLM types.

The rest of the code talks to LLMs only through these models and the
`LLMClient` protocol. Each provider adapter (e.g. `anthropic_client.py`)
translates them to and from its own SDK, so the provider stays replaceable.
"""

from typing import Any, Literal, Protocol

from pydantic import BaseModel, Field


class ToolSpec(BaseModel):
    """A tool the model may call. `parameters` is a JSON Schema object."""

    name: str
    description: str
    parameters: dict[str, Any]


class ToolCall(BaseModel):
    id: str
    name: str
    arguments: dict[str, Any]


class ToolResult(BaseModel):
    call_id: str
    content: str
    is_error: bool = False


class Usage(BaseModel):
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0

    def __add__(self, other: "Usage") -> "Usage":
        return Usage(
            input_tokens=self.input_tokens + other.input_tokens,
            output_tokens=self.output_tokens + other.output_tokens,
            cache_read_tokens=self.cache_read_tokens + other.cache_read_tokens,
            cache_write_tokens=self.cache_write_tokens + other.cache_write_tokens,
        )


class UserMessage(BaseModel):
    role: Literal["user"] = "user"
    content: str


class AssistantMessage(BaseModel):
    role: Literal["assistant"] = "assistant"
    text: str = ""
    tool_calls: list[ToolCall] = Field(default_factory=list)
    # The provider's raw content blocks (e.g. thinking blocks), replayed
    # unchanged when the conversation continues. Opaque to everyone else.
    provider_payload: Any = None


class ToolResultsMessage(BaseModel):
    role: Literal["tool_results"] = "tool_results"
    results: list[ToolResult]


Message = UserMessage | AssistantMessage | ToolResultsMessage

StopReason = Literal["end_turn", "tool_use", "max_tokens", "refusal", "other"]


class LLMResponse(BaseModel):
    text: str = ""
    tool_calls: list[ToolCall] = Field(default_factory=list)
    stop_reason: StopReason = "end_turn"
    usage: Usage = Field(default_factory=Usage)
    provider_payload: Any = None

    def as_message(self) -> AssistantMessage:
        return AssistantMessage(
            text=self.text, tool_calls=self.tool_calls, provider_payload=self.provider_payload
        )


class LLMError(Exception):
    """A failed LLM call. `fatal` errors (bad credentials) should stop the run."""

    def __init__(self, message: str, fatal: bool = False) -> None:
        super().__init__(message)
        self.fatal = fatal


class LLMClient(Protocol):
    def complete(
        self,
        system: str,
        messages: list[Message],
        tools: list[ToolSpec] | None = None,
        max_tokens: int = 4096,
    ) -> LLMResponse: ...
