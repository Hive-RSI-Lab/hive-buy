#!/usr/bin/env python3
"""hive buy (modules/buy/buy.py) against a fake link-cli: buy's six rules hold in code. No approve or policy flag ever
reaches Link, the request carries the full total with shipping and tax, the card lands only in a 0600 file in a 0700 dir and never on
stdout, the ledger or the board, and the file is gone at done, decline, cancel and expiry."""
import json, os, re, stat, subprocess, sys, tempfile
from pathlib import Path

CORE = Path(__file__).resolve().parent
tmp = Path(tempfile.mkdtemp(prefix="buytest-")); fake = tmp / "fake"; fake.mkdir(); state = tmp / "h2"
posts = tmp / "posts.txt"
h2stub = tmp / "h2stub"; h2stub.write_text(f"#!/bin/sh\necho \"ARGS $*\" >> {posts}\ncat >> {posts}\necho '--8<--' >> {posts}\necho posted\n"); h2stub.chmod(0o755)
ENV = {**os.environ, "HIVE_CMD": "hive", "HIVE_BUY_ALARM_TO": "@watcher", "HIVE_BUY_ALARM_THREAD": "buy-alarms", "HIVE_LINK_CLI": str(CORE / "testdata" / "fake_link_cli.py"), "HIVE_BUY_MEMINFO": str(CORE / "testdata" / "meminfo"), "HIVE_BUY_HOME": str(state), "HIVE_BIN": str(h2stub),
       "FAKE_LINK_DIR": str(fake), "HIVE_NAME": "tester", "HIVE_BUY_NOWATCH": "1"}
ENV.pop("HIVE_BUY_NOPOST", None); ENV.pop("H2_BUY_NOPOST", None)
CARD = "4242424242424242"

def run(*a, ok=True):
    p = subprocess.run([sys.executable, "-I", str(CORE / "buy.py"), *a], env=ENV, capture_output=True, text=True)
    assert (p.returncode == 0) == ok, f"{a}: exit {p.returncode}\n{p.stdout}\n{p.stderr}"
    assert CARD not in p.stdout + p.stderr, "the card number reached the terminal"
    return p.stdout + p.stderr
def argvs(): return [json.loads(l) for l in (fake / "argv.jsonl").read_text().splitlines()] if (fake / "argv.jsonl").exists() else []
def status(s): (fake / "status").write_text(s)
ASK = ["ask", "--thread", "t1", "--merchant", "McMaster-Carr", "--url", "https://www.mcmaster.com/9056K75", "--item", "Leg tube for the Heavylift drone",
       "--detail", "1 x aluminum tube, 1 in OD x 0.065 in wall, 6061-T6, 4 ft. Enough for all four legs.", "--amount", "37.63", "--shipping", "8.50",
       "--tax", "2.13", "--why", "The drone's legs bent on the last landing; this tube is the stock size the frame drawing calls for.", "--test"]

def own():
    """The same ask for a part of its own: a second one for the same thing is refused while the first is still going (test_buy_renew.py)."""
    a = list(ASK); a[a.index("--item") + 1] += f" {len(argvs())}"; return a

# --- refusals, before Link is ever called ---
n0 = len(argvs())
assert "cap" in run(*[x if x != "37.63" else "250.00" for x in ASK], ok=False)
assert "add up" in run(*ASK, "--line", "tube;1;20.00", ok=False)
assert "--url" in run(*[x if not x.startswith("https://www.mc") else "mcmaster.com" for x in ASK], ok=False)
assert "nothing for the goods" in run(*[x if x != "8.50" else "40.00" for x in ASK], ok=False)
assert "required" in run(*[x for i, x in enumerate(ASK) if ASK[i - 1:i + 1] != ["--tax", "2.13"] and x != "--tax"], ok=False)
assert len(argvs()) == n0, "a refused ask must not reach Link"

