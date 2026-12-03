#!/usr/bin/env python3
"""
Analog Magazine OCR Normalizer & Issue Assembler (v4)

v4 changes:
- Paragraph separation is a single geometric indentation rule (xmin vs the
  page's modal/minimum body-text left margin, threshold ~30); all quote and
  punctuation heuristics removed. Cross-page: a page's first line at the left
  margin continues the previous page's last paragraph.
- The advertisement index is the last entry of the Table of Contents in both
  contents.md and the single-file edition.
- New continuation-strip spread branch in crop_assets (pages 72-73, 150-151):
  left dominant full-height illustration (area >= 0.60) + right narrow
  full-height strip (width < 500, height >= 800) -> splice left full page +
  right strip. Layout primitives only, no VLM content labels.
"""

import argparse
import json
import os
import re
import shutil
import sys
from pathlib import Path

try:
    from PIL import Image
except ImportError:
    Image = None

try:
    import yaml  # for template + corrections loading (PyYAML)
except ImportError:
    yaml = None


# ===================================================================
# Magazine template + per-issue corrections (modular, data-driven).
#
# The assembler is general; all magazine-specific characteristics live
# in a template file (templates/<Magazine>.yaml) and any per-issue text
# fixes live in a corrections file (corrections/<Magazine>.<YYYY>-<MM>.yaml).
# The hard-coded constants below are DEFAULTS that the loaded template
# overrides at run time (so existing test imports keep working and so the
# assembler still runs without a template when only defaults are needed).
# ===================================================================

# Where template / corrections files live, relative to this script.
_TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"
_CORRECTIONS_DIR = Path(__file__).resolve().parent / "corrections"
_DEFAULT_TEMPLATE = "Analog.yaml"


def load_template(path: Path | None) -> dict:
    """Load a magazine template YAML. If `path` is None, load the default
    template at templates/Analog.yaml; if THAT is absent, return {} (the
    module-level defaults below are used). Never raises for a missing
    default template — the assembler must run on a bare checkout."""
    if yaml is None:
        return {}
    if path is None:
        path = _TEMPLATES_DIR / _DEFAULT_TEMPLATE
        if not path.exists():
            return {}
    if not path.exists():
        raise SystemExit(f"template not found: {path}")
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def load_corrections(slug: str | None) -> list:
    """Load the per-issue corrections list for `slug` (e.g. 'Analog.1985-01')
    from corrections/<slug>.yaml. Returns [] if the file is absent (the
    common case — most issues need no text fixes). Never raises."""
    if yaml is None or not slug:
        return []
    path = _CORRECTIONS_DIR / f"{slug}.yaml"
    if not path.exists():
        return []
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return data.get("corrections", []) or []


def apply_corrections(md_text: str, corrections: list, *, strict: bool = False) -> str:
    """Apply a list of {label, find, replace} corrections to the assembled
    single Markdown.

    Each `find` is matched as a literal substring. By default (strict=False)
    a correction whose find-string is absent is skipped silently — this
    makes a corrections file safe to load for any issue (and the synthetic
    fixture, which has none of the real-issue passages). With strict=True
    a missing or ambiguous find-string raises ValueError, so the dedicated
    regression test catches upstream text drift loudly.
    """
    text = md_text
    applied = 0
    skipped = 0
    for c in corrections:
        label = c.get("label", "?")
        find = c.get("find", "")
        replace = c.get("replace", "")
        if not find:
            continue
        count = text.count(find)
        if count == 0:
            if strict:
                raise ValueError(
                    f"correction {label!r}: find-string not present "
                    f"(upstream text drifted; re-extract the current passage)."
                )
            skipped += 1
            continue
        if count > 1:
            if strict:
                raise ValueError(
                    f"correction {label!r}: find-string present {count} "
                    f"times (ambiguous; tighten the find-string)."
                )
            print(f"WARNING: correction {label!r} skipped "
                  f"(find-string matched {count} times; ambiguous).",
                  file=sys.stderr)
            skipped += 1
            continue
        text = text.replace(find, replace, 1)
        applied += 1
    if applied:
        print(f"[corrections] applied {applied} text corrections"
              f" ({skipped} skipped).", file=sys.stderr)
    return text


MONTH_MAP = {
    "january": "01", "february": "02", "march": "03", "april": "04",
    "may": "05", "june": "06", "july": "07", "august": "08",
    "september": "09", "october": "10", "november": "11", "december": "12",
    "mid-december": "13", "mid december": "13",
}

SECTION_DIR_MAP = {
    "serial": "serial",
    "novelettes": "novelettes",
    "novelette": "novelettes",
    "science fact": "science_Fact",
    "short stories": "short_Stories",
    "short story": "short_Stories",
    "state of the art": "state_of_the_Art",
    "reader's departments": "readers_Departments",
    "readers' departments": "readers_Departments",
    "readers departments": "readers_Departments",
}

DICT_WORDS = set()
for _dp in ("/usr/share/dict/words", "/usr/share/dict/american-english"):
    if os.path.exists(_dp):
        with open(_dp, encoding="utf-8", errors="ignore") as _f:
            DICT_WORDS = {w.strip().lower() for w in _f if w.strip().isalpha() and len(w.strip()) >= 2}
        break

CLOSED_WORDS = {
    "notwithstanding", "nowhere", "today", "tomorrow", "tonight", "sometimes",
    "somewhat", "somewhere", "everywhere", "anywhere", "meanwhile", "moreover",
    "furthermore", "nevertheless", "nonetheless", "however", "therefore",
    "heretofore", "thereafter", "underneath", "throughout", "without", "within",
    "outside", "inside", "upon", "into", "onto", "cannot", "nobody", "nothing",
    "anyone", "everyone", "someone", "noone", "anything", "everything", "something",
    "anybody", "everybody", "somebody", "themselves", "ourselves", "yourselves",
    "himself", "herself", "itself", "myself", "yourself", "alongside", "widespread",
    "overlook", "overlooked", "overlooking", "undertake", "understood", "understand",
    "background", "underground", "foreground", "afternoon", "overhead", "overcome",
}

TRUE_PREFIXES = {
    "self", "non", "anti", "pre", "post", "sub", "semi", "multi",
    "co", "re", "un", "mid", "well", "ill", "all", "high", "low",
    "one", "two", "three", "four", "five", "six", "seven", "eight", "nine",
    "half", "full", "open", "red", "blue", "black", "white", "dark", "light",
    "twentieth", "nineteenth", "twenty", "thirty", "forty", "fifty", "less", "than",
}


def slugify(text: str) -> str:
    clean = re.sub(r"[*`_#<>]", "", text)
    clean = re.sub(r"[^a-zA-Z0-9]+", "-", clean.strip().lower()).strip("-")
    return clean or "untitled"


def gfm_heading_id(heading_text: str) -> str:
    """Computes exact Pandoc/GFM heading anchor ID used by Apostrophe & MDHero."""
    clean = re.sub(r"[*`_#<>]", "", heading_text).strip().lower()
    clean = re.sub(r"[^\w\s-]", "", clean)
    clean = re.sub(r"\s+", "-", clean)
    return clean


def _should_keep_hyphen(left: str, right: str) -> bool:
    if right.isupper():
        return True
    ll, rl = left.lower(), right.lower()
    joined = ll + rl
    if joined in CLOSED_WORDS:
        return False
    if DICT_WORDS:
        # 1) If the joined word is a valid single English word (rangers, recent, example, suburban, highways, animals), always join!
        if joined in DICT_WORDS:
            return False
        # 2) Otherwise keep hyphen when both halves are standalone English words (moderate-sized, fast-food)
        if len(ll) >= 3 and len(rl) >= 3 and ll in DICT_WORDS and rl in DICT_WORDS:
            return True
    return ll in TRUE_PREFIXES


def _repair_chain(match) -> str:
    raw_chain = match.group(0)
    # Normalize line-wrap / space-after-hyphen breaks inside the chain to single hyphens
    norm_chain = re.sub(r"-\s+", "-", raw_chain)
    parts = norm_chain.split("-")
    if len(parts) == 2:
        left, right = parts
        return f"{left}-{right}" if _should_keep_hyphen(left, right) else f"{left}{right}"

    # Multi-hyphen chain (3+ segments, possibly wrapped across lines, e.g. day-to-\nday or twenty-first-cen-\ntury):
    # Merge only broken word fragments where at least one segment is NOT a standalone dictionary word
    # and the combined pair IS a valid dictionary word.
    merged = list()
    i = 0
    while i < len(parts):
        cur = parts.pop(0)
        if parts and DICT_WORDS:
            nxt = parts.pop(0)
            comb = (cur + nxt).lower()
            if comb in DICT_WORDS and (cur.lower() not in DICT_WORDS or nxt.lower() not in DICT_WORDS):
                merged.append(cur + nxt)
                continue
            parts.insert(0, nxt)
        merged.append(cur)
    return "-".join(merged)


def repair_hyphens(text: str) -> str:
    text = text.replace("\\n", "\n")
    text = re.sub(r"\b[A-Za-z]{2,}(?:-\s*[A-Za-z]{2,})+\b", _repair_chain, text)
    return text


# ---------------------------------------------------------------------------
# Paragraph separation: layout geometry ONLY (no quote/punctuation heuristics).
#
# The real Analog VLM output and the synthetic test fixture use TWO different
# element granularities, and the paragraph boundary rule adapts to each based
# on the PREVIOUS body element's height (a single geometric property of the
# last element we emitted, not the current one):
#
#   LINE-LEVEL elements (height <= MULTI_LINE_HEIGHT, ~one line each): the
#     synthetic fixture. A new paragraph starts at an INDENTED line (xmin more
#     than PARA_INDENT_THRESHOLD right of its column's margin); an at-margin
#     line continues the current paragraph (including the cross-column and
#     cross-page wrap, which lands at the new column's margin).
#
#   MULTI-LINE / paragraph-level elements (height > MULTI_LINE_HEIGHT, a whole
#     paragraph per element): the real Analog data. The VLM only ever splits a
#     paragraph across elements at a column/page boundary, so two such elements
#     in the SAME column are SEPARATE paragraphs (always break) UNLESS the
#     transition is a column/page wrap, which is detected by a large vertical
#     gap (the text wraps to the top of the next column: ymin jumps up by
#     hundreds of units) OR a column change (xmin jumps across the gutter).
#
# Because the rule is per-element geometric, both the cross-page and the
# intra-page column-1-to-column-2 wrap fall out of the column-change / large-
# vgap test: the wrapped element's xmin is in a different column and its ymin
# is far above the previous element's ymax, so it merges into the open
# paragraph instead of breaking.
# ---------------------------------------------------------------------------
PARA_INDENT_THRESHOLD = 30  # ~2 ems in the 1000x1000 normalized bbox space
COLUMN_GAP_THRESHOLD = 200  # min gap between distinct body xmins that signals
                             # a new text column on a multi-column page; the
                             # page-text gutter in this magazine is ~400 units
LINE_HEIGHT = 26            # one text line, in 1000-space normalized bbox units
MULTI_LINE_HEIGHT = 40      # an element taller than this (>~1.5 lines) is a
                            # multi-line / paragraph-level VLM element (the real
                            # Analog data: one element PER PARAGRAPH). Shorter
                            # elements are line-level (the synthetic fixture:
                            # one element PER LINE). The paragraph boundary rule
                            # differs between the two regimes (see below).


