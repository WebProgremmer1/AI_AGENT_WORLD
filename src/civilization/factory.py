"""Build ready-to-run simulations (shared by the CLI and the API)."""

from civilization.config import load_settings
from civilization.engine import Simulation
from civilization.llm.budget import CallBudget
from civilization.minds import Mind
from civilization.scenario import default_minds, default_world
from civilization.town import generate_town, scripted_minds


def build_simulation(
    mind_kind: str, seed: int, agents: int = 0, parallel: int = 1
) -> tuple[Simulation, CallBudget | None]:
    """agents=0 means the small 3-person default town."""
    world = generate_town(agents, seed) if agents else default_world()
    if mind_kind == "scripted":
        minds = scripted_minds(world, seed) if agents else default_minds()
        return Simulation(world, minds, seed=seed, parallel_decisions=parallel), None
    if mind_kind != "llm":
        raise ValueError(f"unknown mind kind {mind_kind!r}")
    # Imported here so scripted runs never need the Anthropic SDK or credentials.
    from civilization.llm.anthropic_client import AnthropicClient
    from civilization.llm_mind import LLMMind

    settings = load_settings()
    client = AnthropicClient(
        model=settings.model, effort=settings.effort, use_fallbacks=settings.use_fallbacks
    )
    budget = CallBudget(settings.max_llm_calls)
    llm_minds: dict[str, Mind] = {aid: LLMMind(client, budget) for aid in world.agents}
    return Simulation(world, llm_minds, seed=seed, parallel_decisions=parallel), budget
