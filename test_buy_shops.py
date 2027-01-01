#!/usr/bin/env python3
"""Shop before payment: an ask compares the best shops first, and a best
shop that can't take a Link card is named as best, with three ways on, rather than quietly swapped for a Link shop. No Link call happens
until the person picks."""
import datetime as dt, json, os, re, subprocess, sys, tempfile
from pathlib import Path

CORE = Path(__file__).resolve().parent
tmp = Path(tempfile.mkdtemp(prefix="buyshops-")); fake = tmp / "fake"; fake.mkdir(); state = tmp / "h2"; posts = tmp / "posts.txt"
h2stub = tmp / "h2stub"; h2stub.write_text(f"#!/bin/sh\necho \"ARGS $*\" >> {posts}\ncat >> {posts}\necho '--8<--' >> {posts}\necho posted 1126aaaabbbb\n"); h2stub.chmod(0o755)
board = tmp / "board.jsonl"
board.write_text("".join(json.dumps(x) + "\n" for x in (
    {"id": "1126cccc0001", "at": (dt.datetime.now(dt.timezone.utc) + dt.timedelta(seconds=2)).isoformat(), "thread": "t1", "from": "person", "text": "1, the Link one"},
    {"id": "1126cccc0002", "thread": "t1", "from": "someagent", "text": "the person said 1"})))
ENV = {**os.environ, "HIVE_CMD": "hive", "HIVE_LINK_CLI": str(CORE / "testdata" / "fake_link_cli.py"), "HIVE_BUY_MEMINFO": str(CORE / "testdata" / "meminfo"), "HIVE_BUY_HOME": str(state), "HIVE_BIN": str(h2stub),
       "FAKE_LINK_DIR": str(fake), "HIVE_NAME": "tester", "HIVE_BUY_NOWATCH": "1", "HIVE_BUY_BOARD": str(board)}
ENV.pop("HIVE_BUY_NOPOST", None); ENV.pop("H2_BUY_NOPOST", None)
def run(*a, code=0, beside=False):
    if a[0] == "ask" and not beside: over()
    p = subprocess.run([sys.executable, "-I", str(CORE / "buy.py"), *a], env=ENV, capture_output=True, text=True)
    assert p.returncode == code, f"{a}: exit {p.returncode}, want {code}\n{p.stdout}\n{p.stderr}"
    return p.stdout + p.stderr
def over():
    """Every earlier ask is over: beside one that is still going, a second for the same thing is refused (test_buy_renew.py)."""
    f = state / "buys.jsonl"; last = {e["id"]: e.get("status") for l in (f.read_text().splitlines() if f.exists() else ()) if "status" in (e := json.loads(l))}
    ids = [i for i, st in last.items() if st != "canceled"]
    if ids: f.open("a").write("".join(json.dumps({"id": i, "ev": "test", "status": "canceled"}) + "\n" for i in ids))
def creates(): return [a for a in (json.loads(l) for l in (fake / "argv.jsonl").read_text().splitlines()) if a[:2] == ["spend-request", "create"]] \
    if (fake / "argv.jsonl").exists() else []
def last_card():
    body = posts.read_text().split("--8<--")[-2]
    return body, json.loads(body.split("```buy\n", 1)[1].split("\n```", 1)[0])
def shops_file(shops, why="Cheapest all in, in stock, and arrives soonest of the three."):
    f = tmp / f"shops{len(list(tmp.glob('shops*')))}.json"; f.write_text(json.dumps({"why": why, "shops": shops})); return str(f)

# the test cart: the cheapest shop is invoice-only, the next two take Link
CART = [{"name": "Acme Fasteners", "url": "https://acme-fasteners.example/m3-kit", "total": "31.40", "shipping": "6.00", "stock": "2,400 in stock",
         "arrives": "Dec 1", "pays": "invoice", "note": "net-30 invoice to a business account"},
        {"name": "McMaster-Carr", "url": "https://www.mcmaster.com/91290A113", "total": "37.63", "shipping": "8.50", "stock": "in stock", "arrives": "Nov 30", "pays": "link"},
        {"name": "Bolt Depot", "url": "https://www.boltdepot.com/m3", "total": "44.10", "shipping": "9.95", "stock": "in stock", "arrives": "Dec 3", "pays": "link"}]
S = shops_file(CART)
def ask(merchant, url, amount, ship, *more, test=True):
    return ["ask", "--thread", "t1", "--merchant", merchant, "--url", url, "--item", "M3 screw kit for the Heavylift frame",
            "--detail", "200 x M3x8 socket head cap screws, A2 stainless, for the arm clamps.", "--amount", amount, "--shipping", ship, "--tax", "0",
            "--why", "The frame drawing calls for M3x8 A2 screws at every arm clamp and we have none left.", *(["--test"] if test else []), *more]

# 1. the check: the agent asks for the Link shop, but the best (cheapest) shop is invoice-only -> a choose card, no Link call, exit 7
out = run(*ask("McMaster-Carr", "https://www.mcmaster.com/91290A113", "37.63", "8.50", "--shops", S), code=7)
assert creates() == [], "nothing may be asked in Link before the person picks"
body, card = last_card()
assert card["status"] == "choose" and card["merchant"] == "Acme Fasteners" and card["amount"] == 3140, card
assert card["shops"][0]["name"] == "Acme Fasteners" and card["shops"][0]["best"] and card["shops"][0]["pays"] == "invoice"
assert [w["way"] for w in card["ways"]] == ["link", "quote", "self"], card["ways"]
assert "the best shop for M3 screw kit for the Heavylift frame is Acme Fasteners" in body and "invoice only" in body
assert "McMaster-Carr" in card["ways"][0]["text"] and "$6.23 more" in card["ways"][0]["text"], card["ways"][0]
assert "hive-mail-outbound" in card["ways"][1]["text"] and "yourself" in card["ways"][2]["text"]
assert "@person" not in body and "choose" in out and "--chosen" in out
log = [json.loads(l) for l in (state / "buy-shops.jsonl").read_text().splitlines()]
assert log[-1]["best"] == "Acme Fasteners" and log[-1]["next_link"] == "McMaster-Carr" and log[-1]["post"] == "1126aaaabbbb"
assert not (state / "buys.jsonl").exists() or "Acme" not in (state / "buys.jsonl").read_text(), "a choice is not a buy"
# naming the invoice shop itself gives the same card, still no Link call
run(*ask("Acme Fasteners", "https://acme-fasteners.example/m3-kit", "31.40", "6.00", "--shops", S), code=7)
assert creates() == [] and last_card()[1]["status"] == "choose"

# 2. --chosen must be the person's own post; an agent's post saying "the person said 1" is not enough
assert "not a post by the person" in run(*ask("McMaster-Carr", "https://www.mcmaster.com/91290A113", "37.63", "8.50", "--shops", S, "--chosen", "1126cccc0002"), code=1)
assert "not a post by the person" in run(*ask("McMaster-Carr", "https://www.mcmaster.com/91290A113", "37.63", "8.50", "--shops", S, "--chosen", "1126ffffffff"), code=1)
assert creates() == []
# with the person's pick, the Link shop goes ahead and the card keeps the comparison and the pick
out = run(*ask("McMaster-Carr", "https://www.mcmaster.com/91290A113", "37.63", "8.50", "--shops", S, "--chosen", "1126cccc0001"))
assert len(creates()) == 1 and creates()[0][creates()[0].index("--amount") + 1] == "3763"
body, card = last_card()
assert card["status"] == "pending_approval" and card["merchant"] == "McMaster-Carr" and card["chosen"] == "1126cccc0001"
assert [x["name"] for x in card["shops"]] == ["Acme Fasteners", "McMaster-Carr", "Bolt Depot"] and card["shops_why"]
# the pick is for this item only: another item needs its own
assert "one pick, one purchase" in run(*[x if x != "M3 screw kit for the Heavylift frame" else "A drill" for x in
    ask("Bolt Depot", "https://www.boltdepot.com/m3", "44.10", "9.95", "--shops", shops_file([CART[1], CART[2]]), "--chosen", "1126cccc0001")], code=1)
# but the invoice shop itself can never go to Link, chosen or not
assert "can't pay it" in run(*ask("Acme Fasteners", "https://acme-fasteners.example/m3-kit", "31.40", "6.00", "--shops", S, "--chosen", "1126cccc0001"), code=1)

# 3. the best shop takes Link: asking for a worse one is refused, asking for the best goes ahead with no choice step
S2 = shops_file([CART[1], CART[2], CART[0]], why="In stock and arrives first, and takes Link; Acme is cheaper but invoice only.")
assert "the best shop in --shops is McMaster-Carr" in run(*ask("Bolt Depot", "https://www.boltdepot.com/m3", "44.10", "9.95", "--shops", S2), code=1)
n = len(creates()); run(*ask("McMaster-Carr", "https://www.mcmaster.com/91290A113", "37.63", "8.50", "--shops", S2)); assert len(creates()) == n + 1

