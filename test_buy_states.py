#!/usr/bin/env python3
"""hive buy's own states: an ask is on the books before Link hears of it, a checkout holds its buy, the order button's press is written
first, and only the checkout, the owner or the sweep after a dead checkout moves a buy on from there. Link and node are stand-ins."""
import datetime as dt, fcntl, json, os, re, shutil, signal, subprocess, sys, tempfile, time
from pathlib import Path

CORE = Path(__file__).resolve().parent
tmp = Path(tempfile.mkdtemp(prefix="buystates-")); fake = tmp / "fake"; fake.mkdir(); state = tmp / "h2"; bin_ = tmp / "bin"; bin_.mkdir()
posts = tmp / "posts.txt"; posts.touch()
h2stub = tmp / "h2stub"; h2stub.write_text(f"#!/bin/sh\n[ -e {tmp / 'mute'} ] && exit 1\necho \"ARGS $*\" >> {posts}\ncat >> {posts}\necho '--8<--' >> {posts}\necho posted\n"); h2stub.chmod(0o755)
# the recorder's stand-in: does what tmp/plan says ("press", "sleep", "exit N", in that order)
(bin_ / "node").write_text(f"""#!{sys.executable}
import json, os, sys, time
a = sys.argv; o = lambda k: a[a.index(k) + 1]
plan = json.load(open({str(tmp / 'plan')!r}))
open(os.path.join(o('--out'), 'checkout.webm'), 'w').write('video')
json.dump({{"status_seen": [json.loads(l).get('status') for l in open(o('--ledger')) if o('--buy-id') in l][-1], "pid": os.getpid()}}, open({str(tmp / 'seen')!r}, 'w'))
if plan.get('press'):
    if plan['press'] != 'file': open(o('--ledger'), 'a').write(json.dumps({{"at": plan['at'], "ev": "pressing", "id": o('--buy-id'), "status": "ordered, not confirmed"}}) + '\\n')
    json.dump({{"placed": True, "at": plan['at']}}, open(os.path.join(o('--out'), 'card-used.json'), 'w'))
if plan.get('held'): open(o('--ledger'), 'a').write(json.dumps({{"at": plan['at'], "ev": "held", "id": o('--buy-id'), "status": "checkout started"}}) + '\\n')
if 'cut' in plan: open(os.path.join(o('--out'), 'card-used.json'), 'w').write(plan['cut'])
if plan.get('used'): json.dump(plan['used'], open(os.path.join(o('--out'), 'card-used.json'), 'w'))
open({str(tmp / 'up')!r}, 'w').close()
time.sleep(plan.get('sleep', 0)); sys.exit(plan.get('exit', 0))
"""); (bin_ / "node").chmod(0o755)
ENV = {**os.environ, "HIVE_CMD": "hive", "HIVE_LINK_CLI": str(CORE / "testdata" / "fake_link_cli.py"), "HIVE_BUY_MEMINFO": str(CORE / "testdata" / "meminfo"), "HIVE_BUY_HOME": str(state), "HIVE_BIN": str(h2stub),
       "FAKE_LINK_DIR": str(fake), "HIVE_NAME": "tester", "HIVE_BUY_NOWATCH": "1", "PATH": f"{bin_}:{os.environ['PATH']}", "HIVE_POST_TMP": str(tmp / "stage")}
for k in ("HIVE_BUY_NOPOST", "H2_BUY_NOPOST", "H2_NAME"): ENV.pop(k, None)
OWNER = {k: v for k, v in ENV.items() if k != "HIVE_NAME"}
steps = tmp / "steps.json"; steps.write_text("[]"); receipt = tmp / "receipt.png"; receipt.write_text("png"); video = tmp / "video.webm"; video.write_text("v")

def run(*a, code=0, env=None):
    p = subprocess.run([sys.executable, "-I", str(CORE / "buy.py"), *a], env=env or ENV, capture_output=True, text=True)
    assert p.returncode == code, f"{a}: exit {p.returncode}, not {code}\n{p.stdout}\n{p.stderr}"
    return p.stdout + p.stderr
def argvs(): return [json.loads(l) for l in (fake / "argv.jsonl").read_text().splitlines()]
def cancels(bid): return argvs().count(["spend-request", "cancel", bid, "--format", "json"])
def link_says(s): (fake / "status").write_text(s)
def nposts(): return posts.read_text().count("--8<--")
def last_post(): return posts.read_text().split("--8<--")[-2].strip().split("\n", 1)[1]
def ledger(bid): return [json.loads(l) for l in (state / "buys.jsonl").read_text().splitlines() if f'"id": "{bid}"' in l]
def ago(**kw): return (dt.datetime.now(dt.timezone.utc) - dt.timedelta(**kw)).isoformat(timespec="seconds")
def add(at=None, **ev):
    state.mkdir(exist_ok=True)
    with (state / "buys.jsonl").open("a") as f: f.write(json.dumps({"at": at or ago(), "ev": "test", **ev}) + "\n")
def st(bid): return next(b for b in json.loads(run("list", "--all", "--json").split("\n]")[0] + "\n]") if b["id"] == bid)
def swept(bid): run("sweep"); return st(bid)   # what the timer does: only it asks Link about an ask nobody waits on
def plan(**kw): (tmp / "plan").write_text(json.dumps({"at": ago(), **kw})); (tmp / "up").unlink(missing_ok=True)
def card(bid): return state / "buy-cards" / f"{bid}.json"
shop_n = 0
def ask(*extra, code=0, shop=None, url=None):
    global shop_n; shop_n += 1; n = shop or f"Shop {shop_n}"
    link_says("pending_approval")
    out = run("ask", "--thread", "t1", "--merchant", n, "--url", url or f"https://shop{shop_n}.example/item", "--item", f"Test part {shop_n}", "--amount", "12.34", "--shipping", "2.00",
              "--tax", "0.34", "--why", "A test purchase so every state is walked from end to end.", "--test", *extra, code=code)
    return re.search(r"(lsrq_\w+)\s+pending_approval", out).group(1) if not code else out
def approved(**kw):
    bid = ask(**kw); link_says("approved"); run("wait", bid); assert st(bid)["status"] == "approved" and card(bid).is_file(); return bid
def record(bid, code): return run("record", bid, "--steps", str(steps), code=code)
def until(f, s=20):
    end = time.time() + s
    while not f():
        assert time.time() < end, "waited too long"; time.sleep(0.05)

