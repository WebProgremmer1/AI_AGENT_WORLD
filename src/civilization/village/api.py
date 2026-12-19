"""HTTP API and static page for the 2D village. Every control is an observer function:
there is no endpoint to move a citizen, change an inventory or give an order (spec §4)."""

from bisect import bisect_right
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from importlib import resources
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from civilization.village import board, conflict, frontier, illness, winter
from civilization.village.branches import Comparison, compare
from civilization.village.engine import VillageEngine, default_engine
from civilization.village.events import Event, hidden_in_feed
from civilization.village.metrics import village_metrics
from civilization.village.model import Village
from civilization.village.runner import VillageRunner
from civilization.village.saves import list_saves, read_save, write_save
from civilization.village.world_events import EventRequest

STATIC_DIR = Path(str(resources.files("civilization.village").joinpath("static")))


RECENT_PER_GROUP = 10


class SickTravelerRequest(BaseModel):
    settlement: str | None = None


def _row(e: Event) -> dict:
    """An event as the page sees it, with whether it is hidden from villagers."""
    return {**e.model_dump(), "hidden": hidden_in_feed(e.type)}


class SpeedRequest(BaseModel):
    ticks_per_second: float


class ExpansionRequest(BaseModel):
    kind: frontier.ExpansionKind
    settlement: str = "Riverside"


class SaveRequest(BaseModel):
    name: str


def create_village_app(
    engine_factory: Callable[[Village | None], VillageEngine] = default_engine,
    speed: float = 4.0,
    saves_dir: Path | None = None,
) -> FastAPI:
    saves = Path("saves") if saves_dir is None else saves_dir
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
            log = runner.engine.events  # ids only increase, so find the cursor by bisection
            start = max(bisect_right(log, since, key=lambda e: e.id), len(log) - limit)
            new = [_row(e) for e in log[start:]]
            last = log[-1].id if log else 0
        return {"events": new, "last_id": last}

    @app.get("/api/groups")
    def groups() -> dict:
        with runner.lock:
            eng = runner.engine
            gs = sorted(eng.village.groups.values(), key=lambda g: g.id)
            recent: dict[str, list[Event]] = {g.id: [] for g in gs}
            history = {g.id: set(g.history) for g in gs}
            open_ = set(recent)
            for e in reversed(eng.events):  # newest first; stop once every group has ten
                if not open_:
                    break
                for gid in list(open_):
                    if e.data.get("group") == gid or e.id in history[gid]:
                        recent[gid].append(e)
                        if len(recent[gid]) == RECENT_PER_GROUP:
                            open_.discard(gid)
            return {
                "groups": [
                    {
                        "id": g.id,
                        "name": g.name,
                        "purpose": g.purpose,
                        "leader": g.leader,
                        "members": list(g.members),
                        "store_food": g.store_food,
                        "barred": dict(g.barred),
                        "recent": [_row(e) for e in reversed(recent[g.id])],
                    }
                    for g in gs
                ]
            }

    @app.get("/api/metrics")
    def metrics() -> dict:
        with runner.lock:
            return village_metrics(runner.engine)

    @app.post("/api/environment")
    def trigger_event(request: EventRequest) -> dict:
        """The experiment panel: change conditions. It never tells a citizen what to do."""
        try:
            with runner.lock:
                event = runner.engine.schedule_event(request)
        except ValueError as err:
            raise HTTPException(422, str(err)) from err
        return {"event": event.model_dump()}

    @app.get("/api/clans/board")
    def clan_board() -> dict:
        with runner.lock:
            return board.clan_board(runner.engine)

    @app.post("/api/expansion")
    def expand(request: ExpansionRequest) -> dict:
        with runner.lock:
            try:
                site = frontier.queue_expansion(runner.engine, request.kind, request.settlement)
            except ValueError as err:
                raise HTTPException(422, str(err)) from err
            return site.model_dump()

    @app.get("/api/survival")
    def survival() -> dict:
        """Winter, food and health, as the observer sees it (docs/survival.md)."""
        with runner.lock:
            engine = runner.engine
            if engine.village.rules.survival is None:
                return {"enabled": False}
            return winter.observer_view(engine)

    @app.post("/api/survival/sick-traveler")
    def sick_traveler(request: SickTravelerRequest) -> dict:
        """The experiment panel: a traveler with a fever passes through. It changes
        conditions only; whoever catches it does not know yet."""
        with runner.lock:
            engine = runner.engine
            if engine.village.rules.survival is None:
                raise HTTPException(422, "This village has no winter or illness rules.")
            try:
                caught = illness.sick_traveler(engine, request.settlement)
            except ValueError as err:
                raise HTTPException(422, str(err)) from err
            return {"caught": caught}

    @app.get("/api/clans/perspective/{citizen_id}")
    def clan_perspective(citizen_id: str) -> dict:
        with runner.lock:
            engine = runner.engine
            if citizen_id not in engine.village.citizens:
                raise HTTPException(404, "No such citizen.")
            return conflict.citizen_view(engine, citizen_id)

    @app.post("/api/clans")
    def clans(request: conflict.ClanOrder) -> dict:
        with runner.lock:
            try:
                conflict.order(runner.engine, request)
            except ValueError as err:
                raise HTTPException(422, str(err)) from err
            return conflict.observer_view(runner.engine)

    @app.post("/api/save")
    def save(request: SaveRequest) -> dict:
        try:
            with runner.lock:
                path = write_save(runner.engine, saves, request.name)
        except ValueError as err:
            raise HTTPException(422, str(err)) from err
        return {"name": request.name, "path": str(path)}

    @app.get("/api/saves")
    def saves_() -> dict:
        return {"saves": list_saves(saves)}

    @app.post("/api/compare")
    def compare_saves(request: Comparison) -> dict:
        try:
            return compare(saves, request)
        except FileNotFoundError as err:
            raise HTTPException(404, str(err)) from err
        except FileExistsError as err:
            raise HTTPException(409, "choose a new prefix to keep existing saves") from err
        except ValueError as err:
            raise HTTPException(422, str(err)) from err

    @app.post("/api/load")
    def load(request: SaveRequest) -> dict:
        try:
            runner.load(read_save(saves, request.name))
        except FileNotFoundError as err:
            raise HTTPException(404, str(err)) from err
        except ValueError as err:
            raise HTTPException(422, str(err)) from err
        return status()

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
