#!/usr/bin/env python3
"""hive buy when Link lets the shop charge over the approved total (buffer_amount in its answers): the ask says how much more, every cap holds
the most it can come to, one that can't stand is canceled at Link, and a buffer nobody was told of at the ask leaves the card unused."""
import itertools, json, os, re, subprocess, sys, tempfile, datetime as dt
from pathlib import Path

HERE = Path(__file__).resolve().parent
tmp = Path(tempfile.mkdtemp(prefix="buybuffer-")); posts = tmp / "posts.txt"
stub = tmp / "stub"; stub.write_text(f"#!/bin/sh\necho \"ARGS $*\" >> {posts}\ncat >> {posts}\necho '--8<--' >> {posts}\necho posted\n"); stub.chmod(0o755)
ENV = {**os.environ, "HIVE_CMD": "hive", "HIVE_LINK_CLI": str(HERE / "testdata" / "fake_link_cli.py"), "HIVE_BIN": str(stub), "HIVE_NAME": "tester", "HIVE_BUY_NOWATCH": "1"}
for k in ("HIVE_BUY_NOPOST", "H2_BUY_NOPOST"): ENV.pop(k, None)
def fresh(n=itertools.count(1), **conf):
    """A ledger and a stand-in Link of their own, with these caps."""
    global state, fake
    state, fake = (tmp / f"{k}{next(n)}" for k in ("h2", "link")); state.mkdir(mode=0o700); fake.mkdir(); posts.write_text("")
    ENV.update(HIVE_BUY_MEMINFO=str(HERE / "testdata" / "meminfo"), HIVE_BUY_HOME=str(state), FAKE_LINK_DIR=str(fake)); (state / "buy.json").write_text(json.dumps(conf))
def run(*a, code=0):
    p = subprocess.run([sys.executable, "-I", str(HERE / "buy.py"), *a], env=ENV, capture_output=True, text=True)
    assert p.returncode == code, f"{a}: exit {p.returncode}, want {code}\n{p.stdout}\n{p.stderr}"
    return p.stdout + p.stderr
