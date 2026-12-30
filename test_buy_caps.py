#!/usr/bin/env python3
"""goal-to-board G5b: buying caps are proposed from the intake's budget on an Approve card and set only by the person's yes. While the card
waits the caps file is untouched, a No leaves it untouched, a yes writes exactly the proposed numbers, a budget over the default proposes the
default with a plain why, and nothing here ever raises a cap already in force. The flag (config.json "buy-caps", read from the config.json
beside the hive command, or HIVE_CORE_CONFIG) is off by default. G8c: a fresh state with no buy.json still holds a month to $500."""
import itertools, json, os, subprocess, sys, tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
tmp = Path(tempfile.mkdtemp(prefix="buycaps-")); state = tmp / "h2"; cfg = tmp / "config.json"
answer = tmp / "answer"; asks = tmp / "asks.txt"
h2stub = tmp / "h2stub"
h2stub.write_text(f"""#!/bin/sh
if [ "$1 $2" = "approve ask" ]; then n=$(ls {tmp}/card-* 2>/dev/null | wc -l); id=$(printf 'c0ffee%02d' "$n"); touch {tmp}/card-$id
  printf '%s\\n' "$*" >> {asks}; echo "abcdef012345 posted"; echo "$id"; exit 0; fi
if [ "$1 $2" = "approve status" ]; then cat {answer}; exit 0; fi
exit 9
""")
h2stub.chmod(0o755)
ENV = {**os.environ, "HIVE_CMD": "hive", "HIVE_BUY_MEMINFO": str(HERE / "testdata" / "meminfo"), "HIVE_BUY_HOME": str(state), "HIVE_BIN": str(h2stub), "HIVE_NAME": "tester",
       "HIVE_LINK_CLI": str(HERE / "testdata" / "fake_link_cli.py"), "FAKE_LINK_DIR": str(tmp), "HIVE_BUY_NOWATCH": "1", "HIVE_BUY_NOPOST": "1"}
CONF = state / "buy.json"

def run(*a, ok=True, code=None, env=None, n=itertools.count(1)):
    if a[0] == "ask": a = [f"{x} {next(n)}" if a[i - 1] == "--item" else x for i, x in enumerate(a)]   # a part of its own: only the caps stop one here
    p = subprocess.run([sys.executable, "-I", str(HERE / "buy.py"), *a], env=env or ENV, capture_output=True, text=True)
    if code is not None: assert p.returncode == code, f"{a}: exit {p.returncode}, want {code}\n{p.stdout}\n{p.stderr}"
    else: assert (p.returncode == 0) == ok, f"{a}: exit {p.returncode}\n{p.stdout}\n{p.stderr}"
    return p.stdout, p.stderr
def propose(budget):
    out, _ = run("caps", "propose", "--thread", "t1", "--budget", budget)
    return out.split()[0]
def conf(): return json.loads(CONF.read_text()) if CONF.exists() else None

# off by default: no card is made
_, err = run("caps", "propose", "--thread", "t1", "--budget", "CAD 80 all-in", ok=False)
assert "off here" in err and not asks.exists()
cfg.write_text(json.dumps({"buy-caps": "on"}))   # beside the hive command (HIVE_BIN), as a release's core/config.json is
_, err = run("caps", "propose", "--thread", "t1", "--budget", "CAD 80 all-in", ok=False, env={**ENV, "HIVE_CORE_CONFIG": str(tmp / "none.json")})
assert "off here" in err and not asks.exists(), "HIVE_CORE_CONFIG names the config when set"

# a card that waits leaves the caps file untouched (here: no file at all, and an existing one byte for byte)
card = propose("CAD 80 all-in")
assert "at most $80.00 an order and $80.00 a month" in asks.read_text(), asks.read_text()
answer.write_text("pending\n")
out, _ = run("caps", "apply", card, code=3)
assert out.split()[0] == "pending" and conf() is None
state.mkdir(exist_ok=True); CONF.write_text('{"max": 150, "note": "mine"}'); before = CONF.read_bytes()
run("caps", "apply", card, code=3)
assert CONF.read_bytes() == before

# a No leaves it untouched, and the card stays answered
answer.write_text("denied\n")
out, _ = run("caps", "apply", card)
assert out.split()[0] == "denied" and CONF.read_bytes() == before
answer.write_text("approved\n")
out, _ = run("caps", "apply", card)
assert out.split()[0] == "denied" and CONF.read_bytes() == before, "a later yes doesn't revive a card the person said No to"

# a yes writes exactly the proposed numbers (other keys kept)
CONF.unlink()
card = propose("$120")
answer.write_text("approved\n")
assert conf() is None
out, err = run("caps", "apply", card)
assert out.split()[0] == "applied" and conf() == {"max": 120.0, "month_max": 120.0}, conf()
out, _ = run("caps", "apply", card)   # applying again changes nothing
assert out.split()[0] == "applied" and conf() == {"max": 120.0, "month_max": 120.0}

