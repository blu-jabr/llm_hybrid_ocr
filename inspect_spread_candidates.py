#!/usr/bin/env python3
"""Read-only diagnostic: scan a magazine work_dir's raw_text/ for two-page-spread candidates.

For every facing pair (even page 2N + odd page 2N+1) it prints:
  - each page's page_type
  - whether role=body text is present on each page (the gate change #3 removes)
  - the dominant (largest-area) non-ornament illustration bbox_1000 and its area as a
    fraction of the 1000x1000 page (the signal a spread detector can key on)

Run it against the real issue, then paste the lines for the Cycles opening pages so the
#3 detection predicate can be tuned to the actual VLM bboxes instead of guessed.

Usage:  python inspect_spread_candidates.py <work_dir> [--min-area 0.50]
"""
import argparse
import json
import re
from pathlib import Path


def is_ornament(asset: dict) -> bool:
    desc = (asset.get("description") or "").lower()
    atype = (asset.get("type") or "").lower()
    if any(k in desc or k in atype for k in ("border", "divider", "ornament", "separator", "line separating", "bullet point", "horizontal rule")):
        return True
    bbox = asset.get("bbox_1000") or []
    if len(bbox) == 4:
        h, w = bbox[2] - bbox[0], bbox[3] - bbox[1]
        if h < 55 or w < 55:
            return True
    return False


def bbox_area_frac(bbox):
    if not bbox or len(bbox) != 4:
        return 0.0
    ymin, xmin, ymax, xmax = bbox
    return max(0, ymax - ymin) * max(0, xmax - xmin) / 1_000_000.0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("work_dir")
    ap.add_argument("--min-area", type=float, default=0.50, help="dominant-illustration area fraction threshold (default 0.50)")
    args = ap.parse_args()

    raw_dir = Path(args.work_dir).resolve() / "raw_text"
    pages = {}
    for rf in sorted(raw_dir.glob("page-*.json")):
        raw = json.loads(rf.read_text(encoding="utf-8"))
        out = raw.get("raw_llm_output", {})
        pno = int(raw["page_num"])
        els = out.get("elements") or []
        assets = out.get("visual_assets") or []
        has_body = any((e.get("role") == "body") for e in els)
        non_orn = [a for a in assets if not is_ornament(a)]
        dom = max(non_orn, key=lambda a: bbox_area_frac(a.get("bbox_1000") or [])) if non_orn else None
        pages[pno] = {
            "page_type": out.get("page_type") or "unknown",
            "has_body": has_body,
            "n_assets": len(non_orn),
            "dom_bbox": dom.get("bbox_1000") if dom else None,
            "dom_area": bbox_area_frac(dom.get("bbox_1000") if dom else None),
            "dom_desc": (dom.get("description") or "")[:50] if dom else "",
        }

    print(f"{'pair':<11}{'L type':<16}{'R type':<16}{'L body':<7}{'R body':<7}{'L dom area':<11}{'R dom area':<11} verdict")
    print("-" * 95)
    for pno in sorted(pages):
        if pno % 2 != 0 or (pno + 1) not in pages:
            continue
        l, r = pages[pno], pages[pno + 1]
        would = (not {"advertisement"} & {l["page_type"], r["page_type"]}) and l["dom_area"] >= args.min_area and r["dom_area"] >= args.min_area
        flag = "STITCH" if would else "skip"
        if "advertisement" in {l["page_type"], r["page_type"]}:
            flag = "(two-page ad - handled by #2)"
        print(f"{pno:03d}+{pno+1:03d}    {l['page_type']:<16}{r['page_type']:<16}{str(l['has_body']):<7}{str(r['has_body']):<7}{l['dom_area']:<11.2f}{r['dom_area']:<11.2f} {flag}")
        if would:
            print(f"        L bbox={l['dom_bbox']} desc={l['dom_desc']!r}")
            print(f"        R bbox={r['dom_bbox']} desc={r['dom_desc']!r}")


if __name__ == "__main__":
    main()