def link(when, **f): (fake / f"buffer_{when}").write_text(json.dumps(f))
def status(s): (fake / "status").write_text(s)
def calls(what): return [a for a in map(json.loads, (fake / "argv.jsonl").read_text().splitlines()) if a[1] == what]
def led(): return [json.loads(l) for l in (state / "buys.jsonl").read_text().splitlines()]
def add(**ev):
    with (state / "buys.jsonl").open("a") as f: f.write(json.dumps({"at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "ev": "test", **ev}) + "\n")
def said(): return [x.strip().split("\n", 1)[1] for x in posts.read_text().split("--8<--")[:-1]]
def card(body): return json.loads(body.split("```buy\n", 1)[1].split("\n```", 1)[0])
def show(i): return next(b for b in json.loads(run("list", "--all", "--json")) if b["id"] == i)
def ask(total="12.34", code=0, n=itertools.count(1)):
    out = run("ask", "--thread", "t1", "--merchant", "Test Shop", "--url", "https://shop.example/item", "--item", f"Part {next(n)}", "--amount", total, "--shipping", "2.00", "--tax", "0.34",
              "--why", "A test purchase to see what a buffer does to it.", "--test", code=code)
    return re.search(r"lsrq_\w+", out).group(), out
AUTO = {"buffer_source": "automatic"}

# --- no buffer: nothing about it anywhere, whether the fields are missing, null or 0 ---
def plain(s): return re.sub(r"lsrq_\w+|Part \d+|\d\d:\d\d UTC|\d{4}-\d\d-\d\dT[\d:+]+", "*", s)
seen = []
for f in (None, {"buffer_amount": None, "buffer_source": None}, {"buffer_amount": 0, "buffer_source": "manually_set"}, {"buffer_amount": 0}):
    fresh()
    if f is not None: link("create", **f); link("retrieve", **f)
    i, _ = ask(); assert not calls("cancel"); status("approved"); run("wait", i, "--wake"); b = show(i)
    assert b["status"] == "approved" and b["card_file"] and not {"buffer", "over"} & set(b), b
    seen.append([plain(x) for x in said()]); assert len(said()) == 2 and "Link lets" not in posts.read_text()
assert all(x == seen[0] for x in seen), seen

# --- a buffer within the caps: recorded, on the ask and its card, and again at the approval ---
fresh(); link("create", buffer_amount=62, **AUTO); link("retrieve", buffer_amount=62, **AUTO); i, _ = ask()
MORE = "Link lets the shop charge up to $0.62 more than this total, so $12.96 at most."
assert MORE in said()[0] and card(said()[0])["buffer"] == 62 and card(said()[0])["amount"] == 1234, said()[0]
assert [e.get("buffer") for e in led() if e.get("asked_from")] == [62] and not calls("cancel")
status("approved"); run("wait", i, "--wake"); assert show(i)["status"] == "approved" and MORE in said()[1] and said()[1].startswith("@tester Approved"), said()[1]
assert "hive buy card" in said()[1] and not calls("cancel")

# --- over the purchase cap, the month's, or not readable: canceled at Link, said in the thread, and the ask fails ---
fresh(max=13); link("create", buffer_amount=66, **AUTO); ask()   # 13.00 is the cap itself
for conf, f, why in (({"max": 13}, {"buffer_amount": 67}, "$13.01 is over the hive's cap of $13.00 a purchase"),
                     ({"month_max": 13}, {"buffer_amount": 67}, "over the person's monthly cap of $13.00"),
                     *(({}, x, "doesn't say how much more") for x in ({"buffer_amount": "62"}, {"buffer_amount": -1}, {"buffer_amount": True}, {"buffer_amount": 6.5}, {"buffer_amount": None, **AUTO}))):
    fresh(**conf); link("create", **f); i, out = ask(code=1); b = show(i)
    assert why in out and "canceled" in out and why in said()[0] and len(said()) == 1 and "nothing was bought" in said()[0], (f, out, said())
    assert b["status"] == "canceled" and b["revoked"] and why in b["why_cancel"] and [a[2] for a in calls("cancel")] == [i], b
    assert "approval_url" not in card(said()[0]) and "Approve or decline" not in said()[0]
    (fake / "buffer_create").unlink(); ask()   # it takes no room in the month, and holds up no other ask

# --- the most each open card can be charged counts in the month; a bought one counts its total ---
fresh(month_max=26); link("create", buffer_amount=62, **AUTO); i, _ = ask(); (fake / "buffer_create").unlink()   # 12.96 of it
def room(total, code=1): return "monthly cap" not in run("ask", "--check", "--thread", "t1", "--merchant", "S", "--url", "https://s.example/x", "--item", "x", "--amount", total, "--shipping", "0", "--tax", "0",
                                                "--why", "Checks what the month still has room for.", "--test", code=code)
assert not room("13.05"); ask("13.04"); assert not room("0.01")
add(id=i, status="done", was_approved=True, charged=1234); assert not room("0.63") and room("0.62", 0)

# --- Link won't confirm that cancel: it stays open here, holds up a second ask, and a yes in Link buys nothing ---
for how, then in itertools.product(("cancel_fail", "cancel_mute"), (True, False)):
    fresh(max=12.5); link("create", buffer_amount=62, **AUTO); (fake / how).touch(); i, out = ask(code=1); b = show(i)
    assert b["status"] == "pending_approval" and b["over"] and not b.get("approval_url") and not b.get("revoked"), b
    assert "decline it in your Link app" in said()[0] and "approval_url" not in card(said()[0]) and "couldn't be canceled" in out, said()[0]
    if then: (fake / how).unlink()
    status("approved"); run("wait", i, "--wake"); b = show(i)   # this answer names no buffer: what the ask was told still holds
    assert b["status"] == "canceled" and not list((state / "buy-cards").glob("*")) and bool(b.get("revoked")) is then, b
    assert said()[1].startswith("@tester Approved in Link, but the card was not used") and ("The card is canceled at Link." if then else "cancel it in the Link app") in said()[1], said()[1]
    assert "no live card" in run("card", i, code=1)

# --- the buffer first shows, or has grown, at the approval: the card goes unused. A smaller one is fine ---
for at, later, ok in ((None, 1, False), (62, 63, False), (62, "?", False), (62, 10, True), (62, None, True)):
    fresh()
    if at: link("create", buffer_amount=at, **AUTO)
    i, _ = ask(); status("approved")
    if later is not None: link("retrieve", buffer_amount=later, **AUTO)
    run("wait", i, "--wake"); b = show(i); assert b["was_approved"] and b["status"] == ("approved" if ok else "canceled"), (at, later, b)
    if not ok: assert "No post here had said that" in said()[-1] and b["revoked"] and not list((state / "buy-cards").glob("*")) and "only an unanswered" in run("renew", i, code=1), said()[-1]

# --- asked again: the new request is held to the same, and the old one stays free to be asked again once the cap allows it ---
fresh(max=12.5); i, _ = ask(); add(id=i, status="expired", approve_by="2026-01-01T00:00:00+00:00"); link("create", buffer_amount=62, **AUTO)
out = run("renew", i, code=1); assert "$12.96 is over the hive's cap of $12.50" in out and show(i).get("renewed_by") is None, out
(state / "buy.json").write_text("{}"); run("renew", i); assert said()[-1].startswith("Asking Link again") and MORE in said()[-1], said()[-1]

fresh(month_max=13.5); i, _ = ask(); add(id=i, approve_by="2026-01-01T00:00:00+00:00"); link("create", buffer_amount=62, **AUTO); run("renew", i)   # the lapsed one makes room for its own next ask

# --- the post that names the buffer never went out (killed before it, or the board refused it): a yes in Link buys nothing ---
SPEC = {"merchant": "Box Parts", "url": "https://shop.example/x", "item": "Part", "detail": "1 x Part", "amount": 1234, "currency": "usd", "shipping": 200, "tax": 34, "thread": "t1", "agent": "tester",
        "why": "A reason long enough to be read.", "test": True, "lines": [{"name": "Part", "quantity": 1, "unit_amount": 1000}]}
def create(first="", **more):
    """buy.create in a process of its own, after `first`: what it printed."""
    p = subprocess.run([sys.executable, "-c", f"import sys, json; sys.path.insert(0, {str(HERE)!r}); import buy\n{first}\nbuy.create(json.loads(sys.argv[1]))", json.dumps({**SPEC, **more})], env=ENV, capture_output=True, text=True)
    return p.stdout + p.stderr
def only(): return next(b for b in json.loads(run("list", "--all", "--json")) if b["id"].startswith("lsrq_"))
for how, later in itertools.product(("buy.watch = lambda b: sys.exit('killed')", "buy.post = lambda *a, **k: False"), (None, 62, 0)):
    fresh(); link("create", buffer_amount=62, **AUTO); create(how); b = only(); assert b["status"] == "pending_approval" and b["buffer"] == 62 and not b.get("buffer_told") and not said(), b
    status("approved")
    if later is not None: link("retrieve", buffer_amount=later, **AUTO)
    run("wait", b["id"], "--wake"); b = only(); assert b["status"] == "canceled" and b["revoked"] and "No post here had said that" in said()[0] and MORE in said()[0], (how, later, said())
fresh(); create("buy.post = lambda *a, **k: False"); status("approved"); run("wait", only()["id"], "--wake"); assert only()["status"] == "approved"   # with no buffer a lost post changes nothing

# --- a bigger one at the approval whose cancel fails counts at its size in the month ---
fresh(month_max=26); i, _ = ask(); status("approved"); link("retrieve", buffer_amount=62, **AUTO); (fake / "cancel_fail").touch(); run("wait", i, "--wake")
assert show(i)["buffer"] == 62 and "cancel it in the Link app" in said()[-1] and not room("13.05") and room("13.04", 0), said()[-1]

# --- link-cli is gone at the cancel: the post still goes out, and the request stays open here ---
fresh(max=12.5); link("create", buffer_amount=62, **AUTO); out = create("real = buy.revoke\ndef gone(b): buy.LINK = '/no/link-cli'; return real(b)\nbuy.revoke = gone")
assert "couldn't be canceled" in out and "decline it in your Link app" in said()[0] and only()["status"] == "pending_approval" and only()["over"], out

# --- the cancel's answer tells of a payment: the owner looks at the shop ---
fresh(max=12.5); link("create", buffer_amount=62, **AUTO); (fake / "cancel_says").write_text("succeeded"); out = create(); (fake / "cancel_says").unlink()
assert "waits for the owner" in out and only()["status"] == "check the order" and "Did this order go through" in said()[-1], (out, said())

# --- a quoted ask from the sandbox: its posts name the limit and no figure of the owner's; the ledger keeps the whole reason ---
for conf, limit, figure in (({"max": 12.5}, "the owner's limit for one purchase", "$12.50"), ({"month_max": 100}, "the owner's limit for this month", "$100"), ({"box_month_max": 12.95}, "what agents in the sandbox may ask for this month", "$12.95")):
    for unsure in (False, True):
        fresh(**{"box_month_max": 500, **conf}); add(id="lsrq_0wner", ev="ask", status="done", amount=8750, currency="usd", first_asked=dt.datetime.now(dt.timezone.utc).isoformat(), was_approved=True, merchant="Private Shop", item="x", thread="t9")
        link("create", buffer_amount=62, **AUTO)
        if unsure: (fake / "cancel_mute").touch()
        out = create(quote="q_000000000000", boxed=True); b = next(b for b in json.loads(run("list", "--all", "--json")) if b["item"] == "Part")
        if unsure: status("approved"); run("wait", b["id"], "--wake")
        text = posts.read_text(); assert len(said()) == 1 + unsure and all(f"That goes over {limit}." in x and MORE in x for x in said()), said()
        assert not [x for x in (figure, "100.46", "87.50", "cap") if x in text] and figure in b["over"] and figure in b["why_cancel"], (conf, text)

# --- a quoted ask from the sandbox is held to the owner's month for the sandbox too ---
fresh(); sys.path.insert(0, str(HERE)); os.environ.update({k: ENV[k] for k in ("HIVE_CMD", "HIVE_BUY_HOME", "HIVE_BIN")}); import buy
(state / "buy.json").write_text(json.dumps({"box_month_max": 12.95})); x = {"amount": 1234, "currency": "usd"}
assert "set for them" in buy.buffer_no({**x, "boxed": True}, 62)[0] and not any(buy.buffer_no({**x, "boxed": True}, 61)) and not any(buy.buffer_no(x, 62))
print("ok: a buffer is shown and counted, or the request is canceled; without one nothing changes")
