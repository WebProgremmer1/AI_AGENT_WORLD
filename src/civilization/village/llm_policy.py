"""An LLM-backed village policy, with a hand-written tool loop (no agent framework).

One decision is one short conversation:
  turn prompt -> model calls a tool -> parse into a Decision -> return it to the engine.
If the model calls no tool, it gets one nudge. If the arguments don't parse, it gets the
error back once to correct them. After that, or when the model is unavailable, declines,
or the call budget is spent, the factory uses the regular village routine.
"""

from collections import deque

from pydantic import BaseModel, ValidationError

from civilization.llm.budget import CallBudget
from civilization.llm.types import (
    LLMClient,
    LLMError,
    Message,
    ToolResult,
    ToolResultsMessage,
    ToolSpec,
    Usage,
    UserMessage,
)
from civilization.village.actions import Decision, Wait
from civilization.village.dilemmas import Dilemma, scripted_answer
from civilization.village.memory import BeliefDraft, ReflectionContext
from civilization.village.observation import Observation
from civilization.village.policy import Policy
from civilization.village.prompts import (
    DILEMMA_SYSTEM,
    dilemma_prompt,
    reflection_prompt,
    reflection_system,
    system_prompt,
    turn_prompt,
)
from civilization.village.tools import (
    ACTION_TOOL_NAMES,
    ACTION_TOOLS,
    BELIEF_TOOL,
    BUILD_TOOL,
    CLAN_DIPLOMACY_TOOL,
    CLAN_STATEMENT_TOOL,
    CONTACT_RESPONSE_TOOL,
    GATHER_WOOD_TOOL,
    SURVIVAL_TOOLS,
    parse_decision,
)

MAX_REASON = 200


def choose_tool(d: Dilemma) -> ToolSpec:
    """The one tool for answering a dilemma: an option id and a one-line reason."""
    return ToolSpec(
        name="choose",
        description="Choose one of the options you were given.",
        parameters={
            "type": "object",
            "properties": {
                "option": {
                    "type": "string",
                    "enum": d.option_ids(),
                    "description": "The id of the option you choose.",
                },
                "reason": {"type": "string", "description": "Why, in one short line."},
            },
            "required": ["option", "reason"],
            "additionalProperties": False,
        },
    )


NO_TOOL_NUDGE = "Please act now by calling exactly one of the tools."
MAX_ATTEMPTS = 2  # the first answer plus one correction


class DecisionTrace(BaseModel):
    """A record of one decision, for debugging. Not shown to other citizens."""

    tick: int
    triggers: list[str]
    prompt: str
    outcome: str
    calls: int = 0
    usage: Usage = Usage()


