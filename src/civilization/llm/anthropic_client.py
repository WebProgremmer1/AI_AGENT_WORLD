"""Anthropic adapter: the only module that imports the Anthropic SDK.

Translates the neutral types in `llm.types` to Messages API requests and back.
"""

from typing import Any

import anthropic
from anthropic.types import Message as SDKMessage
from anthropic.types.beta import BetaMessage

from civilization.llm.types import (
    AssistantMessage,
    LLMError,
    LLMResponse,
    Message,
    StopReason,
    ToolCall,
    ToolResultsMessage,
    ToolSpec,
    Usage,
    UserMessage,
)

DEFAULT_MODEL = "claude-opus-5-5"
FALLBACK_BETA = "server-side-fallback-2026-07-01"

_STOP_REASONS: dict[str, StopReason] = {
    "end_turn": "end_turn",
    "tool_use": "tool_use",
    "max_tokens": "max_tokens",
    "refusal": "refusal",
}


class AnthropicClient:
    def __init__(
        self,
        model: str = DEFAULT_MODEL,
        effort: str = "low",
        use_fallbacks: bool = True,
        sdk_client: anthropic.Anthropic | None = None,
    ) -> None:
        self.model = model
        self.effort = effort
        self.use_fallbacks = use_fallbacks
        # Credentials come from the environment (ANTHROPIC_API_KEY or `ant auth login`).
        self._sdk = (
            sdk_client
            if sdk_client is not None
            else anthropic.Anthropic(timeout=45.0, max_retries=1)
        )

    def complete(
        self,
        system: str,
        messages: list[Message],
        tools: list[ToolSpec] | None = None,
        max_tokens: int = 4096,
    ) -> LLMResponse:
        request: dict[str, Any] = {
            "model": self.model,
            "max_tokens": max_tokens,
            # The system prompt is stable for an agent across ticks, so cache it.
            "system": [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
            "messages": [to_anthropic_message(m) for m in messages],
            "output_config": {"effort": self.effort},
        }
        if tools:
            # Strict mode guarantees tool inputs match the schema. tool_choice
            # stays "auto" (forcing a tool is rejected on current models), so
            # the prompt tells the model to call exactly one action tool.
            request["tools"] = [
                {
                    "name": t.name,
                    "description": t.description,
                    "input_schema": t.parameters,
                    "strict": True,
                }
                for t in tools
            ]
        try:
            if self.use_fallbacks:
                # If a safety classifier declines, the API retries on a fallback model.
                response = self._sdk.beta.messages.create(
                    betas=[FALLBACK_BETA], fallbacks="default", **request
                )
            else:
                response = self._sdk.messages.create(**request)
        except anthropic.AuthenticationError as error:
            raise LLMError("authentication failed", fatal=True) from error
        except anthropic.PermissionDeniedError as error:
            raise LLMError("permission denied", fatal=True) from error
        except anthropic.NotFoundError as error:
            raise LLMError("model or endpoint not found", fatal=True) from error
        except anthropic.RateLimitError as error:
            raise LLMError("rate limited after retries") from error
        except anthropic.APIStatusError as error:
            raise LLMError(f"API error {error.status_code}") from error
        except anthropic.APIConnectionError as error:
            raise LLMError("network error") from error
        return from_anthropic_response(response)


def to_anthropic_message(message: Message) -> dict[str, Any]:
    match message:
        case UserMessage(content=content):
            return {"role": "user", "content": content}
        case AssistantMessage(provider_payload=payload) if payload is not None:
            return {"role": "assistant", "content": payload}  # replay blocks unchanged
        case AssistantMessage(text=text, tool_calls=calls):
            blocks: list[dict[str, Any]] = [{"type": "text", "text": text}] if text else []
            blocks += [
                {"type": "tool_use", "id": c.id, "name": c.name, "input": c.arguments}
                for c in calls
            ]
            return {"role": "assistant", "content": blocks}
        case ToolResultsMessage(results=results):
            return {
                "role": "user",
                "content": [
                    {
                        "type": "tool_result",
                        "tool_use_id": r.call_id,
                        "content": r.content,
                        "is_error": r.is_error,
                    }
                    for r in results
                ],
            }
    raise TypeError(f"unknown message type: {message!r}")


def from_anthropic_response(response: SDKMessage | BetaMessage) -> LLMResponse:
    texts: list[str] = []
    calls: list[ToolCall] = []
    for block in response.content:
        if block.type == "text":
            texts.append(block.text)
        elif block.type == "tool_use":
            calls.append(ToolCall(id=block.id, name=block.name, arguments=dict(block.input)))
    usage = response.usage
    return LLMResponse(
        text="\n".join(texts),
        tool_calls=calls,
        stop_reason=_STOP_REASONS.get(response.stop_reason, "other"),
        usage=Usage(
            input_tokens=usage.input_tokens or 0,
            output_tokens=usage.output_tokens or 0,
            cache_read_tokens=getattr(usage, "cache_read_input_tokens", 0) or 0,
            cache_write_tokens=getattr(usage, "cache_creation_input_tokens", 0) or 0,
        ),
        provider_payload=[block.to_dict() for block in response.content],
    )
