"""Dump full body prose for a page with newlines marked, and list every field on
the first body element, to see whether per-line indent data survives in the VLM
JSON or whether only the embedded \\n is available as a paragraph-break signal."""
import json
import sys
from pathlib import Path

d = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
out = d.get("raw_llm_output", d)
els = out.get("elements") or []
body = [e for e in els if e.get("role") == "body"]
print(f"page_type={out.get('page_type')}  body_elements={len(body)}")
if body:
    print(f"all keys on body[0]: {list(body[0].keys())}")
for i, e in enumerate(body):
    b = e.get("bbox_1000") or []
    print(f"\n=== body[{i}] bbox_1000={b} ===")
    txt = e.get("content_md") or e.get("text") or ""
    print(txt.replace("\n", "  >>>NL<<<\n"))
