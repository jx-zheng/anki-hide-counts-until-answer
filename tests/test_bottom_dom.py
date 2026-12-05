"""Bottom-bar behavior against the Anki 25.09.2 reviewer markup.

Anki redraws ``#middle`` (``showQuestion`` sets ``innerHTML``) before
``reviewer_did_show_question``. If the previous card was whitelisted, the
watcher is still in hide mode and will park the new question's counts.
Stock mode must put those counts back on ``#ansbut``.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from hide_counts_until_answer.counts_dom import answer_row_script, bottom_bar_script

# qt/aqt/reviewer.py at the 25.09.2 tag: _bottomHTML, _showAnswerButton, _remaining.
BOTTOM_SHELL = """
<center id=outer>
<table id=innertable width=100% cellspacing=0 cellpadding=0>
<tr>
<td align=start valign=top class=stat>
<button title="Edit (E)" onclick="pycmd('edit');">Edit</button></td>
<td align=center valign=top id=middle>
</td>
<td align=end valign=top class=stat>
<button title="More (M)" onclick="pycmd('more');">
More ▾
<span id=time class=stattxt></span>
</button>
</td>
</tr>
</table>
</center>
<script>
time = 0;
timerStopped = false;
</script>
"""

ANSWER_MIDDLE = """
<center><table cellpadding=0 cellspacing=0><tr>
<td align=center><button title="1" data-ease="1" onclick='pycmd("ease1");'>Again<span class="nobold">&lt;1m</span></button></td>
<td align=center><button id="defease" title="2" data-ease="2" onclick='pycmd("ease2");'>Hard<span class="nobold">&lt;6m</span></button></td>
<td align=center><button title="3" data-ease="3" onclick='pycmd("ease3");'>Good<span class="nobold">&lt;10m</span></button></td>
<td align=center><button title="4" data-ease="4" onclick='pycmd("ease4");'>Easy<span class="nobold">4d</span></button></td>
</tr></table>
"""


def _question_middle(new: int, learn: int, review: int, underline: int) -> str:
    """Same shape as Reviewer._remaining wrapped by _showAnswerButton."""

    counts = [str(new), str(learn), str(review)]
    counts[underline] = f"<u>{counts[underline]}</u>"
    remaining = (
        f"\n<span class=new-count>{counts[0]}</span> +\n"
        f"<span class=learn-count>{counts[1]}</span> +\n"
        f"<span class=review-count>{counts[2]}</span>\n"
    )
    button = (
        "<button title=\"Space\" id=\"ansbut\" onclick='pycmd(\"ans\");'>"
        f"Show Answer<span class=stattxt>{remaining}</span></button>"
    )
    return (
        "<table cellpadding=0><tr><td class=stat2 align=center>"
        f"{button}</td></tr></table>"
    )


_NODE_RUNNER = r"""
import { createRequire } from "module";
import { readFileSync } from "fs";

const require = createRequire(process.env.JSDOM_FROM);
const { JSDOM } = require("jsdom");

const shell = readFileSync(process.argv[2], "utf8");
const questionA = readFileSync(process.argv[3], "utf8");
const questionB = readFileSync(process.argv[4], "utf8");
const answer = readFileSync(process.argv[5], "utf8");
const hide = readFileSync(process.argv[6], "utf8");
const stock = readFileSync(process.argv[7], "utf8");
const show = readFileSync(process.argv[8], "utf8");
const modeOnlyStock = readFileSync(process.argv[9], "utf8");
const modeOnlyShow = readFileSync(process.argv[10], "utf8");
const modeOnlyHide = readFileSync(process.argv[11], "utf8");

function page() {
  return new JSDOM(`<!doctype html><body>${shell}</body>`, {
    pretendToBeVisual: true,
    runScripts: "dangerously",
  });
}

function run(dom, source) {
  const script = dom.window.document.createElement("script");
  script.textContent = source;
  dom.window.document.body.appendChild(script);
}

function showQuestion(dom, html) {
  // reviewer-bottom.ts showQuestion → showAnswer → #middle.innerHTML
  dom.window.document.getElementById("middle").innerHTML = html;
}

function flush() {
  return new Promise((resolve) => setTimeout(resolve, 0));
}

function countHost(doc) {
  const button = doc.getElementById("ansbut");
  if (!button) return null;
  for (const child of button.children) {
    if (child.tagName === "SPAN" && child.classList.contains("stattxt")) return child;
  }
  return null;
}

