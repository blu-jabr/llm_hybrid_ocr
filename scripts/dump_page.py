"""Dump one page's VLM elements with bbox, to see indent (xmin) signals for the
paragraph-break fix. Usage: python dump_page.py <path/to/page-XXXX.json>"""
import json
import sys
from pathlib import Path

d = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
out = d.get("raw_llm_output", d)
print("page_type:", out.get("page_type"))
print("elements:", len(out.get("elements") or []))
for e in out.get("elements") or []:
    b = e.get("bbox_1000") or []
    bb = f"y{b[0]:>4}-{b[2]:<4} x{b[1]:>4}-{b[3]:<4}" if len(b) == 4 else "(no bbox)"
    role = (e.get("role") or "")[:12]
    seq = e.get("sequence")
    txt = (e.get("content_md") or e.get("text") or "").replace("\n", " \u23ce ")
    print(f"  seq{seq!s:>3} [{role:<12}] {bb}  {txt[:100]!r}")