# --- ask ---
out = run(*ASK, "--line", "tube, 4 ft;1;27.00")
create = argvs()[-1]
assert create[:2] == ["spend-request", "create"] and "--request-approval" in create and "--test" in create
for bad in ("--approve", "--use-approval-policy", "--approval-detail", "--recurring-interval", "--no-request-approval"):
    assert bad not in create, f"{bad} reached Link"
assert create[create.index("--amount") + 1] == "3763"
totals = [create[i + 1] for i, x in enumerate(create) if x == "--total"]
assert "type:total,display_text:Total,amount:3763" in totals and "type:shipping,display_text:Shipping,amount:850" in totals and "type:tax,display_text:Tax,amount:213" in totals
items = [create[i + 1] for i, x in enumerate(create) if x == "--line-item"]
assert len(items) == 1 and items[0].startswith("name:tube; 4 ft,quantity:1,unit_amount:2700"), items  # a comma would split link-cli's key:value list
ctx = create[create.index("--context") + 1]; assert len(ctx) >= 100 and "$37.63" in ctx and "shipping $8.50" in ctx
assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", create[create.index("--expires-at") + 1])
bid = re.search(r"(lsrq_\w+)\s+pending_approval", out).group(1)
body = posts.read_text().split("--8<--")[-2]
card = json.loads(body.split("```buy\n", 1)[1].split("\n```", 1)[0])
assert card["merchant"] == "McMaster-Carr" and card["amount"] == 3763 and card["status"] == "pending_approval" and card["approval_url"]
assert "Link app" in body and "@person" not in body

# --- wait: approved, the card goes to a 0600 file in a 0700 dir and nowhere else ---
status("approved")
out = run("wait", bid)
cf = state / "buy-cards" / f"{bid}.json"
assert cf.exists() and stat.S_IMODE(cf.stat().st_mode) == 0o600 and stat.S_IMODE(cf.parent.stat().st_mode) == 0o700
assert CARD in cf.read_text()
assert CARD not in (state / "buys.jsonl").read_text() and CARD not in posts.read_text()
assert "ending 4242" in posts.read_text().split("--8<--")[-2]
assert str(cf) in run("card", bid)
assert "--recording" in run("done", bid, ok=False), "done needs the recording"
assert "--receipt" in run("done", bid, "--recording", "/etc/hostname", ok=False), "done needs the receipt"
assert "--recording" in run("done", bid, "--no-recording", "x", "--receipt", "/etc/hostname", ok=False), "no way round the recording"
assert "no buy" in run("done", bid[-4:], "--recording", "/etc/hostname", "--receipt", "/etc/hostname", ok=False), "done wants the exact id"
rec = tmp / "checkout.webm"; rec.write_bytes(b"x"); rcpt = tmp / "receipt.pdf"; rcpt.write_bytes(b"x")
run("done", bid, "--recording", str(rec), "--receipt", str(rcpt), "--charged", "37.63")
assert not cf.exists(), "done must delete the card"
assert argvs()[-1][:3] == ["spend-request", "cancel", bid], "done must cancel the card at Link too"
last = posts.read_text().split("--8<--")[-2]; assert re.search(r"--file \S*/hive-buy-post-\S*/\S*-checkout\.webm", last) and re.search(r"--file \S*-receipt\.pdf", last), "recording and receipt are attached (staged in $TMPDIR)"
assert json.loads(run("show", bid))["status"] == "done"
assert "has no live card" in run("card", bid, ok=False)

# --- denied: no card file ---
status("pending_approval"); out = run(*own()); bid2 = re.search(r"(lsrq_\w+)\s+pending_approval", out).group(1)
status("denied"); run("wait", bid2)
assert not (state / "buy-cards" / f"{bid2}.json").exists() and json.loads(run("show", bid2))["status"] == "denied"
assert "Declined" in posts.read_text().split("--8<--")[-2]
# a prompt that lapsed unanswered issued no card: done must refuse it, or a buy never approved could be posted as bought
status("pending_approval"); out = run(*own()); bid2x = re.search(r"(lsrq_\w+)\s+pending_approval", out).group(1)
status("expired"); run("wait", bid2x); assert json.loads(run("show", bid2x))["status"] == "expired"
assert "without an approval" in run("done", bid2x, "--recording", str(rec), "--receipt", str(rcpt), "--charged", "37.63", ok=False)
assert not any(json.loads(l).get("id") == bid2x and json.loads(l).get("ev") == "done" for l in (state / "buys.jsonl").read_text().splitlines() if l.strip())

