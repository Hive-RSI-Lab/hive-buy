#!/usr/bin/env python3
"""hive order (modules/buy/order.py): a card moves through every state and keeps its history; bad links, amounts and card numbers are
refused before anything is written. The dashboard's side is in modules/dash/test_app.py ("orders:")."""
import json, os, stat, subprocess, sys, tempfile
from pathlib import Path

CORE = Path(__file__).resolve().parent
state = Path(tempfile.mkdtemp(prefix="ordertest-")) / "h2"
ENV = {**os.environ, "HIVE_CMD": "hive", "HIVE_ORDER_HOME": str(state), "HIVE_NAME": "tester", "HIVE_ORDER_BOARD": str(state.parent / "board.jsonl")}
PAGES = state.parent / "pages"; PAGES.mkdir(parents=True, exist_ok=True)
ENV.update({"HIVE_ORDER_PAGES": str(PAGES), "HIVE_ORDER_TODAY": "2026-12-01"})   # the late check reads these, never the web
ENV.pop("HIVE_BUY_HOME", None); ENV.pop("H2_BUY_HOME", None)   # buy's ledger is then read from the test's own dir
LEDGER = state / "orders.jsonl"

def run(*a, ok=True):
    p = subprocess.run([sys.executable, "-I", str(CORE / "order.py"), *a], env=ENV, capture_output=True, text=True)
    assert (p.returncode == 0) == ok, f"{a}: exit {p.returncode}\n{p.stdout}\n{p.stderr}"
    return (p.stdout + p.stderr).strip()
def view(): return json.loads(run("view", "--json"))
BASE = {"--shop": "Parts Shop", "--item": "USB-C cable", "--total": "37.6", "--url": "https://shop.example.com/cart/abc", "--why": "The cable is worn through."}
def new(ok=True, **change):
    a = {**BASE, **{"--" + k: v for k, v in change.items()}}
    out = run("new", *[x for kv in a.items() for x in kv], ok=ok)
    return out.split()[0] if ok else out   # the id; what follows it says whether hive buy could take the order

assert view() == {"orders": [], "more": 0}
for bad in (dict(url="http://shop.example.com/"), dict(url="javascript:alert(1)"), dict(url="https://u:p@example.com/"), dict(url="https://localhost/"),
            dict(total="free"), dict(total="-1"), dict(why="card 4242 4242 4242 4242"), dict(item="4242-4242-4242-4242"),
            dict(url="https://shop.example.com/?cc=4242%204242%204242%204242"), dict(shop="  "), dict(currency="xyz")):
    new(ok=False, **bad)
assert not LEDGER.exists(), "a refused card was written"
out = run("new", "--dry", *[x for kv in BASE.items() for x in kv])
assert '"amount": 3760' in out and not LEDGER.exists(), f"--dry without --from-post wrote a card: {out}"

oid = new(thread="t1")
assert oid.startswith("ord_") and stat.S_IMODE(LEDGER.stat().st_mode) == 0o600
c = view()["orders"][0]
assert (c["shop"], c["total"], c["state"], c["host"], c["agent"], c["thread"]) == ("Parts Shop", "US$37.60", "drafted", "shop.example.com", "tester", "t1"), c
STATES = ["drafted", "quoted", "waiting", "ordered", "shipped", "arrived", "stocked", "returned"]
for s in STATES[1:]:
    extra = ["--tracking", "1Z999AA10123456784"] if s == "shipped" else ["--total", "39.10"] if s == "quoted" else []
    run("move", oid, s, *extra)
    c = view()["orders"][0]
    assert c["state"] == s and c["total"] == "US$39.10" and c["items"] == ["USB-C cable"], c