# --- asking: written before Link is asked; gone once Link gives an id; stays when no answer came; a refusal leaves no buy ---
a1 = ask(); asks = [e for e in map(json.loads, (state / "buys.jsonl").read_text().splitlines()) if e["ev"] == "ask"]
assert [e["status"] for e in asks] == ["asking", "pending_approval"] and asks[1]["asked_from"] == asks[0]["id"]
assert [b["id"] for b in json.loads(run("list", "--all", "--json"))] == [a1]
(fake / "refuse").touch(); out = ask(code=1); (fake / "refuse").unlink(); assert "too much" in out, out
assert [b["id"] for b in json.loads(run("list", "--all", "--json"))] == [a1]
(fake / "no_answer").touch(); out = ask(code=1); (fake / "no_answer").unlink()
assert "don't ask again before" in out, out
lost = next(b for b in json.loads(run("list", "--json")) if b["status"] == "asking"); lid = lost["id"]
assert lid.startswith("ask_") and "still being asked" in run("cancel", lid, code=1) and st(lid)["status"] == "asking"
n = nposts(); add(id=lid, approve_by=ago(minutes=1))
with (state / "buy-locks" / f"{lid}.lock").open("a") as f: fcntl.flock(f, fcntl.LOCK_EX); assert st(lid)["status"] == "asking", "its ask still runs"
assert st(lid)["status"] == "expired"
assert nposts() == n + 1 and "decline it" in last_post() and "Ask Link again" not in last_post()
assert "never got an answer" in run("renew", lid, code=1)
# a digit run as long as a card number: refused before Link hears of it, in --check too; in cancel --why it is masked
n = len(argvs()); long = "https://shop.example/item/1005006123456789"
assert "looks like a card number" in ask("--check", url=long, code=1) and "looks like a card number" in ask(url=long, code=1) and len(argvs()) == n
for x in ("4242 4242 4242 4242", "4242-4242-4242-4242"): assert "16 digits" in ask("--detail", x, code=1) and len(argvs()) == n
# the same when the best shop takes no Link, where the ask would post the shops instead
q = dt.date.today().isoformat(); sh = tmp / "shops.json"; n = nposts()
def shops(why): sh.write_text(json.dumps({"why": why, "shops": [{"name": "Inv Co", "url": "https://inv.example/x", "total": "12.34", "pays": "invoice", "quoted": q},
                                                                {"name": "Shop L", "url": "https://l.example/x", "total": "13.34", "pays": "link", "quoted": q}]}))
for d, w in (("4242 4242 4242 4242", "The first shop is cheapest and in stock."), ("plain", "The first shop is cheapest, card 4242 4242 4242 4242.")):
    shops(w); assert "16 digits" in ask("--shops", str(sh), "--detail", d, shop="Inv Co", url="https://inv.example/x", code=1) and nposts() == n
c1 = ask(); run("cancel", c1, "--why", "typed 4242424242424242 by mistake"); assert st(c1)["why_cancel"] == "typed [card] by mistake"

# --- an open ask whose watcher died: the sweep asks Link how it stands ---
for says, ends, words in (("pending_approval", "expired", "lapsed without an answer"), ("denied", "denied", "Declined"), ("expired", "expired", "lapsed")):
    b = ask(); link_says(says); assert st(b)["status"] == "pending_approval"
    add(id=b, approve_by=ago(minutes=5)); assert swept(b)["status"] == "pending_approval", "still within the grace"
    n = nposts(); add(id=b, approve_by=ago(minutes=11)); k = len(argvs())
    assert st(b)["status"] == "pending_approval" and len(argvs()) == k, "a list never waits on Link for an ask"
    assert swept(b)["status"] == ends, says
    assert nposts() == n + 1 and words in last_post() and cancels(b) == (says == "pending_approval")
b = ask(); link_says("approved"); n = nposts(); add(id=b, approve_by=ago(minutes=11)); run("sweep"); run("sweep")
assert st(b)["status"] == "pending_approval" and nposts() == n + 1 and last_post().startswith("@tester Approved in Link") and not cancels(b)
run("wait", b); assert st(b)["status"] == "approved" and card(b).is_file()
add(id=b, expires_at=ago(minutes=1)); assert st(b)["status"] == "expired" and not card(b).exists() and cancels(b) == 1
assert "approved" in run("renew", b, code=1) and "renew_until" not in json.loads(run("show", b))

# --- an answer with no status, or with a word nobody here knows, is no answer yet: still open and on the books, then canceled at Link once its time is up ---
home, state = state, tmp / "h2odd"; ENV["HIVE_BUY_HOME"] = str(state)   # books of their own: what these ask for would use up the month's cap for the tests below
def once(b, *a): run("wait", b, "--timeout", "0", *a)   # one look at Link
mute_status, paid = fake / "nostatus", {"submitted": "was sent", "succeeded": "went through"}
for word in ("", "in_review"):
    for wake in ((), ("--wake",)):
        b = ask(); n = nposts(); link_says(word); mute_status.touch() if not word else None
        once(b, *wake); s = st(b); assert s["status"] == "pending_approval" and nposts() == n and not cancels(b), (word, wake, s)
        mute_status.unlink(missing_ok=True); link_says("approved"); run("wait", b); assert st(b)["status"] == "approved" and card(b).is_file(), word   # the yes that follows still counts
for gives_up in (lambda b: run("sweep"), lambda b: once(b, "--wake")):
    b = ask(); link_says("in_review"); add(id=b, approve_by=ago(minutes=11)); n = nposts(); gives_up(b)
    assert st(b)["status"] == "expired" and cancels(b) == 1 and nposts() == n + 1
for word in ("in_review", "succeeded"):   # Link's first answer, to the ask itself
    (fake / "born").write_text(word); link_says("pending_approval"); b = ask(); (fake / "born").unlink(); assert st(b)["status"] == "pending_approval"

# --- Link says it was paid, and no checkout ran here: never "nothing bought"; the owner looks, and nothing is asked again ---
def looks(b, word, n):
    s = st(b); assert s["status"] == "check the order" and nposts() == n + 1 and not cancels(b) and not card(b).exists(), (word, s)
    assert f"Link says its payment {paid[word]}" in last_post() and "nothing" not in last_post().split("```")[0].lower(), last_post()
    assert "waits for the owner" in run("cancel", b, "--why", "done with it", code=1); k = nposts(); run("sweep"); assert nposts() == k
for wake in ((), ("--wake",)):
    b = ask(); link_says("succeeded"); n = nposts(); once(b, *wake); looks(b, "succeeded", n)
    b = ask(); link_says("submitted"); n = nposts(); once(b, *wake); assert st(b)["status"] == "pending_approval" and nposts() == n   # Link may still turn it into a yes
for word in paid:
    b = ask(); link_says(word); add(id=b, approve_by=ago(minutes=11)); n = nposts(); run("sweep"); looks(b, word, n)
    b = ask(); link_says(word); add(id=b, expires_at=ago(minutes=1)); n = nposts(); run("sweep"); looks(b, word, n)
    b = ask(); link_says(word); add(id=b, approve_by=ago(minutes=1)); n = nposts(); assert "waits for the owner" in run("renew", b, code=1); looks(b, word, n)
    b = ask(); link_says(word); add(id=b, status="expired", approve_by=ago(minutes=1)); n = nposts(); assert "waits for the owner" in run("renew", b, code=1); looks(b, word, n)
    shop = st(b); assert "still waits for the owner" in ask(shop=shop["merchant"], url=shop["url"], code=1)

