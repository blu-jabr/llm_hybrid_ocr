"""Verify the illustrated-opener spreads (072+073, 150+151) plus regression on
existing both-dominant spreads. Uses PIL non-blank ratio since the model can't
read images directly."""
import sys
from pathlib import Path
from PIL import Image

ISSUE = Path("/home/z/my-project/work_real/Analog.1985-01")
ILLUS = ISSUE / "illustrations"


def nonwhite(p):
    im = Image.open(p).convert("L")
    h = im.histogram()
    return 1 - h[255] / sum(h), im.size


print("=== all story spreads in illustrations/ ===")
spreads = sorted(p.name for p in ILLUS.glob("*spread*.png"))
for s in spreads:
    r, size = nonwhite(ILLUS / s)
    print(f"  {s:<28} size={size}  nonwhite={r:.3f}")

print("\n=== opener spreads (new) ===")
ok = True
for name in ["p0072-0073-spread.png", "p0150-0151-spread.png"]:
    p = ILLUS / name
    if not p.exists():
        print(f"  {name}: MISSING"); ok = False; continue
    r, size = nonwhite(p)
    print(f"  {name}: size={size} nonwhite={r:.3f} {'OK' if r > 0.05 else 'BLANK?'}")

print("\n=== leftover per-page crops for art + opener pages ===")
expect = {
    "p0072-fig*.png": [],          # art page crop replaced by spread -> none
    "p0150-fig*.png": [],          # art page crop replaced by spread -> none
    "p0073-fig*.png": ["keep"],    # helmet interior illustration kept
    "p0151-fig*.png": [],          # narrow strip removed -> none
}
for pat, exp in expect.items():
    hits = sorted(p.name for p in ILLUS.glob(pat))
    tag = "OK" if (hits if exp == ["keep"] else []) == (hits if exp != ["keep"] else hits) else "?"
    print(f"  {pat:<18} -> {hits or '(none)'}  ({'keep expected' if exp==['keep'] else 'none expected'})")

print("\n=== article .md references ===")
for stem, spread in [("072-*", "p0072-0073-spread"), ("150-*", "p0150-0151-spread")]:
    matches = sorted(ISSUE.glob(f"{stem}.md"))
    md = matches[0] if matches else None
    print(f"  {stem}.md: file={md.name if md else 'MISSING'}", end="")
    if md:
        txt = md.read_text(encoding="utf-8")
        print(f"  refs_spread={spread in txt}  backlink={'contents.md' in txt}")
    else:
        print()

sys.exit(0 if ok else 1)