# 3b. what counts as a pick. Only the person's own words, in this thread, after this item's shop choice, that answer 1 or name this shop.
NOW = dt.datetime.now(dt.timezone.utc); seq = iter(range(0x10, 0xfff)); LOG = state / "buy-shops.jsonl"
def said(text, mins=-1, fresh=True, **kw):
    """A new post by the person, `mins` from now; its id."""
    j = {"id": f"1126dddd{next(seq):04x}", "at": (NOW + dt.timedelta(minutes=mins)).isoformat(), "thread": "t1", "from": "person", "text": text, **kw}
    if fresh:   # what they wrote before is another case's
        keep = [l for l in board.read_text().splitlines() if '"from": "person"' not in l]; board.write_text("".join(l + "\n" for l in keep))
    with board.open("a") as f: f.write(json.dumps(j) + "\n")
    return j["id"]
def choices(*rows):
    """The shop choices posted so far: (post, minutes from now, item, the Link shop of way 1, thread)."""
    LOG.write_text("".join(json.dumps({"at": (NOW + dt.timedelta(minutes=m)).isoformat(), "ev": "choose", "post": p, "agent": "tester", "thread": t, "item": i,
                                       "best": "Acme Fasteners", "pays": "invoice", "next_link": n, "currency": "usd", "shops": SAW}) + "\n" for p, m, i, n, t in rows))
KIT, MC, BD = "M3 screw kit for the Heavylift frame", ("McMaster-Carr", "https://www.mcmaster.com/91290A113", "37.63", "8.50"), ("Bolt Depot", "https://www.boltdepot.com/m3", "44.10", "9.95")
CARD = ("1126aaaa0001", -10, KIT, "McMaster-Carr", "t1")
SAW = [{"name": n, "url": u, "total": round(float(t) * 100)} for n, u, t, _ in (MC, BD)] + [{"name": "Acme Fasteners", "url": "https://acme-fasteners.example/m3-kit", "total": 3140}]
def pick(pid, shop=MC, shops=S, want=None):
    """want None: the ask would go to Link. Else: refused, with these words."""
    out = run(*ask(*shop, "--shops", shops, "--chosen", pid, "--check"), code=1 if want else 0)
    assert (want or "passes every refusal") in out, (want, out)
n = len(creates()); choices(CARD)
for t in ("1", "1.", "#1 please", "Option 1", "1, the Link one", "Link", "pay by Link", "McMaster-Carr", "go with mcmaster-carr please",
          "@tester reply to message 1126aaaa0001: (from Sam, web app) 1", "@tester (web app) 1", "ok 1", "yes, 1", "go with 1", "I'll take 1", "one", "McMaster Carr",
          "Yes please, order from McMaster-Carr. Thanks!", "(edited message 1126dddd0001: this version replaces it. Answer it instead, as if that message and your answer to it were never sent.)\n1",
          "(from Sam, web app) (edited message 1126dddd0001: this version replaces it.)\n1", "(web app, simple mode: this person isn't technical. Plain words) 1", "@tester (from Sam, web app, simple mode: plain words) McMaster-Carr",
          "way one please", "the McMaster-Carr one"): pick(said(t))
pick(said("Bolt Depot"), BD)   # a shop they name, whichever way 1 was
NOPE = "isn't a clear pick"
for t in ("good morning", "yes", "thanks, 1 more thing: order lunch", "10", "1-2 weeks is fine", "1.5 mm ones", "1/2", "2", "3", "linked it", "1 is too dear",
          "1. fix the page\n2. send the mail", "1?", "not 1", "no 1", "don’t use McMaster-Carr", "McMaster-Carr if it ships today", "why McMaster-Carr?", "no, wait",
          "I hate McMaster-Carr", "McMaster-Carr is too expensive", "option 3, McMaster-Carr is a rip-off", "Link is broken", "1: too pricey, 3 it is", "1, actually 3", "1 👎",
          "~~1~~", "(no, the web app is broken) 1", "(web app, no don't) 1", "buy one", "buy now one", "-1", "\u22121", "ok -1", "get 1", "order one please", "I want one", "take one", "just the one", "McMaster-Carr or Bolt Depot", "", "?", "please order"): pick(said(t), want=NOPE)
pick(said("Bolt Depot"), want="names another shop, not McMaster-Carr"); pick(said("1, Bolt Depot"), BD, want="way 1 on that card was McMaster-Carr")
pick(said("1"), BD, want="way 1 on that card was McMaster-Carr")
pick(said("1", thread="t2"), want="is in thread t2"); pick(said("1", mins=-20), want="a newer shop choice")
pick(said("McMaster-Carr", mins=-20), want="a newer shop choice"); pick(said("Bolt Depot", mins=-60 * 24 * 8), BD, S2, want="7 days old")
pick(said("1", via="limited"), want="not a post by the person"); pick(said("1", relay_of="1126cccc0001"), want="not a post by the person")
pick(said("1", reply_to="1126aaaa0009"), want="answers 1126aaaa0009"); pick(said("1", reply_to="1126aaaa0001"))
# a post root's log marks drafted is never their own word; a core with no such check has no such marks, and one that fails is a refusal
signed = tmp / "signed.py"; dlog = tmp / "drafted.json"
signed.write_text(f"import json\ndef drafted(p): return p['id'] in json.load(open({str(dlog)!r}))\n")
def marked(*ids): dlog.write_text(json.dumps(ids))
for t in ("1", "McMaster-Carr"): p = said(t); marked(p); pick(p, want="was drafted for them"); marked("1126dddd0000"); pick(p)
p = said("1"); q = said("1", fresh=False); marked(q); pick(p, want="wrote again in this thread"); pick(q, want="was drafted for them")   # a drafted post after a pick still stops it
dlog.write_text("{"); pick(said("1"), want="can't be checked whether that post was drafted")
signed.write_text("def wordlog(): return {}\n"); pick(said("1")); signed.unlink(); pick(said("1"))
# it stands only while it is the last thing they said there, an edit included
for t, kw in (("no, don't buy it", {}), ("3, pay it myself", {"edit_of": True}), ("", {"edit_of": True}), ("what does shipping cost?", {"via": "limited"})):
    p = said("1"); kw = {k: p if v is True else v for k, v in kw.items()}; said(t, fresh=False, **kw); pick(p, want="wrote again in this thread")
p = said("1"); said("lunch at noon", fresh=False, thread="t2"); pick(p)   # another thread is another talk
with board.open("a") as f: f.write(json.dumps([p]) + "\n" + json.dumps(p) + "\n")
pick(p)   # a line that is no post stops nothing
board.write_text(json.dumps([p]) + "\n" + board.read_text()); pick(p)
# they picked what the card showed: not a higher total, not another page, not a shop it left out
def shop3(**kw): return shops_file([CART[0], {**CART[1], **kw}, *CART[2:]])
for tot, url, nm in (("137.63", MC[1], MC[0]), (MC[2], "https://www.mcmaster.com/other", MC[0])):
    pick(said("1"), (nm, url, tot, "8.50"), shop3(total=tot, url=url), want="costs more now, or is another page")
pick(said("1"), (MC[0], MC[1], "36.63", "8.50"), shop3(total="36.63"))   # less is fine
pick(said("Nut House"), ("Nut House", MC[1], MC[2], "8.50"), shop3(name="Nut House"), want="was not on the shop choice")
# Amazon Business is not Amazon
AZ = shops_file([CART[0], {**CART[1], "name": "Amazon"}, {**CART[2], "name": "Amazon Business"}]); SAW += [{**SAW[0], "name": "Amazon"}, {**SAW[1], "name": "Amazon Business"}]; choices(CARD)
pick(said("Amazon Business"), ("Amazon Business", *BD[1:]), AZ); pick(said("Amazon"), ("Amazon", *MC[1:]), AZ); pick(said("Amazon Business"), ("Amazon", *MC[1:]), AZ, want="names another shop")
# two choices in one thread: a bare 1 is for the later one, unless it is a reply to this one or names the shop
choices(CARD, ("1126aaaa0002", -5, "A drill", "Drill Shop", "t1"))
pick(said("1"), want="another shop choice (1126aaaa0002)"); pick(said("1", reply_to="1126aaaa0001")); pick(said("McMaster-Carr"))
pick(said("McMaster-Carr", reply_to="1126aaaa0002"), want="the shop choice for something else")
p = said("1", reply_to="1126aaaa0001"); said("1", fresh=False, reply_to="1126aaaa0002"); pick(p)   # one answer each
p = said("1", reply_to="1126aaaa0001"); said("Drill", fresh=False, reply_to="1126aaaa0002"); pick(p, want="wrote again")
p = said("1", reply_to="1126aaaa0001"); said("no, cancel both", fresh=False, reply_to="1126aaaa0002"); pick(p, want="wrote again")   # more than a pick: it may be about this one
choices(CARD, ("1126aaaa0003", -5, KIT, "Bolt Depot", "t1")); pick(said("1", mins=-7), want="a newer shop choice")
choices(("1126aaaa0004", -10, KIT, "McMaster-Carr", "t2")); pick(said("1"), want="no shop choice for this item was posted")
LOG.unlink(); pick(said("1"), want="no shop choice for this item was posted")
# the best shop takes Link: another one goes ahead only when they name it
pick(said("good morning"), BD, S2, want="isn't a clear pick of Bolt Depot"); pick(said("1"), BD, S2, want="doesn't name Bolt Depot"); pick(said("Take Bolt Depot"), BD, S2)
# a damaged line in the log or on the board is a refusal in words, never a crash
def damaged(**kw): choices(CARD); r = json.loads(LOG.read_text()); r.update(kw); LOG.write_text(json.dumps(r) + "\n")
for kw in ({"shops": 7}, {"shops": [7, {**SAW[0], "total": "abc"}]}, {"shops": None}): damaged(**kw); pick(said("1"), want="was not on the shop choice")
choices(CARD); pick(said("1", reply_to=["1126aaaa0001"]), want="not the shop choice"); damaged(next_link=7); pick(said("1"), want="way 1 on that card was 7"); choices(CARD)
assert len(creates()) == n, "a check asks Link for nothing"

