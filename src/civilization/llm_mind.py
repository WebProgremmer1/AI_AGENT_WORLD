"""An LLM-backed Mind: the agent loop, written out by hand.

Each decision is a short, fresh conversation:
  1. Bring relevant memories to mind (retrieval) and build the prompts.
  2. Ask the model; it answers with tool calls.
  3. An action tool ends the turn. `recall` (an information tool) runs and
     its result goes back to the model: that is the tool loop, bounded by
     `max_steps`.
  4. Malformed or missing calls are retried with feedback; if all else fails
     the agent waits. The engine still validates whatever comes out.

Once per in-world day the mind also
  - reflects: turns the day's memories into a few lasting insights, and
  - plans: writes steps for the new day, shown in every turn prompt.
Continuity between turns comes from memory, not from a long chat history.
"""

from pydantic import BaseModel, Field, ValidationError

from civilization.actions import Action, Wait
from civilization.agent_tools import (
    ACTION_TOOL_NAMES,
    ACTION_TOOLS,
    RECALL_TOOL,
    parse_action_call,
)
from civilization.llm.budget import CallBudget
from civilization.llm.types import (
    LLMClient,
    LLMError,
    LLMResponse,
    Message,
    ToolCall,
    ToolResult,
    ToolResultsMessage,
    ToolSpec,
    Usage,
    UserMessage,
)
from civilization.memory import MemoryEntry, MemoryStream, memories_from_events, retrieve
from civilization.observation import Observation
from civilization.prompts import (
    plan_prompt,
    reflection_prompt,
    situation_query,
    system_prompt,
    turn_prompt,
)

NO_TOOL_NUDGE = "You must act now by calling exactly one action tool."
TOOLS: list[ToolSpec] = [*ACTION_TOOLS, RECALL_TOOL]


class TurnTrace(BaseModel):
    """Everything about one LLM interaction, for debugging prompts (FR-E3)."""

    tick: int
    kind: str = "decision"  # decision | reflection | plan
    prompt: str
    steps: list[dict] = Field(default_factory=list)
    action: str = ""
    error: str = ""
    usage: Usage = Field(default_factory=Usage)


