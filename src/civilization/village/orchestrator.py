"""Decides *when* a citizen's real policy (the LLM) is consulted (spec §5).

The model is called only on a meaningful trigger: the first decision, a new day, a new
message or offer, an answer to one of my offers, a need crossing a threshold, a failed
action, or the end of a non-routine action (arrival, rest, a trade). Otherwise a citizen who
was working simply keeps working, without a model call. A per-citizen daily cap bounds
cost; once it's used up the citizen continues its routine or waits.
"""

from civilization.llm.budget import CallBudget
from civilization.village.actions import Decision, Wait, Work
from civilization.village.memory import BeliefDraft, ReflectionContext
from civilization.village.observation import Observation
from civilization.village.policy import Policy


def routine_decision(last: Decision | None, obs: Observation) -> Decision | None:
    """Keep doing the same work, if that's still possible."""
    if last is None or not isinstance(last.action, Work):
        return None
    me = obs.me
    if obs.available.get("work", "ready") != "ready":
        return None
    if obs.location != obs.jobs[me.occupation].workplace or (
        me.needs.energy < obs.rules.min_work_energy
    ):
        return None
    return Decision(action=Work(use_tool=last.action.use_tool), summary="(continuing my work)")


def triggers(prev: Observation | None, last: Decision | None, obs: Observation) -> list[str]:
    """Why this moment is worth a fresh decision. Empty means nothing meaningful changed."""
    if prev is None or last is None:
        return ["this is your first decision"]
    reasons = []
    rules = obs.rules
    if obs.day != prev.day:
        reasons.append(f"a new day (day {obs.day}) has begun")
    if {e.id for e in obs.active_events} != {e.id for e in prev.active_events}:
        now = "; ".join(e.public_description for e in obs.active_events) or "back to normal"
        reasons.append(f"conditions changed: {now}")
    if obs.places.keys() != prev.places.keys() or len(obs.citizens) != len(prev.citizens):
        reasons.append("places or residents changed")
    if obs.community.get("technologies") != prev.community.get("technologies"):
        reasons.append("a technology was discovered")
    if obs.community.get("sharing_custom") != prev.community.get("sharing_custom"):
        reasons.append("the village sharing custom changed")
    if obs.construction != prev.construction:
        reasons.append("construction projects changed")
    if obs.first_contact != prev.first_contact:
        reasons.append("your knowledge of the mountain route or visitors changed")
    if obs.clan_statements and obs.clan_statements != prev.clan_statements:
        reasons.append("you can make a statement about a reported incident")
    if obs.clan_diplomacy and obs.clan_diplomacy != prev.clan_diplomacy:
        reasons.append("your clan has a new diplomatic choice")
    if obs.contracts != prev.contracts:
        reasons.append("your agreements changed")
    if any(prev.tick < k.due_tick - rules.work_ticks <= obs.tick for k in obs.contracts):
        reasons.append("a delivery deadline is close")
    if prev.me.occupation != obs.me.occupation:
        reasons.append("your occupation changed")
    if obs.new_messages:
        senders = sorted({m.sender for m in obs.new_messages})
        reasons.append(
            f"you received {len(obs.new_messages)} new message(s) from {', '.join(senders)}"
        )
    seen = {o.id for o in prev.offers_for_me}
    fresh = [o.id for o in obs.offers_for_me if o.id not in seen]
    if fresh:
        reasons.append(f"you received trade offer(s) {', '.join(fresh)}")
    still_open = {o.id for o in obs.my_offers}
    answered = [o.id for o in prev.my_offers if o.id not in still_open]
    if answered:
        reasons.append(f"your offer(s) {', '.join(answered)} were answered or expired")
    if prev.me.needs.hunger < rules.hungry_at <= obs.me.needs.hunger:
        reasons.append("you have become hungry")
    tired = rules.min_work_energy + rules.work_energy_cost
    if prev.me.needs.energy >= tired > obs.me.needs.energy:
        reasons.append("you are getting tired")
    last_seen = max((e.id for e in prev.recent_results), default=0)
    failures = [
        e for e in obs.recent_results if e.id > last_seen and not e.success and e.actor == obs.me.id
    ]
    if failures:
        reasons.append(f"something didn't work: {failures[-1].message}")
    if not isinstance(last.action, Work):
        reasons.append(f"your last action ({last.action.type.replace('_', ' ')}) has finished")
    return reasons


class TriggeredPolicy:
    def __init__(
        self,
        inner: Policy,
        max_calls_per_day: int = 20,
        fallback: Policy | None = None,
        budget: CallBudget | None = None,
    ) -> None:
        self.inner = inner
        self.fallback = fallback
        self.budget = budget
        self.max_calls_per_day = max_calls_per_day
        self.calls = 0
        self.calls_today = 0
        self.routine_decisions = 0
        self._day = -1
        self._prev: Observation | None = None
        self._last: Decision | None = None

    def decide(self, obs: Observation) -> Decision:
        if obs.day != self._day:
            self._day, self.calls_today = obs.day, 0
        reasons = triggers(self._prev, self._last, obs)
        self._prev = obs
        routine = self._routine(obs)
        if not reasons and routine is not None:
            self.routine_decisions += 1
            return routine
        budget_spent = self.budget is not None and self.budget.exhausted
        if budget_spent or self.calls_today >= self.max_calls_per_day:
            if decision := self.use_routine(obs):
                return decision
            fallback = routine or Decision(
                action=Wait(duration=5), summary="(no decisions left today, so I wait)"
            )
            self._last = fallback
            return fallback
        self.calls += 1
        self.calls_today += 1
        decision = self.inner.decide(obs.model_copy(update={"triggers": reasons}))
        self._last = decision
        return decision

    def use_routine(self, obs: Observation) -> Decision | None:
        if self.fallback is None:
            return None
        decision = self._routine(obs) or self.fallback.decide(obs)
        self.routine_decisions += 1
        self._last = decision
        self._prev = obs
        return decision.model_copy(
            update={"summary": f"(Routine) {decision.summary}".strip()[:300]},
        )

    def state(self) -> dict:
        return {
            "calls": self.calls,
            "calls_today": self.calls_today,
            "routine_decisions": self.routine_decisions,
            "day": self._day,
            "prev": self._prev.model_dump(mode="json") if self._prev else None,
            "last": self._last.model_dump(mode="json") if self._last else None,
            **({"fallback": self.fallback.state()} if hasattr(self.fallback, "state") else {}),
        }

    def load_state(self, data: dict) -> None:
        self.calls = data.get("calls", 0)
        self.calls_today = data.get("calls_today", 0)
        self.routine_decisions = data.get("routine_decisions", 0)
        self._day = data.get("day", -1)
        prev, last = data.get("prev"), data.get("last")
        self._prev = Observation.model_validate(prev) if prev else None
        self._last = Decision.model_validate(last) if last else None
        if "fallback" in data and hasattr(self.fallback, "load_state"):
            self.fallback.load_state(data["fallback"])

    def reflect(self, ctx: ReflectionContext) -> list[BeliefDraft]:
        """End-of-day reflection by the inner policy, if it has one (one model call)."""
        reflect = getattr(self.inner, "reflect", None)
        if reflect is None:
            return []
        self.calls += 1
        return reflect(ctx)

    def _routine(self, obs: Observation) -> Decision | None:
        return routine_decision(self._last, obs)
