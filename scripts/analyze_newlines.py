"""Validate that the VLM's embedded \\n is always a paragraph break (preceded by
sentence-ending punctuation) and never a line-wrap (mid-sentence), across every
story/department/editorial page. If mid-sentence \\n is near zero, treating every
\\n as a paragraph break is safe."""
import json
import re
from pathlib import Path

raw = Path("/home/z/my-project/upload/extracted/work/raw_text")
SENT_END = re.compile(r'''[.!?…[""'\'\')]$''')
total_nl = sent_end_nl = mid_nl = 0
samples = []
for rf in sorted(raw.glob("page-*.json")):
    d = json.loads(rf.read_text(encoding="utf-8"))
    out = d.get("raw_llm_output", d)
    if out.get("page_type") not in ("story", "mixed", "department", "editorial"):
        continue
    for e in out.get("elements") or []:
        if e.get("role") != "body":
            continue
        txt = e.get("content_md") or e.get("text") or ""
        lines = txt.split("\n")
        for i in range(1, len(lines)):
            prev = lines[i - 1].rstrip()
            nxt = lines[i].lstrip()
            if not prev or not nxt:
                continue
            total_nl += 1
            if SENT_END.search(prev):
                sent_end_nl += 1
            else:
                mid_nl += 1
                if len(samples) < 15:
                    samples.append((rf.name, prev[-45:], nxt[:45]))

print(f"total \\n in body text across issue: {total_nl}")
print(f"  preceded by sentence-end punct: {sent_end_nl} ({sent_end_nl/max(total_nl,1)*100:.1f}%)")
print(f"  preceded by mid-sentence char : {mid_nl} ({mid_nl/max(total_nl,1)*100:.1f}%)")
print("\n--- mid-sentence \\n samples (would WRONGLY split if \\n treated as break) ---")
for name, prev, nxt in samples:
    print(f"  {name}: …{prev!r}  >>NL>>  {nxt!r}…")
