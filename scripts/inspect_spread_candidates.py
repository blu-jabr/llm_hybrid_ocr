#!/usr/bin/env python3
"""Read-only diagnostic: classify every facing pair in a magazine work_dir.

Extends the original spread-candidate scan with the layout signals needed to
generalize illustration handling across issues WITHOUT per-issue manual page
inspection. All signals are derived from the VLM page JSON (element roles +
bbox_1000 + visual_assets); no image pixels are read.

Signals per page:
  dom_area   - largest non-ornament illustration area as a fraction of the page.
               Both facing pages >= --min-area (default 0.50) => STITCH_BOTH_DOM.
               Body text presence is deliberately NOT a gate, so text-over-art
               spreads (Cycles 64-65) and full-page-art + continuation-text
               spreads (Painkillers 130-131) collapse to the same rule.
  pure_art   - dom_area >= 0.60 AND no title/byline/body elements. The art half
               of an illustrated story opener (a near-full-page illustration with
               only a caption / artist attribution).
  opener     - page_type in {story, mixed} AND has a title AND a byline. The text
               half of an illustrated story opener.
  strip      - a narrow (width < 400/1000) illustration on an opener page, i.e. a
               bleed/continuation of the facing artwork onto the opener's margin.

Routing (first match wins):
  TWO_PAGE_AD       both pages advertisement            (handled by ad-stitch block)
  STITCH_BOTH_DOM   both facing pages dom_area >= min   (Cycles, Painkillers, pure spreads)
  STITCH_OPENER     one pure_art page + one opener page (072+073, 150+151)
  skip              default per-page cropping

Usage:  python inspect_spread_candidates.py <work_dir> [--min-area 0.50]
"""
import argparse
import json
from pathlib import Path

PURE_ART_ROLES = {"title", "byline", "body"}
OPENER_TYPES = {"story", "mixed"}
ART_PAGE_MIN_AREA = 0.60


def is_ornament(asset: dict) -> bool:
    desc = (asset.get("description") or "").lower()
    atype = (asset.get("type") or "").lower()
    if any(k in desc or k in atype for k in (
            "border", "divider", "ornament", "separator", "line separating",
            "bullet point", "horizontal rule")):
        return True
    b = asset.get("bbox_1000") or []
    if len(b) == 4:
        h, w = b[2] - b[0], b[3] - b[1]
        if h < 55 or w < 55:
            return True
    return False


def bbox_area_frac(b) -> float:
    if not b or len(b) != 4:
        return 0.0
    return max(0, b[2] - b[0]) * max(0, b[3] - b[1]) / 1_000_000.0


def classify_page(out: dict) -> dict:
    els = out.get("elements") or []
    assets = [a for a in (out.get("visual_assets") or []) if not is_ornament(a)]
    dom = max(assets, key=lambda a: bbox_area_frac(a.get("bbox_1000") or [])) if assets else None
    dom_area = bbox_area_frac(dom.get("bbox_1000") if dom else None)
    roles = {e.get("role") for e in els}
    has_title, has_byline, has_body = "title" in roles, "byline" in roles, "body" in roles
    ptype = out.get("page_type") or "unknown"
    pure_art = dom_area >= ART_PAGE_MIN_AREA and not (has_title or has_byline or has_body)
    opener = ptype in OPENER_TYPES and has_title and has_byline
    strip = None
    if opener:
        for a in assets:
            b = a.get("bbox_1000") or []
            if len(b) == 4 and (b[3] - b[1]) < 400:
                strip = a
                break
    return {
        "page_type": ptype, "dom_area": dom_area, "has_body": has_body,
        "has_title": has_title, "has_byline": has_byline,
        "pure_art": pure_art, "opener": opener, "strip": strip,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("work_dir")
    ap.add_argument("--min-area", type=float, default=0.50,
                    help="both-dominant area fraction threshold (default 0.50)")
    args = ap.parse_args()
    raw = Path(args.work_dir).resolve() / "raw_text"
    pages = {}
    for rf in sorted(raw.glob("page-*.json")):
        d = json.loads(rf.read_text(encoding="utf-8"))
        out = d.get("raw_llm_output", d)
        pages[int(d["page_num"])] = classify_page(out)

    hdr = (f"{'pair':<9}{'Ltype':<14}{'Rtype':<14}{'Ldom':>5}{'Rdom':>5}"
           f"{'Lart':>5}{'Rart':>5}{'Lopn':>5}{'Ropn':>5}"
           f"{'Lstrip':>7}{'Rstrip':>7}  verdict")
    print(hdr)
    print("-" * len(hdr))
    n = {"STITCH_BOTH_DOM": 0, "STITCH_OPENER": 0, "TWO_PAGE_AD": 0, "skip": 0}
    for pno in sorted(pages):
        if pno % 2 != 0 or (pno + 1) not in pages:
            continue
        l, r = pages[pno], pages[pno + 1]
        ad = "advertisement" in {l["page_type"], r["page_type"]}
        if ad:
            v = "TWO_PAGE_AD"
        elif l["dom_area"] >= args.min_area and r["dom_area"] >= args.min_area:
            v = "STITCH_BOTH_DOM"
        elif (l["pure_art"] and r["opener"]) or (r["pure_art"] and l["opener"]):
            v = "STITCH_OPENER"
        else:
            v = "skip"
        n[v] += 1
        y = lambda x: "Y" if x else "."  # noqa: E731
        print(f"{pno:03d}+{pno+1:03d} {l['page_type']:<14}{r['page_type']:<14}"
              f"{l['dom_area']:>5.2f}{r['dom_area']:>5.2f}"
              f"{y(l['pure_art']):>5}{y(r['pure_art']):>5}"
              f"{y(l['opener']):>5}{y(r['opener']):>5}"
              f"{y(bool(l['strip'])):>7}{y(bool(r['strip'])):>7}  {v}")
    print(f"\nsummary: " + "  ".join(f"{k}={v}" for k, v in n.items()))


if __name__ == "__main__":
    main()