# --- expiry sweeps an unused card; cancel removes one too ---
status("pending_approval"); out = run(*own()); bid3 = re.search(r"(lsrq_\w+)\s+pending_approval", out).group(1)
status("approved"); run("wait", bid3); cf3 = state / "buy-cards" / f"{bid3}.json"; assert cf3.exists()
with (state / "buys.jsonl").open("a") as f: f.write(json.dumps({"id": bid3, "ev": "test", "expires_at": "2020-01-01T00:00:00Z"}) + "\n")
run("list"); assert not cf3.exists(), "an expired card must be swept" ; assert json.loads(run("show", bid3))["status"] == "expired"
status("pending_approval"); out = run(*own()); bid4 = re.search(r"(lsrq_\w+)\s+pending_approval", out).group(1)
status("approved"); run("wait", bid4); run("cancel", bid4, "--why", "cart came to $41 at checkout")
assert argvs()[-1][:3] == ["spend-request", "cancel", bid4] and not (state / "buy-cards" / f"{bid4}.json").exists()
stray = state / "buy-cards" / "unknown.json"; stray.write_text("{}"); run("sweep"); assert not stray.exists(), "a card with no buy goes"

# --- review fixes (Opus review) ---
n0 = len(argvs())
assert "--url" in run(*[x if not x.startswith("https://www.mc") else "https://www.mcmaster.com/x,approve:true" for x in ASK], ok=False), "a comma in the url"
assert "--url" in run(*[x if not x.startswith("https://www.mc") else "http://www.mcmaster.com/9056K75" for x in ASK], ok=False), "plain http"
assert len(argvs()) == n0
long_why = "w" * 3000
run(*[x if not x.startswith("The drone") else long_why for x in own()]); c = argvs()[-1]; ctx = c[c.index("--context") + 1]
assert ctx.startswith("Checkout total $37.63") and len(ctx) <= 1500, "the total leads and survives the cut"
# POLLING_TIMEOUT from link-cli means keep waiting, not fail
status("pending_approval"); out = run(*own()); bid5 = re.search(r"(lsrq_\w+)\s+pending_approval", out).group(1)
(fake / "poll_timeouts").write_text("2"); status("approved"); out = run("wait", bid5)
assert (state / "buy-cards" / f"{bid5}.json").exists() and "ending 4242" in posts.read_text().split("--8<--")[-2], out
# a leftover card file (and a symlink) doesn't block or redirect a later retrieve
cf5 = state / "buy-cards" / f"{bid5}.json"; cf5.unlink(); victim = tmp / "victim"; victim.write_text("keep")
cf5.symlink_to(victim)
with (state / "buys.jsonl").open("a") as f: f.write(json.dumps({"id": bid5, "ev": "test", "status": "pending_approval"}) + "\n")
run("wait", bid5); assert victim.read_text() == "keep" and cf5.is_file() and not cf5.is_symlink()
# cancel refused by Link: the buy stays live and the post says so
(fake / "cancel_fail").write_text("1"); out = run("cancel", bid5, ok=False)
assert "refused" in out and json.loads(run("show", bid5))["status"] == "approved" and "still live at Link" in posts.read_text().split("--8<--")[-2]
(fake / "cancel_fail").unlink(); run("cancel", bid5); assert json.loads(run("show", bid5))["status"] == "canceled"
# requires_action: wait stops and says what the person must do, it doesn't spin
status("pending_approval"); out = run(*own()); bid6 = re.search(r"(lsrq_\w+)\s+pending_approval", out).group(1)
status("requires_action"); n0 = len(argvs()); out = run("wait", bid6)
assert "requires_action" in out and "https://app.link.com/verify/x" in out and len(argvs()) - n0 == 1, out
# sweep cancels an expired card at Link, and a naive expiry time doesn't crash it
status("approved"); run("wait", bid6); cf6 = state / "buy-cards" / f"{bid6}.json"; assert cf6.exists()
with (state / "buys.jsonl").open("a") as f: f.write(json.dumps({"id": bid6, "ev": "test", "expires_at": "2020-01-01T00:00:00"}) + "\n")
run("sweep"); assert not cf6.exists() and argvs()[-1][:3] == ["spend-request", "cancel", bid6]
assert json.loads(run("show", bid6)).get("status") == "expired"