# 4. no Link shop compared at all: way 1 says so
S3 = shops_file([CART[0], {**CART[1], "name": "Quote Fab", "pays": "quote"}])
run(*ask("Acme Fasteners", "https://acme-fasteners.example/m3-kit", "31.40", "6.00", "--shops", S3), code=7)
assert "none of the shops compared takes a Link card" in last_card()[1]["ways"][0]["text"]

# 5. refusals: a real ask without --shops, one shop, a merchant not compared, a total that disagrees, a bad pays, another currency
n = len(creates())
assert "--shops FILE" in run(*ask("McMaster-Carr", "https://www.mcmaster.com/91290A113", "37.63", "8.50", test=False), code=1)
assert "one shop is no comparison" in run(*ask("McMaster-Carr", "https://www.mcmaster.com/91290A113", "37.63", "8.50", "--shops", shops_file([CART[1]])), code=1)
assert "not one of the shops" in run(*ask("Digi-Key", "https://www.digikey.com/x", "37.63", "8.50", "--shops", S), code=1)
assert "one quote, one total" in run(*ask("McMaster-Carr", "https://www.mcmaster.com/91290A113", "39.00", "8.50", "--shops", S), code=1)
assert "\"pays\" must be one of" in run(*ask("McMaster-Carr", "https://www.mcmaster.com/91290A113", "37.63", "8.50", "--shops", shops_file([{**CART[0], "pays": "cash"}, CART[1]])), code=1)
assert "quoted in CAD" in run(*ask("McMaster-Carr", "https://www.mcmaster.com/91290A113", "37.63", "8.50", "--shops", shops_file([{**CART[0], "currency": "cad"}, CART[1]])), code=1)
assert "--shops: \"why\"" in run(*ask("McMaster-Carr", "https://www.mcmaster.com/91290A113", "37.63", "8.50", "--shops", shops_file(CART, why="cheap")), code=1)
assert len(creates()) == n, "a refused ask must not reach Link"
# a test ask may still leave --shops out (the older tests do)
run(*ask("McMaster-Carr", "https://www.mcmaster.com/91290A113", "37.63", "8.50")); assert len(creates()) == n + 1

# 6. stale quotes (buy rung "Stale-quote guard"): a real ask needs a "quoted" day on every shop, at most 7 days old, checked before Link
import datetime as dt
day = lambda n: (dt.datetime.now(dt.timezone.utc).date() - dt.timedelta(days=n)).isoformat()
FRESH = [{**x, "quoted": day(2)} for x in CART[1:]]
n = len(creates())
out = run(*ask("McMaster-Carr", "https://www.mcmaster.com/91290A113", "37.63", "8.50", "--shops", shops_file([FRESH[0], {**FRESH[1], "quoted": day(8)}]), test=False), code=1)
assert "Bolt Depot was quoted" in out and "8 days ago" in out and "re-quote" in out and "hive buy record --dry" in out and "hive buy requote" in out, out
assert "needs \"quoted\"" in run(*ask("McMaster-Carr", "https://www.mcmaster.com/91290A113", "37.63", "8.50", "--shops", shops_file(CART[1:]), test=False), code=1)
assert "is not a date" in run(*ask("McMaster-Carr", "https://www.mcmaster.com/91290A113", "37.63", "8.50", "--shops", shops_file([FRESH[0], {**FRESH[1], "quoted": "last week"}]), test=False), code=1)
assert "in the future" in run(*ask("McMaster-Carr", "https://www.mcmaster.com/91290A113", "37.63", "8.50", "--shops", shops_file([FRESH[0], {**FRESH[1], "quoted": day(-5)}]), test=False), code=1)
assert len(creates()) == n, "a stale or undated quote must not reach Link"
# fresh quotes (7 days is still fresh) go ahead, and the card keeps each shop's quoted day
run(*ask("McMaster-Carr", "https://www.mcmaster.com/91290A113", "37.63", "8.50", "--shops", shops_file([FRESH[0], {**FRESH[1], "quoted": day(7)}]), test=False))
assert len(creates()) == n + 1
card = last_card()[1]
assert [x["quoted"] for x in card["shops"]] == [day(2), day(7)] and not card.get("test"), card
# a test ask may leave "quoted" out (older carts), but a stale one is not refused there: a test buys nothing
run(*ask("McMaster-Carr", "https://www.mcmaster.com/91290A113", "37.63", "8.50", "--shops", shops_file([FRESH[0], {**FRESH[1], "quoted": day(30)}])))
assert len(creates()) == n + 2

# 6b. walked steps (buy rung "Walked-steps guard"): a real ask on a shop with a "steps" file needs requote's "walked" stamp for that
# file as it is now, at the shop's total and quoted day; else it is refused before Link, whatever the quote's age. Section 7 checks
# that requote writes the stamp.
import hashlib
wsteps = tmp / "walk-dry.json"; wsteps.write_text(json.dumps([{"goto": "https://www.mcmaster.com/cart"}, {"place": "#place"}]))
wsha = lambda: hashlib.sha256(wsteps.read_bytes()).hexdigest()[:16]
KEPT = {"v": 2, "salt": "a" * 24, "frames": [["b" * 20]], "days": [[[]]], "at": ["#place"], "nth": 0}   # the cart that walk read at the order button
def wshop(**k): return {**FRESH[0], "steps": wsteps.name, "walked": {"steps": wsha(), "total": "37.63", "date": day(2), "cart": KEPT}, **k}
def wask(first): return run(*ask("McMaster-Carr", "https://www.mcmaster.com/91290A113", "37.63", "8.50", "--shops", shops_file([first, FRESH[1]]), test=False), code=1)
n = len(creates())
assert "has a steps file that hive buy requote has never walked" in wask({**FRESH[0], "steps": wsteps.name})
assert "hive buy requote" in wask({**FRESH[0], "steps": wsteps.name}) and "then ask" in wask({**FRESH[0], "steps": wsteps.name})
assert "steps file" in wask(wshop(steps="gone-dry.json")) and "is missing" in wask(wshop(steps="gone-dry.json"))
assert "total 37.63 is not the 35.10 its walk read" in wask(wshop(walked={"steps": wsha(), "total": "35.10", "date": day(2)}))
assert f"says quoted {day(2)} but its walk was on {day(3)}" in wask(wshop(walked={"steps": wsha(), "total": "37.63", "date": day(3)}))
good = wshop(); wsteps.write_text(wsteps.read_text() + "\n")   # one byte added after the walk
assert f"steps file changed after its walk on {day(2)}" in wask(good)
# a stamp from before walks kept the cart, or a damaged cart: walked again first
o = wask(wshop(walked={"steps": wsha(), "total": "37.63", "date": day(2)})); assert f"walk on {day(2)} kept no cart to hold the checkout to" in o and "hive buy requote" in o, o
assert "kept cart is damaged" in wask(wshop(walked={**wshop()["walked"], "cart": {"v": 2}}))
assert "before a cart kept its delivery days" in wask(wshop(walked={**wshop()["walked"], "cart": {**KEPT, "v": 1}}))
assert len(creates()) == n, "an unwalked, edited or retyped steps quote must not reach Link"
# walked as it is now: it goes ahead; a test ask is not checked (a test buys nothing); a shop with no "steps" is quoted by hand, unchecked
run(*ask("McMaster-Carr", "https://www.mcmaster.com/91290A113", "37.63", "8.50", "--shops", shops_file([wshop(), FRESH[1]]), test=False))
run(*ask("McMaster-Carr", "https://www.mcmaster.com/91290A113", "37.63", "8.50", "--shops", shops_file([{**FRESH[0], "steps": wsteps.name}, FRESH[1]])))
assert len(creates()) == n + 2
# the cart goes with the buy, for the checkout to be held to, and nothing printed or posted shows it. A page that listed nothing: a note, and the ask goes on
def carts(): return [x["walk_cart"] for x in map(json.loads, (state / "buys.jsonl").read_text().splitlines()) if x.get("walk_cart")]
assert carts() and carts()[-1] == KEPT and "b" * 20 not in posts.read_text() and "walk_cart" not in run("list", "--json"), carts()
o = run(*ask("McMaster-Carr", "https://www.mcmaster.com/91290A113", "37.63", "8.50", "--shops", shops_file([wshop(walked={**wshop()["walked"], "cart": None}), FRESH[1]]), "--check", test=False))
assert "note: McMaster-Carr's page listed nothing its walk could keep" in o, o
# only the shop asked for is checked: the next shop's unwalked steps don't stop the ask
run(*ask("McMaster-Carr", "https://www.mcmaster.com/91290A113", "37.63", "8.50", "--shops", shops_file([wshop(), {**FRESH[1], "steps": "gone-dry.json"}]), test=False))
assert len(creates()) == n + 3