# --- a yes that came with the answer to the ask wasn't the owner's: canceled at Link, no card fetched; one Link won't cancel is turned away later ---
def refused(): err = ask(code=1); return err, st(re.search(r"lsrq_\w+", err).group())
(fake / "born").write_text("approved"); link_says("approved"); n = nposts()
err, s = refused(); assert "by itself" in err and s["status"] == "canceled" and s["was_approved"] and cancels(s["id"]) == 1 and not card(s["id"]).exists(), (err, s)
assert nposts() == n + 1 and "Only your own yes counts" in last_post() and "nothing was bought" in last_post(), last_post()
(fake / "cancel_fail").touch(); err, s = refused(); assert s["status"] == "pending_approval" and "decline it in your Link app" in last_post()
(fake / "cancel_fail").unlink(); (fake / "born").unlink(); link_says("approved"); once(s["id"], "--wake"); assert st(s["id"])["status"] == "canceled" and not card(s["id"]).exists() and "can't" not in last_post()

# --- approved, but the answer carries no card: looked at again, and without one it is canceled, never "checks out now" ---
for wake in ((), ("--wake",)):
    b = ask(); link_says("approved"); (fake / "no_card").write_text("2"); once(b, *wake); assert st(b)["status"] == "approved" and card(b).is_file() and not cancels(b)
b = ask(); link_says("approved"); (fake / "no_card").write_text("99"); n = nposts(); once(b, "--wake"); (fake / "no_card").unlink(); s = st(b)
assert s["status"] == "canceled" and s["was_approved"] and cancels(b) == 1 and nposts() == n + 1 and "Link gave no card with its yes" in last_post() and "checks out now" not in last_post(), (s, last_post())

