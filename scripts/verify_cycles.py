#!/usr/bin/env python3
"""Run the patched assembler against work_real and verify the Cycles (64-65) two-page spread fix (#3),
plus the flat layout (#1) and the two-page ad sub-bundle (#2) on real data."""
import subprocess
import sys
from pathlib import Path

from PIL import Image

WORK = Path("/home/z/my-project/work_real")
SCRIPT = Path("/home/z/my-project/download/assemble_issue.py")
ISSUE = WORK / "Analog.1985-01"

subprocess.run([sys.executable, "-m", "py_compile", str(SCRIPT)], check=True)
print("[check] syntax: OK")

res = subprocess.run([sys.executable, "-I", str(SCRIPT), str(WORK)], capture_output=True, text=True)
print("=== assembler exit:", res.returncode, "===")
print(res.stdout.strip())
if res.stderr.strip():
    print("STDERR:", res.stderr.strip()[:2000])
if res.returncode != 0:
    sys.exit(1)

illus = ISSUE / "illustrations"
spread = illus / "p0064-0065-spread.png"
print("\n[#3] Cycles spread p0064-0065-spread.png exists:", spread.exists())
if spread.exists():
    im = Image.open(spread)
    print("     size:", im.size, "(expect roughly 2x a single page width, non-blank)")
    g = im.convert("L").histogram()
    print("     non-white ratio:", round(1 - g[255] / sum(g), 3))

leftovers = sorted(p.name for p in illus.glob("p006[45]-fig*.png"))
print("[#3] leftover per-page crops for 0064/0065 (expect empty):", leftovers or "(none)")

cycles_md = list(ISSUE.glob("064-cycles.md"))
print("\n[#1] flat Cycles .md at issue root:", cycles_md[0].name if cycles_md else "MISSING")
if cycles_md:
    txt = cycles_md[0].read_text(encoding="utf-8")
    print("[#1] back-link is flat contents.md:", "[← Back to Contents](contents.md)" in txt)
    print("[#3] spread referenced in Cycles .md:", "p0064-0065-spread" in txt)
    for line in txt.splitlines():
        if "p0064-0065-spread" in line:
            print("     image line:", line.strip()[:140])
    print("[#3] Cycles body text present (page 64 opening):", "At first there was no space" in txt)
    print("[#3] Cycles body text present (page 65 continuation):", "Another novice joined the taunting" in txt)

ad_spread = ISSUE / "advertisements" / "illustrations" / "p0002-0003-spread.png"
print("\n[#2] two-page ad spread p0002-0003-spread.png exists:", ad_spread.exists())
if ad_spread.exists():
    print("     size:", Image.open(ad_spread).size)
ad_idx = ISSUE / "advertisements" / "contents.md"
print("[#2] advertisements/contents.md exists:", ad_idx.exists())
top_contents = (ISSUE / "contents.md").read_text(encoding="utf-8")
print("[#2] top-level contents links ad index once:", "advertisements/contents.md" in top_contents)

print("\n[summary] all story spreads:", sorted(p.name for p in illus.glob("*spread*.png")))
print("[summary] all ad spreads:", sorted(p.name for p in (ISSUE / "advertisements" / "illustrations").glob("*spread*.png")))
