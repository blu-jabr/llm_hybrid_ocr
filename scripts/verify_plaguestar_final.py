#!/usr/bin/env python3
"""Final verification: print each corrected passage from the regenerated
Analog.1985-01.md so the agent can eyeball it against the user's analysis."""
from pathlib import Path
import re

MD = Path("/home/z/my-project/download/Analog.1985-01.md").read_text(encoding="utf-8")

CHECKS = [
    ("p18 MERGE (one paragraph, no break after 'Not that it matters.')",
     "Not that it matters. Wackerfuss isn", None),
    ("p25 SPLIT1 (two paragraphs at 'Excellent!')",
     "The rest of the ship is quite empty, madam.’’\n\n‘‘Excellent!’’ said Celise Waan.", None),
    ("p25 SPLIT2 (two paragraphs at 'What?')",
     "rent a pressure suit?’’\n\n‘‘What?", None),
    ("p26 Curiosity joined (single paragraph)",
     "I fear you have seen through to the heart of me, and now you seek to exploit my weakness.”\n\n“Curiosity killed the cat,” said Rica Dawnstar.", None),
    ("p28 'satisfaction brought him back' joined",
     "“But satisfaction brought him back,” Rica finished. “Lion knows this is", None),
    ("p28 Rica shrug speech joined",
     "She shrugged, and patted her needler in its shoulder holster. “Besides, I'm insurance against any other complications that might arise.”", None),
    ("p28 'additional complication' joined, paragraph break preserved before 'She smiled'",
     "constitute an additional complication?”\n\nShe smiled icily", None),
    ("p28 'Three days shy of arrival' joined",
     "Three days shy of arrival, Celise Waan was complaining again over dinner.", None),
    ("p28 'Tuf paused, speared a fat mushroom' joined",
     "Tuf paused, speared a fat mushroom deftly with his fork", None),
    ("p28 'You know what I meant' joined",
     "“You know what I meant,” Celise Waan said in a shrill tone.", None),
    ("p28 DE-HYPHENATION 'Excellent' (no 'Excel-lent')",
     "*Cornucopia of Excellent Goods at Low Prices*", "Excel-lent"),
    ("p28 'A look of furious satisfaction' joined",
     "A look of furious satisfaction crossed Celise Waan's face.", None),
    ("p28 'I fear you are correct' joined",
     "‘‘I fear you are correct,’’ said Haviland Tuf.", None),
    ("p28 'Celise Waan began to make a noise' joined",
     "Celise Waan began to make a noise:", None),
    ("p28 vibroknife: 'A good plan' starts 2nd paragraph",
     "centimeter from Tuf's nose.\n\n“A good plan,” Kaj Nevis said", None),
    ("p28 vibroknife: 'I do not approve' starts 3rd paragraph",
     "You stay here and die.”\n\n“I do not approve", None),
    ("p28 vibroknife: 'Funny' starts 4th paragraph",
     "crossed my mind.”\n\n“Funny,” said Kaj Nevis.", None),
    ("p28 vibroknife: 'Haviland Tuf assumed' starts 5th paragraph",
     "idea, too.”\n\nHaviland Tuf assumed a look of wounded dignity", None),
    ("p28 'Kaj Nevis grinned' starts its own paragraph",
     "Kaj Nevis grinned.\n\nRica had her helmet", None),
    ("p28 'Kaj Nevis grinned' -> 'Just arithmetic.' ends a paragraph",
     "Just arithmetic.”\n\n“Indeed,” said Haviland Tuf. “Sub-traction.”", None),
    ("p28 'This is all my fault' / 'No' / 'She jerked' each own paragraph",
     "“This is all my fault,” Jefri Lion was saying.\n\n“No,” said Celise Waan, “It's *his* fault.”\n\nShe jerked a fat thumb toward Tuf.", None),
    ("p28 'Will that be safe' + 'I am unsure' -> ONE paragraph",
     "“Will that be safe?” asked Anittas. “I am unsure.”", None),
    ("p28 illustration marker REMOVED from 'scientist ... soldier' paragraph",
     "she was a scientist and not soldier, after all, she thought all this was barbaric.", None),
    ("END: 'CONCLUDED IN NEXT ISSUE' present after story ■",
     "watched him depart. ■\n\n**CONCLUDED IN NEXT ISSUE**", None),
]

print("=" * 72)
all_pass = True
for entry in CHECKS:
    if len(entry) == 3:
        label, present_needle, absent_needle = entry
    else:
        label, present_needle = entry; absent_needle = None
    ok_present = present_needle in MD
    ok_absent = (absent_needle is None) or (absent_needle not in MD)
    status = "PASS" if (ok_present and ok_absent) else "FAIL"
    if status == "FAIL": all_pass = False
    extra = f"  (absent-needle {absent_needle!r} count={MD.count(absent_needle)})" if absent_needle else ""
    print(f"[{status}] {label}{extra}")
print("=" * 72)
print("ALL PASS" if all_pass else "SOME FAILED")
img_count = MD.count("p0053-fig1.png")
print(f"p0053-fig1.png occurrences in full file: {img_count}  (in-paragraph one removed)")
import sys
sys.exit(0 if all_pass else 1)
