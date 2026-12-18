"""HTTP API: create, step and inspect simulations.

uv run civilization serve        # then open http://127.0.0.1:8000/docs

Simulations live in memory; if a RunStore is given, every step is also
recorded so runs can be inspected after the server stops.
"""

import threading
from collections.abc import Callable
from itertools import count
from typing import Any, Literal

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from civilization.engine import Simulation
from civilization.events import Event
from civilization.factory import build_simulation
from civilization.llm.budget import CallBudget
from civilization.llm_mind import LLMMind
from civilization.metrics import RunMetrics, compute_metrics
from civilization.persistence import Recorder, RunInfo, RunStore
from civilization.world import World

Builder = Callable[[str, int, int, int], tuple[Simulation, CallBudget | None]]


class CreateSimulation(BaseModel):
    agents: int = Field(default=12, ge=0, le=20, description="0 = the 3-person default town")
    seed: int = 0
    mind: Literal["scripted", "llm"] = "scripted"
    parallel: int = Field(default=1, ge=1, le=20)


class StepRequest(BaseModel):
    ticks: int = Field(default=1, ge=1, le=200)


class SimulationInfo(BaseModel):
    id: int
    tick: int
    day: int
    agents: list[str]
    condition: str
    llm_calls: int | None = None


class StepResult(BaseModel):
    tick: int
    events: list[Event]


class Session:
    def __init__(
        self, sim: Simulation, budget: CallBudget | None, recorder: Recorder | None
    ) -> None:
        self.sim = sim
        self.budget = budget
        self.recorder = recorder
        self.lock = threading.Lock()  # one step at a time per simulation


def create_app(store: RunStore | None = None, builder: Builder = build_simulation) -> FastAPI:
    app = FastAPI(title="AI Virtual Civilization")
    sessions: dict[int, Session] = {}
    ids = count(1)

    def get(sim_id: int) -> Session:
        if sim_id not in sessions:
            raise HTTPException(status_code=404, detail=f"no simulation {sim_id}")
        return sessions[sim_id]

    def info(sim_id: int) -> SimulationInfo:
        session = get(sim_id)
        world = session.sim.world
        return SimulationInfo(
            id=sim_id,
            tick=world.tick,
            day=world.day,
            agents=sorted(world.agents),
            condition=world.condition,
            llm_calls=session.budget.calls if session.budget else None,
        )

    @app.post("/simulations", status_code=201)
    def create(request: CreateSimulation) -> SimulationInfo:
        if request.agents == 1:
            raise HTTPException(status_code=422, detail="a town needs at least 2 agents")
        sim, budget = builder(request.mind, request.seed, request.agents, request.parallel)
        recorder = None
        if store is not None:
            run_id = store.create_run(request.seed, len(sim.world.agents), request.mind)
            recorder = Recorder(store, run_id)
        sim_id = next(ids)
        sessions[sim_id] = Session(sim, budget, recorder)
        return info(sim_id)

    @app.get("/simulations")
    def list_simulations() -> list[SimulationInfo]:
        return [info(sim_id) for sim_id in sorted(sessions)]

    @app.get("/simulations/{sim_id}")
    def show(sim_id: int) -> SimulationInfo:
        return info(sim_id)

    @app.post("/simulations/{sim_id}/step")
    def step(sim_id: int, request: StepRequest) -> StepResult:
        session = get(sim_id)
        with session.lock:
            events: list[Event] = []
            for _ in range(request.ticks):
                tick_events = session.sim.step()
                events.extend(tick_events)
                if session.recorder:
                    session.recorder.record(session.sim.world, tick_events)
            if session.recorder:
                session.recorder.finish(session.sim.world)
        return StepResult(tick=session.sim.world.tick, events=events)

    @app.get("/simulations/{sim_id}/world")
    def world(sim_id: int) -> World:
        return get(sim_id).sim.world

    @app.get("/simulations/{sim_id}/events")
    def events(sim_id: int, since: int = 0) -> list[Event]:
        return [e for e in get(sim_id).sim.events if e.tick >= since]

    @app.get("/simulations/{sim_id}/metrics")
    def metrics(sim_id: int) -> RunMetrics:
        sim = get(sim_id).sim
        return compute_metrics(sim.world, sim.events)

    @app.get("/simulations/{sim_id}/agents/{agent_id}/mind")
    def mind(sim_id: int, agent_id: str) -> dict[str, Any]:
        """Look inside an agent's head: plan, memories and recent LLM traces."""
        sim = get(sim_id).sim
        if agent_id not in sim.minds:
            raise HTTPException(status_code=404, detail=f"no agent {agent_id}")
        agent_mind = sim.minds[agent_id]
        if not isinstance(agent_mind, LLMMind):
            return {"type": type(agent_mind).__name__}
        return {
            "type": "LLMMind",
            "plan": agent_mind.plan,
            "memories": [m.model_dump() for m in agent_mind.memory.entries[-40:]],
            "traces": [t.model_dump() for t in agent_mind.traces[-5:]],
        }

    @app.get("/runs")
    def runs() -> list[RunInfo]:
        return store.runs() if store else []

    @app.get("/runs/{run_id}/events")
    def run_events(run_id: int, since: int = 0) -> list[Event]:
        if store is None:
            raise HTTPException(status_code=404, detail="no run store configured")
        return store.events(run_id, since)

    return app