function visible(host) {
  if (!host) return false;
  if (host.closest("#hcu-count-park")) return false;
  if (host.getAttribute("data-hcu-concealed") === "1") return false;
  if (host.style.getPropertyValue("visibility") === "hidden") return false;
  return true;
}

function editButton(doc) {
  const buttons = [...doc.querySelectorAll("td.stat button")];
  return buttons.find((button) => !button.querySelector("#time")) || null;
}

function assertAnswerCountsStayOutOfTheBar(doc, label) {
  if (doc.getElementById("hcu-count-reveal")) {
    throw new Error(label + ": custom reveal overlay is back");
  }
  if ([...doc.querySelectorAll("[style]")].some((node) => (node.getAttribute("style") || "").includes("20px"))) {
    throw new Error(label + ": grow-row is back");
  }
  const edit = editButton(doc);
  if (edit && edit.querySelector(".new-count")) {
    throw new Error(label + ": counts are mounted on Edit");
  }
  if (doc.querySelector("#middle .new-count, #middle .learn-count, #middle .review-count")) {
    throw new Error(label + ": counts are inside the answer bar");
  }
  const parked = doc.querySelector("#hcu-count-park .learn-count u");
  if (!parked || parked.textContent !== "3") {
    throw new Error(label + ": parked answer counts were lost");
  }
  if (visible(doc.querySelector("#hcu-count-park .stattxt"))) {
    throw new Error(label + ": parked counts are visible in the bar");
  }
}

const whitelisted = page();
showQuestion(whitelisted, questionA);
run(whitelisted, hide);
await flush();
const hidden = countHost(whitelisted.window.document);
if (hidden) throw new Error("whitelisted question still has counts on Show Answer");

showQuestion(whitelisted, questionB);
await flush();
const stolen = countHost(whitelisted.window.document);
if (visible(stolen)) {
  throw new Error("precondition failed: watcher did not hide the next question");
}

run(whitelisted, stock);
await flush();
const doc = whitelisted.window.document;
const restored = countHost(doc);
if (!visible(restored)) throw new Error("stock counts are not visible: " + (restored && restored.outerHTML));
const underlined = restored.querySelector("u");
if (!underlined || underlined.textContent !== "9") {
  throw new Error("wrong queue underline: " + restored.innerHTML);
}
if (restored.querySelector(".new-count").textContent !== "4") {
  throw new Error("restored the previous card: " + restored.innerHTML);
}
if (doc.querySelector("#time").style.getPropertyValue("visibility") === "hidden") {
  throw new Error("timer was hidden");
}
const eases = [...doc.querySelectorAll("#middle button[data-ease]")];
if (eases.length !== 0) throw new Error("question gained ease buttons");

const early = page();
showQuestion(early, questionA);
run(early, hide);
await flush();
run(early, modeOnlyStock);
showQuestion(early, questionB);
await flush();
const earlyHost = countHost(early.window.document);
if (!visible(earlyHost)) throw new Error("mode-only stock still hid the next question");
if (earlyHost.querySelector(".review-count u").textContent !== "9") {
  throw new Error("mode-only stock showed the previous card: " + earlyHost.innerHTML);
}

const answered = page();
showQuestion(answered, questionA);
run(answered, hide);
await flush();
const hiddenOnFront = countHost(answered.window.document);
if (hiddenOnFront) {
  throw new Error("whitelisted question still has counts on Show Answer");
}
showQuestion(answered, answer);
await flush();
run(answered, show);
await flush();
assertAnswerCountsStayOutOfTheBar(answered.window.document, "show after flip");
const buttons = [...answered.window.document.querySelectorAll("#middle button[data-ease]")];
if (buttons.map((button) => button.getAttribute("data-ease")).join(",") !== "1,2,3,4") {
  throw new Error("ease buttons changed");
}

// card_will_show sets the mode before Anki replaces #middle. The watcher
// must reveal on that replacement, which is showAnswer.
const flipped = page();
showQuestion(flipped, questionA);
run(flipped, hide);
await flush();
run(flipped, modeOnlyShow);
showQuestion(flipped, answer);
await flush();
assertAnswerCountsStayOutOfTheBar(flipped.window.document, "showAnswer observer");
run(flipped, modeOnlyHide);
showQuestion(flipped, questionB);
await flush();
const nextFront = countHost(flipped.window.document);
if (visible(nextFront)) throw new Error("next question still shows counts");
const editAfter = editButton(flipped.window.document);
if (editAfter && editAfter.querySelector(".new-count")) {
  throw new Error("answer counts stuck on Edit");
}