# --- a coupon: the ask is for what is paid after it, and says all three sums ---
said = lambda c, flag: [c[i + 1] for i, x in enumerate(c) if x == flag]
status("pending_approval"); plain = own(); run(*plain); p0 = argvs()[-1]
assert not any("discount" in x or "oupon" in x for x in p0) and "coupon" not in (state / "buys.jsonl").read_text(), "an ask with no coupon is as it always was"
cask = own() + ["--coupon", "NEW10; 10.00"]; n0 = len(argvs())
for c, why in (("NEW10", "want"), ("NEW10;", "want"), (";10.00", "want"), ("NEW10;0", "more than 0"), ("NEW10;ten", "must be an amount"), ("NEW10;-5", "must be an amount"), ("A;1;2", "want"),
               ("JLC balance;10.00", "free coupon"), ("Store credit;10.00", "free coupon"), ("Gift card;10.00", "free coupon")):
    assert why in run(*cask[:-1], c, ok=False), c
assert "doesn't go with --quote" in run("ask", "--thread", "t1", "--quote", "q_0123456789ab", "--why", "x" * 30, "--coupon", "NEW10;10.00", ok=False)
assert "plus the coupon minus shipping and tax is $37.00" in run(*cask, "--line", "tube;1;27.00", ok=False)
o = run(*cask, "--check"); assert "$47.63 at the checkout, less the coupon \"NEW10\" ($10.00): $37.63 to pay" in o, o
assert len(argvs()) == n0, "a refused or checked ask must not reach Link"
o = run(*cask, "--line", "tube;1;37.00"); c = argvs()[-1]; cid = re.search(r"(lsrq_\w+)\s+pending_approval", o).group(1)
assert said(c, "--amount") == ["3763"] and said(c, "--total") == ["type:subtotal,display_text:Items,amount:3700", "type:shipping,display_text:Shipping,amount:850",
    "type:tax,display_text:Tax,amount:213", "type:discount,display_text:Coupon NEW10 taken off,amount:1000", "type:total,display_text:Total,amount:3763"], c
assert "$47.63 at the checkout, less the coupon \"NEW10\" ($10.00): $37.63 to pay" in said(c, "--context")[0]
evs = [json.loads(l) for l in (state / "buys.jsonl").read_text().splitlines()]; asks = [e for e in evs if e.get("ev") == "ask" and e.get("coupon")]
assert len(asks) == 2 and all(e["coupon"] == {"name": "NEW10", "amount": 1000} and e["amount"] == 3763 for e in asks), "on the books before Link hears of it, and after"
body = posts.read_text().split("--8<--")[-2]; card = json.loads(body.split("```buy\n", 1)[1].split("\n```", 1)[0])
assert card["coupon"]["name"] == "NEW10" and card["amount"] == 3763 and "$47.63 at the checkout, less the coupon" in body, body
with (state / "buys.jsonl").open("a") as f: f.write(json.dumps({"id": cid, "ev": "test", "approve_by": "2020-01-01T00:00:00+00:00"}) + "\n")   # Link's 30 min prompt lapsed
o = run("renew", cid); c2 = [x for x in argvs() if x[1:2] == ["create"]][-1]; assert said(c2, "--total") == said(c, "--total") and said(c2, "--amount") == ["3763"], (o, c2)
run("cancel", re.search(r"(lsrq_\w+)", o).group(1)); status("approved")