class VillageLLMPolicy:
    def __init__(
        self,
        client: LLMClient,
        budget: CallBudget | None = None,
        max_tokens: int = 2048,
        keep_traces: int = 30,
        fallback: Policy | None = None,
    ) -> None:
        self.client = client
        self.budget = budget
        self.fallback = fallback
        self.max_tokens = max_tokens
        self.traces: deque[DecisionTrace] = deque(maxlen=keep_traces)

    def decide(self, obs: Observation) -> Decision:
        system = system_prompt(obs)
        prompt = turn_prompt(obs)
        trace = DecisionTrace(tick=obs.tick, triggers=obs.triggers, prompt=prompt, outcome="")
        self.traces.append(trace)
        extra_tools = [BUILD_TOOL] if obs.construction else []
        if obs.building_forest and obs.available.get("gather_wood") == "ready":
            extra_tools.append(GATHER_WOOD_TOOL)
        if obs.clan_statements:
            extra_tools.append(CLAN_STATEMENT_TOOL)
        if obs.clan_diplomacy:
            extra_tools.append(CLAN_DIPLOMACY_TOOL)
        if obs.first_contact and (
            obs.first_contact["nearby_visitors"] or obs.first_contact["unshared_warnings"]
        ):
            extra_tools.append(CONTACT_RESPONSE_TOOL)
        if obs.survival:
            extra_tools.extend(SURVIVAL_TOOLS)
        action_tools = [*ACTION_TOOLS, *extra_tools]
        action_names = ACTION_TOOL_NAMES | {tool.name for tool in extra_tools}
        messages: list[Message] = [UserMessage(content=prompt)]
        for _ in range(MAX_ATTEMPTS):
            if self.budget is not None and not self.budget.try_acquire():
                return self._fallback(obs, trace, "the village's model-call budget is used up")
            try:
                response = self.client.complete(system, messages, action_tools, self.max_tokens)
            except LLMError as err:
                if err.fatal:
                    raise
                return self._fallback(obs, trace, "the model was unavailable")
            trace.calls += 1
            trace.usage = trace.usage + response.usage
            if self.budget is not None:
                self.budget.record(response.usage)
            if response.stop_reason == "refusal":
                return self._fallback(obs, trace, "the model declined to answer")
            calls = [c for c in response.tool_calls if c.name in action_names]
            if not calls:
                messages += [response.as_message(), UserMessage(content=NO_TOOL_NUDGE)]
                continue
            try:
                decision = parse_decision(calls[0])
            except ValidationError as err:
                problems = "; ".join(
                    f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in err.errors()
                )
                results = [
                    ToolResult(
                        call_id=c.id,
                        content=f"Invalid arguments ({problems}). Call the tool again correctly."
                        if c is calls[0]
                        else "Ignored: only one action per turn.",
                        is_error=True,
                    )
                    for c in response.tool_calls
                ]
                messages += [response.as_message(), ToolResultsMessage(results=results)]
                continue
            trace.outcome = f"{decision.action.type}: {decision.summary}"
            return decision
        return self._fallback(obs, trace, "no valid action after a correction")

    def reflect(self, ctx: ReflectionContext) -> list[BeliefDraft]:
        """One end-of-day call that proposes up to 3 beliefs citing memory IDs.

        The memory book validates the citations; anything unusable here yields no beliefs.
        """
        if self.budget is not None and not self.budget.try_acquire():
            return []
        try:
            response = self.client.complete(
                reflection_system(ctx),
                [UserMessage(content=reflection_prompt(ctx))],
                [BELIEF_TOOL],
                self.max_tokens,
            )
        except LLMError as err:
            if err.fatal:
                raise
            return []
        if self.budget is not None:
            self.budget.record(response.usage)
        call = next((c for c in response.tool_calls if c.name == BELIEF_TOOL.name), None)
        if call is None:
            return []
        try:
            return [BeliefDraft.model_validate(b) for b in call.arguments.get("beliefs", [])][:3]
        except (ValidationError, TypeError, AttributeError):
            return []

    def answer(self, d: Dilemma) -> tuple[str, str]:
        """One model call. Anything unusable falls back to the scripted answer."""
        if self.budget is not None and not self.budget.try_acquire():
            return scripted_answer(d), "fallback: the village's model-call budget is used up"
        try:
            response = self.client.complete(
                DILEMMA_SYSTEM,
                [UserMessage(content=dilemma_prompt(d))],
                [choose_tool(d)],
                self.max_tokens,
            )
        except LLMError as err:
            if err.fatal:
                raise
            return scripted_answer(d), "fallback: the model was unavailable"
        if self.budget is not None:
            self.budget.record(response.usage)
        call = next((c for c in response.tool_calls if c.name == "choose"), None)
        if call is None:
            return scripted_answer(d), "fallback: the model made no choice"
        option = call.arguments.get("option")
        if option not in d.option_ids():
            return scripted_answer(d), f"fallback: {option!r} is not one of the options"
        reason = call.arguments.get("reason")
        reason = " ".join(reason.split())[:MAX_REASON] if isinstance(reason, str) else ""
        return option, reason or "(no reason given)"

    def _fallback(self, obs: Observation, trace: DecisionTrace, reason: str) -> Decision:
        trace.outcome = f"fallback: {reason}"
        if self.fallback is not None:
            decision = self.fallback.decide(obs)
            return decision.model_copy(
                update={"summary": f"(Routine) {decision.summary}".strip()[:300]},
            )
        return Decision(action=Wait(duration=3), summary=f"(no decision: {reason})")