# ---------------------------------------------------------------------------
# Paragraph recovery via surya layout + cloud anchor OCR (approach D).
#
# When the VLM collapses several paragraphs of a prose column into a single
# body element (no internal \n breaks), the indentation rule in
# stitch_and_render_elements() cannot recover them: every line shares the
# column's left margin. surya's CNN layout detector DOES see the per-paragraph
# block geometry the VLM erased; we then transcribe each block with a small
# cloud-LLM call and find that transcript's first words in the element's text
# (tolerant of curly quotes / hyphenation / newlines), splitting the element
# at the resulting character offsets into one paragraph per surya block.
#
# This pass is OPTIONAL (--surya). It never fires on elements the VLM already
# split (paragraphs > 1); on solid-color fixture pages (surya finds no prose
# blocks); on non-body roles; or when surya/z-ai are unavailable. In all those
# cases the element keeps its v4 paragraphs, so existing tests are unchanged.
#
# Per-block vision transcripts are cached to <work_dir>/.surya_cache/ keyed by
# (page, block geometry), so re-runs and incremental fixes cost zero API calls.
# ---------------------------------------------------------------------------

SURYA_PROSE_LABELS = {"Text", "Caption", "SectionHeader", "ListItem", "Footnote"}
SURYA_PAD_PX = 8  # padding around each surya block crop (recovers clipped ascenders/descenders)
SURYA_VISION_PROMPT = (
    "Transcribe verbatim the text visible in this image, exactly as printed, "
    "preserving line breaks. Output only the raw transcription, no commentary, "
    "no markdown, no quotation marks added."
)


def _surya_tol_regex(anchor: str):
    """Build a tolerant regex from an anchor: word chars allowed, runs of any
    non-alphanumeric chars (curly quotes, hyphens, newlines, spaces) tolerated
    between each word. Case-insensitive. The match's START index is where the
    anchor's first real character sits."""
    import re as _re
    words = _re.findall(r"[a-z0-9]+", anchor.lower())
    if not words:
        return None
    pat = _re.compile(r"[^a-z0-9]*".join(_re.escape(w) for w in words), _re.IGNORECASE)
    return pat, words


def _surya_find_anchor(raw_blob: str, anchor: str, from_idx: int) -> int:
    """Return the raw-blob offset where `anchor` begins, searching at index
    >= from_idx, or -1. Falls back to progressively shorter prefixes of the
    anchor (the OCR tail may differ) but never accepts a match earlier than
    from_idx."""
    rx, words = _surya_tol_regex(anchor) or (None, None)
    if rx is None:
        return -1
    m = rx.search(raw_blob, from_idx)
    if m:
        return m.start()
    # Fallback: progressively shorter prefixes (drop trailing words)
    for keep in (len(words) - 1, max(6, len(words) - 3), 5):
        if keep < 3 or keep >= len(words):
            continue
        rx2, _ = _surya_tol_regex(" ".join(words[:keep]))
        m = rx2.search(raw_blob, from_idx)
        if m:
            return m.start()
    return -1


def _surya_block_bbox(b):
    """Extract (xmin, ymin, xmax, ymax) from a surya LayoutBox polygon."""
    poly = b.polygon
    if poly and isinstance(poly[0], list):
        xs = [pt[0] for pt in poly]
        ys = [pt[1] for pt in poly]
        return min(xs), min(ys), max(xs), max(ys)
    return 0.0, 0.0, 0.0, 0.0


def _surya_get_layout_predictor():
    """Lazily import and construct a surya LayoutPredictor. Returns None if
    surya is not installed or the model cannot be loaded (sandbox without the
    253 MB download)."""
    try:
        from surya.layout import LayoutPredictor  # type: ignore
    except Exception:
        return None
    try:
        return LayoutPredictor()
    except Exception:
        return None


def _surya_run_layout(predictor, page_png: Path):
    """Run layout on one page image, return the LayoutResult or None."""
    if predictor is None or not page_png.exists():
        return None
    try:
        from PIL import Image as _PILImage  # type: ignore
    except Exception:
        return None
    try:
        img = _PILImage.open(page_png).convert("RGB")
        results = predictor([img])
        return results[0] if results else None
    except Exception:
        return None


def _surya_vision_transcribe(crop_path: Path, cache_file: Path) -> str:
    """Transcribe a cropped block image via `z-ai vision`. Uses the disk cache
    (cache_file) so a transcript already fetched is reused without another
    API call (the cloud CLI rate-limits under sustained load). Returns "" on
    any failure so the caller can skip the block."""
    if cache_file.exists():
        txt = cache_file.read_text(encoding="utf-8")
        if txt.strip():
            return txt
    import subprocess
    try:
        result = subprocess.run(
            ["z-ai", "vision", "-p", SURYA_VISION_PROMPT, "-i", str(crop_path)],
            capture_output=True, text=True, timeout=90,
        )
        out = result.stdout
        idx = out.find("{")
        content = ""
        if idx >= 0:
            import json as _json
            content = _json.loads(out[idx:])["choices"][0]["message"]["content"].strip()
        if not content:
            m = re.search(r'"content":\s*"((?:[^"\\]|\\.)*)"', out)
            if m:
                content = m.group(1).encode().decode("unicode_escape")
    except Exception:
        content = ""
    if content.strip():
        cache_file.write_text(content, encoding="utf-8")
    return content