# --- audit: every finished buy against the six rules ---
board = tmp / "board.jsonl"; board.write_text(json.dumps({"id": "p1", "at": "2026-01-01T00:00:00+00:00", "thread": "t1", "text": "order 1123175414631 ok"}) + "\n")
ENV["HIVE_BUY_BOARD"] = str(board)
out = run("audit")  # the flow above: one done test buy, the rest ended; its recording was never OCR-checked
assert "test buys done 1 (met 0)" in out and "breaches 0" in out and "scanned unmet" in out and "real buys done 0" in out, out
with (state / "buys.jsonl").open("a") as f: f.write(json.dumps({"id": bid, "ev": "record", "recording_exit": 0, "recording": str(rec)}) + "\n")
out = run("audit"); assert "test buys done 1 (met 1)" in out and "breaches 0" in out, out
assert all(x["conditions"]["card_gone"]["v"] == "ok" for x in json.loads(run("audit", "--json"))["buys"])
def fake_buy(i, thread="t1", test=False, charged=3763, recording_exit=0, revoked=True, status="done"):
    bid = f"lsrq_audit{i}"; evs = [{"ev": "ask", "id": bid, "status": "pending_approval", "merchant": "Digi-Key", "amount": 3763, "currency": "usd", "thread": thread, "test": test}]
    if status == "done":
        evs += [{"ev": "status", "id": bid, "status": "approved"}, {"ev": "record", "id": bid, "recording_exit": recording_exit, "recording": str(rec)},
                {"ev": "done", "id": bid, "status": "done", "recording": str(rec), "receipt": str(rcpt), "charged": charged, **({"revoked": True} if revoked else {})},
                {"ev": "posted", "id": bid, "done_post": True}]
    else: evs += [{"ev": "status", "id": bid, "status": status}]
    with (state / "buys.jsonl").open("a") as f:
        for e in evs: f.write(json.dumps({"at": "2026-11-23T20:00:00+00:00", **e}) + "\n")
    return bid
fake_buy(1); out = run("audit"); assert "real buys done 1, all six conditions met 1" in out and "breaches 0" in out, out
fake_buy(2, recording_exit=4, revoked=False); out = run("audit")
assert "met 1;" in out and "scanned unmet" in out and "card_gone unmet" in out and "breaches 0" in out, out
fake_buy(3, charged=4100); out = run("audit", ok=False); assert "total breach: charged $41.00 > approved $37.63" in out and "breaches 1" in out, out
b20 = fake_buy(20, charged=3000); out = run("audit", ok=False); assert out.count(" breach: ") == 1, out   # a lower charge with no coupon is no breach
with (state / "buys.jsonl").open("a") as f: f.write(json.dumps({"id": b20, "ev": "note", "coupon": {"name": "NEW10", "amount": 1000}}) + "\n")
out = run("audit", ok=False); assert "total breach: charged $30.00, not the approved $37.63 after the coupon" in out and "breaches 2" in out, out
(state / "buys.jsonl").write_text("".join(l + "\n" for l in (state / "buys.jsonl").read_text().splitlines() if b20 not in l))
b4 = fake_buy(4); (state / "buy-cards" / f"{b4}.json").write_text("{}"); out = run("audit", ok=False)
assert "card_gone breach" in out and "breaches 2" in out, out
(state / "buy-cards" / f"{b4}.json").unlink()
with board.open("a") as f: f.write(json.dumps({"id": "p2", "at": "2026-11-23T21:00:00+00:00", "thread": "t9", "text": "used 4539 1488 0343 6467 at checkout"}) + "\n")
fake_buy(5, thread="t9"); out = run("audit", ok=False); assert "no_leak breach: a card number ending 6467 in the ledger or thread t9" in out, out
# the person's own post (the web app adds their email) is not a contact leak; the same words from an agent are
cfile = tmp / "contact.json"; cfile.write_text(json.dumps({"email": "pat.q@example.org", "phone": "4155550123", "name": "Pat Quist",
    "address": {"line1": "1 Example St", "city": "Springfield", "state": "NY", "postal_code": "10001", "country": "US"}})); cfile.chmod(0o600)
