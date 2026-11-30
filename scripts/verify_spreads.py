#!/usr/bin/env python3
"""Verify the spread-stitch predicate on real Analog.1985-01 data after the body-gate removal.

- Cycles 64-65 (text-bearing T/T opening spread): real page PNGs provided by the user.
- 130-131 (mid-story full-page illustration + text-over-half spread): page PNGs were NOT
  provided, so placeholder scans are synthesized solely to drive the assembler's real stitch
  code path end-to-end. The resulting p0130-0131-spread.png has PLACEHOLDER content -- its
  existence proves the detection predicate fires; the real artwork will be stitched when the
  user runs their full work/ tree (which has the real page-0130/0131.png).
- two-page advertisement 2-3 (#2): real page PNGs.
"""
import shutil
import subprocess
import sys
from pathlib import Path

from PIL import Image

WORK = Path("/home/z/my-project/work_real")
SCRIPT = Path("/home/z/my-project/download/assemble_issue.py")
ISSUE = WORK / "Analog.1985-01"
PAGES = WORK / "pages"
UPLOAD = Path("/home/z/my-project/upload")

# Ensure real Cycles PNGs are present.
for n in (64, 65):
    dst = PAGES / f"page-{n:04d}.png"
    if not dst.exists():
        shutil.copy(UPLOAD / f"page-{n:04d}.png", dst)

# Synthesize placeholder scans for 130/131 (not provided) so the assembler's stitch path runs.
for n, color in ((130, (130, 130, 130)), (131, (80, 80, 80))):
    dst = PAGES / f"page-{n:04d}.png"
    if not dst.exists():
        Image.new("RGB", (1000, 1400), color).save(dst)

subprocess.run([sys.executable, "-m", "py_compile", str(SCRIPT)], check=True)
print("[check] syntax: OK")

res = subprocess.run([sys.executable, "-I", str(SCRIPT), str(WORK)], capture_output=True, text=True)
print("=== assembler exit:", res.returncode, "===")
print(res.stdout.strip())
if res.stderr.strip():
    print("STDERR:", res.stderr.strip()[:1500])
if res.returncode != 0:
    sys.exit(1)

illus = ISSUE / "illustrations"


def check_story_spread(name, real):
    p = illus / name
    print(f"\n[{name}] exists={p.exists()}", end="")
    if p.exists():
        im = Image.open(p)
        g = im.convert("L").histogram()
        print(f" size={im.size} non_blank_ratio={round(1 - g[255] / sum(g), 3)}", end="")
        print("  (real artwork)" if real else "  (PLACEHOLDER content -- detection proved)")
    else:
        print("  <-- MISSING")


check_story_spread("p0064-0065-spread.png", real=True)    # Cycles: real scans
check_story_spread("p0130-0131-spread.png", real=False)   # mid-story: placeholder scans

ad = ISSUE / "advertisements" / "illustrations" / "p0002-0003-spread.png"
print(f"\n[p0002-0003-spread.png (two-page ad)] exists={ad.exists()}", end="")
if ad.exists():
    print(f" size={Image.open(ad).size}  (real artwork)")
else:
    print("  <-- MISSING")

# Per-page dominant crops must be deleted for every stitched spread page.
for prefix in ("p0064", "p0065", "p0130", "p0131"):
    leftover = sorted(p.name for p in illus.glob(f"{prefix}-fig*.png"))
    print(f"[{prefix}-fig crops leftover (expect empty)]:", leftover or "(none)")

# Cycles .md references its spread + carries body text from both pages of the spread.
cycles_md = list(ISSUE.glob("064-cycles.md"))
if cycles_md:
    txt = cycles_md[0].read_text(encoding="utf-8")
    print("\n[064-cycles.md] references p0064-0065-spread:", "p0064-0065-spread" in txt)
    print("[064-cycles.md] page 64 body text present:", "At first there was no space" in txt)
    print("[064-cycles.md] page 65 body text present:", "Another novice joined the taunting" in txt)

# Whichever story contains pages 130-131 must reference the spread.
refs = [md.name for md in ISSUE.glob("*.md") if "p0130-0131-spread" in md.read_text(encoding="utf-8")]
print("[130-131 spread referenced in a story .md]:", refs or "(NOT REFERENCED)")

print("\n[summary] all story spreads:", sorted(p.name for p in illus.glob("*spread*.png")))
print("[summary] all ad spreads:", sorted(p.name for p in (ISSUE / "advertisements" / "illustrations").glob("*spread*.png")))