# --- approved with no card yet, and then the request ends: the yes stays on the books, so it is never asked again and never "without an answer" ---
def half(*wake):
    b = ask(); link_says("approved"); (fake / "no_card").write_text("99")
    p = subprocess.Popen([sys.executable, "-I", str(CORE / "buy.py"), "wait", b, *wake], env=ENV, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    until(lambda: any(e.get("was_approved") for e in ledger(b))); return b, p
for wake in ((), ("--wake",)):
    b, p = half(*wake); n = nposts(); link_says("expired"); o = p.communicate(timeout=60)[0]; (fake / "no_card").unlink(); s = st(b)
    assert s["status"] == "expired" and s["was_approved"] and nposts() == n + 1 and "its card never came here" in last_post() and "without an answer" not in last_post(), (o, s, last_post())
    assert ("@tester" in last_post()) == bool(wake) and sum(bool(e.get("was_approved")) for e in ledger(b)) == 1, last_post()
    assert "approved" in run("renew", b, code=1) and not cancels(b)
b, p = half(); p.kill(); p.wait(); (fake / "no_card").unlink(); link_says("expired"); add(id=b, expires_at=ago(minutes=1)); n = nposts(); run("sweep"); s = st(b)   # its watcher died: the sweep says so
assert s["status"] == "expired" and nposts() == n + 1 and "@tester" in last_post() and "the card was never used" in last_post() and "approved" in run("renew", b, code=1), (s, last_post())
b, p = half(); p.kill(); p.wait(); (fake / "no_card").unlink(); link_says("succeeded"); add(id=b, expires_at=ago(minutes=1)); n = nposts(); run("sweep"); looks(b, "succeeded", n)   # paid after all: the owner looks

# --- the request runs out, and only the answer to the cancel tells of a payment: the owner looks, with a yes on the books or not, with a card file here or not ---
there = state; state = tmp / "h2late"; ENV["HIVE_BUY_HOME"] = str(state)   # its own month
def ended(b, **kw): add(id=b, expires_at=ago(minutes=1), **kw); n = nposts(); run("sweep"); return n
def paid_late(b, n, c=1):
    s = st(b); assert s["status"] == "check the order" and cancels(b) == c and nposts() == n + 1 and "Did this order go through" in last_post() and "nothing was bought" not in last_post() and not card(b).exists(), (s, last_post())
def halved(says): b, p = half(); p.kill(); p.wait(); (fake / "no_card").unlink(); link_says(says); return b
csays = fake / "cancel_says"
for word in paid:
    for mute, says in ((True, "pending_approval"), (False, "approved"), (False, "pending_approval")):
        for have in ("yes", "file", "nothing", "approved"):
            b = halved(says) if have == "yes" else approved() if have == "approved" else ask(); link_says(says)
            if have == "file": card(b).write_text("{}")
            csays.write_text(word); (fake / "nostatus").touch() if mute else None
            n = ended(b); (fake / "nostatus").unlink(missing_ok=True); csays.unlink(); paid_late(b, n)
# a card file here, and Link says paid when it is asked: no cancel at all
for have in ("yes", "file", "approved"):
    b = halved("succeeded") if have == "yes" else approved() if have == "approved" else ask(); link_says("succeeded")
    if have == "file": card(b).write_text("{}")
    n = ended(b); paid_late(b, n, 0)
# a yes on the books and no word from Link at all: never "nothing was bought"; with a cancel that came through nothing can be
for mute in (True, False):
    b = halved("approved"); (fake / "nostatus").touch(); (fake / "cancel_mute").touch() if mute else None; n = ended(b); (fake / "nostatus").unlink(); (fake / "cancel_mute").unlink(missing_ok=True)
    assert st(b)["status"] == "expired" and nposts() == n + 1 and last_post().startswith("@tester ") and ("nothing was bought" in last_post()) != mute and ("doesn't say how the request ended" in last_post()) == mute, last_post()
# a yes, and then a no, or Link goes back to waiting, or it runs out there: the post says so and wakes the agent
b = halved("denied"); n = ended(b); assert st(b)["status"] == "denied" and nposts() == n + 1 and last_post().startswith("@tester ") and "declined there after that" in last_post(), last_post()
for says in ("pending_approval", "expired"):
    b = halved(says); add(id=b, approve_by=ago(minutes=11)); n = nposts(); run("sweep"); assert st(b)["status"] == "expired" and nposts() == n + 1 and last_post().startswith("@tester Approved in Link"), last_post()
# the same answer to a cancel by the watcher (a yes without a card) and by hand on a buy that is over: the owner looks
b = ask(); link_says("approved"); (fake / "no_card").write_text("99"); csays.write_text("succeeded"); n = nposts(); once(b, "--wake"); (fake / "no_card").unlink(); paid_late(b, n)
b = ask(); link_says("expired"); csays.unlink(); once(b); csays.write_text("succeeded"); n = nposts(); assert "waits for the owner" in run("cancel", b, code=1); csays.unlink(); paid_late(b, n)
# on a request still open the word counts at once, also when Link says nothing more after it: the sweep gives up, the watcher gives up, a cancel by hand, a renew
state = tmp / "h2late2"; ENV["HIVE_BUY_HOME"] = str(state)   # its own month again
def mute_end(b, c=1):
    (fake / "nostatus").touch(); (fake / "cancel_mute").touch(); k = nposts(); ended(b); run("sweep"); (fake / "nostatus").unlink(); (fake / "cancel_mute").unlink()
    assert st(b)["status"] == "check the order" and cancels(b) == c and nposts() == k, (st(b), last_post())
for word in paid:
    for who in ("sweep", "watcher", "cancel", "cancel approved", "renew"):
        b = approved() if who == "cancel approved" else ask(); link_says("approved" if who == "cancel approved" else "pending_approval"); csays.write_text(word); n = nposts()
        if who in ("sweep", "watcher"): add(id=b, approve_by=ago(minutes=11)); out = run("sweep") if who == "sweep" else run("wait", b, "--wake"); assert who == "sweep" or "is check the order" in out and "stays open" not in out, out
        else:
            if who == "renew": add(id=b, approve_by=ago(minutes=3))
            out = run(who.split()[0], b, code=1); assert "waits for the owner" in out, (who, out)
        csays.unlink(); paid_late(b, n); mute_end(b)
# and the watcher stops there: a yes Link gives right after that fetches no card
b = ask(); link_says("pending_approval"); csays.write_text("succeeded"); add(id=b, approve_by=ago(minutes=11)); n = nposts(); k = sum(x[:2] == ["spend-request", "retrieve"] for x in argvs())
run("wait", b, "--wake"); csays.unlink(); paid_late(b, n); assert sum(x[:2] == ["spend-request", "retrieve"] for x in argvs()) == k + 2, "one look, and one more under the lock"
# a word nobody here knows is no answer: with a yes on the books and a silent cancel the owner is asked to look, also for a card that was here and not used
for says in ("processing", ""):
    for have in ("yes", "approved", "told"):
        b = approved() if have == "approved" else halved("approved"); link_says(says or "approved")
        if have == "told": add(id=b, unfetched=True)   # "nothing here was waiting for the answer" is posted already
        (fake / "cancel_mute").touch(); None if says else (fake / "nostatus").touch(); n = ended(b); (fake / "cancel_mute").unlink(); (fake / "nostatus").unlink(missing_ok=True)
        assert st(b)["status"] == "expired" and nposts() == n + 1 and last_post().startswith("@tester ") and "doesn't say how the request ended" in last_post() and "nothing was bought" not in last_post(), (says, have, last_post())
        run("sweep"); assert nposts() == n + 1
state = there; ENV["HIVE_BUY_HOME"] = str(state)

# --- Link answers the cancel, and the answer doesn't say it is canceled: never "canceled at Link" here ---
cs = fake / "cancel_says"
for word in ("", "approved", "in_review", "submitted", "succeeded"):
    b = approved(); cs.write_text(word); out = run("cancel", b, code=1); s = st(b); paid_word = word in paid
    if paid_word: assert "waits for the owner" in out and s["status"] == "check the order" and not s.get("revoked"), (word, out, s)
    else: assert "didn't confirm" in out and "didn't confirm" in last_post() and s["status"] != "canceled" and not s.get("revoked"), (word, out, s)
    b = ask(); add(id=b, approve_by=ago(minutes=11)); n = nposts(); run("sweep"); assert st(b)["status"] == ("check the order" if paid_word else "pending_approval") and nposts() == n + paid_word, word
    if paid_word: cs.unlink(); link_says("pending_approval"); continue
    cs.unlink(); link_says("pending_approval"); run("sweep"); assert st(b)["status"] == "expired" and nposts() == n + 1, word
for word, over in (("succeeded", True), ("submitted", False), ("approved", False)):   # after a buy that went through, a paid request is over
    b = approved(); cs.write_text(word); run("done", b, "--recording", str(video), "--receipt", str(receipt)); cs.unlink()
    assert bool(st(b).get("revoked")) == over and ("didn't confirm" in last_post()) != over, (word, last_post())
state = home; ENV["HIVE_BUY_HOME"] = str(state); link_says("pending_approval")

# --- giving up on a prompt Link still holds open: it ends here only once it is canceled there, or Link says it is over ---
def same_ask():
    """An open ask and the arguments that ask for the same thing once more."""
    b = ask("--item", f"Same thing {len(argvs())}"); s = st(b)
    return b, lambda code=0: run("ask", "--thread", "t1", "--merchant", "Other Shop", "--url", "https://other.example/item", "--item", s["item"], "--amount", "12.34", "--shipping", "2.00",
                                 "--tax", "0.34", "--why", "The same thing once more, at another shop this time.", "--test", code=code)
def creates(): return sum(a[:2] == ["spend-request", "create"] for a in argvs())
no_cancel = fake / "cancel_fail"; before = {b["id"] for b in json.loads(run("list", "--all", "--json"))}
give_up = {"the watcher": lambda b: run("wait", b, "--wake"), "the sweep": lambda b: run("sweep")}
for who, gives_up in give_up.items():
    b, once_more = same_ask(); add(id=b, approve_by=ago(minutes=11)); n = nposts(); gives_up(b)
    assert st(b)["status"] == "expired" and cancels(b) == 1 and nposts() == n + 1 and "lapsed without an answer" in last_post(), who
    once_more()
    # Link refuses the cancel: it stays open here, nobody is told it is over, and nothing goes out beside it
    b, once_more = same_ask(); add(id=b, approve_by=ago(minutes=11)); no_cancel.touch(); n = nposts(); gives_up(b)
    s = st(b); assert s["status"] == "pending_approval" and s["revoke_error"] and cancels(b) and nposts() == n, who
    k = creates(); out = once_more(1); assert b in out and "would not cancel it" in out and "buy cancel" in out and "buy renew" not in out, out
    assert "would not cancel" in run("renew", b, code=1) and creates() == k and nposts() == n and not st(b).get("renewed_by")
    k = len(ledger(b)); run("sweep"); run("sweep"); assert len(ledger(b)) == k and nposts() == n, "the same refusal is written down once"
    if who == "the watcher":   # Link lets go: the sweep's next try ends it
        no_cancel.unlink(); assert swept(b)["status"] == "expired" and nposts() == n + 1
    else:                      # or Link's own expiry passes, refused or not
        add(id=b, expires_at=ago(minutes=1)); assert st(b)["status"] == "expired" and nposts() == n + 1 and "lapsed without an answer" in last_post(); no_cancel.unlink()
    once_more()
# the owner said yes as the watcher gave up: Link refuses the cancel, and the watcher's second look fetches the card
def beside_watcher(b, change):
    """`wait --wake` on b, with change (Python, sees buy and b) run at the watcher's first cancel, which Link refuses."""
    w = subprocess.run([sys.executable, "-I", "-c", f"""
import sys; sys.argv = ['buy.py']; sys.path.insert(0, {str(CORE)!r}); import buy, types
b, first = {b!r}, []
def revoke(bid):
    if first: return real(bid)
    first.append(1); {change}; return 'INVALID_STATE'
real, buy.revoke = buy.revoke, revoke
buy.cmd_wait(types.SimpleNamespace(id=b, wake=True, timeout=60))
"""], env=ENV, capture_output=True, text=True, timeout=60)
    assert w.returncode == 0, w.stderr
    return w.stdout
b = ask(); add(id=b, approve_by=ago(minutes=11)); n = nposts(); beside_watcher(b, f"open({str(fake / 'status')!r}, 'w').write('approved')")
assert st(b)["status"] == "approved" and card(b).is_file() and not cancels(b) and nposts() == n + 1 and last_post().startswith("@tester Approved in Link")
# the yes comes after the watcher's last look, where Link would take the cancel: never canceled, the card is fetched
for how in ("pending", "no answer"):
    b = ask(); add(id=b, approve_by=ago(minutes=11)); n = nposts()
    if how == "no answer": (fake / "poll_timeouts").write_text("1")
    w = subprocess.run([sys.executable, "-I", "-c", f"""
import sys; sys.argv = ['buy.py']; sys.path.insert(0, {str(CORE)!r}); import buy, types
real = buy.held
def held(*a, **k): open({str(fake / 'status')!r}, 'w').write('approved'); return real(*a, **k)
buy.held = held; buy.cmd_wait(types.SimpleNamespace(id={b!r}, wake=True, timeout=60))
"""], env=ENV, capture_output=True, text=True, timeout=60); (fake / "poll_timeouts").unlink(missing_ok=True)
    assert w.returncode == 0 and not cancels(b) and st(b)["status"] == "approved" and card(b).is_file(), (how, w.stdout, w.stderr)
    assert nposts() == n + 1 and last_post().startswith("@tester Approved in Link"), how
# a cancel Link gives no word on doesn't count as one
b, once_more = same_ask(); add(id=b, approve_by=ago(minutes=11)); (fake / "cancel_mute").touch(); n = nposts(); run("wait", b, "--wake")
assert st(b)["status"] == "pending_approval" and nposts() == n and "would not cancel it" in once_more(1); (fake / "cancel_mute").unlink(); assert swept(b)["status"] == "expired"
# declined in Link while nothing here asked, and then it ran out: it ends as declined, with no Ask Link again
b, once_more = same_ask(); add(id=b, approve_by=ago(minutes=11), expires_at=ago(minutes=1)); link_says("denied"); n = nposts()
assert st(b)["status"] == "denied" and nposts() == n + 1 and last_post().startswith("Declined in Link") and "Ask Link again" not in last_post() and not cancels(b)
run("sweep"); assert nposts() == n + 1 and "only an unanswered" in run("renew", b, code=1); once_more()
# cancel and done say what Link said: no answer isn't a refusal, and done names the step that tries the cancel again
for f, says, never in (("cancel_mute", "didn't confirm", "refused"), ("cancel_fail", "Link refused", "didn't confirm")):
    b = approved(); (fake / f).touch(); out = run("cancel", b, code=1); p = last_post(); live = "may still be live at Link" if f == "cancel_mute" else "is still live at Link"
    assert says in out and never not in out and says in p and never not in p and live in p and st(b)["status"] == "approved", (out, p)
    run("done", b, "--recording", str(video), "--receipt", str(receipt)); p = last_post()
    assert says in p and never not in p and f"buy cancel {b}" in p and "sweep" not in p and st(b)["status"] == "done", p
    assert says in run("cancel", b); (fake / f).unlink()
    assert "card canceled at Link" in run("cancel", b) and st(b)["revoked"] and st(b)["status"] == "done", "the step done names really cancels it"
# a renew is on its way by the second look: the watcher writes nothing over it
b = ask(); add(id=b, approve_by=ago(minutes=11)); n = nposts(); out = beside_watcher(b, "buy.record({'ev': 'test', 'id': b, 'renewed_by': 'pending'})")
assert "being asked again" in out and nposts() == n and st(b)["renewed_by"] == "pending" and st(b)["status"] == "pending_approval" and not cancels(b), out
# given up and canceled at Link: a renew's own cancel is refused there, Link says canceled, and the new prompt goes out
b = ask(); add(id=b, approve_by=ago(minutes=11)); run("wait", b, "--wake"); no_cancel.touch(); link_says("canceled"); run("renew", b); no_cancel.unlink(); link_says("pending_approval")
assert st(b)["renewed_by"].startswith("lsrq_")
for b in json.loads(run("list", "--json")):   # none of these stays open: they would fill the month's cap
    if b["id"] not in before and b["status"] in ("pending_approval", "approved") and b.get("renewed_by") != "pending": run("cancel", b["id"])

# approved in Link, and nobody ever fetched the card: never asked again
b = ask(); link_says("approved"); add(id=b, approve_by=ago(minutes=11)); run("sweep"); add(id=b, expires_at=ago(minutes=1)); s = swept(b)
assert s["status"] == "expired" and cancels(b) == 1 and "approved" in run("renew", b, code=1)
# the same with no sweep in between: renew asks Link itself, while the buy is open and once a list has let it run out
b = ask(); link_says("approved"); add(id=b, approve_by=ago(minutes=1)); n = len(argvs()); out = run("renew", b, code=1)
assert "fetches the card" in out and not cancels(b) and not [a for a in argvs()[n:] if a[1] == "create"]; run("wait", b); assert st(b)["status"] == "approved"
b = ask(); link_says("approved"); add(id=b, approve_by=ago(hours=3), expires_at=ago(minutes=1)); n = nposts(); s = st(b)
assert s["status"] == "expired" and s["was_approved"] and nposts() == n + 1 and "has run out" in last_post() and "approved" in run("renew", b, code=1)
# Link gives no answer: not asked again, neither now nor, if that was its last word before the cancel, later
b = ask(); add(id=b, status="expired", approve_by=ago(minutes=1)); (fake / "poll_timeouts").write_text("1"); assert "doesn't say" in run("renew", b, code=1) and not st(b).get("renewed_by")
b = ask(); add(id=b, approve_by=ago(minutes=1), expires_at=ago(minutes=1)); (fake / "poll_timeouts").write_text("1"); assert st(b)["status"] == "expired"
assert "gave no answer" in run("renew", b, code=1); (fake / "poll_timeouts").unlink()
# the watcher died with the card file written and the answer not: fetched again while it is fresh, over once it isn't
b = ask(); link_says("approved"); add(id=b, approve_by=ago(minutes=11)); card(b).write_text("{}"); n = nposts(); s = swept(b)
assert s["status"] == "pending_approval" and nposts() == n + 1 and "Approved in Link" in last_post(); run("wait", b); assert st(b)["status"] == "approved" and card(b).is_file()
b = ask(); add(id=b, approve_by=ago(hours=7)); card(b).write_text("{}"); os.utime(card(b), (1, 1)); n = nposts(); s = st(b)
assert s["status"] == "expired" and not card(b).exists() and cancels(b) == 1 and nposts() == n + 1 and "has run out" in last_post() and "approved" in run("renew", b, code=1)

# --- a line cut short by a crash takes no other line with it ---
b = ask()
with (state / "buys.jsonl").open("a") as f: f.write('{"at": "2026-')
run("cancel", b); assert st(b)["status"] == "canceled"

# --- a second waiter never writes over a buy that has moved on ---
b = approved(); add(id=b, status="pending_approval"); link_says("approved")
w = subprocess.Popen([sys.executable, "-I", "-c", f"""
import sys; sys.argv = ['buy.py']; sys.path.insert(0, {str(CORE)!r}); import buy, types
real = buy.link
def link(*a, **k):
    r = real(*a, **k); buy.record({{'ev': 'test', 'id': {b!r}, 'status': 'checkout started'}}); return r
buy.link = link; buy.sweep = lambda: []; buy.cmd_wait(types.SimpleNamespace(id={b!r}, timeout=5, wake=False))"""], env=ENV, stdout=subprocess.PIPE, text=True)
assert "checkout started" in w.communicate(timeout=60)[0] and ledger(b)[-1]["status"] == "checkout started" and card(b).is_file()

# --- a dead checkout that never pressed: approved again, and a new try works; a boxed agent's buy is canceled ---
assert st(b)["status"] == "approved" and card(b).is_file()
add(id=b, status="checkout started", boxed=True); n = nposts()
assert st(b)["status"] == "canceled" and not card(b).exists() and cancels(b) == 1 and nposts() == n + 1 and "nothing was bought" in last_post()

# --- the checkout, stopped before the button: approved again. Pressed and clean: waits for done, whatever the sweep, cancel or renew try ---
b = approved(); plan(exit=4); record(b, 4)
assert json.loads((tmp / "seen").read_text())["status_seen"] == "checkout started" and st(b)["status"] == "approved" and card(b).is_file()
plan(press=True); out = record(b, 0); assert "then: hive buy done" in out
assert [e["status"] for e in ledger(b) if e.get("status")][-3:] == ["checkout started", "ordered, not confirmed", "ordered, not confirmed"]
add(id=b, expires_at=ago(minutes=1)); os.utime(card(b), (1, 1))
assert st(b)["status"] == "ordered, not confirmed" and card(b).is_file() and not cancels(b)
assert "never cancel" in run("cancel", b, code=1) and "one card, one purchase" in record(b, 2) and "approved" in run("renew", b, code=1)
odd = tmp / "receipt-1766549012345.png"; odd.write_text("png")
assert "rename the file" in run("done", b, "--recording", str(video), "--receipt", str(odd), code=1) and card(b).is_file() and not cancels(b)
run("done", b, "--recording", str(video), "--receipt", str(receipt), "--charged", "12.34")
assert st(b)["status"] == "done" and not card(b).exists() and cancels(b) == 1
# the recorder takes its own press back: approved again. Only one of its two notes, or a kill between them: the owner looks
both = {"typed": True, "at_button": True, "placed": False}
for p, ends in ((dict(held=True, used=both), "approved"), (dict(held=True), "check the order"), (dict(used=both), "check the order"), (dict(held=True, used={**both, "at_button": False}), "check the order")):
    b = approved(); plan(press=True, exit=4, **p); record(b, 4); assert st(b)["status"] == ends, p
    if ends == "approved": run("cancel", b); assert st(b)["status"] == "canceled" and cancels(b) == 1 and not card(b).exists()
# a press after the card, and the order button never seen again: it may have ordered. Seen again: it didn't
for used, ends in (({"after": 1}, "check the order"), ({"after": 1, "at_button": False}, "check the order"), ({"after": 2, "at_button": True}, "approved"), ({"after": 0}, "approved"),
                   ({"typed": True, "at_button": False}, "check the order"), ({"after": 0, "typed": True}, "check the order"), ({"typed": True, "at_button": True}, "approved")):
    b = approved(); plan(used=used, exit=4); record(b, 4); assert st(b)["status"] == ends, used
# the recorder's note cut to nothing: the card was typed and nobody knows more, so the owner looks
for cut in ("", '{"at"', "[]"):
    b = approved(); plan(cut=cut, exit=4); record(b, 4); assert st(b)["status"] == "check the order", cut
# steps that type the card need a place step: nothing starts
b = approved(); (tmp / "seen").unlink(); np = tmp / "noplace.json"
for form in (lambda l: l, lambda l: {"mask_css": [], "steps": l}):
    np.write_text(json.dumps(form([{"type": "#cc", "value": "$card.number"}, {"click": "#buy"}])))
    assert "no place step" in run("record", b, "--steps", str(np), code=1) and not (tmp / "seen").exists() and st(b)["status"] == "approved"
# too little free memory: a machine that runs out stops programs, and a checkout stopped with the card in may have ordered. Nothing starts
def mem(free, swap=0): p = tmp / "meminfo"; p.write_text(f"MemTotal: {30 << 20} kB\nMemAvailable: {int(free * 1024) << 10} kB\nSwapTotal: {8 << 20} kB\nSwapFree: {int(swap * 1024) << 10} kB\n"); ENV["HIVE_BUY_MEMINFO"] = str(p)
b = approved(); (tmp / "seen").unlink(missing_ok=True); plan(); n = len(ledger(b)); was = ENV["HIVE_BUY_MEMINFO"]; mem(1.5); out = record(b, 1)
assert "not enough free memory for a checkout: 1.5 GB free" in out and "again in about 10 minutes" in out and "the approval still stands" in out, out
assert not (tmp / "seen").exists() and st(b)["status"] == "approved" and len(ledger(b)) == n and card(b).is_file(), "nothing started, nothing written"
mem(6); record(b, 0); assert (tmp / "seen").exists(), "6 GB is room enough"
# the account's own limit, tighter than the machine's: what its file cache holds is free, its swap counts only as far as the machine has any
def limit(used, cache=0, high=20480, swap=0, inner="max"):
    for d, h, u in ((tmp / "cg" / "acct", high, used), (tmp / "cg" / "acct" / "agent", inner, 900)):
        d.mkdir(parents=True, exist_ok=True)
        for f, v in (("high", h), ("max", "max"), ("current", u), ("swap.max", swap), ("swap.current", 0)): (d / f"memory.{f}").write_text(f"{v if v == 'max' else int(v) << 20}\n")
        (d / "memory.stat").write_text(f"anon 5\ninactive_file {cache << 20}\nactive_file 0\nslab_reclaimable 0\n")
mem(12); ENV["HIVE_BUY_CGROUP"] = str(tmp / "cg" / "acct" / "agent")
for kw, free in (({"used": 19456}, "1.0"), ({"used": 21504}, "0.0"), ({"used": 18432, "swap": 4096}, "2.0"), ({"used": 5000, "inner": 2048}, "1.1")):
    (tmp / "seen").unlink(missing_ok=True); b = approved(); plan(); limit(**kw); out = record(b, 1)
    assert f"{free} GB free with swap under this account's own memory limit" in out and "the approval still stands" in out, (kw, out)
    assert not (tmp / "seen").exists() and st(b)["status"] == "approved", kw
for kw in ({"used": 19456, "cache": 6000}, {"used": 5000}, {"used": 30000, "high": "max"}):
    (tmp / "seen").unlink(missing_ok=True); b = approved(); plan(); limit(**kw); record(b, 0); assert (tmp / "seen").exists(), kw
mem(12, 4); limit(used=18432, swap=4096); (tmp / "seen").unlink(); b = approved(); plan(); record(b, 0); assert (tmp / "seen").exists(), "swap the machine has"
del ENV["HIVE_BUY_CGROUP"]
ENV["HIVE_BUY_MEMINFO"] = was
# a shop saved as NO after the person approved (buy-rules.json): a real buy's checkout doesn't start and its card stays unused; a test one does
(state / "buy.json").write_text('{"month_max": 5000}')   # the buys here add up; test_buy_caps.py has the cap
def ruled(b, verdict): (state / "buy-rules.json").write_text(json.dumps({re.search(r"//([^/]+)", st(b)["url"])[1]: {"verdict": verdict, "why": "robots.txt bars its checkout", "at": str(dt.date.today())}}))
b = approved(); add(id=b, test=False); ruled(b, "NO"); (tmp / "seen").unlink(missing_ok=True); plan(); n = len(ledger(b)); out = record(b, 1)
assert "no agent buys at Shop" in out and "robots.txt bars its checkout, read" in out and f"buy cancel {b}" in out and "unpaid order" not in out, out
assert not (tmp / "seen").exists() and st(b)["status"] == "approved" and len(ledger(b)) == n, "nothing started, nothing written"
add(id=b, coupon={"name": "x", "amount": 100}); assert "cancel the unpaid order at the shop" in record(b, 1) and not (tmp / "seen").exists()
add(id=b, coupon=None); url = st(b)["url"]
for odd in (url.replace(".example/", ".example./"), url.replace(".example/", ".example\\")): add(id=b, url=odd); assert "no agent buys at Shop" in record(b, 1) and not (tmp / "seen").exists(), odd   # an address from before asks refused these
add(id=b, url=url); ruled(b, "TRY"); record(b, 0); assert (tmp / "seen").exists(), "a TRY starts"
b = approved(); ruled(b, "NO"); (tmp / "seen").unlink(); record(b, 0); assert (tmp / "seen").exists(), "a test buy starts"
(state / "buy-rules.json").unlink()
# a hung checkout is stopped, and its buy is free again
b = approved()
plan(sleep=60); out = run("record", b, "--steps", str(steps), code=1, env={**ENV, "HIVE_BUY_RUN_MAX": "2"}); assert "still going" in out and st(b)["status"] == "approved"
plan(press=True, sleep=60); run("record", b, "--steps", str(steps), code=1, env={**ENV, "HIVE_BUY_RUN_MAX": "2"}); assert st(b)["status"] == "check the order"
# the owner's post didn't go out: every sweep tries again until one does, then no more
b = approved(); plan(press=True, exit=4); (tmp / "mute").touch(); n = nposts(); record(b, 4); assert st(b)["status"] == "check the order" and nposts() == n
(tmp / "mute").unlink(); st(b); assert nposts() == n + 1 and f"checked {b} --ordered" in last_post(); st(b); assert nposts() == n + 1
# one buy the sweep can't settle doesn't stop the others
b, c = ask(), ask(); add(id=b, expires_at=ago(minutes=1)); add(id=c, expires_at=ago(minutes=1)); card(b).mkdir(); run("list"); assert st(c)["status"] == "expired" and st(b)["status"] == "pending_approval"
card(b).rmdir(); assert st(b)["status"] == "expired"
# nor does a folder where its lock should be, a stray thing among the cards, or a ledger line that is no record
b, c = ask(), ask(); add(id=b, expires_at=ago(minutes=1)); add(id=c, expires_at=ago(minutes=1)); l = state / "buy-locks" / f"{b}.lock"; l.unlink(missing_ok=True); l.mkdir()
stray = state / "buy-cards" / "stray.json"; stray.mkdir()
with (state / "buys.jsonl").open("a") as f: f.write("5\n")
out = run("sweep"); assert "stray.json" in out and b in out and st(c)["status"] == "expired" and st(b)["status"] == "pending_approval", out
l.rmdir(); stray.rmdir(); assert st(b)["status"] == "expired"
# clean, but nobody brought the receipt in 6 h
b = approved(); plan(press=True); record(b, 0); n = nposts(); add(at=ago(hours=5), id=b); assert st(b)["status"] == "ordered, not confirmed"
add(at=ago(hours=7), id=b); assert st(b)["status"] == "check the order" and nposts() == n + 1 and "@person" not in last_post() and not cancels(b)

# --- pressed and not clean (any exit, or only the recorder's own file says so): the owner looks; agents can't cancel, close, rerun, renew or ask there ---
for how, code in ((True, 4), (True, 3), (True, 5), (True, 6), (True, 1), ("file", 4)):
    b = approved(shop=f"Doubt {code}{how}", url=f"https://doubt{code}{str(how).lower()}.example/a"); plan(press=how, exit=code); n = nposts(); out = record(b, code)
    assert st(b)["status"] == "check the order" and not card(b).exists() and not cancels(b) and nposts() == n + 1, (how, code)
    assert "don't cancel it" in out and f"hive buy checked {b} --ordered" in last_post(), out
assert "owner" in run("cancel", b, code=1) and "owner" in run("done", b, "--recording", str(video), "--receipt", str(receipt), code=1)
assert "one card, one purchase" in record(b, 2) and "approved" in run("renew", b, code=1) and st(b)["status"] == "check the order"
n = len(argvs())
for m, u in (("doubt  4FILE", "https://elsewhere.example/x"), ("Other", "https://www.doubt4file.example/b"), ("Other", "https://pay.doubt4file.example/b")):
    assert "waits for the owner" in ask(shop=m, url=u, code=1), (m, u)
assert len(argvs()) == n; ask(shop="Other", url="https://notdoubt4file.example/b")
lapsed = ask(shop="Other", url="https://later.example/b"); add(id=lapsed, status="expired", approve_by=ago(minutes=1), url="https://doubt4file.example/z")
assert "waits for the owner" in run("renew", lapsed, code=1) and not st(lapsed).get("renewed_by")
# the owner's word: a real buy takes it from no agent
add(id=b, test=False); assert "only the owner" in run("checked", b, "--ordered", code=1) and st(b)["status"] == "check the order"
run("checked", b, "--ordered", "--charged", "12.34", env=OWNER); s = st(b)
assert s["status"] == "done" and s["charged"] == 1234 and cancels(b) == 1 and "was ordered" in last_post()
assert "is done" in run("checked", b, "--not-ordered", code=1, env=OWNER)
b = approved(); plan(press=True, exit=4); record(b, 4); run("checked", b, "--not-ordered", env=OWNER)
assert st(b)["status"] == "canceled" and cancels(b) == 1 and "no order" in last_post() and "approved" in run("renew", b, code=1)
b = approved(); add(id=b, test=False); plan(press=True, exit=4); record(b, 4); assert last_post().startswith("@person ")

# --- while a checkout runs, nothing else touches the buy; killed whole, the sweep settles it by whether the button was pressed ---
for press, ends in ((True, "check the order"), (False, "approved")):
    b = approved(); plan(press=press, sleep=60)
    p = subprocess.Popen([sys.executable, "-I", str(CORE / "buy.py"), "record", b, "--steps", str(steps)], env=ENV, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    until((tmp / "up").exists); node = json.loads((tmp / "seen").read_text())["pid"]; now_ = "ordered, not confirmed" if press else "checkout started"
    add(id=b, expires_at=ago(minutes=1)) if press else None
    assert st(b)["status"] == now_ and card(b).is_file()
    assert "is busy" in run("cancel", b, code=1) and "is busy" in run("record", b, "--steps", str(steps), code=1)
    os.kill(p.pid, signal.SIGKILL); p.wait()   # only the wrapper: node goes on, so the buy is still held
    assert st(b)["status"] == now_ and card(b).is_file(), "an orphaned node still holds its buy"
    os.kill(node, signal.SIGKILL); until(lambda: st(b)["status"] != now_)
    assert st(b)["status"] == ends and card(b).exists() == (not press) and not cancels(b)

# --- a recorder from before these states: approved in the ledger, pressed in its own file ---
b = approved(); d = state / "buy-recordings" / b; d.mkdir(parents=True); (d / "card-used.json").write_text('{"placed": true}')
assert "owner" in run("cancel", b, code=1) and st(b)["status"] == "check the order" and not cancels(b)
b = approved(); d = state / "buy-recordings" / b; d.mkdir(parents=True); (d / "card-used.json").write_text('{"placed": true}'); add(id=b, expires_at=ago(minutes=1))
assert st(b)["status"] == "check the order" and not cancels(b)

# --- the money: whatever Link approved stays on the month; nothing here ever printed or posted a card number ---
assert "4242424242424242" not in posts.read_text() + (state / "buys.jsonl").read_text()
# --- which folder holds the books: a stray ~/.hive never hides an h2 hive's ~/.h2; a hive with only ~/.hive uses that ---
import datetime as _d
def home(name, *dirs, core="h2", books=".h2"):
    h = tmp / name; (h / "core").mkdir(parents=True); (h / "core" / core).write_text("#!/bin/sh\n"); (h / "core" / core).chmod(0o755)
    for d in dirs: (h / d).mkdir()
    b = h / books; now = ago(minutes=5)
    (b / "buys.jsonl").write_text(json.dumps({"at": now, "ev": "ask", "id": "lsrq_books", "status": "pending_approval", "merchant": "Books", "url": "https://books.test/", "amount": 1234, "currency": "usd", "test": True, "thread": "t1", "by": "tester"}) + "\n"
                                  + json.dumps({"at": now, "ev": "done", "id": "lsrq_books", "status": "done"}) + "\n")
    (b / "buy-rules.json").write_text(json.dumps({"no.test": {"verdict": "NO", "why": "robots.txt bars its checkout", "at": str(_d.date.today())}}))
    e = {k: v for k, v in ENV.items() if k not in ("HIVE_CMD", "HIVE_BUY_HOME", "HIVE_ORDER_HOME")}; e["HOME"] = str(h)
    return e
for name, dirs, core, books in (("both", (".hive", ".h2"), "h2", ".h2"), ("h2only", (".h2",), "h2", ".h2"), ("hiveonly", (".hive",), "hive", ".hive"), ("oldboth", (".hive", ".h2"), "hive", ".hive")):
    e = home(name, *dirs, core=core, books=books)
    o = run("audit", code=1, env=e); assert "test buys done 1" in o, (name, o)   # (exit 1: Link never approved this one)
    # what the other folder's books hold for this month still counts, once: the same buy in both is one buy
    if len(dirs) == 2:
        old = tmp / name / next(d for d in dirs if d != books); at = ago(minutes=5)
        (old / "buys.jsonl").write_text("".join(json.dumps({"at": at, "ev": "ask", "id": i, "status": "done", "amount": n, "currency": "usd", "first_asked": at}) + "\n" for i, n in (("lsrq_old", 5000), ("lsrq_books", 1234))))
        assert "$62.34 asked so far this month" in run("caps", "show", env=e), name
        (old / "buys.jsonl").unlink(); assert "$12.34 asked so far this month" in run("caps", "show", env=e), name
    q = tmp / f"{name}-shops.json"; q.write_text(json.dumps({"why": "The first shop has the lowest total and ships in two days.", "shops": [
        {"name": n, "url": f"https://{h}/item", "total": tot, "shipping": "2.00", "stock": "in stock", "arrives": "in 2 days", "pays": "link", "quoted": str(_d.date.today())} for n, h, tot in (("No", "no.test", "12.34"), ("Other", "other.test", "13.34"))]}))
    o = subprocess.run([sys.executable, "-I", str(CORE / "buy.py"), "ask", "--thread", "t1", "--merchant", "No", "--url", "https://no.test/item", "--item", "A part", "--amount", "12.34", "--shipping", "2.00", "--tax", "0.34",
                        "--why", "A purchase that must be refused, because the shop's own rules bar agents.", "--shops", str(q), "--check"], env=e, capture_output=True, text=True)
    assert o.returncode and "robots.txt bars its checkout" in o.stdout + o.stderr, (name, o.stdout, o.stderr)
    for m in ("order", "drafts"):
        d = subprocess.run([sys.executable, "-c", f"import sys; sys.path.insert(0, {str(CORE)!r}); import {m}; print({m}.HIVE_DIR)"], env=e, capture_output=True, text=True).stdout.strip()
        assert d == str(tmp / name / books), (name, m, d)

# --- an order the owner found after Link said it was paid: the audit says why no approval is written down ---
state = tmp / "h2paid"; ENV["HIVE_BUY_HOME"] = OWNER["HIVE_BUY_HOME"] = str(state); b = ask(); link_says("succeeded"); once(b); run("checked", b, "--ordered", "--charged", "12.34", env=OWNER)
o = run("audit", code=1); assert "link_approved breach: Link says its payment went through, and no checkout of it ran here: no approval from Link in the ledger" in o, o

shutil.rmtree(tmp); print("ok")