with (state / "buys.jsonl").open("a") as f: f.write(json.dumps({"at": "2026-11-23T20:00:00+00:00", "ev": "record", "id": "lsrq_audit8", "contact": str(cfile)}) + "\n")
with board.open("a") as f: f.write(json.dumps({"id": "p3", "at": "2026-11-23T21:00:00+00:00", "thread": "t10", "from": "person", "text": "@x (from pat.q@example.org, web app) go"}) + "\n")
fake_buy(8, thread="t10"); out = run("audit", "--json", ok=False)
assert next(x for x in json.loads(out)["buys"] if x["id"] == "lsrq_audit8")["conditions"]["no_leak"]["v"] == "ok", out
with board.open("a") as f: f.write(json.dumps({"id": "p4", "at": "2026-11-23T21:01:00+00:00", "thread": "t10", "from": "a1", "text": "shipping to pat.q@example.org"}) + "\n")
out = run("audit", "--json", ok=False)
assert next(x for x in json.loads(out)["buys"] if x["id"] == "lsrq_audit8")["conditions"]["no_leak"]["v"] == "breach", out
# an account label the starter prints ("on account patquist") is the hive's own, not a leak; the name written out still is
ENV["HIVE_BUY_ACCOUNTS"] = "patquist:cc0"
with board.open("a") as f: f.write(json.dumps({"id": "p5", "at": "2026-11-23T21:02:00+00:00", "thread": "t11", "from": "starter", "text": "`a1` stopped at a usage limit on account patquist."}) + "\n")
with (state / "buys.jsonl").open("a") as f: f.write(json.dumps({"at": "2026-11-23T20:00:00+00:00", "ev": "record", "id": "lsrq_audit9", "contact": str(cfile)}) + "\n")
fake_buy(9, thread="t11"); out = run("audit", "--json", ok=False)
assert next(x for x in json.loads(out)["buys"] if x["id"] == "lsrq_audit9")["conditions"]["no_leak"]["v"] == "ok", out
with board.open("a") as f: f.write(json.dumps({"id": "p6", "at": "2026-11-23T21:03:00+00:00", "thread": "t11", "from": "a1", "text": "ship to Pat Quist"}) + "\n")
out = run("audit", "--json", ok=False)
assert next(x for x in json.loads(out)["buys"] if x["id"] == "lsrq_audit9")["conditions"]["no_leak"]["v"] == "breach", out
b6 = fake_buy(6, status="canceled"); (state / "buy-cards" / f"{b6}.json").write_text("{}"); out = run("audit", ok=False)
assert re.search(r"audit6\s+canceled .*card_gone breach", out), out
(state / "buy-cards" / f"{b6}.json").unlink()
with (state / "buys.jsonl").open("a") as f: f.write(json.dumps({"id": "lsrq_audit7", "ev": "done", "status": "done", "charged": 100, "amount": 3763, "thread": "t1",
                                                                "recording": str(rec), "receipt": str(rcpt), "revoked": True}) + "\n")
out = run("audit", ok=False); assert "link_approved breach" in out, "a done buy with no approval from Link is a breach"