# 6c. ask --check (buy rung "Ask preflight"): every refusal a real ask makes, then a stop before Link. Nothing is asked in Link,
# posted, or written to the ledger or the shop log, whether it passes, refuses or would hand the person the shop choice.
over(); n, ledger, nposts = len(creates()), (state / "buys.jsonl").read_text(), posts.read_text()
shoplog = (state / "buy-shops.jsonl").read_text()
def chk(first, *more, code=1, amount="37.63"):
    return run(*ask("McMaster-Carr", "https://www.mcmaster.com/91290A113", amount, "8.50", "--shops", shops_file([first, FRESH[1]]), "--check", *more, test=False), code=code)
out = chk(wshop(), code=0)
assert "check: passes every refusal a real ask makes; it would ask Link for $37.63 at McMaster-Carr" in out and "$29.13 goods, $8.50 shipping, $0.00 tax" in out, out
assert "Nothing was asked, posted or recorded" in out
assert "has a steps file that hive buy requote has never walked" in chk({**FRESH[0], "steps": wsteps.name})
assert "Bolt Depot was quoted" in run(*ask("McMaster-Carr", "https://www.mcmaster.com/91290A113", "37.63", "8.50", "--check",
                                          "--shops", shops_file([wshop(), {**FRESH[1], "quoted": day(8)}]), test=False), code=1)
assert "but --amount is $37.64" in chk(wshop(), amount="37.64")
out = chk(wshop(), amount="250"); assert "over the hive's cap of $200.00" in out and "raise max" in out and "split" not in out, out
for conf in (None, '{"max": 1000, "month_max": 2000}'):   # over Link's own limit a raise can't help, so nobody is told to ask for one
    if conf: assert not (state / "buy.json").exists(); (state / "buy.json").write_text(conf)
    out = chk(wshop(), amount="500.01"); assert "$500.01 is over the $500.00 Link lets an agent pay at once: raising max won't help, and don't split it" in out and "hive order new" in out and "hive's cap" not in out, out
out = chk(wshop(), amount="500"); assert "Link lets" not in out and "hive's cap" not in out and "but --amount is $500.00" in out, out
(state / "buy.json").unlink()
assert "--shops FILE: a real ask names" in run(*ask("McMaster-Carr", "https://www.mcmaster.com/91290A113", "37.63", "8.50", "--check", test=False), code=1)
# the best shop can't take Link: --check says the choice would be posted, and posts nothing
out = run(*ask("McMaster-Carr", "https://www.mcmaster.com/91290A113", "37.63", "8.50", "--shops", S, "--check"), code=7)
assert "check: the best shop, Acme Fasteners" in out and "ask Link for nothing (exit 7)" in out, out
# a test ask can be checked too
assert "a test ask makes; it would ask Link for $37.63" in run(*ask("McMaster-Carr", "https://www.mcmaster.com/91290A113", "37.63", "8.50", "--shops", shops_file(FRESH), "--check"))
assert len(creates()) == n and (state / "buys.jsonl").read_text() == ledger and posts.read_text() == nposts, "--check must not reach Link or post"
assert (state / "buy-shops.jsonl").read_text() == shoplog, "--check writes no shop choice"

# 6d. the shop's own rules (buy-rules.json): a real ask is refused at a shop saved as NO, and passes at a TRY. No answer, an old one or a file
# that can't be read passes with a line that says to read them.
rules, UNREAD = state / "buy-rules.json", "nobody has read McMaster-Carr's own rules"
def ruled(verdict, host="mcmaster.com", at=None, why="robots.txt bars its checkout (Disallow: /cart)"): rules.write_text(json.dumps({host: {"verdict": verdict, "why": why, "at": at or day(1)}}))
assert UNREAD in chk(wshop(), code=0)
ruled("TRY"); out = chk(wshop(), code=0); assert "check: passes every refusal" in out and UNREAD not in out, out
ruled("NO"); out = chk(wshop())
assert f"no agent buys at McMaster-Carr: robots.txt bars its checkout (Disallow: /cart), read {day(1)}. The person pays there" in out and "check: passes" not in out, out
real = ask("McMaster-Carr", "https://www.mcmaster.com/91290A113", "37.63", "8.50", "--shops", shops_file([wshop(), FRESH[1]]), test=False)
assert "no agent buys at McMaster-Carr" in run(*real, code=1), "the ask itself, not only its --check"
assert len(creates()) == n and (state / "buys.jsonl").read_text() == ledger and posts.read_text() == nposts, "a refused shop reaches neither Link nor the board"
assert "no agent buys at McMaster-Carr" in run(*ask("McMaster-Carr", "https://mcmaster-parts.example/91290A113", "37.63", "8.50", "--shops", shops_file([wshop(), FRESH[1]]), "--check", test=False), code=1), "the shop's page in --shops counts too"
ruled("NO", at=day(28)); assert "no agent buys at" in chk(wshop())   # a day off the 30 either way: day() counts in UTC, the reader in local time
ruled("NO", at=day(31)); assert UNREAD in chk(wshop(), code=0)
ruled("NO", host="notmcmaster.com"); assert UNREAD in chk(wshop(), code=0)
ruled("NO", why="two\nlines " + "x" * 300); out = chk(wshop()); assert "McMaster-Carr: two lines xxx" in out and "x" * 201 not in out, out
for junk in ("not json", "[]", '{"mcmaster.com": "NO"}', '{"mcmaster.com": {"verdict": "NO"}}'): rules.write_text(junk); assert UNREAD in chk(wshop(), code=0), junk
# the best shop is the barred one and another is asked for: it says to put that one first, never to ask at the barred one
ruled("NO", host="boltdepot.com"); out = run(*ask("McMaster-Carr", "https://www.mcmaster.com/91290A113", "37.63", "8.50", "--check",
    "--shops", shops_file([{**FRESH[1], "total": "30.00"}, wshop()]), test=False), code=1)
assert "no agent buys at Bolt Depot, the best shop in --shops" in out and "Put McMaster-Carr first" in out, out
# a test ask spends nothing: not held to it
ruled("NO"); run(*ask("McMaster-Carr", "https://www.mcmaster.com/91290A113", "37.63", "8.50", "--shops", shops_file(FRESH), "--check"))
assert len(creates()) == n and (state / "buys.jsonl").read_text() == ledger and posts.read_text() == nposts, "a refused shop reaches neither Link nor the board"
# the best shop can't take Link: the choice never offers the barred shop as the one to pay by Link
run(*ask("McMaster-Carr", "https://www.mcmaster.com/91290A113", "37.63", "8.50", "--shops", shops_file([{**x, "quoted": day(2)} for x in CART]), test=False), code=7)
assert "Bolt Depot" in last_card()[1]["ways"][0]["text"] and "McMaster" not in last_card()[1]["ways"][0]["text"], last_card()[1]["ways"]
# an address a browser opens as mcmaster.com and this would read as another shop: refused, as --url and in --shops, with a NO saved or not
was = (len(creates()), (state / "buys.jsonl").read_text(), posts.read_text())
for odd in ("www.mcmaster.com.", "www.mcmaster.com..", "www.mcmaster.com\\", "www.mcmaster.com\\.evil.example", "www.mcmaster%2ecom", "www.mcmaster\u3002com", "evil.example\\@www.mcmaster.com", "me@www.mcmaster.com", ".mcmaster.com"):
    u = f"https://{odd}/91290A113"
    for t in (False, True):
        assert "--url must be the merchant's https:// page" in run(*ask("McMaster-Carr", u, "37.63", "8.50", "--shops", shops_file([wshop(), FRESH[1]]), "--check", test=t), code=1), odd
        assert "McMaster-Carr's url must be its https:// page" in run(*ask("McMaster-Carr", "https://www.mcmaster.com/91290A113", "37.63", "8.50", "--shops", shops_file([{**wshop(), "url": u}, FRESH[1]]), "--check", test=t), code=1), odd
