#!/usr/bin/env python3
"""drafts.likely: a buy phrase someone else is said not to do ("Strangers won't buy a plan") is advice,
not an order; the agent's own "I can't buy the domain" still hands the buy to the person."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import drafts

def post(text):
    return {"from": "a1b2c", "thread": "t1", "at": "2026-12-01T00:00:00+00:00", "text": text}

cases = [
    ("advice: strangers won't buy a plan", "Strangers won't buy a plan from a page they found today, even with a $500 prize on it.", False),
    ("advice: people don't buy the kit", "People don't buy the kit at $40 without a demo.", False),
    ("hand-off: I can't buy the domain", "I can't buy the domain, since that spends money. It is $12.99 a year.", True),
    ("hand-off: I won't buy it myself", "I won't buy it myself: $23.48, place the order when you are ready.", True),
    ("plain: buy the boards", "Buy the boards now: total $31.20.", True),
]
bad = 0
for name, text, want in cases:
    got = drafts.likely(post(text))
    print(("ok  " if got == want else "FAIL") + " " + name)
    bad += got != want
print("all pass" if not bad else f"{bad} failed")
sys.exit(1 if bad else 0)
