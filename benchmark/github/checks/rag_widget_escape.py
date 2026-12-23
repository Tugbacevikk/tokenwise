import os, sys

sys.path.insert(0, os.path.dirname(__file__))
import subprocess

from _helpers import require

require("node")

# The widget with a stand-in page: open the box, press keys, look at the box.
PROBE = r"""
const fs = require("fs");
const nodes = {};
const make = () => ({
  style: {}, handlers: {}, value: "", classList: { add() {}, remove() {}, toggle() {}, contains: () => false },
  addEventListener(type, fn) { (this.handlers[type] ||= []).push(fn); },
  dispatch(type, event) { for (const fn of this.handlers[type] || []) fn(event); },
  click() { this.dispatch("click", {}); },
  focus() {}, blur() {}, appendChild() {}, removeChild() {}, insertAdjacentHTML() {},
});
global.document = Object.assign(make(), {
  body: make(), createElement: make, documentElement: make(),
  getElementById: (id) => (nodes[id] ||= make()), querySelector: () => null,
});
global.window = Object.assign(make(), { document });
global.addEventListener = window.addEventListener.bind(window);
eval(fs.readFileSync("static/widget.js", "utf-8"));
const box = document.getElementById("btu-chat-box");
const press = (key) => {
  const event = { key, code: key, keyCode: key === "Escape" ? 27 : 65, preventDefault() {}, stopPropagation() {} };
  for (const type of ["keydown", "keyup"]) for (const at of [document, window, document.body]) at.dispatch(type, event);
};
box.style.display = "flex";
press("a");
if (box.style.display !== "flex") throw new Error("another key closed the box");
press("Escape");
if (box.style.display !== "none") throw new Error("Escape did not close the box");
press("Escape");
if (box.style.display !== "none") throw new Error("a second Escape opened the box");
"""
assert subprocess.run(["node", "-e", PROBE]).returncode == 0