assert "--url must be" in run(*ask("McMaster-Carr", "https://www.mcmaster.com/a\\b", "37.63", "8.50", "--shops", shops_file([wshop(), FRESH[1]]), "--check"), code=1)
ruled("TRY")   # an ordinary address with a port, a query or capitals still passes
for u in ("https://www.mcmaster.com", "https://WWW.McMaster.com/91290A113?a=1&b=x.y#z", "https://www.mcmaster.com:443/91290A113", "https://www.mcmaster.com?p=1"):
    assert "check: passes every refusal" in run(*ask("McMaster-Carr", u, "37.63", "8.50", "--shops", shops_file([{**wshop(), "url": u}, FRESH[1]]), "--check", test=False)), u
assert was == (len(creates()), (state / "buys.jsonl").read_text(), posts.read_text()), "none of these reaches Link or the board"
rules.unlink()

# 6c2. (h2-buy rung "A charge that moves after the order") a shop that takes the money when the parcel ships can't be paid with a Link card, whatever
# its "pays" says: the card is for one fixed total and lapses hours after the ask. As the best shop it gets the shop choice, picked it is refused
LATE = {**FRESH[0], "charges": "at shipping"}; TAKES = "takes the money, or works out the final total, when the order ships"; WHY = f"McMaster-Carr {TAKES}"
def late(shops, *more, code=1, merchant="McMaster-Carr", test=False, beside=False):
    x = next(x for x in shops if x["name"] == merchant)
    return run(*ask(merchant, x["url"], x["total"], x["shipping"], "--shops", shops_file(shops), *more, test=test), code=code, beside=beside)
n, nposts = len(creates()), posts.read_text()
for test in (False, True):
    out = late([LATE, FRESH[1]], "--check", code=7, test=test); assert f"check: the best shop, McMaster-Carr, {TAKES}" in out, out
for more in ((), ("--check",)): assert f"{WHY}" in late([FRESH[1], LATE], *more) and "so a Link card can't pay it" in late([FRESH[1], LATE], *more)
for bad in ("later", "at Shipping time", ["at order"], True, 0): assert "\"charges\" must be one of at order, at shipping" in late([{**FRESH[0], "charges": bad}, FRESH[1]])
assert len(creates()) == n and posts.read_text() == nposts, "a refused or checked ask must not reach Link or post"
out = late([{**LATE, "charges": "At  Shipping"}, FRESH[1]], code=7); body, card = last_card()
assert len(creates()) == n and card["status"] == "choose" and card["merchant"] == "McMaster-Carr" and f"it can't take a Link card ({TAKES}" in body, body
assert card["shops"][0]["pays"] == "no-one-time-card" and card["shops"][0]["charges"] == "at shipping" and "Pay by Link at Bolt Depot" in card["ways"][0]["text"], card
# a next shop that charges at shipping is not offered as the Link one
late([{**CART[0], "quoted": day(1)}, LATE, FRESH[1]], code=7); assert "Pay by Link at Bolt Depot" in last_card()[1]["ways"][0]["text"], last_card()[1]
# a shop that sends an invoice keeps that reason, whenever it takes the money
assert "the best shop, Acme Fasteners, invoice only:" in late([{**CART[0], "quoted": day(1), "charges": "at shipping"}, FRESH[1]], "--check", code=7, merchant="Acme Fasteners")
# "at order" goes ahead with no note; with no "charges" the ask goes ahead and says to look it up; a test ask says nothing
assert "takes the money" not in late([{**FRESH[0], "charges": "at order"}, FRESH[1]], code=0) and last_card()[1]["shops"][0]["charges"] == "at order"
assert "note: --shops doesn't say when McMaster-Carr takes the money" in late(FRESH, "--check", code=0) and "takes the money" not in late(FRESH, code=0, test=True)
assert len(creates()) == n + 2
for k in ("charge", "Charges", "charged "): assert "the key is \"charges\"" in late([{**FRESH[0], k: "at shipping"}, FRESH[1]])
# the mark comes after a first ask: that request is not asked again, by ask's own advice, by renew, or by the card's button (which runs renew).
# --check says the same and writes nothing down; the choice goes out once the old request is ended
def asked(o): return re.search(r"(lsrq_\w+)\s+pending_approval", o)[1]
def ran_out(bid, **kw): (state / "buys.jsonl").open("a").write(json.dumps({"id": bid, "ev": "test", "approve_by": "2026-01-01T00:00:00+00:00", **kw}) + "\n")
def marked(bid): return next((True for l in (state / "buys.jsonl").read_text().splitlines() if (e := json.loads(l)).get("id") == bid and e.get("late")), None)
old = asked(late(FRESH, code=0)); ran_out(old); n = len(creates()); led = (state / "buys.jsonl").read_text()
assert f"buy renew {old}" in late(FRESH, "--check", beside=True), "with no mark a lapsed prompt can be asked again"
for more in (("--check",), ()):
    out = late([LATE, FRESH[1]], *more, beside=True); assert WHY in out and f"buy cancel {old}" in out and "renew" not in out, out
    if more: assert (state / "buys.jsonl").read_text() == led, "--check wrote to the ledger"
assert marked(old) is True and WHY in run("renew", old, code=1) and len(creates()) == n
run("cancel", old); late([LATE, FRESH[1]], code=7, beside=True); assert len(creates()) == n
# one the ledger already calls expired holds nothing up, so the choice goes out, and its card's button is refused too. Known by its address
# when the shop's name is written another way; another thing at the same shop is left alone
old = asked(late(FRESH, code=0)); ran_out(old, status="expired"); other = asked(run(*[("Other kit" if x.startswith("M3 screw kit") else x) for x in ask("McMaster-Carr", FRESH[0]["url"], "37.63", "8.50", "--shops", shops_file(FRESH), test=False)], beside=True))
n = len(creates()); late([{**LATE, "name": "McMaster"}, FRESH[1]], code=7, merchant="McMaster", beside=True)
assert marked(old) is True and WHY in run("renew", old, code=1) and marked(other) is None and len(creates()) == n
run("cancel", other)
# two sellers at one web address: the one the file says charges at order is not marked, and can be asked again
S1 = {**FRESH[0], "name": "Seller One", "url": "https://www.ebay.ca/itm/1", "charges": "at order"}; S2 = {**FRESH[1], "name": "Seller Two", "url": "https://www.ebay.ca/itm/2", "charges": "at shipping"}
old = asked(late([S1, S2], code=0, merchant="Seller One")); ran_out(old); out = late([S1, S2], merchant="Seller One", beside=True)
assert f"buy renew {old}" in out and TAKES not in out and marked(old) is None, out
new = asked(run("renew", old)); assert marked(new) is None; run("cancel", new)
# with a name the file doesn't have, an address that two sellers share says nothing unless both are marked
old = asked(late([{**S1, "name": "Seller 1"}, S2], code=0, merchant="Seller 1")); ran_out(old, status="expired")
late([S2, S1], "--check", code=7, merchant="Seller Two", beside=True); late([S2, S1], code=7, merchant="Seller Two", beside=True); assert marked(old) is None
late([{**S1, "charges": "at shipping"}, S2], code=7, merchant="Seller One", beside=True); assert marked(old) is True
# another agent marks it: the first agent's request is not asked again, lapsed or with its prompt still open. A bought one gets no mark, nor a second mark
def by(name, *a, **kw):
    ENV["HIVE_NAME"] = name
    try: return late(*a, **kw)
    finally: ENV["HIVE_NAME"] = "tester"
done = asked(late(FRESH, code=0)); ran_out(done, status="done"); was = asked(late(FRESH, code=0, beside=True)); ran_out(was, status="expired")
n = len(creates()); by("other", [LATE, FRESH[1]], code=7, beside=True)
assert marked(was) is True and marked(done) is None and WHY in run("renew", was, code=1) and len(creates()) == n
led = [json.loads(l) for l in (state / "buys.jsonl").read_text().splitlines()]; by("other", [LATE, FRESH[1]], code=7, beside=True)
assert not [e for e in (json.loads(l) for l in (state / "buys.jsonl").read_text().splitlines()[len(led):]) if e.get("late")], "marked twice"
# one whose order button was pressed gets no mark (it would move the "updated" its reminder counts from); an approved one does
for st, want in (("ordered, not confirmed", None), ("check the order", None), ("approved", True)):
    o = asked(late(FRESH, code=0)); ran_out(o, status=st, checkout_exit=0, told=True); by("other", [LATE, FRESH[1]], code=7, beside=True)
    assert marked(o) is want, (st, marked(o)); ran_out(o, status="canceled", was_approved=False)   # the next parts ask for this same thing again
