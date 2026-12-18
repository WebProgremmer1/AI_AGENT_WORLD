"""An LLM-backed Mind: the agent loop, written out by hand.

One decision = a short, fresh conversation:
  1. Build prompts from the observation.
  2. Ask the model; it answers with tool calls.
  3. An action tool ends the turn. Any other tool runs and its result goes
     back to the model (that is the "tool loop"), for at most `max_steps`.
  4. Malformed or missing calls are retried with feedback; if all else
     fails the agent waits. The engine still validates whatever comes out.
"""

from pydantic import BaseModel, Field, ValidationError

from civilization.actions import Action, Wait
from civilization.agent_tools import ACTION_TOOL_NAMES, ACTION_TOOLS, parse_action_call
from civilization.llm.budget import CallBudget
from civilization.llm.types import (
    LLMClient,
    LLMError,
    Message,
    ToolResult,
    ToolResultsMessage,
    Usage,
    UserMessage,
)
from civilization.memory import MemoryStream, memories_from_events
from civilization.observation import Observation
from civilization.prompts import system_prompt, turn_prompt

NO_TOOL_NUDGE = "You must act now by calling exactly one action tool."


class TurnTrace(BaseModel):
    """Everything about one decision, for debugging prompts (FR-E3)."""

    tick: int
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
        max_steps: int = 3,
        max_tokens: int = 4096,
        keep_traces: int = 50,
        memory_window: int = 12,
    ) -> None:
        self.client = client
        self.budget = budget
        self.max_steps = max_steps
        self.max_tokens = max_tokens
        self.keep_traces = keep_traces
        self.traces: list[TurnTrace] = []
        self.memory = MemoryStream()
        self.memory_window = memory_window

    def decide(self, observation: Observation) -> Action:
        me = observation.me.id
        earlier = self.memory.recent(self.memory_window)
        for entry in memories_from_events(observation.recent_events, me):
            self.memory.add(entry)
        system = system_prompt(observation.me, observation.rules, observation.town_map)
        prompt = turn_prompt(observation, earlier)
        trace = TurnTrace(tick=observation.tick, prompt=prompt)
        action = self._tool_loop(system, prompt, trace)
        trace.action = action.kind
        self._keep(trace)
        return action

    def _tool_loop(self, system: str, prompt: str, trace: TurnTrace) -> Action:
        messages: list[Message] = [UserMessage(content=prompt)]
        for _ in range(self.max_steps):
            if self.budget is not None and not self.budget.try_acquire():
                trace.error = "LLM call budget exhausted"
                return Wait(thought="(out of budget)")
            try:
                response = self.client.complete(
                    system, messages, tools=ACTION_TOOLS, max_tokens=self.max_tokens
                )
            except LLMError as error:
                if error.fatal:
                    raise
                trace.error = str(error)
                return Wait(thought="(could not think)")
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
            if response.stop_reason == "refusal":
                trace.error = "model refused"
                return Wait(thought="(declined)")

            messages.append(response.as_message())
            if not response.tool_calls:
                messages.append(UserMessage(content=NO_TOOL_NUDGE))
                continue

            results: list[ToolResult] = []
            for call in response.tool_calls:
                if call.name not in ACTION_TOOL_NAMES:
                    results.append(
                        ToolResult(
                            call_id=call.id, content=f"Unknown tool {call.name}", is_error=True
                        )
                    )
                    continue
                try:
                    return parse_action_call(call.name, call.arguments)
                except ValidationError as error:
                    results.append(
                        ToolResult(
                            call_id=call.id, content=f"Invalid input: {error}", is_error=True
                        )
                    )
            messages.append(ToolResultsMessage(results=results))
        trace.error = trace.error or "no valid action after retries"
        return Wait(thought="(undecided)")

    def _keep(self, trace: TurnTrace) -> None:
        self.traces.append(trace)
        del self.traces[: -self.keep_traces]
