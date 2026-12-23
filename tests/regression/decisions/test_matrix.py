"""The 50 pairwise rows PW-01..50 of matrix.md, read from that table and run one by one.

Each row gets its own small knowledge base: `guide/target.md` (8 sections, one of them linked from another page), a
second page that looks the same when the row says that several pages match, and `other.md`."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from regression.decisions.common import NEW, UPDATE, Case, says

TABLE = Path(__file__).with_name("matrix.md")
COLS = [
    "id",
    "path",
    "name",
    "title",
    "bytes",
    "shape",
    "meaning",
    "version",
    "kind",
    "links",
    "match",
    "base",
    "rule",
    "current",
    "wanted",
]
ROWS = [dict(zip(COLS, [c.strip() for c in line.strip("| \n").split(" | ")], strict=True))
        for line in TABLE.read_text(encoding="utf-8").splitlines() if re.match(r"\| PW-\d\d \|", line)]  # fmt: skip
T = "guide/target.md"
NAMES = {"เหมือน": "target", "สะกดผิด": "targte", "เติม suffix": "target-v2", "ต่าง": "zebra"}
TITLES = {"เหมือน": "Target page", "เปลี่ยน": "Brand new words", "ตรงกับหน้าอื่น": "Other topic", "หาย": None}
SAYS = {"ชนิดไม่ตรง path": "marked", "ลิงก์ไม่ resolve": "do not resolve", "same bytes": "same bytes", "ไม่เหลือ section เดิม": "keeps none"}  # fmt: skip  # noqa: E501
seen: dict[str, tuple[dict[str, str], str, list[str], list[str]]] = {}


def page(title: str | None = "Target page", heads: list[str] | None = None, body: str = "must", extra: str = "") -> str:
    heads = heads or [f"Part {w}" for w in ["alpha", "beta", "gamma", "delta", "epsilon", "zeta", "eta", "theta"]]
    fm = f"---\ntitle: {title}\n---\n\n" if title else ""
    return fm + "\n".join(f"## {h}\n\nEach item of {h.lower()} {body} be checked.\n" for h in heads) + extra


def variant(r: dict[str, str]) -> str:
    """The uploaded text that the row describes."""
    heads = [f"Part {w}" for w in ["alpha", "beta", "gamma", "delta", "epsilon", "zeta", "eta", "theta"]]
    if r["shape"] == "หายมาก":
        heads = heads[:2]
    elif r["shape"] == "หายทั้งหมด" or r["match"] == "ไม่พบ":
        heads = [f"Chapter {w}" for w in ["one", "two", "three", "four"]]
    elif r["shape"] == "เพิ่ม":
        heads = [*heads, "Part iota"]
    elif r["shape"] == "สลับ":
        heads = heads[::-1]
    if r["links"] == "anchor หาย" and "Part alpha" in heads:
        heads[heads.index("Part alpha")] = "Part first"
    body = {"เทียบเท่า": "has to", "เปลี่ยน": "should", "ขัดแย้ง": "must not"}[r["meaning"]]
    extra = {"เสีย": "\nSee [gone](missing.md).\n", "เพิ่ม": "\nSee [other](/other.md).\n"}.get(r["links"], "")
    return page(TITLES[r["title"]], heads, body, extra)


@pytest.mark.parametrize("r", ROWS, ids=[r["id"] for r in ROWS])
def test_matrix_row(r, make_env):
    old_page = page(extra="\nSee [gone](missing.md).\n") if r["bytes"] == "= หน้าอื่น" and r["links"] == "เสีย" else page()

    def kb(docs):
        for p in docs.rglob("*.md"):
            p.unlink()
        (docs / "guide").mkdir(exist_ok=True)
        # LF on Windows too: "same bytes" compares the raw file with the upload
        (docs / T).write_text(old_page, newline="\n")
        (docs / "other.md").write_text(
            "---\ntitle: Other topic\n---\n\nSee [alpha](guide/target.md#part-alpha).\n", newline="\n"
        )
        if r["match"] == "หลายหน้า":
            (docs / "archive").mkdir()
            (docs / "archive" / "target.md").write_text(page(body="may"), newline="\n")

    env = make_env("M", edit=kb)
    text = {"เดิม": old_page, "= หน้าอื่น": old_page}.get(r["bytes"]) or variant(r)
    if r["bytes"] == "= เวอร์ชันเก่า":  # v1 of the base, v2 = these bytes, v3 = the base again; then they come back
        env.up({T: text})
        env.up({T: old_page})
    if r["base"] == "ฐานเก่า":  # somebody else's edit went in between
        env.up({T: old_page + "\nEdit of a colleague.\n"})
    dest = T if r["path"] == "ตรง" else f"new/{NAMES[r['name']]}.md"
    plan = env.plan({dest: text}, kind={"new": NEW, "update": UPDATE}[r["kind"]])
    f = plan["files"][0]
    action = (
        "SKIP"
        if f.get("unchanged") or f["detected_as"] == "unchanged"
        else {NEW: "CREATE", UPDATE: "UPDATE"}[f["detected_as"]]
    )
    words = [k for k, w in SAYS.items() if says(plan, w)]
    likely = bool(says(plan, "looks like"))
    rules = [x["rule"] for x in plan["reviews"]]
    seen[r["id"]] = (r, action, words + ["likely"] * likely, rules)
    want = [k for k in SAYS if k in r["current"]]
    assert (action, sorted(words)) == (r["current"].split()[0], sorted(want)), plan["warnings"]


def test_matrix_summary():
    """What the 50 rows say together (rules R1..R19)."""
    if len(seen) < len(ROWS):
        pytest.skip("needs the whole table")
    case = Case("MATRIX")
    maybe = [i for i, (r, _, _, _) in seen.items() if "likely" in r["current"]]
    case.note(
        "rows where a `likely` suggestion was expected to be possible / given",
        f"{len(maybe)} / {[i for i in maybe if 'likely' in seen[i][2]]}",
    )
    review = {i: w for i, (r, _, _, w) in seen.items() if "REVIEW" in r["wanted"]}
    silent = {i: seen[i][0]["rule"] for i, w in review.items() if not w}
    case.gap(
        "every row that needs a person asks for a confirmation",
        not silent,
        f"silent in {len(silent)} of {len(review)}: {silent}",
    )
    asked = {i: w for i, (r, _, _, w) in seen.items() if "REVIEW" not in r["wanted"] and w}
    case.gap("no other row asks a person", not asked, asked)
    case.done()