const plain = page();
showQuestion(plain, questionA);
const untouched = countHost(plain.window.document);
if (!visible(untouched)) throw new Error("stock question is missing counts");
if (untouched.querySelector(".learn-count u").textContent !== "3") {
  throw new Error("stock question counts changed before the add-on ran");
}
run(plain, stock);
await flush();
const stockHost = countHost(plain.window.document);
if (!visible(stockHost)) throw new Error("non-whitelist question hid counts");
if (stockHost.querySelector(".learn-count u").textContent !== "3") {
  throw new Error("non-whitelist counts changed: " + stockHost.innerHTML);
}
if (plain.window.document.getElementById("hcu-count-park")) {
  throw new Error("non-whitelist question parked counts");
}
showQuestion(plain, answer);
await flush();
run(plain, stock);
await flush();
const plainDoc = plain.window.document;
if (plainDoc.querySelector("[data-hcu-concealed]")) {
  throw new Error("non-whitelist answer concealed a node");
}
if (plainDoc.getElementById("hcu-count-reveal")) {
  throw new Error("non-whitelist answer injected a reveal");
}
const plainEdit = editButton(plainDoc);
if (plainEdit && plainEdit.querySelector(".new-count")) {
  throw new Error("non-whitelist answer mounted counts on Edit");
}
const plainEases = [...plainDoc.querySelectorAll("#middle button[data-ease]")];
if (plainEases.map((button) => button.getAttribute("data-ease")).join(",") !== "1,2,3,4") {
  throw new Error("non-whitelist ease buttons changed");
}

const noDue = page();
showQuestion(noDue, questionA);
run(noDue, hide);
await flush();
if (!noDue.window.document.documentElement.getAttribute("data-hcu-html")) {
  throw new Error("counts were not remembered");
}
showQuestion(noDue, `<table cellpadding=0><tr><td class=stat2 align=center><button id="ansbut">Show Answer<span class=stattxt></span></button></td></tr></table>`);
await flush();
if (noDue.window.document.documentElement.getAttribute("data-hcu-html")) {
  throw new Error("stale counts kept after due counts were turned off");
}
if (noDue.window.document.getElementById("hcu-count-park")) {
  throw new Error("stale park kept after due counts were turned off");
}
console.log("bottom bar regression ok");
"""


def _jsdom_node_path() -> str:
    candidates = [
        Path("/tmp/hcu-dom/node_modules"),
        Path("/tmp/hcu-jsdom-cache/node_modules"),
    ]
    for path in candidates:
        if (path / "jsdom").is_dir():
            return str(path)
    cache = Path("/tmp/hcu-jsdom-cache")
    cache.mkdir(parents=True, exist_ok=True)
    if not (cache / "package.json").is_file():
        (cache / "package.json").write_text('{"private": true}\n', encoding="utf8")
    subprocess.run(
        ["npm", "install", "jsdom@25", "--silent"],
        cwd=cache,
        check=True,
    )
    return str(cache / "node_modules")


def test_whitelisted_question_then_other_question_keeps_counts(tmp_path: Path) -> None:
    if shutil.which("node") is None:
        pytest.fail("node is required to run the bottom-bar regression")
    node_path = _jsdom_node_path()
    files = {
        "shell.html": BOTTOM_SHELL,
        "question-a.html": _question_middle(12, 3, 40, underline=1),
        "question-b.html": _question_middle(4, 5, 9, underline=2),
        "answer.html": ANSWER_MIDDLE,
        "hide.js": bottom_bar_script("hide"),
        "stock.js": bottom_bar_script("stock"),
        "show.js": bottom_bar_script("show"),
        "mode-only-stock.js": bottom_bar_script("stock", apply=False),
        "mode-only-show.js": bottom_bar_script("show", apply=False),
        "mode-only-hide.js": bottom_bar_script("hide", apply=False),
        "run.mjs": _NODE_RUNNER,
    }
    for name, contents in files.items():
        (tmp_path / name).write_text(contents, encoding="utf8")
    parent = str(Path(node_path).parent / "package.json")
    if not Path(parent).is_file():
        parent = str(Path(node_path).parent / "node_modules" / "jsdom" / "package.json")
    env = dict(os.environ)
    env["JSDOM_FROM"] = parent
    subprocess.run(
        [
            "node",
            str(tmp_path / "run.mjs"),
            str(tmp_path / "shell.html"),
            str(tmp_path / "question-a.html"),
            str(tmp_path / "question-b.html"),
            str(tmp_path / "answer.html"),
            str(tmp_path / "hide.js"),
            str(tmp_path / "stock.js"),
            str(tmp_path / "show.js"),
            str(tmp_path / "mode-only-stock.js"),
            str(tmp_path / "mode-only-show.js"),
            str(tmp_path / "mode-only-hide.js"),
        ],
        check=True,
        cwd=tmp_path,
        env=env,
    )


_ROW_RUNNER = r"""
import { createRequire } from "module";
import { readFileSync } from "fs";