assert [h["state"] for h in c["history"]] == STATES and c["tracking"] == "1Z999AA10123456784"
assert oid not in run("list") and oid in run("list", "--all"), "a finished order leaves the short list"
assert json.loads(run("show", oid[-6:]))["id"] == oid
n = len(LEDGER.read_text().splitlines())
run("move", oid, "lost", ok=False); run("move", "ord_nothing", "arrived", ok=False); run("move", oid, "arrived", "--note", "4242424242424242", ok=False)
run("move", oid, "arrived", "--receipt", str(state / "none.pdf"), ok=False)
assert len(LEDGER.read_text().splitlines()) == n, "a refused move was written"
with LEDGER.open("a") as f: f.write("torn{\n" + json.dumps({"at": "2026-11-24T00:00:00+00:00", "id": oid, "url": "http://evil.example/", "amount": "x"}) + "\n")
c = view()["orders"][0]
assert c["url"] == "" and c["host"] == "" and c["total"] == "" and c["state"] == "returned", c

# hive buy records are cards too, read from buy's ledger: four endings of an ask, and one asked again
LEDGER.unlink()
BUYS = state / "buys.jsonl"
def ask(bid, cents, **more):
    return {"at": "2026-11-24T10:00:00+00:00", "ev": "ask", "id": bid, "status": "pending_approval", "merchant": "Parts " + bid, "item": "Board " + bid,
            "url": "https://shop.example.com/" + bid, "amount": cents, "currency": "usd", "why": "The bench needs a spare board.", "agent": "tester", "thread": "t2",
            "approval_url": "https://app.link.com/approve/" + bid, "lines": [{"name": "Board " + bid, "quantity": 2, "unit_amount": cents // 2}], **more}
def at(bid, status, **more): return {"at": "2026-11-24T11:00:00+00:00", "ev": "status", "id": bid, "status": status, **more}
evs = [ask("lsrq_asked", 1250), ask("lsrq_appr", 2000), at("lsrq_appr", "approved", card_file="/x/card.json", last4="4242"),
       ask("lsrq_done", 4985), at("lsrq_done", "approved"), at("lsrq_done", "done", receipt="r.pdf", charged=4900),
       ask("lsrq_canc", 700), at("lsrq_canc", "canceled", why_cancel="not needed")]
BUYS.write_text("".join(json.dumps(e) + "\n" for e in evs)); before = BUYS.read_bytes()
got = {c["id"]: c for c in view()["orders"]}
want = {"lsrq_asked": ("waiting", "US$12.50"), "lsrq_appr": ("approved", "US$20.00"), "lsrq_done": ("ordered", "US$49.00"), "lsrq_canc": ("cancelled", "US$7.00")}
assert {k: (c["state"], c["total"]) for k, c in got.items()} == want, got
assert got["lsrq_asked"]["host"] == "app.link.com" and got["lsrq_appr"]["host"] == "shop.example.com", got
assert got["lsrq_asked"]["items"] == ["Board lsrq_asked x2"] and "US$49.85 was approved" in got["lsrq_done"]["note"], got
assert [h["state"] for h in got["lsrq_done"]["history"]] == ["waiting", "approved", "ordered"] and "4242" not in json.dumps(got) and "card" not in json.dumps(got["lsrq_appr"]["history"])
assert "lsrq_canc" not in run("list") and "lsrq_done" in run("list") and json.loads(run("show", "lsrq_done"))["source"] == "buy"
assert "hive buy" in run("move", "lsrq_done", "arrived", ok=False)
with BUYS.open("a") as f: f.write("".join(json.dumps(e) + "\n" for e in [ask("lsrq_test", 3763, test=True), at("lsrq_test", "done")]))
before = BUYS.read_bytes(); tc = {c["id"]: c for c in view()["orders"]}["lsrq_test"]
assert tc["test"] is True and tc["state"] == "ordered" and tc["state_words"] == "test run" and "no real money" in tc["note"], tc   # a Link test-mode buy: shown as finished, never as an open order
assert "lsrq_test" not in run("list") and "lsrq_test" in run("list", "--all") and got["lsrq_done"]["test"] is False
assert not LEDGER.exists() and BUYS.read_bytes() == before, "a buy was copied or changed"
with BUYS.open("a") as f: f.write("".join(json.dumps(e) + "\n" for e in [at("lsrq_asked", "expired", renewed_by="lsrq_new"), ask("lsrq_new", 1250), at("lsrq_ghost", "approved"),
                                   ask("lsrq_bad", 100, approval_url="https://evil.example.com/x", url="javascript:alert(1)")]))
got = {c["id"]: c for c in view()["orders"]}
assert "lsrq_asked" not in got and "lsrq_ghost" not in got and got["lsrq_new"]["state"] == "waiting" and got["lsrq_bad"]["url"] == "", got
# buy.py's own states: an ask on its way, answered (its own line goes), refused; a checkout running, pressed, and in doubt
n = len(got)
with BUYS.open("a") as f: f.write("".join(json.dumps(e) + "\n" for e in [ask("ask_1", 100, status="asking", approval_url=None), ask("ask_2", 100, status="asking"), ask("lsrq_2", 100, asked_from="ask_2"),
                                   ask("ask_3", 100, status="asking"), at("ask_3", "failed", refused=True)] + [e for i, s in enumerate(("checkout started", "ordered, not confirmed", "check the order"))
                                   for e in (ask(f"lsrq_s{i}", 100), at(f"lsrq_s{i}", "approved"), at(f"lsrq_s{i}", s))]))
got = {c["id"]: c for c in view()["orders"]}
assert [got[k]["state"] for k in ("ask_1", "lsrq_2", "lsrq_s0", "lsrq_s1", "lsrq_s2")] == ["waiting", "waiting", "approved", "ordered", "waiting"] and len(got) == n + 5, got
assert "buy checked lsrq_s2 --ordered" in got["lsrq_s2"]["note"] and got["lsrq_s2"]["host"] == "shop.example.com" and "running" in got["lsrq_s0"]["note"], got["lsrq_s2"]
oid = new(); assert len(view()["orders"]) == n + 6 and view()["orders"][0]["source"] == "order"
# a card with a parts list is received into stock when it arrives; a failed receipt leaves it arrived
fake = state / "receive.py"; flag = state / "fail"
fake.write_text(f"import sys, os\nif os.path.exists({str(flag)!r}): sys.exit('InvenTree is down')\nprint('PO-0001:', open(sys.argv[2]).read().count('C'), 'seen')\n")
ENV["HIVE_ORDER_RECEIVE"] = str(fake)
parts = state / "buy.csv"; parts.write_text("LCSC Part Number,Quantity\nC14663,12\n")
run("new", *[x for kv in BASE.items() for x in kv], "--parts", str(state / "none.csv"), ok=False)
oid = run("new", *[x for kv in BASE.items() for x in kv], "--parts", str(parts)).split()[0]
parts.unlink(); flag.touch()
assert "not stocked" in run("move", oid, "arrived", ok=False) and json.loads(run("show", oid))["state"] == "arrived"
flag.unlink(); run("move", oid, "arrived")
c = json.loads(run("show", oid)); assert c["state"] == "stocked" and "PO-0001" in c["note"], c
oid = new(); run("move", oid, "arrived"); assert json.loads(run("show", oid))["state"] == "arrived", "no parts list, nothing to stock"
# --from-post fills a card from the post that hands the order over: a JLC table with no link, an Amazon.ca CSV cart, a "comes to" line
state.mkdir(parents=True, exist_ok=True)
posts = [("p_jlc", "jq", "**Cart now**\n| Item | PCB | Assembly | Total |\n|---|---|---|---|\n| Core | $135.85 | $427.60 | $563.45 |\n| Ultra | $135.85 | $433.79 | $569.64 |\n\nNothing paid; it's in your JLC cart."),
         ("p_amz", "xmas", "Cart: https://www.amazon.ca/dp/B012345670.\n```csv\nItem,Price\nBall set,CA$29.99\nStar topper,CA$12.99\nSubtotal,42.98\nHST,5.59\nTotal,CA$48.57\n```"),
         ("p_list", "t3", "1. Cable: https://www.mouser.ca/ProductDetail/123 $4.10\n2. Header: https://www.mouser.ca/ProductDetail/456 $1.20\nThe order comes to $5.30 before shipping."),
         ("p_us", "t5", "Your cart: https://www.digikey.ca/cart\n1. Fuse: https://www.digikey.ca/a/1 US$31.07\nThe total is US$31.07."),
         ("p_us2", "t5", "Your cart: https://www.digikey.ca/cart\n1. Fuse: https://www.digikey.ca/a/1 $31.07\nThe total is 31.07 USD."),
         ("p_us3", "t5", "Your cart: https://www.digikey.ca/cart\n1. Fuse: https://www.digikey.ca/a/1 $31.07\nThe total is US $31.07."),
         ("p_cad", "t5", "Your cart: https://www.digikey.com/cart\n1. Fuse: https://www.digikey.com/a/1 $31.07\nThe total is 1,031.07 CAD."),
         ("p_none", "t4", "No order here, just talk.")]
(state.parent / "board.jsonl").write_text("".join(json.dumps({"id": i, "thread": t, "from": "a1b2c", "text": x}) + "\n" for i, t, x in posts))
def filled(pid, *more): return json.loads(run("new", "--from-post", pid, "--dry", *more).rsplit("\n}", 1)[0] + "\n}")
f = filled("p_jlc")
assert (f["shop"], f["url"], f["total"], f["currency"], f["thread"], f["state"], f["items"]) == ("JLCPCB", "https://cart.jlcpcb.com/shopcart/cart", "1133.09", "usd", "jq", "waiting", ["Core", "Ultra"]), f
f = filled("p_amz")
assert (f["shop"], f["url"], f["total"], f["currency"], f["items"]) == ("Amazon.ca", "https://www.amazon.ca/dp/B012345670", "48.57", "cad", ["Ball set", "Star topper"]), f
f = filled("p_list")
assert (f["shop"], f["total"], f["currency"], f["items"]) == ("Mouser", "5.30", "cad", ["Cable $4.10", "Header $1.20"]), f
f = filled("p_us"); assert (f["total"], f["currency"]) == ("31.07", "usd"), f   # a .ca shop, the total in US dollars
for i, want in (("p_us2", ("31.07", "usd")), ("p_us3", ("31.07", "usd")), ("p_cad", ("1031.07", "cad"))):
    f = filled(i); assert (f["total"], f["currency"]) == want, (i, f)   # the currency after the number, or with a space
assert "gives its total in USD" in run("new", "--from-post", "p_us", "--currency", "cad", ok=False), "US dollars must not land on a CA$ card"
f = filled("p_us", "--currency", "cad", "--total", "42.50"); assert (f["total"], f["currency"]) == ("42.50", "cad"), f   # both passed: the person's own figure
f = filled("p_list", "--currency", "usd"); assert (f["total"], f["currency"]) == ("5.30", "usd"), f   # a bare $ names no currency, so the flag settles it
f = filled("p_list", "--total", "6.00", "--shop", "Mouser CA"); assert (f["total"], f["shop"]) == ("6.00", "Mouser CA"), "a field passed wins over the guess"
assert "couldn't tell" in run("new", "--from-post", "p_none", ok=False) and "no post" in run("new", "--from-post", "p_gone", ok=False)
n = len(view()["orders"]); import re; oid = re.findall(r"ord_\w+", run("new", "--from-post", "p_amz"))[-1]
c = json.loads(run("show", oid)); assert len(view()["orders"]) == n + 1 and (c["state"], c["thread"], c["total"]) == ("waiting", "xmas", "CA$48.57"), c
assert "new needs" in run("new", "--shop", "X", ok=False)
u = new(currency="usd", total="US$41.20", shop="Dollar Shop")   # a US dollar card says so: the person pays in Canadian dollars too
assert json.loads(run("show", u))["total"] == "US$41.20" and "US$41.20" in run("list"), run("list")
b4 = [x for kv in {**BASE, "--total": "US$5", "--currency": "cad"}.items() for x in kv]; assert "US dollars" in run("new", *b4, ok=False), "US$ on a CA$ card"
v = new(currency="cad", total="5"); assert "US dollars" in run("move", v, "ordered", "--total", "US$5", ok=False) and "US dollars" in run("move", v, "ordered", "--charged", "US$5", ok=False)
run("move", v, "ordered", "--charged", "US$5", "--charged-currency", "usd"); assert json.loads(run("show", v))["total"] == "CA$5.00, charged US$5.00"
u = new(total="unknown", shop="Registrar")   # a price nobody posted shows blank, not $0.00
assert next(c for c in view()["orders"] if c["id"] == u)["total"] == "", "unknown total"
run("move", u, "arrived", "--total", "unknown")
assert next(c for c in view()["orders"] if c["id"] == u)["total"] == ""
# --need-by keeps the day the order must be in hand; a bad date is refused, "" clears it
d = json.loads(run("show", re.findall(r"ord_\w+", run("new", "--from-post", "p_amz", "--need-by", "2026-12-03"))[-1]))
assert d["need_by"] == "2026-12-03", d
assert "--need-by: a date" in run("move", d["id"], "waiting", "--need-by", "Thu Dec 3", ok=False)
run("move", d["id"], "waiting", "--need-by", "2026-12-04"); assert json.loads(run("show", d["id"]))["need_by"] == "2026-12-04"
run("move", d["id"], "waiting", "--need-by", ""); assert json.loads(run("show", d["id"]))["need_by"] == ""
# --need-by on an Amazon card warns for an item that can't arrive by then; quiet for one that can;
# the card is written either way, and a page with no date is named for a check by hand.
pg = lambda *v: "".join(f'<span data-csa-c-delivery-time="{x}"></span>' for x in v)
(PAGES / "B000000001.html").write_text(pg("Wednesday, December 9", "Tomorrow, December 2"))
(PAGES / "B000000002.html").write_text(pg("December 10 - 14"))
(PAGES / "B000000003.html").write_text("<html>no date here</html>")
on_time = new(url="https://www.amazon.ca/dp/B000000001", item="Balls (B000000001)", state="waiting", **{"need-by": "2026-12-03"})
ow = run("new", *sum(([k, v] for k, v in {**BASE, "--url": "https://www.amazon.ca/dp/B000000001", "--item": "Balls (B000000001)", "--state": "waiting", "--need-by": "2026-12-03"}.items()), []))
assert "earliest" not in ow and "no delivery date" not in ow, ow
lw = run("new", *sum(([k, v] for k, v in {**BASE, "--url": "https://www.amazon.ca/dp/B000000001", "--state": "waiting", "--need-by": "2026-12-03"}.items()), []),
         "--item", "Balls (B000000001)", "--item", "Tinsel (B000000002)", "--item", "Clings (B000000003)")
lid = re.findall(r"ord_\w+", lw)[-1]
assert "B000000002 earliest 2026-12-10" in lw and "B000000001 earliest" not in lw and "no delivery date read for B000000003" in lw, lw
assert json.loads(run("show", lid))["need_by"] == "2026-12-03", "the card is written despite the warning"
# the late check's fetch runs outside an agent's sandbox: a card's words pick a real Amazon shop or nothing, and a redirect can't leave it
import importlib.util, urllib.request
_s = importlib.util.spec_from_file_location("order_mod", Path(__file__).resolve().parent / "order.py"); om = importlib.util.module_from_spec(_s); _s.loader.exec_module(om)
for text, host in (("https://www.amazon.ca/dp/B000000001", "www.amazon.ca"), ("https://www.amazon.co.uk/dp/B000000001", "www.amazon.co.uk"), ("Bought on Amazon.com.", "www.amazon.com"),
                   ("B000000001", "www.amazon.ca"), ("https://amazon.evil.com/dp/B000000001", None), ("https://www.amazon.ca.evil.com/x", None), ("amazon.ca then amazon.localhost/x", None), ("amazon.co", None)):
    assert om.amazon_host(text) == host, (text, om.amazon_host(text))
_q = urllib.request.Request("https://www.amazon.ca/dp/B000000001")
assert om.SameHost().redirect_request(_q, None, 302, "", {}, "https://www.amazon.ca/x").full_url == "https://www.amazon.ca/x"
for u in ("http://127.0.0.1/x", "http://www.amazon.ca/x", "https://evil.com/x", "https://www.amazon.ca:8443/x"): assert om.SameHost().redirect_request(_q, None, 302, "", {}, u) is None, u
mw = run("move", lid, "waiting", "--need-by", "2026-12-12")   # Dec 10 now fits
assert "earliest" not in mw and "B000000003" in mw, mw
assert "earliest" not in run("move", lid, "ordered", "--need-by", "2026-12-03"), "an ordered card isn't warned"
assert "earliest" not in run("new", *sum(([k, v] for k, v in {**BASE, "--need-by": "2026-12-03"}.items()), [])), "a non-Amazon card isn't checked"
# a card ends by itself: nobody ordered it for 10 days, or its need-by day is 2 days gone, or it arrived a week ago with nothing to stock
def at(day, i):
    ENV["HIVE_ORDER_TODAY"] = day
    c = json.loads(run("show", i)); assert c["over"] == (i not in run("list")), "the list and the page agree"
    return c["over"], c["state_words"]
def put(i, state, day, **kw):
    with LEDGER.open("a") as f: f.write(json.dumps({"at": day + "T17:00:00+00:00", "id": i, "shop": "S", "items": ["x"], "amount": 100, "currency": "usd", "state": state, **kw}) + "\n")
put("ord_0000000001", "waiting", "2026-11-01")
assert at("2026-11-11", "ord_0000000001") == (False, "waiting for you") and at("2026-11-12", "ord_0000000001") == (True, "not ordered")
put("ord_0000000001", "waiting", "2026-11-12"); assert at("2026-11-13", "ord_0000000001") == (False, "waiting for you"), "a move brings it back"
put("ord_0000000002", "drafted", "2026-11-01", need_by="2026-11-03")
assert at("2026-11-05", "ord_0000000002")[0] is False and at("2026-11-06", "ord_0000000002") == (True, "not ordered")
put("ord_0000000003", "ordered", "2026-11-01", need_by="2026-11-03"); assert at("2027-02-01", "ord_0000000003") == (False, "ordered"), "money spent: it stays until it arrives"
for i in ("ord_0000000004", "ord_0000000005"): put(i, "arrived", "2026-11-01")
(state / "order-parts").mkdir(exist_ok=True); (state / "order-parts" / "ord_0000000005.csv").write_text("x")
assert at("2026-11-08", "ord_0000000004")[0] is False and at("2026-11-09", "ord_0000000004") == (True, "arrived")
assert at("2026-12-01", "ord_0000000005") == (False, "arrived"), "parts that never went into stock are still to do"
put("ord_0000000006", "waiting", "someday"); assert at("2026-12-01", "ord_0000000006")[0] is False, "a date nobody can read ends nothing"
oid = run("new", "--shop", "Stale", "--item", "x", "--total", "5", "--url", "https://example.com/", "--why", "parts about 213 more", "--state", "waiting").split()[0]
run("move", oid, "waiting", "--why", "parts about 274 more")
stale = json.loads(run("show", oid)); assert stale["why"] == "parts about 274 more" and stale["state"] == "waiting" and stale["total"] == "US$5.00", stale   # a note that went stale is put right without moving the card
# a price the order's own words call short says so beside the number, and an all-in one reads plain ("CA$20.00" on a cart that costs CA$34.50)
b4 = [*[x for kv in {**BASE, "--total": "20.00", "--currency": "cad", "--why": "20.00 CAD before tax and shipping, checked live."}.items() for x in kv], "--state", "waiting"]
out = run("new", *b4); oid = out.split()[0]; assert "will charge more" in out, out
assert json.loads(run("show", oid))["total"] == "CA$20.00 before tax and shipping" and "before tax and shipping" in run("list")
out = run("move", oid, "waiting", "--total", "34.50", "--why", "Parts 20.00, shipping 10.00, tax 4.50."); assert "will charge more" not in out, out
assert json.loads(run("show", oid))["total"] == "CA$34.50"
for why, says in (("Not picked yet. Before shipping and tax; more words.", "before shipping and tax"), ("$9 plus shipping", "plus shipping"), ("Shipping and tax are in.", ""),
                  ("Order before Tuesday", ""), ("excluding HST/shipping", "excluding HST/shipping")):
    got = json.loads(run("show", new(why=why)))["total"]; assert got == ("US$37.60 " + says).strip(), (why, got)
# new says whether hive buy could take the order: it fits, or every reason it doesn't
def fits(**kw): return run("new", *[x for kv in {**BASE, **{"--" + k: v for k, v in kw.items()}}.items() for x in kv]).split("\n", 1)[1]
good, wall = "https://www.pishop.example/cart", "https://www.digikey.example/cart"
assert "nobody has tried www.pishop.example" in fits(url=good), "an untried shop doesn't fit"
run("shop", "www.pishop.example", "reached", "product page with its price"); run("shop", "digikey.example", "refused", "a bot check")
known = json.loads((state / "buy-shops.json").read_text())
assert known["pishop.example"] == {"reached": True, "said": "product page with its price", "at": ENV["HIVE_ORDER_TODAY"]} and len(known) == 2, known
for bad in (("localhost", "reached", "x"), ("https://a.example/", "reached", "x"), ("a.example", "maybe", "x"), ("a.example", "refused", " ")): run("shop", *bad, ok=False)
FITS, UNREAD = "hive buy: fits: ask for it with hive buy ask instead of a hand-paid cart", ". The shop's own rules were not checked in the last 30 days: read its robots.txt first"
assert fits(url=good) == FITS + UNREAD
# what the shop's own rules say, saved with its day: a NO under 30 days old is a reason, a TRY isn't, and anything else reads as not checked
def rules(host="pishop.example", **kw): (state / "buy-rules.json").write_text(json.dumps({host: {"verdict": "NO", "why": "robots.txt bars its checkout (Disallow: /checkout/)", "at": "2026-11-30", **kw}}))
c50 = dict(url=good, total="50", currency="cad", why="Parts, shipping and tax, all in.")
rules(); assert fits(**c50) == "hive buy: can't take it: robots.txt bars its checkout (Disallow: /checkout/), read 2026-11-30: the person pays there"
assert "Disallow: /checkout/" in run("fit", new(**c50, state="waiting"))
rules(at="2026-11-02"); assert "can't take it: robots.txt" in fits(**c50), "29 days old still counts"
rules(verdict="TRY", why="nothing in the way was seen"); assert fits(**c50) == FITS, "a shop that bars nothing fits"
for old in (dict(at="2026-11-01"), dict(at="2026-10-01"), dict(at="2026-12-02"), dict(at="soon"), dict(at=None), dict(verdict="??"), dict(verdict=None), dict(host="pishop.other"), dict(host="notpishop.example"), dict(host="hop.example")):
    rules(**old); assert fits(**c50) == FITS + UNREAD, old
rules(verdict="TRY", at="2026-10-01"); assert fits(**c50) == FITS + UNREAD, "an old TRY is not checked either"
rules(why="a\nb " + "x" * 400); out = fits(**c50); assert "\n" not in out and "a b xx" in out and len(out) < 300, out
for junk in ("", "[]", "{", '{"pishop.example": "NO"}'): (state / "buy-rules.json").write_text(junk); assert fits(**c50) == FITS + UNREAD, junk
(state / "buy-rules.json").unlink()
for kw, says in ((dict(url=good, total="200.01"), "over the US$200.00 cap a purchase"), (dict(url=wall), "the shop refuses the browser (a bot check, "),
                 (dict(url="https://www.digikey.other/x"), "the shop refuses the browser"), (dict(url="https://pishop.other/x"), "nobody has tried pishop.other"),
                 (dict(url="https://notpishop.example/x"), "nobody has tried"), (dict(url=good, why="Parts, before shipping and tax"), "its price is before shipping and tax, not all in"),
                 (dict(url=good, total="unknown"), "no total on it")):
    out = fits(**kw); assert f"can't take it: {says}" in out.splitlines()[-1] and "fits" not in out, (kw, out)
out = fits(url=wall, total="300", why="x plus tax"); assert all(w in out for w in ("over the", "plus tax, not all in", "refuses the browser")), out
assert "hive buy:" not in run("new", *[x for kv in {**BASE, "--state": "ordered"}.items() for x in kv]), "an order already placed isn't asked about"
(state / "buy.json").write_text('{"max": 20, "month_max": 30}'); assert "over the US$20.00 cap" in fits(url=good), "the person's own cap counts"
(state / "buy.json").write_text('{"max": 100, "month_max": 30}'); assert "this month's US$30.00 cap" in fits(url=good)
(state / "buy.json").write_text('{"max": 1000, "month_max": 2000}'); assert fits(url=good, total="500").splitlines()[-1].startswith("hive buy: fits"), "500 is Link's limit itself"
out = fits(url=good, total="500.01"); assert "can't take it: over the US$500.00 Link lets an agent pay at once, whatever the cap is: the person pays there" in out, out
(state / "buy.json").unlink(); out = fits(url=good, total="608.07"); assert "Link lets an agent pay at once" in out and "cap a purchase" not in out, out
a, b, c = new(url=good, state="waiting"), new(url=wall, state="waiting"), new(url=good, state="ordered")
size = LEDGER.stat().st_size; out = run("fit")
assert re.search(rf"{a} .*\n +hive buy: fits", out) and re.search(rf"{b} .*\n +hive buy: can't", out) and c not in out, out
one = run("fit", a); assert a in one and b not in one and LEDGER.stat().st_size == size, "fit only reads"
# what the person's card was charged sits beside the card's total, with the difference
def paid(*a, **kw): i = new(**kw); return i, run("move", i, "ordered", *a), json.loads(run("show", i))["total"]
i, out, total = paid(); assert "really charged" in out and f"move {i} ordered --charged X" in out and total == "US$37.60", (out, total)
for args, says in ((("--charged", "37.60"), "US$37.60, charged the same"), (("--charged", "39.10"), "US$37.60, charged US$39.10 (US$1.50 more)"),
                   (("--charged", "30"), "US$37.60, charged US$30.00 (US$7.60 less)"), (("--charged", "52.10", "--charged-currency", "cad"), "US$37.60, charged CA$52.10")):
    i, out, total = paid(*args); assert total == says and "really charged" not in out, (args, out, total)
assert "really charged" not in run("move", i, "ordered", "--note", "seen on the statement"), "asked once, not again"
run("move", i, "shipped"); assert json.loads(run("show", i))["total"] == "US$37.60, charged CA$52.10", "later moves keep it"
assert paid("--charged", "12", total="unknown")[2] == "charged US$12.00", "a card with no total"
i = new(); run("move", i, "waiting", "--charged", "5", ok=False); run("move", i, "ordered", "--charged-currency", "cad", ok=False); run("move", i, "ordered", "--charged", "4242 4242 4242 4242", ok=False)
assert json.loads(run("show", i))["state"] != "ordered", "a refused move writes nothing"
alone = state.parent / "order.py"; alone.write_text((CORE / "order.py").read_text())   # an install without buy.py still makes the card
r = subprocess.run([sys.executable, "-I", str(alone), "new", *[x for kv in BASE.items() for x in kv]], env=ENV, capture_output=True, text=True)
assert r.returncode == 0 and r.stdout.startswith("ord_") and "hive buy isn't installed here" in r.stderr, r
print("all passed")