class LLMMind:
    def __init__(
        self,
        client: LLMClient,
        budget: CallBudget | None = None,
        max_steps: int = 4,
        max_tokens: int = 4096,
        keep_traces: int = 50,
        recent_memories: int = 6,
        retrieved_memories: int = 6,
        reflect_and_plan: bool = True,
    ) -> None:
        self.client = client
        self.budget = budget
        self.max_steps = max_steps
        self.max_tokens = max_tokens
        self.keep_traces = keep_traces
        self.recent_memories = recent_memories
        self.retrieved_memories = retrieved_memories
        self.reflect_and_plan = reflect_and_plan
        self.traces: list[TurnTrace] = []
        self.memory = MemoryStream()
        self.plan = ""
        self._planned_day = -1

    # --- the decision ------------------------------------------------------

    def decide(self, observation: Observation) -> Action:
        me = observation.me.id
        system = system_prompt(observation.me, observation.rules, observation.town_map)
        if self.reflect_and_plan and observation.day != self._planned_day:
            self._new_day(observation, system)
        memories = self._bring_to_mind(observation)
        for entry in memories_from_events(observation.recent_events, me):
            self.memory.add(entry)
        prompt = turn_prompt(observation, memories, self.plan)
        trace = TurnTrace(tick=observation.tick, prompt=prompt)
        action = self._tool_loop(system, prompt, observation.tick, trace)
        trace.action = action.kind
        self._keep(trace)
        return action

    def _bring_to_mind(self, observation: Observation) -> list[MemoryEntry]:
        """Recent memories plus the most relevant older ones, oldest first."""
        recent = self.memory.recent(self.recent_memories)
        older = self.memory.entries[: -self.recent_memories or None]
        relevant = retrieve(
            older, situation_query(observation), observation.tick, k=self.retrieved_memories
        )
        return sorted({id(m): m for m in relevant + recent}.values(), key=lambda m: m.tick)

    def _tool_loop(self, system: str, prompt: str, tick: int, trace: TurnTrace) -> Action:
        messages: list[Message] = [UserMessage(content=prompt)]
        for _ in range(self.max_steps):
            response = self._call(system, messages, TOOLS, trace)
            if response is None:
                return Wait(thought=f"({trace.error})")
            if response.stop_reason == "refusal":
                trace.error = "model refused"
                return Wait(thought="(declined)")
            messages.append(response.as_message())
            if not response.tool_calls:
                messages.append(UserMessage(content=NO_TOOL_NUDGE))
                continue
            results: list[ToolResult] = []
            for call in response.tool_calls:
                if call.name in ACTION_TOOL_NAMES:
                    try:
                        return parse_action_call(call.name, call.arguments)
                    except ValidationError as error:
                        results.append(_error(call, f"Invalid input: {error}"))
                elif call.name == RECALL_TOOL.name:
                    results.append(self._recall(call, tick))
                else:
                    results.append(_error(call, f"Unknown tool {call.name}"))
            messages.append(ToolResultsMessage(results=results))
        trace.error = trace.error or "no valid action after retries"
        return Wait(thought="(undecided)")

    def _recall(self, call: ToolCall, tick: int) -> ToolResult:
        query = str(call.arguments.get("query", ""))
        found = retrieve(self.memory.entries, query, tick, k=5)
        text = "\n".join(f"[tick {m.tick}] {m.text}" for m in found) or "Nothing comes to mind."
        return ToolResult(call_id=call.id, content=text)

    # --- reflection and planning -------------------------------------------

    def _new_day(self, observation: Observation, system: str) -> None:
        self._planned_day = observation.day
        if observation.day > 0:
            self._reflect(observation, system)
        reflections = [e for e in self.memory.entries if e.kind == "reflection"][-6:]
        prompt = plan_prompt(observation, reflections)
        lines = self._ask_for_lines(system, prompt, observation.tick, "plan")
        if lines:
            self.plan = "\n".join(lines)
            self.memory.add(
                MemoryEntry(
                    tick=observation.tick,
                    text="My plan for today: " + "; ".join(lines),
                    importance=5,
                    kind="plan",
                )
            )

    def _reflect(self, observation: Observation, system: str) -> None:
        day_start = observation.tick - observation.ticks_per_day
        today = [e for e in self.memory.entries if e.tick >= day_start and e.kind == "observation"]
        today = sorted(today, key=lambda e: e.importance, reverse=True)[:40]
        today.sort(key=lambda e: e.tick)
        prompt = reflection_prompt(observation.me, observation.day - 1, today)
        for line in self._ask_for_lines(system, prompt, observation.tick, "reflection"):
            self.memory.add(
                MemoryEntry(tick=observation.tick, text=line, importance=8, kind="reflection")
            )

    def _ask_for_lines(self, system: str, prompt: str, tick: int, kind: str) -> list[str]:
        trace = TurnTrace(tick=tick, kind=kind, prompt=prompt)
        response = self._call(system, [UserMessage(content=prompt)], None, trace)
        self._keep(trace)
        if response is None or response.stop_reason == "refusal":
            return []
        lines = [
            line.strip().lstrip("-*0123456789.) ").strip() for line in response.text.splitlines()
        ]
        return [line for line in lines if line][:5]

    # --- plumbing -----------------------------------------------------------

    def _call(
        self,
        system: str,
        messages: list[Message],
        tools: list[ToolSpec] | None,
        trace: TurnTrace,
    ) -> LLMResponse | None:
        """One budgeted LLM call. Returns None (and notes why) if it can't happen."""
        if self.budget is not None and not self.budget.try_acquire():
            trace.error = "LLM call budget exhausted"
            return None
        try:
            response = self.client.complete(
                system, messages, tools=tools, max_tokens=self.max_tokens
            )
        except LLMError as error:
            if error.fatal:
                raise
            trace.error = str(error)
            return None
        trace.usage = trace.usage + response.usage
        if self.budget is not None:
            self.budget.record(response.usage)
        trace.steps.append(
            {
                "text": response.text,
                "tool_calls": [c.model_dump() for c in response.tool_calls],
                "stop_reason": response.stop_reason,
            }
        )
        return response

    def _keep(self, trace: TurnTrace) -> None:
        self.traces.append(trace)
        del self.traces[: -self.keep_traces]


def _error(call: ToolCall, message: str) -> ToolResult:
    return ToolResult(call_id=call.id, content=message, is_error=True)