# a budget over the default proposes the default, with a plain why
CONF.unlink()
card = propose("about $1,200 for everything")
last = asks.read_text().splitlines()[-1]
assert "at most $200.00 an order and $500.00 a month" in last and "more than an agent may propose" in last and "only you can raise" in last, last
run("caps", "apply", card)
assert conf() == {"max": 200.0, "month_max": 500.0}, conf()

# never a raise: with lower caps in force, the proposal keeps them, and a yes can't lift them either
CONF.write_text('{"max": 50, "month_max": 60}')
card = propose("CAD 300")
last = asks.read_text().splitlines()[-1]
assert "at most $50.00 an order and $60.00 a month" in last and "already holds" in last, last
prop = state / "buy-caps" / f"{card}.json"
p = json.loads(prop.read_text()); p.update(max=999, month_max=9999); prop.write_text(json.dumps(p))   # a tampered proposal
run("caps", "apply", card)
assert conf() == {"max": 50.0, "month_max": 60.0}, conf()

# the monthly cap holds an ask: two buys of $40 this month against a $60 month
ASK = ["ask", "--thread", "t1", "--merchant", "DigiKey", "--url", "https://www.digikey.ca/x", "--item", "Soil sensor parts",
       "--detail", "3 x capacitive soil sensor", "--amount", "40.00", "--shipping", "5.00", "--tax", "1.00",
       "--why", "The plant monitor's three sensors, the cheapest shop that ships to Ontario this week.", "--test"]
run(*ASK)
_, err = run(*ASK, ok=False)
assert "monthly cap of $60.00" in err, err
out, _ = run("caps", "show")
assert "per month: $60.00, $40.00 asked so far this month" in out, out
# a cap that won't read as a finite number blocks buying, and a yes can't lift it (NaN slips past min())
CONF.write_text('{"max": NaN, "month_max": Infinity}')
out, _ = run("caps", "show")
assert "per order: $0.00" in out and "per month: $0.00" in out, out
card = propose("$100")
assert "with no conversion" in asks.read_text().splitlines()[-1]
run("caps", "apply", card)
assert conf() == {"max": 0.0, "month_max": 0.0}, conf()
_, err = run(*ASK, ok=False)
assert "cap" in err, err

# G8c: a fresh install (no buy.json at all) still has a monthly cap: $500, so a third $190 ask in a month is refused
fresh = tmp / "fresh"; FENV = {**ENV, "HIVE_BUY_HOME": str(fresh)}
BIG = [x if x != "40.00" else "190.00" for x in ASK]
out, _ = run("caps", "show", env=FENV)
assert "per month: $500.00 (the default), $0.00 asked" in out, out
run(*BIG, env=FENV); run(*BIG, env=FENV)
_, err = run(*BIG, ok=False, env=FENV)
assert "over the default monthly cap of $500.00" in err and not (fresh / "buy.json").exists(), err
FCONF = fresh / "buy.json"; FCONF.write_text('{"max": 200}')   # a buy.json with no month_max holds the default too
_, err = run(*BIG, ok=False, env=FENV)
assert "monthly cap of $500.00" in err, err
# G8d (review 1 of hive-buy): a buy Link approved stays on the month whatever ends it, since its card may have been charged. A cancel after
# the card was handed out, or the sweep marking it expired 6 h on (even when Link refuses the revoke), doesn't give the $190 back.
import re, time
def approved_buy(e):
    (tmp / "status").unlink(missing_ok=True)
    out, _ = run(*BIG, env=e); bid = re.findall(r"lsrq_test\d+", out)[-1]
    (tmp / "status").write_text("approved"); run("wait", bid, "--timeout", "20", env=e); (tmp / "status").unlink()
    return bid
for how in ("cancel", "sweep"):
    st = tmp / f"ended-{how}"; E = {**ENV, "HIVE_BUY_HOME": str(st)}
    if how == "sweep": (tmp / "cancel_fail").write_text("")
    for _ in range(2):
        bid = approved_buy(E)
        if how == "cancel": run("cancel", bid, env=E)
        else:
            for c in (st / "buy-cards").glob("*.json"): os.utime(c, (time.time() - 7 * 3600,) * 2)
            out, _ = run("sweep", env=E); assert bid in out, out
    (tmp / "cancel_fail").unlink(missing_ok=True)
    assert {json.loads(l).get("status") for l in (st / "buys.jsonl").open() if json.loads(l).get("ev") in ("cancel", "sweep")} == \
        {"canceled" if how == "cancel" else "expired"}, how
    out, _ = run("caps", "show", env=E)
    assert "$380.00 asked so far this month" in out, (how, out)
    _, err = run(*BIG, ok=False, env=E)
    assert "over the default monthly cap of $500.00" in err, (how, err)
# a buy that ended before any card (denied at Link, or canceled while it waited) still leaves the month
st = tmp / "ended-early"; E = {**ENV, "HIVE_BUY_HOME": str(st)}
out, _ = run(*BIG, env=E); run("cancel", re.findall(r"lsrq_test\d+", out)[-1], env=E)
out, _ = run("caps", "show", env=E)
assert "$0.00 asked so far this month" in out, out
print("test_buy_caps: ok")
