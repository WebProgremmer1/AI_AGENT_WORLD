// Exercise the production drawing and hit-testing functions without a browser.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const path = require("node:path");
const source = fs.readFileSync(path.join(__dirname, "../src/civilization/village/static/app.js"), "utf8");
const state = {from: {}, glideStart: 0, glideMs: 1};
let click, selected;
const labels = [];
const canvas = {
  width: 1056, height: 720,
  addEventListener(type, fn) { if (type === "click") click = fn; },
  getBoundingClientRect() { return {left: 8, top: 10, width: 528, height: 360}; },
};
const ctx = {
  beginPath() {}, arc() {}, fill() {}, stroke() {},
  fillText(text, x, y, width) { if (width) labels.push(text); },
};
const sandbox = {
  state, canvas, ctx, TILE: 48, ACTIVITY: {}, reducedMotion: false,
  select(id) { selected = id; }, $() { return {}; },
};
const drawing = source.slice(source.indexOf("function citizenPositions"), source.indexOf("// Daylight follows"));
const selection = source.slice(source.indexOf('canvas.addEventListener("click"'), source.lastIndexOf("refresh();"));
vm.runInNewContext(drawing + selection, sandbox);
for (const citizens of JSON.parse(fs.readFileSync(0, "utf8"))) {
  state.snap = {citizens};
  for (const t of [0.5, 1]) {
    labels.length = 0;
    sandbox.drawCitizens(t);
    assert.equal(new Set(labels).size, citizens.length);
    for (const p of state.markers) {
      for (const q of state.markers) {
        if (p !== q) assert.ok(Math.hypot(p.x-q.x,p.y-q.y) >= p.r+q.r);
      }
      selected = null;
      click({clientX: 8+p.x/2, clientY: 10+p.y/2});
      assert.equal(selected, p.id);
    }
  }
  state.from = Object.fromEntries(citizens.map(c => [c.id, c]));
}