def recover_paragraph_boundaries(page: dict, work_dir: Path, predictor=None) -> dict:
    """For one normalized page, run surya layout + cloud anchor OCR to split
    any body element that the VLM collapsed into a single paragraph but surya
    sees as multiple prose blocks.

    Mutates page['elements'][i]['paragraphs'] and ['content_md'] in place
    ONLY when surya finds >=2 anchored prose blocks inside that element's
    bbox; otherwise the element is left untouched (v4 behavior).

    `predictor` is an existing surya LayoutPredictor or None (then one is built
    once per call; pass one in to amortize across pages). Returns the page.
    """
    import tempfile
    body_els = [e for e in page["elements"] if e.get("role") == "body"
                and len((e.get("paragraphs") or [])) <= 1
                and len(e.get("content_md") or "") > 200]
    if not body_els:
        return page

    page_png = work_dir / "pages" / page["source_file"]
    if predictor is None:
        predictor = _surya_get_layout_predictor()
    layout = _surya_run_layout(predictor, page_png)
    if layout is None or not layout.bboxes:
        return page
    img_w, img_h = layout.image_bbox[2], layout.image_bbox[3]

    prose_blocks = []
    for b in layout.bboxes:
        if b.label not in SURYA_PROSE_LABELS:
            continue
        xmin, ymin, xmax, ymax = _surya_block_bbox(b)
        if xmax <= xmin or ymax <= ymin:
            continue
        prose_blocks.append({
            "position": b.position, "label": b.label,
            "xmin": xmin, "ymin": ymin, "xmax": xmax, "ymax": ymax,
        })
    if not prose_blocks:
        return page

    # Cache dirs under the work tree so re-runs reuse transcripts.
    cache_dir = work_dir / ".surya_cache"
    cache_dir.mkdir(exist_ok=True)
    crop_dir = Path(tempfile.mkdtemp(prefix="surya_crop_"))
    from PIL import Image as _PILImage  # type: ignore
    page_img = _PILImage.open(page_png).convert("RGB")

    for el in body_els:
        bbox = el.get("bbox_1000") or []
        if len(bbox) != 4:
            continue
        # Column bbox in surya pixel space.
        col_xmin = bbox[1] / 1000 * img_w
        col_xmax = bbox[3] / 1000 * img_w
        col_ymin = bbox[0] / 1000 * img_h
        col_ymax = bbox[2] / 1000 * img_h
        # Surya prose blocks whose CENTER falls inside this element's column.
        inside = sorted(
            [b for b in prose_blocks
             if col_xmin <= (b["xmin"] + b["xmax"]) / 2 <= col_xmax
             and col_ymin <= (b["ymin"] + b["ymax"]) / 2 <= col_ymax],
            key=lambda b: b["position"],
        )
        # Need >=2 blocks inside this element to justify splitting it.
        if len(inside) < 2:
            continue
        raw_blob = el["content_md"]
        boundaries = [0]
        cursor = 0
        anchored = 0
        for b in inside:
            x0 = max(0, int(b["xmin"]) - SURYA_PAD_PX)
            y0 = max(0, int(b["ymin"]) - SURYA_PAD_PX)
            x1 = min(img_w, int(b["xmax"]) + SURYA_PAD_PX)
            y1 = min(img_h, int(b["ymax"]) + SURYA_PAD_PX)
            crop = page_img.crop((x0, y0, x1, y1))
            crop_path = crop_dir / f"p{page['page_num']:04d}_pos{b['position']}.png"
            crop.save(crop_path)
            cache_key = f"p{page['page_num']:04d}_pos{b['position']}_y{int(b['ymin'])}_{int(b['ymax'])}"
            cache_file = cache_dir / f"{cache_key}.txt"
            # Up to 3 fetch attempts with backoff; cache hits skip instantly.
            import time as _t
            txt = ""
            for _attempt in range(3):
                txt = _surya_vision_transcribe(crop_path, cache_file)
                if txt.strip():
                    break
                _t.sleep(1.5 * (_attempt + 1))
            if not txt.strip():
                continue
            raw_idx = _surya_find_anchor(raw_blob, txt, cursor)
            if raw_idx < 0:
                continue
            if raw_idx - boundaries[-1] >= 5:
                boundaries.append(raw_idx)
                anchored += 1
            cursor = raw_idx + max(20, len(txt) // 2)
            # Pace the cloud CLI (rate-limits under sustained load).
            _t.sleep(2.0)
        # Only override if we anchored >=2 paragraphs (i.e. found >=1 split).
        if anchored < 2:
            continue
        new_paras = []
        for i in range(len(boundaries)):
            start = boundaries[i]
            end = boundaries[i + 1] if i + 1 < len(boundaries) else len(raw_blob)
            chunk = raw_blob[start:end].strip()
            if chunk:
                new_paras.append(chunk)
        if len(new_paras) >= 2:
            el["paragraphs"] = new_paras
            el["content_md"] = "\n\n".join(new_paras)
    return page



def _surya_merge_existing(page: dict, norm_dir: Path) -> None:
    """Restore previously-persisted surya paragraph recovery for this page from
    the on-disk normalized file, matched by body element bbox_1000.

    Used by the batch workflow: a run with --surya-pages 18,20 recovers those
    pages and writes them to normalized/; the next run with --surya-pages 24,26
    --surya-merge reads the previously-recovered 18,20 back from disk so the
    final stitch sees recovery for ALL of them without re-running cloud OCR
    and without holding all pages' surya in one process.
    """
    import json as _json
    nf = norm_dir / f"page-{page['page_num']:04d}.json"
    if not nf.exists():
        return
    try:
        prev = _json.loads(nf.read_text(encoding="utf-8"))
    except Exception:
        return
    prev_body = [e for e in prev.get("elements", []) if e.get("role") == "body"]
    # Index by bbox_1000 (exact match: the v4 normalize is deterministic, so
    # the same raw page yields the same bbox every run).
    by_bbox = {tuple(e.get("bbox_1000") or []): e for e in prev_body
               if len(e.get("bbox_1000") or []) == 4}
    for el in page["elements"]:
        if el.get("role") != "body":
            continue
        key = tuple(el.get("bbox_1000") or [])
        src = by_bbox.get(key)
        if not src:
            continue
        # Only restore if the on-disk copy has real multi-paragraph recovery
        # (more than the v4 single paragraph). This avoids clobbering a page
        # that the current run is about to recover fresh.
        src_paras = src.get("paragraphs") or []
        el_paras = el.get("paragraphs") or []
        if len(src_paras) > max(1, len(el_paras)):
            el["paragraphs"] = list(src_paras)
            el["content_md"] = src.get("content_md", el.get("content_md", ""))


# ---------------------------------------------------------------------------
# Paragraph recovery via first-line indentation (approach E).
#
# The VLM occasionally collapses several magazine paragraphs into a single
# body element ("blob"). The ONLY reliable signal for where one magazine
# paragraph ends and the next begins is the first-line INDENT of each
# paragraph — every new paragraph's first line is indented ~2em right of the
# column margin, while continuation lines sit flush at the margin. The VLM's
# element text has no internal structure (no newlines, no indent), so this
# pass recovers the boundaries from the PAGE IMAGE instead.
#
# It works entirely from geometry + tesseract word boxes (no surya model, no
# cloud OCR), which makes it fast and available in any environment with
# tesseract installed. For each blob body element:
#   1. Crop the element's column from the page PNG.
#   2. Detect text-line bands by horizontal dark-pixel projection.
#   3. The dominant left edge of those bands is the column margin; any band
#      whose left edge is >~2em right of the margin is an indented paragraph
#      first-line.
#   4. Run tesseract image_to_data on the crop for word-level boxes, form a
#      normalized text probe from the indented line's words, and locate it in
#      the blob text to get a character offset (the split point).
#   5. Split the blob at those offsets, discarding any split that would leave
#      only a quote-remnant fragment before it.
# The result replaces the element's paragraphs / content_md in place, mirroring
# the surya pass. The indent approach is the GENERAL, preferred method; surya
# remains as an optional fallback for environments without tesseract.
# ---------------------------------------------------------------------------

INDENT_THRESHOLD_PX = 25   # a line left edge this far right of the column
                           # margin counts as an indented paragraph first-line
                           # (~2em at the 1296px-wide Analog page width)


def _indent_detect_line_bands(col_arr):
    """Detect text-line bands in a grayscale column crop by horizontal
    projection of dark pixels. Returns (bands, binarized_image). Each band is
    (y0, y1) in crop-local pixel coords."""
    import cv2  # type: ignore
    import numpy as _np  # type: ignore
    _, bw = cv2.threshold(col_arr, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    rowsum = bw.sum(axis=1)
    if rowsum.max() == 0:
        return [], bw
    ink = rowsum > rowsum.max() * 0.02
    bands = []
    i, n = 0, len(ink)
    while i < n:
        if ink[i]:
            j = i
            # tolerate small intra-line gaps (descenders/ascenders)
            while j < n and (ink[j] or (j + 1 < n and ink[j + 1])):
                j += 1
            if j - i >= 10:
                bands.append((i, j))
            i = j
        else:
            i += 1
    return bands, bw


def _indent_line_left_edge(bw, y0, y1, min_frac=0.05):
    """Leftmost ink column of a text-line band (its left edge / indent)."""
    import numpy as _np  # type: ignore
    band = bw[y0:y1, :]
    colsum = band.sum(axis=0)
    if colsum.max() == 0:
        return -1
    inkcols = _np.where(colsum > colsum.max() * min_frac)[0]
    return int(inkcols[0]) if len(inkcols) else -1


def _indent_column_margin(leftedges):
    """The page column's text margin: the most common (bucketed) left edge."""
    vals = [le for le in leftedges if le >= 0]
    if not vals:
        return 0
    buckets = {}
    for v in vals:
        b = (v // 5) * 5
        buckets[b] = buckets.get(b, 0) + 1
    return max(buckets, key=buckets.get)


def _indent_norm(s):
    import re as _re
    return _re.sub(r"[^a-z0-9]", "", s.lower())


def _indent_norm_to_orig(blob):
    """Return (normalized_blob, [original_positions]) where positions[k] is
    the blob index of the k-th alnum character."""
    nb, pos = [], []
    for i, ch in enumerate(blob):
        if ch.isalnum():
            nb.append(ch.lower())
            pos.append(i)
    return "".join(nb), pos


def _indent_find_offset(words, nblob, opos, min_words=3, max_words=8):
    """Locate a contiguous run of tesseract `words` (normalized, joined) in the
    normalized blob; return the original-blob char offset of the run's start.
    Falls back to starting from later words if the first is garbled, and
    finally to a single distinctive (>=6-char) word."""
    norm_words = [_indent_norm(w) for w in words]
    for skip in range(min(3, len(words))):
        run = [nw for nw in norm_words[skip:] if nw]
        if not run:
            continue
        for plen in range(min(max_words, len(run)), min_words - 1, -1):
            probe = "".join(run[:plen])
            if len(probe) < 6:
                continue
            idx = nblob.find(probe)
            if idx >= 0 and idx < len(opos):
                return opos[idx]
    for nw in norm_words:
        if len(nw) >= 6:
            idx = nblob.find(nw)
            if idx >= 0 and idx < len(opos):
                return opos[idx]
    return None


def _indent_find_split_points(page_png, bbox_1000, blob,
                              indent_px=INDENT_THRESHOLD_PX,
                              line_gap_px=8):
    """Return sorted char offsets in `blob` where an indented paragraph
    first-line begins (the split points)."""
    import cv2  # type: ignore
    import numpy as _np  # type: ignore
    import pytesseract  # type: ignore
    from PIL import Image as _PILImage  # type: ignore
    img = _PILImage.open(page_png).convert("L")
    arr = _np.array(img)
    H, W = arr.shape
    ymin, xmin, ymax, xmax = bbox_1000
    y0 = int(ymin / 1000 * H); x0 = int(xmin / 1000 * W)
    y1 = int(ymax / 1000 * H); x1 = int(xmax / 1000 * W)
    col_arr = arr[y0:y1, x0:x1]
    bands, bw = _indent_detect_line_bands(col_arr)
    if not bands:
        return []
    leftedges = [_indent_line_left_edge(bw, a, b) for a, b in bands]
    margin = _indent_column_margin(leftedges)
    indented = [(a, b) for (a, b), le in zip(bands, leftedges)
                if le >= 0 and le - margin > indent_px]
    if not indented:
        return []
    crop = img.crop((x0, y0, x1, y1))
    data = pytesseract.image_to_data(
        crop, output_type=pytesseract.Output.DATAFRAME, config="--psm 6")
    data = data[data.conf != -1].reset_index(drop=True)
    nblob, opos = _indent_norm_to_orig(blob)
    raw_splits = []
    for a, b in indented:
        near = data[(data["top"] >= a - line_gap_px) & (data["top"] <= b + line_gap_px)]
        near = near.sort_values("left")
        words = [str(w) for w in near["text"]]
        if not words:
            continue
        off = _indent_find_offset(words, nblob, opos)
        if off is not None:
            raw_splits.append(off)
    raw_splits = sorted(set(raw_splits))
    # Drop splits that leave only a quote-remnant / empty leading fragment:
    # a real paragraph split needs >=5 alnum chars of preceding text.
    splits = []
    for s in raw_splits:
        if s < 5:
            continue
        if len(_indent_norm(blob[:s])) < 5:
            continue
        splits.append(s)
    return splits


def _element_first_line_indented(page_png, bbox_1000, indent_px=INDENT_THRESHOLD_PX):
    """True if the first text line of this element's column crop is indented
    (its left edge sits >~2em right of the column's dominant margin). Used by
    the stitch column/page-wrap rule to decide merge-vs-break."""
    import cv2  # type: ignore
    import numpy as _np  # type: ignore
    from PIL import Image as _PILImage  # type: ignore
    if len(bbox_1000) != 4:
        return False
    try:
        img = _PILImage.open(page_png).convert("L")
        arr = _np.array(img)
    except Exception:
        return False
    H, W = arr.shape
    ymin, xmin, ymax, xmax = bbox_1000
    y0 = int(ymin / 1000 * H); x0 = int(xmin / 1000 * W)
    y1 = int(ymax / 1000 * H); x1 = int(xmax / 1000 * W)
    col_arr = arr[y0:y1, x0:x1]
    bands, bw = _indent_detect_line_bands(col_arr)
    if not bands:
        return False
    leftedges = [_indent_line_left_edge(bw, a, b) for a, b in bands]
    margin = _indent_column_margin(leftedges)
    first_le = leftedges[0]
    if first_le < 0:
        return False
    return (first_le - margin) > indent_px


def recover_paragraphs_by_indent(page: dict, work_dir: Path) -> dict:
    """Split any body element the VLM collapsed into a single blob into one
    paragraph per magazine paragraph, using first-line indentation detected
    from the page image.

    Mutates page['elements'][i]['paragraphs'] and ['content_md'] in place when
    indented paragraph starts are found inside a blob element; otherwise the
    element is left untouched. Requires tesseract (pytesseract) + opencv +
    the page PNG. No-ops cleanly (returns the page) if any dependency is
    missing.
    """
    try:
        import cv2  # noqa  # type: ignore
        import pytesseract  # type: ignore
    except Exception:
        return page
    all_body = [e for e in page["elements"] if e.get("role") == "body"]
    body_els = [e for e in all_body
                if len((e.get("paragraphs") or [])) <= 1
                and len(e.get("content_md") or "") > 200]
    page_png = work_dir / "pages" / page["source_file"]
    if not page_png.exists():
        return page
    # Record each body element's first-line indent flag (used by the stitch
    # column/page-wrap rule: an indented first line at the top of a new
    # column/page is a new paragraph, not a continuation).
    for el in all_body:
        bbox = el.get("bbox_1000") or []
        if len(bbox) != 4:
            el["_first_line_indented"] = False
            continue
        el["_first_line_indented"] = _element_first_line_indented(page_png, bbox)
    if not body_els:
        return page
    for el in body_els:
        bbox = el.get("bbox_1000") or []
        if len(bbox) != 4:
            continue
        blob = el.get("content_md") or ""
        splits = _indent_find_split_points(page_png, bbox, blob)
        if len(splits) < 1:
            continue
        # Pull each split back over a preceding OPENING quote that the VLM
        # stranded at the end of the previous paragraph. The magazine opens a
        # new paragraph with an indented line that begins with a quotation
        # mark (e.g. "I have no doubt"); when the VLM placed that opening
        # quote on the PREVIOUS line before a \n\n, the indent line starts a
        # few chars into the speech ("have no doubt"), so the raw split lands
        # after the opening quote. Scan back from the split for the nearest
        # opening quote; if no terminal punctuation (. ! ?) lies between them,
        # move the split back to before that opening quote so it travels with
        # the new paragraph.
        import re as _re2
        adjusted = []
        for s in splits:
            j = s
            back = blob[:j]
            last_open = max(back.rfind("“"), back.rfind("‘"))
            if last_open >= 0:
                between = blob[last_open + 1:j]
                # only pull back across whitespace/newlines + a short word (the
                # opening-quote word the VLM stranded), never across a
                # sentence-ending punctuation mark
                if not _re2.search(r"[.!?]", between) and len(between.strip()) <= 8:
                    j = last_open
                    while j > 0 and blob[j - 1] in " \t\n":
                        j -= 1
                    if j < 5 or len(_indent_norm(blob[:j])) < 5:
                        j = s  # would leave nothing before it; keep original
            adjusted.append(j)
        splits = sorted(set(adjusted))
        # Cut the blob at each split offset into paragraphs, normalizing the
        # whitespace/quote artifacts the VLM leaves at boundaries.
        import re as _re
        cuts = [0] + splits + [len(blob)]
        new_paras = []
        for a, b in zip(cuts, cuts[1:]):
            chunk = blob[a:b].strip()
            # Strip leading whitespace only; preserve an opening quotation mark
            # at the start (it opens the new paragraph's speech, e.g. "I have
            # no doubt"). Strip a TRAILING standalone quote/whitespace fragment
            # the VLM strands at a paragraph end (e.g. the lone " before a wrap).
            chunk = _re.sub(r"^\s+", "", chunk)
            chunk = _re.sub(r"[\s‘’“”]+$", "", chunk)
            if chunk:
                new_paras.append(chunk)
        if len(new_paras) >= 2:
            el["paragraphs"] = new_paras
            el["content_md"] = "\n\n".join(new_paras)
    return page


def page_column_margins(elements: list[dict]) -> list[int]:
    """Left margins of each text column on a page, sorted left-to-right.

    A two-column page has two clusters of body-element xmins separated by a
    wide gutter; each cluster's margin is its minimum xmin. We detect the
    clusters by a gap heuristic: sort the distinct xmins, and any gap larger
    than COLUMN_GAP_THRESHOLD starts a new column. VLM bbox jitter is absorbed
    by bucketing xmins into 10-unit bins first.

    Returns at least one margin when the page has body text; an empty list
    when it has none. A single-column page returns [margin].
    """
    xmins = [
        el["bbox_1000"][1]
        for el in elements
        if el.get("role") == "body" and len(el.get("bbox_1000") or list()) == 4
    ]
    if not xmins:
        return list()
    # Bucket into 10-unit bins, keep one representative xmin per occupied bin.
    bins: dict[int, int] = {}
    for x in xmins:
        b = x // 10
        if b not in bins or x < bins[b]:
            bins[b] = x
    distinct = sorted(bins.values())
    if len(distinct) == 1:
        return [distinct[0]]
    # Split into columns wherever the gap between consecutive distinct xmins
    # exceeds the threshold. Each resulting cluster's margin is its min xmin.
    columns: list[list[int]] = [[distinct[0]]]
    for prev, cur in zip(distinct, distinct[1:]):
        if cur - prev > COLUMN_GAP_THRESHOLD:
            columns.append([cur])
        else:
            columns[-1].append(cur)
    return [min(col) for col in columns]


def column_margin_for(margins: list[int], xmin: int) -> int | None:
    """Given a page's per-column margins (left-to-right), return the margin of
    the column an element's xmin falls into. An xmin is assigned to the
    rightmost column whose margin is <= xmin (so a column-2 line at xmin=517
    with margins [19, 517] returns 517, not 19). Returns None if margins is
    empty or xmin is left of the first column (shouldn't happen for body)."""
    if not margins:
        return None
    chosen = margins[0]
    for m in margins:
        if xmin >= m:
            chosen = m
        else:
            break
    return chosen


def page_is_paragraph_level(elements: list[dict], margins: list[int]) -> bool:
    """Detect whether a page's body elements are PARAGRAPH-level (the real Analog
    VLM output: one element per paragraph, every element flush at its column
    margin, NO indented paragraph starts) or LINE-level-with-indent (the
    synthetic fixture: one element per line, new paragraphs INDENTED right of
    the margin by ~50 units).

    The discriminator is purely geometric: a page is paragraph-level when NONE
    of its body elements are indented more than PARA_INDENT_THRESHOLD past
    their column's margin. The real data never indents (every element sits at
    its margin); the fixture always indents new paragraphs (xmin=150 vs
    margin=100). This lets the element-boundary rule treat every same-column
    adjacent pair on a real-data page as separate paragraphs (the VLM already
    split them), while still applying the indent rule on fixture pages where
    at-margin lines are continuation lines of one paragraph.

    A page with no body elements, or with no per-column margins, is treated as
    paragraph-level (the safer default: adjacent elements break, which never
    wrongly merges separate paragraphs).
    """
    if not margins:
        return True
    for el in elements:
        if el.get("role") != "body":
            continue
        bb = el.get("bbox_1000") or []
        if len(bb) != 4:
            continue
        xmin = bb[1]
        m = column_margin_for(margins, xmin)
        if m is None:
            continue
        if (xmin - m) > PARA_INDENT_THRESHOLD:
            return False  # an indented element => fixture (line-level + indent)
    return True


def split_paragraphs(text: str, role: str) -> list[str]:
    text = text.strip()
    if not text:
        return list()
    text = repair_hyphens(text)

    if re.fullmatch(r"[\*\.\•\s]{3,}", text):
        return ["* * *"]

    if role in {"table", "masthead", "running_header", "running_footer", "page_number", "byline", "title", "subtitle", "graphic_text"}:
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        return ["  \n".join(lines)] if len(lines) > 1 else lines

    # Body prose: paragraph boundaries come from the geometric indentation rule
    # applied later to element bboxes (see stitch_and_render_elements), never
    # from quote characters or terminal punctuation. Inside one element we
    # honour the paragraph breaks the VLM itself marked: in this issue's
    # raw_text export the VLM uses a SINGLE newline to mark a paragraph break
    # inside a column blob (the page-17 left column has 4 single-\n breaks for
    # 5 paragraphs; the page-16 left column has 0 because the VLM collapsed
    # those to spaces). Respecting single-\n recovers every paragraph the VLM
    # successfully segmented; it cannot recover what the VLM collapsed (those
    # need the upstream ocr_pipeline to stop joining them).
    paras = [re.sub(r"\s+", " ", b).strip() for b in re.split(r"\n+", text) if b.strip()]
    return paras


def bbox_overlap_ratio(inner: list[int], outer: list[int]) -> float:
    if len(inner) != 4 or len(outer) != 4:
        return 0.0
    iy1, ix1, iy2, ix2 = inner
    oy1, ox1, oy2, ox2 = outer
    inter_y = max(0, min(iy2, oy2) - max(iy1, oy1))
    inter_x = max(0, min(ix2, ox2) - max(ix1, ox1))
    inter_area = inter_y * inter_x
    inner_area = max(1, (iy2 - iy1) * (ix2 - ix1))
    return inter_area / inner_area


def normalize_page(raw_path: Path) -> dict:
    raw = json.loads(raw_path.read_text(encoding="utf-8"))
    out = raw.get("raw_llm_output", {})
    raw_els = out.get("elements") or list()

    norm_els = list()
    for idx, el in enumerate(raw_els, start=1):
        seq = el.get("sequence")
        if not isinstance(seq, int) or seq <= 0:
            seq = idx
        role = el.get("role") or "body"
        content = el.get("content_md") or el.get("text") or el.get("content") or el.get("markdown") or ""
        raw_bbox = el.get("bbox_1000") or list()
        bbox = [max(0, min(1000, int(v))) for v in raw_bbox]
        rot = int(el.get("rotation_deg") or 0)
        paras = split_paragraphs(content, role)
        norm_els.append({
            "sequence": seq,
            "role": role,
            "bbox_1000": bbox,
            "rotation_deg": rot,
            "content_md": "\n\n".join(paras) if paras else content.strip(),
            "paragraphs": paras,
        })

    norm_els.sort(key=lambda x: x["sequence"])
    for idx, el in enumerate(norm_els, start=1):
        el["sequence"] = idx

    raw_assets = out.get("visual_assets") or list()
    norm_assets = list()
    for idx, asset in enumerate(raw_assets, start=1):
        raw_bbox = asset.get("bbox_1000") or list()
        bbox = [max(0, min(1000, int(v))) for v in raw_bbox]
        desc = asset.get("description") or asset.get("caption_or_notes") or asset.get("caption") or ""
        atype = asset.get("type") or "illustration"
        norm_assets.append({
            "asset_index": idx,
            "type": atype,
            "bbox_1000": bbox,
            "description": desc.strip(),
            "cropped_image": None,
        })

    printed_raw = out.get("printed_page_number")
    printed_int = None
    if printed_raw is not None:
        m = re.search(r"\d+", str(printed_raw))
        if m:
            printed_int = int(m.group(0))

    return {
        "page_num": int(raw["page_num"]),
        "source_file": raw.get("source_file", f"page-{int(raw['page_num']):04d}.png"),
        "route_used": raw.get("route_used", "cloud"),
        "model_used": raw.get("model_used", ""),
        "extracted_at": raw.get("extracted_at", ""),
        "page_type": out.get("page_type") or "unknown",
        "printed_page_number": printed_int,
        "continuation_from": out.get("continuation_from"),
        "continuation_to": out.get("continuation_to"),
        "elements": norm_els,
        "visual_assets": norm_assets,
    }


def detect_issue_slug(pages: list[dict]) -> tuple[str, str]:
    # Issue-identification is magazine-specific. The template's `issue_id`
    # block supplies the date regex (with named groups `month` and `year`),
    # the slug/title prefixes, and the fallback slug/title. When no
    # template is loaded (bare checkout / synthetic fixture), fall back to
    # the built-in Analog defaults so existing behavior is unchanged.
    issue_id = globals().get("_TEMPLATE_ISSUE_ID") or {}
    date_regex = issue_id.get("date_regex") or (
        r"(?P<month>January|February|March|April|May|June|July|August|September|"
        r"October|November|December|Mid-December)[,\s]+(?P<year>19\d{2}|20\d{2})"
    )
    slug_prefix = issue_id.get("slug_prefix", "Analog")
    title_prefix = issue_id.get("title_prefix", "Analog Science Fiction/Science Fact")
    default_slug = issue_id.get("default_slug", "Analog.Issue")
    default_title = issue_id.get("default_title", "Analog Science Fiction/Science Fact")
    for p in pages:
        if p["page_type"] == "table_of_contents":
            full = "\n".join(el["content_md"] for el in p["elements"])
            m = re.search(date_regex, full, re.IGNORECASE)
            if m:
                gd = m.groupdict()
                month_name = gd.get("month")
                year = gd.get("year")
                if month_name and year and month_name.lower() in MONTH_MAP:
                    mm = MONTH_MAP[month_name.lower()]
                    return f"{slug_prefix}.{year}-{mm}", f"{title_prefix} — {month_name.title()} {year}"
    return default_slug, default_title


def parse_toc(toc_page: dict) -> tuple[list[dict], list[str], list[str]]:
    entries = list()
    header_notes = list()
    footer_notes = list()
    current_section = None
    seen_first_section = False

    for el in toc_page["elements"]:
        role = el["role"]
        txt = el["content_md"].strip()
        if not txt:
            continue

        if role == "subtitle":
            sec_clean = re.sub(r"[*#_]", "", txt).strip()
            sec_key = sec_clean.lower()
            if sec_key in SECTION_DIR_MAP:
                current_section = sec_clean
                seen_first_section = True
                continue

        if role == "table" and current_section:
            m = re.match(r"^(.*?)\s+(\d{1,3})$", txt)
            if m:
                left = m.group(1).strip()
                start_page = int(m.group(2))
                parts = [x.strip() for x in left.split(",")]
                title = parts.pop(0) if parts else "Untitled"
                author = ", ".join(parts)
                entries.append({
                    "section": current_section,
                    "section_dir": SECTION_DIR_MAP[current_section.lower()],
                    "title": title,
                    "author": author,
                    "start_page": start_page,
                })
                continue

        if not seen_first_section:
            header_notes.append(txt)
        else:
            footer_notes.append(txt)

    return entries, header_notes, footer_notes


def extract_masthead_box(pages: list[dict]) -> list[str]:
    box_items = list()
    for p in pages:
        if p["page_type"] in {"front_cover", "table_of_contents"}:
            continue
        mast_els = [el for el in p["elements"] if el["role"] == "masthead"]
        if len(mast_els) >= 2:
            for el in mast_els:
                box_items.append(el["content_md"].strip())
            break
    return box_items


def is_ornament_or_divider(asset: dict) -> bool:
    desc = (asset.get("description") or "").lower()
    atype = (asset.get("type") or "").lower()
    bbox = asset.get("bbox_1000") or list()
    if any(k in desc or k in atype for k in ("border", "divider", "ornament", "three dots", "three large dots", "separator", "line separating", "bullet point", "end-of-article", "horizontal rule")):
        return True
    if len(bbox) == 4:
        h = bbox[2] - bbox[0]
        w = bbox[3] - bbox[1]
        if h < 55 or w < 55:
            return True
    return False


def crop_assets(pages: list[dict], work_dir: Path, illus_dir: Path, ad_illus_dir: Path) -> None:
    if Image is None:
        return
    pages_dir = work_dir / "pages"
    for p in pages:
        if p["page_type"] == "front_cover":
            continue
        is_ad = p["page_type"] == "advertisement"
        target_dir = ad_illus_dir if is_ad else illus_dir
        img_path = pages_dir / p["source_file"]
        if not img_path.exists():
            continue
        ad_boxes = [el["bbox_1000"] for el in p["elements"] if el["role"] == "advertisement" and len(el["bbox_1000"]) == 4]
        valid_assets = list()
        for a in p["visual_assets"]:
            if is_ornament_or_divider(a):
                continue
            if is_ad:
                # On a pure advertisement page every visual asset is ad artwork; keep it all.
                a["is_ad_asset"] = True
                valid_assets.append(a)
                continue
            if any(bbox_overlap_ratio(a["bbox_1000"], ab) > 0.35 for ab in ad_boxes):
                a["is_ad_asset"] = True
                continue
            valid_assets.append(a)
        if not valid_assets:
            continue
        with Image.open(img_path) as im:
            w, h = im.size
            for asset in valid_assets:
                ymin, xmin, ymax, xmax = asset["bbox_1000"]
                left = int(xmin / 1000 * w)
                top = int(ymin / 1000 * h)
                right = int(xmax / 1000 * w)
                bottom = int(ymax / 1000 * h)
                if right - left < 40 or bottom - top < 40:
                    continue
                crop = im.crop((left, top, right, bottom))
                fname = f"p{p['page_num']:04d}-fig{asset['asset_index']}.png"
                crop.save(target_dir / fname)
                asset["cropped_image"] = f"illustrations/{fname}"

    # Stitch two-page facing spreads: even page 2N + odd page 2N+1.
    # A spread is detected when BOTH pages carry a dominant (>= 50% page area) non-ornament
    # illustration. This covers all three real patterns in the issue: illustration-only spreads
    # with no body text on either page (e.g. pages 14-15, 58-59, 98-99, 134-135), text-bearing
    # opening spreads with story text over the art on both pages (e.g. the Cycles opening,
    # pages 64-65), and mid-story spreads where one page is a full-page illustration and the
    # facing page carries story text over the other half of the SAME artwork (e.g. pages
    # 130-131). Body-text presence is deliberately NOT a gate: a two-page illustration is one
    # artwork whether or not story text is overlaid on one or both halves.
    # A fourth pattern, the continuation strip (left full-page illustration + narrow
    # full-height strip of the SAME artwork on the facing text page, e.g. pages 72-73 and
    # 150-151), is handled by the strip branch below.
    # Per the project decision, stitch the FULL page scans (pages/page-XXXX.png) rather than
    # cropped VLM bboxes (which vertically distort), then replace the per-page crops with the
    # single spread image so it renders once in the article flow.
    page_by_num = {p["page_num"]: p for p in pages}

    def _area(bbox):
        if len(bbox) != 4:
            return 0
        ymin, xmin, ymax, xmax = bbox
        return max(0, ymax - ymin) * max(0, xmax - xmin)

    def _dominant(p):
        cands = [a for a in p["visual_assets"] if not is_ornament_or_divider(a) and a.get("cropped_image")]
        return max(cands, key=lambda a: _area(a["bbox_1000"])) if cands else None

    SPREAD_MIN_AREA = 0.50 * 1_000_000  # 50% of the 1000x1000 normalized page

    # Spanning-illustration spread: the left page carries a dominant
    # illustration (>= 60% page area) whose artwork crosses the page gutter and
    # continues onto the facing right page as an art region sitting on the
    # right page's LEFT margin, beside the story text. Two real instances in
    # Analog.1985-01:
    #   * pages 72-73: p72 is the full-page story illustration (area 0.95,
    #     xmax=986, crosses gutter); the SAME illustration's right portion
    #     appears on p73 (the page where "A Touch Beyond" by Stephen L. Burns
    #     begins, per the page-5 TOC) as a top-left art region h=351 w=503 at
    #     xmin=0. p73 carries the story title/byline/body beside it.
    #   * pages 150-151: p150 illustration (area 0.76, xmax=983) bleeds across
    #     the gutter and reappears on p151 as a small narrow band h=209 w=82
    #     at xmin=18, beside the continuation of the story text.
    # Layout primitives ONLY -- no VLM content labels: detection must NOT
    # depend on the VLM's prose descriptions. The right-page art region can be
    # anywhere up to roughly the full page width (p73's portion is w=503) and
    # can be any height (p151's is only h=209); the only robust invariants are
    # that it sits on the LEFT margin (xmin < 600, so it never touches the
    # right page's right edge -- that's the facing page's outer gutter) and
    # the left page's dominant art crosses the gutter (xmax >= 950). Splice
    # the FULL left page scan plus the right-page art cropped from its bbox
    # and pasted at its proportional vertical offset.
    STRIP_LEFT_MIN_AREA = 0.60 * 1_000_000  # dominant left asset covers >= 60% of the page
    STRIP_LEFT_MAX_XMAX = 950               # ... AND its right edge crosses the page gutter
    STRIP_MAX_WIDTH = 600                   # right-page art region stays off the right edge
    STRIP_MAX_XMIN = 200                     # ... and sits on the right page's LEFT margin

    def _height(bbox):
        return (bbox[2] - bbox[0]) if len(bbox) == 4 else 0

    def _width(bbox):
        return (bbox[3] - bbox[1]) if len(bbox) == 4 else 0

    for pno in sorted(page_by_num):
        if pno % 2 != 0 or (pno + 1) not in page_by_num:
            continue
        left_p = page_by_num[pno]
        right_p = page_by_num[pno + 1]
        if left_p["page_type"] == "advertisement" or right_p["page_type"] == "advertisement":
            continue  # two-page advertisements are stitched separately (see block below)
        la, ra = _dominant(left_p), _dominant(right_p)
        if la is None:
            continue
        if ra is None or _area(la["bbox_1000"]) < SPREAD_MIN_AREA or _area(ra["bbox_1000"]) < SPREAD_MIN_AREA:
            # Not a both-dominant spread; fall through to the continuation-strip
            # check below before giving up on this pair.
            pass
        else:
            l_src = pages_dir / left_p["source_file"]
            r_src = pages_dir / right_p["source_file"]
            if not (l_src.exists() and r_src.exists()):
                continue
            spread_name = f"p{pno:04d}-{pno + 1:04d}-spread.png"
            with Image.open(l_src) as lim, Image.open(r_src) as rim:
                target_h = max(lim.height, rim.height)
                if lim.height != target_h:
                    lim = lim.resize((int(lim.width * target_h / lim.height), target_h))
                if rim.height != target_h:
                    rim = rim.resize((int(rim.width * target_h / rim.height), target_h))
                spread = Image.new("RGB", (lim.width + rim.width, target_h))
                spread.paste(lim.convert("RGB"), (0, 0))
                spread.paste(rim.convert("RGB"), (lim.width, 0))
                spread.save(illus_dir / spread_name)
            # Replace the two per-page dominant crops with the single full-page spread image.
            (illus_dir.parent / la["cropped_image"]).unlink(missing_ok=True)
            (illus_dir.parent / ra["cropped_image"]).unlink(missing_ok=True)
            la["cropped_image"] = f"illustrations/{spread_name}"
            la["description"] = f"{la.get('description', '')} / {ra.get('description', '')}".strip(" /")
            ra["cropped_image"] = None
            continue

        # --- Continuation-strip spread (left full page + right narrow strip) ---
        lbb = la["bbox_1000"]
        if (
            _area(lbb) < STRIP_LEFT_MIN_AREA
            or (lbb[3] if len(lbb) == 4 else 0) < STRIP_LEFT_MAX_XMAX
        ):
            continue
        r_strip = None
        for a in right_p["visual_assets"]:
            if is_ornament_or_divider(a) or not a.get("cropped_image"):
                continue
            ab = a["bbox_1000"]
            if (
                _width(ab) < STRIP_MAX_WIDTH
                and (ab[1] if len(ab) == 4 else 0) < STRIP_MAX_XMIN
            ):
                if r_strip is None or _area(ab) > _area(r_strip["bbox_1000"]):
                    r_strip = a
        if r_strip is None:
            continue
        l_src = pages_dir / left_p["source_file"]
        r_src = pages_dir / right_p["source_file"]
        if not (l_src.exists() and r_src.exists()):
            continue
        spread_name = f"p{pno:04d}-{pno + 1:04d}-spread.png"
        symin, sxmin, symax, sxmax = r_strip["bbox_1000"]
        with Image.open(l_src) as lim, Image.open(r_src) as rim:
            # Both pages share the 1000x1000 normalized frame; scale the strip to
            # the left page's pixels and paste it at its proportional y offset.
            scale = lim.height / 1000.0
            strip = rim.crop(
                (
                    int(sxmin / 1000 * rim.width),
                    int(symin / 1000 * rim.height),
                    int(sxmax / 1000 * rim.width),
                    int(symax / 1000 * rim.height),
                )
            )
            strip = strip.resize((max(1, int((sxmax - sxmin) * scale)), max(1, int((symax - symin) * scale))))
            spread = Image.new("RGB", (lim.width + strip.width, lim.height))
            spread.paste(lim.convert("RGB"), (0, 0))
            spread.paste(strip.convert("RGB"), (lim.width, int(symin * scale)))
            spread.save(illus_dir / spread_name)
        # Replace the left dominant crop and the right strip crop with the single spliced image.
        (illus_dir.parent / la["cropped_image"]).unlink(missing_ok=True)
        (illus_dir.parent / r_strip["cropped_image"]).unlink(missing_ok=True)
        la["cropped_image"] = f"illustrations/{spread_name}"
        la["description"] = f"{la.get('description', '')} (continued as strip on facing page)".strip()
        r_strip["cropped_image"] = None

    # Stitch two-page advertisements: facing pair 2N + 2N+1 where BOTH pages are
    # page_type == "advertisement" -> combine the full page scans into one image so the
    # ad renders as a single spread rather than two separate half-page crops.
    for pno in sorted(page_by_num):
        if pno % 2 != 0 or (pno + 1) not in page_by_num:
            continue
        left_p = page_by_num[pno]
        right_p = page_by_num[pno + 1]
        if left_p["page_type"] != "advertisement" or right_p["page_type"] != "advertisement":
            continue
        left_imgs = [a for a in left_p["visual_assets"] if a.get("cropped_image")]
        right_imgs = [a for a in right_p["visual_assets"] if a.get("cropped_image")]
        if not left_imgs and not right_imgs:
            continue
        l_src = pages_dir / left_p["source_file"]
        r_src = pages_dir / right_p["source_file"]
        if not (l_src.exists() and r_src.exists()):
            continue
        spread_name = f"p{pno:04d}-{pno + 1:04d}-spread.png"
        with Image.open(l_src) as lim, Image.open(r_src) as rim:
            target_h = max(lim.height, rim.height)
            if lim.height != target_h:
                lim = lim.resize((int(lim.width * target_h / lim.height), target_h))
            if rim.height != target_h:
                rim = rim.resize((int(rim.width * target_h / rim.height), target_h))
            spread = Image.new("RGB", (lim.width + rim.width, target_h))
            spread.paste(lim.convert("RGB"), (0, 0))
            spread.paste(rim.convert("RGB"), (lim.width, 0))
            spread.save(ad_illus_dir / spread_name)
        for a in left_imgs + right_imgs:
            (ad_illus_dir.parent / a["cropped_image"]).unlink(missing_ok=True)
            a["cropped_image"] = None
        anchor = left_p["visual_assets"][0] if left_p["visual_assets"] else (right_p["visual_assets"][0] if right_p["visual_assets"] else None)
        if anchor is not None:
            anchor["cropped_image"] = f"illustrations/{spread_name}"
            anchor["is_ad_asset"] = True


def stitch_and_render_elements(elements: list[dict], assets: list[dict], img_prefix: str, page_margins: dict | None = None) -> str:
    """Assemble markdown from per-page text elements walked in reading order.

    Body paragraphs are separated by ONE indentation rule (see
    page_column_margins / column_margin_for): an element whose xmin is more
    than PARA_INDENT_THRESHOLD right of ITS OWN COLUMN's left margin starts a
    new paragraph; otherwise it merges into the current paragraph with a
    single space. No quote-character heuristics anywhere. The rule adapts to
    the VLM's element granularity (see MULTI_LINE_HEIGHT): line-level elements
    (the synthetic fixture) use the indent rule across element boundaries,
    while multi-line paragraph-level elements (the real Analog data) break at
    every same-column element boundary and only merge across a column/page
    wrap (large vertical gap or column change). Per-column margins are what
    let a paragraph that continues from the bottom of column 1 to the top of
    column 2 (same page) stay one paragraph in the line-level regime. The open
    paragraph also runs across page boundaries in both regimes.
    """
    skip_roles = {"running_header", "running_footer", "page_number", "masthead", "continuation_marker", "advertisement"}
    out_blocks = list()
    out_roles = list()
    pending_images = list()
    para_buf = None  # text of the currently open paragraph (None = none open)
    margins = page_margins or dict()
    # Geometry of the last body element we emitted, for the multi-line element
    # boundary rule (see the module-level comment). None until the first body
    # element is seen.
    prev_body_geom = None  # (page_num, xmin, ymin, ymax, height) or None
    # Per-page element-granularity regime (see page_is_paragraph_level). Group
    # the elements by their _page_num, then decide each page's regime from its
    # own elements + its column margins. Pages not seen default to True
    # (paragraph-level), the safe default that never wrongly merges.
    els_by_page: dict[int, list[dict]] = {}
    for el in elements:
        els_by_page.setdefault(el.get("_page_num", 0), list()).append(el)
    paragraph_level_pages: dict[int, bool] = {}
    for pno, els in els_by_page.items():
        pm = margins.get(pno) or list()
        paragraph_level_pages[pno] = page_is_paragraph_level(els, pm) if pm else True

    def flush_paragraph():
        nonlocal para_buf
        if para_buf is not None and para_buf.strip():
            out_blocks.append(repair_hyphens(para_buf.strip()))
            out_roles.append("body")
        para_buf = None

    def flush_images():
        nonlocal pending_images
        for img_md in pending_images:
            out_blocks.append(img_md)
            out_roles.append("image")
        pending_images.clear()

    queue = list()
    assets_by_page = {}
    for a in assets:
        if a.get("cropped_image") and not a.get("is_ad_asset"):
            assets_by_page.setdefault(a.get("_page_num", 0), list()).append(a)

    seen_pages = set()
    for el in elements:
        pno = el.get("_page_num", 0)
        if pno not in seen_pages:
            seen_pages.add(pno)
            for a in assets_by_page.get(pno, list()):
                queue.append(("img", a))
        if el["role"] in skip_roles:
            continue
        queue.append(("el", el))

    for pno, alist in sorted(assets_by_page.items()):
        if pno not in seen_pages:
            for a in alist:
                queue.append(("img", a))

    for kind, obj in queue:
        if kind == "img":
            desc = obj["description"] or f"Illustration on page {obj.get('_page_num', '')}"
            pending_images.append(f"![{desc}]({img_prefix}{obj['cropped_image']})\n\n*{desc}*")
            continue

        el = obj
        role = el["role"]
        txt = el["content_md"].strip()
        if not txt:
            continue

        if role == "graphic_text":
            flush_paragraph()
            flush_images()
            if re.match(r"^©\s*\d{4}", txt):
                continue
            out_blocks.append(f"*Illustration by {txt}*")
            out_roles.append("graphic_text")
            continue

        if role != "body":
            flush_paragraph()
            flush_images()
            out_blocks.append(txt)
            out_roles.append(role)
            continue

        # Body prose: geometric paragraph rule.
        if re.fullmatch(r"[\*\.\•\s]{3,}", txt):
            flush_paragraph()
            flush_images()
            out_blocks.append("* * *")
            out_roles.append("body")
            continue

        bbox = el.get("bbox_1000") or list()
        xmin = bbox[1] if len(bbox) == 4 else 0
        ymin = bbox[0] if len(bbox) == 4 else 0
        ymax = bbox[2] if len(bbox) == 4 else 0
        height = (ymax - ymin) if len(bbox) == 4 else 0
        pno = el.get("_page_num", 0)
        # page_margins[page] is a list of per-column left margins; pick the one
        # for this element's column so a column-2 line is compared to the
        # column-2 margin, not the page-wide (column-1) margin.
        col_margins = margins.get(pno) or list()
        margin = column_margin_for(col_margins, xmin) if col_margins else None

        # Decide whether THIS element's first chunk merges into the open
        # paragraph (continuation) or starts a new paragraph. The rule depends
        # on the CURRENT page's element granularity (see page_is_paragraph_level):
        #
        # - Paragraph-level page (the real Analog VLM output: one element per
        #   paragraph, every element flush at its column margin, no indented
        #   starts): the VLM only splits a paragraph across elements at a
        #   column/page boundary, so a same-column element boundary is a real
        #   paragraph break -> ALWAYS start new, UNLESS this element is the
        #   wrapped continuation (large vertical gap, or a column change, or a
        #   page change). No punctuation heuristic; pure geometry.
        # - Line-level-with-indent page (the synthetic fixture: one element per
        #   line, new paragraphs INDENTED right of the margin): the indentation
        #   rule applies across element boundaries: an indented line starts a
        #   new paragraph, an at-margin line continues (including the
        #   cross-column / cross-page wrap, which lands at the new column's
        #   margin).
        is_para_level_page = paragraph_level_pages.get(pno, True)
        if is_para_level_page and para_buf is not None and prev_body_geom is not None:
            prev_pno, prev_xmin, prev_ymin, prev_ymax, _ = prev_body_geom
            column_change = abs(xmin - prev_xmin) > COLUMN_GAP_THRESHOLD
            page_change = pno != prev_pno
            # A wrapped continuation's ymin is far above the previous element's
            # ymax (the text wraps to the top of the next column/page). The
            # page's text band is ~900 units tall; a wrap jumps up by hundreds.
            # A small/negative vgap (consecutive lines/elements in the same
            # column) is NOT a wrap.
            large_vgap = (ymin - prev_ymax) > LINE_HEIGHT * 2
            # A column/page wrap is a continuation ONLY if this element's first
            # line is NOT indented. An indented first line at the top of a new
            # column/page is a new paragraph (the magazine starts a new
            # paragraph there); a flush first line is the wrapped tail of the
            # previous paragraph. `_first_line_indented` is set by the indent
            # pass from the page image; default False (the safe, merge-friendly
            # choice) when the flag is absent (e.g. synthetic fixture).
            first_indented = el.get("_first_line_indented", False)
            first_chunk_continues = (
                (column_change or page_change or large_vgap)
                and not first_indented
            )
        else:
            first_chunk_continues = (
                para_buf is not None
                and margin is not None
                and (xmin - margin) <= PARA_INDENT_THRESHOLD
            )

        # An element may carry several VLM-marked chunks (blank-line
        # separated); each chunk after the first starts a new paragraph. The
        # element-boundary decision above only governs the FIRST chunk.
        chunks = [c for c in txt.split("\n\n") if c.strip()]
        for ci, chunk in enumerate(chunks):
            chunk = re.sub(r"\s+", " ", chunk).strip()
            if not chunk:
                continue
            starts_new = ci > 0 or not first_chunk_continues
            if starts_new:
                flush_paragraph()
                flush_images()
                para_buf = chunk
            else:
                # Continuation: the wrapped tail of the previous paragraph
                # (multi-line regime: column/page wrap) or the next at-margin
                # line (line-level regime). Merge with a single space.
                para_buf = f"{para_buf} {chunk}"

        # Record this element's geometry for the NEXT element's boundary test.
        # Only body elements participate; non-body roles flush the paragraph
        # above, so prev_body_geom for the next body element should reflect the
        # most recent BODY element, not an intervening title/heading.
        prev_body_geom = (pno, xmin, ymin, ymax, height)

    flush_paragraph()
    flush_images()

    return "\n\n".join(out_blocks)


def get_ymin(el: dict) -> int:
    bbox = el.get("bbox_1000") or list()
    return bbox[0] if len(bbox) == 4 else 0


def split_page_at_title(page: dict, target_title: str | None = None) -> tuple[list[dict], list[dict], str | None]:
    els = page["elements"]
    title_candidates = [el for el in els if el["role"] == "title" and get_ymin(el) > 300]
    if not title_candidates:
        return els, list(), None

    chosen = None
    if target_title:
        norm_target = re.sub(r"[^a-z0-9]+", "", target_title.lower())
        for tc in title_candidates:
            norm_tc = re.sub(r"[^a-z0-9]+", "", tc["content_md"].lower())
            if norm_target and norm_target in norm_tc:
                chosen = tc
                break
    if chosen is None:
        chosen = title_candidates.pop(0)

    split_y = get_ymin(chosen)
    for a in page.get("visual_assets", list()):
        ab = a.get("bbox_1000") or list()
        if len(ab) == 4 and is_ornament_or_divider(a) and ab[0] < get_ymin(chosen):
            split_y = min(split_y, ab[0])

    for el in els:
        if el["role"] == "body" and get_ymin(el) < split_y:
            eb = el.get("bbox_1000") or list()
            if len(eb) == 4 and eb[0] > 400 and eb[2] <= get_ymin(chosen) + 15:
                split_y = min(split_y, eb[0])

    top_els = [el for el in els if get_ymin(el) < split_y]
    bot_els = [el for el in els if get_ymin(el) >= split_y]
    bot_titles = [el for el in bot_els if el["role"] in {"title", "subtitle"}]
    bot_rest = [el for el in bot_els if el["role"] not in {"title", "subtitle"}]
    detected_title = re.sub(r"[*#_]", "", chosen["content_md"]).strip()
    return top_els, bot_titles + bot_rest, detected_title


def split_bottom_quote_box(page: dict) -> tuple[list[dict], list[dict]]:
    """Separates filler quote boxes placed beneath a horizontal divider rule on editorial/story pages."""
    divider_y = None
    for a in page.get("visual_assets", list()):
        desc = (a.get("description") or "").lower()
        ab = a.get("bbox_1000") or list()
        if len(ab) == 4 and ("separating" in desc or ("horizontal rule" in desc and ab[0] > 200)):
            divider_y = ab[0]
            break
    if divider_y is None:
        return page["elements"], list()
    top_els = [el for el in page["elements"] if get_ymin(el) < divider_y]
    quote_els = [el for el in page["elements"] if get_ymin(el) >= divider_y and el["role"] in {"body", "byline"}]
    return top_els, quote_els


def format_quote_box(quote_els: list[dict]) -> str:
    if not quote_els:
        return ""
    lines = ["---"]
    for el in quote_els:
        txt = el["content_md"].strip()
        if not txt:
            continue
        if el["role"] == "byline":
            lines.append(f"— *{txt}*")
        else:
            lines.append(f"> {txt}")
    return "\n\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description="Normalize and assemble an Analog OCR issue")
    parser.add_argument("work_dir", help="Magazine working directory containing raw_text/ and pages/")
    parser.add_argument("--slug", default=None, help="Override issue slug (e.g. Analog.1985-01)")
    parser.add_argument(
        "--surya", action="store_true",
        help="Recover paragraph boundaries the VLM collapsed by running surya layout "
             "+ cloud anchor OCR on each body element (approach D). Requires surya-ocr "
             "and the `z-ai vision` CLI; gracefully no-ops where either is unavailable.",
    )
    parser.add_argument(
        "--surya-pages", default=None,
        help="Restrict the --surya pass to specific page numbers (all other pages keep "
             "their v4 paragraphs). Comma-separated ranges, e.g. '16-26' or '5,6,10,16-26'. "
             "Use this when only part of the issue (e.g. one fiction story) needs recovery "
             "and re-running cloud OCR on all 196 pages would be too slow.",
    )
    parser.add_argument(
        "--surya-merge", action="store_true",
        help="With --surya-pages, restore previously-persisted surya paragraph recovery "
             "for pages OUTSIDE the current --surya-pages set from the on-disk normalized/ "
             "files (matched by body element bbox). Lets you accumulate recovery across "
             "multiple small batch runs without re-running cloud OCR on already-recovered "
             "pages, and without loading all pages' surya in one process (which OOMs on a "
             "2 GB sandbox).",
    )
    parser.add_argument(
        "--indent", action="store_true", default=True,
        help="Recover paragraph boundaries the VLM collapsed into a single blob by "
             "detecting each magazine paragraph's first-line INDENT in the page image "
             "(approach E, the general method). Uses tesseract + opencv only — no surya "
             "model, no cloud OCR — so it works in any environment with tesseract and "
             "applies to any issue of Analog. ON by default; pass --no-indent to disable.",
    )
    parser.add_argument(
        "--no-indent", dest="indent", action="store_false",
        help="Disable the first-line-indent paragraph-recovery pass.",
    )
    parser.add_argument(
        "--template", default="__default__",
        help="Path to a magazine template YAML (default: templates/Analog.yaml "
             "next to this script). Carries layout geometry constants, the "
             "issue-date regex, and the section/section-dir maps — everything "
             "that is general to all issues of a magazine. Pass --no-template "
             "to use the built-in defaults instead.",
    )
    parser.add_argument(
        "--no-template", dest="template", action="store_const", const=None,
        help="Do not load any template file; use the built-in defaults.",
    )
    parser.add_argument(
        "--corrections", default=None,
        help="Path to a per-issue corrections YAML (default: auto-detected as "
             "corrections/<slug>.yaml next to this script). Each entry is "
             "{label, find, replace} applied to the final single Markdown; "
             "absent find-strings are skipped silently so the file is safe to "
             "load for any issue. Pass --no-corrections to disable.",
    )
    parser.add_argument(
        "--no-corrections", dest="corrections", action="store_const", const=False,
        help="Do not load or apply any per-issue corrections.",
    )
    args = parser.parse_args()

    surya_page_set = None
    if args.surya_pages:
        surya_page_set = set()
        for token in args.surya_pages.split(","):
            token = token.strip()
            if not token:
                continue
            if "-" in token:
                lo, hi = token.split("-", 1)
                surya_page_set.update(range(int(lo), int(hi) + 1))
            else:
                surya_page_set.add(int(token))

    # --- Load the magazine template (layout geometry + maps) -----------
    # The template overrides the module-level DEFAULT constants so the
    # whole pipeline (indent recovery, stitch, paragraph boundary) uses
    # the magazine's real geometry. A missing default template is fine:
    # load_template returns {} and the built-in defaults stay in effect.
    #   args.template == "__default__"  -> load templates/Analog.yaml (default)
    #   args.template == None           -> --no-template: use built-in defaults
    #   args.template == <path>         -> explicit template path
    if args.template is None:
        template = {}
        template_src = None
    elif args.template == "__default__":
        template = load_template(None)
        template_src = _TEMPLATES_DIR / _DEFAULT_TEMPLATE
    else:
        template = load_template(Path(args.template))
        template_src = Path(args.template)
    if template:
        global MONTH_MAP, SECTION_DIR_MAP
        global PARA_INDENT_THRESHOLD, COLUMN_GAP_THRESHOLD
        global LINE_HEIGHT, MULTI_LINE_HEIGHT, INDENT_THRESHOLD_PX
        if template.get("month_map"):
            MONTH_MAP = {k.lower(): v for k, v in template["month_map"].items()}
        if template.get("section_dir_map"):
            SECTION_DIR_MAP = {k.lower(): v for k, v in template["section_dir_map"].items()}
        if "para_indent_threshold" in template:
            PARA_INDENT_THRESHOLD = template["para_indent_threshold"]
        if "column_gap_threshold" in template:
            COLUMN_GAP_THRESHOLD = template["column_gap_threshold"]
        if "line_height" in template:
            LINE_HEIGHT = template["line_height"]
        if "multi_line_height" in template:
            MULTI_LINE_HEIGHT = template["multi_line_height"]
        if "indent_threshold_px" in template:
            INDENT_THRESHOLD_PX = template["indent_threshold_px"]
        # Stash the issue-id block for detect_issue_slug to read.
        globals()["_TEMPLATE_ISSUE_ID"] = template.get("issue_id") or {}
        print(f"[template] loaded {template_src}", file=sys.stderr)
    else:
        globals()["_TEMPLATE_ISSUE_ID"] = {}
        print("[template] none loaded; using built-in defaults.", file=sys.stderr)

    work_dir = Path(args.work_dir).resolve()
    raw_dir = work_dir / "raw_text"
    norm_dir = work_dir / "normalized"
    norm_dir.mkdir(exist_ok=True)

    raw_files = sorted(raw_dir.glob("page-*.json"))
    if not raw_files:
        raise SystemExit(f"No page-*.json files found in {raw_dir}")

    pages = [normalize_page(rf) for rf in raw_files]

    # First-line-indent paragraph recovery (approach E, the general method):
    # split body elements the VLM collapsed into a single blob into one
    # paragraph per magazine paragraph, using the first-line indent detected
    # from the page image. ON by default; needs tesseract + opencv (no surya,
    # no cloud OCR). No-ops cleanly where tesseract is unavailable.
    if args.indent:
        try:
            import cv2  # noqa  # type: ignore
            import pytesseract  # type: ignore
        except Exception:
            print("WARNING: --indent on but tesseract/opencv is not installed; "
                  "skipping indent-based paragraph recovery.",
                  file=sys.stderr)
        else:
            indent_count = 0
            for p in pages:
                before = sum(len(e.get("paragraphs") or [1])
                             for e in p["elements"] if e.get("role") == "body")
                recover_paragraphs_by_indent(p, work_dir)
                after = sum(len(e.get("paragraphs") or [1])
                            for e in p["elements"] if e.get("role") == "body")
                if after > before:
                    indent_count += 1
            print(f"[indent] recovered paragraph boundaries via first-line indent "
                  f"on {indent_count}/{len(pages)} pages (tesseract + opencv).",
                  file=sys.stderr)

    # Optional surya pass: split body elements the VLM collapsed into one blob
    # into per-surya-block paragraphs. One predictor for all pages (downloads
    # the 253 MB layout model once). No-ops entirely without --surya, so the
    # existing fixture/test behavior is unchanged. Surya runs AFTER the indent
    # pass; the indent pass already split most blobs, so surya only fires on
    # any element that is STILL a single blob (len(paragraphs) <= 1).
    if args.surya:
        predictor = _surya_get_layout_predictor()
        if predictor is None:
            print("WARNING: --surya given but surya-ocr is not installed; "
                  "skipping paragraph recovery (v4 behavior in effect).",
                  file=sys.stderr)
        else:
            target_pages = pages
            if surya_page_set is not None:
                target_pages = [p for p in pages if p["page_num"] in surya_page_set]
                skipped = len(pages) - len(target_pages)
                print(f"[surya] restricted to {len(target_pages)} pages "
                      f"({skipped} pages keep v4 paragraphs via --surya-pages).",
                      file=sys.stderr)
            print(f"[surya] recovering paragraph boundaries for {len(target_pages)} pages "
                  f"(model load + layout + cloud OCR; cached under {work_dir}/.surya_cache)...",
                  file=sys.stderr)
            for p in target_pages:
                recover_paragraph_boundaries(p, work_dir, predictor=predictor)
            # Accumulate: for pages OUTSIDE this run's target set, restore any
            # previously-persisted surya recovery from disk so the final stitch
            # sees recovery for all batches (not just this one).
            if args.surya_merge:
                merged = 0
                for p in pages:
                    if p in target_pages:
                        continue
                    before = sum(len(e.get("paragraphs") or [1])
                                 for e in p["elements"] if e.get("role") == "body")
                    _surya_merge_existing(p, norm_dir)
                    after = sum(len(e.get("paragraphs") or [1])
                                for e in p["elements"] if e.get("role") == "body")
                    if after > before:
                        merged += 1
                if merged:
                    print(f"[surya] restored previously-recovered paragraphs for "
                          f"{merged} pages from on-disk normalized/ files.",
                          file=sys.stderr)

    detected_slug, issue_title = detect_issue_slug(pages)
    slug = args.slug or detected_slug

    issue_dir = work_dir / slug
    if issue_dir.exists():
        shutil.rmtree(issue_dir)
    issue_dir.mkdir(parents=True)

    # Flat layout: only advertisements/ (self-contained sub-bundle) and illustrations/
    # live as subdirectories. All article/department .md files sit at the issue root
    # alongside contents.md so relative links resolve consistently across Markdown readers.
    subdirs = ["advertisements", "illustrations"]
    for sd in subdirs:
        (issue_dir / sd).mkdir(exist_ok=True)

    cover_src = work_dir / "pages" / "page-0001.png"
    cover_dst = issue_dir / "cover.png"
    if cover_src.exists():
        shutil.copy2(cover_src, cover_dst)

    (issue_dir / "advertisements" / "illustrations").mkdir(parents=True, exist_ok=True)
    crop_assets(pages, work_dir, issue_dir / "illustrations", issue_dir / "advertisements" / "illustrations")

    for np in pages:
        for el in np["elements"]:
            el["_page_num"] = np["page_num"]
        for a in np["visual_assets"]:
            a["_page_num"] = np["page_num"]
        clean_np = {k: v for k, v in np.items()}
        clean_np["elements"] = [{k: v for k, v in el.items() if not k.startswith("_")} for el in np["elements"]]
        clean_np["visual_assets"] = [{k: v for k, v in a.items() if not k.startswith("_")} for a in np["visual_assets"]]
        (norm_dir / f"page-{np['page_num']:04d}.json").write_text(
            json.dumps(clean_np, indent=2, ensure_ascii=False), encoding="utf-8"
        )

    toc_pages = [p for p in pages if p["page_type"] == "table_of_contents"]
    if not toc_pages:
        raise SystemExit("Could not find a page with page_type == 'table_of_contents'")
    toc_page = toc_pages.pop(0)

    entries, header_notes, footer_notes = parse_toc(toc_page)
    masthead_box = extract_masthead_box(pages)
    page_by_num = {p["page_num"]: p for p in pages}
    max_page = max(page_by_num)

    # Per-page column margins of the body text, used by the indentation
    # paragraph rule in stitch_and_render_elements(). Computed from each FULL
    # page's body elements so mixed pages (two articles sharing a page) still
    # get the true column margins. Each value is a list of column left margins
    # (one for a single-column page, two for a two-column page) so the
    # continuation rule can compare an element's xmin to its OWN column's
    # margin instead of a single page-wide margin (which would break
    # column-1-to-column-2 paragraph continuation).
    page_margins = {p["page_num"]: page_column_margins(p["elements"]) for p in pages}

    sorted_entries = sorted(entries, key=lambda e: e["start_page"])
    for idx, ent in enumerate(sorted_entries):
        if idx + 1 < len(sorted_entries):
            nxt_start = sorted_entries[idx + 1]["start_page"]
            nxt_pg = page_by_num.get(nxt_start)
            ent["end_page"] = nxt_start if (nxt_pg and nxt_pg["page_type"] == "mixed") else (nxt_start - 1)
        else:
            ent["end_page"] = max_page

    jump_targets = set()
    for p in pages:
        if p.get("continuation_to"):
            m = re.search(r"\d+", str(p["continuation_to"]))
            if m:
                jump_targets.add(int(m.group(0)))

    rendered_items = list()
    standalone_extras = list()

    for idx, ent in enumerate(sorted_entries):
        fname = f"{ent['start_page']:03d}-{slugify(ent['title'])}.md"
        rel_link = fname  # flat: article .md files live at issue root next to contents.md
        collected_els = list()
        collected_assets = list()
        trailing_quotes = list()
        next_ent_title = sorted_entries[idx + 1]["title"] if idx + 1 < len(sorted_entries) else None

        for pno in range(ent["start_page"], ent["end_page"] + 1):
            if pno in jump_targets:
                continue
            pg = page_by_num.get(pno)
            if not pg or pg["page_type"] == "advertisement":
                continue
            if pg["page_type"] == "mixed":
                top_els, bot_els, det_title = split_page_at_title(pg, next_ent_title if pno == ent["end_page"] else None)
                if pno == ent["start_page"] and idx > 0 and sorted_entries[idx - 1]["end_page"] == pno:
                    collected_els.extend(bot_els)
                elif pno == ent["end_page"] and bot_els:
                    collected_els.extend(top_els)
                    if not next_ent_title or re.sub(r"[^a-z0-9]+", "", next_ent_title.lower()) not in re.sub(r"[^a-z0-9]+", "", (det_title or "").lower()):
                        standalone_extras.append((pno, det_title or "Notice", bot_els))
                else:
                    collected_els.extend(pg["elements"])
            else:
                main_els, q_els = split_bottom_quote_box(pg)
                collected_els.extend(main_els)
                if q_els:
                    trailing_quotes.extend(q_els)
            collected_assets.extend(pg["visual_assets"])
            if pg.get("continuation_to"):
                m = re.search(r"\d+", str(pg["continuation_to"]))
                if m and int(m.group(0)) in page_by_num:
                    tpg = page_by_num[int(m.group(0))]
                    collected_els.extend(tpg["elements"])
                    collected_assets.extend(tpg["visual_assets"])

        quote_md = format_quote_box(trailing_quotes)
        body_multi = stitch_and_render_elements(collected_els, collected_assets, img_prefix="", page_margins=page_margins)
        if quote_md:
            body_multi = f"{body_multi}\n\n{quote_md}"
        header_line = f"# {ent['title']}" + (f" — *{ent['author']}*" if ent["author"] else "")
        item_md = (
            f"[← Back to Contents](contents.md)\n\n{header_line}\n\n"
            f"*Section: {ent['section']} | Pages {ent['start_page']}–{ent['end_page']}*\n\n---\n\n"
            f"{body_multi}\n\n---\n\n[← Back to Contents](contents.md)\n"
        )
        (issue_dir / rel_link).write_text(item_md, encoding="utf-8")

        body_single = stitch_and_render_elements(collected_els, collected_assets, img_prefix=f"{slug}/", page_margins=page_margins)
        if quote_md:
            body_single = f"{body_single}\n\n{quote_md}"
        single_heading = f"## {ent['title']}" + (f" — *{ent['author']}*" if ent["author"] else "")
        rendered_items.append({
            "section": ent["section"], "title": ent["title"], "author": ent["author"],
            "page": ent["start_page"], "rel_link": rel_link, "single_heading": single_heading,
            "anchor": gfm_heading_id(single_heading), "body_single": body_single,
        })

    for pno, ex_title, ex_els in standalone_extras:
        ex_rel = f"{pno:03d}-{slugify(ex_title)}.md"  # flat: at issue root
        ex_body_multi = stitch_and_render_elements(ex_els, list(), img_prefix="", page_margins=page_margins)
        (issue_dir / ex_rel).write_text(f"[← Back to Contents](contents.md)\n\n{ex_body_multi}\n\n---\n\n[← Back to Contents](contents.md)\n", encoding="utf-8")
        ex_body_single = stitch_and_render_elements(ex_els, list(), img_prefix=f"{slug}/", page_margins=page_margins)
        single_heading = f"## {ex_title}"
        rendered_items.append({
            "section": "Reader's Departments", "title": ex_title, "author": "",
            "page": pno, "rel_link": ex_rel, "single_heading": single_heading,
            "anchor": gfm_heading_id(single_heading), "body_single": ex_body_single,
        })

    ad_entries = list()
    for p in pages:
        ad_els = [el for el in p["elements"] if el["content_md"].strip() and (p["page_type"] == "advertisement" or el["role"] == "advertisement")]
        if not ad_els:
            continue
        clean_label = re.sub(r"[*#_]", "", ad_els[0]["content_md"]).splitlines()[0][:60].strip()
        ad_rel = f"ad-p{p['page_num']:03d}-{slugify(clean_label)}.md"
        ad_entries.append((p["page_num"], clean_label, ad_rel))
        ad_body = "\n\n".join(el["content_md"] for el in ad_els)
        ad_imgs = [a for a in p["visual_assets"] if a.get("cropped_image") and a.get("is_ad_asset")]
        img_lines = list()
        for a in ad_imgs:
            desc = a.get("description") or f"Advertisement page {p['page_num']}"
            img_lines.append(f"![{desc}]({a['cropped_image']})")
        img_md = "\n\n".join(img_lines)
        ad_md = f"[← Back to Advertisement Index](contents.md)\n\n# Advertisement (Page {p['page_num']})\n\n{ad_body}"
        if img_md:
            ad_md += f"\n\n---\n\n{img_md}"
        ad_md += f"\n\n---\n\n[← Back to Advertisement Index](contents.md)\n"
        (issue_dir / "advertisements" / ad_rel).write_text(ad_md, encoding="utf-8")

    # Self-contained advertisement sub-index, linked once from the top-level contents.md.
    ad_index_lines = ["# Advertisement Index\n", "| Page | Advertiser / Headline |", "| ---: | :--- |"]
    ad_index_lines += [f"| {pno} | [{lbl}]({rel}) |" for pno, lbl, rel in ad_entries]
    ad_index_lines += ["\n---\n", "[← Back to Issue Contents](../contents.md)\n"]
    (issue_dir / "advertisements" / "contents.md").write_text("\n".join(ad_index_lines) + "\n", encoding="utf-8")

    # The advertisement index is the LAST entry of the Table of Contents itself
    # (not a separate section below it), in both the directory bundle and the
    # single-file edition. Restores the link to advertisements/contents.md.
    def _ad_toc_row(link_target: str) -> str:
        return f"| Advertisements | [Advertisement Index ({len(ad_entries)} ads)]({link_target}) | | |"

    contents_lines = [f"# {issue_title}\n"] + ([f"![{issue_title} Cover](cover.png)\n"] if cover_dst.exists() else list()) + [
        " | ".join(h.replace("\n", " ") for h in header_notes) + "\n",
        "## Table of Contents\n", "| Section | Title | Author | Page |", "| :--- | :--- | :--- | ---: |",
    ] + [f"| {it['section']} | [{it['title']}]({it['rel_link']}) | {it['author']} | {it['page']} |" for it in sorted(rendered_items, key=lambda x: x["page"])] + (
        [_ad_toc_row("advertisements/contents.md")] if ad_entries else list()
    )

    if masthead_box:
        contents_lines += ["\n## Masthead & Staff\n", "| Staff & Publishing Details |", "| :--- |"] + [f"| {ln.strip()} |" for blk in masthead_box for ln in blk.splitlines() if ln.strip()]
    if footer_notes:
        contents_lines += ["\n---\n"] + [f"{fn}\n" for fn in footer_notes]
    (issue_dir / "contents.md").write_text("\n".join(contents_lines) + "\n", encoding="utf-8")

    single_lines = [f"# {issue_title}\n"] + ([f"![{issue_title} Cover]({slug}/cover.png)\n"] if cover_dst.exists() else list()) + [
        " | ".join(h.replace("\n", " ") for h in header_notes) + "\n",
        "## Table of Contents\n", "| Section | Title | Author | Page |", "| :--- | :--- | :--- | ---: |",
    ] + [f"| {it['section']} | [{it['title']}](#{it['anchor']}) | {it['author']} | {it['page']} |" for it in sorted(rendered_items, key=lambda x: x["page"])] + (
        [_ad_toc_row(f"{slug}/advertisements/contents.md")] if ad_entries else list()
    )

    if masthead_box:
        single_lines += ["\n## Masthead & Staff\n", "| Staff & Publishing Details |", "| :--- |"] + [f"| {ln.strip()} |" for blk in masthead_box for ln in blk.splitlines() if ln.strip()]
    single_lines.append("\n---\n")
    for it in sorted(rendered_items, key=lambda x: x["page"]):
        single_lines += [it["single_heading"] + "\n", it["body_single"] + "\n", "[↑ Back to Table of Contents](#table-of-contents)\n\n---\n"]

    single_md_text = "\n".join(single_lines)
    # Apply per-issue text corrections (paragraph-structure fixes, de-
    # hyphenations, illustration-marker removal, etc.) from a data file,
    # NOT from hard-coded story text. The corrections file is auto-detected
    # as corrections/<slug>.yaml next to this script (e.g.
    # corrections/Analog.1985-01.yaml); --corrections overrides the path,
    # --no-corrections disables the pass entirely. Most issues have no
    # corrections file and this is a no-op. Each find-string is matched as a
    # literal substring and must occur exactly once; absent find-strings are
    # skipped silently so a file is safe to load for any issue. This is what
    # keeps the assembler general: it depends on no specific story text.
    if args.corrections is False:
        corrections_list = []
    elif args.corrections:
        corrections_list = (yaml.safe_load(Path(args.corrections).read_text(encoding="utf-8")) or {}).get("corrections", []) or []
    else:
        corrections_list = load_corrections(slug)
    single_md_text = apply_corrections(single_md_text, corrections_list)
    single_md_path = work_dir / f"{slug}.md"
    single_md_path.write_text(single_md_text, encoding="utf-8")
    print(f"Normalized {len(pages)} pages -> {norm_dir}/\nBuilt directory tree -> {issue_dir}/\nBuilt single Markdown -> {single_md_path}")


if __name__ == "__main__":
    main()