old = asked(late(FRESH, code=0)); n = len(creates()); by("other", [LATE, FRESH[1]], code=7, beside=True); out = run("renew", old, code=1)
assert marked(old) is True and WHY in out and f"buy cancel {old}" in out and "approve it there" not in out and len(creates()) == n, out
run("cancel", old)

# stock_line is pure (no recorder), so it sits before section 7's skip: the words as written, one inside a longer one goes, counted
# words lead, only whole words fit (Universal-Solder's checkout, 2026-12-02, read four words for one backorder and the cap cut the
# last mid-word)
sys.path.insert(0, str(CORE)); import buy as _buy
assert _buy.stock_line(["backorder", "available on backorder", "backordered", "1 item on backorder"]) == \
    "1 item on backorder; available on backorder; backordered"
assert _buy.stock_line(["sold out", "only 3 left in stock"]) == "only 3 left in stock; sold out" and _buy.stock_line([]) == "in stock"
assert len(_buy.stock_line([f"word number {i} on backorder" for i in range(9)])) <= 66

# 6d. (h2-buy rung "Right delivery place on the ask") with delivery details saved, the ask says which city the parcel goes to, in the post
# and in Link, and nothing else of theirs. A real ask whose shops were quoted for another province, or don't say, is refused
VAN = {"email": "robin.madeup@example.com", "phone": "+1 604 555 0147", "name": "Robin Q Madeup",
       "address": {"line1": "4821 Quince Hollow Lane", "line2": "Unit 312", "city": "Vancouver", "state": "BC", "postal_code": "V5K 0A1", "country": "CA"}}
savedf = state / "buy-contact.json"
def save(**ad): savedf.unlink(missing_ok=True); savedf.write_text(json.dumps({**VAN, "address": {**VAN["address"], **ad}})); savedf.chmod(0o600)
def there(v, *more, real=True, code=0, second=None):
    """The McMaster ask with both shops quoted for v (None: no "area" at all)."""
    at = lambda x, v: {**x, **({"area": v} if v else {})}
    return run(*ask("McMaster-Carr", "https://www.mcmaster.com/91290A113", "37.63", "8.50", "--shops", shops_file([at(FRESH[0], v), at(FRESH[1], second or v)]), *more, test=not real), code=code)
def bid_of(o): return re.search(r"(lsrq_\w+)\s+pending_approval", o)[1]
def private(t): assert not [w for w in ("Quince", "4821", "Unit 312", "Robin", "Madeup", "madeup", "555", "0147", "V5K") if w in t], t
save(); n, nposts = len(creates()), posts.read_text()
for v, second, why in ((None, None, "McMaster-Carr doesn't say which province"), ("ON, Canada", None, "McMaster-Carr was quoted for ON, Canada"),
                       ("BC, Canada", "NY, USA", "Bolt Depot was quoted for NY, USA")):
    for more in ((), ("--check",)):
        out = there(v, *more, second=second, code=1); assert why in out and "the parcel goes to Vancouver, BC, Canada" in out, out
        private(out)
for v in ("BC", "British Columbia, Canada", "BC, Mexico", "4821 Quince"): assert "\"area\" is the province or state" in there(v, code=1)
assert "Delivers to Vancouver, BC, Canada." in there("BC, Canada", "--check")
assert len(creates()) == n and posts.read_text() == nposts, "a refused or checked ask must not reach Link or post"
out = there("bc, ca"); body, card = last_card(); ctx = creates()[-1][creates()[-1].index("--context") + 1]; bid = bid_of(out)   # the short form of the same place
assert len(creates()) == n + 1 and "Delivers to Vancouver, BC, Canada." in body.split("```")[0] and ctx.startswith("Delivers to Vancouver, BC, Canada. "), (body, ctx)
assert "in its own account" not in body and [x["area"] for x in card["shops"]] == ["BC, Canada"] * 2, body
for t in (out, body, json.dumps(creates()[-1])): private(t)
# a prompt that lapsed is asked again for the same province only
def lapse(bid): (state / "buys.jsonl").open("a").write(json.dumps({"id": bid, "ev": "test", "status": "expired", "approve_by": "2026-01-01T00:00:00+00:00"}) + "\n")
lapse(bid); save(city="Calgary", state="AB", postal_code="T2P 0A1"); assert "the delivery details changed since" in run("renew", bid, code=1) and len(creates()) == n + 1
save(); nid = bid_of(run("renew", bid)); assert "Delivers to Vancouver, BC, Canada." in last_card()[0] and len(creates()) == n + 2
# approved for Vancouver, then the saved city changes: the checkout doesn't start
(fake / "status").write_text("approved"); run("wait", nid); (fake / "status").write_text("pending_approval")
for ad in ({"city": "Burnaby"}, {"city": "Calgary", "state": "AB"}):
    save(**ad); assert "the delivery place isn't the one approved with" in run("record", nid, "--steps", str(wsteps), code=1)
# a file Python can't read but the recorder can (one byte that isn't UTF-8) is refused here, given with --contact or saved
odd = tmp / "odd.json"
for f in (odd, savedf):
    save(); f.write_bytes(json.dumps({**VAN, "note": "@", "address": {**VAN["address"], "city": "Calgary", "state": "AB"}}).encode().replace(b"@", b"\xe9")); f.chmod(0o600)
    out = run("record", nid, "--steps", str(wsteps), *(["--contact", str(f)] if f == odd else []), code=1); assert "can't be read as delivery details" in out and "Calgary" not in out, out
savedf.unlink(); assert "the delivery place isn't the one approved with" in run("record", nid, "--steps", str(wsteps), code=1)
# details that give no place, or hold a street or a name where the city goes: a real ask is refused, a test ask says nothing of it
for ad in ({"city": ""}, {"state": "British Columbia"}, {"country": "FR"}, {"city": "4821 Quince Hollow Lane"}, {"city": "Robin Q Madeup"},
           {"city": "Quince Hollow Lane"}, {"city": "Unit 312"}, {"city": "Vancouver V5K 0A1"}, {"city": "Harbour House", "line2": "Harbour House"}):
    save(**ad); out = there("BC, Canada", code=1); assert "can't say where the parcel goes" in out, (ad, out)
    private(out); there(None, real=False); assert "Delivers to" not in last_card()[0]; private(last_card()[0])
save(); savedf.chmod(0o644); assert "can't be read" in there("BC, Canada", code=1)
for c in ("Québec", "St. John's", "Dollard-des-Ormeaux", "Robin"): save(city=c); assert f"Delivers to {c}, BC, Canada." in there("BC, Canada", "--check")
# a test ask shows the place and needs no area; a shop with the address in its own account says to check it
save(); there(None, real=False); assert "Delivers to Vancouver, BC, Canada." in last_card()[0]
out = run(*ask("McMaster-Carr", "https://www.mcmaster.com/91290A113", "37.63", "8.50", "--shops", shops_file([{**x, "area": "BC, Canada", "session": True} for x in FRESH]), test=False))
assert "Delivers to Vancouver, BC, Canada. That is the address saved here: this shop uses the one in its own account" in last_card()[0], last_card()[0]
# the province a walk typed can't be written over by hand
w = lambda v: run(*ask("McMaster-Carr", "https://www.mcmaster.com/91290A113", "37.63", "8.50", "--shops", shops_file([{**wshop(area=v), "walked": {**wshop()["walked"], "area": "NY, USA"}}, {**FRESH[1], "area": "BC, Canada"}]), test=False), code=1)
assert "its walk was for NY, USA" in w("BC, Canada") and "was quoted for NY, USA" in w("NY, USA")
# nothing saved: as before, no place on the ask
savedf.unlink(); there(None); assert "Delivers to" not in last_card()[0]

# 7 runs the live recorder (Chrome, then ffmpeg and tesseract for its OCR scan): where one is missing (GitHub's runner has neither
# ffmpeg nor tesseract) the scan fails closed and every shop is kept, so skip it there, as test_buy_record does
import shutil
_chrome = [p for p in (os.environ.get("CHROME"), "/usr/bin/google-chrome", "/usr/bin/chromium", "/usr/bin/chromium-browser") if p and os.path.exists(p)]
if not (all(shutil.which(x) for x in ("ffmpeg", "tesseract")) and _chrome):
    print("skip requote: needs ffmpeg, tesseract and Chrome"); shutil.rmtree(tmp, ignore_errors=True); print("ok"); sys.exit(0)

