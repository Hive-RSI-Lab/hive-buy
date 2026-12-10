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
    return run("new", *[x for kv in a.items() for x in kv], ok=ok)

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
assert (c["shop"], c["total"], c["state"], c["host"], c["agent"], c["thread"]) == ("Parts Shop", "$37.60", "drafted", "shop.example.com", "tester", "t1"), c
STATES = ["drafted", "quoted", "waiting", "ordered", "shipped", "arrived", "stocked", "returned"]
for s in STATES[1:]:
    extra = ["--tracking", "1Z999AA10123456784"] if s == "shipped" else ["--total", "39.10"] if s == "quoted" else []
    run("move", oid, s, *extra)
    c = view()["orders"][0]
    assert c["state"] == s and c["total"] == "$39.10" and c["items"] == ["USB-C cable"], c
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
want = {"lsrq_asked": ("waiting", "$12.50"), "lsrq_appr": ("approved", "$20.00"), "lsrq_done": ("ordered", "$49.00"), "lsrq_canc": ("cancelled", "$7.00")}
assert {k: (c["state"], c["total"]) for k, c in got.items()} == want, got
assert got["lsrq_asked"]["host"] == "app.link.com" and got["lsrq_appr"]["host"] == "shop.example.com", got
assert got["lsrq_asked"]["items"] == ["Board lsrq_asked x2"] and "$49.85 was approved" in got["lsrq_done"]["note"], got
assert [h["state"] for h in got["lsrq_done"]["history"]] == ["waiting", "approved", "ordered"] and "4242" not in json.dumps(got) and "card" not in json.dumps(got["lsrq_appr"]["history"])
assert "lsrq_canc" not in run("list") and "lsrq_done" in run("list") and json.loads(run("show", "lsrq_done"))["source"] == "buy"
assert "hive buy" in run("move", "lsrq_done", "arrived", ok=False)
with BUYS.open("a") as f: f.write("".join(json.dumps(e) + "\n" for e in [ask("lsrq_test", 3763, test=True), at("lsrq_test", "done")]))
before = BUYS.read_bytes(); tc = {c["id"]: c for c in view()["orders"]}["lsrq_test"]
assert tc["test"] is True and tc["state"] == "ordered" and "no real money" in tc["note"], tc   # a Link test-mode buy: shown as finished, never as an open order
assert "lsrq_test" not in run("list") and "lsrq_test" in run("list", "--all") and got["lsrq_done"]["test"] is False
assert not LEDGER.exists() and BUYS.read_bytes() == before, "a buy was copied or changed"
with BUYS.open("a") as f: f.write("".join(json.dumps(e) + "\n" for e in [at("lsrq_asked", "expired", renewed_by="lsrq_new"), ask("lsrq_new", 1250), at("lsrq_ghost", "approved"),
                                   ask("lsrq_bad", 100, approval_url="https://evil.example.com/x", url="javascript:alert(1)")]))
got = {c["id"]: c for c in view()["orders"]}
assert "lsrq_asked" not in got and "lsrq_ghost" not in got and got["lsrq_new"]["state"] == "waiting" and got["lsrq_bad"]["url"] == "", got
oid = new(); assert len(view()["orders"]) == 7 and view()["orders"][0]["source"] == "order"
# a card with a parts list is received into stock when it arrives; a failed receipt leaves it arrived
fake = state / "receive.py"; flag = state / "fail"
fake.write_text(f"import sys, os\nif os.path.exists({str(flag)!r}): sys.exit('InvenTree is down')\nprint('PO-0001:', open(sys.argv[2]).read().count('C'), 'seen')\n")
ENV["HIVE_ORDER_RECEIVE"] = str(fake)
parts = state / "buy.csv"; parts.write_text("LCSC Part Number,Quantity\nC14663,12\n")
run("new", *[x for kv in BASE.items() for x in kv], "--parts", str(state / "none.csv"), ok=False)
oid = run("new", *[x for kv in BASE.items() for x in kv], "--parts", str(parts))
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
         ("p_none", "t4", "No order here, just talk.")]
(state.parent / "board.jsonl").write_text("".join(json.dumps({"id": i, "thread": t, "from": "a1b2c", "text": x}) + "\n" for i, t, x in posts))
def filled(pid, *more): return json.loads(run("new", "--from-post", pid, "--dry", *more).rsplit("\n}", 1)[0] + "\n}")
f = filled("p_jlc")
assert (f["shop"], f["url"], f["total"], f["currency"], f["thread"], f["state"], f["items"]) == ("JLCPCB", "https://cart.jlcpcb.com/shopcart/cart", "1133.09", "usd", "jq", "waiting", ["Core", "Ultra"]), f
f = filled("p_amz")
assert (f["shop"], f["url"], f["total"], f["currency"], f["items"]) == ("Amazon.ca", "https://www.amazon.ca/dp/B012345670", "48.57", "cad", ["Ball set", "Star topper"]), f
f = filled("p_list")
assert (f["shop"], f["total"], f["currency"], f["items"]) == ("Mouser", "5.30", "cad", ["Cable $4.10", "Header $1.20"]), f
f = filled("p_list", "--total", "6.00", "--shop", "Mouser CA"); assert (f["total"], f["shop"]) == ("6.00", "Mouser CA"), "a field passed wins over the guess"
assert "couldn't tell" in run("new", "--from-post", "p_none", ok=False) and "no post" in run("new", "--from-post", "p_gone", ok=False)
n = len(view()["orders"]); import re; oid = re.findall(r"ord_\w+", run("new", "--from-post", "p_amz"))[-1]
c = json.loads(run("show", oid)); assert len(view()["orders"]) == n + 1 and (c["state"], c["thread"], c["total"]) == ("waiting", "xmas", "CA$48.57"), c
assert "new needs" in run("new", "--shop", "X", ok=False)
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
mw = run("move", lid, "waiting", "--need-by", "2026-12-12")   # Dec 10 now fits
assert "earliest" not in mw and "B000000003" in mw, mw
assert "earliest" not in run("move", lid, "ordered", "--need-by", "2026-12-03"), "an ordered card isn't warned"
assert "earliest" not in run("new", *sum(([k, v] for k, v in {**BASE, "--need-by": "2026-12-03"}.items()), [])), "a non-Amazon card isn't checked"
print("all passed")
