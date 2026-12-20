"""Exercise the normal first-contact scenario with Chromium and the actual dashboard."""

import os
import socket
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread

import uvicorn
from playwright.sync_api import expect, sync_playwright

from civilization.village.api import create_village_app
from civilization.village.factory import build_village

with TemporaryDirectory() as saves, socket.socket() as listener, sync_playwright() as playwright:
    listener.bind(("127.0.0.1", 0))
    listener.listen()
    port = listener.getsockname()[1]
    app = create_village_app(
        lambda village: build_village("mock", village or "first_contact")[0], saves_dir=Path(saves)
    )
    server = uvicorn.Server(uvicorn.Config(app, log_level="error"))
    thread = Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
    thread.start()
    browser = playwright.chromium.launch(args=["--single-process", "--in-process-gpu"])
    origin = f"http://127.0.0.1:{port}"
    page = browser.new_page(base_url=origin, viewport={"width": 1440, "height": 960})
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    # Capture the actual Three.js scene when the renderer adds its first object.
    page.route(
        "**/app.js",
        lambda route: route.fulfill(
            response=(response := route.fetch()),
            body="""const addToScene = THREE.Scene.prototype.add;
                THREE.Scene.prototype.add = function (...objects) {
                  window.testVillageScene = this;
                  return addToScene.apply(this, objects);
                };"""
            + response.text(),
        ),
    )
    page.goto(origin)
    expect(page.locator("#world")).to_be_visible()
    expect(page.locator("#map")).to_be_hidden()
    page.wait_for_function("""() => {
      const scene = window.testVillageScene;
      return scene?.getObjectByName('Riverside') && scene.getObjectByName('Hill')
        && scene.getObjectByName('Mountain pass gate')
        && scene.getObjectByName('market pantry').count === 5
        && scene.getObjectByName('hill_market pantry').count === 2
        && scene.getObjectByName('forest log pile').count === 3
        && scene.getObjectByName('hill_forest log pile').count === 8;
    }""")
    expect(page.locator("#pass-status")).to_contain_text("closed until day 3")
    expect(page.locator("#settlement-stocks")).to_contain_text("Riverside")
    expect(page.locator("#settlement-stocks")).to_contain_text("Hill")

    def step(ticks):
        result = page.request.post(f"/api/step?ticks={ticks}")
        assert result.ok, result.text()
        tick = result.json()["tick"]
        page.wait_for_function("(tick) => state.snap.tick === tick", arg=tick)
        return result.json()["events"]

    step(120)
    expect(page.locator("#pass-status")).to_contain_text("opened on day 3")
    expect(page.locator("#pass-status")).to_contain_text("The two villages have not met yet.")
    page.wait_for_function("() => !window.testVillageScene.getObjectByName('Mountain pass gate')")
    events = step(360)
    encounter = next(e for e in events if e["type"] == "first_contact")
    snapshot = page.request.get("/api/snapshot").json()
    groups = {
        cid: name
        for name, stock in snapshot["first_contact"]["settlements"].items()
        for cid in stock["citizens"]
    }
    assert any(
        e["type"] == "trade_accepted" and groups[e["actor"]] != groups[e["target"]] for e in events
    )
    expect(page.locator("#pass-status")).to_contain_text(
        f"They first met on day {encounter['tick'] // 40}"
    )
    expect(page.locator("#pass-status")).to_contain_text("They are at peace")
    page.get_by_text("First-contact chronicle", exact=True).click()
    expect(page.locator("#contact-chronicle")).to_contain_text("First contact:")
    expect(page.locator("#contact-chronicle")).to_contain_text("Trade done:")

    actor = next(c["name"] for c in snapshot["citizens"] if c["id"] == encounter["actor"])
    page.locator("#tab-people").click()
    page.locator("#citizens button", has_text=actor).click()
    expect(page.locator("#inspector")).to_contain_text("Visitors met")
    if path := os.environ.get("FIRST_CONTACT_SCREENSHOT"):
        page.locator(".map-frame").screenshot(path=path)
    page.locator("#tab-events").click()
    for event in ("drought", "winter", "storm"):
        page.select_option("#exp-type", event)
        with page.expect_response(lambda r: r.url.endswith("/api/environment")) as response:
            page.get_by_role("button", name="Apply event").click()
        assert response.value.ok, response.value.text()
    step(1)
    page.wait_for_function("""() => ['snow', 'rain', 'dry earth'].every(
      name => window.testVillageScene.getObjectByName(name)?.isInstancedMesh
    )""")
    if path := os.environ.get("FIRST_CONTACT_WEATHER_SCREENSHOT"):
        page.locator(".map-frame").screenshot(path=path)
    assert not errors, errors
    browser.close()
    server.should_exit = True
    thread.join(5)
    print("Browser verified both 3D settlements, pass, trade, inspector and overlapping weather.")