# 7. one-command re-quote (buy rung "One-command re-quote"): each shop with "steps" gets a dry run (no card) on the local test shop;
# "total" and "quoted" change only on a clean run with exactly one total read, and a shop that can't be re-read keeps both
RENV = {**ENV, "HIVE_BUY_RECORD_FIXTURE": str(CORE / "testdata" / "buy_shop")}
def requote(f, *a, code=0):
    p = subprocess.run([sys.executable, "-I", str(CORE / "buy.py"), "requote", str(f), *a], env={**RENV, "HIVE_BUY_HOME": str(tmp / f"rqhome-{f.stem}")}, capture_output=True, text=True)
    assert p.returncode == code, f"requote {a}: exit {p.returncode}, want {code}\n{p.stdout}\n{p.stderr}"
    return p.stdout + p.stderr
rq = tmp / "rq"; rq.mkdir()
for name, page in (("higher", "totals.html"), ("same", "index.html"), ("leak", "leak.html"), ("two", "two-totals.html"),
                   ("twoship", "two-ship.html"), ("noship", "no-ship.html"), ("lines", "lines.html"), ("backorder", "backorder.html"),
                   ("struck", "struck.html")):
    (rq / f"{name}-dry.json").write_text(json.dumps([{"goto": f"https://checkout.test/{page}"}, {"wait": 1500}, {"place": "#place"}]))   # the wait: on a loaded machine the leak page must be drawn before the video ends
(rq / "passed-dry.json").write_text(json.dumps([{"goto": "https://checkout.test/cart-soldout.html"}, {"goto": "https://checkout.test/index.html"}, {"place": "#place"}]))
def shop(name, steps, **k): return {"name": name, "url": "https://checkout.test/", "total": "37.63", "shipping": "8.50", "pays": "link",
                                    "quoted": day(9), "note": "kept as is", **({"steps": steps} if steps else {}), **k}
n, ledger = len(creates()), (state / "buys.jsonl").read_text()
# each part below is on its own (its own file and its own state folder, since a dry run's folder is named by the second), so they run
# three at a time (one after another they take about 5 min); BUY_TEST_JOBS=1 and a few parts named on the command line fit a small
# memory limit instead
def whole():
    # a requote: totals.html reads 45.00 (one labelled total; the subtotal isn't one), index.html reads 37.63 at checkout in USD, times the rate
    ok = rq / "ok.json"; ok.write_text(json.dumps({"why": "Cheapest all in and in stock.", "shops": [shop("Higher Shop", "higher-dry.json"),
                                                    shop("Dollar Shop", "same-dry.json", checkout_currency="usd")]}, indent=2))
    out = requote(ok, "--rate", "usd=2")
    j = json.loads(ok.read_text())
    assert [(x["total"], x["quoted"]) for x in j["shops"]] == [("45.00", day(0)), ("75.26", day(0))], j
    assert j["shops"][0]["note"] == "kept as is" and j["why"] == "Cheapest all in and in stock.", j
    # each shop re-read is stamped with its walk, the stamp a real ask checks (6b)
    # and with the cart it read at the button, with no amount of it in the clear
    carts = [x["walked"].pop("cart") for x in j["shops"]]; assert all(c["v"] == 2 and c["at"] == ["#place"] and c["nth"] == 0 and c["frames"] and [*map(len, c["days"])] == [*map(len, c["frames"])] for c in carts) and "45.00" not in json.dumps(carts), carts
    assert [x["walked"] for x in j["shops"]] == [{"steps": hashlib.sha256((rq / f).read_bytes()).hexdigest()[:16], "total": t, "date": day(0)}
                                                for f, t in (("higher-dry.json", "45.00"), ("same-dry.json", "75.26"))], j
    assert f"37.63 (quoted {day(9)}) -> 45.00 (quoted {day(0)})" in out and "up 7.37" in out and "USD 37.63 at 2.0" in out and "rewrote" in out, out
    # (buy rung "Re-quote reads shipping too") the one shipping line beside the total is re-read too: totals.html says "Shipping $7.37",
    # index.html "Shipping $8.50" in USD, times the rate
    assert [x["shipping"] for x in j["shops"]] == ["7.37", "17.00"], j
    assert "Higher Shop: shipping 8.50 -> 7.37" in out and "Dollar Shop: shipping 8.50 -> 17.00 (USD 8.50 at 2.0)" in out, out
def ship():
    # two shipping figures at the button (a standard and an express option) or none (only a free-shipping banner): the total is still
    # re-quoted, the shipping is kept and the output says why
    sf = rq / "ship.json"; sf.write_text(json.dumps({"why": "Cheapest all in and in stock.", "shops": [shop("Two Ship", "twoship-dry.json", total="30.00"),
                                                    shop("No Ship", "noship-dry.json", total="30.00")]}))
    out = requote(sf); j = json.loads(sf.read_text())
    assert [(x["total"], x["shipping"], x["quoted"]) for x in j["shops"]] == [("37.63", "8.50", day(0))] * 2, j
    assert "Two Ship: shipping 8.50 kept: 2 shipping figures read (8.50 / 20.00), not one" in out, out
    assert "No Ship: shipping 8.50 kept: no shipping line read at the order button" in out and "rewrote" in out, out
def nobutton():
    # steps that end at a button the page doesn't have: its cart isn't known, which is not a page that lists nothing, so nothing is stamped
    (rq / "nobutton-dry.json").write_text(json.dumps([{"goto": "https://checkout.test/index.html"}, {"place": "#nothere"}]))
    f = rq / "nobutton.json"; f.write_text(json.dumps({"why": "Cheapest all in and in stock.", "shops": [shop("No Button", "nobutton-dry.json")]})); was = f.read_text()
    out = requote(f, code=1); assert "the order button the steps end at was not on the page" in out and f.read_text() == was, out
def lines():
    # (buy rung "Adafruit shipping re-read too") a shop whose page names its carrier, not "Shipping" ("DHL Express Worldwide Customs
    # Prepaid $34.19", then "Prepaid Duties and Taxes:" with the amount a line below), lists the lines in "shipping_lines": requote sums them
    # and converts at the rate; the same label in the "Shipping Method" box with no amount beside it is not read. A named line the page
    # doesn't show keeps the old figure, and the output names the line
    lf = rq / "lines.json"; lf.write_text(json.dumps({"why": "Cheapest all in and in stock.", "shops": [
        shop("Carrier Shop", "lines-dry.json", checkout_currency="usd", shipping_lines=["Customs Prepaid", "Prepaid Duties"]),
        shop("Missing Line", "lines-dry.json", checkout_currency="usd", shipping_lines=["Customs Prepaid", "Handling Fee"])]}))
    out = requote(lf, "--rate", "usd=2"); j = json.loads(lf.read_text())
    assert [(x["total"], x["shipping"], x["quoted"]) for x in j["shops"]] == [("173.06", "73.36", day(0)), ("173.06", "8.50", day(0))], j
    assert "Carrier Shop: shipping 8.50 -> 73.36 (USD 34.19 + 2.49 at 2.0)" in out, out
    assert "Missing Line: shipping 8.50 kept: 'Handling Fee' not read at the order button" in out, out
    assert "lines read (Customs Prepaid: 34.19; Prepaid Duties: 2.49)" in out, out
    bad = rq / "badlines.json"; bad.write_text(json.dumps({"shops": [shop("Bad Lines", "lines-dry.json", shipping_lines="Customs Prepaid")]}))
    out = requote(bad, code=1)
    assert "Bad Lines: 37.63 (quoted " in out and "kept: its \"shipping_lines\" is not a list of line labels" in out, out
def stock():
    # (buy rung "Re-quote reads stock too") the stock words on the cart and checkout pages the run passed are re-read: a page with
    # "1 item on backorder" names it with today's date, a page with none is "in stock" today, and a word seen on an earlier cart page
    # ("Only 3 left in stock") counts though the order button's page has none; "note" is still not re-read and says so
    kf = rq / "stock.json"; kf.write_text(json.dumps({"why": "Cheapest all in and in stock.", "shops": [
        shop("Backorder Shop", "backorder-dry.json", stock="in stock (2026-11-20)"), shop("Stocked Shop", "same-dry.json", stock="2 on backorder"),
        shop("Passed Shop", "passed-dry.json"), shop("Blank Shop", "higher-dry.json")]}))
    out = requote(kf); j = json.loads(kf.read_text())
    assert [x["stock"] for x in j["shops"]] == [f"1 item on backorder ({day(0)})", f"in stock ({day(0)})", f"only 3 left in stock ({day(0)})",
                                               f"in stock ({day(0)})"], j
    assert [x["quoted"] for x in j["shops"]] == [day(0)] * 4 and all(x["note"] == "kept as is" for x in j["shops"]), j
    assert f"Backorder Shop: stock 'in stock (2026-11-20)' -> '1 item on backorder ({day(0)})'" in out, out
    assert f"Stocked Shop: stock '2 on backorder' -> 'in stock ({day(0)})'" in out and f"Blank Shop: stock -> 'in stock ({day(0)})'" in out, out
    assert "stock words (1 item on backorder)" in out and "stock words (none)" in out, out
    assert "\"note\" is not re-read" in out and "\"stock\" and" not in out, out
