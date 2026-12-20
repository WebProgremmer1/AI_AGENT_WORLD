"""The tools an LLM agent can call, and the bridge from tool calls to Actions.

Action tools have the same names as action kinds. A call is turned into a
typed Action by Pydantic. That parse is the first gate for untrusted model
output; the engine's `validate` (the world rules) is the second.
"""

from typing import Any

from pydantic import TypeAdapter

from civilization.actions import Action
from civilization.llm.types import ToolSpec

_ACTION_ADAPTER: TypeAdapter[Action] = TypeAdapter(Action)

THOUGHT = {
    "type": "string",
    "description": "One short sentence: why you are doing this (private, for your diary).",
}


def _schema(**properties: dict[str, Any]) -> dict[str, Any]:
    """A strict-mode schema: every property required, no extra keys."""
    props = {**properties, "thought": THOUGHT}
    return {
        "type": "object",
        "properties": props,
        "required": list(props),
        "additionalProperties": False,
    }


def _string(description: str) -> dict[str, Any]:
    return {"type": "string", "description": description}


def _integer(description: str) -> dict[str, Any]:
    return {"type": "integer", "description": description}


ACTION_TOOLS: list[ToolSpec] = [
    ToolSpec(
        name="move",
        description="Walk to an adjacent location. Costs energy.",
        parameters=_schema(to=_string("Name of an adjacent location.")),
    ),
    ToolSpec(
        name="gather",
        description="Collect one unit of a resource available at your location.",
        parameters=_schema(item=_string("Resource name, e.g. food.")),
    ),
    ToolSpec(
        name="consume",
        description="Eat one edible item from your inventory to restore satiety.",
        parameters=_schema(item=_string("Item name from your inventory.")),
    ),
    ToolSpec(
        name="rest",
        description="Rest for this turn to restore energy.",
        parameters=_schema(),
    ),
    ToolSpec(
        name="wait",
        description="Do nothing this turn.",
        parameters=_schema(),
    ),
    ToolSpec(
        name="say",
        description=(
            "Say something to one person at your location. They hear it next tick. "
            "Use it to ask, offer, agree, warn or just chat (max 280 characters)."
        ),
        parameters=_schema(
            to=_string("The id of a person at your location."),
            message=_string("What you say."),
        ),
    ),
    ToolSpec(
        name="craft",
        description="Turn ingredients from your inventory into a better item using a recipe.",
        parameters=_schema(recipe=_string("Recipe name.")),
    ),
    ToolSpec(
        name="give",
        description="Give items to a person at your location, expecting nothing back.",
        parameters=_schema(
            to=_string("The id of a person at your location."),
            item=_string("Item name."),
            qty=_integer("How many (at least 1)."),
        ),
    ),
    ToolSpec(
        name="offer_trade",
        description=(
            "Propose a barter to a person at your location. They can accept or decline "
            "on their next turn; the offer expires after a few ticks."
        ),
        parameters=_schema(
            to=_string("The id of a person at your location."),
            give_item=_string("What you give."),
            give_qty=_integer("How many you give."),
            want_item=_string("What you want in return."),
            want_qty=_integer("How many you want."),
        ),
    ),
    ToolSpec(
        name="respond_trade",
        description="Accept or decline a trade offer someone made to you.",
        parameters=_schema(
            offer_id=_string("The offer id, e.g. o3."),
            accept={"type": "boolean", "description": "true to accept, false to decline."},
        ),
    ),
]

ACTION_TOOL_NAMES = {tool.name for tool in ACTION_TOOLS}

# An information tool: it does not end the turn. Its result goes back to the
# model, which then decides (possibly calling more tools) before acting.
RECALL_TOOL = ToolSpec(
    name="recall",
    description=(
        "Search your memory before acting, e.g. 'who has wood' or 'what did Bram promise'. "
        "Returns your most relevant memories. Does not use up your turn."
    ),
    parameters={
        "type": "object",
        "properties": {"query": _string("What you want to remember.")},
        "required": ["query"],
        "additionalProperties": False,
    },
)


def parse_action_call(name: str, arguments: dict[str, Any]) -> Action:
    """Turn a tool call into a typed Action. Raises pydantic.ValidationError."""
    return _ACTION_ADAPTER.validate_python({**arguments, "kind": name})
