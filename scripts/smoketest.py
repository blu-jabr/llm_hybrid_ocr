#!/usr/bin/env python3
"""Synthetic smoke test for the patched assemble_issue.py (changes #1 flat layout + #2 ad sub-bundle).

Builds a tiny fake issue under scripts/smoketest_workdir/, runs the assembler, and prints
the resulting directory tree + key file contents so we can verify:
  - article .md files live at the issue root (flat), back-links point to contents.md
  - advertisements/ is a self-contained sub-bundle (contents.md + illustrations/)
  - ad images render below ad text; facing two-page ads stitch into one spread image
  - top-level contents.md links once to advertisements/contents.md
"""
import json
import shutil
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw

WORK = Path("/home/z/my-project/scripts/smoketest_workdir")
SCRIPT = Path("/home/z/my-project/download/assemble_issue.py")


def make_page(page_num, page_type, elements, visual_assets=None, source_file=None):
    return {
        "page_num": page_num,
        "source_file": source_file or f"page-{page_num:04d}.png",
        "route_used": "local",
        "model_used": "test",
        "extracted_at": "2026-11-28T00:00:00Z",
        "raw_llm_output": {
            "page_type": page_type,
            "printed_page_number": str(page_num),
            "elements": elements,
            "visual_assets": visual_assets or [],
        },
    }


def el(seq, role, text, bbox):
    return {"sequence": seq, "role": role, "content_md": text, "bbox_1000": bbox, "rotation_deg": 0}


def asset(idx, desc, bbox, atype="illustration"):
    return {"bbox_1000": bbox, "description": desc, "type": atype}


def make_png(path, color):
    im = Image.new("RGB", (200, 300), color)
    d = ImageDraw.Draw(im)
    d.text((10, 10), path.stem, fill=(0, 0, 0))
    im.save(path)


def main():
    if WORK.exists():
        shutil.rmtree(WORK)
    (WORK / "raw_text").mkdir(parents=True)
    (WORK / "pages").mkdir(parents=True)

    pages = [
        make_page(1, "front_cover", [el(1, "title", "Analog", [50, 50, 200, 950])]),
        make_page(2, "table_of_contents", [
            el(1, "title", "Analog Science Fiction/Science Fact — January 1985", [50, 50, 150, 950]),
            el(2, "subtitle", "Serial", [160, 50, 260, 950]),
            el(3, "table", "Cycles 3", [270, 50, 400, 950]),
        ]),
        make_page(3, "story", [
            el(1, "title", "Cycles", [100, 100, 200, 900]),
            el(2, "body", "It was a dark and stormy night on the colony world.", [210, 100, 800, 950]),
        ], visual_assets=[asset(1, "a small inset drawing", [810, 100, 950, 900])]),
        make_page(4, "story", [el(1, "body", "The rain fell in cycles, day after day.", [100, 100, 900, 950])]),
        make_page(5, "story", [el(1, "body", "She stared out at the grey horizon.", [100, 100, 900, 950])]),
        make_page(6, "advertisement", [
            el(1, "title", "ACME Widgets", [50, 50, 300, 950]),
            el(2, "body", "Buy the best widgets in the galaxy!", [310, 50, 700, 950]),
        ], visual_assets=[asset(1, "full-page ad artwork left", [50, 50, 950, 950])]),
        make_page(7, "advertisement", [
            el(1, "title", "ACME Widgets Continued", [50, 50, 300, 950]),
            el(2, "body", "Mail order today!", [310, 50, 700, 950]),
        ], visual_assets=[asset(1, "full-page ad artwork right", [50, 50, 950, 950])]),
    ]

    colors = [(220, 220, 220), (240, 240, 200), (250, 250, 250), (250, 250, 250), (250, 250, 250), (255, 230, 230), (230, 255, 230)]
    for p, c in zip(pages, colors):
        (WORK / "raw_text" / f"page-{p['page_num']:04d}.json").write_text(json.dumps(p, indent=2), encoding="utf-8")
        make_png(WORK / "pages" / p["source_file"], c)

    print("=== Running assemble_issue.py ===")
    res = subprocess.run([sys.executable, str(SCRIPT), str(WORK)], capture_output=True, text=True)
    print("STDOUT:\n" + res.stdout)
    if res.stderr:
        print("STDERR:\n" + res.stderr)
    print("exit code:", res.returncode)
    if res.returncode != 0:
        sys.exit(1)

    issue = WORK / "Analog.1985-01"
    print("\n=== Issue directory tree ===")
    for line in sorted(str(p.relative_to(issue)) for p in issue.rglob("*") if p.is_file()):
        print("  " + line)

    print("\n=== Top-level contents.md ===")
    print((issue / "contents.md").read_text())

    print("=== advertisements/contents.md ===")
    print((issue / "advertisements" / "contents.md").read_text())

    print("=== advertisements/ad-p006-*.md (should show spread image below text) ===")
    ad6 = sorted((issue / "advertisements").glob("ad-p006-*.md"))[0]
    print(ad6.read_text())

    print("=== 003-cycles.md (flat at root, back-links to contents.md) ===")
    print((issue / "003-cycles.md").read_text())

    spread = issue / "advertisements" / "illustrations" / "p0006-0007-spread.png"
    print(f"\n=== two-page ad spread image: {spread.name} exists={spread.exists()} size={Image.open(spread).size if spread.exists() else 'N/A'} ===")
    per_page_crops = sorted((issue / "advertisements" / "illustrations").glob("p0006-fig*.png")) + sorted((issue / "advertisements" / "illustrations").glob("p0007-fig*.png"))
    print(f"=== leftover per-page ad crops (should be empty after stitching): {[p.name for p in per_page_crops]} ===")


if __name__ == "__main__":
    main()
