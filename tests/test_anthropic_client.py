"""The Anthropic adapter's translation, tested with a stand-in SDK object."""

from types import SimpleNamespace

from civilization.llm.anthropic_client import (
    AnthropicClient,
    from_anthropic_response,
    to_anthropic_message,
)
from civilization.llm.types import (
    AssistantMessage,
    ToolCall,
    ToolResult,
    ToolResultsMessage,
    ToolSpec,
    UserMessage,
)


class Block(SimpleNamespace):
    def to_dict(self):
        return dict(self.__dict__)


def fake_response():
    return SimpleNamespace(
        content=[
            Block(type="thinking", thinking="", signature="sig"),
            Block(type="text", text="Going to the farm."),
            Block(type="tool_use", id="tu_1", name="move", input={"to": "farm", "thought": "x"}),
        ],
        stop_reason="tool_use",
        usage=SimpleNamespace(
            input_tokens=120,
            output_tokens=30,
            cache_read_input_tokens=80,
            cache_creation_input_tokens=0,
        ),
    )


class FakeSDK:
    def __init__(self):
        self.calls = []
        create = self._create
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=create))
        self.messages = SimpleNamespace(create=create)

    def _create(self, **kwargs):
        self.calls.append(kwargs)
        return fake_response()


TOOL = ToolSpec(
    name="move",
    description="Walk",
    parameters={"type": "object", "properties": {}, "required": [], "additionalProperties": False},
)


def test_request_shape():
    sdk = FakeSDK()
    client = AnthropicClient(model="claude-opus-5-5", effort="low", sdk_client=sdk)
    response = client.complete("You are Ada.", [UserMessage(content="Hi")], tools=[TOOL])
    [request] = sdk.calls
    assert request["model"] == "claude-opus-5-5"
    assert request["output_config"] == {"effort": "low"}
    assert request["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert request["tools"][0]["strict"] is True
    assert request["fallbacks"] == "default"
    assert "tool_choice" not in request  # forcing a tool is rejected on current models
    assert response.tool_calls == [
        ToolCall(id="tu_1", name="move", arguments={"to": "farm", "thought": "x"})
    ]


def test_fallbacks_can_be_disabled():
    sdk = FakeSDK()
    AnthropicClient(use_fallbacks=False, sdk_client=sdk).complete("s", [UserMessage(content="x")])
    assert "fallbacks" not in sdk.calls[0]
    assert "tools" not in sdk.calls[0]


def test_response_parsing():
    parsed = from_anthropic_response(fake_response())
    assert parsed.text == "Going to the farm."
    assert parsed.stop_reason == "tool_use"
    assert parsed.usage.cache_read_tokens == 80
    assert parsed.provider_payload[0]["type"] == "thinking"  # kept for replay


def test_assistant_payload_is_replayed_unchanged():
    payload = [{"type": "thinking", "thinking": "", "signature": "sig"}]
    message = to_anthropic_message(AssistantMessage(text="ignored", provider_payload=payload))
    assert message == {"role": "assistant", "content": payload}


def test_tool_results_become_user_tool_result_blocks():
    message = to_anthropic_message(
        ToolResultsMessage(results=[ToolResult(call_id="tu_1", content="bad", is_error=True)])
    )
    assert message["role"] == "user"
    assert message["content"][0] == {
        "type": "tool_result",
        "tool_use_id": "tu_1",
        "content": "bad",
        "is_error": True,
    }
