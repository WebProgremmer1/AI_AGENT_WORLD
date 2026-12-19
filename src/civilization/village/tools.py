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
        "stone": {"type": "integer", "description": "0 or more"},
        "food": {"type": "integer", "description": "0 or more"},
        "wood": {"type": "integer", "description": "0 or more"},
        "tools": {"type": "integer", "description": "0 or more"},
    },
    "required": ["food", "wood", "tools", "stone"],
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
    if name.endswith("_trade"):
        properties["message"] = _string("Optional accompanying message. Use empty string for none.")
    properties["previous_goal_status"] = {
        "type": "string",
        "enum": ["achieved", "abandoned", "revised"],
        "description": "How you assess the previous goal if changing it. Otherwise use revised.",
    }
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
        "propose_contract",
        "Promise to deliver goods later. The other citizen must accept. "
        "An advance is paid on acceptance. Use zeros for no advance.",
        recipient_id=_string("Citizen id"),
        delivery=ITEMS_SCHEMA,
        advance=ITEMS_SCHEMA,
        due_tick=_integer("Absolute tick, at least 2 ticks and at most 10 days ahead."),
    ),
    _tool(
        "answer_contract",
        "Accept or decline. Stand near the proposer to pay an advance.",
        contract_id=_string("Agreement id"),
        accept={"type": "boolean"},
    ),
    _tool(
        "deliver",
        "Fulfil an active promise near its recipient by the due tick.",
        contract_id=_string("Agreement id"),
    ),
    _tool("contribute", "Leave food in the public pantry at market.", food=_integer("1 to 20")),
    _tool(
        "vote",
        "Vote once during the current forest ballot.",
        limit=_integer("1 to 5 wood"),
        day=_integer("Current day"),
    ),
    _tool("repair", "Reopen the storm-damaged workshop at its door with 1 stone or 2 wood."),
    _tool("quarry", "Collect 1 stone at the quarry door for 10 energy."),
    _tool(
        "train",
        "Change job after training at its workplace, if training is available.",
        occupation=_string("New job name"),
    ),
    _tool("draw_ration", "Take your daily ration of food from your group's store, at its door."),
    _tool(
        "deposit",
        "Put food into your group's store, at its door.",
        food=_integer("Food to deposit, 1 or more."),
    ),
    _tool(
        "ask_for_help",
        "Ask one villager for food. They decide whether to help; if they do not answer by "
        "the end of tomorrow it counts as a refusal. You may have one open request at a time.",
        to=_string("Citizen id."),
        food=_integer("Food you ask for, 1 to 3."),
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
    status = args.pop("previous_goal_status", "revised")
    action = _ACTION.validate_python({**args, "type": call.name}, strict=True, extra="forbid")
    return Decision(
        action=action, current_goal=goal or None, summary=summary, previous_goal_status=status
    )


GATHER_WOOD_TOOL = _tool("gather_wood", "Gather a small load of building wood at your forest.")

BUILD_TOOL = _tool(
    "build", "Build a surveyed site once you are standing there.", site=_string("Surveyed site ID.")
)


SURVIVAL_TOOLS = [
    _tool(
        "stock_firewood",
        "Stack wood you carry on the woodpile of the house you sleep in. Houses burn it each "
        "cold morning to keep warm. Stand at that house's door.",
        wood=_integer("Wood to stack, 1 to 20."),
    ),
    _tool(
        "repair_home",
        "Mend a house in poor repair at its door. A damaged house loses heat and burns more "
        "wood. Uses wood from your inventory; takes a few ticks.",
        house_id=_string("Id of the house."),
    ),
    _tool(
        "insulate_home",
        "Insulate a house in good repair at its door so it needs less firewood. Uses wood.",
        house_id=_string("Id of the house."),
    ),
    _tool(
        "preserve",
        "Smoke fresh food over the fire at the house you sleep in. Preserved food keeps far "
        "longer. Uses 1 wood per batch.",
        food=_integer("Fresh food to preserve, 1 to 4."),
    ),
    _tool(
        "prepare_medicine",
        "Healers only: gather herbs at your settlement's forest and prepare 1 medicine. "
        "No herbs grow in winter.",
    ),
    _tool(
        "treat",
        "Healers only: use 1 medicine to treat a sick villager next to you.",
        patient_id=_string("Citizen id."),
    ),
    _tool(
        "care",
        "Sit with a sick villager next to you. You bring them a meal if they have no food "
        "and you have some.",
        patient_id=_string("Citizen id."),
    ),
]


CONTACT_RESPONSE_TOOL = _tool(
    "contact_response",
    "Respond to a nearby visitor, or tell nearby neighbours about a visitor you encountered.",
    choice={"type": "string", "enum": ["greet", "observe", "threaten", "warn", "leave"]},
    visitor=_string("Known visitor ID from your first-contact information."),
)


CLAN_DIPLOMACY_TOOL = _tool(
    "clan_diplomacy",
    "Choose one of your currently available clan diplomatic actions.",
    choice={
        "type": "string",
        "enum": ["demand", "reject", "declare", "peace", "accept", "ceasefire", "contest"],
    },
)


CLAN_STATEMENT_TOOL = _tool(
    "clan_statement",
    "Choose one of the listed statements about a reported incident.",
    incident=_integer("Incident number from your list."),
    statement={"type": "string", "enum": ["accuse", "suspect", "testify", "mislead", "withhold"]},
)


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
