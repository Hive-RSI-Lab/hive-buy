#!/usr/bin/env python3
"""hive buy's watcher and renew: ask starts a detached watcher so the agent can end its
turn, the watcher's answer post @-names the agent, and an ask Link let lapse can be sent again with the same cart for 24 h, never changed."""
import json, os, re, subprocess, sys, tempfile, time, datetime as dt
from pathlib import Path

CORE = Path(__file__).resolve().parent
tmp = Path(tempfile.mkdtemp(prefix="buyrenew-")); fake = tmp / "fake"; fake.mkdir(); state = tmp / "h2"
posts = tmp / "posts.txt"
h2stub = tmp / "h2stub"; h2stub.write_text(f"#!/bin/sh\necho \"ARGS $*\" >> {posts}\ncat >> {posts}\necho '--8<--' >> {posts}\necho posted\n"); h2stub.chmod(0o755)
ENV = {**os.environ, "HIVE_CMD": "hive", "HIVE_LINK_CLI": str(CORE / "testdata" / "fake_link_cli.py"), "HIVE_BUY_HOME": str(state), "HIVE_BIN": str(h2stub),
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
out = run(*ASK); bid = re.search(r"(lsrq_\w+)\s+pending_approval", out).group(1)
assert "hive buy wait" in out
c = card(last_post()); ru = dt.datetime.fromisoformat(c["renew_until"])
assert abs((ru - dt.datetime.now(dt.timezone.utc)).total_seconds() - 24 * 3600) < 120, c["renew_until"]
assert "Ask Link again" not in last_post() and "until" in last_post()

# --- renew refused while Link's 30 min still run, and for a buy that was answered ---
assert "still waiting" in run("renew", bid, ok=False)
n = len(creates())

# --- the prompt lapsed: renew sends the identical cart and links the two ---
ledger_add(id=bid, status="expired", approve_by=ago(minutes=1))
out = run("renew", bid); nid = re.search(r"(lsrq_\w+)\s+pending_approval", out).group(1)
assert nid != bid and len(creates()) == n + 1
assert "approve: https://app.link.com/" in out, out   # the card opens the new prompt's page in the same tap
assert strip_volatile(creates()[-1]) == strip_volatile(creates()[-2]), "a renew must send exactly the same request"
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
status("pending_approval"); out = run(*ASK); old = re.search(r"(lsrq_\w+)\s+pending_approval", out).group(1)
ledger_add(id=old, status="expired", approve_by=ago(hours=25), renew_until=ago(hours=1))
assert "past its 24 h" in run("renew", old, ok=False)

# --- the watcher, in wake mode: approved posts @agent with the card command; a lapse posts the renew note without waking ---
status("pending_approval"); out = run(*ASK); w = re.search(r"(lsrq_\w+)\s+pending_approval", out).group(1)
status("approved"); run("wait", w, "--wake")
assert "ARGS post --thread t1 --as buy" in posts.read_text().split("--8<--")[-2]
p = last_post(); assert p.startswith("@tester Approved") and f"hive buy card {w}" in p and "4242424242424242" not in posts.read_text()
status("pending_approval"); out = run(*ASK); x = re.search(r"(lsrq_\w+)\s+pending_approval", out).group(1)
status("expired"); run("wait", x, "--wake")
p = last_post(); assert "Ask Link again" in p and "@tester" not in p.replace("`tester`", ""), p[:200]
# a renewed request's old watcher stays quiet
status("pending_approval"); out = run(*ASK); y = re.search(r"(lsrq_\w+)\s+pending_approval", out).group(1)
ledger_add(id=y, renewed_by="pending"); k = len(posts.read_text()); status("canceled"); run("wait", y, "--wake")
assert len(posts.read_text()) == k, "the old watcher posted after a renew"
ledger_add(id=y, renewed_by=None)

# --- ask starts a real detached watcher; a plain wait then follows the ledger instead of polling Link twice ---
status("pending_approval"); env = {**ENV}; env.pop("HIVE_BUY_NOWATCH"); env.pop("H2_BUY_NOWATCH", None)
out = run(*ASK, env=env); z = re.search(r"(lsrq_\w+)\s+pending_approval", out).group(1)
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
print("ok")