const require = createRequire(process.env.JSDOM_FROM);
const { JSDOM } = require("jsdom");
const [shell, answerMiddle, show, clear, html] = process.argv
  .slice(2, 7)
  .map((path) => readFileSync(path, "utf8"));

const dom = new JSDOM("<!doctype html><body>" + shell + "</body>", {
  pretendToBeVisual: true,
  runScripts: "dangerously",
});
const doc = dom.window.document;
function run(source) {
  const script = doc.createElement("script");
  script.textContent = "window.__hcuResult = " + source.trim();
  doc.body.appendChild(script);
  return dom.window.__hcuResult;
}
doc.getElementById("middle").innerHTML = answerMiddle;
const rows = () => doc.querySelectorAll("#hcu-answer-counts");

// Nothing parked yet: nothing is drawn.
run(show);
if (rows().length) throw new Error("row drawn without parked counts");

doc.documentElement.setAttribute("data-hcu-html", html);
run(show);
run(show);
if (rows().length !== 1) throw new Error("row count after two shows: " + rows().length);
const row = rows()[0];
const outer = doc.getElementById("outer");
if (outer.firstElementChild !== row) throw new Error("row is not the first child of #outer");
if (row.nextElementSibling !== doc.getElementById("innertable")) {
  throw new Error("row is not directly above the bar table");
}
if (row.closest("#middle") || row.closest("button") || row.closest("td")) {
  throw new Error("row is inside the buttons or the bar table");
}
if (row.style.position) throw new Error("row is positioned: " + row.style.cssText);
if (row.style.height !== "18px") throw new Error("row height: " + row.style.cssText);
const marked = row.querySelector(".learn-count u");
if (!marked || marked.textContent !== "3") throw new Error("counts missing: " + row.innerHTML);
const labels = doc.querySelectorAll("#middle .nobold");
if (labels.length !== 4) throw new Error("interval labels changed: " + labels.length);
if (doc.querySelectorAll("#middle button[data-ease]").length !== 4) {
  throw new Error("ease buttons changed");
}

// The next question: the row goes.
run(clear);
if (rows().length) throw new Error("row stayed on the next question");
run(clear);
console.log("row ok");
"""


def test_answer_counts_row_sits_above_the_interval_labels(tmp_path: Path) -> None:
    if shutil.which("node") is None:
        pytest.fail("node is required to run the answer row regression")
    node_path = _jsdom_node_path()
    html = (
        '<span class=new-count>12</span> + '
        '<span class=learn-count><u>3</u></span> + '
        '<span class=review-count>40</span>'
    )
    files = {
        "shell.html": BOTTOM_SHELL,
        "answer.html": ANSWER_MIDDLE,
        "show.js": answer_row_script(True),
        "clear.js": answer_row_script(False),
        "html.txt": html,
        "run.mjs": _ROW_RUNNER,
    }
    for name, contents in files.items():
        (tmp_path / name).write_text(contents, encoding="utf8")
    parent = str(Path(node_path).parent / "package.json")
    if not Path(parent).is_file():
        parent = str(Path(node_path).parent / "node_modules" / "jsdom" / "package.json")
    env = dict(os.environ)
    env["JSDOM_FROM"] = parent
    subprocess.run(
        [
            "node",
            str(tmp_path / "run.mjs"),
            str(tmp_path / "shell.html"),
            str(tmp_path / "answer.html"),
            str(tmp_path / "show.js"),
            str(tmp_path / "clear.js"),
            str(tmp_path / "html.txt"),
        ],
        check=True,
        cwd=tmp_path,
        env=env,
    )
