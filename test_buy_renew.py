#!/usr/bin/env python3
"""hive buy's watcher and renew: ask starts a detached watcher so the agent can end its
turn, the watcher's answer post @-names the agent, and an ask Link let lapse can be sent again with the same cart for 24 h, never changed."""
import itertools, json, os, re, subprocess, sys, tempfile, time, datetime as dt
from pathlib import Path

CORE = Path(__file__).resolve().parent
tmp = Path(tempfile.mkdtemp(prefix="buyrenew-")); fake = tmp / "fake"; fake.mkdir(); state = tmp / "h2"
posts = tmp / "posts.txt"
h2stub = tmp / "h2stub"; h2stub.write_text(f"#!/bin/sh\necho \"ARGS $*\" >> {posts}\ncat >> {posts}\necho '--8<--' >> {posts}\necho posted\n"); h2stub.chmod(0o755)
ENV = {**os.environ, "HIVE_CMD": "hive", "HIVE_LINK_CLI": str(CORE / "testdata" / "fake_link_cli.py"), "HIVE_BUY_MEMINFO": str(CORE / "testdata" / "meminfo"), "HIVE_BUY_HOME": str(state), "HIVE_BIN": str(h2stub),
       "FAKE_LINK_DIR": str(fake), "HIVE_NAME": "tester", "HIVE_BUY_NOWATCH": "1"}
ENV.pop("HIVE_BUY_NOPOST", None); ENV.pop("H2_BUY_NOPOST", None)

def run(*a, ok=True, env=None):
    p = subprocess.run([sys.executable, "-I", str(CORE / "buy.py"), *a], env=env or ENV, capture_output=True, text=True)
    assert (p.returncode == 0) == ok, f"{a}: exit {p.returncode}\n{p.stdout}\n{p.stderr}"
    return p.stdout + p.stderr
