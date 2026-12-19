"""Verify founding, crop growth and persistent weather in the live 3D dashboard."""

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
        lambda village: build_village("mock", village or "first_contact_frontier")[0],
        saves_dir=Path(saves),
    )
    server = uvicorn.Server(uvicorn.Config(app, log_level="error"))
    thread = Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
    thread.start()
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
    expect(page.locator("#frontier-status")).to_contain_text("0 fields planted")
    assert page.evaluate(
        "state.snap.buildings.filter(b => b.kind === 'home').every(b => b.planned)"
    )

    def screenshot(name):
        if directory := os.environ.get("FRONTIER_SCREENSHOTS"):
            page.locator(".map-frame").screenshot(path=Path(directory) / f"frontier-{name}.png")

    def step(ticks):
        result = page.request.post(f"/api/step?ticks={ticks}")
        assert result.ok, result.text()
        page.wait_for_function("(tick) => state.snap.tick === tick", arg=result.json()["tick"])

    def schedule(kind):
        page.select_option("#exp-type", kind)
        with page.expect_response(lambda r: r.url.endswith("/api/environment")) as response:
            page.get_by_role("button", name="Apply event").click()
        assert response.value.ok, response.value.text()

    screenshot("start")
    for _ in range(50):
        step(3)
        if page.evaluate("Object.keys(state.snap.frontier.crops).length > 0"):
            break
    crop_site = page.evaluate("Object.keys(state.snap.frontier.crops)[0]")
    assert crop_site
    name = crop_site + " growing crop"
    page.wait_for_function("name => window.testVillageScene.getObjectByName(name)", arg=name)
    height = page.evaluate("name => window.testVillageScene.getObjectByName(name).scale.y", name)
    step(5)
    page.wait_for_function(
        "([name, before]) => window.testVillageScene.getObjectByName(name)?.scale.y > before",
        arg=[name, height],
    )
    screenshot("crops")

    schedule("storm")
    step(1)
    expect(page.locator("#active-events")).to_contain_text("Flooded fields")
    page.wait_for_function("() => window.testVillageScene.getObjectByName('rain')")
    step(40)
    page.wait_for_function("() => window.testVillageScene.getObjectByName('rain')")
    assert page.evaluate("state.snap.active_events.some(e => e.type === 'storm')")
    schedule("winter")
    step(1)
    expect(page.locator("#frontier-status")).to_contain_text("0 fields planted")
    page.wait_for_function("name => !window.testVillageScene.getObjectByName(name)", arg=name)
    schedule("hurricane")
    step(1)
    page.wait_for_function("""() => {
      const villages = Object.values(state.snap.first_contact.settlements);
      return villages.every(stock => stock.wood === 0) &&
        !window.testVillageScene.getObjectByName('forest log pile') &&
        window.testVillageScene.getObjectByName('hurricane debris');
    }""")
    screenshot("hurricane")
    with page.expect_response(lambda r: r.url.endswith("/api/expansion")) as response:
        page.get_by_role("button", name="Mark out the site").click()
    assert response.value.ok, response.value.text()
    assert response.value.json()["planned"]
    assert not errors, errors
    browser.close()
    server.should_exit = True
    thread.join(5)
    print("Verified initial camps, visible crop growth, long rain, frost, hurricane and expansion.")