# --- the sweep raises each breach once, in the buy's thread, for BUY_ALARM_TO ---
(state / "buy-cards" / "lsrq_audit4.json").write_text("{}")  # a card file a done buy left behind
n = posts.read_text().count("--8<--"); out = run("sweep")
alerts = [x for x in posts.read_text().split("--8<--")[n:] if "hive buy audit:" in x]
assert "breach raised for" in out and alerts and all("@watcher" in x and "--as buy" in x for x in alerts), out
assert any("lsrq_audit3" in x and "total: charged $41.00" in x for x in alerts) and any("lsrq_audit4" in x and "card_gone" in x for x in alerts), alerts
assert not any("lsrq_audit1 " in x for x in alerts), "a clean buy raises nothing"
assert not (state / "buy-cards" / "lsrq_audit4.json").exists(), "the sweep still deletes the leftover card after raising it"
n = posts.read_text().count("--8<--"); out = run("sweep"); assert "breach raised" not in out and posts.read_text().count("--8<--") == n, "raised once, not every 10 min"
# a new cause under a condition already raised is raised too (2026-12-02: a card number posted in the thread after the condition's
# first alarm stayed silent), once
prior = [json.loads(l) for l in (state / "buys.jsonl").read_text().splitlines() if '"alert"' in l and "lsrq_audit3" in l][-1]["alerted"]
with (state / "buys.jsonl").open("a") as f:  # its no_leak raised before, ledger style of then (the bare condition), for another cause
    f.write(json.dumps({"id": "lsrq_audit3", "ev": "alert", "alerted": prior + ["no_leak"]}) + "\n")
    f.write(json.dumps({"id": "lsrq_audit3", "ev": "note", "text": "card 4242 4242 4242 4242"}) + "\n")
n = posts.read_text().count("--8<--"); out = run("sweep"); new = [x for x in posts.read_text().split("--8<--")[n:] if "hive buy audit:" in x]
assert len(new) == 1 and "lsrq_audit3" in new[0] and "no_leak: a card number ending 4242" in new[0] and "total:" not in new[0], (out, new)
n = posts.read_text().count("--8<--"); out = run("sweep"); assert "breach raised" not in out and posts.read_text().count("--8<--") == n, "a cause is raised once"
# --- the sign-in watch: once a day the sweep reads Link's auth status and posts a lapse once, with no @person ---
import datetime as _dt
watch = state / "buy-signin.json"; yday = (_dt.datetime.now(_dt.timezone.utc).date() - _dt.timedelta(days=1)).isoformat()
authn = lambda: sum(1 for x in argvs() if x[:2] == ["auth", "status"])
sign = lambda n: [x for x in posts.read_text().split("--8<--")[n:] if "sign-in watch" in x]
assert json.loads(watch.read_text())["signed"] is True, "the first sweep today read the sign-in"
n, k = posts.read_text().count("--8<--"), authn(); run("sweep"); assert authn() == k, "read once a day, not every 10 min"
(fake / "signed_out").write_text("1"); watch.write_text(json.dumps({"day": yday, "signed": True}))
out = run("sweep"); new = [x for x in sign(n) if "sign-in watch" in x]
assert len(new) == 1 and "not signed in" in out and "Settings › Buying" in new[0] and "--thread buy-alarms --as buy" in new[0] and "@person" not in new[0], (out, new)
n = posts.read_text().count("--8<--"); run("sweep"); assert sign(n) == [], "a second run the same day posts nothing"
w = json.loads(watch.read_text()); watch.write_text(json.dumps({**w, "day": yday})); run("sweep")
assert sign(n) == [] and authn() == k + 2, "still lapsed the next day: read again, but one post per lapse"
(fake / "signed_out").unlink(); w = json.loads(watch.read_text()); watch.write_text(json.dumps({**w, "day": yday})); run("sweep")
assert sign(n) == [] and json.loads(watch.read_text()) == {"day": _dt.datetime.now(_dt.timezone.utc).date().isoformat(), "signed": True}, "signed in: nothing posted"
(fake / "signed_out").write_text("1"); watch.write_text(json.dumps({"day": yday, "signed": True})); run("sweep")
assert len([x for x in sign(n) if "sign-in watch" in x]) == 1, "a new lapse after a sign-in posts again"
(fake / "signed_out").unlink()
# --- the guard in link() itself ---
sys.path.insert(0, str(CORE)); os.environ.update(ENV); import buy
for bad in (["spend-request", "create", "--approve"], ["spend-request", "create", "--useApprovalPolicy"], ["spend-request", "create", "--use_approval_policy=1"],
            ["spend-request", "create", "--Recurring-Interval", "month"], ["spend-request", "create", "--force"], ["approval-policy", "set"],
            ["auth", "login"], ["spend-request", "update", "x"]):
    try: buy.link(*bad); raise AssertionError(f"{bad} passed")
    except SystemExit as e: assert "refusing" in str(e), bad
