"""Patch download/assemble_issue.py with three fixes:
1. Add SENT_END / NEW_PARA_START module constants (required-terminal + close-quote
   run with * not ?) -- fixes bug B (.'' close-quote pairs wrongly joined).
2. Switch the stitch_and_render_elements merge-rule regex (L647) to use SENT_END.
3. Add the Advertisement Index link to the single-file TOC (Analog.1985-01.md).
The resplit_collapsed_prose calls were already removed by prior edits -- that fixes
bug A (quote-heuristic splitting of correctly-joined prose)."""
from pathlib import Path

p = Path("/home/z/my-project/download/assemble_issue.py")
src = p.read_text(encoding="utf-8")

# --- 1. constants before def slugify ---
sent_end_pat = "[.!?\u2026][\u201d\u2019\"'\\)\\]]*$"
new_para_pat = "^[\u201c\u201d\u2018\u2019\"'(*#A-Z0-9]"
const_src = (
    "\n# Sentence-terminal punctuation followed by a RUN of closing quotes/brackets,\n"
    "# then end-of-line. The * (not the old ?) handles the VLM's paired close-quotes\n"
    "# (e.g. ugly woman.\u2019\u2019 on page 17 of Analog 1985-01) which the single-optional\n"
    "# close-quote regex missed, wrongly joining the next paragraph (bug B).\n"
    f"SENT_END = re.compile({sent_end_pat!r})\n"
    "# First character of a new paragraph: opening quote, capital, digit, or mark.\n"
    f"NEW_PARA_START = re.compile({new_para_pat!r})\n"
)
anchor1 = "\n\ndef slugify(text: str) -> str:"
assert src.count(anchor1) == 1, f"slugify anchor count={src.count(anchor1)}"
src = src.replace(anchor1, const_src + anchor1, 1)

# --- 2. L647 merge-rule regex -> SENT_END ---
lines = src.split("\n")
hit = False
for i, ln in enumerate(lines):
    if "out_blocks[-1]" in ln and "re.search(r'[.!?]" in ln:
        indent = ln[: len(ln) - len(ln.lstrip())]
        lines[i] = indent + "and not re.search(SENT_END, out_blocks[-1])"
        hit = True
assert hit, "L647 merge-rule line not found"
src = "\n".join(lines)

# --- 3. single-file ad-index link ---
anchor3 = '    single_lines.append("\\n---\\n")'
ad_block = (
    '    if ad_entries:\n'
    '        single_lines += ["\\n## Advertisements\\n", '
    'f"[Advertisement Index ( {len(ad_entries)} ads )]({slug}/advertisements/contents.md)\\n"]\n'
)
assert src.count(anchor3) == 1, f"single_lines anchor count={src.count(anchor3)}"
src = src.replace(anchor3, ad_block + anchor3, 1)

p.write_text(src, encoding="utf-8")
print("patched: constants + L647 SENT_END + single-file ad link")
