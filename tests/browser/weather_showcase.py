"""Verify lightning, hurricane wind and a wealthy merchant in Chromium."""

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
    origin = f"http://127.0.0.1:{listener.getsockname()[1]}"
    app = create_village_app(
        lambda village: build_village("mock", village or "first_contact")[0], saves_dir=Path(saves)
    )
    server = uvicorn.Server(uvicorn.Config(app, log_level="error"))
    worker = Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
    worker.start()
    browser = playwright.chromium.launch(args=["--single-process", "--in-process-gpu"])
    page = browser.new_page(base_url=origin, viewport={"width": 1440, "height": 960})
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))

    def hook(route):
        response = route.fetch()
        route.fulfill(
            response=response,
            body="""const addToScene = THREE.Scene.prototype.add;
                    THREE.Scene.prototype.add = function (...objects) {
                      window.testVillageScene = this;
                      return addToScene.apply(this, objects);
                    };"""
            + response.text(),
        )

    page.route("**/app.js", hook)
    page.goto(origin)
    expect(page.locator("#world")).to_be_visible()
    page.locator("#tab-events").click()  # the event form sits in the "Make something happen" tab

    def schedule(kind):
        page.select_option("#exp-type", kind)
        with page.expect_response(lambda r: r.url.endswith("/api/environment")) as response:
            page.get_by_role("button", name="Apply event").click()
        assert response.value.ok, response.value.text()

    def step(ticks):
        response = page.request.post(f"/api/step?ticks={ticks}")
        assert response.ok, response.text()
        tick = response.json()["tick"]
        page.wait_for_function("(tick) => state.snap?.tick === tick", arg=tick)
        return response.json()["events"]

    def snapshot(name):
        if directory := os.environ.get("WEATHER_SCREENSHOTS"):
            page.locator(".map-frame").screenshot(path=Path(directory) / f"{name}.png")

    schedule("storm")
    step(1)
    page.wait_for_function("() => window.testVillageScene.getObjectByName('rain')")
    assert not page.evaluate("Boolean(window.testVillageScene.getObjectByName('hurricane debris'))")
    events = step(2)
    assert any(e["type"] == "lightning_struck" for e in events)
    page.wait_for_function(
        "() => window.testVillageScene.getObjectByName('lightning bolt').visible"
    )
    page.wait_for_function("() => window.testVillageScene.getObjectByName('lightning fires')")
    snapshot("village-lightning")
    schedule("wealthy_trader")
    step(1)
    page.wait_for_function("""() => {
        const model = window.testVillageScene.getObjectByName('wealthy merchant');
        const visitor = state.snap.citizens.find(c => c.wealthy_merchant);
        const market = state.snap.buildings.find(b => b.id === 'market');
        return model?.visible && visitor?.color === '#edb62f'
          && visitor.x === market.door[0] && visitor.y === market.door[1];
    }""")
    snapshot("village-golden-merchant")
    schedule("hurricane")
    step(1)
    page.wait_for_function("""() => ['hurricane debris','hurricane wind bands'].every(
      name => window.testVillageScene.getObjectByName(name)?.isInstancedMesh
    )""")
    snapshot("village-hurricane-wind")
    assert not errors, errors
    browser.close()
    server.should_exit = True
    worker.join(5)
    print("Verified rain, lightning fire, golden market arrival, and separate hurricane wind.")
