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
ENV = {**os.environ, "HIVE_CMD": "hive", "HIVE_LINK_CLI": str(CORE / "testdata" / "fake_link_cli.py"), "HIVE_BUY_HOME": str(state), "HIVE_BIN": str(h2stub),
       "FAKE_LINK_DIR": str(fake), "HIVE_NAME": "tester", "HIVE_BUY_NOWATCH": "1", "HIVE_BUY_BOARD": str(board)}
ENV.pop("HIVE_BUY_NOPOST", None); ENV.pop("H2_BUY_NOPOST", None)
def run(*a, code=0):
    if a[0] == "ask": over()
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
          "~~1~~", "(no, the web app is broken) 1", "(web app, no don't) 1", "buy one", "get 1", "order one please", "I want one", "take one", "just the one", "McMaster-Carr or Bolt Depot", "", "?", "please order"): pick(said(t), want=NOPE)
pick(said("Bolt Depot"), want="names another shop, not McMaster-Carr"); pick(said("1, Bolt Depot"), BD, want="way 1 on that card was McMaster-Carr")
pick(said("1"), BD, want="way 1 on that card was McMaster-Carr")
pick(said("1", thread="t2"), want="is in thread t2"); pick(said("1", mins=-20), want="a newer shop choice")
pick(said("McMaster-Carr", mins=-20), want="a newer shop choice"); pick(said("Bolt Depot", mins=-60 * 24 * 8), BD, S2, want="7 days old")
pick(said("1", via="limited"), want="not a post by the person"); pick(said("1", relay_of="1126cccc0001"), want="not a post by the person")
pick(said("1", reply_to="1126aaaa0009"), want="answers 1126aaaa0009"); pick(said("1", reply_to="1126aaaa0001"))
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
def wshop(**k): return {**FRESH[0], "steps": wsteps.name, "walked": {"steps": wsha(), "total": "37.63", "date": day(2)}, **k}
def wask(first): return run(*ask("McMaster-Carr", "https://www.mcmaster.com/91290A113", "37.63", "8.50", "--shops", shops_file([first, FRESH[1]]), test=False), code=1)
n = len(creates())
assert "has a steps file that hive buy requote has never walked" in wask({**FRESH[0], "steps": wsteps.name})
assert "hive buy requote" in wask({**FRESH[0], "steps": wsteps.name}) and "then ask" in wask({**FRESH[0], "steps": wsteps.name})
assert "steps file" in wask(wshop(steps="gone-dry.json")) and "is missing" in wask(wshop(steps="gone-dry.json"))
assert "total 37.63 is not the 35.10 its walk read" in wask(wshop(walked={"steps": wsha(), "total": "35.10", "date": day(2)}))
assert f"says quoted {day(2)} but its walk was on {day(3)}" in wask(wshop(walked={"steps": wsha(), "total": "37.63", "date": day(3)}))
good = wshop(); wsteps.write_text(wsteps.read_text() + "\n")   # one byte added after the walk
assert f"steps file changed after its walk on {day(2)}" in wask(good)
assert len(creates()) == n, "an unwalked, edited or retyped steps quote must not reach Link"
# walked as it is now: it goes ahead; a test ask is not checked (a test buys nothing); a shop with no "steps" is quoted by hand, unchecked
run(*ask("McMaster-Carr", "https://www.mcmaster.com/91290A113", "37.63", "8.50", "--shops", shops_file([wshop(), FRESH[1]]), test=False))
run(*ask("McMaster-Carr", "https://www.mcmaster.com/91290A113", "37.63", "8.50", "--shops", shops_file([{**FRESH[0], "steps": wsteps.name}, FRESH[1]])))
assert len(creates()) == n + 2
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
assert "over the hive's cap" in chk(wshop(), amount="9999")
assert "--shops FILE: a real ask names" in run(*ask("McMaster-Carr", "https://www.mcmaster.com/91290A113", "37.63", "8.50", "--check", test=False), code=1)
# the best shop can't take Link: --check says the choice would be posted, and posts nothing
out = run(*ask("McMaster-Carr", "https://www.mcmaster.com/91290A113", "37.63", "8.50", "--shops", S, "--check"), code=7)
assert "check: the best shop, Acme Fasteners" in out and "ask Link for nothing (exit 7)" in out, out
# a test ask can be checked too
assert "a test ask makes; it would ask Link for $37.63" in run(*ask("McMaster-Carr", "https://www.mcmaster.com/91290A113", "37.63", "8.50", "--shops", shops_file(FRESH), "--check"))
assert len(creates()) == n and (state / "buys.jsonl").read_text() == ledger and posts.read_text() == nposts, "--check must not reach Link or post"
assert (state / "buy-shops.jsonl").read_text() == shoplog, "--check writes no shop choice"

# stock_line is pure (no recorder), so it sits before section 7's skip: the words as written, one inside a longer one goes, counted
# words lead, only whole words fit (Universal-Solder's checkout, 2026-12-02, read four words for one backorder and the cap cut the
# last mid-word)
sys.path.insert(0, str(CORE)); import buy as _buy
assert _buy.stock_line(["backorder", "available on backorder", "backordered", "1 item on backorder"]) == \
    "1 item on backorder; available on backorder; backordered"
assert _buy.stock_line(["sold out", "only 3 left in stock"]) == "only 3 left in stock; sold out" and _buy.stock_line([]) == "in stock"
assert len(_buy.stock_line([f"word number {i} on backorder" for i in range(9)])) <= 66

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
from concurrent.futures import ThreadPoolExecutor
parts = (whole, ship, lines, stock, scope, keep, struck, miss, hand, signin); only = sys.argv[1:]
assert not set(only) - {t.__name__ for t in parts}, f"parts: {' '.join(t.__name__ for t in parts)}"
with ThreadPoolExecutor(int(os.environ.get("BUY_TEST_JOBS") or 3)) as ex:
    for f in [ex.submit(t) for t in parts if not only or t.__name__ in only]: f.result()
# the dry runs mask and scan as ever, and nothing reaches Link or a ledger
assert len(creates()) == n and (state / "buys.jsonl").read_text() == ledger and not list(tmp.glob("rqhome-*/buys.jsonl")), "a requote asks Link for nothing and writes no buy"
shutil.rmtree(tmp, ignore_errors=True)
print("ok, only:" if only else "ok", *only)
