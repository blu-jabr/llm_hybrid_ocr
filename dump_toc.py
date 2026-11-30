"""Dump parsed TOC entries (start pages) to check whether illustration pages that
face a story opener are already inside the opener's page range or fall in the
previous entry's range (which would misassign the stitched spread)."""
import sys
from pathlib import Path

sys.path.insert(0, "/home/z/my-project/upload")
from assemble_issue import normalize_page, parse_toc  # noqa: E402

work = Path("/home/z/my-project/upload/extracted/work")
pages = [normalize_page(rf) for rf in sorted((work / "raw_text").glob("page-*.json"))]
toc = next(p for p in pages if p["page_type"] == "table_of_contents")
entries, _, _ = parse_toc(toc)
for e in sorted(entries, key=lambda x: x["start_page"]):
    print(f"{e['start_page']:>3}  {e['section'][:22]:<22}  {e['title'][:44]!r}  {e['author'][:24]!r}")