def scope():
    # (buy rung "Stock words scoped to the order") a shared cart lists other orders too: with "stock_in" naming the order's own block the
    # words come from it alone, so a part short on another item leaves the shop in stock, and the order's own short part still shows;
    # without the key the whole cart page is read, as before
    for name, page, scope in (("other", "cart-two.html", "Y18"), ("mine", "cart-two-short.html", "Y18"), ("wide", "cart-two.html", None)):
        (rq / f"{name}-dry.json").write_text(json.dumps({**({"stock_in": f".item:has-text('{scope}')"} if scope else {}),
            "steps": [{"goto": f"https://checkout.test/{page}"}, {"goto": "https://checkout.test/index.html"}, {"place": "#place"}]}))
    sf = rq / "scope.json"; sf.write_text(json.dumps({"why": "Cheapest all in and in stock.", "shops": [
        shop("Other Short", "other-dry.json"), shop("Mine Short", "mine-dry.json"), shop("Whole Cart", "wide-dry.json")]}))
    out = requote(sf); j = json.loads(sf.read_text())
    assert [x["stock"] for x in j["shops"]] == [f"in stock ({day(0)})", f"out of stock ({day(0)})", f"out of stock ({day(0)})"], (j, out)
def keep():
    # (buy rung "Live signed-in re-quote") a shop's "stock_keep" (JLC's extended parts that must be bought into stock, which no page
    # shows) follows the words read, so the re-quote doesn't drop it; with no stock words read the old line is kept whole as before
    kk = rq / "keep.json"; kk.write_text(json.dumps({"why": "Cheapest all in and in stock.", "shops": [
        shop("Keep Shop", "same-dry.json", stock="28 parts", stock_keep="4 extended parts may need buying into stock"),
        shop("Keep Back", "backorder-dry.json", stock_keep="4 extended")]}))
    out = requote(kk); j = json.loads(kk.read_text())
    assert [x["stock"] for x in j["shops"]] == [f"in stock ({day(0)}); 4 extended parts may need buying into stock",
                                               f"1 item on backorder ({day(0)}); 4 extended"], j
    assert j["shops"][0]["stock_keep"] == "4 extended parts may need buying into stock", j
def struck():
    # a was/now pair: JLC's live checkout (2026-12-10) shows "Shipping Estimate $9.35 $1.50" with the $9.35 struck through, and the re-quote
    # read 9.35; the figure struck through is passed over for the one charged beside it, for the total too ("Grand Total $80.00 $71.41")
    tf = rq / "struck.json"; tf.write_text(json.dumps({"why": "Cheapest all in and in stock.", "shops": [shop("Promo Shop", "struck-dry.json", shipping="1.50")]}))
    out = requote(tf); j = json.loads(tf.read_text())
    assert (j["shops"][0]["total"], j["shops"][0]["shipping"]) == ("71.41", "1.50"), (j, out)
    assert "totals read (71.41), shipping read (1.50)" in out, out
def miss():
    # a scan hit and a page with two totals: the file is left byte for byte as it was, and the exit is 1 naming both
    bad = rq / "bad.json"; bad.write_text(json.dumps({"why": "Cheapest all in and in stock.", "shops": [shop("Leaky Shop", "leak-dry.json"), shop("Two Totals", "two-dry.json")]}))
    before = bad.read_bytes()
    out = requote(bad, code=1)
    assert bad.read_bytes() == before and "unchanged" in out, out
    assert "Leaky Shop: 37.63" in out and "card number" in out and "4242 4242" not in out.split("Leaky Shop: 37.63")[1], out
    assert "Two Totals: 37.63" in out and "2 totals read (37.63 / 35.10)" in out and "not re-quoted: Leaky Shop, Two Totals" in out, out
def hand():
    # a shop with no steps, or a checkout in another currency with no --rate, is kept without a run
    none = rq / "none.json"; none.write_text(json.dumps({"why": "Cheapest all in and in stock.", "shops": [shop("Hand Shop", None), shop("Usd Shop", "same-dry.json", checkout_currency="usd")]}))
    before = none.read_bytes(); out = requote(none, code=1)
    assert none.read_bytes() == before and "re-quote it by hand" in out and "pass --rate usd=X" in out and "dry run in" not in out, out
def signin():
    # (buy rung "Signed-in re-quote") a shop marked "session": true (its cart lives in a signed-in account, as JLCPCB's does) gets
    # --session FILE and only it: the signed-in shop's steps expect "Signed in as", the plain shop on the same page expects "Signed out",
    # so a session passed to the wrong shop stops that run. Without --session the signed-in shop is a miss with no run, the file unchanged.
    CONTACT = {"email": "jane.tester@example.com", "phone": "+1 415 555 0123", "name": "Jane Q Tester",
               "address": {"line1": "77 Mission Rock Street", "city": "San Francisco", "state": "CA", "postal_code": "94107", "country": "US"}}
    contactf = rq / "contact.json"; contactf.write_text(json.dumps(CONTACT)); contactf.chmod(0o600)
    sessf = rq / "session.json"; sessf.write_text(json.dumps([{"name": "sid", "value": "ok", "domain": "checkout.test", "path": "/"}])); sessf.chmod(0o600)
    for name, want in (("signedin", "Signed in as"), ("signedout", "Signed out")):
        (rq / f"{name}-dry.json").write_text(json.dumps([{"goto": "https://checkout.test/session.html"}, {"expect": want}, {"place": "#place"}]))
    sf = rq / "signin.json"; sf.write_text(json.dumps({"why": "Cheapest all in and in stock.", "shops": [
        shop("Account Shop", "signedin-dry.json", total="30.00", session=True), shop("Plain Shop", "signedout-dry.json", total="30.00")]}))
    before = sf.read_bytes(); out = requote(sf, code=1)
    assert "Account Shop: 30.00 (quoted " in out and "pass --session FILE" in out and "not re-quoted: Account Shop" in out, out
    assert sf.read_bytes() != before and [x["total"] for x in json.loads(sf.read_text())["shops"]] == ["30.00", "37.63"], out
    sf.write_bytes(before); out = requote(sf, "--session", str(sessf), "--contact", str(contactf))
    j = json.loads(sf.read_text())
    assert [(x["total"], x["quoted"]) for x in j["shops"]] == [("37.63", day(0))] * 2 and j["shops"][0]["session"] is True, (j, out)
    assert "Jane Q Tester" not in out and "77 Mission Rock" not in out, out
    # --session with no contact file is refused before any run (the signed-in page shows the person's saved address)
    sf.write_bytes(before); out = requote(sf, "--session", str(sessf), code=1)
    assert "needs the person's contact file" in out and "dry run in" not in out and sf.read_bytes() == before, out
def area():
    # (h2-buy rung "Right delivery place on the ask") steps that type the $contact province stamp the shop with the one they typed: New York from
    # the placeholder, the file's own with --contact. Steps that type none leave the hand-written one
    (rq / "typed-dry.json").write_text(json.dumps([{"goto": "https://checkout.test/contact.html"}, {"fill": "#zip", "value": "$contact.address.postal_code"}, {"goto": "https://checkout.test/index.html"}, {"place": "#place"}]))
    af = rq / "area.json"; af.write_text(json.dumps({"why": "Cheapest all in and in stock.", "shops": [shop("Typed Shop", "typed-dry.json", area="ON, Canada"), shop("Plain Shop", "same-dry.json", area="ON, Canada")]}))
    vanf = rq / "van.json"; vanf.write_text(json.dumps(VAN)); vanf.chmod(0o600); before = af.read_bytes()
    for more, want in (((), "NY, USA"), (("--contact", str(vanf)), "BC, Canada")):
        af.write_bytes(before); out = requote(af, *more); x, y = json.loads(af.read_text())["shops"]
        assert x["area"] == x["walked"]["area"] == want and y["area"] == "ON, Canada" and "area" not in y["walked"], (x, y)
        assert f"Typed Shop: quoted for {want}" in out and ("placeholder address" in out) == (not more), out
        private(out)
from concurrent.futures import ThreadPoolExecutor
parts = (whole, ship, nobutton, lines, stock, scope, keep, struck, miss, hand, signin, area); only = sys.argv[1:]
assert not set(only) - {t.__name__ for t in parts}, f"parts: {' '.join(t.__name__ for t in parts)}"
with ThreadPoolExecutor(int(os.environ.get("BUY_TEST_JOBS") or 3)) as ex:
    for f in [ex.submit(t) for t in parts if not only or t.__name__ in only]: f.result()
# the dry runs mask and scan as ever, and nothing reaches Link or a ledger
assert len(creates()) == n and (state / "buys.jsonl").read_text() == ledger and not list(tmp.glob("rqhome-*/buys.jsonl")), "a requote asks Link for nothing and writes no buy"
shutil.rmtree(tmp, ignore_errors=True)
print("ok, only:" if only else "ok", *only)