assert not buy.forbidden("--request-approval") and not buy.forbidden("--test")
assert buy.card_numbers("4242 4242 4242 4242 and 4000-0566-5566-5556") == ["4242", "5556"] and buy.card_numbers("1123175414631 1700000000000 4242424242424241") == [] \
    and buy.card_numbers("4242 4242 4242 4242 and 4000-0566-5566-5556", public_ok=True) == [] \
    and buy.card_numbers("4242 4242 4242 4242 4539 1488 0343 6467", public_ok=True) == ["6467"]
seen_c = []; buy.scan_files = lambda files, card=None, contact=None: seen_c.append(contact) or 3; bad = buy.audit_one("lsrq_audit2", buy.buys()["lsrq_audit2"], buy.events(), scan=True)
assert bad["scanned"][0] == "breach" and buy.events()[-1] == {**buy.events()[-1], "ev": "scan", "scan_exit": 3}
assert seen_c == [buy.CONTACT], seen_c  # the audit scans for the contact file too (the record event's, else the default)
buy.scan_files = lambda files, card=None, contact=None: 0; assert buy.audit_one("lsrq_audit2", buy.buys()["lsrq_audit2"], buy.events(), scan=True)["scanned"][0] == "breach", "a scan that once found a card stays a breach"
for a in argvs(): assert not set(a) & set(buy.FORBIDDEN), a
# --- a link-cli this file wasn't tested with: setup warns and no real ask goes on; a practice one does ---
import datetime as dt
ENV["HIVE_BUY_HOME"] = str(tmp / "h2ver"); cmp = tmp / "cmp.json"; cmp.write_text(json.dumps({"why": "Cheapest all in, in stock, and arrives soonest of the two.", "shops": [
    {"name": n, "url": u, "total": t, "shipping": "8.50", "stock": "in stock", "arrives": "Dec 30", "pays": "link", "quoted": dt.date.today().isoformat()} for n, u, t in
    (("McMaster-Carr", "https://www.mcmaster.com/9056K75", "37.63"), ("Far Shop", "https://far.example/item", "45.00"))]}))
real = [x for x in own() if x != "--test"] + ["--shops", str(cmp)]; n0 = len(argvs()); ver = fake / "version"
for v, said_so in (("9.9.9", "this link-cli is 9.9.9"), ("1.6.0-beta.1", "this link-cli is 1.6.0-beta.1"), ("", "didn't say which version"), ("link-cli 1.6.0 or so", "didn't say which version")):
    ver.write_text(v); o = run("setup"); assert "WARNING" in o and said_so in o and "link-cli@1.6.0" in o, o
    for more in (["--check"], []): o = run(*real, *more, ok=False); assert said_so in o and "tested with 1.6.0" in o and "LINK_TESTED" in o, o
    assert "passes every refusal a test ask makes" in run(*own(), "--check"), v
assert not [a for a in argvs()[n0:] if a[:1] == ["spend-request"]], "a refused ask must not reach Link"
for v in ("1.6.0", None):   # None: the stand-in's own answer
    ver.write_text(v) if v else ver.unlink(); o = run("setup"); assert "1.6.0 (tested)" in o and "WARNING" not in o, o
    assert "passes every refusal a real ask makes" in run(*real, "--check")
import shutil; shutil.rmtree(tmp, ignore_errors=True)
print("ok")
