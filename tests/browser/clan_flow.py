import re
import socket
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread

import uvicorn
from playwright.sync_api import expect, sync_playwright

from civilization.village.actions import Decision, MoveTo, Wait
from civilization.village.api import create_village_app
from civilization.village.engine import VillageEngine
from civilization.village.model import load_village


class ScenarioPolicy:
    def decide(self, obs):
        # Leave the witnesses near the store until the second account is delivered.
        if obs.day >= 4 and obs.location != "forest":
            return Decision(action=MoveTo(destination_id="forest"))
        return Decision(action=Wait(duration=1))


def engine_factory(village=None):
    if village is None:
        village = load_village()
        for citizen, tile in zip(
            village.citizens.values(), [(6, 8), (6, 5), (7, 5), (5, 5), (7, 6)], strict=True
        ):
            citizen.x, citizen.y = tile
            citizen.inventory["food"] = 24
        village.pantry = 8
    return VillageEngine(village, {cid: ScenarioPolicy() for cid in village.citizens})


with TemporaryDirectory() as saves, socket.socket() as listener, sync_playwright() as playwright:
    listener.bind(("127.0.0.1", 0))
    listener.listen()
    port = listener.getsockname()[1]
    app = create_village_app(engine_factory, saves_dir=Path(saves))
    server = uvicorn.Server(uvicorn.Config(app, log_level="error"))
    thread = Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
    thread.start()
    browser = playwright.chromium.launch(args=["--single-process", "--in-process-gpu"])
    page = browser.new_page(
        base_url=f"http://127.0.0.1:{port}", viewport={"width": 1440, "height": 1000}
    )
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.goto(f"http://127.0.0.1:{port}/")
    page.set_default_timeout(8000)

    def command(action, approve=None):
        locator = f'[data-clan-order="{action}"]'
        if approve is not None:
            locator += f'[data-approve="{approve}"]'
        with page.expect_response(lambda r: r.url.endswith("/api/clans")) as response:
            page.locator(locator).click()
        assert response.value.ok, response.value.text()
        return response.value.json()

    def step(ticks):
        result = page.request.post(f"/api/step?ticks={ticks}")
        assert result.ok, result.text()
        tick = result.json()["tick"]
        expect(page.locator("#clan-status")).to_be_visible()
        page.wait_for_function("(tick) => state.snap.tick === tick", arg=tick)

    page.locator("#rivalry summary").click()  # the rivalry panel starts folded
    politics = command("start")
    leaders = politics["leaders"]
    page.locator("#tab-events").click()
    page.select_option("#exp-type", "storm")
    with page.expect_response(lambda r: r.url.endswith("/api/environment")) as response:
        page.get_by_role("button", name="Apply event").click()
    assert response.value.ok
    page.locator("#tab-clans").click()
    step(80)
    expect(page.locator("#clan-claim")).to_be_enabled()
    expect(page.locator("#clan-detail")).to_contain_text("a storm, 4 food lost.")
    expect(page.locator("#clan-speech")).to_be_visible()
    command("investigate")
    expect(page.locator("#clan-detail")).to_contain_text("inconclusive")
    step(40)
    command("investigate")
    expect(page.locator("#clan-detail")).to_contain_text("contradicted")
    witness_name = next(
        c["name"]
        for c in page.request.get("/api/snapshot").json()["citizens"]
        if c["id"] == leaders["Hill"]
    )
    page.locator("#tab-people").click()
    page.locator("#citizens button", has_text=witness_name).click()
    page.locator("#tab-clans").click()
    page.locator("#clan-perspective summary").click()
    page.locator("#clan-perspective-open").click()
    expect(page.locator("#clan-perspective-report")).to_contain_text("Saw storm damage")
    expect(page.locator("#clan-perspective-report")).not_to_contain_text("What really happened")

    page.select_option("#clan-governance", "vote")
    assert command("governance")["dispute"]["governance"] == {"Riverside": "vote"}
    command("demand")
    page.select_option("#clan-side", "Hill")
    command("reject")
    page.select_option("#clan-side", "Riverside")
    expect(page.locator('[data-clan-order="declare"]')).to_be_disabled()
    for member, clan in politics["membership"].items():
        if clan == "Riverside":
            page.select_option("#clan-citizen", member)
            command("vote", "true")
    # A contradicted rumor can lower tension below the declaration threshold.
    page.select_option("#clan-side", "Hill")
    command("demand")
    page.select_option("#clan-side", "Riverside")
    command("reject")
    command("declare")
    expect(page.locator("#clan-status")).to_contain_text("at war")
    page.select_option("#clan-side", "Hill")
    page.select_option("#clan-citizen", leaders["Hill"])
    command("guard")
    step(45)
    command("contest")
    expect(page.locator("#clan-detail")).to_contain_text("controls the disputed site")
    command("ceasefire")
    page.select_option("#clan-side", "Riverside")
    command("accept")
    expect(page.locator("#clan-detail")).to_contain_text("Ceasefire until day")
    expect(page.locator('[data-clan-order="contest"]')).to_be_disabled()
    page.select_option("#clan-term", "compensation")
    command("peace")
    page.select_option("#clan-side", "Hill")
    command("accept")
    expect(page.locator("#clan-status")).not_to_contain_text("at war")
    expect(page.locator("#clan-detail")).to_contain_text(
        re.compile(r"compensation \((fulfilled|pending)\)")
    )
    page.locator("#tab-saves").click()
    page.fill("#save-name", "clan-browser")
    with page.expect_response(lambda r: r.url.endswith("/api/save")) as response:
        page.get_by_role("button", name="Save", exact=True).click()
    assert response.value.ok
    page.select_option("#save-list", "clan-browser")
    with page.expect_response(lambda r: r.url.endswith("/api/load")) as response:
        page.get_by_role("button", name="Load", exact=True).click()
    assert response.value.ok
    page.locator("#tab-clans").click()
    expect(page.locator("#clan-detail")).to_contain_text("compensation")
    assert not errors, errors
    browser.close()
    server.should_exit = True
    thread.join(5)
    print(
        "Browser verified: storm, competing claims, investigation, vote, war, "
        "contest, ceasefire, peace, save/load."
    )
