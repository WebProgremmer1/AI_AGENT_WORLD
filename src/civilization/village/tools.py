"""The village actions as LLM tools, and the bridge from a tool call to a typed Decision.

Every tool also asks for `current_goal` and `decision_summary`, so one call carries the whole
decision contract (spec §5). Parsing with Pydantic is the first gate for untrusted model
output; the engine's `validate` (the world rules) is the second.
"""

from typing import Any

from pydantic import TypeAdapter

from civilization.llm.types import ToolCall, ToolSpec
from civilization.village.actions import Action, Decision

_ACTION: TypeAdapter[Action] = TypeAdapter(Action)

ITEMS_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "food": {"type": "integer", "description": "0 or more"},
        "wood": {"type": "integer", "description": "0 or more"},
        "tools": {"type": "integer", "description": "0 or more"},
    },
    "required": ["food", "wood", "tools"],
    "additionalProperties": False,
}
GOAL = {
    "type": "string",
    "description": "Your current goal after this decision, in one short sentence. "
    "Repeat your current goal to keep it.",
}
SUMMARY = {
    "type": "string",
    "description": "One or two short sentences explaining this decision. "
    "Observers of the village can read it.",
}


def _string(description: str) -> dict[str, Any]:
    return {"type": "string", "description": description}


def _integer(description: str) -> dict[str, Any]:
    return {"type": "integer", "description": description}


def _tool(name: str, description: str, **properties: dict[str, Any]) -> ToolSpec:
    props = {**properties, "current_goal": GOAL, "decision_summary": SUMMARY}
    return ToolSpec(
        name=name,
        description=description,
        parameters={
            "type": "object",
            "properties": props,
            "required": list(props),
            "additionalProperties": False,
        },
    )


ACTION_TOOLS: list[ToolSpec] = [
    _tool(
        "move_to",
        "Walk to a place in the village. You walk one tile per tick; you'll be asked again "
        "when you arrive.",
        destination_id=_string("Id of the place, e.g. 'market' or 'farm'."),
    ),
    _tool(
        "work",
        "Do your occupation's work. You must be at your workplace. Takes 3 ticks. You keep "
        "working automatically until something changes.",
        use_tool={"type": "boolean", "description": "Use a tool if you have one (+2 output)."},
    ),
    _tool("consume", "Eat food now, on top of the daily meal.", amount=_integer("Food to eat.")),
    _tool("rest", "Rest at your home to restore energy.", duration=_integer("Ticks, 1-40.")),
    _tool("wait", "Do nothing for a while.", duration=_integer("Ticks, 1-40.")),
    _tool(
        "send_message",
        "Send a message to any citizen. It arrives next tick. Talking moves no goods.",
        recipient_id=_string("Citizen id."),
        text=_string("What you say, at most 280 characters."),
    ),
    _tool(
        "propose_trade",
        "Make a barter offer. `gives` is what you hand over, `requests` what you want back. "
        "Both must contain at least one item. The other citizen sees it next tick and has "
        "one day to answer. Goods move only if it is accepted while you are next to each other.",
        recipient_id=_string("Citizen id."),
        gives=ITEMS_SCHEMA,
        requests=ITEMS_SCHEMA,
    ),
    _tool(
        "accept_trade",
        "Accept an offer made to you. Works only when you stand on the same or a neighbouring "
        "tile as the proposer and both of you still have the goods.",
        offer_id=_string("The offer id, e.g. 'offer-3'."),
    ),
    _tool("reject_trade", "Turn down an offer made to you.", offer_id=_string("The offer id.")),
    _tool(
        "counter_trade",
        "Reply to an offer made to you with your own terms. This closes their offer and sends "
        "them a new one from you.",
        offer_id=_string("The offer you are answering."),
        gives=ITEMS_SCHEMA,
        requests=ITEMS_SCHEMA,
    ),
    _tool(
        "cancel_trade", "Withdraw one of your own pending offers.", offer_id=_string("Offer id.")
    ),
    _tool(
        "give_gift",
        "Give goods to someone next to you, asking nothing in return.",
        recipient_id=_string("Citizen id."),
        items=ITEMS_SCHEMA,
    ),
]
ACTION_TOOL_NAMES = {t.name for t in ACTION_TOOLS}


def parse_decision(call: ToolCall) -> Decision:
    """Turn a tool call into a Decision. Raises pydantic.ValidationError on bad arguments."""
    args = dict(call.arguments)
    goal = str(args.pop("current_goal", "") or "").strip()
    summary = str(args.pop("decision_summary", "") or "").strip()[:300]
    action = _ACTION.validate_python({"type": call.name, **args})
    return Decision(action=action, current_goal=goal or None, summary=summary)


BELIEF_TOOL = ToolSpec(
    name="record_beliefs",
    description="Record up to 3 short beliefs you have formed from today's memories. "
    "Each must cite the memory IDs it is based on. Beliefs are your own conclusions.",
    parameters={
        "type": "object",
        "properties": {
            "beliefs": {
                "type": "array",
                "maxItems": 3,
                "items": {
                    "type": "object",
                    "properties": {
                        "content": _string("The belief, in one short sentence."),
                        "source_memory_ids": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "IDs like mem-12 of the memories it is based on.",
                        },
                    },
                    "required": ["content", "source_memory_ids"],
                    "additionalProperties": False,
                },
            }
        },
        "required": ["beliefs"],
        "additionalProperties": False,
    },
)
