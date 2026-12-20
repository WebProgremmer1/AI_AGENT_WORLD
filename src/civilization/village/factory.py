"""Builds a village engine with either the mock policy or LLM-driven citizens."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from civilization.llm.budget import CallBudget
from civilization.village.engine import VillageEngine
from civilization.village.model import Village, load_village
from civilization.village.orchestrator import TriggeredPolicy
from civilization.village.policy import Policy, RoutinePolicy


def build_village(
    policy: str = "mock",
    village: str | Path | Village | None = None,
    background_decisions: bool = True,
) -> tuple[VillageEngine, CallBudget | None]:
    """`background_decisions` runs LLM calls in threads so ticks (and the page) never wait
    on the model. Turn it off for terminal runs, where each tick simply waits."""
    if not isinstance(village, Village):
        village = load_village(village)
    if policy == "mock":
        policies: dict[str, Policy] = {cid: RoutinePolicy() for cid in village.citizens}
        return VillageEngine(village, policies), None
    if policy != "llm":
        raise ValueError(f"unknown policy {policy!r} (use 'mock' or 'llm')")
    # Imported here so mock mode works without the SDK or credentials.
    from civilization.config import load_settings
    from civilization.llm.anthropic_client import AnthropicClient
    from civilization.village.llm_policy import VillageLLMPolicy

    settings = load_settings()
    client = AnthropicClient(settings.model, settings.effort, settings.use_fallbacks)
    budget = CallBudget(settings.max_llm_calls)

    def new_policy() -> TriggeredPolicy:
        routine = RoutinePolicy()
        return TriggeredPolicy(
            VillageLLMPolicy(client, budget, fallback=routine),
            settings.calls_per_citizen_day,
            fallback=routine,
            budget=budget,
        )

    policies = {cid: new_policy() for cid in village.citizens}
    executor = (
        ThreadPoolExecutor(max_workers=len(village.citizens), thread_name_prefix="citizen")
        if background_decisions
        else None
    )
    engine = VillageEngine(village, policies, executor, policy_mode="llm", budget=budget)
    engine.model = settings.model
    engine.new_policy = new_policy
    return engine, budget
