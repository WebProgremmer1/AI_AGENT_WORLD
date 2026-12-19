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
    page.goto(origin)
    expect(page.locator("#map")).to_be_visible()
    expect(page.locator("#world")).to_be_hidden()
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
    assert not errors, errors
    if path := os.environ.get("FIRST_CONTACT_SCREENSHOT"):
        page.locator(".map-frame").screenshot(path=path)
    browser.close()
    server.should_exit = True
    thread.join(5)
    print(
        "Browser verified closed and open pass, first contact, cross-village trade and inspector."
    )