def argvs(): return [json.loads(l) for l in (fake / "argv.jsonl").read_text().splitlines()]
def creates(): return [a for a in argvs() if a[:2] == ["spend-request", "create"]]
def status(s): (fake / "status").write_text(s)
def last_post(): return posts.read_text().split("--8<--")[-2].strip().split("\n", 1)[1]
def card(body): return json.loads(body.split("```buy\n", 1)[1].split("\n```", 1)[0])
def ledger_add(**ev):
    with (state / "buys.jsonl").open("a") as f: f.write(json.dumps({"at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "ev": "test", **ev}) + "\n")
def ago(**kw): return (dt.datetime.now(dt.timezone.utc) - dt.timedelta(**kw)).isoformat(timespec="seconds")
def strip_volatile(a):  # the create argv minus the expiry, which is now + 3 h each time
    a = list(a); i = a.index("--expires-at"); del a[i:i + 2]
    if "--nonce" in a: i = a.index("--nonce"); del a[i:i + 2]   # a fresh callback nonce each time
    return a
ASK = ["ask", "--thread", "t1", "--merchant", "Test Shop", "--url", "https://shop.example/item", "--item", "Test part",
       "--amount", "12.34", "--shipping", "2.00", "--tax", "0.34", "--line", "part;2;5.00", "--why", "A test purchase so the watcher path is exercised end to end.", "--test"]

# --- ask: the card carries renew_until, 24 h out; with no watcher the agent is told to wait itself ---
def own(n=itertools.count(1)):
    """The ask for a thing of its own: a renew is refused beside another open or bought request for the same thing."""
    a = list(ASK); a[a.index("--item") + 1] += f" {next(n)}"; return a
out = run(*own()); bid = re.search(r"(lsrq_\w+)\s+pending_approval", out).group(1)
assert "hive buy wait" in out
c = card(last_post()); ru = dt.datetime.fromisoformat(c["renew_until"])
assert abs((ru - dt.datetime.now(dt.timezone.utc)).total_seconds() - 24 * 3600) < 120, c["renew_until"]
assert "Ask Link again" not in last_post() and "until" in last_post()

# --- renew refused while Link's 30 min still run, and for a buy that was answered ---
assert "still waiting" in run("renew", bid, ok=False)
n = len(creates())

# --- the prompt lapsed: renew sends the identical cart and links the two ---
ledger_add(id=bid, status="expired", approve_by=ago(minutes=1), walk_cart={"v": 1, "at": ["#place"]})
out = run("renew", bid); nid = re.search(r"(lsrq_\w+)\s+pending_approval", out).group(1)
assert nid != bid and len(creates()) == n + 1
assert "approve: https://app.link.com/" in out, out   # the card opens the new prompt's page in the same tap
assert strip_volatile(creates()[-1]) == strip_volatile(creates()[-2]), "a renew must send exactly the same request"
assert any(x["id"] == nid and x.get("walk_cart") == {"v": 1, "at": ["#place"]} for x in map(json.loads, (state / "buys.jsonl").read_text().splitlines())), "the cart its checkout is held to goes along"
body = last_post(); nc = card(body)
assert body.startswith("Asking Link again") and nc["renews"] == bid and nc["renew_until"] == c["renew_until"] and nc["agent"] == "tester"
assert nc["amount"] == 1234 and nc["lines"] == c["lines"]
assert "already" in run("renew", bid, ok=False)
assert json.loads(run("show", bid).split("\n", 0)[0] if False else run("show", bid))["renewed_by"] == nid

# --- an answered buy is not renewable ---
status("denied"); run("wait", nid, "--wake")
assert last_post().startswith("@tester Declined"), last_post()[:80]
assert "only an unanswered" in run("renew", nid, ok=False)

# --- past 24 h: no renew ---
status("pending_approval"); out = run(*own()); old = re.search(r"(lsrq_\w+)\s+pending_approval", out).group(1)
ledger_add(id=old, status="expired", approve_by=ago(hours=25), renew_until=ago(hours=1))
assert "past its 24 h" in run("renew", old, ok=False)

# --- the watcher, in wake mode: approved posts @agent with the card command; a lapse posts the renew note without waking ---
status("pending_approval"); out = run(*own()); w = re.search(r"(lsrq_\w+)\s+pending_approval", out).group(1)
status("approved"); run("wait", w, "--wake")
assert "ARGS post --thread t1 --as buy" in posts.read_text().split("--8<--")[-2]
p = last_post(); assert p.startswith("@tester Approved") and f"hive buy card {w}" in p and "4242424242424242" not in posts.read_text()
status("pending_approval"); out = run(*own()); x = re.search(r"(lsrq_\w+)\s+pending_approval", out).group(1)
status("expired"); run("wait", x, "--wake")
p = last_post(); assert "Ask Link again" in p and "@tester" not in p.replace("`tester`", ""), p[:200]
# a renewed request's old watcher stays quiet
status("pending_approval"); out = run(*own()); y = re.search(r"(lsrq_\w+)\s+pending_approval", out).group(1)
ledger_add(id=y, renewed_by="pending"); k = len(posts.read_text()); status("canceled"); run("wait", y, "--wake")
assert len(posts.read_text()) == k, "the old watcher posted after a renew"
ledger_add(id=y, renewed_by=None)

# --- ask starts a real detached watcher; a plain wait then follows the ledger instead of polling Link twice ---
status("pending_approval"); env = {**ENV}; env.pop("HIVE_BUY_NOWATCH"); env.pop("H2_BUY_NOWATCH", None)
out = run(*own(), env=env); z = re.search(r"(lsrq_\w+)\s+pending_approval", out).group(1)
assert "end your turn" in out and "@tester" in out
pid = json.loads(run("show", z)).get("pid") or [json.loads(l) for l in (state / "buys.jsonl").read_text().splitlines() if '"watch"' in l][-1]["pid"]
assert z in Path(f"/proc/{pid}/cmdline").read_bytes().decode()
assert os.getsid(pid) != os.getsid(0), "the watcher must outlive the agent's session"
status("denied")
t0 = time.time(); out = run("wait", z, "--timeout", "60", env=env)
assert "denied" in out and time.time() - t0 < 40, out
for _ in range(100):
    if not Path(f"/proc/{pid}").exists() or "zombie" in Path(f"/proc/{pid}/status").read_text().lower() or " Z " in Path(f"/proc/{pid}/stat").read_text(): break
    time.sleep(0.2)
assert last_post().startswith("@tester Declined")
retrieves = [a for a in argvs() if a[:2] == ["spend-request", "retrieve"] and a[2] == z]
assert retrieves, "the watcher never asked Link"

# --- a lapsed ask from the sandbox gives its room in the owner's sandbox month back, so renew checks that month again (box_month_max) ---
state = tmp / "h2box"; state.mkdir(mode=0o700); ENV = {**ENV, "HIVE_BUY_HOME": str(state)}; status("pending_approval")
def conf(**k): (state / "buy.json").write_text(json.dumps(k))
def boxed(amount, **ev):   # an ask of that many dollars as core/buybox.py leaves it, each from an agent of its own
    a = own(); a[a.index("--amount") + 1] = f"{amount}.00"; a[a.index("--line") + 1] = f"part;1;{amount - 2.34:.2f}"
    i = re.search(r"(lsrq_\w+)\s+pending_approval", run(*a)).group(1); ledger_add(id=i, **{"boxed": True, "quote": "q" + i[-6:], "agent": "a" + i[-6:], **ev}); return i
LAPSED = {"status": "expired", "approve_by": ago(minutes=1)}
conf(box_month_max=60)
a1 = boxed(40, **LAPSED); b1 = boxed(40); n = len(creates())
out = run("renew", a1, ok=False); assert "agents in the sandbox" in out and "$80.00" in out and "$60.00" in out, out
assert len(creates()) == n and json.loads(run("show", a1)).get("renewed_by") is None, "nothing went to Link, and it can be tried again"
ledger_add(id=b1, status="canceled")
nid = re.search(r"(lsrq_\w+)\s+pending_approval", run("renew", a1)).group(1)
nb = [r for l in (state / "buys.jsonl").read_text().splitlines() if (r := json.loads(l)).get("id") == nid][0]; assert nb.get("boxed") is True and nb["amount"] == 4000, nb   # so it counts in the sandbox's month too
c1 = boxed(30, **LAPSED); assert "agents in the sandbox" in run("renew", c1, ok=False), "the renewed one counts"
d1 = boxed(20, **LAPSED); run("renew", d1)   # 40 + 20 is the limit itself
ledger_add(id=nid, status="expired", was_approved=True); e1 = boxed(10, **LAPSED)
assert "agents in the sandbox" in run("renew", e1, ok=False), "one Link ever approved stays on the month"
for v in ({}, {"box_month_max": 0}, {"box_month_max": "100"}, {"box_month_max": True}):
    conf(**v); assert "agents in the sandbox" in run("renew", e1, ok=False), v
out = run(*own()); o = re.search(r"(lsrq_\w+)\s+pending_approval", out).group(1); ledger_add(id=o, **LAPSED); run("renew", o)   # an ask from outside the sandbox has no such limit
# no ask from the sandbox fits in between: renew holds the lock core/buybox.py takes for one
conf(box_month_max=100); (state / "buy-locks").mkdir(exist_ok=True)
with (state / "buy-locks" / "box-ask.lock").open("w") as f:
    import fcntl; fcntl.flock(f, fcntl.LOCK_EX); t0 = time.time()
    assert "right now" in run("renew", e1, ok=False) and time.time() - t0 < 30
with_open = boxed(5, agent="a" + e1[-6:]); n = len(creates())   # its agent has asked for something else since: never two open for one agent
assert "one at a time" in run("renew", e1, ok=False) and len(creates()) == n and json.loads(run("show", e1)).get("renewed_by") is None
# Link won't cancel the lapsed request: no second one while the first can still be approved, and it can be tried again
out = run(*own()); w = re.search(r"(lsrq_\w+)\s+pending_approval", out).group(1); ledger_add(id=w, approve_by=ago(minutes=1)); n = len(creates())
status("pending_approval"); (fake / "cancel_fail").touch()
out = run("renew", w, ok=False); assert "would not cancel" in out and "pending_approval" in out and len(creates()) == n, out
assert json.loads(run("show", w)).get("renewed_by") is None
status("denied"); assert "declined" in run("renew", w, ok=False) and len(creates()) == n and json.loads(run("show", w))["status"] == "denied"
status("pending_approval"); w = re.search(r"(lsrq_\w+)\s+pending_approval", run(*own())).group(1); ledger_add(id=w, approve_by=ago(minutes=1)); n = len(creates())
status("expired"); run("renew", w); assert len(creates()) == n + 1   # it had ended by itself: refusing to cancel it is no obstacle
status("pending_approval"); (fake / "cancel_fail").unlink()
# Link refuses a cancel: its words stay off the board for a buy from the sandbox, and are posted for any other
(fake / "cancel_fail").touch()
run("cancel", with_open, ok=False); p = last_post(); assert "but Link refused (its reason is kept" in p and "cannot cancel" not in p, p
out = run(*own()); o = re.search(r"(lsrq_\w+)\s+pending_approval", out).group(1); run("cancel", o, ok=False); assert "cannot cancel" in last_post(), last_post()
(fake / "cancel_fail").unlink(); run("cancel", with_open); run("renew", e1)
# --- one buy, one open request: a renew that Link never answered, one that died halfway, and an ask for the same thing since ---
state = tmp / "h2once"; state.mkdir(mode=0o700); ENV = {**ENV, "HIVE_BUY_HOME": str(state)}; status("pending_approval")
def lapsed(item):
    a = list(ASK); a[a.index("--item") + 1] = item; i = re.search(r"(lsrq_\w+)\s+pending_approval", run(*a)).group(1); ledger_add(id=i, **LAPSED); return i, a
def shown(i): return json.loads(run("show", i))
g, _ = lapsed("Thing g"); (fake / "no_answer").touch(); assert "may have the request" in run("renew", g, ok=False); (fake / "no_answer").unlink(); n = len(creates())
assert shown(g)["renewed_by"] == "pending" and "may have that request" in run("renew", g, ok=False) and len(creates()) == n, "Link may have it: no second one beside it"
kid = [json.loads(l)["id"] for l in (state / "buys.jsonl").read_text().splitlines() if f'"renews": "{g}"' in l][-1]; assert kid.startswith("ask_"), kid
ledger_add(id=kid, approve_by=ago(minutes=11)); run("sweep"); run("renew", g); assert len(creates()) == n + 1   # its prompt has lapsed: nothing is left to approve
assert shown(g)["renewed_by"].startswith("lsrq_") and "already" in run("renew", g, ok=False)
g, _ = lapsed("Thing h"); (fake / "refuse").touch(); assert "refused" in run("renew", g, ok=False); (fake / "refuse").unlink(); assert shown(g).get("renewed_by") is None; run("renew", g)
# a renew that died: just after its mark (busy at first, free 10 min on), and with its new ask at Link but not yet noted on the old one
g, _ = lapsed("Thing i"); ledger_add(id=g, renewed_by="pending", renewing_at=ago(minutes=1)); assert "being asked again" in run("renew", g, ok=False)
ledger_add(id=g, renewing_at=ago(minutes=11)); run("renew", g); k = shown(g)["renewed_by"]
ledger_add(id=g, renewed_by="pending", renewing_at=ago(hours=1)); n = len(creates()); assert f"already asked again as {k}" in run("renew", g, ok=False) and len(creates()) == n
# its agent asked for the same thing since: no second request while that one is open, or once it was approved; a declined one is no obstacle
for ev, stops in (({"status": "pending_approval"}, True), ({"status": "done", "was_approved": True}, True), ({"status": "denied"}, False)):
    g, a = lapsed(f"Thing {ev['status']}"); ledger_add(id=g, first_asked=ago(minutes=40)); o = re.search(r"(lsrq_\w+)\s+pending_approval", run(*a)).group(1); ledger_add(id=o, **ev); n = len(creates())
    out = run("renew", g, ok=not stops); assert (f"{o} asks for the same thing" in out) == stops and len(creates()) == n + (not stops), out
# two of them lapsed: only one is asked again, whichever was first, and not both at once (one case and spacing aside, it is the same thing)
def pair(item, other):
    g, _ = lapsed(item); ledger_add(id=g, first_asked=ago(minutes=40)); h, _ = lapsed(other); return g, h
g, h = pair("Thing two", "thing  Two"); run("renew", g); k = shown(g)["renewed_by"]; n = len(creates())
assert f"{k} asks for the same thing" in run("renew", h, ok=False) and len(creates()) == n
ledger_add(id=k, status="done", was_approved=True); assert f"{k} asks for the same thing" in run("renew", h, ok=False) and len(creates()) == n, "bought already, though first asked before"
g, h = pair("Thing three", "Thing three"); n = len(creates()); ledger_add(id=g, renewed_by="pending", renewing_at=ago(minutes=1)); assert f"{g} asks for the same thing" in run("renew", h, ok=False)
ledger_add(id=g, renewing_at=ago(minutes=11)); run("renew", h); assert len(creates()) == n + 1   # that renew died before it asked
g, h = pair("Thing four", "Thing four"); n = len(creates())
ps = [subprocess.Popen([sys.executable, "-I", str(CORE / "buy.py"), "renew", x], env=ENV, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True) for x in (g, h)]
outs = [p.communicate(timeout=60)[0] for p in ps]; assert sorted(p.returncode == 0 for p in ps) == [False, True] and len(creates()) == n + 1, outs
# --- a second ask for the same thing: refused while the first is going, with what to do about that one, and fine once it is over ---
state = tmp / "h2same"; state.mkdir(mode=0o700); ENV = {**ENV, "HIVE_BUY_HOME": str(state)}; status("pending_approval")
def asks(item, *more, real=False):
    a = [x for x in ASK if not (real and x == "--test")]; a[a.index("--item") + 1] = item; return a + list(more)
def got(out): return re.search(r"(lsrq_\w+)\s+pending_approval", out).group(1)
def books(): return (state / "buys.jsonl").read_text()
def refused(*a):
    """Refused with nothing at Link, on the books or on the board."""
    n, b, p = len(creates()), books(), posts.read_text(); out = run(*a, ok=False)
    assert (len(creates()), books(), posts.read_text()) == (n, b, p), out; return out
f = got(run(*asks("Same part")))
for a in (asks("same  PART"), asks("Same part", "--check"), asks("Same part", "--amount", "20.00", "--line", "more;1;7.66")):   # case, spacing and another price aside
    out = refused(*a); assert f"{f} already asks for the same thing" in out and "until" in out and f"buy cancel {f}" in out and "buy renew" not in out, out
run("ask", "--thread", "t2", *asks("Same part")[3:]); run(*asks("Same part"), env={**ENV, "HIVE_NAME": "other"})   # another thread's or another agent's is another thing
run(*asks("Another part"), "--check")
# its prompt lapsed: the way on is renew, and renew takes it
ledger_add(id=f, approve_by=ago(minutes=1)); out = refused(*asks("Same part")); assert f"buy renew {f}" in out and f"buy cancel {f}" in out, out
k = got(run("renew", f)); out = refused(*asks("Same part")); assert f"{k} already asks" in out, out
# a renew that is still going counts too; one that was canceled, declined or has run out doesn't
ledger_add(id=k, status="expired", renewed_by="pending", renewing_at=ago(minutes=1)); out = refused(*asks("Same part")); assert "being asked again" in out and "end that one" not in out, out
ledger_add(id=k, renewed_by=None); k2 = got(run(*asks("Same part")))
# approved, being paid, or in doubt: still going, and never "ask" or "renew" as the way on. Bought: a second one is an ask like any other
for s, words in (("approved", f"buy cancel {k2}"), ("ordered, not confirmed", "never cancel it"), ("check the order", "waits for the owner")):
    ledger_add(id=k2, status=s, was_approved=True, pid=None, checkout_exit=0, told=True); a = asks("Same part"); a[a.index("--merchant") + 1] = "Other Shop"; a[a.index("--url") + 1] = "https://other.example/x"
    out = refused(*a); assert f"{k2} already asks" in out and words in out and "buy ask" not in out and "buy renew" not in out, out
    assert ("end that one" in out) == (s == "approved"), out   # never told to end one whose order may be placed
    out = run("renew", k, ok=False); assert f"{k2} asks for the same thing" in out and "buy ask" not in out, out
state = tmp / "h2same2"; state.mkdir(mode=0o700); ENV = {**ENV, "HIVE_BUY_HOME": str(state)}
# a renew refused beside another request says `ask` only when that one is over
f = got(run(*asks("Same part"))); ledger_add(id=f, **LAPSED); g = got(run(*asks("Same part")))
out = refused("renew", f); assert f"Look at {g} instead" in out and "buy ask" not in out and f"buy cancel {g}" in out, out
ledger_add(id=g, status="done", was_approved=True); out = refused("renew", f); assert "to buy it once more, start a new one with hive buy ask" in out and "buy cancel" not in out, out
got(run(*asks("Same part")))   # and that ask goes through
# two on the books from before, both lapsed and neither ended: following what each refusal says always ends
f = got(run(*asks("Old pair"))); ledger_add(id=f, **LAPSED); g = got(run(*asks("Old pair"))); ledger_add(id=g, approve_by=ago(minutes=1)); ledger_add(id=f, status="pending_approval")
out = refused("renew", f); assert f"buy cancel {g}" in out and "buy renew" not in out, out
run("cancel", g); got(run("renew", f))
# one that was bought and one that lapsed without being ended: renew says to end it first, and then the ask it names goes through
f = got(run(*asks("Old and bought"))); ledger_add(id=f, status="done", was_approved=True); g = got(run(*asks("Old and bought"))); ledger_add(id=g, approve_by=ago(minutes=1))
out = refused("renew", g); assert f"end it with hive buy cancel {g}, then start a new one with hive buy ask" in out, out
out = refused(*asks("Old and bought")); assert f"buy cancel {g}" in out and "buy renew" not in out, out
run("cancel", g); got(run(*asks("Old and bought")))
# renewing one that Link approved: its own next step, no new ask while it can still be used
f = got(run(*asks("Approved one"))); ledger_add(id=f, status="approved", was_approved=True); out = refused("renew", f); assert "Link approved" in out and "buy ask" not in out, out
ledger_add(id=f, status="canceled"); assert "start a new one with hive buy ask" in refused("renew", f); got(run(*asks("Approved one")))
# approved in Link with nothing here waiting: both say to fetch the card, never to renew or ask, and that wait works
f = got(run(*asks("Not fetched"))); ledger_add(id=f, approve_by=ago(minutes=15), pid=None); status("approved"); run("sweep")
for a in (asks("Not fetched"), ("renew", f)): out = refused(*a); assert f"buy wait {f}" in out and "buy renew" not in out and "buy ask" not in out, out
run("wait", f); assert "check out with it" in refused(*asks("Not fetched")); status("pending_approval")
# past its 24 h and still open: neither sends the agent to the other
f = got(run(*asks("Past its day"))); ledger_add(id=f, approve_by=ago(minutes=5), renew_until=ago(minutes=1))
out = refused(*asks("Past its day")); assert f"buy cancel {f}" in out and "buy renew" not in out, out
out = refused("renew", f); assert f"end it with hive buy cancel {f}, then start a new one with hive buy ask" in out, out
run("cancel", f); got(run(*asks("Past its day")))
# one bought, one lapsed, a third going: renew points at the one going
f = got(run(*asks("Three of them"))); ledger_add(id=f, status="done", was_approved=True); g = got(run(*asks("Three of them"))); ledger_add(id=g, **LAPSED); h = got(run(*asks("Three of them")))
out = refused("renew", g); assert f"Look at {h} instead" in out and "buy ask" not in out, out
# one approved once that ran out, and one that Link never answered: with another one going, renew points at that one; once it is over, at a new ask
for item, ev in (("Ran out", {"status": "expired", "was_approved": True}), ("Unanswered", None)):
    if ev: f = got(run(*asks(item))); ledger_add(id=f, **ev)
    else: f = "ask_0000000000aa"; ledger_add(id=f, **{**{k: v for k, v in shown(g).items() if k in ("merchant", "url", "amount", "currency", "thread", "agent", "why", "test")}, "item": item, "status": "expired"})
    h = got(run(*asks(item))); out = refused("renew", f); assert f"look at {h}" in out and f"buy cancel {h}" in out and "buy ask" not in out, out
    run("cancel", h); assert "start a new one with hive buy ask" in refused("renew", f); got(run(*asks(item)))
# declined in Link with nothing here waiting: renew writes that down, so the next ask isn't held up
f = got(run(*asks("Declined"))); ledger_add(id=f, approve_by=ago(minutes=1), pid=None); status("denied"); assert "declined in Link" in run("renew", f, ok=False)
status("pending_approval"); got(run(*asks("Declined")))
# two at once: one goes out
n = len(creates()); ps = [subprocess.Popen([sys.executable, "-I", str(CORE / "buy.py"), *asks("Two at once")], env=ENV, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True) for _ in "12"]
outs = [p.communicate(timeout=60)[0] for p in ps]; assert sorted(p.returncode == 0 for p in ps) == [False, True] and len(creates()) == n + 1, outs
# Link never answered the first: no second one while it may have it
(fake / "no_answer").touch(); run(*asks("No answer"), ok=False); (fake / "no_answer").unlink(); assert "still being asked" in refused(*asks("No answer"))
# a practice ask never stops a real one (the check is past the shops, so only a real ask's own rules are left)
got(run(*asks("Practice first"))); day = dt.date.today().isoformat(); cmp = tmp / "shops.json"
cmp.write_text(json.dumps({"why": "Cheapest all in, in stock, and arrives soonest of the two.", "shops": [
    {"name": n, "url": u, "total": t, "shipping": "2.00", "stock": "in stock", "arrives": "Dec 30", "pays": "link", "quoted": day} for n, u, t in
    (("Test Shop", "https://shop.example/item", "12.34"), ("Far Shop", "https://far.example/item", "15.00"))]}))
real = lambda item: asks(item, "--shops", str(cmp), real=True)
r = got(run(*real("Practice first"))); assert f"{r} already asks for the same thing" in refused(*real("Practice first"))
ledger_add(id=r, status="done", was_approved=True); got(run(*real("Practice first")))
# a shop saved as NO after the ask (buy-rules.json) gets no second request either; a practice one still does
r = got(run(*real("Barred later"))); ledger_add(id=r, status="expired", approve_by=ago(minutes=1)); host = json.loads(run("show", r))["url"].split("/")[2]
rules = state / "buy-rules.json"; rules.write_text(json.dumps({host: {"verdict": "NO", "why": "robots.txt bars its checkout", "at": str(dt.date.today())}}))
assert "no agent buys at" in refused("renew", r); p = got(run(*asks("Barred practice"))); ledger_add(id=p, status="expired", approve_by=ago(minutes=1)); got(run("renew", p))
rules.unlink(); n = len(argvs()); (fake / "version").write_text("9.9.9"); assert "tested with 1.6.0" in refused("renew", r)   # nor while link-cli is one this wasn't tested with
assert ["spend-request", "cancel", r, "--format", "json"] not in argvs()[n:]; (fake / "version").unlink(); got(run("renew", r))
# the watcher can't start: Link has the request, so the ask still ends well and its card is on the board
state = tmp / "h2nowatch"; state.mkdir(mode=0o700); (state / "buy-watch").write_text("in the way"); env = {**ENV, "HIVE_BUY_HOME": str(state)}; env.pop("HIVE_BUY_NOWATCH"); env.pop("H2_BUY_NOWATCH", None)
out = run(*own(), env=env); i = re.search(r"(lsrq_\w+)\s+pending_approval", out).group(1); assert card(last_post())["id"] == i and f"hive buy wait {i}" in out, out
print("ok")
