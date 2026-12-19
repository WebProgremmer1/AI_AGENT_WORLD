"""HTTP API and static page for the 2D village. Every control is an observer function:
there is no endpoint to move a citizen, change an inventory or give an order (spec §4)."""

from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from importlib import resources
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from civilization.village.engine import VillageEngine, default_engine
from civilization.village.metrics import village_metrics
from civilization.village.runner import VillageRunner

STATIC_DIR = Path(str(resources.files("civilization.village").joinpath("static")))


class SpeedRequest(BaseModel):
    ticks_per_second: float


def create_village_app(
    engine_factory: Callable[[], VillageEngine] = default_engine, speed: float = 4.0
) -> FastAPI:
    runner = VillageRunner(engine_factory, speed)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        runner.close()

    app = FastAPI(title="AI Virtual Civilization: village", lifespan=lifespan)
    app.state.runner = runner
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    def status() -> dict:
        return {"playing": runner.playing, "speed": runner.speed}

    @app.get("/", include_in_schema=False)
    def index() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    @app.get("/api/snapshot")
    def snapshot() -> dict:
        with runner.lock:
            return {**runner.engine.snapshot(), **status()}

    @app.get("/api/citizens/{citizen_id}")
    def citizen(citizen_id: str) -> dict:
        with runner.lock:
            if citizen_id not in runner.engine.village.citizens:
                raise HTTPException(404, f"no citizen {citizen_id!r}")
            return runner.engine.citizen_details(citizen_id)

    @app.get("/api/events")
    def events(since: int = 0, limit: int = Query(200, ge=1, le=1000)) -> dict:
        with runner.lock:
            new = [e.model_dump() for e in runner.engine.events if e.id > since][-limit:]
            last = runner.engine.events[-1].id if runner.engine.events else 0
        return {"events": new, "last_id": last}

    @app.get("/api/metrics")
    def metrics() -> dict:
        with runner.lock:
            return village_metrics(runner.engine)

    @app.post("/api/play")
    def play() -> dict:
        runner.play()
        return status()

    @app.post("/api/pause")
    def pause() -> dict:
        runner.pause()
        return status()

    @app.post("/api/step")
    def step(ticks: int = Query(1, ge=1, le=400)) -> dict:
        try:
            new = runner.step(ticks)
        except RuntimeError as err:
            raise HTTPException(409, str(err)) from err
        return {"tick": runner.engine.village.tick, "events": [e.model_dump() for e in new]}

    @app.post("/api/speed")
    def speed_(request: SpeedRequest) -> dict:
        try:
            runner.set_speed(request.ticks_per_second)
        except ValueError as err:
            raise HTTPException(422, str(err)) from err
        return status()

    @app.post("/api/reset")
    def reset() -> dict:
        runner.reset()
        return status()

    return app
