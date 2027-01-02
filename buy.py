#!/usr/bin/env python3
"""hive buy: an agent asks to buy parts, the person approves (or declines) the exact purchase in their Link app, and the agent gets a
one-time card for that one checkout. Stripe Link's Agent Wallet (link-cli) does the money side; this keeps the hive's rules around it.

The rules, enforced here where code can (the hive's reviewer ruled them; `hive buy audit` scores every buy against them):
  1. The person's approval in the Link app is the only go to spend. Nothing here approves: link() runs only spend-request create,
     retrieve and cancel and auth status, and refuses any approve, policy or recurring flag however it is spelt.
  2. One card, one purchase: the request names the merchant, the items and the FULL checkout total (shipping and tax stated, even
     when 0). A cart that comes out higher or different means cancel and ask again; a card is never kept or reused.
  3. One-time only: no recurring request can be made from here.
  4. The card is a credential: link-cli writes it to a 0600 file under ~/.hive/buy-cards (a 0700 dir); stdout, the ledger and the
     board only ever see the last four digits. The file is deleted, and the card canceled at Link, at done, cancel, decline or expiry
     (every hive buy call sweeps, and the hive-buy-sweep timer does every 10 min). All agents share one user: 0600 keeps out other
     users, not other agents.
  5. done requires the checkout recording and the receipt, and attaches both in the thread.
  6. Signing in to Link is the person's step. They start it from Settings › Buying and approve it in their Link app. Agents never
     run `link-cli auth login`: link() refuses it, and only the dashboard (modules/dash, the person's own session) starts it.

  hive buy ask --thread T --merchant NAME --url URL --item TEXT [--detail TEXT] --amount 37.63 --shipping 0 --tax 2.13 --why TEXT
             [--line "name;qty;unit price"]... [--currency usd] [--test] --shops SHOPS.json [--chosen POST]
                                    SHOPS: the 2-4 best shops compared, best first (total, stock, arrival, how each pays, the day
                                    quoted: a real ask refuses a quote over 7 days old: re-quote with record --dry; "charges": at order,
                                    or at shipping, which a Link card can't pay). A real ask is refused at a shop whose own rules bar
                                    agents (a NO under 30 days old in buy-rules.json: see order.py), and so is its renewal. If the
                                    best can't take a Link card, nothing is asked: the card offers the next Link shop, a quote by
                                    email, or the person paying it themselves, and exits 7; only the person's post (--chosen) that
                                    answers 1 there, or names the shop, lets the Link shop go ahead
                                    Refused while this agent's ask for the same item in this thread is still going; it says what to do
             [--no-watch]           ask starts a detached watcher (buy.py wait ID --wake) that posts the answer and wakes the
                                    asking agent with an @mention, so the agent ends its turn instead of blocking
  hive buy wait ID [--timeout 1800]   wait for the person's answer in Link; on approval the card goes to its 0600 file
  hive buy renew ID [--force]         Link's approval prompt lapses after 30 min; this re-sends the identical request (same
                                    merchant, items, total) once its prompt lapsed, for up to 24 h from the first ask. It
                                    approves nothing: the person still approves in Link (also the dashboard's "Ask Link again")
  hive buy card ID                    where the card file is and what it may be used for (never the number itself)
  hive buy record ID --steps STEPS.json [--contact FILE] [--session FILE]  the checkout in Chrome on screen record, fields masked,
                                    frames OCR'd (buy_record.mjs); $contact.* tokens come from ~/.hive/buy-contact.json (0600, the
                                    person's); --session is a merchant tool's exported sign-in cookies (jlc-cart's checkout.mjs)
  hive buy record --dry --url URL --steps STEPS.json [--contact FILE] [--session FILE] [--max-total N]  a practice run: no card,
                                    placeholders for who and where; only an explicit --contact gives its city, state and zip for
                                    the shipping and tax quote. With --session (a signed-in account shows the person's saved
                                    address) the contact file is required (~/.hive/buy-contact.json by default) and masked whole.
                                    Exit 6 (either run): a 3-D Secure check, the person's step
  hive buy done ID --recording PATH --receipt PATH [--charged 37.63]
  hive buy quote --shop NAME --item ID:QTY [--item ID:QTY]... [--to-button] [--json]   what a shop with a shop file (shops.d/NAME.json,
                                    shopfile.py) asks for exactly these products, delivered to the person's area: a clean browser fills
                                    the cart, reads the total and stops before the card. --to-button walks on to the order button with
                                    no card, to try out a new shop file
  hive buy ask --quote QUOTE --thread T --why TEXT   asks for a quoted cart. Link hears only the shop file's and the shop page's words;
                                    the why goes on the post, marked as the agent's. `record ID` then needs no steps file: it reads the
                                    cart again, closes the buy itself when the shop's page names the approved total, and has one try
  hive buy cancel ID [--why TEXT]
  hive buy checked ID --ordered [--charged N] | --not-ordered   the owner's own, from their terminal: closes a buy in "check the order"
  hive buy list [--all] [--json] | show ID | setup | sweep
  hive buy view --json | contact [--clear] < FORM.json   for the dashboard's Settings › Buying (read only, and the person's form)
  hive buy audit [--scan] [--json]    every finished buy against the six rules, and the measure; exit 1 on a breach

A buy's states: asking (written before Link is asked) > pending_approval > approved > checkout started > ordered, not confirmed
(written just before the order button is pressed) > done. From checkout started on, only the checkout itself, the owner, or the sweep
once the checkout's process is gone moves it. Pressed but not ended clean is "check the order": the owner looks at the shop and runs
checked; until then no agent asks at that shop. Nothing Link ever approved can be renewed.

Ledger: ~/.hive/buys.jsonl, one event per line; a buy's state is its events merged in order. HIVE_LINK_CLI, HIVE_BUY_HOME and HIVE_BIN
override the link-cli binary, the state dir and the hive command used to post (the tests use stubs; H2_ names work too).
The state dir is ~/.hive (~/.h2 on a hive that has only that, or whose command is h2: a stray ~/.hive must not hide its books)."""
import argparse, contextlib, datetime as dt, fcntl, hashlib, json, math, os, re, secrets, shutil, subprocess, sys, tempfile, threading, time, unicodedata, urllib.parse
from pathlib import Path

HOME = Path.home()
def env(name, default=None):
    """HIVE_<name>, or the older H2_<name>, from the environment."""
    return os.environ.get("HIVE_" + name) or os.environ.get("H2_" + name) or default
CMD = env("CMD") or ("h2" if (HOME / "core" / "h2").exists() and not (HOME / "core" / "hive").exists() else "hive")   # the hive's own command
HIVE_DIR = HOME / ".h2" if (HOME / ".h2").exists() and (CMD == "h2" or not (HOME / ".hive").exists()) else HOME / ".hive"   # its state dir
STATE = Path(env("BUY_HOME") or HIVE_DIR)
OLD_LEDGER = None if env("BUY_HOME") else HIVE_DIR.with_name({".h2": ".hive", ".hive": ".h2"}[HIVE_DIR.name]) / "buys.jsonl"   # books kept in the other folder: only the month's total reads them
LEDGER, CARDS, CONF, RECS = STATE / "buys.jsonl", STATE / "buy-cards", STATE / "buy.json", STATE / "buy-recordings"
CONTACT = STATE / "buy-contact.json"  # the person's email, phone, name and delivery address (0600, filled by the person)
LINK = env("LINK_CLI") or str(HOME / ".local" / "bin" / "link-cli")
HIVE = env("BIN") or str(HOME / "core" / CMD)
CAP_USD = 200.0          # the hive's own ceiling per purchase (Link's is 500); the person may change it in buy.json {"max": N}
LINK_MAX_MINOR = 50000
VALID_HOURS = 3          # how long an approved card stays usable; Link's least is 3 h (its default is 7 days)
RENEW_HOURS = 24        # an unanswered ask can be sent to Link again (hive buy renew) for this long after the first
CARD_MAX_AGE = 6 * 3600  # a card file older than this goes, whatever the ledger says
CURRENCIES = {"usd", "cad", "eur", "gbp", "aud"}  # two-decimal ones only, so dollars x 100 is right
FORBIDDEN = ("--approve", "--use-approval-policy", "--approval-detail", "--recurring-interval", "--recurring-interval-count",
             "--no-request-approval", "--credential-type", "--payment-method-id", "--force", "--yes")
ALLOWED = {("spend-request", "create"), ("spend-request", "retrieve"), ("spend-request", "cancel"), ("auth", "status")}
def flag(a): return re.sub(r"[-_]", "", a.split("=")[0]).lower()   # --useApprovalPolicy, --use_approval_policy, --use-approval-policy alike
FORBIDDEN_N = {flag(f) for f in FORBIDDEN}
def forbidden(a):
    n = flag(a)
    return a.startswith("-") and (n in FORBIDDEN_N or n == "y" or (n != "requestapproval" and ("approv" in n or "polic" in n or "recurr" in n)))
OPEN = {"created", "pending_approval", "requires_action"}
# The states this file adds to Link's own. ASKING: written before Link is asked, so an ask that reached it always has a line here.
# STARTED: the checkout is running (it holds the buy's lock). ORDERED: written just before the order button is pressed; the recorder goes back
# to STARTED when it held that press back and the page saw none of it (ev held). CHECK: the
# button was pressed and nobody knows how it ended; only the owner closes that (buy checked).
ASKING, STARTED, ORDERED, CHECK = "asking", "checkout started", "ordered, not confirmed", "check the order"
APPROVED_ONCE = {"approved", STARTED, ORDERED, CHECK}
LIVE = OPEN | APPROVED_ONCE | {ASKING}
ENDED = {"denied", "expired", "failed", "canceled", "succeeded", "done"}
# Link's own words. SETTLED: its answers that end the wait. PAID: a payment is on its way or through (its README names submitted, its code both).
# Anything else, or no word at all, is no answer yet: the ask stays open here, and the sweep cancels it at Link once its time is up.
PAID = {"submitted", "succeeded"}
SETTLED = {"approved", "denied", "expired", "failed", "canceled", "succeeded"}
CARD_LOOKS = 10   # Link can say approved before its answer carries the card: this many looks, 3 s apart, before the yes counts as one without a card
ASK_GRACE = dt.timedelta(minutes=10)   # an open ask this far past its prompt, with no watcher left, is asked about at Link
LINK_TESTED = ("1.6.0",)   # the link-cli versions this file was tested with: a real ask waits for one of them. Add one only after reading what changed in it
RUN_MB = 1500                          # memory a checkout's own browser and recorder may take
RUN_MAX = 45 * 60                      # a checkout still going after this is stopped: a hung browser would hold its buy for ever
DONE_WITHIN = dt.timedelta(hours=6)    # a clean checkout nobody closed with its receipt goes to the owner after this

def now(): return dt.datetime.now(dt.timezone.utc)
def iso(t=None): return (t or now()).isoformat(timespec="seconds")
def die(msg, code=1): print(f"{CMD} buy: {msg}", file=sys.stderr); sys.exit(code)
def _cap(v):
    """A cap as read from buy.json: a NaN, infinite or negative one counts as 0 (buying blocked), never as no cap."""
    v = float(v)
    return v if math.isfinite(v) and v >= 0 else 0.0
def cap_usd():
    try: return _cap(json.loads(CONF.read_text()).get("max", CAP_USD))
    except (OSError, ValueError, TypeError, AttributeError): return CAP_USD

# ---- caps proposed from a product's budget (goal-to-board G5b) ----
# An agent never sets a cap. From the intake's budget it proposes a per-order and a monthly cap on an Approve card (hive approve ask), and
# `hive buy caps apply` writes them only once that card reads approved. A write only ever tightens: each number is at most the release
# default and at most the cap already in force, so no path here raises a spend cap (Red item 1). Raising one stays the person's, by hand.
MONTH_CAP_USD = 500.0    # the monthly cap (calendar month, UTC) when buy.json sets no "month_max", and the most a proposal sets
CAPS = STATE / "buy-caps"   # one proposal per card: {"card", "max", "month_max", "budget", "thread", "state"}
def core_config():
    """The hive's own config.json: HIVE_CORE_CONFIG, else the one beside the hive command this module posts with (the release's core)."""
    if env("CORE_CONFIG"): return Path(env("CORE_CONFIG"))
    cmd = Path(HIVE) if os.sep in HIVE else Path(shutil.which(HIVE) or HOME / "core" / CMD)
    return cmd.resolve().parent / "config.json"
def caps_on():
    """G5b's flag, off by default: "buy-caps": "on" in the core's config.json turns on `hive buy caps propose`."""
    try: return str(json.loads(core_config().read_text()).get("buy-caps", "off")).lower() == "on"
    except (OSError, ValueError, AttributeError): return False
def month_cap_usd():
    """The monthly cap in force: buy.json's "month_max", or MONTH_CAP_USD when it sets none, so a fresh install has one too."""
    try: v = json.loads(CONF.read_text()).get("month_max")
    except (OSError, ValueError, TypeError, AttributeError): return MONTH_CAP_USD
    if v is None: return MONTH_CAP_USD
    try: return _cap(v)
    except (TypeError, ValueError): return 0.0   # a month_max that won't read blocks buying rather than lifting the cap
def month_set():
    try: return json.loads(CONF.read_text()).get("month_max") is not None
    except (OSError, ValueError, TypeError, AttributeError): return False
def month_spent(skip=(), boxed=False):
    """Minor units asked for this calendar month (UTC, by first ask) by every buy still open or done, and by every buy Link ever approved:
    once a card is handed out it may have been charged, so a later cancel, sweep or expiry doesn't take it off the month.
    One not bought yet counts at the most its card can be charged. Buys in a state folder this hive used before count too.
    skip: ids left out; boxed: only what agents in the sandbox asked for."""
    ym = now().strftime("%Y-%m")
    return sum(int(b.get("amount") or 0) + (int(b.get("buffer") or 0) if b.get("status") != "done" else 0) for bid, b in {**(buys(OLD_LEDGER) if OLD_LEDGER else {}), **buys()}.items() if bid not in skip and (b.get("boxed") or not boxed)
               and (b.get("was_approved") or b.get("status") not in {"denied", "expired", "failed", "canceled"})
               and str(b.get("first_asked") or b.get("updated") or "")[:7] == ym)
def month_no(amount, cur, skip=()):
    """Why this much more doesn't fit in the month, or ""."""
    m = month_cap_usd()
    spent = month_spent(skip)
    if spent + amount > round(m * 100):
        return (f"{fmt(amount, cur)} would bring this month's buying to {fmt(spent + amount, cur)}, over the {"person's" if month_set() else "default"} monthly cap of {fmt(round(m * 100), cur)}:"
            " wait for next month or ask the person; only they raise it")
    return ""
def month_check(amount, cur, skip=()):
    no = month_no(amount, cur, skip)
    if no: die(no)
def box_month_no(amount, cur, skip=()):
    """The owner's monthly limit for the sandbox ("box_month_max" in buy.json; none set, no buying from there), as core/buybox.py reads it at the ask."""
    try: v = json.loads(CONF.read_text()).get("box_month_max")
    except (OSError, ValueError, AttributeError): v = None
    most = round(v * 100) if type(v) in (int, float) and 0 < v < 1e6 else 0
    spent = month_spent(skip, boxed=True)
    if spent + amount > most:
        return f"{fmt(amount, cur)} would bring what agents in the sandbox asked for this month to {fmt(spent + amount, cur)}, over the {fmt(most, cur)} set for them"
    return ""
def box_month_check(amount, cur, skip=()):
    no = box_month_no(amount, cur, skip)
    if no: die(no)
def budget_usd(s):
    """The number in an intake budget ("CAD 80 all-in", "$1,200", "about 150 dollars"): the first amount, in its own currency."""
    m = re.search(r"(\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d{1,2}))?", str(s or ""))
    if not m: die(f"--budget {s!r}: no amount in it")
    return float(m.group(1).replace(",", "") + (("." + m.group(2)) if m.group(2) else ""))
def caps_proposal(budget):
    """(per order, per month, the plain why) a budget proposes: the budget, but never above the release default nor the cap in force."""
    b = budget_usd(budget)
    order_now, month_now = cap_usd(), month_cap_usd()
    order = min(b, CAP_USD, order_now)
    month = min(b, MONTH_CAP_USD, month_now)
    why = []
    if b > CAP_USD or b > MONTH_CAP_USD:
        why.append(f"Your budget ({' '.join(str(budget).split())}) is more than an agent may propose: ${CAP_USD:,.0f} an order and ${MONTH_CAP_USD:,.0f} a month"
                   " are the most it asks for, and only you can raise them")
    if order < min(b, CAP_USD): why.append(f"the cap you set already holds an order to ${order_now:,.2f}, so that stays")
    if month < min(b, MONTH_CAP_USD): why.append(f"the monthly cap you set already holds a month to ${month_now:,.2f}, so that stays")
    return round(order, 2), round(month, 2), "; ".join(why)

def money(s, what):
    """Dollars as typed ("37.63", "$37.63", "0") to minor units; refuses anything else or more than two decimals."""
    m = re.fullmatch(r"\$?\s*(\d{1,6})(?:\.(\d{1,2}))?", str(s).strip())
    if not m: die(f"{what} must be an amount like 37.63, got {s!r}")
    return int(m.group(1)) * 100 + int((m.group(2) or "0").ljust(2, "0"))
def fmt(minor, cur="usd"):
    sym = {"usd": "$", "cad": "CA$", "aud": "A$", "eur": "€", "gbp": "£"}.get(cur, cur.upper() + " ")
    return f"{sym}{minor // 100:,}.{minor % 100:02d}"
COUPON_NO = re.compile(r"balance|store ?credit|gift ?card|voucher|wallet|top.?up|recharge|cash ?back|points|余额", re.I)
def coupon_of(s, cur):
    """--coupon "NAME;10.00": one free coupon that is already in the shop's account, or None."""
    if s is None: return None
    m = re.fullmatch(r"([^;\r\n]{1,80});([^;]+)", str(s).strip())
    name = " ".join(m.group(1).split()) if m else ""
    if not name: die("--coupon: want \"name;amount off\", one coupon, its name as the shop's page writes it (at most 80 characters)")
    off = money(m.group(2), "--coupon amount")
    if off <= 0: die("--coupon: the amount off must be more than 0")
    if COUPON_NO.search(name): die(f"--coupon {name!r} reads like a balance or something bought: only a free coupon already in the account may go in an ask")
    return {"name": name, "amount": off}
def coupon_sum(b, cur):
    """The sum in words: $60.61 at the checkout, less the coupon "NEW10" ($10.00): $50.61 to pay."""
    c = b["coupon"]; return f"{fmt(b['amount'] + c['amount'], cur)} at the checkout, less the coupon \"{c['name']}\" ({fmt(c['amount'], cur)}): {fmt(b['amount'], cur)} to pay"
def off_total(b, charged):
    """How a charge breaks the approved total, in words, or "". With a coupon a lower charge is a different order too."""
    cur, amt = b.get("currency") or "usd", b.get("amount")
    if amt is None: return f"charged {fmt(charged, cur)}, and no approved total is recorded"
    if charged > amt: return f"charged {fmt(charged, cur)} > approved {fmt(amt, cur)}"
    return f"charged {fmt(charged, cur)}, not the approved {fmt(amt, cur)} after the coupon" if b.get("coupon") and charged != amt else ""
def kv(s):
    """A value for link-cli's key:value,key:value flags: it splits on commas with no escape, so a comma becomes a semicolon."""
    return re.sub(r"\s*,\s*", "; ", str(s)).replace("\n", " ").strip()

# ---- the ledger ----
def events(ledger=None):
    try: lines = (ledger or LEDGER).read_text(errors="replace").splitlines()
    except OSError: return []
    out = []
    for l in lines:
        try: e = json.loads(l)
        except ValueError: continue
        if isinstance(e, dict): out.append(e)
    return out
LONG = re.compile(r"\b\d{13,19}\b")   # as long as a card number: never written down here, whatever it is
def record(ev):
    STATE.mkdir(parents=True, exist_ok=True)
    ev = {"at": iso(), **ev}
    assert not LONG.search(json.dumps(ev)), "a card number must never reach the ledger"
    with LEDGER.open("ab+") as f:   # on the disk before anything acts on it; a line a crash cut short gets its own end first
        end = f.seek(0, os.SEEK_END); torn = bool(end) and (f.seek(end - 1), f.read(1))[1] != b"\n"
        f.write(b"\n" * torn + json.dumps(ev).encode() + b"\n"); f.flush(); os.fsync(f.fileno())
def buys(ledger=None):
    """Every buy, its events merged in order. was_approved stays once Link approved it. An ask's own line (ASKING) goes when Link's
    answer names it (asked_from) or Link refused it."""
    st, answered = {}, set()
    for e in events(ledger):
        if not e.get("id"): continue
        b = st.setdefault(e["id"], {}); b.update({k: v for k, v in e.items() if k not in ("at", "ev")}, updated=e.get("at"))
        if e.get("status") in APPROVED_ONCE or e.get("unfetched"): b["was_approved"] = True
        if e.get("asked_from"): answered.add(e["asked_from"])
    return {k: b for k, b in st.items() if k not in answered and not b.get("refused")}
def get(bid, exact=False):
    st = buys(); b = st.get(bid)
    if not b and not exact:
        hits = [k for k in st if k.endswith(bid) or k.startswith(bid)]
        if len(hits) == 1: b = st[hits[0]]
    return b or die(f"no buy {bid!r} ({CMD} buy list --all" + (": done, cancel and card want the whole id)" if exact else ")"))

def safe(bid): return re.sub(r"[^A-Za-z0-9_-]", "_", bid)
@contextlib.contextmanager
def held(bid, wait=10.0):
    """This buy's lock, or None when someone else still has it after `wait` seconds. A checkout holds it from start to end, and so does
    its node process (cmd_record hands the descriptor on), so it is free only when both are gone. Whoever takes it reads the buy's
    state again before changing it. Never take it twice in one process."""
    d = STATE / "buy-locks"; d.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(d / f"{safe(bid)}.lock", os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        end, got = time.time() + wait, False
        while not got:
            try: fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB); got = True
            except BlockingIOError:
                if time.time() >= end: break
                time.sleep(0.2)
        yield fd if got else None
    finally: os.close(fd)

# ---- link-cli ----
TIMED_OUT = "link-cli timed out"
NO_WORD = "no answer to the cancel"
def link(*args, timeout=120):
    if tuple(args[:2]) not in ALLOWED: raise SystemExit(f"{CMD} buy: refusing link-cli {' '.join(args[:2])}: only {sorted(ALLOWED)} (rules 1 and 3)")
    bad = [a for a in args if forbidden(str(a))]
    if bad: raise SystemExit(f"{CMD} buy: refusing to pass {bad} to link-cli (rules 1 and 3)")
    argv = [LINK, *args, "--format", "json"]
    try: p = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError: die(f"link-cli not found at {LINK}: {link_install()}")
    except subprocess.TimeoutExpired: return None, TIMED_OUT
    out = (p.stdout or "").strip()
    try: j = json.loads(out) if out else None
    except ValueError: j = None
    if isinstance(j, list): j = next((x for x in reversed(j) if isinstance(x, dict)), None)  # a streamed command answers with a list
    if p.returncode != 0 or (isinstance(j, dict) and j.get("code") and not j.get("id")):
        msg = (j or {}).get("message") if isinstance(j, dict) else None
        code = (j or {}).get("code") if isinstance(j, dict) else None
        if tuple(args[:2]) == ("auth", "status"):   # while the person's sign-in waits, status can print Link's phrase: an agent's transcript never gets it
            return None, f"[{code}]" if isinstance(code, str) and re.fullmatch(r"[\w.-]{1,60}", code) else f"exit {p.returncode}"
        return None, (f"[{code}] " if code else "") + scrub(msg or (p.stderr or out or f"exit {p.returncode}").strip())[:600]
    return j, None
def link_install(): return f"npm i -g --prefix ~/.local @stripe/link-cli@{LINK_TESTED[-1]}"
def link_version():
    """The version link-cli says it is, or None when it gives none."""
    try: p = subprocess.run([LINK, "--version"], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired): return None
    m = re.fullmatch(r"v?(\d+\.\d+\.\d+[\w.+-]{0,40})", (p.stdout or "").strip())
    return m.group(1) if m and p.returncode == 0 else None
def link_strange(v):
    """What is wrong with this link-cli version, or "" for a tested one."""
    if v in LINK_TESTED: return ""
    return (f"this link-cli is {v}" if v else "link-cli didn't say which version it is") + f", and {CMD} buy was tested with {' and '.join(LINK_TESTED)}"
def link_known(test):
    """A real ask goes only through a link-cli whose answers this file was tested with."""
    no = "" if test else link_strange(link_version())
    if no: die(f"{no}. Real asks wait until an agent has read what changed in it and added it to LINK_TESTED in buy.py, or until the tested one is back: {link_install()}")
CARDLIKE = re.compile(r"\b\d(?:[ -]?\d){12,18}\b")   # the same run, typed with spaces or dashes too
def scrub(s): return CARDLIKE.sub("[card]", s or "")

def last4(j):
    c = (j or {}).get("card") or (j if isinstance(j, dict) else {}) or {}
    if not isinstance(c, dict): return None
    for k in ("last4", "last_four"):
        if re.fullmatch(r"\d{4}", str(c.get(k) or "")): return str(c[k])
    n = re.sub(r"\D", "", str(c.get("number") or ""))
    return n[-4:] if len(n) >= 12 else None
def last4_file(p):
    """The last four digits from the 0600 card file; the number is read into memory only and never leaves this function."""
    try: return last4(json.loads(Path(p).read_text()))
    except (OSError, ValueError, AttributeError): return None
def short_url(u): return re.sub(r"^https?://(www\.)?", "", u or "").rstrip("/")

# ---- the card file ----
def card_path(bid): return CARDS / f"{safe(bid)}.json"
def card_dir():
    CARDS.mkdir(parents=True, exist_ok=True); os.chmod(CARDS, 0o700); return CARDS
def shred(bid):
    p = card_path(bid)
    if not os.path.lexists(p): return False
    try:
        if not p.is_symlink():
            fd = os.open(p, os.O_RDWR | getattr(os, "O_NOFOLLOW", 0))
            try: n = os.fstat(fd).st_size; os.write(fd, b"\0" * n); os.fsync(fd)
            finally: os.close(fd)
    except OSError: pass
    p.unlink(missing_ok=True); return True
def revoke(bid, bought=False):
    """Cancel the spend request at Link, which revokes its card: done, cancel and sweep all call this, so a card can't be fetched again.
    Only an answer that says the request is over counts. One that says it was paid is over for a buy known to be bought, and no cancel for any other (paid)."""
    j, err = link("spend-request", "cancel", bid); s = says(j)
    return err or (None if s in SETTLED - {"approved"} - (set() if bought else PAID) else paid_why(s) if s in PAID else NO_WORD)
def says(j):
    """Link's word on how a request stands, or "" when its answer has none."""
    s = (j or {}).get("status"); return s if isinstance(s, str) else ""
def paid_why(s): return f"Link says its payment {'went through' if s == 'succeeded' else 'was sent'}, and no checkout of it ran here"
def paid(b, err):
    """Link's answer to a cancel (err, from revoke) says this buy was paid, and nobody here knows of that: the owner looks."""
    return err in {paid_why(s) for s in PAID} and b.get("status") not in ("done", "succeeded") and not b.get("checked")
def link_no(b, err):
    """Link's own error for a post. A buy from a quote was asked for in the sandbox, which can read the board: there the words stay in the ledger."""
    return "its reason is kept in this machine's buying ledger" if b.get("quote") else err
def unconfirmed(err): return err in (NO_WORD, TIMED_OUT, *map(paid_why, PAID))   # no answer: Link may have canceled it all the same
def not_canceled(b, err):
    """What a post says when the cancel of a card at Link didn't come through."""
    return ("Link didn't confirm that it canceled the card" if unconfirmed(err) else f"Link refused to cancel the card ({link_no(b, err)})") + ": cancel it in the Link app."
# Link may let the shop charge a little over the amount asked for (its README, 2026-12: "The spending ceiling is amount + buffer_amount", set by Link
# itself unless the ask says 0, which it takes only from accounts it has turned that on for). Its answers then carry buffer_amount and buffer_source.
def buffer_in(j):
    """Minor units over the amount that Link's answer lets the shop charge: 0 when it names no buffer, None when it names one that can't be read."""
    v, by = (j or {}).get("buffer_amount"), (j or {}).get("buffer_source")
    if v is None and by is None: return 0
    return v if type(v) is int and v >= 0 else None
def buffer_over(b, extra):
    """What a buffer does, in the words of a post; "" with none."""
    if extra is None: return "Link lets the shop charge more than this total and doesn't say how much more."
    cur = b.get("currency") or "usd"
    return f"Link lets the shop charge up to {fmt(extra, cur)} more than this total, so {fmt(b['amount'] + extra, cur)} at most." if extra else ""
def buffer_no(b, extra, skip=()):
    """Why a request with this buffer can't stand, for the ledger and for its post, or two empty ones: the most its card could be charged is held
    to every cap, as its total was. The post of an ask from a quote names no cap and no month's figure: the sandbox reads the board."""
    if not extra: return ("", "") if extra == 0 else (buffer_over(b, extra),) * 2
    most, cur = b["amount"] + extra, b.get("currency") or "usd"
    for f, args, limit in ((cap_no, (), "the owner's limit for one purchase"), (month_no, (skip,), "the owner's limit for this month"),
                           *([(box_month_no, (skip,), "what agents in the sandbox may ask for this month")] if b.get("boxed") else [])):
        no = f(most, cur, *args)
        if no: return f"{buffer_over(b, extra)} {no}.", f"{buffer_over(b, extra)} That goes over {limit}." if b.get("quote") else f"{buffer_over(b, extra)} {no}."
    return "", ""
def revoked(err): return {"revoked": True} if not err else {"revoke_error": err}
def pressed(bid):
    """The recorder's own note (card-used.json, written just before each press) says the order may be in: it pressed the order button, or
    pressed anything else once the card was typed (or the page went on by itself) and never saw the order button waiting after that (at_button). In a buy from a quote the
    card number's first digit counts as such a press, and the button proves nothing: a shop's page can order by itself. In any other buy
    the number's first digit (begun) and the whole of it (typed) count until the order button is seen after them."""
    try: u = json.loads((RECS / safe(bid) / "card-used.json").read_text()); return bool(u.get("placed") or (u.get("after") or u.get("typed") or u.get("begun")) and not u.get("at_button"))
    except FileNotFoundError: return False
    except (OSError, ValueError, AttributeError): return True   # a note that can't be read: the card was typed, and nobody knows what came after

def sweep(ask_link=False):
    """Card files go once their buy has ended, once Link's expiry has passed, or once they are older than CARD_MAX_AGE. An ask nobody
    is waiting on any more ends, and a checkout whose process is gone gets its right state. A buy someone is working on (its lock is
    taken) is left alone. Prints nothing to stdout: list --json and show call it first. ask_link: also ask Link about open asks nobody
    waits on; only the timer does, because a slow Link would hold up every list."""
    gone, st = [], buys()
    for p in CARDS.glob("*.json") if CARDS.exists() else ():
        if any(card_path(k) == p for k in st): continue
        try: p.unlink(missing_ok=True); gone.append(p.stem)
        except OSError as e: print(f"{CMD} buy: {p.name} in the card folder won't go: {e.strerror}", file=sys.stderr)
    for bid, b in st.items():
        had = os.path.lexists(card_path(bid))
        try:
            if not sweep_due(b, ask_link): continue
            with held(bid, 0) as lock, contextlib.redirect_stdout(sys.stderr):
                b = buys().get(bid) if lock is not None else None
                if b and sweep_due(b, ask_link): sweep_one(b)
        except SystemExit: pass   # link-cli is gone, say: it printed why, and the other buys still get their turn
        except Exception as e: print(f"{CMD} buy: the sweep couldn't settle {bid}: {type(e).__name__}: {scrub(str(e))[:200]}", file=sys.stderr)
        if had and not os.path.lexists(card_path(bid)): gone.append(bid)
    return gone
def ran_out(b):
    exp = parse_t(b.get("expires_at")); return bool(exp and exp < now())
def old_card(p):
    try: return time.time() - p.lstat().st_mtime > CARD_MAX_AGE
    except OSError: return False
def sweep_due(b, ask_link=False):
    s, p = b.get("status"), card_path(b["id"]); by = parse_t(b.get("approve_by"))
    if s == ASKING: return not by or by < now()
    if s == STARTED: return True
    if s == ORDERED: return b.get("checkout_exit") != 0 or (parse_t(b.get("updated")) or now()) + DONE_WITHIN < now()
    file = os.path.lexists(p)
    if s == CHECK: return file or not b.get("told")
    if s in ENDED: return file or unposted(b)
    return ran_out(b) or old_card(p) or ask_link and s in OPEN and bool(by) and by + ASK_GRACE < now() and not watcher_alive(b)
def sweep_one(b):
    """One buy the sweep is due on, with its lock held."""
    bid, s = b["id"], b.get("status")
    if unposted(b):
        post_closed(b)
        if not os.path.lexists(card_path(bid)): return
    if s == ASKING:
        record({"ev": "sweep", "id": bid, "status": "expired"})
        post(get(bid, exact=True), f"Link never answered when `{b.get('agent')}` asked to buy {b.get('item')} at {b.get('merchant')}: nothing was bought."
             " If a request for it shows in your Link app, decline it.", as_="buy")
    elif s in (STARTED, ORDERED): settle(b)
    elif s == CHECK:
        if shred(bid): record({"ev": "sweep", "id": bid, "card_file": None})
        if not b.get("told"): ask_owner(b)
    elif s == "approved" and pressed(bid): to_check(b, "its checkout stopped after the order button")
    elif s in OPEN and not ran_out(b) and not old_card(card_path(bid)): lapse(b)
    else:   # over, or out of time: the card goes, here and at Link
        # a card file on an open ask: Link approved it and its watcher died before it could write that down
        file = shred(bid) and s in OPEN; word = ""
        if s in OPEN or s == "approved":   # Link's word before the cancel hides it
            j, err = link("spend-request", "retrieve", bid, timeout=30); word = "" if err or says(j) not in OPEN | SETTLED | PAID else says(j)   # a word nobody here knows is no answer
            if word in PAID: return to_check(b, paid_why(word))
        lost = file or s in OPEN and word == "approved"; yes = lost or s in OPEN and yes_no_card(b); no = s in OPEN and word == "denied"; err = None
        unsaid = s in OPEN and not word and not yes and not b.get("was_approved")
        if no: record({"ev": "sweep", "id": bid, "card_file": None, "status": "denied", **({"was_approved": True} if lost else {})})   # declined while nothing here asked Link: nothing to cancel
        elif not b.get("revoked"):
            err = revoke(bid, s == "done")
            if paid(b, err): return to_check(b, err)
            record({"ev": "sweep", "id": bid, "card_file": None, **revoked(err), **({"status": "expired"} if s not in ENDED else {}),
                    **({"was_approved": True} if lost else {}), **({"unsaid": True} if unsaid else {})})
        if (yes or s == "approved") and err and not word:
            post(get(bid, exact=True), wake_name(b) + "Approved in Link, but the card was never used here and has run out. Link doesn't say how the request ended: the owner looks in the Link app for a payment before anyone asks for this again.", as_="buy")
        elif yes and not b.get("unfetched"):
            post(get(bid, exact=True), wake_name(b) + ("Approved in Link, and declined there after that: nothing was bought." if no else
                 "Approved in Link, but the card was never used and has run out: nothing was bought."), as_="buy")
        elif s in OPEN and not yes and not b.get("was_approved") and not b.get("renewed_by"):   # Link never let go of it, or nothing asked: nobody has said yet that it is over
            post(get(bid, exact=True), "The request ran out in Link, and Link didn't say whether it was approved: nothing was bought." if unsaid else answer_text(get(bid, exact=True)), as_="buy")
def lapse(b):
    """An open ask past its time that nothing waits on any more: Link says how it stands."""
    bid = b["id"]; j, err = link("spend-request", "retrieve", bid, timeout=30)
    st = says(j)
    if err or not st: return   # asked again at the next sweep, until the ask runs out
    if st == "approved":
        if not b.get("unfetched"):
            record({"ev": "note", "id": bid, "unfetched": True})
            post(b, f"{wake_name(b)}Approved in Link, but nothing here was waiting for the answer. `{CMD} buy wait {bid}` fetches the card.", as_="buy")
        return
    if st in PAID: return to_check(b, paid_why(st))
    if st not in ENDED: give_up(b); return
    shred(bid); record({"ev": "sweep", "id": bid, "status": st, "card_file": None})
    b = get(bid, exact=True)
    if not b.get("renewed_by"): post(b, (wake_name(b) if yes_no_card(b) else "") + answer_text(b), as_="buy")
def give_up(b, more=""):
    """An open ask past its time that Link still holds, with its lock held. It is canceled at Link before it ends here: until then it can still be
    approved. If Link refuses, it stays open here too, which holds up a second ask for the same thing, and the sweep tries again until Link's
    own expiry; if its answer tells of a payment, the owner looks. True once it has ended."""
    bid = b["id"]; err = revoke(bid)
    if paid(b, err): to_check(b, err); return False   # now: a later answer without the word would hide it
    if err:
        if err != b.get("revoke_error"): record({"ev": "note", "id": bid, "revoke_error": err})
        return False
    shred(bid); record({"ev": "sweep", "id": bid, "status": "expired", "card_file": None, "revoked": True})
    b = get(bid, exact=True)
    if not b.get("renewed_by"): post(b, (wake_name(b) if yes_no_card(b) else "") + answer_text(b) + (more if renewable(b) else ""), as_="buy")
    return True

# ---- a checkout's end ----
def stages(bid): return [*(RECS / safe(bid)).glob(".stage-*"), *(RECS / safe(bid)).glob(".video-*")]
def settle(b, rc=None):
    """The checkout of a buy in STARTED or ORDERED is over: it ended with rc, or its process is gone (None). Call with the lock held.
    Pressed and clean: stays ORDERED until done brings the receipt, or closes at once for a buy from a quote. Pressed and not clean: the owner looks. Not pressed: nothing was
    bought, so the card is good for another try, unless the checkout ran for a boxed agent, which gets one."""
    bid = b["id"]
    for d in stages(bid): shutil.rmtree(d, ignore_errors=True)   # a killed recorder's unscanned files
    if b.get("status") == ORDERED or pressed(bid):
        if rc == 0 and b.get("quote"): close_quoted(b)
        elif rc == 0: record({"ev": "checkout", "id": bid, "status": ORDERED, "checkout_exit": 0})
        else: to_check(b, "nobody closed it with the receipt" if rc is None and b.get("checkout_exit") == 0 else
                       "its checkout " + ("died" if rc is None else "stopped") + (" after the order button" if b.get("status") == ORDERED or not b.get("quote") else " once the card number was being typed, before the order button"))
    elif b.get("boxed"):
        shred(bid); err = revoke(bid)
        if paid(b, err): to_check(b, err); return CHECK
        record({"ev": "checkout", "id": bid, "status": "canceled", "checkout_exit": rc, "card_file": None, "why_cancel": "the checkout stopped before the order button", **revoked(err)})
        post(get(bid, exact=True), f"{wake_name(b)}The checkout for {b.get('item')} at {b.get('merchant')} stopped before the order button: nothing was bought. "
             + ("The card is canceled at Link." if not err else not_canceled(b, err)), as_="buy")
    else: record({"ev": "checkout", "id": bid, "status": "approved", "checkout_exit": rc})
    return get(bid, exact=True)["status"]
def close_quoted(b):
    """A checkout from a shop file ended clean: the recorder's own result closes it, and only at exactly the approved total."""
    bid, ch, cur = b["id"], b.get("charged"), b.get("currency") or "usd"
    kept = all(b.get(k) and Path(b[k]).is_file() for k in ("recording", "receipt"))
    why = ("the shop's page after the order wasn't kept" if not kept else "the shop's page after the order doesn't say what it charged" if ch is None else
           f"the shop's page says {fmt(ch, cur)}, not the approved {fmt(b['amount'], cur)}" if ch != b["amount"] else "")
    if why: return to_check(b, why)
    shred(bid); err = revoke(bid, True)
    record({"ev": "done", "id": bid, "status": "done", "checkout_exit": 0, "card_file": None, "receipt": b["receipt"], "recording": b["recording"], "charged": ch, **revoked(err)})
    post_closed(get(bid, exact=True))
def unposted(b): return bool(b.get("quote") and b.get("status") == "done" and not b.get("checked") and not b.get("done_post"))
def post_closed(b):
    """The recording and the receipt stay out of the thread: a boxed agent can read the board's files. The sweep tries again until it is out."""
    ok = post(b, f"{wake_name(b)}Bought: {b['item']} at {b['merchant']}, charged {fmt(b['charged'], b['currency'])}, exactly what was approved. "
              + ("The card is canceled at Link." if b.get("revoked") else not_canceled(b, b.get('revoke_error')))
              + " The recording and the receipt are kept outside the thread.", as_="buy")
    record({"ev": "posted", "id": b["id"], "done_post": ok is not False})
def to_check(b, why):
    """The order button was pressed and nobody knows how it ended. The card file goes; the card stays at Link until the owner has looked,
    because a cancel could stop a payment the shop is still taking."""
    bid = b["id"]; shred(bid)
    record({"ev": "check", "id": bid, "status": CHECK, "why_check": why, "card_file": None})
    ask_owner(get(bid, exact=True))
def ask_owner(b):
    """Posted again by every sweep until a post has gone out."""
    bid = b["id"]
    r = post(b, ("" if b.get("test") else "@person ") + f"Did this order go through? {b.get('item')} at {b.get('merchant')}, {fmt(b.get('amount') or 0, b.get('currency') or 'usd')}:"
         f" {b.get('why_check') or 'its checkout stopped'}. Look in your email or your account at the shop, then run one of these in your own terminal:\n"
         f"- It is there: `{CMD} buy checked {bid} --ordered`\n- It isn't: `{CMD} buy checked {bid} --not-ordered`\n"
         "Until then no agent tries it again or asks to buy anything else from this shop.", as_="buy")
    if r is not False: record({"ev": "note", "id": bid, "told": True})
def closed_to_agents(b):
    """Why nothing but the checkout or the owner may move this buy now, or ""."""
    return {ASKING: f"is still being asked: Link hasn't given it an id. It ends by itself after {hm(b['approve_by'])}" if b.get("approve_by") else "is still being asked",
            STARTED: "has a checkout running",
            ORDERED: "had its order button pressed, so the order may be placed: never cancel it or run it again",
            CHECK: f"waits for the owner to look at the shop: only they close it ({CMD} buy checked {b['id']} --ordered or --not-ordered)"}.get(b.get("status"), "")
def take_back(b):
    """With the lock held: a checkout that died, or an older recorder's note that the button was pressed, gets its right state first."""
    if b["status"] == STARTED or b["status"] == ORDERED and b.get("checkout_exit") != 0: settle(b)
    elif b["status"] == "approved" and pressed(b["id"]): to_check(b, "its checkout stopped after the order button")
    else: return b
    return get(b["id"], exact=True)
def busy(bid): die(f"{bid} is busy: a checkout, a done or a cancel is running on it")
def shop_open(url, merchant, test, quoted=False, skip=None):
    """No agent asks or orders at a shop where an order still waits for the owner's look. From or beside a quote, also not while another
    checkout there runs or has pressed its button: how it ended isn't known yet. skip: the buy that asks."""
    def host(u): return (urllib.parse.urlsplit(u or "").hostname or "").lower().removeprefix("www.")
    def name(m): return " ".join(str(m or "").casefold().split())
    h = host(url)
    for b in buys().values():
        o = host(b.get("url")); st = b.get("status"); going = st in (STARTED, ORDERED) and bool(quoted or b.get("quote"))
        if b["id"] != skip and (st == CHECK or going) and bool(b.get("test")) == bool(test) and (
                name(b.get("merchant")) == name(merchant) or h and o and (h == o or h.endswith("." + o) or o.endswith("." + h))):
            if going: die(f"another order at {b.get('merchant')} ({b['id']}) {'has its checkout running' if st == STARTED else 'was placed and is not confirmed yet'}: nothing else at this shop until that one is closed")
            die(f"an order at {b.get('merchant')} ({b['id']}) still waits for the owner to look whether it went through: nothing else at this shop until they close it")
def plain_url(u):
    """An https page whose host reads the same here and in a browser: letters, digits, dashes and dots only. "shop.com.", "shop.com\\x" and
    "shop%2ecom" open shop.com in a browser and would miss the shop's saved answer and its waiting orders."""
    return bool(re.fullmatch(r"https://[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+(:\d{1,5})?([/?#][^\s,\\]*)?", u))
def shop_rules(url):
    """The saved answer on the shop's own rules for a robot at its checkout (buy-rules.json, order.py reads it), or None."""
    here = str(Path(__file__).resolve().parent)
    if here not in sys.path: sys.path.insert(0, here)
    import order
    return order.rules_of(url)
def shop_bars(url):
    """Why no agent may buy at this shop: its saved answer is NO, in one line with the day it was read. "" when it isn't."""
    r = shop_rules(url)
    return f"{' '.join(str(r.get('why') or 'its own rules bar agents').split())[:200]}, read {r['at']}" if r and r["verdict"] == "NO" else ""
def shop_barred(url, merchant, test):
    """A real ask, and its renewal, stays out of a shop whose saved answer is NO. A test ask spends nothing and is not held to it."""
    no = "" if test else shop_bars(url)
    if no: die(f"no agent buys at {merchant}: {no}. The person pays there themselves, or put another shop you compared first in --shops and say why")
def account_room():
    """(MB free, MB needed) under the tightest memory limit set on this account or on anything this process runs in; None when there is none.
    A checkout's browser runs under the same limits. What a limit can take back by itself (file cache) counts as free, and so does its swap.
    BUY_CGROUP, a folder standing in for this process's place under /sys/fs/cgroup, is for the tests, like BUY_MEMINFO."""
    top = Path("/sys/fs/cgroup"); at = env("BUY_HOME") and env("BUY_CGROUP")
    if at: top, at = Path(at).parent, Path(at)
    elif env("BUY_HOME") and env("BUY_MEMINFO"): return None
    else:
        try: at = Path(os.path.normpath(f"{top}/{next(l[3:] for l in Path('/proc/self/cgroup').read_text().splitlines() if l.startswith('0::'))}"))
        except (OSError, StopIteration): return None   # no such thing here (a Mac)
    def num(d, f):
        try: return int((d / f).read_text()) / 2 ** 20
        except (OSError, ValueError): return math.inf   # "max", or no such file at the top
    rooms = []
    for d in (at, *at.parents):
        if d != top and top not in d.parents: break
        most, used = min(num(d, "memory.high"), num(d, "memory.max")), num(d, "memory.current")
        if math.isinf(most) or math.isinf(used): continue
        try: st = dict(l.split() for l in (d / "memory.stat").read_text().splitlines())
        except (OSError, ValueError): st = {}
        back = sum(int(st.get(k, 0)) for k in ("inactive_file", "active_file", "slab_reclaimable")) / 2 ** 20
        swap = num(d, "memory.swap.max") - num(d, "memory.swap.current") if (d / "memory.swap.current").exists() else 0
        rooms.append((most - used + back, max(swap, 0), RUN_MB + most * .05))
    return min(rooms, key=lambda r: r[0] + r[1] - r[2], default=None)
def memory_no():
    """Why a checkout can't start now for want of memory ("" when it can). A machine that runs out stops programs, and a checkout stopped
    with the card in may have ordered. earlyoom, as our machines run it, acts when memory is under 5% and swap under 10%: what is free has
    to cover those and the checkout's own browser. A limit on this account alone can run out first, so that is looked at too. BUY_MEMINFO stands in for /proc/meminfo in the tests (only with their own BUY_HOME)."""
    try:
        m = {k: int(v.split()[0]) / 1024 for k, _, v in (l.partition(":") for l in Path(env("BUY_HOME") and env("BUY_MEMINFO") or "/proc/meminfo").read_text().splitlines()) if v.strip()}
        free, need = m["MemAvailable"] + m["SwapFree"], RUN_MB + m["MemTotal"] * .05 + m["SwapTotal"] * .1
    except (OSError, ValueError, KeyError): return ""   # no such file here (a Mac)
    where = ""
    if room := account_room():
        f, n = room[0] + min(room[1], m["SwapFree"]), room[2]
        if f - n < free - need: free, need, where = f, n, " under this account's own memory limit"
    return "" if free >= need else (f"not enough free memory for a checkout: {max(free, 0) / 1024:.1f} GB free with swap{where}, and it needs {need / 1024:.1f} GB. Nothing was opened or typed,"
                                    f" and the approval still stands: run the same command again in about 10 minutes")
@contextlib.contextmanager
def starting(b):
    """One checkout starts at a time: around the look at the shop and the line that says this one runs, so of two started together the
    second sees the first. A shop saved as NO since the person approved gets no checkout either."""
    with held("checkout-start") as lock:
        if lock is None: die("another checkout is just starting: try again in a minute")
        if low := memory_no(): die(low)
        shop_open(b.get("url"), b.get("merchant"), b.get("test"), b.get("quote"), b["id"])
        no = "" if b.get("test") else shop_bars(b.get("url"))
        if no: die(f"no agent buys at {b.get('merchant')}: {no}. Nothing was paid: {CMD} buy cancel {b['id']}{', cancel the unpaid order at the shop' if b.get('coupon') else ''}, then the person pays there themselves, or ask at another shop you compared")
        yield
def parse_t(s):
    try: t = dt.datetime.fromisoformat(str(s).replace("Z", "+00:00")) if s else None
    except ValueError: return None
    return t.replace(tzinfo=dt.timezone.utc) if t and t.tzinfo is None else t

# ---- the post: a sentence and the ```buy card the dash draws ----
PRIVATE = ("receipt", "recording", "contact", "card_file", "deliver_to")   # where a quoted buy's files are is the outside's business
def card_json(b):
    keys = ("id", "status", "merchant", "url", "item", "detail", "amount", "currency", "shipping", "tax", "lines", "last4", "expires_at",
            "approve_by", "approval_url", "agent", "thread", "test", "receipt", "recording", "charged", "why_cancel", "renew_until", "renews", "renewed_by", "shops", "shops_why", "chosen", "buffer", "coupon")
    if b.get("quote"): keys = tuple(k for k in keys if k not in PRIVATE)
    if b.get("over_said"): b = {**b, "why_cancel": b["over_said"]}
    if b.get("was_approved"): keys = tuple(k for k in keys if k != "renew_until")   # never asked again, so no Ask Link again
    return json.dumps({k: b[k] for k in keys if b.get(k) not in (None, "", [])}, ensure_ascii=False, indent=1)
def post(b, lead, files=(), as_=None):
    if env("BUY_NOPOST"): print(lead); return None
    body = f"{lead}\n\n```buy\n{card_json(b)}\n```\n"
    cmd = [HIVE, "post", "--thread", b["thread"]] + (["--as", as_] if as_ else [])  # the watcher posts as buy: an @ from oneself wakes nobody who is running
    # hive post won't attach from a dot directory like ~/.hive (it copies the files into the board), but takes $TMPDIR: stage them there
    tmp = Path(env("POST_TMP") or HOME / ".cache" / f"{CMD}-tmp")   # a folder the hive's post attaches from
    if files: tmp.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix="hive-buy-post-", dir=tmp)) if files else None
    try:
        for f in files:
            src = Path(f).expanduser(); dst = stage / f"{b['id']}-{src.name}"; shutil.copyfile(src, dst); os.chmod(dst, 0o600)
            cmd += ["--file", str(dst)]
        p = subprocess.run(cmd, input=body, text=True, capture_output=True, timeout=180)
    except subprocess.TimeoutExpired: print(f"{CMD} buy: posting took over 3 min: given up", file=sys.stderr); return False
    except OSError as e: print(f"{CMD} buy: posting failed: {e.strerror or type(e).__name__}", file=sys.stderr); return False
    finally:
        if stage: shutil.rmtree(stage, ignore_errors=True)
    if p.returncode: print(f"{CMD} buy: posting failed: {p.stderr.strip()[:300]}", file=sys.stderr)
    else: print(p.stdout.strip())
    return p.returncode == 0

# ---- shop before payment (the best shop may not take Link) ----
# A real ask names the 2 or 3 shops compared (--shops FILE), best first. A Link card pays only a shop that takes one, so when the
# best shop can't (invoice, bank transfer, PO, quote first, or a checkout that refuses one-time cards), no Link request is made:
# the card names the best shop and offers three ways on, and the person picks. Only their post (--chosen) lets a Link shop go ahead.
PAYS = {"link": "takes a Link one-time card", "invoice": "invoice only", "bank": "bank transfer only", "po": "purchase order only",
        "quote": "quote first, then an invoice", "no-one-time-card": "its checkout refuses one-time cards"}
# When a shop takes the money. "at order": the card is charged, or held, for the whole final total when the order is placed. "at shipping": the
# card is first touched, or the final total worked out, when the parcel ships; a Link card is for one fixed total and lapses VALID_HOURS after the ask.
CHARGES = ("at order", "at shipping"); LATE = "takes the money, or works out the final total, when the order ships"
def pay_words(x):
    """How a compared shop takes payment, in the words an ask uses."""
    return LATE + ", and a Link card only works for a few hours and for one fixed total" if (x.get("charges"), x["pays"]) == ("at shipping", "no-one-time-card") else PAYS[x["pays"]]
CHOOSE_EXIT = 7
BOARD = Path(env("BUY_BOARD") or HOME / "board.jsonl")
QUOTE_DAYS = 7  # a real ask's quotes are at most this old (the 2026-11-25 Canada cart sat on hold: old prices end in an overcharge or a cancel)
def quote_date(x, name, real):
    """A shop's "quoted" day (YYYY-MM-DD, or an ISO time): required on a real ask, and then no more than QUOTE_DAYS old."""
    q = str(x.get("quoted") or "").strip()
    if not q:
        if real: die(f"--shops: {name} needs \"quoted\": the day its total was read (YYYY-MM-DD); a real ask goes out on fresh prices only")
        return None
    try: d = dt.date.fromisoformat(q[:10])
    except ValueError: die(f"--shops: {name}'s \"quoted\" {q!r} is not a date (YYYY-MM-DD)")
    age = (now().date() - d).days
    if age < -1: die(f"--shops: {name}'s \"quoted\" {d} is in the future")
    if real and age > QUOTE_DAYS:
        die(f"--shops: {name} was quoted {d}, {age} days ago (over {QUOTE_DAYS}): prices, stock and shipping move, so re-quote every shop"
            f" before the ask ({CMD} buy requote SHOPS.json --contact ~/.hive/buy-contact.json re-reads every shop with a \"steps\" file; {CMD} buy record --dry --url URL --steps STEPS.json reads one) and set \"quoted\" to today")
    return d.isoformat()
def load_shops(path, cur, real=False):
    """The comparison file: {"why": "...", "shops": [{"name", "url", "total", "shipping", "stock", "arrives", "pays", "charges", "quoted", "area", "note"}, ...]},
    best first. "charges" (CHARGES) is when the shop takes the money: one that does "at shipping" is never paid with a Link card, whatever "pays" says. "area" is the province or state the total was quoted for ("BC, Canada"). Totals are whole checkout totals in the ask's currency; on a real ask each shop's "quoted" day is at most QUOTE_DAYS old."""
    try: j = json.loads(Path(path).expanduser().read_text())
    except (OSError, ValueError) as e: die(f"--shops {path}: {e}")
    raw = j.get("shops") if isinstance(j, dict) else None
    if not isinstance(raw, list) or not 2 <= len(raw) <= 4:
        die("--shops: a JSON object with \"shops\": the 2 to 4 best shops you compared, best first (one shop is no comparison)")
    why = str(j.get("why") or "").strip()
    if len(why) < 20: die("--shops: \"why\": a sentence on why the first shop is the best (price, stock, shipping, arrival)")
    out, seen = [], set()
    for i, x in enumerate(raw):
        if not isinstance(x, dict): die(f"--shops: shop {i + 1} is not an object")
        name = str(x.get("name") or "").strip()[:120]
        if not name or name.lower() in seen: die(f"--shops: shop {i + 1} needs a name of its own")
        seen.add(name.lower())
        url = str(x.get("url") or "")
        if not plain_url(url): die(f"--shops: {name}'s url must be its https:// page, with the shop's name written plainly (no backslash, no dot after it)")
        pays = str(x.get("pays") or "").strip().lower()
        if pays not in PAYS: die(f"--shops: {name}'s \"pays\" must be one of {', '.join(PAYS)}")
        odd = next((k for k in x if k != "charges" and k.strip().lower() in ("charge", "charges", "charged")), None)
        if odd is not None: die(f"--shops: {name} has {odd!r}: the key is \"charges\"")
        charges = " ".join(str(x.get("charges") or "").lower().split())
        if x.get("charges") not in (None, "") and charges not in CHARGES:
            die(f"--shops: {name}'s \"charges\" must be one of {', '.join(CHARGES)}: when the shop takes the money (at order: charged or held for the whole final total when the order is placed)")
        if charges == "at shipping" and pays == "link": pays = "no-one-time-card"   # the person is offered the other ways on, as for any shop Link can't pay
        c = str(x.get("currency") or cur).lower()
        if c != cur: die(f"--shops: {name} is quoted in {c.upper()}: quote every shop in the ask's currency ({cur.upper()})")
        out.append({"name": name, "url": url, "total": money(x.get("total", ""), f"--shops {name} total"),
                    "shipping": money(x["shipping"], f"--shops {name} shipping") if x.get("shipping") not in (None, "") else None,
                    "stock": str(x.get("stock") or "").strip()[:80], "arrives": str(x.get("arrives") or "").strip()[:80],
                    "pays": pays, "quoted": quote_date(x, name, real), "note": str(x.get("note") or "").strip()[:200], **({"charges": charges} if charges else {}),
                    **({"area": area_of(x["area"], name)} if x.get("area") not in (None, "") else {}), **({"signed_in": True} if x.get("session") is True else {})})
    out[0]["best"] = True
    return out, why[:500]
NATION = {"CA": "Canada", "CANADA": "Canada", "US": "USA", "USA": "USA"}
def region(state, country):
    """"BC, Canada" or "CA, USA": the country in full, so California and Canada don't look alike. None if it isn't two letters and one of the two."""
    st, n = str(state or "").strip().upper(), NATION.get(str(country or "").strip().upper())
    return f"{st}, {n}" if n and re.fullmatch(r"[A-Z]{2}", st) else None
def area_of(v, name):
    p = [x.strip() for x in str(v).split(",")]; got = region(*p) if len(p) == 2 else None
    if not got: die(f"--shops: {name}'s \"area\" is the province or state its total was quoted for, then the country: \"BC, Canada\" or \"NY, USA\"")
    return got
def delivery(path=None):
    """Where the saved delivery details (or the file at path) send a parcel: "Vancouver, BC, Canada", for the ask the person approves. None when
    they give no such place, or when the city field holds something else of theirs (a street, a unit, a zip, a phone, a full name). A first name
    alone passes: someone called Victoria may live there."""
    j = read_contact(path); ad = j.get("address") if j and isinstance(j.get("address"), dict) else {}
    city, area = str(ad.get("city") or "").strip(), region(ad.get("state"), ad.get("country"))
    if not area or len(city) > 60 or not re.fullmatch(r"[^\W\d_](?:[^\W\d_]|[ .,'’()/-])*", city): return None   # no digits: a unit, a house number and a zip have them
    street = re.sub(r"^\s*\d+\w?\s+", "", str(ad.get("line1") or "")); unit = _nw(ad.get("line2"))
    if len(street.split()) > 1 and _nw(street) in _nw(city) or unit.strip() and unit == _nw(city): return None
    place = f"{city}, {area}"
    return None if contact_hits(place, contact_values(path or CONTACT)) else place
def area(place): return ", ".join(place.rsplit(", ", 2)[1:])
def place_saved(): return CONTACT.exists() or CONTACT.is_symlink()
def right_place(shops, real):
    """The place an ask shows, or None with nothing saved. A real ask is refused unless every shop in it was quoted for the saved province: tax and
    shipping differ by province, and the checkout stops at a total that isn't the approved one."""
    if not place_saved(): return None
    place = delivery()
    if not real: return place
    if not place: die("the saved delivery details can't be read or give no city, province and country, so the ask can't say where the parcel goes: the person fills them in at Settings › Buying")
    fix = f"{CMD} buy requote FILE --contact {CONTACT} quotes it for the saved place (only its city, province, zip and country are used); for a shop with no steps, quote it by hand for {area(place)} and write that as its \"area\""
    for x in shops or []:
        if not x.get("area"): die(f"--shops: {x['name']} doesn't say which province its total is for, and the parcel goes to {place}: {fix}")
        if x["area"] != area(place): die(f"--shops: {x['name']} was quoted for {x['area']}, but the parcel goes to {place}: {fix}")
    return place
def place_words(spec):
    """The ask's line on where the parcel goes: the city and province, never the street. A shop with its own saved address may send it elsewhere."""
    if not spec.get("deliver_to"): return ""
    mine = next((x for x in spec.get("shops") or [] if x["name"].lower() == spec["merchant"].strip().lower()), {})
    return f"Delivers to {spec['deliver_to']}." + (" That is the address saved here: this shop uses the one in its own account, so check they match." if mine.get("signed_in") else "")
def steps_sha(f):
    """What a walk is tied to: the steps file's bytes, hashed (16 hex), so an edit after the walk shows."""
    return hashlib.sha256(Path(f).read_bytes()).hexdigest()[:16]
def walk_check(path, name):
    """A real ask on a shop with a "steps" file: that file must have been walked by requote (its "walked" stamp), be unchanged since,
    and the shop's total and quoted day must be the ones the walk read. Else the Link card could be approved for a checkout the
    steps no longer reach, or for a total nobody read at the order button. A shop with no "steps" is quoted by hand and not checked here.
    Returns the cart that walk read at the order button, which the checkout is held to (None: there is none)."""
    p = Path(path).expanduser()
    try: j = json.loads(p.read_text())
    except (OSError, ValueError) as e: die(f"--shops {path}: {e}")
    x = next((s for s in j.get("shops") or [] if isinstance(s, dict) and str(s.get("name") or "").strip()[:120].lower() == name.lower()), None)
    if not x or not x.get("steps"): return None
    steps = Path(str(x["steps"])).expanduser()
    if not steps.is_absolute(): steps = p.parent / steps
    fix = f"re-walk it with {CMD} buy requote {path} (a dry run to the order button, no card), then ask"
    if not steps.is_file(): die(f"--shops: {name}'s steps file {steps} is missing: {fix}")
    w = x.get("walked")
    if not isinstance(w, dict) or not w.get("steps"): die(f"--shops: {name} has a steps file that {CMD} buy requote has never walked: {fix}")
    if w["steps"] != steps_sha(steps): die(f"--shops: {name}'s steps file changed after its walk on {w.get('date')}: {fix}")
    def cents(v):
        m = re.fullmatch(r"\$?\s*(\d{1,6})(?:\.(\d{1,2}))?", str(v or "").strip())
        return int(m[1]) * 100 + int((m[2] or "0").ljust(2, "0")) if m else None
    if cents(x.get("total")) is None or cents(x.get("total")) != cents(w.get("total")):
        die(f"--shops: {name}'s total {x.get('total')} is not the {w.get('total')} its walk read on {w.get('date')}: {fix}")
    if str(x.get("quoted") or "")[:10] != str(w.get("date") or ""):
        die(f"--shops: {name} says quoted {x.get('quoted')} but its walk was on {w.get('date')}: {fix}")
    if w.get("area") and (not x.get("area") or area_of(x["area"], name) != w["area"]):
        die(f"--shops: {name} says area {x.get('area') or 'nothing'} but its walk was for {w['area']}: {fix}")
    if "cart" not in w: die(f"--shops: {name}'s walk on {w.get('date')} kept no cart to hold the checkout to: {fix}")
    c = w["cart"]
    if c is None: print(f"note: {name}'s page listed nothing its walk could keep, so the checkout can't tell whether the cart is still the one that was walked: look at it in the recording"); return None
    if isinstance(c, dict) and c.get("v") == 1: die(f"--shops: {name}'s walk was made before a cart kept its delivery days: {fix}")
    if not isinstance(c, dict) or c.get("v") != 2 or not c.get("frames"): die(f"--shops: {name}'s kept cart is damaged: {fix}")
    return c
def person_post(pid):
    """(the person's own post pid from the board, every post that came from their seat in its thread since then), or (None, []): not one from a
    limited sign-in or a door (`via`), and not a copy an agent passed on."""
    got, after = None, []
    if not re.fullmatch(r"[0-9a-f]{12}", pid or ""): return None, []
    try:
        with BOARD.open(errors="replace") as f:
            for l in f:
                if not (pid in l or got and '"person"' in l): continue
                try: j = json.loads(l)
                except ValueError: continue
                if not isinstance(j, dict): continue
                if got: after += [j] if j.get("from") == "person" and j.get("thread") == got.get("thread") else []
                elif j.get("id") == pid:
                    if j.get("from") != "person" or j.get("via") not in (None, "word-shell") or j.get("relay_of"): return None, []
                    got = j
    except OSError: return None, []
    return got, after
def drafted(j):
    """Whether root's log marks this post drafted (core/signed.py drafted): the dash, which agents can write to, put in some of its words, so it is
    never the person's own. A core from before those marks has no such check, and nothing to find. One that is there and fails raises."""
    f = core_config().parent / "signed.py"
    if not f.exists(): return False
    import importlib.util
    s = importlib.util.spec_from_file_location("hive_signed", f); m = importlib.util.module_from_spec(s); s.loader.exec_module(m)
    return bool(m.drafted(j)) if hasattr(m, "drafted") else False
# What the web app puts before the person's words: mentions, "reply to message ID:", "(edited message ID: ...)", "(from X, web app)" or
# "(web app, simple mode: ...)". Any other bracket is the person's own words.
SAID_HEAD = re.compile(r"^\s*(?:@[\w-]+\s+)*(?:reply to message (?P<re>[0-9a-f]+):\s*)?(?:(?:\(edited message [0-9a-f]+:[^\n()]*\)|\((?:from [^,()\n]{1,80}, )?web app(?:, simple mode:[^()\n]*)?\))\s*){0,2}(?:@[\w-]+\s+)*")
# A pick is a post with nothing else in it: 1, "Link" or a shop's name, and these words around it. One word more and the agent asks again.
PICK_WORDS = frozenset("ok okay yes yep yeah sure please pls thanks thank you hi let s lets us i ll d would will like want go ahead going with for take use pick choose do"
                       " buy order get pay it the from by via at option way number choice now".split())
COUNT = re.compile(r"\b(?:(?:buy|order|get|pay|want|like) (?:now )?(?:1|one)|(?:take|use|for|it|the) one)\b")
MINUS = re.compile(r"(?<![\w])[-\u2010-\u2015\u2212]1(?!\w)")   # "-1" is a thumbs down, or a number; "- 1" and "option-1" still pick
def pick_words(t):
    """Words to compare: one case, punctuation and dashes as spaces. Any other sign (an emoji, a strike-through) stays, so it is no pick."""
    t = "".join(" " if unicodedata.category(c)[0] in "PCZ" and c != "?" else c for c in unicodedata.normalize("NFKC", str(t or "")))
    return " ".join(t.casefold().replace("?", " ? ").split())
def picked(said, names):
    """What a post picks: ("way", None) for 1 or Link, ("shop", its name in pick_words), or None when it says anything more."""
    t, shops, way = f" {pick_words(said)} ", set(), False
    if COUNT.search(t) or MINUS.search(unicodedata.normalize("NFKC", str(said or ""))): return None   # "buy one", "buy now one", "get 1": how many, not which way
    for n in sorted({pick_words(x) for x in names} - {""}, key=len, reverse=True):   # the longest first: Amazon Business is not Amazon
        if f" {n} " in t: shops.add(n); t = t.replace(f" {n} ", "  ").replace(f" {n} ", "  ")
    rest = t.split(); one = "1" in rest; way = one or "link" in rest or "one" in rest
    if len(shops) > 1 or not (shops or way) or set(rest) - PICK_WORDS - {"1", "one", "link"}: return None
    return ("both" if one else "shop", shops.pop()) if shops else ("way", None)
PICK_DAYS = dt.timedelta(days=7)   # as old as a shop's quoted total may be
def not_picked(pid, spec, shops, mine):
    """Why the person's post pid does not pick the shop `mine` for this item, or None when it does. It picks when it answers this item's own shop
    choice with way 1 (the Link shop that card named), or names the shop, says nothing else, and is the last thing they said there. The shop must
    still ask no more than that card showed, on the same page. It only lets the ask go to Link: the person still approves the total there."""
    j, after = person_post(pid)
    if not j: return "not a post by the person on the board (only their pick lets another shop stand in)"
    try:
        if drafted(j): return "that post was drafted for them, so it isn't their own word: ask them to type 1 or the shop's name themselves"
    except Exception as e: return f"it can't be checked whether that post was drafted for them ({type(e).__name__}): ask them again once core/signed.py works"
    if j.get("thread") != spec["thread"]: return f"that post is in thread {j.get('thread')}, not {spec['thread']}"
    at = parse_t(j.get("at"))
    if not at or now() - at > PICK_DAYS: return f"that post is over {PICK_DAYS.days} days old, or has no date: ask them again"
    same = lambda x: " ".join(str(x or "").split()).casefold()
    rows = []
    try:
        for l in (STATE / "buy-shops.jsonl").read_text(errors="replace").splitlines():
            try: r = json.loads(l)
            except ValueError: continue
            if isinstance(r, dict) and r.get("ev") == "choose" and r.get("post") and r.get("thread") == spec["thread"] and parse_t(r.get("at")): rows.append(r)
    except OSError: pass
    ours = [r for r in rows if same(r.get("item")) == same(spec["item"])]
    before = [r for r in ours if parse_t(r["at"]) <= at]
    if len(ours) > len(before): return f"a newer shop choice for this item was posted after it ({ours[-1]['post']}): they answer that one"
    if shops[0]["pays"] != "link" and not before: return "no shop choice for this item was posted in this thread before it: run the ask without --chosen first"
    card, others = before[-1] if before else None, {str(r["post"]): r for r in rows if r not in ours}
    said = lambda p: (lambda t, h: (str(p.get("reply_to") or h["re"] or ""), t[h.end():].strip()))(str(p.get("text") or ""), SAID_HEAD.match(str(p.get("text") or "")))
    compared = lambda r: [x for x in r["shops"] if isinstance(x, dict)] if isinstance(r.get("shops"), list) else []
    def elsewhere(p):   # a pick of another item's choice changes nothing here; anything more in it ("no, cancel both") may
        to, words = said(p); r = others.get(to)
        return bool(r and picked(words, [x.get("name") for x in compared(r)] + [r.get("next_link")]))
    later = [p for p in after if not elsewhere(p)]
    if later: return f"they wrote again in this thread after it ({later[-1].get('id')}), so it may not stand: go by their last word, or ask again"
    for b in buys().values():
        if b.get("chosen") == pid and (same(b.get("item")) != same(spec["item"]) or b.get("was_approved") or b.get("status") in LIVE):
            return f"that pick was already used for {b['id']} ({b.get('item')}): one pick, one purchase"
    to, words = said(j); got = picked(words, [x["name"] for x in shops] + ([card["next_link"]] if card and card.get("next_link") else []))
    if not got: return f"that post isn't a clear pick of {mine['name']} (a pick is 1 or the shop's name, and nothing else): ask them to answer 1, or to name the shop"
    if to in others: return f"that post answers {to}, the shop choice for something else"
    if got[1] and got[1] != pick_words(mine["name"]): return f"that post names another shop, not {mine['name']}"
    if got[0] != "shop":   # way 1 on the card
        if not card: return f"that post doesn't name {mine['name']}, and no shop choice was posted that a 1 could answer: ask them to name the shop"
        last = [r for r in rows if parse_t(r["at"]) <= at][-1]
        if to and to != card["post"]: return f"that post answers {to}, not the shop choice {card['post']}: ask them to name the shop"
        if not to and last is not card: return f"another shop choice ({last['post']}) came between, so it isn't clear which one they answered"
        if same(card.get("next_link")) != same(mine["name"]): return f"way 1 on that card was {card.get('next_link') or 'no shop yet'}, not {mine['name']}"
    if card:   # they picked what the card showed
        saw = next((x for x in compared(card) if same(x.get("name")) == same(mine["name"]) and isinstance(x.get("total"), int)), None)
        if not saw: return f"{mine['name']} was not on the shop choice {card['post']}: run the ask without --chosen, so they see it"
        if mine["total"] > saw["total"] or mine["url"] != saw.get("url") or spec["currency"] != card.get("currency"):
            return f"{mine['name']} costs more now, or is another page, than on the shop choice {card['post']} they answered: run the ask without --chosen, so they see it"
    return None
def next_link(shops, test=None):
    return next((x for x in shops[1:] if x["pays"] == "link" and (test or not shop_bars(x["url"]))), None)   # never offer a shop the ask would then refuse
def choose(a, spec, shops, why):
    """The best shop can't take a Link card: post the comparison and the three ways on, ask Link for nothing, exit 7."""
    best, cur, alt = shops[0], spec["currency"], next_link(shops, spec.get("test"))
    ways = [{"way": "link", "text": (f"Pay by Link at {alt['name']}, the next best: {fmt(alt['total'], cur)}"
                                     + (f", {fmt(alt['total'] - best['total'], cur)} more" if alt["total"] > best["total"] else "")
                                     + (f", arrives {alt['arrives']}" if alt["arrives"] else "") + ". You still approve it in Link.")
                                    if alt else "Pay by Link: none of the shops compared takes a Link card, so the agent looks for one first."},
            {"way": "quote", "text": f"Ask {best['name']} for a quote or invoice by email, through the outward mail (thread hive-mail-outbound). Nothing is paid."},
            {"way": "self", "text": f"Pay {best['name']} yourself: an order card on the Orders page with the cart and a button into the shop."}]
    c = {"status": "choose", "merchant": best["name"], "url": best["url"], "item": spec["item"], "detail": spec["detail"], "amount": best["total"],
         "currency": cur, "agent": spec["agent"], "thread": spec["thread"], "shops": shops, "shops_why": why, "ways": ways, "test": spec.get("test")}
    lead = (f"Before asking Link: the best shop for {spec['item']} is {best['name']}, {fmt(best['total'], cur)} all in, but it can't take a Link card"
            f" ({pay_words(best)}). So I haven't asked Link for anything. Reply 1, 2 or 3:\n" + "\n".join(f"{i}. {w['text']}" for i, w in enumerate(ways, 1)))
    if env("BUY_NOPOST"): print(lead); pid = None
    else:
        p = subprocess.run([HIVE, "post", "--thread", spec["thread"]], input=f"{lead}\n\n```buy\n{json.dumps(c, ensure_ascii=False, indent=1)}\n```\n",
                           text=True, capture_output=True)
        if p.returncode: die(f"posting the shop choice failed: {p.stderr.strip()[:300]}")
        pid = (re.search(r"\b[0-9a-f]{12}\b", p.stdout) or [None])[0]
    STATE.mkdir(parents=True, exist_ok=True)
    with (STATE / "buy-shops.jsonl").open("a") as f:
        f.write(json.dumps({"at": iso(), "ev": "choose", "post": pid, "agent": spec["agent"], "thread": spec["thread"], "item": spec["item"],
                            "best": best["name"], "pays": best["pays"], "next_link": alt and alt["name"], "currency": cur,
                            "shops": [{k: x[k] for k in ("name", "url", "total")} for x in shops]}) + "\n")
    print(f"choose  {best['name']} is the best shop but {pay_words(best)}: nothing asked in Link. The person picks a way"
          f" in thread {spec['thread']}" + (f" (post {pid})" if pid else "") + "; end your turn."
          + (f" If they pick Link: the same {CMD} buy ask for {alt['name']} with --chosen THEIR_POST_ID." if alt else ""))
    sys.exit(CHOOSE_EXIT)

# ---- a buy from a quote: the agent names a shop, products and quantities, and the shop file does the rest (shopfile.py) ----
QUOTES, QUOTE_HOURS, QUOTE_KEEP = STATE / "buy-quotes", 24, dt.timedelta(days=7)
QUOTED = ("boxed", "quote", "shop", "shop_sha", "cart")   # what an ask from a quote carries on its ledger line
def shop_of(name):
    """(the shopfile module, the checked shop file, its hash)."""
    here = str(Path(__file__).resolve().parent)
    if here not in sys.path: sys.path.insert(0, here)
    import shopfile
    try: s = shopfile.load(name, env("BUY_SHOPS"))
    except shopfile.ShopError as e: die(str(e))
    return shopfile, s, hashlib.sha256(json.dumps(s, sort_keys=True).encode()).hexdigest()[:16]
def plain(s, most):
    """A page's or an agent's words as one short line: no links, no names that would wake someone, nothing that could end a code block."""
    s = "".join(" " if unicodedata.category(c)[0] in "CZ" else c for c in unicodedata.normalize("NFKC", str(s or "")))
    s = re.sub(r"[\u3002\uff61\u2024]", ".", s)   # dots a browser reads as one
    # a word with ":/" in it, one with a dot and then two letters of any alphabet, or a bare address: 3.5mm and 0.1 stay
    s = " ".join(w for w in s.split() if not re.search(r":/|[^\s.]\.[^\W\d_](?:[^\W\d_]|[^\x00-\x7f]|-)|(?<!\d)\d{1,3}(?:\.\d{1,3}){3}(?!\d)|\[[0-9a-fA-F:]*::?[0-9a-fA-F:]*\]", w))
    s = " ".join(re.sub(r"[`@<>\[\]{}|\\*#~]", " ", s).split())
    return s if len(s) <= most else s[:most - 1].rstrip() + "…"
def said(s, most=300):
    """A page's title or an agent's reason, to stand between quote marks: nothing in it closes them, or looks as if it did."""
    return "".join("'" if c == '"' or unicodedata.category(c) in ("Pi", "Pf") or re.search("QUOTATION|DOUBLE PRIME|DOUBLE ACUTE|GERSHAYIM|DITTO", unicodedata.name(c, "")) else c for c in re.sub("['\u2019\u2032]{2,}", "'", plain(s, most)))
def shop_run(sf, shop, its, part, out, *more, dry=True, **kw):
    """The recorder over the shop file's own steps, held to its rules: (exit code, its result or {})."""
    for f, x in ((out / "steps.json", sf.steps(shop, its, part)), (out / "rules.json", sf.rules(shop, its))):
        f.unlink(missing_ok=True); f.write_text(json.dumps(x)); os.chmod(f, 0o600)
    rc, lines = run_node(["node", str(Path(__file__).resolve().parent / "buy_record.mjs"), "run", *(["--dry"] if dry else []), "--steps", str(out / "steps.json"),
                          "--shop", str(out / "rules.json"), "--out", str(out), "--allow-host", urllib.parse.urlsplit(shop["url"]).hostname.removeprefix("www."),
                          "--currency", shop["currency"], *more], capture=True, **kw)
    for l in reversed(lines):
        try: j = json.loads(l) if l.startswith("{") else None
        except ValueError: j = None
        if isinstance(j, dict): return rc, j
    return rc, {}
def cap_no(total, cur, most=None):
    if total > LINK_MAX_MINOR: return f"{fmt(total, cur)} is over the {fmt(LINK_MAX_MINOR, cur)} Link lets an agent pay at once"   # a higher max can't help this one
    cap = round(cap_usd() * 100)
    if total > cap: return f"{fmt(total, cur)} is over the hive's cap of {fmt(cap, cur)} a purchase"
    return f"{fmt(total, cur)} is over the {fmt(round(most * 100), cur)} its shop file allows" if most and total > round(most * 100) else ""
def cmd_quote(a):
    sf, shop, sha = shop_of(a.shop)
    try: its = sf.items(shop, a.item)
    except sf.ShopError as e: die(str(e))
    cf = contact_file(a)
    if not cf: die("a quote needs the area it is delivered to, and the person hasn't filled in the delivery details yet (Settings › Buying)")
    qid = f"q_{secrets.token_hex(6)}"; out = RECS / qid; out.mkdir(parents=True, mode=0o700); limit = float(env("BUY_RUN_MAX") or RUN_MAX); kw = {"limit": limit}
    more = ["--contact", str(cf), "--limit", f"{limit + 30:.0f}"]
    rc, res = shop_run(sf, shop, its, "quote", out, *more, **kw)
    q = res.get("quote")
    if rc or not q: die(f"no quote from {shop['name']}: " + (plain(res.get("stopped"), 300) or f"the run ended with exit {rc}"), rc or 1)
    total, cur = money(q["total"], "the total"), shop["currency"]
    lines = [{"id": l["id"], "qty": l["qty"], "title": said(l["title"], 80) or l["id"], "amount": money(l["amount"], "a line")} for l in q["lines"]]
    no = cap_no(total, cur, shop.get("max_total"))
    if no: die(f"{shop['name']} asks {no}: ask for less")
    inc = q["tax"] == "included"
    rec = {"id": qid, "at": iso(), "shop": a.shop, "shop_sha": sha, "merchant": shop["name"], "url": shop["url"], "currency": cur, "lines": lines, "shipping": money(q["shipping"], "shipping"),
           "tax": 0 if inc else money(q["tax"], "the tax"), "tax_included": inc, "total": total, "agent": env("NAME") or "agent"}
    no_card(rec); place = delivery(cf)
    if a.to_button:
        rc, res = shop_run(sf, shop, its, "button", out, *more, "--max-total", f"{total / 100:.2f}", **kw)
        pc = res.get("place_check") or {}; bare = [f["selector"] for f in res.get("card_fields") or [] if not f.get("masked")]
        if rc or not pc.get("would_press") or bare or not res.get("card_fields"):
            die(f"quoted {fmt(total, cur)}, but the walk to the order button failed: " + plain(res.get("stopped") or pc.get("why") or (f"{bare[0]} isn't masked" if bare else "no card field was reached"), 300) + f"; see {out}")
        rec["walked"] = True
    QUOTES.mkdir(mode=0o700, parents=True, exist_ok=True)
    f = QUOTES / f"{qid}.json"; f.touch(0o600); f.write_text(json.dumps({**rec, **({"area": area(place)} if place else {})}))   # the area stays in this file: what is printed reaches the sandbox
    if a.json: print(json.dumps(rec)); return
    for l in lines: print(f"{l['qty']:4} x {l['title']} ({l['id']})  {fmt(l['amount'], cur)}")
    print(f"shipping {fmt(rec['shipping'], cur)}, tax {'included' if inc else fmt(rec['tax'], cur)}, total {fmt(total, cur)} at {shop['name']}"
          + (" (walked to the order button: nothing pressed)" if a.to_button else "") + f"\nquote {qid}, good for {QUOTE_HOURS} h: {CMD} buy ask --quote {qid} --thread T --why TEXT")
def quote_spec(a):
    """An ask's whole spec from a quote: nothing in it but the thread and the why comes from the agent."""
    if not re.fullmatch(r"q_[0-9a-f]{12}", a.quote): die("--quote: the id quote printed (q_...)")
    try: q = json.loads((QUOTES / f"{a.quote}.json").read_text())
    except (OSError, ValueError): die(f"no quote {a.quote}")
    if now() - parse_t(q["at"]) > dt.timedelta(hours=QUOTE_HOURS): die(f"{a.quote} is over {QUOTE_HOURS} h old: quote again")
    used = next((b for b in buys().values() if b.get("quote") == a.quote), None)
    if used: die(f"{a.quote} was already asked as {used['id']} ({used.get('status')}): quote again")
    if shop_of(q["shop"])[2] != q["shop_sha"]: die(f"{q['merchant']}'s shop file changed since {a.quote}: quote again")
    place = delivery()
    if q.get("area") and (not place or area(place) != q["area"]): die(f"the delivery details changed since {a.quote}: quote again")
    cur, ls = q["currency"], q["lines"]
    lines = [{"name": f"{l['title']} ({l['id']})", "quantity": l["qty"], "unit_amount": l["amount"] // l["qty"]} if l["amount"] % l["qty"] == 0 else
             {"name": f"{l['qty']} x {l['title']} ({l['id']})", "quantity": 1, "unit_amount": l["amount"]} for l in ls]
    return {"merchant": q["merchant"], "url": q["url"], "item": f"{ls[0]['qty']} x \"{ls[0]['title']}\"" + (f" and {len(ls) - 1} more" if len(ls) > 1 else ""),
            "detail": "; ".join(f"{l['qty']} x \"{l['title']}\" ({l['id']}), {fmt(l['amount'], cur)}" for l in ls)[:400], "amount": q["total"], "currency": cur, "shipping": q["shipping"],
            "tax": q["tax"], "lines": lines, "why": said(a.why), "thread": a.thread, "test": bool(a.test) or None, "agent": env("NAME") or "agent",
            "boxed": True, "quote": a.quote, "shop": q["shop"], "shop_sha": q["shop_sha"], "cart": [f"{l['id']}:{l['qty']}" for l in ls], "deliver_to": place}
def thing(x):
    """What a buy is for: one agent's one item in one thread, case and spacing aside."""
    return json.dumps([" ".join(str(x.get(k) or "").split()).casefold() for k in ("item", "thread", "agent")])
def alone(x):
    """The lock of the thing x is for: an ask or a renew of it holds this from its look at the others until its own line is on the books."""
    return held("renew-" + hashlib.sha256(thing(x).encode()).hexdigest()[:16])
def renew_ends(b): return parse_t(b.get("renew_until")) or (parse_t(b.get("first_asked") or b.get("at")) or now()) + dt.timedelta(hours=RENEW_HOURS)
def way_on(o):
    """What an agent does about a request that is still going, before it may ask for the same thing again."""
    bid, s = o["id"], o.get("status")
    if asked_again(o) == "pending": return "it is being asked again, or Link never answered and may have that request: wait up to 40 minutes"
    if o.get("late") and s in OPEN | {"approved"} and not o.get("revoke_error"):
        return f"{o.get('merchant')} {LATE}, which a Link card can't pay: end it with {CMD} buy cancel {bid}"
    if s in OPEN and o.get("was_approved"):
        return "Link approved it, " + ("and that ran out unused: " if ran_out(o) else f"but the card was never fetched: {CMD} buy wait {bid} fetches it, or ") + f"end it with {CMD} buy cancel {bid}"
    if s in OPEN:
        by = parse_t(o.get("approve_by"))
        if by and by > now(): return f"it waits for the owner's answer in Link until {hm(by)}. Wait for that, or end it with {CMD} buy cancel {bid}"
        if o.get("revoke_error"): return ("its prompt has lapsed, but Link would not cancel it, so it can still be approved: " + (f"wait until {hm(o['expires_at'])}, when it runs out" if o.get("expires_at") else "wait")
                                          + f", or try {CMD} buy cancel {bid} again")
        no = o.get("late") or now() > renew_ends(o) or any(x["id"] != bid and thing(x) == thing(o) and (going(x) or x.get("was_approved")) for x in buys().values())   # renew refuses it
        return ("its prompt in Link has lapsed: " + ("" if no else f"ask again with {CMD} buy renew {bid}, or ") + f"end it with {CMD} buy cancel {bid}")
    if s == "approved": return f"Link approved it: check out with it, or end it with {CMD} buy cancel {bid}"
    return "it " + closed_to_agents(o)
def late_ids(spec, shops):
    """The requests for this thing, any agent's, that could still be paid or asked again, at a shop the comparison marks "at shipping": Link must
    not be asked for those again. One whose order button was pressed is left alone: nothing asks for it again. A shop is known by its name; by its address only when the comparison has no such name, and then only when
    every shop it has at that address is marked (two sellers can share one)."""
    fold = lambda v: " ".join(str(v or "").split()).casefold(); host = lambda u: (urllib.parse.urlsplit(str(u or "")).hostname or "").lower().removeprefix("www.")
    names, hosts = {}, {}
    for x in shops:
        for d, k in ((names, fold(x["name"])), (hosts, host(x["url"]))): d[k] = d.get(k, True) and x.get("charges") == "at shipping"
    return {o["id"] for o in buys().values() if all(fold(o.get(k)) == fold(spec.get(k)) for k in ("item", "thread")) and bool(o.get("test")) == bool(spec.get("test"))
            and (going(o) and o.get("status") not in (ORDERED, CHECK) or o.get("status") == "expired" and not o.get("was_approved") and not asked_again(o)) and not o.get("late")
            and names.get(fold(o.get("merchant")), hosts.get(host(o.get("url")), False))}
def going(o): return o.get("status") in LIVE or asked_again(o) == "pending"
def twin(x):
    """Another request for the same thing that is still going, or None. A practice one and a real one aren't twins."""
    return next((o for o in buys().values() if o["id"] != x.get("id") and thing(o) == thing(x) and bool(o.get("test")) == bool(x.get("test")) and going(o)), None)
def one_ask(spec, late=()):
    """No second request for a thing while the first is still going: both could be approved and paid. Once that one is bought or over, asking
    is fine."""
    o = twin(spec)
    if o and o["id"] in late: o = {**o, "late": True}   # --check writes no mark
    if o: die(f"{o['id']} already asks for the same thing ({o.get('status')}), so nothing was asked: {way_on(o)}"
              + (". For more than one of it, end that one and ask once for the whole number" if o.get("status") in OPEN | {"approved"} and asked_again(o) != "pending" else ""))
def create_alone(spec):
    with alone(spec) as lock:
        if lock is None: die("the same thing is being asked for right now: nothing was asked a second time")
        one_ask(spec); return create(spec)
def ask_quoted(a):
    for k in ("merchant", "url", "item", "detail", "amount", "shipping", "tax", "line", "shops", "chosen", "coupon"):
        if getattr(a, k): die(f"--{k} doesn't go with --quote: the quote says it")
    with held(a.quote if re.fullmatch(r"q_[0-9a-f]{12}", a.quote) else "q_bad") as lock:   # two asks at once from one quote: the second finds it used
        if lock is None: busy(a.quote)
        spec = quote_spec(a); cur, total = spec["currency"], spec["amount"]; no = cap_no(total, cur)
        if no: die(no)
        month_check(total, cur); no_card(spec); shop_barred(spec["url"], spec["merchant"], a.test); shop_open(spec["url"], spec["merchant"], a.test, True); one_ask(spec); link_known(a.test)
        if a.check: print(f"check: it would ask Link for {fmt(total, cur)} at {spec['merchant']}: {spec['detail']}. Nothing was asked, posted or recorded."); return
        return create_alone(spec)
def drop_quotes():
    """Old quotes and their recordings go, and what a quote that failed left (the sweep's timer)."""
    for d in RECS.glob("q_*") if RECS.is_dir() else ():
        with contextlib.suppress(OSError):
            if not (QUOTES / f"{d.name}.json").exists() and now().timestamp() - d.stat().st_mtime > QUOTE_KEEP.total_seconds():
                shutil.rmtree(d, ignore_errors=True); (STATE / "buy-locks" / f"{d.name}.lock").unlink(missing_ok=True)
    for f in QUOTES.glob("q_*.json") if QUOTES.is_dir() else ():
        with contextlib.suppress(OSError):
            if now().timestamp() - f.stat().st_mtime > QUOTE_KEEP.total_seconds(): shutil.rmtree(RECS / f.stem, ignore_errors=True); (STATE / "buy-locks" / f"{f.stem}.lock").unlink(missing_ok=True); f.unlink()

# ---- commands ----
def no_card(x):
    """Before anything is posted, written down or sent to Link."""
    n = CARDLIKE.search(json.dumps(x))
    if n: die(f"a number of {len(re.sub(r'[ -]', '', n.group()))} digits in the ask looks like a card number, which must never be written down: leave it out (in a link, use the page's address without it)")

def cmd_ask(a):
    if not a.check: sweep()   # --check changes nothing: no sweep (it may revoke in Link), no post, no Link call
    if len(a.why.strip()) < 20: die("--why: a sentence the person reads on why this part and this merchant")
    if a.no_watch: os.environ["HIVE_BUY_NOWATCH"] = "1"
    if a.quote:
        b = ask_quoted(a)
        return asked(b) if b else None
    gone = [f"--{k}" for k in ("merchant", "url", "item", "amount", "shipping", "tax") if getattr(a, k) is None]
    if gone: die(f"ask: required without --quote: {', '.join(gone)}")
    cur = a.currency.lower()
    if cur not in CURRENCIES: die(f"currency {cur!r}: one of {', '.join(sorted(CURRENCIES))}")
    amount, ship, tax = money(a.amount, "--amount"), money(a.shipping, "--shipping"), money(a.tax, "--tax")
    if amount <= 0: die("--amount must be more than 0")
    no = cap_no(amount, cur)
    if no: die(f"{no}: " + (f"raising max won't help, and don't split it: put it on a card with {CMD} order new, and the person pays at the shop" if amount > LINK_MAX_MINOR
                            else f"ask for less, or ask the person to raise max in {CONF}"))
    month_check(amount, cur)
    coupon = coupon_of(a.coupon, cur); before = amount + (coupon["amount"] if coupon else 0)   # what the checkout says before the coupon comes off
    if ship + tax >= before: die("--shipping plus --tax leave nothing for the goods: --amount is the whole checkout total")
    if not plain_url(a.url): die("--url must be the merchant's https:// page for the item, with the shop's name written plainly (no commas, spaces or backslash, no dot after the name)")
    lines = []
    for raw in a.line or []:
        parts = [x.strip() for x in raw.split(";")]
        if len(parts) != 3 or not parts[0]: die(f"--line {raw!r}: want \"name;qty;unit price\"")
        try: q = int(parts[1])
        except ValueError: die(f"--line {raw!r}: qty must be a whole number")
        if q < 1: die(f"--line {raw!r}: qty must be at least 1")
        lines.append({"name": parts[0][:200], "quantity": q, "unit_amount": money(parts[2], f"--line {raw!r} price")})
    goods = before - ship - tax
    if lines and sum(l["quantity"] * l["unit_amount"] for l in lines) != goods:
        have = sum(l["quantity"] * l["unit_amount"] for l in lines)
        die(f"the lines add up to {fmt(have, cur)} but --amount{' plus the coupon' if coupon else ''} minus shipping and tax is {fmt(goods, cur)}: the request must be the exact checkout total")
    spec = {"merchant": a.merchant, "url": a.url, "item": a.item, "detail": a.detail, "amount": amount, "currency": cur, "shipping": ship, "tax": tax,
            "lines": lines or None, "why": a.why, "thread": a.thread, "test": bool(a.test) or None, "agent": env("NAME") or "agent", **({"coupon": coupon} if coupon else {})}
    no_card(spec)
    if not a.shops and not a.test:
        die("--shops FILE: a real ask names the 2 or 3 best shops you compared (price, stock, shipping, arrival, how each takes payment),"
            f" best first, whether or not they take Link: see {CMD} help buy")
    if a.shops:
        shops, why = load_shops(a.shops, cur, real=not a.test); no_card([shops, why])
        mine = next((x for x in shops if x["name"].lower() == a.merchant.strip().lower()), None)
        if not mine: die(f"--merchant {a.merchant!r} is not one of the shops in --shops: ask for a shop you compared")
        if mine["total"] != before: die(f"--shops gives {mine['name']} {fmt(mine['total'], cur)} but --amount {'plus the coupon ' if coupon else ''}is {fmt(before, cur)}: one quote, one total")
        late = late_ids(spec, shops)
        for i in () if a.check else late: record({"ev": "note", "id": i, "late": True})   # so renew, and the card's Ask Link again, refuse it from now on
        spec["deliver_to"] = right_place(shops, not a.test)   # before the person is asked to pick, too
        no = a.chosen and mine["pays"] == "link" and not_picked(a.chosen, spec, shops, mine)   # another shop is refused below, picked or not
        if no: die(f"--chosen {a.chosen}: {no}")
        if shops[0]["pays"] != "link" and not a.chosen:   # whichever shop --merchant names: the person picks
            one_ask(spec, late)
            if a.check:
                print(f"check: the best shop, {shops[0]['name']}, {pay_words(shops[0])}: this ask would post the shop choice for the person"
                      " and ask Link for nothing (exit 7)"); sys.exit(CHOOSE_EXIT)
            choose(a, spec, shops, why)
        if mine["pays"] != "link": die(f"{mine['name']} {pay_words(mine)}, so a Link card can't pay it: take one of the other ways on")
        for u in (spec["url"], mine["url"]): shop_barred(u, mine["name"], a.test)
        bars = "" if a.test or mine.get("best") or a.chosen else shop_bars(shops[0]["url"])
        if bars: die(f"no agent buys at {shops[0]['name']}, the best shop in --shops: {bars}. Put {mine['name']} first and say why, with that in it")
        if not mine.get("best") and not a.chosen:
            die(f"the best shop in --shops is {shops[0]['name']}, which takes Link: ask for it, or put {mine['name']} first and say why it is best")
        if not a.test:
            spec["walk_cart"] = walk_check(a.shops, mine["name"])   # its steps walked, unchanged, at this total and day
            if not mine.get("charges"): print(f"note: --shops doesn't say when {mine['name']} takes the money: read its terms or checkout page and set \"charges\" to one of {', '.join(CHARGES)}")
            if not shop_rules(spec["url"]): print(f"note: nobody has read {mine['name']}'s own rules in the last 30 days: read its robots.txt and front page for whether an agent may use its checkout, and save the answer in buy-rules.json, before you send this ask")
        spec.update(shops=shops, shops_why=why, chosen=a.chosen or None)
    else: late, spec["deliver_to"] = (), right_place(None, False)
    shop_open(spec["url"], spec["merchant"], a.test); one_ask(spec, late); link_known(a.test)
    if a.check:
        print(f"check: passes every refusal a{' test' if a.test else ' real'} ask makes; it would ask Link for {fmt(amount, cur)} at {a.merchant.strip()[:120]}"
              f" ({fmt(goods, cur)} goods, {fmt(ship, cur)} shipping, {fmt(tax, cur)} tax). {f'{coupon_sum(spec, cur)}. ' if coupon else ''}{place_words(spec)}{' ' if spec['deliver_to'] else ''}Nothing was asked, posted or recorded.")
        return
    asked(create_alone(spec))
def asked(b):
    print(f"{b['id']}  {b['status']}  " + (f"a watcher wakes you (@{b['agent']}) in thread {b['thread']} when the person answers: end your turn"
                                           if b.get("watch") else f"next: {CMD} buy wait {b['id']}"))

def callback_url(thread):
    """Where Link sends the approval window back once the person answers: the dashboard's own outside name (web.json), as
    https://NAME/?linkback=1&t=THREAD. The page there closes the pop-up, or shows the thread if it can't. Link's callback proves
    nothing (its README: retrieve the request before acting), and nothing here acts on it: the watcher still reads Link's status.
    None when the dashboard has no outside name (then Open in Link is a plain new tab, as before)."""
    base = env("BUY_CALLBACK_HOST")
    if base is None:
        try: sites = (json.loads((STATE / "web.json").read_text()).get("outside") or {}).get("sites") or []
        except (OSError, ValueError, AttributeError): sites = []
        sites = list(sites) if isinstance(sites, (list, dict)) else []   # a list of names, or a map keyed by name
        sites = [str(x).strip().lower().rstrip(".") for x in sites if isinstance(x, str)]
        base = next((x for x in sites if x.startswith(CMD + ".")), sites[0] if sites else "")
    if not re.fullmatch(r"[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+", base or ""): return None
    return f"https://{base}/?" + urllib.parse.urlencode({"linkback": "1", **({"t": str(thread)[:40]} if thread else {})})

def create(spec, renews=None, first=None):
    """One Link spend request for spec (the cart, its totals and why), posted as a card, with a watcher that wakes the agent on an answer."""
    cur, amount, ship, tax, agent = spec["currency"], spec["amount"], spec["shipping"], spec["tax"], spec["agent"]
    coupon = spec.get("coupon"); goods = amount - ship - tax + (coupon["amount"] if coupon else 0)
    lines = spec.get("lines") or [{"name": spec["item"][:200], "quantity": 1, "unit_amount": goods}]
    detail = spec.get("detail") or ""
    ctx = ((f"{coupon_sum(spec, cur)}. Incl." if coupon else f"Checkout total {fmt(amount, cur)} incl.") + f" shipping {fmt(ship, cur)} and tax {fmt(tax, cur)}, one time, at {spec['merchant'][:120]}."
           f" Asked by agent {agent[:40]} (thread {spec['thread'][:40]}); the card is used once for this cart only and deleted after."
           f" Item: {spec['item'].strip()[:300]}" + (f" ({detail.strip()[:400]})" if detail else "") + f". Why: {spec['why'].strip()[:500]}")
    if spec.get("quote"):   # the shop's words only: the agent's why, its name and its thread's name never reach the page the owner approves on
        ctx = (f"Checkout total {fmt(amount, cur)} incl. shipping {fmt(ship, cur)} and tax {fmt(tax, cur)}, one time, at {spec['merchant'][:120]}. Items: {detail}."
               " One shop's own prices, not compared with others. The card is used once for this cart only and deleted after.")
    where = place_words(spec)
    if where: ctx = f"{where} {ctx}"   # first, so the cut below never drops it
    exp = now() + dt.timedelta(hours=VALID_HOURS, minutes=10)
    argv = ["spend-request", "create", "--merchant-name", kv(spec["merchant"])[:120], "--merchant-url", spec["url"], "--context", ctx[:1500],
            "--amount", str(amount), "--currency", cur, "--request-approval", "--expires-at", exp.strftime("%Y-%m-%dT%H:%M:%SZ"),
            *([] if spec.get("quote") else ["--metadata", f"h2_agent:{kv(agent)[:80]}", "--metadata", f"h2_thread:{kv(spec['thread'])[:80]}"])]
    for l in lines:
        argv += ["--line-item", f"name:{kv(l['name'])},quantity:{l['quantity']},unit_amount:{l['unit_amount']}"
                 + (f",description:{kv(detail)[:300]}" if detail and len(lines) == 1 else "") + f",product_url:{spec['url']}"]
    argv += ["--total", f"type:subtotal,display_text:Items,amount:{goods}", "--total", f"type:shipping,display_text:Shipping,amount:{ship}",
             "--total", f"type:tax,display_text:Tax,amount:{tax}",
             *(["--total", f"type:discount,display_text:Coupon {kv(coupon['name'])} taken off,amount:{coupon['amount']}"] if coupon else []),
             "--total", f"type:total,display_text:Total,amount:{amount}"]
    cb = callback_url("" if spec.get("quote") else spec["thread"])   # a quoted ask sends Link the shop's words only
    if cb: argv += ["--completion-callback-url", cb, "--nonce", secrets.token_hex(32)]   # the nonce isn't kept: the callback is never trusted
    if spec.get("test"): argv.append("--test")
    first = first or iso(); local = f"ask_{secrets.token_hex(6)}"
    base = {**{k: spec.get(k) for k in ("merchant", "url", "item", "detail", "amount", "currency", "shipping", "tax", "lines", "why", "thread", "test", "agent", "shops", "shops_why", "chosen")},
            **{k: spec[k] for k in (*QUOTED, "deliver_to", "coupon", "walk_cart") if spec.get(k)}, "expires_at": iso(exp), "approve_by": iso(now() + dt.timedelta(minutes=30)), "first_asked": first, **({"renews": renews} if renews else {})}
    with held(local):   # on the books before Link hears of it: if this dies halfway, the sweep ends it
        record({"ev": "ask", "id": local, **base, "status": ASKING})
        try: j, err = link(*argv)
        except SystemExit: record({"ev": "refused", "id": local, "status": "failed", "refused": True}); raise   # it never reached Link
        if err and err != TIMED_OUT:
            record({"ev": "refused", "id": local, "status": "failed", "refused": True})
            die(f"Link refused the request: {err}\n({CMD} buy setup shows whether Link is signed in)")
        bid = (j or {}).get("id")
        if not bid: die(f"Link gave no answer to keep ({err or 'link-cli gave no id'}), but it may have the request: don't ask again before {hm(base['approve_by'])}."
                        f" Tell the person: decline it if it shows in the Link app. {CMD} buy list shows it as {ASKING}")
        url = j.get("approval_url") or (((j.get("status_details") or {}).get("requires_action") or {}).get("next_action") or {}).get("action_url")
        b = {"id": bid, "status": says(j) if says(j) in OPEN | SETTLED - PAID - {"approved"} else "pending_approval", **base, "expires_at": j.get("expires_at") or iso(exp),
             "renew_until": iso(parse_t(first) + dt.timedelta(hours=RENEW_HOURS)), "approval_url": None if LONG.search(str(url)) else url}
        extra = buffer_in(j); no, no_said = buffer_no({**b, "boxed": spec.get("boxed")}, extra, skip=(local, renews))
        if says(j) == "approved":   # rule 1: a yes that came with the answer to the ask is a rule in Link's, not the owner's
            no = "Link approved it by itself, before the owner could see it"; b["was_approved"] = True
            no_said = "Link approved it by itself, before you could see it. Only your own yes counts here. If you have an automatic approval on in your Link app, turn it off."
        if no: b.update(over=no, over_said=no_said, approval_url=None)   # on the books with the ask: should this die before the cancel, a yes in Link is still turned away (cmd_wait)
        elif extra: b["buffer"] = extra
        record({"ev": "ask", **b, "asked_from": local})
        (STATE / "buy-locks" / f"{local}.lock").unlink(missing_ok=True)   # the local id is gone with that line
    if no: over_limit(bid)
    b["watch"] = watch(bid)
    if b["watch"]: record({"ev": "watch", "id": bid, "pid": b["watch"]})
    item, merchant = spec["item"], spec["merchant"]
    lead = ((f"Asking Link again (the last prompt, {renews}, lapsed): " if renews else "Asking ") +
            f"to buy {item} at {merchant} for {fmt(amount, cur)} (shipping and tax included)." + (f" That is {coupon_sum(spec, cur)}." if coupon else "") + (f" {buffer_over(b, extra)}" if extra else "") + (f" {where}" if where and not spec.get("quote") else "") +   # a quoted ask is a sandbox's, which reads the board: its place shows in Link only
            f" Approve or decline it in your Link app; Link's prompt lapses in 30 min, and the card here can send a fresh one until {hm(b['renew_until'])}. Nothing is spent unless you approve in Link." +
            (" (Link test mode: no real money.)" if spec.get("test") else ""))
    if spec.get("quote"): lead += f"\n\nThis is one shop's price, not compared with others. The products and prices are the shop's own words. `{agent}` gives this reason: \"{spec['why']}\""
    if b["status"] == "requires_action": lead = f"Link wants a step first (open the link in the card), then the approval. {lead}"
    if post(b, lead, as_="buy" if renews else None) is not False: told(b)
    return b

def told(b):
    """The post that names the buffer went out: only then does a yes in Link cover it (cmd_wait)."""
    if b.get("buffer"): record({"ev": "told", "id": b["id"], "buffer_told": b["buffer"]})
def over_limit(bid):
    """A request Link gave a buffer that can't stand ends at once: canceled at Link, said in its thread, and the ask fails. If Link doesn't confirm
    the cancel it stays open here, which holds up a second one, with a watcher that turns a yes away."""
    with held(bid) as lock:
        if lock is None: busy(bid)
        no = get(bid, exact=True)["over"]
        try: err = revoke(bid)
        except SystemExit: err = NO_WORD   # link-cli is gone: the post and the watcher are needed all the more
        if paid(get(bid, exact=True), err): to_check(get(bid, exact=True), err); die(f"{err}: {bid} now waits for the owner to look at the shop")
        record({"ev": "cancel_failed" if err else "cancel", "id": bid, "why_cancel": no, **revoked(err), **({} if err else {"status": "canceled"})})
    if err:
        pid = watch(bid)
        if pid: record({"ev": "watch", "id": bid, "pid": pid})
    b = get(bid, exact=True)
    post(b, f"The request for {b['item']} at {b['merchant']}, {fmt(b['amount'], b['currency'])}, can't go ahead. {b['over_said']} " + ("It is canceled at Link, and nothing was bought." if not err else
         "Link didn't confirm that it canceled it: decline it in your Link app. A yes there buys nothing: no agent gets the card."), as_="buy")
    die(f"{bid} was asked for and " + ("canceled" if not err else "couldn't be canceled at Link") + f": {no}")

def hm(t):
    """A short UTC time for a post: 15:30 UTC, or Nov 25 15:30 UTC when it isn't today."""
    t = parse_t(t)
    return t.strftime("%H:%M UTC") if t.date() == now().date() else t.strftime("%b %-d %H:%M UTC")

def watch(bid):
    """Start a detached `wait --wake` for this buy, so the asking agent can end its turn; the watcher's post @-names it. Returns the pid."""
    if env("BUY_NOWATCH"): return None
    try:
        d = STATE / "buy-watch"; d.mkdir(mode=0o700, exist_ok=True)
        with open(d / f"{re.sub(r'[^A-Za-z0-9_-]', '_', bid)}.log", "ab") as log:
            p = subprocess.Popen([sys.executable, "-I", str(Path(__file__).resolve()), "wait", bid, "--wake", "--timeout", str(RENEW_HOURS * 3600)],
                                 stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True, env=os.environ.copy())
    except OSError as e:   # Link has the request by now: its card must still go out, and the timer's sweep asks Link in the watcher's place
        print(f"{CMD} buy: no watcher for {bid}: {e.strerror or type(e).__name__}", file=sys.stderr); return None
    return p.pid

RENEW_PENDING = dt.timedelta(minutes=10)   # longer than a renew takes from its mark to its new ask
def asked_again(b):
    """What this buy was asked again as: the new request's id, "pending" while a renew runs or Link may still have its request, None when
    nothing of it is left and it can be asked again. A renew that died halfway leaves "pending" on the books; its new ask tells how far it got."""
    by = b.get("renewed_by")
    if by != "pending": return by
    kids = [o for o in buys().values() if o.get("renews") == b["id"]]
    for o in reversed(kids):
        if not o["id"].startswith("ask_"): return o["id"]
    if any(o.get("status") == ASKING for o in kids): return by   # the sweep ends it once Link's prompt has lapsed
    t = parse_t(b.get("renewing_at"))
    return by if not kids and t and now() - t < RENEW_PENDING else None

def cmd_renew(a):
    """A fresh Link prompt for a buy whose prompt lapsed unanswered: the same merchant, cart, total and why, until renew_until (24 h from
    the first ask). It asks; it approves nothing. Run by the person's dash (the card's Ask Link again) or by the agent."""
    sweep()
    if not get(a.id, exact=True).get("boxed"): return renew(a)
    with held("box-ask") as lock:   # core/buybox.py's own lock for an ask: from the month's check to the new ledger line, no other ask fits under the same limit
        if lock is None: die("an agent in the sandbox is asking for something right now: try again in a minute")
        b = get(a.id, exact=True); other = next((o for o in buys().values() if o.get("boxed") and o.get("agent") == b.get("agent") and o["id"] != b["id"] and o.get("status") in LIVE), None)
        if other: die(f"`{b.get('agent')}` has {other['id']} open ({other['status']}): one at a time for an agent in the sandbox. End that one first")
        renew(a)

def renew(a):
    b = get(a.id, exact=True)
    # so no answer lands, and no ask for the same thing and no second renew starts, between these checks and the line below
    with held(b["id"]) as lock, alone(b) as only:
        if lock is None: busy(b["id"])
        if only is None: die(f"the same thing is being asked for right now: {b['id']} is not asked beside it")
        b = get(b["id"], exact=True)
        again = asked_again(b)
        if again == "pending": die(f"{b['id']} is being asked again, or Link never answered and may have that request: wait up to 40 minutes, and tell the person to decline it if it shows in the Link app")
        if again: die(f"{b['id']} was already asked again as {again}")
        if b.get("late"): die(f"{b.get('merchant')} {LATE}, which a Link card can't pay, so {b['id']} is not asked again" + (f": end it with {CMD} buy cancel {b['id']}" if b["status"] in OPEN else ""))
        if b["status"] in OPEN and parse_t(b.get("approve_by")) and parse_t(b["approve_by"]) > now() and not a.force:
            die(f"{b['id']} is still waiting in Link (until {hm(b['approve_by'])}): approve it there")
        o = twin(b); anew = (f"end it with {CMD} buy cancel {b['id']}, then " if b["status"] in OPEN else "") + (f"look at {o['id']}, which asks for the same thing: {way_on(o)}" if o else f"start a new one with {CMD} buy ask")
        if b.get("was_approved"): die(f"Link approved {b['id']} once, and only an unanswered request can be asked again: " + (way_on(b) if going(b) else anew))
        if b["id"].startswith("ask_"): die(f"{b['id']} {closed_to_agents(b)}" if b["status"] == ASKING else f"{b['id']} never got an answer from Link: {anew}")
        if b["status"] not in OPEN | {"expired"}: die(f"{b['id']} is {b['status']}: only an unanswered request can be asked again")
        for o in sorted(buys().values(), key=lambda o: not going(o)):   # its agent has the same thing open, on its way or bought: two requests could both be paid
            if o["id"] != b["id"] and thing(o) == thing(b) and (o.get("status") in OPEN | {ASKING} or o.get("was_approved") or asked_again(o) == "pending"):
                die(f"{o['id']} asks for the same thing ({o.get('status')}): {b['id']} is not asked again beside it. " + (f"Look at {o['id']} instead: {way_on(o)}" if going(o) else f"That one is over: to buy it once more, {anew}"))
        until = renew_ends(b)
        if now() > until: die(f"{b['id']} is past its {RENEW_HOURS} h, so it can't be renewed: {anew}, from the agent")
        no = cap_no(b["amount"], b["currency"])
        if no: die(no)
        link_known(b.get("test")); shop_barred(b.get("url"), b.get("merchant"), b.get("test"))
        shop_open(b.get("url"), b.get("merchant"), b.get("test"), b.get("quote"), b["id"])
        month_check(b["amount"], b["currency"], skip=(b["id"],))
        if b.get("boxed"): box_month_check(b["amount"], b["currency"], skip=(b["id"],))
        place, was = delivery(), b.get("deliver_to")   # a real ask from before any place was saved has quotes for nobody's address
        if was and (not place or area(place) != area(was)) or place and not was and not b.get("test"):
            die(f"the delivery details changed since {b['id']} was asked, so its total may be wrong: {anew}")
        if b.get("unsaid"): die(f"{b['id']} ran out while Link gave no answer on whether it was approved: start a new one with {CMD} buy ask")
        j, err = link("spend-request", "retrieve", b["id"], timeout=30)   # it may have been approved with nothing here waiting for the answer
        if err or not says(j): die(f"Link doesn't say how {b['id']} stands ({err or 'no status'}), and an approved one is never asked again: try again in a few minutes")
        if j["status"] in PAID:
            to_check(b, paid_why(j["status"])); die(f"{paid_why(j['status'])}: {b['id']} now waits for the owner to look at the shop, and is not asked again")
        if j["status"] == "approved":
            record({"ev": "note", "id": b["id"], "unfetched": True})
            die(f"Link approved {b['id']}, and only an unanswered request can be asked again: " + (f"{CMD} buy wait {b['id']} fetches the card" if b["status"] in OPEN and not ran_out(b) else anew))
        if j["status"] == "denied":
            if b["status"] in OPEN and not watcher_alive(b): lapse(b)   # the no goes on the books, so a new ask isn't held up by it
            die(f"{b['id']} was declined in Link: only an unanswered request can be asked again")
        record({"ev": "renewing", "id": b["id"], "renewed_by": "pending", "renewing_at": iso()})
    if b["status"] in OPEN | {"expired"}:  # a locally expired request may still be open at Link: never two prompts for one buy
        err = revoke(b["id"])
        if err:   # not canceled: it ended by itself, or it can still be approved (or just was), and then a second one could be paid too
            j, bad = link("spend-request", "retrieve", b["id"], timeout=30); st = says(j)
            if bad or st not in ("expired", "canceled", "failed"):
                record({"ev": "renewing", "id": b["id"], "renewed_by": None})
                if st == "approved": record({"ev": "note", "id": b["id"], "unfetched": True})
                told = paid_why(st) if st in PAID else err if paid(b, err) else ""   # the word may come only with the cancel
                if told: to_check(b, told); die(f"{told}: {b['id']} now waits for the owner to look at the shop, and is not asked again")
                die(f"Link would not cancel {b['id']}, which it says is {st or 'of unknown status'}: not asking a second time while the first may still be approved."
                    f" Try again in a few minutes ({link_no(b, err)})")
    spec = {k: b.get(k) for k in ("merchant", "url", "item", "detail", "amount", "currency", "shipping", "tax", "lines", "why", "thread", "test", "agent", "shops", "shops_why", "chosen", *QUOTED)} | {"deliver_to": place} | {k: b[k] for k in ("coupon", "walk_cart") if b.get(k)}
    try: nb = create(spec, renews=b["id"], first=b.get("first_asked") or iso(until - dt.timedelta(hours=RENEW_HOURS)))
    except SystemExit:   # Link refused it, or never heard of it. With no answer at all Link may have it: the mark stays until that prompt has lapsed
        if not any(o.get("renews") == b["id"] and o.get("status") == ASKING for o in buys().values()): record({"ev": "renewing", "id": b["id"], "renewed_by": None})
        raise
    record({"ev": "status", "id": b["id"], "status": "expired" if b["status"] in OPEN | {"expired"} else b["status"], "renewed_by": nb["id"]})
    print(f"{nb['id']}  {nb['status']}  (asks again for {b['id']})")
    au = nb.get("approval_url") or ""   # the card's one-tap Ask Link again opens this new prompt's page
    if re.fullmatch(r"https://([a-z0-9-]+\.)*link\.com/[^\s]*", au): print(f"approve: {au}")

def watcher_alive(b):
    """The buy's watcher (a detached `wait --wake`) is still running."""
    pid = b.get("pid")
    try: return bool(pid) and b["id"] in Path(f"/proc/{int(pid)}/cmdline").read_bytes().decode(errors="replace")
    except (OSError, ValueError): return False

def wait_ledger(b, timeout):
    """A watcher already polls Link for this buy: follow the ledger it writes instead of polling Link twice."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        b = get(b["id"], exact=True)
        if b["status"] not in OPEN or not watcher_alive(b): break
        time.sleep(5)
    print(f"{b['id']} {b['status']}" + (f": the card: {CMD} buy card {b['id']}" if b["status"] == "approved" else ""))
    show(b)

def cmd_wait(a):
    sweep()
    b = get(a.id)
    if b["status"] not in OPEN: print(f"{b['id']} is {b['status']}"); return show(b)
    if not a.wake and watcher_alive(b): return wait_ledger(b, a.timeout)
    wake = wake_name(b) if a.wake else ""
    approve_by = parse_t(b.get("approve_by")); by = "buy" if a.wake else None
    card_dir(); out = card_path(b["id"])
    if os.path.lexists(out): shred(b["id"])  # a leftover from an earlier wait: link-cli won't overwrite it, and it must not be a symlink
    deadline = time.time() + a.timeout; refused = False; looks = 0
    while True:
        left = max(10, int(deadline - time.time()))
        j, err = link("spend-request", "retrieve", b["id"], "--interval", "3", "--timeout", str(min(left, 600)), "--include", "card",
                      "--output-file", str(out), timeout=min(left, 600) + 60)
        bare = says(j) == "approved" and not out.is_file(); looks += bare   # link-cli writes no file, and says nothing, when the answer has no card
        if says(j) in SETTLED and not (bare and looks < CARD_LOOKS and not b.get("over")): break
        if bare:
            if not b.get("was_approved"): record({"ev": "note", "id": b["id"], "was_approved": True}); b = get(b["id"], exact=True)   # an approved one is never asked again, whatever Link says next
            time.sleep(3); continue
        if says(j) not in OPEN: shred(b["id"])   # no answer yet, or a word nobody here knows: a card file beside it is not an approval
        if says(j) == "requires_action" and a.wake:
            if not b.get("action_posted") and not b.get("over"):
                record({"ev": "status", "id": b["id"], "status": "requires_action", "action_posted": True}); b = get(b["id"], exact=True)
                post(b, "Link wants a step from you before the approval: open the link in the card, then approve in your Link app.", as_="buy")
        elif says(j) == "requires_action":
            url = (((j.get("status_details") or {}).get("requires_action") or {}).get("next_action") or {}).get("action_url") or b.get("approval_url")
            print(f"{b['id']} requires_action: Link wants a step from the person first" + (f": {url}" if url else "") + f". Then: {CMD} buy wait {b['id']}"); return
        if err and "POLLING_TIMEOUT" not in err and "timed out" not in err: die(f"retrieve failed: {err}")
        if a.wake and approve_by and now() > approve_by + dt.timedelta(minutes=5):  # Link kept it open past its 30 min: it ends here once it is canceled there
            with held(b["id"], 150) as lock:
                if lock is None: busy(b["id"])
                cur = get(b["id"], exact=True)
                if cur.get("renewed_by") or cur["status"] not in OPEN:   # asked again, or someone else wrote the answer: a renew that fails leaves it to the sweep
                    print(f"{b['id']} " + ("is being asked again" if cur.get("renewed_by") else f"is {cur['status']}")); return
                k, _ = link("spend-request", "retrieve", b["id"], timeout=30)   # the lock may have taken minutes: a yes given meanwhile is never canceled
                if says(k) and says(k) not in SETTLED | PAID and not cur.get("was_approved") and give_up(cur, f" (`{b['agent']}` is woken when you answer.)"):
                    print(f"{b['id']} is expired"); return
            if get(b["id"], exact=True)["status"] == CHECK: print(f"{b['id']} is {CHECK}: the owner is asked to look at the shop"); return   # the cancel's answer told of a payment
            if refused: print(f"{b['id']} could not be canceled at Link, so it stays open here. The sweep tries again"); return
            refused = True; continue   # the owner may have answered just now: one more look at Link, which also fetches the card
        if time.time() >= deadline:
            print(f"{b['id']} still {says(j) or b['status']} after {a.timeout}s" + (f" ({err})" if err else "")); return
        time.sleep(3)
    st = j["status"]
    with held(b["id"], 150) as lock:
        if lock is None: busy(b["id"])
        cur = get(b["id"], exact=True)
        if cur.get("renewed_by"):  # the person asked Link again: the new request has its own watcher and card
            shred(b["id"]); print(f"{b['id']} was asked again as {cur['renewed_by']}"); return
        if cur["status"] not in OPEN:  # someone wrote the answer first, and the buy may be further on by now: never write over that
            if cur["status"] in ENDED: shred(b["id"])
            print(f"{b['id']} is {cur['status']}"); return show(cur)
        if st in PAID: to_check(cur, paid_why(st)); print(f"{b['id']}: {paid_why(st)}. The owner is asked to look"); return
        ev = {"ev": "status", "id": b["id"], "status": st}
        extra = buffer_in(j); extra = extra if extra is None else max(extra, cur.get("buffer") or 0)
        no = cur.get("over") or (buffer_over(cur, extra) if extra is None or extra > (cur.get("buffer_told") or 0) else "")
        bare = st == "approved" and not no and (out.is_symlink() or not out.is_file())
        if bare: no = f"Link gave no card with its yes. To buy it after all, {cur['agent']} asks with a new request."
        if st == "approved" and no:   # the owner was asked for less than this card can be charged: it goes unused
            shred(b["id"]); err = revoke(b["id"])
            if paid(cur, err): to_check(cur, err); print(f"{b['id']}: {err}. The owner is asked to look"); return
            record({**ev, "status": "canceled", "was_approved": True, "card_file": None, "why_cancel": no, **({"buffer": extra} if extra else {}), **revoked(err)})
            post(get(b["id"], exact=True), f"{wake}Approved in Link, but the card was not used and nothing was bought. {cur.get('over_said') or no} " + ("" if cur.get("over") or bare else "No post here had said that. ")
                 + ("The card is canceled at Link." if not err else not_canceled(b, err)), as_=by)
            print(f"{b['id']} is canceled: {no}"); return
        if st == "approved":
            os.chmod(out, 0o600); ev.update(card_file=str(out), last4=last4_file(out) or last4(j))
        else: shred(b["id"])
        record(ev); b = get(b["id"], exact=True)
    more = f" {buffer_over(b, b['buffer'])}" if b.get("buffer") else ""
    if st == "approved" and b.get("quote"):
        post(b, f"{wake}Approved in Link: a one-time card for {b['merchant']}, up to {fmt(b['amount'], b['currency'])}.{more} `{CMD} buy record {b['id']}` starts the checkout.", as_=by)
        print(f"{b['id']} is approved: {CMD} buy record {b['id']}")
    elif st == "approved":
        post(b, f"{wake}Approved in Link: a one-time card ending {b.get('last4') or '????'} for {b['merchant']}, up to {fmt(b['amount'], b['currency'])}.{more}"
                f" {b['agent']} checks out now, on screen record, and posts the receipt here."
                + (f" (Card file: {CMD} buy card {b['id']}; then {CMD} buy done {b['id']} --recording PATH --receipt PATH.)" if wake else ""), as_=by)
        print(f"card file: {out} (0600; use it for this one checkout, never print it)\nthen: {CMD} buy done {b['id']} --recording PATH --receipt PATH")
    else: post(b, (wake if st == "denied" or yes_no_card(b) else "") + answer_text(b) + (f" (`{b['agent']}` is woken when you answer.)" if a.wake and st == "expired" and renewable(b) else ""), as_=by)

def wake_name(b):
    """@agent, for a post that should wake the one who asked; "" when its name isn't one."""
    return f"@{b['agent']} " if re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,39}", str(b.get("agent", ""))) else ""
def answer_text(b):
    """What Link's answer, other than an approval, says in the thread."""
    st = b["status"]
    if st != "denied" and yes_no_card(b): return f"Approved in Link, but its card never came here, and now Link says the request is {st}: nothing bought. To buy it after all, {b['agent']} asks with a new request."
    if st == "expired" and renewable(b):
        return f"Link's prompt lapsed without an answer: nothing bought. Ask Link again on this card sends a fresh prompt for the same cart until {hm(b['renew_until'])}."
    return {"denied": "Declined in Link: nothing bought.", "expired": "The request expired in Link without an answer: nothing bought.",
            "canceled": "Canceled: nothing bought."}.get(st, f"Link says {st}: nothing bought.")

def yes_no_card(b):
    """Link said yes to it (not one that was asked wrongly, `over`). For a buy still open, or over without a card: its card never came here."""
    return bool(b.get("was_approved") and not b.get("over"))
def renewable(b):
    """An unanswered ask that hive buy renew (the card's Ask Link again) may still send again."""
    t = parse_t(b.get("renew_until"))
    return bool(t and t > now() and not b.get("late") and not asked_again(b) and not b.get("was_approved") and b.get("status") in OPEN | {"expired"})

def cmd_card(a):
    sweep()
    b = get(a.id, exact=True); p = card_path(b["id"])
    if b.get("quote"): die(f"{b['id']} came from a quote: {CMD} buy record {b['id']} types its card, nobody else does")
    if b["status"] != "approved" or not p.exists(): die(f"{b['id']} has no live card (status {b['status']})")
    print(f"{p}\nonly at {b['merchant']} ({short_url(b['url'])}), only this cart, at most {fmt(b['amount'], b['currency'])} with shipping and tax;"
          f" a higher total or another cart: {CMD} buy cancel {b['id']} and ask again. Never print, paste or screenshot the number.")

def contact_file(a, dry=False):
    """--contact FILE; a real run falls back to ~/.hive/buy-contact.json when the person has filled it in. A dry run reads only an
    explicit --contact (and from it only the city, state, zip and country): it never picks up the person's file by itself."""
    session = getattr(a, "session", None)
    f = Path(a.contact).expanduser() if a.contact else None if dry and not session else CONTACT if CONTACT.is_file() else None
    if a.contact and not f.is_file(): die(f"--contact: no file {a.contact}")
    if session and not f: die(f"--session needs the person's contact file ({CONTACT} or --contact): a signed-in account shows their saved address,"
                              " which the mask and the OCR must know")
    return f
def session_args(a):
    if not getattr(a, "session", None): return []
    f = Path(a.session).expanduser()
    if not f.is_file(): die(f"--session: no file {a.session}")
    return ["--session", str(f)]
def contact_values(path):
    """The contact file's email, phone, name and street, for the audit; None if it is missing, a symlink or not JSON."""
    try:
        fd = os.open(str(path), os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(fd, encoding="utf-8") as f: j = json.load(f)
    except (OSError, ValueError, TypeError): return None
    if not isinstance(j, dict): return None
    ad = j.get("address") if isinstance(j.get("address"), dict) else {}
    t = lambda x: "" if x is None or isinstance(x, (dict, list)) else str(x).strip()
    name = t(j.get("name")); w = name.split()
    return {"email": t(j.get("email")), "phone": t(j.get("phone")), "name": name, "first": t(j.get("first_name")) or (w[0] if w else ""),
            "last": t(j.get("last_name")) or (w[-1] if len(w) > 1 else ""), "line1": t(ad.get("line1"))}
_nw = lambda s: " " + re.sub(r"[^a-z0-9@\u00c0-\uffff]+", " ", str(s or "").lower()).strip() + " "
_cmp = lambda s: re.sub(r"[^a-z0-9@\u00c0-\uffff]", "", str(s or "").lower())
def account_labels():
    """The hive's Claude account labels (~/.claude-<label>, or HIVE_BUY_ACCOUNTS, colon-separated): the starter names them in its
    usage-limit notices, and one may be the person's name run together. A label is the hive's own, not a detail the buy leaked."""
    e = env("BUY_ACCOUNTS")
    names = e.split(":") if e is not None else [d.name.removeprefix(".claude-") for d in HOME.glob(".claude-*")]
    return sorted({n.strip().lower() for n in names if len(n.strip()) >= 3}, key=len, reverse=True)
def drop_labels(text, labels):
    for n in labels: text = re.sub(rf"(?<![a-z0-9]){re.escape(n)}(?![a-z0-9])", " ", text, flags=re.I)
    return text
def contact_hits(text, c):
    """Which of the person's contact values a text holds, as buy_record.mjs's contactLeaks reads them: the email, the phone's last
    7 digits, the first and last name on one line (or run together), the street's house number and first word."""
    if not c or not text: return []
    hits, email, ph = set(), _cmp(c["email"]), re.sub(r"\D", "", c["phone"])[-7:]
    f, l, whole = _nw(c["first"]).strip(), _nw(c["last"]).strip(), _cmp(c["name"])
    k = _nw(c["line1"]).split()
    street = re.compile(rf"(^|[^a-z0-9]){re.escape(k[0])}\s+{re.escape(k[1])}([^a-z0-9]|$)") if len(k) >= 2 and re.fullmatch(r"\d+[a-z]?", k[0]) else None
    for line in str(text).split("\n"):
        lw, lc = _nw(line), _cmp(line)
        if len(email) >= 6 and email in lc: hits.add("email")
        if len(ph) == 7 and ph in re.sub(r"\D", "", line): hits.add("phone")
        if (len(f) >= 2 and len(l) >= 2 and f" {f} " in lw and f" {l} " in lw) or (len(whole) >= 6 and whole in lc): hits.add("name")
        if street and street.search(line.lower()): hits.add("street")
    return sorted(hits)

def cmd_record(a):
    """The checkout on screen record (buy_record.mjs): only this merchant's host, the place-order button only when the page's total is
    exactly the approved total (a cent off either way stops it, exit 4), every text field masked in every frame, and every frame OCR'd
    for a card number before anything is kept."""
    if a.dry and not a.steps: die("--dry needs --steps")
    if a.dry: return record_dry(a)
    if not a.id: die("record needs the buy id (or --dry --url URL for a practice run with no card)")
    sweep()
    bid = get(a.id, exact=True)["id"]
    with held(bid, 2) as lock:   # held until the checkout is over and its state written; node holds it too, should this process be killed
        if lock is None: busy(bid)
        checkout(a, take_back(get(bid, exact=True)), lock)

def same_place(b, cf):
    """No checkout to another city than the one the person approved. A file this can't read is refused here: the recorder reads some that this
    doesn't (a byte that isn't UTF-8), so leaving it to the recorder let another city through."""
    if not b.get("deliver_to"): return
    if cf and read_contact(cf) is None: die(f"{cf} can't be read as delivery details (JSON in UTF-8, mode 0600, not a link), so its city can't be checked against the one approved with {b['id']}")
    if ((delivery(cf) if cf else None) or "").casefold() != b["deliver_to"].casefold():
        die(f"the delivery place isn't the one approved with {b['id']}: {CMD} buy cancel {b['id']}, then quote and ask again")
def checkout(a, b, lock):
    p = card_path(b["id"])
    if b["status"] in (ORDERED, CHECK): die(f"{b['id']} {closed_to_agents(b)} (one card, one purchase)", 2)
    if b["status"] != "approved" or not p.is_file(): die(f"{b['id']} has no live card (status {b['status']})")
    if b.get("quote"): return checkout_quoted(a, b, lock, p)
    if not a.steps: die("record needs --steps STEPS.json")
    host = (urllib.parse.urlsplit(b.get("url") or "").hostname or "").lower()
    if not host: die(f"{b['id']} has no merchant url")
    host = host.removeprefix("www.")  # the approved merchant and its subdomains (www., checkout., ...)
    out = RECS / safe(b["id"]); out.mkdir(parents=True, exist_ok=True, mode=0o700); os.chmod(out, 0o700)
    for d in stages(b["id"]): shutil.rmtree(d, ignore_errors=True)
    total = f"{b['amount'] / 100:.2f}"; cf = contact_file(a); session = session_args(a); same_place(b, cf)
    try: todo = json.loads(Path(a.steps).read_text()); todo = todo.get("steps") if isinstance(todo, dict) else todo; todo = todo if isinstance(todo, list) else []   # the recorder names what is wrong with a bad file
    except (OSError, ValueError): todo = []
    if any("$card." in str(x.get("value")) for x in todo if isinstance(x, dict)) and not any("place" in x for x in todo if isinstance(x, dict)):
        die("the steps type the card but have no place step: the order button is pressed by a place step only, which checks the total and writes the press down first")
    if cf and LONG.search(str(cf)): die("--contact: that path holds a number as long as a card number: rename the file")
    # the cart the walk read, for the recorder to compare. A run that pays an order an earlier one made goes by that run's note (cart-checked.json)
    kept = out / "walk-cart.json"; kept.unlink(missing_ok=True)
    if b.get("walk_cart"): kept.touch(0o600); kept.write_text(json.dumps(b["walk_cart"]))
    with starting(b): record({"ev": "checkout", "id": b["id"], "status": STARTED, "checkout_exit": None})
    rc = 1; limit = float(env("BUY_RUN_MAX") or RUN_MAX)   # the recorder keeps a limit of its own a little later, for when this process is killed
    try:
        rc = run_node(["node", str(Path(__file__).resolve().parent / "buy_record.mjs"), "run", "--steps", a.steps, "--card", str(p),
                       *(["--contact", str(cf)] if cf else []), *session, "--out", str(out), "--allow-host", host, "--max-total", total, *(["--cart", str(kept)] if kept.is_file() else []),
                       "--currency", (b.get("currency") or "usd").lower(), "--ledger", str(LEDGER), "--buy-id", b["id"], "--limit", f"{limit + 30:.0f}"], keep=(lock,), limit=limit)
        filmed = rc in (0, 4, 5, 6) and (out / "checkout.webm").is_file()
        record({"ev": "record", "id": b["id"], "recording_exit": rc, **({"recording": str(out / "checkout.webm")} if filmed else {}),
                **({"contact": str(cf)} if cf else {})})
    finally: state = settle(get(b["id"], exact=True), rc)
    asked = state == CHECK   # the button was pressed: the owner has been asked to look, and it is theirs to close
    hands_off = " The owner has been asked to look at the shop: don't cancel it, run it again or close it with done." if asked else ""
    if rc == 3: die("a card number or the person's contact details showed in the recording; it is deleted. Post that in the thread (never the image)"
                    + ("." + hands_off if asked else ", and finish by hand."), 3)
    if rc == 5: die(f"the page showed a total above the approved {fmt(b['amount'], b.get('currency', 'usd'))} after the order button:"
                    f" post the recording ({out / 'checkout.webm'}) and say so in the thread.{hands_off}", 5)
    if rc == 6: die(f"3-D Secure: the bank asked to verify the payment, which is the person's step. "
                    + (hands_off.strip() if asked else "Stop and ask the person in the thread; do not answer it, cancel or run again.") + f" The recording is {out / 'checkout.webm'}", 6)
    if rc == 4 and not asked: print(f"the checkout stopped before the order button: if the total differs from the approved {fmt(b['amount'], b.get('currency', 'usd'))} by even a cent"
                      f" or the cart changed, {CMD} buy cancel {b['id']}{', cancel the unpaid order at the shop' if b.get('coupon') else ''} and ask again with the new total. If the shop refused this browser, cancel it too and pick another shop", file=sys.stderr)
    elif asked: print(f"the checkout stopped after the order button.{hands_off}", file=sys.stderr)
    if rc == 0 and b.get("coupon") and (out / "order-submitted.json").is_file() and not (out / "card-used.json").is_file():
        print(f"the order is made at the shop and not paid. Next is the run that pays it: {CMD} buy record {b['id']} --steps the steps with the card and the place step")
    elif rc == 0: print(f"then: {CMD} buy done {b['id']} --recording {out / 'checkout.webm'} --receipt {out}/<the receipt shot>.png --charged AMOUNT")
    sys.exit(rc)

def checkout_quoted(a, b, lock, p):
    """The checkout of a buy from a quote: the shop file's own steps, a clean browser, the cart read again. It has one try."""
    if a.steps or a.session or a.contact: die(f"{b['id']} came from a quote: its shop file says the steps, so record takes only the id")
    sf, shop, sha = shop_of(b["shop"]); cf = contact_file(a); bid = b["id"]
    if sha != b["shop_sha"]: die(f"{b['merchant']}'s shop file changed since the quote: {CMD} buy cancel {bid}, then quote again")
    if not cf: die("the person hasn't filled in the delivery details (Settings › Buying)")
    same_place(b, cf)
    try: its = sf.items(shop, b["cart"])
    except sf.ShopError as e: die(str(e))
    out = RECS / safe(bid); out.mkdir(parents=True, exist_ok=True, mode=0o700); os.chmod(out, 0o700)
    for d in stages(bid): shutil.rmtree(d, ignore_errors=True)
    with starting(b): record({"ev": "checkout", "id": bid, "status": STARTED, "checkout_exit": None})   # two approved buys at one shop: the second waits until the first is closed
    rc = 1; limit = float(env("BUY_RUN_MAX") or RUN_MAX)
    try:
        rc, res = shop_run(sf, shop, its, "order", out, "--card", str(p), "--contact", str(cf), "--max-total", f"{b['amount'] / 100:.2f}", "--ledger", str(LEDGER), "--buy-id", bid,
                           "--limit", f"{limit + 30:.0f}", dry=False, keep=(lock,), limit=limit)
        ch = re.fullmatch(r"(\d{1,6})\.(\d\d)", str(res.get("charged") or "")); got = res.get("receipt")
        got = str(out / Path(got).name) if rc == 0 and got and (out / Path(got).name).is_file() else None
        record({"ev": "record", "id": bid, "recording_exit": rc, "contact": str(cf), "receipt": got, "charged": int(ch[1] + ch[2]) if ch else None,
                "recording": str(out / "checkout.webm") if rc in (0, 4, 5, 6) and (out / "checkout.webm").is_file() else None})
    finally: state = settle(get(bid, exact=True), rc)
    print(f"{bid} {state}"); sys.exit(0 if state == "done" else rc or 4)

def run_node(cmd, capture=False, keep=(), limit=None):
    """Run the recorder and pass a kill on to it: killed alone, node would be orphaned with its unscanned staging dir; told, it
    deletes the staging dir itself before it exits. keep: descriptors node holds too (the buy's lock). limit: seconds
    before it is told to stop, and killed 15 s later (exit 1). capture: its stdout goes to stderr line by line and comes back with the exit code."""
    import signal
    p = subprocess.Popen(cmd, pass_fds=keep, **({"stdout": subprocess.PIPE, "text": True} if capture else {})); old = {}; lines = []
    def fwd(sig, _f):
        try: p.send_signal(sig)
        except OSError: pass
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP): old[sig] = signal.signal(sig, fwd)
    try:
        def read():
            for l in p.stdout:
                lines.append(l.rstrip("\n"))   # first: whoever reads our output may be gone, and the result still counts
                if l.startswith("{"): continue   # the result names files: the caller says what of it is anyone's business
                with contextlib.suppress(OSError, ValueError): print(l, end="", file=sys.stderr, flush=True)
        if capture: t = threading.Thread(target=read, daemon=True); t.start()   # beside the wait, so the limit holds here too
        def over(rc):
            if capture: t.join(10)
            return (rc, lines) if capture else rc
        while True:
            try: return over(p.wait(limit))
            except subprocess.TimeoutExpired:
                print(f"{CMD} buy: the checkout was still going after {limit / 60:.0f} min: stopped", file=sys.stderr); p.terminate()
                try: p.wait(15)
                except subprocess.TimeoutExpired: p.kill(); p.wait()
                return over(1)
            except InterruptedError: continue
    finally:
        for sig, h in old.items(): signal.signal(sig, h)

def record_dry(a):
    """A practice walk through a real merchant's checkout with no card and no buy: placeholders for the address, the card fields only
    checked, nothing pressed at the order button. Nothing goes in the ledger; the recording is scanned like a real one."""
    if a.id: die("--dry takes no buy id: it holds no card and buys nothing")
    if not a.url: die("--dry needs --url, the merchant's page; only https on its host and subdomains is allowed")
    host = (urllib.parse.urlsplit(a.url).hostname or "").lower().removeprefix("www.")
    if not host or not a.url.startswith("https://"): die(f"--url {a.url} is not an https url")
    out = RECS / f"dry-{re.sub(r'[^A-Za-z0-9_-]', '_', host)}-{time.strftime('%Y%m%d-%H%M%S')}"; out.mkdir(parents=True, mode=0o700)
    cmd = ["node", str(Path(__file__).resolve().parent / "buy_record.mjs"), "run", "--dry", "--steps", a.steps, *(["--contact", str(cf)] if (cf := contact_file(a, dry=True)) else []), *session_args(a), "--out", str(out), "--allow-host", host]
    if a.max_total: cmd += ["--max-total", f"{money(a.max_total, '--max-total') / 100:.2f}"]
    if getattr(a, "currency", None): cmd += ["--currency", a.currency.lower()]
    rc = run_node(cmd)
    print(f"dry run in {out}")
    sys.exit(rc)

def stock_line(words, cap=66):
    """The stock words a dry run read, as requote writes them: a word inside a longer one goes ("backorder" beside "1 item on
    backorder"), counted words ("only 3 left") come first, and only whole words fit in the cap; none read is "in stock"."""
    ws = list(dict.fromkeys(str(w).strip().lower() for w in words or [] if str(w).strip()))
    ws = [w for w in ws if not any(w != o and w in o for o in ws)]
    ws.sort(key=lambda w: not any(c.isdigit() for c in w))
    out = []
    for w in ws:
        if len("; ".join(out + [w])) <= cap: out.append(w)
    return "; ".join(out) or (ws[0][:cap] if ws else "in stock")


def dry_area(cf):
    """The province a dry run types: the recorder's New York placeholder, with what the --contact file has over it."""
    try: ad = json.loads(Path(cf).read_text()).get("address") if cf else {}
    except (OSError, ValueError, AttributeError): return None
    ad = ad if isinstance(ad, dict) else {}
    return region(ad.get("state") or "NY", ad.get("country") or "US")
def cmd_requote(a):
    """The day-of re-quote in one command: each shop in the comparison file with a "steps" field (a dry steps file ending at the order
    button, a path beside the shops file) gets a dry run with no card, its labelled totals are read at the button, and the shop's "total"
    and "quoted" are rewritten only when the run was clean (exit 0, nothing seen in any frame, no stop) and exactly one total was read;
    its "shipping" is rewritten when the same run read exactly one shipping figure beside the total, else kept and named in the output;
    a shop with "shipping_lines" (labels such as a carrier line and a prepaid duties line) gets the sum of those lines, each read once.
    Its "stock" is rewritten from the same run: "in stock (DATE)" when no stock words (backorder, out of stock, sold out, pre-order,
    "only N left") showed on the cart and checkout pages it passed, else the words found and the date, then the shop's "stock_keep" line if it
    has one (a fact about stock no page shows, such as parts that must be bought into stock first).
    A shop whose checkout is in another currency ("checkout_currency") needs --rate CUR=X to be rewritten. A shop with "session": true
    (its cart is in a signed-in account) is run with --session FILE, and only that shop: without --session it is a miss. Nothing else in the file
    changes; a shop that can't be re-quoted keeps its old total and date, and the exit is 1 so the stale quote is not missed.
    A shop re-read clean is stamped "walked" (its steps file's hash, the total, the day, the cart): a real ask on it checks that stamp (walk_check)."""
    path = Path(a.shops).expanduser()
    try: j = json.loads(path.read_text())
    except (OSError, ValueError) as e: die(f"requote {a.shops}: {e}")
    shops = j.get("shops") if isinstance(j, dict) else None
    if not isinstance(shops, list) or not shops: die(f"requote {a.shops}: a JSON object with \"shops\", as {CMD} buy ask --shops takes")
    rates = {}
    for r in a.rate or []:
        m = re.fullmatch(r"([A-Za-z]{3})=(\d+(?:\.\d+)?)", r.strip())
        if not m or float(m[2]) <= 0: die(f"--rate {r}: CUR=X, the ask's currency per one unit of CUR (usd=1.4265)")
        rates[m[1].lower()] = float(m[2])
    cf = contact_file(a, dry=True); today = now().date().isoformat(); changed, missed = False, []
    for i, x in enumerate(shops):
        name = str(x.get("name") or f"shop {i + 1}") if isinstance(x, dict) else f"shop {i + 1}"
        old = f"{x.get('total')} (quoted {x.get('quoted') or 'never'})" if isinstance(x, dict) else "?"
        def miss(why): missed.append(name); print(f"{name}: {old} kept: {why}")
        if not isinstance(x, dict) or not x.get("steps"): miss("no \"steps\" file, re-quote it by hand"); continue
        url = str(x.get("url") or ""); host = (urllib.parse.urlsplit(url).hostname or "").lower().removeprefix("www.")
        if not host or not url.startswith("https://"): miss(f"its url {url!r} is not an https url"); continue
        steps = Path(str(x["steps"])).expanduser()
        if not steps.is_absolute(): steps = path.parent / steps
        if not steps.is_file(): miss(f"no steps file {steps}"); continue
        ccur = str(x.get("checkout_currency") or "").lower()
        if ccur and ccur not in rates: miss(f"its checkout is in {ccur.upper()}: pass --rate {ccur}=X (the ask's currency per one {ccur.upper()})"); continue
        signin = x.get("session") is True
        if signin and not getattr(a, "session", None): miss("it signs in (\"session\": true): pass --session FILE, as jlc-cart's checkout.mjs requote does"); continue
        named = x.get("shipping_lines")
        if named is not None and not (isinstance(named, list) and named and all(isinstance(l, str) and l.strip() for l in named)):
            miss("its \"shipping_lines\" is not a list of line labels"); continue
        out = RECS / f"dry-{re.sub(r'[^A-Za-z0-9_-]', '_', host)}-{time.strftime('%Y%m%d-%H%M%S')}-requote{i + 1}"; out.mkdir(parents=True, mode=0o700)
        cmd = ["node", str(Path(__file__).resolve().parent / "buy_record.mjs"), "run", "--dry", "--steps", str(steps), *(["--contact", str(cf)] if cf else []),
               *(session_args(a) if signin else []), "--out", str(out), "--allow-host", host, *(["--currency", ccur] if ccur else []),
               *(["--shipping-lines", json.dumps(named)] if named else [])]
        print(f"{name}: dry run in {out}", file=sys.stderr)
        rc, lines = run_node(cmd, capture=True)
        res = next((json.loads(l) for l in reversed(lines) if l.startswith("{") and l.rstrip().endswith("}")), None) if lines else None
        if rc == 3: miss("a card number or contact details showed in the dry run (its recording is deleted); fix the steps first"); continue
        if rc != 0 or not res or res.get("card_number_seen") or res.get("contact_seen") or res.get("stopped"):
            miss(f"the dry run didn't end clean (exit {rc}" + (f", stopped: {res['stopped']}" if res and res.get("stopped") else "") + f"); see {out}"); continue
        t = (res.get("place_check") or {}).get("totals")
        if t is None: miss("the steps have no place step, so no total was read"); continue
        if len(t) != 1: miss(f"{len(t)} totals read ({' / '.join(t) or 'none labelled'}), not one; read the shots in {out}"); continue
        if res["place_check"].get("cart_read") is False:   # not the same as a page that lists nothing: the checkout would be held to no cart
            miss(f"{'the page at the order button could not be read' if res['place_check'].get('button_found') else 'the order button the steps end at was not on the page'}, so its cart isn't known: look at the shots in {out}, then run it again"); continue
        read = money(t[0], f"{name}'s read total")
        new = round(read * rates[ccur]) if ccur else read
        note = f" ({ccur.upper()} {t[0]} at {rates[ccur]})" if ccur else ""
        m = re.fullmatch(r"\$?\s*(\d{1,6})(?:\.(\d{1,2}))?", str(x.get("total") or "").strip())
        was = int(m[1]) * 100 + int((m[2] or "0").ljust(2, "0")) if m else None
        x["total"], x["quoted"] = f"{new / 100:.2f}", today; changed = True
        # the walk: what a real ask checks (walk_check), so a steps file edited after this run, or a total typed by hand, is refused
        # and the cart it read there, which the checkout is held to: hashed lines with no address in them (None: the page listed nothing)
        try: cart = json.loads((out / "cart.json").read_text())
        except (OSError, ValueError): cart = None
        x["walked"] = {"steps": steps_sha(steps), "total": x["total"], "date": today, "cart": cart}
        if not cart: print(f"{name}: its page listed nothing at the order button, so no cart is kept: look at the shots in {out}")
        print(f"{name}: {old} -> {new / 100:.2f} (quoted {today}){note}" + ("" if was is None or was == new else f", {'up' if new > was else 'down'} {abs(new - was) / 100:.2f}")
              + ("; \"note\" is not re-read: check it against the shots" if x.get("note") not in (None, "") else ""))
        # the province the run typed at the checkout: a real ask must be for the same one (right_place). Steps that type none leave a hand-written "area"
        if re.search(r"\$contact\.address\.(state|state_name|postal_code)\b", steps.read_text(errors="replace")):
            got = dry_area(cf); x.pop("area", None)
            if got: x["area"] = x["walked"]["area"] = got
            print(f"{name}: quoted for {got or 'an unknown province: the --contact file needs a two-letter state and a country'}" + ("" if cf else f" (the placeholder address: for the saved place, add --contact {CONTACT})"))
        elif not x.get("area"): print(f"{name}: its steps type no province, so say which one the total is for in \"area\" (\"BC, Canada\")")
        # the stock words the run saw on the cart and checkout pages it passed: none is "in stock", else the words, each with the day read
        words, oldst = (res.get("place_check") or {}).get("stock"), x.get("stock")
        if isinstance(words, list):
            # "stock_keep": what no page shows but holds all the same (JLC's extended parts bought into stock), kept after the words read
            keep = str(x.get("stock_keep") or "").strip()
            st = stock_line(words) + f" ({today})" + (f"; {keep}" if keep else "")
            x["stock"] = st
            print(f"{name}: stock {oldst!r} -> {st!r}" if oldst not in (None, "") else f"{name}: stock -> {st!r}")
        else: print(f"{name}: stock {oldst!r} kept: the run read no stock words; check it against the shots in {out}")
        # the shipping line read beside the total: rewritten only when exactly one figure was read, else kept and said; a shop with
        # "shipping_lines" (a carrier line and a duties line, not one "Shipping") sums those lines instead, and only when each read one figure
        sh, oldsh = (res.get("place_check") or {}).get("shipping") or [], x.get("shipping")
        if named:
            got = (res.get("place_check") or {}).get("shipping_lines") or {}
            bad = [f"{l!r} " + (f"read {len(got.get(l.strip()) or [])} figures ({' / '.join(got[l.strip()])})" if got.get(l.strip()) else "not read")
                   for l in named if len(got.get(l.strip()) or []) != 1]
            if bad: print(f"{name}: shipping {oldsh if oldsh not in (None, '') else 'none'} kept: " + "; ".join(bad) + f" at the order button; check it against the shots in {out}")
            else:
                parts = [got[l.strip()][0] for l in named]; sumc = sum(money(v, f"{name}'s read shipping line") for v in parts)
                shn = round(sumc * rates[ccur]) if ccur else sumc; x["shipping"] = f"{shn / 100:.2f}"
                print(f"{name}: shipping {oldsh if oldsh not in (None, '') else 'none'} -> {shn / 100:.2f} ("
                      + (f"{ccur.upper()} " if ccur else "") + " + ".join(parts) + (f" at {rates[ccur]}" if ccur else "") + ")")
        elif len(sh) == 1:
            shn = money(sh[0], f"{name}'s read shipping"); shn = round(shn * rates[ccur]) if ccur else shn
            x["shipping"] = f"{shn / 100:.2f}"
            print(f"{name}: shipping {oldsh if oldsh not in (None, '') else 'none'} -> {shn / 100:.2f}" + (f" ({ccur.upper()} {sh[0]} at {rates[ccur]})" if ccur else ""))
        elif oldsh not in (None, ""):
            print(f"{name}: shipping {oldsh} kept: " + (f"{len(sh)} shipping figures read ({' / '.join(sh)}), not one" if sh else "no shipping line read at the order button")
                  + f"; check it against the shots in {out}")
    if changed:
        tmpf = path.with_name(f".{path.name}.requote"); tmpf.write_text(json.dumps(j, indent=2, ensure_ascii=False) + "\n"); os.replace(tmpf, path)
        print(f"rewrote {path}")
    else: print(f"{path} unchanged")
    if missed: die(f"not re-quoted: {', '.join(missed)}", 1)

def cmd_done(a):
    b = get(a.id, exact=True)
    if b.get("quote"): die(f"{b['id']} came from a quote, and its checkout closes it by itself: it is {b['status']}")
    if b["status"] == "done" and next((e.get("done_post") for e in reversed(events()) if e.get("id") == b["id"] and e.get("ev") == "posted"), None) is False:
        return repost_done(b, a)
    if not a.recording or not a.receipt: die("--recording PATH (the screen recording of the checkout) and --receipt PATH are both required (rule 5)")
    for f in (a.recording, a.receipt):
        if not Path(f).expanduser().is_file(): die(f"no file {f}")
        if LONG.search(str(f)): die(f"{Path(f).name}: that path holds a number as long as a card number, which is never written down here: rename the file")
    charged = money(a.charged, "--charged") if a.charged else None
    with held(b["id"]) as lock:
        if lock is None: busy(b["id"])
        b = take_back(get(b["id"], exact=True))
        if b["status"] in (ASKING, CHECK): die(f"{b['id']} {closed_to_agents(b)}")
        if b["status"] not in ("approved", "expired", ORDERED): die(f"{b['id']} is {b['status']}: done is for an approved buy")
        if b["status"] == "expired" and not b.get("was_approved"):
            die(f"{b['id']} expired in Link without an approval: no card was issued, so nothing was bought and there is nothing to close")
        shred(b["id"]); err = None if b.get("revoked") else revoke(b["id"], True)
        record({"ev": "done", "id": b["id"], "status": "done", "card_file": None, "receipt": a.receipt, "recording": a.recording,
                "charged": charged, **revoked(err)})
    b = get(b["id"])
    over = off_total(b, charged) if charged is not None else ""
    lead = (f"Bought: {b['item']} at {b['merchant']}" + (f", charged {fmt(charged, b['currency'])}" if charged is not None else "") +
            ". The card file is deleted" + (" and the card is canceled at Link." if not err else f". {not_canceled(b, err)} Or try {CMD} buy cancel {b['id']}.") +
            " Recording and receipt attached." + (f" CHARGED {'MORE THAN APPROVED' if charged > b['amount'] else 'ANOTHER AMOUNT THAN APPROVED'}: this is a breach of the rule, say why." if over else ""))
    ok = post(b, lead, files=[a.recording, a.receipt])
    record({"ev": "posted", "id": b["id"], "done_post": ok is not False})

def repost_done(b, a):
    """done ran, but its post failed: post the recorded files again (nothing at Link or in the card dir changes)."""
    done = next(e for e in reversed(events()) if e.get("id") == b["id"] and e.get("ev") == "done")
    files = [done.get("recording"), done.get("receipt")]
    if not all(f and Path(f).expanduser().is_file() for f in files): die(f"the recording or receipt of {b['id']} is gone: {files}")
    ch = done.get("charged")
    lead = (f"Bought: {b['item']} at {b['merchant']}" + (f", charged {fmt(ch, b['currency'])}" if ch is not None else "") +
            ". The card file is deleted" + (" and the card is canceled at Link." if b.get("revoked") else f"; the card is not yet canceled at Link ({link_no(b, b.get('revoke_error'))}).") +
            " Recording and receipt attached (posted again: the first post failed).")
    ok = post(b, lead, files=files)
    record({"ev": "posted", "id": b["id"], "done_post": ok is not False})

def cmd_cancel(a):
    why = scrub(a.why); bid = get(a.id, exact=True)["id"]
    with held(bid) as lock:
        if lock is None: busy(bid)
        b = take_back(get(bid, exact=True))
        no = closed_to_agents(b)
        if no: die(f"{bid} {no}")
        if b.get("quote"): why = said(why)
        shred(bid)
        if b["status"] in ENDED:
            if b.get("revoked"): print(f"{bid} already {b['status']}, card canceled at Link"); return
            err = revoke(bid, b["status"] == "done")
            if paid(b, err): to_check(b, err); die(f"{err}: {bid} now waits for the owner to look at the shop")
            record({"ev": "revoke", "id": bid, "card_file": None, **revoked(err)})
            print(f"{bid} already {b['status']}; " + ("card canceled at Link" if not err else "Link didn't confirm the cancel" if unconfirmed(err) else f"Link refused the cancel: {err}")); return
        err = revoke(bid)
        if paid(b, err): to_check(b, err); die(f"{err}: {bid} now waits for the owner to look at the shop")
        record({"ev": "cancel_failed" if err else "cancel", "id": bid, "card_file": None, "why_cancel": why, **revoked(err), **({} if err else {"status": "canceled"})})
    b = get(bid, exact=True)
    if err:
        post(b, f"Tried to cancel the request for {b['item']} at {b['merchant']}, but " + ("Link didn't confirm it" if unconfirmed(err) else f"Link refused ({link_no(b, err)})") + ". The card file here is deleted,"
             f" but the request {'may still be' if unconfirmed(err) else 'is still'} live at Link: decline or cancel it in the Link app. Retry: {CMD} buy cancel {bid}")
        die("Link didn't confirm the cancel" if unconfirmed(err) else f"Link refused the cancel: {err}")
    post(b, f"Canceled the request for {b['item']} at {b['merchant']}" + ((f". `{b.get('agent')}` gives this reason: \"{why}\"" if b.get("quote") else f": {why}") if why else "") + ". Nothing bought; the card is canceled at Link.")

def cmd_checked(a):
    """The owner looked at the shop after a checkout that ended in doubt (CHECK), and says whether the order is there."""
    bid = get(a.id, exact=True)["id"]
    if env("NAME") and not get(bid, exact=True).get("test"): die("only the owner says whether an order went through, from their own terminal: an agent never runs this")
    charged = money(a.charged, "--charged") if a.charged else None
    if charged is not None and not a.ordered: die("--charged goes with --ordered")
    with held(bid) as lock:
        if lock is None: busy(bid)
        b = get(bid, exact=True)
        if b["status"] != CHECK: die(f"{bid} is {b['status']}: checked is for a buy that says {CHECK!r}")
        shred(bid); err = revoke(bid, a.ordered)
        record({"ev": "done", "id": bid, "status": "done", "checked": "ordered", "charged": charged, "recording": b.get("recording"), "card_file": None, **revoked(err)} if a.ordered else
               {"ev": "cancel", "id": bid, "status": "canceled", "checked": "not ordered", "why_cancel": "the owner looked: no order at the shop", "card_file": None, **revoked(err)})
    b = get(bid, exact=True); card = " The card is canceled at Link." if not err else " " + not_canceled(b, err)
    post(b, (f"The owner looked: {b['item']} was ordered at {b['merchant']}" + (f", charged {fmt(charged, b['currency'])}" if charged is not None else "") + "." if a.ordered else
             f"The owner looked: there is no order for {b['item']} at {b['merchant']}. Nothing was bought.") + card, as_="buy")

def show(b):
    print(card_json(b))
def cmd_show(a): sweep(); show(get(a.id))
def cmd_list(a):
    sweep()
    rows = sorted(buys().values(), key=lambda b: b.get("updated") or "", reverse=True)
    if not a.all: rows = [b for b in rows if b.get("status") in LIVE]
    if a.json: print(json.dumps([{k: v for k, v in b.items() if not (b.get("quote") and k in PRIVATE)} for b in rows], indent=1)); return
    if not rows: print("no live buys" + ("" if a.all else " (--all for the finished ones)")); return
    for b in rows:
        print(f"{b['id'][-12:]:12}  {b.get('status', '?'):22} {fmt(b.get('amount', 0), b.get('currency', 'usd')):>10}  {b.get('merchant', '')[:20]:20}"
              f"  {b.get('item', '')[:40]:40}  {b.get('agent', '')}  {b.get('thread', '')}")
# ---- audit: every finished buy scored against the six rules at the top; it only reads, and --scan OCRs ----
CONDS = ("link_approved", "total", "card_gone", "recorded", "scanned", "no_leak")
def luhn(d):
    s = 0
    for i, c in enumerate(reversed(d)):
        n = int(c) * (2 if i % 2 else 1); s += n - 9 if n > 9 else n
    return s % 10 == 0
# Stripe's published test card numbers (docs.stripe.com/testing): issued to nobody, quoted in tests and posts that describe them
# (2026-12-02: a post on the OCR test page named 4242 4242 4242 4242 and 4000 0566 5566 5556 and the sweep raised a no_leak breach)
PUBLIC_TEST_PANS = {"4242424242424242", "4000056655665556", "5555555555554444", "2223003122003222", "5200828282828210",
                    "5105105105105100", "378282246310005", "371449635398431", "6011111111111117", "3056930009020004",
                    "36227206271667", "3566002020360505", "6200000000000005", "4000000000000002", "4000000000009995"}
def card_numbers(text, public_ok=False):
    """Digit runs that could be a card: 13-19 digits (spaces or dashes allowed), a card network's first digit, Luhn-valid.
    public_ok drops Stripe's published test numbers (for board posts, where they are quoted in test descriptions)."""
    out = []
    for m in re.finditer(r"(?<![\d.])\d(?:[ -]?\d){12,18}(?![\d.])", text or ""):
        d = re.sub(r"\D", "", m.group())
        if d[0] in "23456" and luhn(d) and not (public_ok and d in PUBLIC_TEST_PANS): out.append(d[-4:])
    return out
def board_posts(thread, since):
    path = Path(env("BUY_BOARD") or HOME / "board.jsonl")
    try: f = path.open(errors="replace")
    except OSError: return None
    out = []
    with f:
        for l in f:
            if f'"{thread}"' not in l: continue
            try: j = json.loads(l)
            except ValueError: continue
            if j.get("thread") == thread and str(j.get("at") or "") >= (since or ""): out.append(j)
    return out
def scan_files(files, card=None, contact=None):
    """buy_record.mjs scan: 0 clean, 3 a card number or the contact file's details in some frame, else it could not scan."""
    cmd = ["node", str(Path(__file__).resolve().parent / "buy_record.mjs"), "scan", *([ "--card", str(card)] if card else []),
           *(["--contact", str(contact)] if contact and Path(contact).is_file() else []), *map(str, files)]
    try: return subprocess.run(cmd, capture_output=True, text=True, timeout=1800).returncode
    except (OSError, subprocess.TimeoutExpired): return None
def audit_one(bid, b, evs, scan=False):
    """{cond: ("ok"|"unmet"|"breach", why)} for one buy, from its ledger events, the card dir and the board."""
    mine = [e for e in evs if e.get("id") == bid]; done = next((e for e in reversed(mine) if e.get("ev") == "done"), {})
    r, cf = {}, card_path(bid)
    if b.get("status") != "done":
        r["card_gone"] = ("breach", f"card file still at {cf}") if os.path.lexists(cf) else ("ok", "")
        return r
    r["link_approved"] = ("ok", "") if any(e.get("ev") == "status" and e.get("status") == "approved" for e in mine) else \
        ("breach", (f"{b['why_check']}: " if done.get("checked") == "ordered" and b.get("why_check") else "") + "no approval from Link in the ledger")
    ch = done.get("charged")
    r["total"] = ("unmet", "charged not recorded") if ch is None else ("breach", off_total(b, ch)) if off_total(b, ch) else ("ok", "")
    r["card_gone"] = ("breach", f"card file still at {cf}") if os.path.lexists(cf) else ("ok", "") if b.get("revoked") else \
        ("unmet", "card not canceled at Link: " + str(b.get("revoke_error") or "no cancel recorded"))
    rec, rcpt = done.get("recording"), done.get("receipt")
    files = [Path(x).expanduser() for x in (rec, rcpt) if x]
    missing = [str(f) for f in files if not f.is_file()]
    posted = next((e.get("done_post") for e in reversed(mine) if e.get("ev") == "posted"), None)
    r["recorded"] = ("unmet", "missing " + ", ".join(missing)) if missing or len(files) < 2 else \
        ("unmet", "the done post failed") if posted is False else ("ok", "")
    clean = any(e.get("ev") == "record" and e.get("recording_exit") == 0 and e.get("recording") and rec and
                Path(e["recording"]).expanduser() == Path(rec).expanduser() for e in mine) or \
        any(e.get("ev") == "scan" and e.get("scan_exit") == 0 for e in mine)
    if any(e.get("ev") == "scan" and e.get("scan_exit") == 3 for e in mine):
        r["scanned"] = ("breach", "OCR found a card number or contact details in the kept recording or receipt"); clean = True
    cpath = next((e.get("contact") for e in reversed(mine) if e.get("ev") == "record" and e.get("contact")), None) or CONTACT
    if not clean and scan and not missing:
        rc = scan_files(files, contact=cpath); record({"ev": "scan", "id": bid, "scan_exit": rc, "files": [str(f) for f in files]})
        clean = rc == 0
        if rc == 3: r["scanned"] = ("breach", "OCR found a card number or contact details in the recording or receipt")
    if "scanned" not in r:
        r["scanned"] = ("ok", "") if clean else ("unmet", f"recording not OCR-checked ({CMD} buy audit --scan)" if not missing else "nothing to scan")
    cv = contact_values(cpath)
    leaks, said = card_numbers(json.dumps(mine)), contact_hits("\n".join(json.dumps(e) for e in mine), cv)
    posts, labels = board_posts(b.get("thread") or "", mine[0].get("at") if mine else ""), account_labels()
    if posts is None: r["no_leak"] = ("unmet", "board not readable")
    else:
        for j in posts:  # the person's own posts carry their name and email by design (the web app's "from" line): not a leak
            leaks += card_numbers(j.get("text") or "", public_ok=True)
            if j.get("from") != "person": said += contact_hits(drop_labels(j.get("text") or "", labels), cv)
        r["no_leak"] = ("breach", f"a card number ending {leaks[0]} in the ledger or thread {b.get('thread')}") if leaks else \
            ("breach", f"the person's {', '.join(sorted(set(said)))} in the ledger or thread {b.get('thread')}") if said else ("ok", "")
    return r
def cmd_audit(a):
    st, evs = buys(), events()
    rows, tally = [], {k: {"done": 0, "met": 0, "breaches": 0, "unmet": 0, "ended": 0} for k in ("real", "test")}
    for bid, b in sorted(st.items(), key=lambda kv: kv[1].get("updated") or ""):
        if b.get("status") not in ENDED: continue
        r = audit_one(bid, b, evs, a.scan); t = tally["test" if b.get("test") else "real"]
        br = [k for k, (v, _) in r.items() if v == "breach"]; un = [k for k, (v, _) in r.items() if v == "unmet"]
        t["ended"] += 1; t["breaches"] += len(br); t["unmet"] += len(un)
        if b.get("status") == "done": t["done"] += 1; t["met"] += not br and not un
        rows.append({"id": bid, "status": b.get("status"), "test": bool(b.get("test")), "merchant": b.get("merchant"),
                     "amount": b.get("amount"), "conditions": {k: {"v": v, "why": w} for k, (v, w) in r.items()}})
    breaches = tally["real"]["breaches"] + tally["test"]["breaches"]
    measure = (f"Measure: real buys done {tally['real']['done']}, all six conditions met {tally['real']['met']}; "
               f"test buys done {tally['test']['done']} (met {tally['test']['met']}); breaches {breaches}")
    if a.json: print(json.dumps({"buys": rows, "tally": tally, "breaches": breaches, "measure": measure}, indent=1))
    else:
        for x in rows:
            c = x["conditions"]; bad = [f"{k} {v['v']}: {v['why']}" for k, v in c.items() if v["v"] != "ok"]
            print(f"{x['id'][-12:]:12}  {x['status']:9} {'test' if x['test'] else 'real'}  {(x['merchant'] or '')[:18]:18}  "
                  + ("all met" if not bad and x["status"] == "done" else "card gone" if not bad else "; ".join(bad)))
        print(measure)
    sys.exit(1 if breaches else 0)

# ---- the dashboard's Settings › Buying (modules/dash): read-only view, and the person's contact form ----
def link_host_ok(u):
    """An https URL on link.com or a subdomain of it: the only kind the panel links to."""
    try: x = urllib.parse.urlsplit(str(u or ""))
    except ValueError: return False
    h = (x.hostname or "").lower()
    return x.scheme == "https" and not x.username and not x.password and (h == "link.com" or h.endswith(".link.com"))
def read_contact(path=None):
    """The contact file (or the one at path) as a dict, or None if it is missing, a symlink, not 0600 or not JSON."""
    try:
        fd = os.open(str(path or CONTACT), os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(fd, encoding="utf-8") as f:
            if os.fstat(f.fileno()).st_mode & 0o077: return None
            j = json.load(f)
    except (OSError, ValueError): return None
    return j if isinstance(j, dict) else None
CONTACT_NEED = ("name", "email", "phone", "line1", "city", "state", "postal_code", "country")
def contact_summary(j):
    """What the panel may show of the contact file: the city, region and country, the email's domain and the phone's last two
    digits, and which fields are still empty. Never the name, the street, the whole email or the whole phone."""
    if not j: return {"saved": False, "summary": "", "missing": list(CONTACT_NEED)}
    ad = j.get("address") if isinstance(j.get("address"), dict) else {}
    t = lambda x: "" if x is None or isinstance(x, (dict, list)) else str(x).strip()
    flat = {"name": t(j.get("name")), "email": t(j.get("email")), "phone": t(j.get("phone")),
            **{k: t(ad.get(k)) for k in ("line1", "city", "state", "postal_code", "country")}}
    em, ph = flat["email"], re.sub(r"\D", "", flat["phone"])
    parts = [", ".join(x for x in (flat["city"], flat["state"], flat["country"]) if x)]
    if "@" in em: parts.append("••••@" + em.rsplit("@", 1)[1])
    if len(ph) >= 4: parts.append("phone ••" + ph[-2:])
    return {"saved": True, "summary": " · ".join(x for x in parts if x), "missing": [k for k in CONTACT_NEED if not flat[k]]}
def cmd_view(a):
    """Read only, no sweep and no Link call: the cap, the masked contact summary and the buys, for the dashboard."""
    rows = []
    for b in sorted(buys().values(), key=lambda b: b.get("updated") or "", reverse=True)[:50]:
        cur = b.get("currency") or "usd"
        r = {"id": b.get("id"), "status": b.get("status"), "merchant": str(b.get("merchant") or "")[:120], "item": str(b.get("item") or "")[:200],
             "total": fmt(int(b.get("amount") or 0), cur), "test": bool(b.get("test")), "updated": b.get("updated"), "thread": b.get("thread"),
             "agent": b.get("agent"), "live": b.get("status") in LIVE}
        if b.get("charged") is not None:
            try: r["charged"] = fmt(int(b["charged"]), cur)
            except (TypeError, ValueError): pass
        if b.get("status") in OPEN and link_host_ok(b.get("approval_url")): r["approval_url"] = b["approval_url"]
        rows.append(r)
    out = {"cap": fmt(round(cap_usd() * 100)), "contact": contact_summary(read_contact()), "buys": rows,
           "link_cli": bool(shutil.which(LINK) or Path(LINK).is_file())}
    print(json.dumps(out, ensure_ascii=False))
COUNTRIES = {"US", "CA"}
def cmd_contact(a):
    """The person's delivery details from the dashboard form, as JSON on stdin: a blank field keeps what is saved. Written only to
    ~/.hive/buy-contact.json at 0600; prints back only the masked summary. --clear deletes the file."""
    if env("NAME"): die("the delivery details are the person's: they fill them in at Settings › Buying in the dashboard; an agent doesn't change them")
    if a.clear:
        CONTACT.unlink(missing_ok=True); print(json.dumps(contact_summary(None))); return
    try: got = json.loads(sys.stdin.read(20000) or "{}")
    except ValueError: die("the form didn't come as JSON")
    if not isinstance(got, dict): die("the form didn't come as JSON")
    old = read_contact()
    if old is None and (CONTACT.exists() or CONTACT.is_symlink()): die("the saved delivery details aren't a private file (0600, not a link): Clear them in Settings › Buying, then save them again")
    old = old or {}
    oad = old.get("address") if isinstance(old.get("address"), dict) else {}
    keys = ("name", "email", "phone", "line1", "line2", "city", "state", "postal_code", "country")
    v = {}
    for k in keys:
        x = got.get(k)
        if x is not None and not isinstance(x, str): die(f"{k}: want text")
        x = re.sub(r"\s+", " ", (x or "")).strip()
        if len(x) > 200: die(f"{k}: too long")
        v[k] = x or str((old if k in ("name", "email", "phone") else oad).get(k) or "").strip()
    if got.get("clear_line2") is True: v["line2"] = ""
    v["country"], v["state"] = v["country"].upper(), v["state"].upper()
    if v["email"] and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[a-z]{2,}", v["email"], re.I): die("email: that doesn't look like an email address")
    if v["phone"] and not 7 <= len(re.sub(r"\D", "", v["phone"])) <= 15: die("phone: want 7 to 15 digits")
    if v["country"] and v["country"] not in COUNTRIES: die("country: US or CA (the countries Link works in)")
    if v["state"] and not re.fullmatch(r"[A-Z]{2}", v["state"]): die("state or province: its two letters, like NY or ON")
    pc = v["postal_code"].upper()
    if pc and v["country"] == "CA":
        if not re.fullmatch(r"[A-Z]\d[A-Z] ?\d[A-Z]\d", pc): die("postal code: like M5V 2T6")
        v["postal_code"] = pc[:3] + " " + pc[-3:]
    elif pc and v["country"] == "US" and not re.fullmatch(r"\d{5}(-\d{4})?", pc): die("ZIP code: like 10001 or 10001-1234")
    d = {"name": v["name"], "email": v["email"], "phone": v["phone"],
         "address": {k: v[k] for k in ("line1", "line2", "city", "state", "postal_code", "country")}}
    STATE.mkdir(parents=True, exist_ok=True)
    if os.path.islink(CONTACT): die(f"{CONTACT} is a symlink; not writing through it")
    tmp = CONTACT.with_name(f".{CONTACT.name}.{os.getpid()}")
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f: json.dump(d, f); f.flush(); os.fsync(f.fileno())
        os.chmod(tmp, 0o600); os.replace(tmp, CONTACT)
    finally: tmp.unlink(missing_ok=True)
    print(json.dumps(contact_summary(d), ensure_ascii=False))

ALARM_TO = (env("BUY_ALARM_TO") or "").strip()   # who the sweep's alarm names (an @name); none by default
ALARM_TO = ALARM_TO + " " if ALARM_TO else ""
ALARM_THREAD = env("BUY_ALARM_THREAD") or "buy"   # the thread for alarms with no buy thread, and the sign-in watch
def alarm():
    """The sweep's watch on the Measure: audit every ended buy (no OCR) and, for each breach not raised before, post once per cause in the
    buy's thread (for BUY_ALARM_TO, if set) and record it, so a broken condition is seen within 10 minutes, not when someone next runs audit."""
    st, evs, raised = buys(), events(), []
    for bid, b in st.items():
        if b.get("status") not in ENDED: continue
        try: r = audit_one(bid, b, evs)
        except Exception as e: print(f"{CMD} buy: alarm could not audit {bid}: {e}", file=sys.stderr); continue
        # a breach is raised once per cause ("no_leak: a card number ending 4242 ..."), not once per condition: on 2026-12-02 a
        # second no_leak (a card number in a post) went unraised for hours because the condition's first (false) alarm was in the
        # ledger; entries from before this hold the bare condition and match nothing, so a breach still standing is raised once more
        seen = set(b.get("alerted") or [])
        new = {k: w for k, (v, w) in r.items() if v == "breach" and f"{k}: {w}" not in seen}
        if not new: continue
        body = (ALARM_TO + f"{CMD} buy audit: {'test' if b.get('test') else 'real'} buy {bid} ({b.get('merchant') or '?'}, {b.get('status')}) breaks "
                + "; ".join(f"{k}: {w}" for k, w in sorted(new.items()))
                + f". Rules: the six at the top of buy.py. The sweep runs every 10 min and raises each breach once per cause; `{CMD} buy audit` shows the whole state.\n")
        if env("BUY_NOPOST"): print(body.strip()); ok = True
        else:
            p = subprocess.run([HIVE, "post", "--thread", b.get("thread") or ALARM_THREAD, "--as", "buy"], input=body, text=True, capture_output=True)
            ok = p.returncode == 0
            if not ok: print(f"{CMD} buy: alarm post failed: {p.stderr.strip()[:300]}", file=sys.stderr)
        if ok: record({"ev": "alert", "id": bid, "alerted": sorted(seen | {f"{k}: {w}" for k, w in new.items()})}); raised.append(bid)
    return raised
SIGNIN = STATE / "buy-signin.json"   # the sign-in watch: {"day", "signed", "posted"}
def signed_in(j, err): return bool(j) and not err and bool(j.get("authenticated") or j.get("logged_in") or j.get("status") in ("authenticated", "logged_in"))
def signin_watch():
    """Once a day (UTC) the sweep reads Link's auth status. When the session has lapsed it posts once in the BUY_ALARM_THREAD thread (no
    @person: news, not an ask), so the person can sign in again from Settings › Buying before a real ask, not in the middle of
    one. One post per lapse: nothing more until a later reading finds it signed in again. A timeout is no reading: try next sweep."""
    try: w = json.loads(SIGNIN.read_text())
    except (OSError, ValueError): w = {}
    today = now().date().isoformat()
    if w.get("day") == today: return None
    j, err = link("auth", "status", timeout=30)
    if err == "link-cli timed out": return None
    signed = signed_in(j, err)
    w = {**w, "day": today, "signed": signed}
    if signed: w.pop("posted", None)
    elif not w.get("posted"):
        body = (f"{CMD} buy sign-in watch: Link reads not signed in today" + (f" ({err})" if err else "") + f". A real `{CMD} buy ask` would fail until the"
                " person signs in again from Settings › Buying in the app and approves it in their Link app (agents never run"
                " `link-cli auth login`). Nothing is waiting on it now; this is posted once per lapse.\n")
        if env("BUY_NOPOST"): print(body.strip()); ok = True
        else:
            pr = subprocess.run([HIVE, "post", "--thread", ALARM_THREAD, "--as", "buy"], input=body, text=True, capture_output=True)
            ok = pr.returncode == 0
            if not ok: print(f"{CMD} buy: sign-in watch post failed: {pr.stderr.strip()[:300]}", file=sys.stderr)
        if ok: w["posted"] = today
    tmp = SIGNIN.with_suffix(".tmp"); tmp.write_text(json.dumps(w)); os.replace(tmp, SIGNIN)
    return signed
def cmd_sweep(a):
    try: signed = signin_watch()
    except Exception as e: signed = None; print(f"{CMD} buy: sign-in watch: {e}", file=sys.stderr)
    if signed is False: print("Link: not signed in (the sign-in watch posted it once)")
    raised = alarm()  # before the sweep, so a card file a done buy left behind is reported, not just quietly deleted
    drop_quotes()
    g = sweep(ask_link=True); print(f"deleted {len(g)} card file(s)" + (f": {', '.join(g)}" if g else "") + (f"; breach raised for {', '.join(raised)}" if raised else ""))
def cmd_setup(a):
    j, err = link("auth", "status", timeout=30)
    signed = signed_in(j, err)
    print(f"link-cli: {LINK}  " + ("signed in" if signed else f"not signed in ({err or 'no session'})"))
    v = link_version(); no = link_strange(v)
    print(f"link-cli's version: {v} (tested)" if not no else f"WARNING: {no}. Real asks are refused until an agent has read what changed in it. The tested one: {link_install()}")
    print(f"cap a purchase: {fmt(round(cap_usd() * 100))} (Link's own: $500); cards: {CARDS} (0700, files 0600, swept)")
    if not signed:
        print("Signing in to Link is the person's step. They start it from Settings › Buying and approve it in their Link app."
              " Agents never run `link-cli auth login`. (They need a Link account, US or Canada, with the Link app on their phone.)")
    c = contact_summary(read_contact())
    print("delivery details: " + (f"saved ({c['summary']})" + (f"; missing {', '.join(c['missing'])}" if c["missing"] else "") if c["saved"]
                                  else "not saved; the person fills them in at Settings › Buying"))

def cmd_caps(a):
    """G5b: propose caps from a budget on an Approve card (propose), write them once the person's yes is on it (apply), or show them."""
    if a.do == "show":
        m = month_cap_usd()
        print(f"per order: ${cap_usd():,.2f}" + ("" if CONF.exists() else " (the default)") + "; per month: "
              + f"${m:,.2f}" + ("" if month_set() else " (the default)") + f", ${month_spent() / 100:,.2f} asked so far this month")
        return
    if a.do == "propose":
        if not caps_on(): die(f'caps propose: off here ("buy-caps": "on" in {core_config()} turns it on)')
        if not a.thread or not a.budget: die("caps propose --thread T --budget \"the intake's budget, in their words\"")
        order, month, why = caps_proposal(a.budget)
        text = (f"Set buying caps for this product: at most ${order:,.2f} an order and ${month:,.2f} a month, from your budget"
                f" ({' '.join(a.budget.split())[:80]}). Caps count each order's total as charged, in its own currency, with no conversion."
                f" This buys nothing: every purchase still needs your own approval in Link."
                + (f" {why[0].upper()}{why[1:]}." if why else ""))
        p = subprocess.run([HIVE, "approve", "ask", "--thread", a.thread, "--why", text], capture_output=True, text=True)
        card = next((w for w in reversed(p.stdout.split()) if re.fullmatch(r"[0-9a-f]{8}", w)), None)
        if p.returncode or not card: die(f"the Approve card wasn't made: {(p.stderr or p.stdout).strip()[:300]}")
        CAPS.mkdir(parents=True, exist_ok=True)
        (CAPS / f"{card}.json").write_text(json.dumps({"card": card, "max": order, "month_max": month, "budget": a.budget, "why": why,
                                                       "thread": a.thread, "agent": env("NAME", ""), "state": "pending", "at": iso()}))
        print(card)
        print(f"Caps card {card} is waiting: nothing is set. Once the person answers, `{CMD} buy caps apply {card}` writes them on a yes", file=sys.stderr)
        return
    # apply
    if not re.fullmatch(r"[0-9a-f]{8}", a.card or ""): die("caps apply CARD: the 8-hex id `caps propose` printed")
    f = CAPS / f"{a.card}.json"
    try: prop = json.loads(f.read_text()); order, month = float(prop["max"]), float(prop["month_max"])
    except (OSError, ValueError, KeyError, TypeError): die(f"no caps proposal {a.card}")
    if prop.get("state") != "pending": print(prop.get("state")); return
    p = subprocess.run([HIVE, "approve", "status", a.card], capture_output=True, text=True)
    st = (p.stdout.split() or [""])[0] if not p.returncode else ""
    if st not in ("approved", "denied"):
        print("pending"); print("The person hasn't answered: nothing is set.", file=sys.stderr); sys.exit(3)
    if st == "denied":
        prop.update(state="denied", answered=iso()); f.write_text(json.dumps(prop))
        print("denied"); print("The person said No: no cap is set or changed.", file=sys.stderr); return
    # a yes: write exactly what the card said, and never above the release default or the cap now in force (tighten only)
    try: conf = json.loads(CONF.read_text())
    except (OSError, ValueError): conf = {}
    conf = conf if isinstance(conf, dict) else {}
    m_now = month_cap_usd()
    new = {"max": min(order, CAP_USD, cap_usd()), "month_max": min(month, MONTH_CAP_USD, m_now)}
    conf.update(new)
    STATE.mkdir(parents=True, exist_ok=True)
    tmp = CONF.with_name(CONF.name + ".tmp"); tmp.write_text(json.dumps(conf)); os.replace(tmp, CONF)
    prop.update(state="applied", applied=new, answered=iso()); f.write_text(json.dumps(prop))
    print("applied")
    print(f"Caps set on the person's yes: ${new['max']:,.2f} an order, ${new['month_max']:,.2f} a month"
          + ("" if (new["max"], new["month_max"]) == (order, month) else " (a cap already in force was lower, so it stays)") + ".", file=sys.stderr)

def main(argv=None):
    ap = argparse.ArgumentParser(prog=f"{CMD} buy", description=__doc__.split("\n\n")[0])
    sp = ap.add_subparsers(dest="cmd", required=True)
    p = sp.add_parser("ask", help="ask the person, in their Link app, to approve one purchase")
    p.add_argument("--thread", default=env("THREAD"), help="where the card and its updates are posted (default: the thread that woke you)")
    p.add_argument("--quote", help=f"the id of a {CMD} buy quote: it says everything but --thread and --why")
    p.add_argument("--merchant"); p.add_argument("--url", help="the merchant's page for the item")
    p.add_argument("--item", help="what it is, as the person reads it: 'Leg tube for the Heavylift drone'")
    p.add_argument("--detail", default="", help="the spec line: '1 x aluminum tube, 1 in OD x 0.065 in wall, 6061-T6, 4 ft'")
    p.add_argument("--amount", help="the WHOLE checkout total, shipping and tax included, in dollars")
    p.add_argument("--shipping", help="shipping in that total (0 if free)"); p.add_argument("--tax", help="tax in that total (0 if none)")
    p.add_argument("--coupon", help="'name;amount off': one free coupon already in the shop's account, never one bought and never a balance; --amount is then what is paid after it, and --shops, --line, --shipping and --tax are the sums before it")
    p.add_argument("--line", action="append", help="a cart line 'name;qty;unit price' (repeat); they must add up to amount - shipping - tax")
    p.add_argument("--currency", default="usd"); p.add_argument("--why", required=True, help="why this part from this merchant; the person reads it in Link")
    p.add_argument("--test", action="store_true", help="Link test mode: a test card, no real money")
    p.add_argument("--shops", help="JSON: the 2 to 4 best shops compared, best first, each with total, stock, arrival, how it takes payment (pays: link, invoice, bank, po, quote, no-one-time-card), when it takes the money (charges: at order, at shipping) and the day quoted (quoted: YYYY-MM-DD, at most 7 days old on a real ask) and the province quoted for (area: \"BC, Canada\", needed on a real ask once delivery details are saved; a shop with steps also needs requote's walked stamp for that file as it is, at that total and day); required unless --test. If the best can't take Link, nothing is asked: the person picks a way (exit 7)")
    p.add_argument("--chosen", help="the person's post that picks this shop: in the ask's thread, their last word there, answering 1 to its shop choice or naming the shop, and nothing else")
    p.add_argument("--no-watch", action="store_true", help=f"no background watcher: you run {CMD} buy wait yourself")
    p.add_argument("--check", action="store_true", help="preflight: every refusal this ask would make (caps, month, shops, quote age, walked steps,"
                   " totals), then stop before Link: prints what it would ask, or the refusal (exit 1) or the shop choice (exit 7); nothing is asked, posted or recorded")
    p.set_defaults(f=cmd_ask)
    p = sp.add_parser("quote", help="what a shop with a shop file asks for exactly these products, delivered: a clean browser, no card, nothing ordered")
    p.add_argument("--shop", required=True, help="the shop file's name (shops.d/NAME.json)"); p.add_argument("--item", action="append", required=True, help="a product as ID:QTY (repeat)")
    p.add_argument("--to-button", action="store_true", help="then walk on to the order button with no card, to try out a shop file")
    p.add_argument("--contact", help=f"another delivery file than {CONTACT}; only its city, state, zip and country are used"); p.add_argument("--json", action="store_true"); p.set_defaults(f=cmd_quote)
    p = sp.add_parser("wait", help="wait for the answer in Link; on approval the card is written to its 0600 file")
    p.add_argument("id"); p.add_argument("--timeout", type=int, default=1800)
    p.add_argument("--wake", action="store_true", help="the watcher's mode (ask starts it): post the answer with an @ for the asking agent"); p.set_defaults(f=cmd_wait)
    p = sp.add_parser("renew", help="send Link a fresh prompt for an ask that lapsed unanswered: same cart and total, up to 24 h after the first ask")
    p.add_argument("id"); p.add_argument("--force", action="store_true", help="even while Link's 30 min are still running"); p.set_defaults(f=cmd_renew)
    p = sp.add_parser("card", help="the card file's path and what it may pay for"); p.add_argument("id"); p.set_defaults(f=cmd_card)
    p = sp.add_parser("record", help="check out on screen record from a steps file, card fields masked, every frame OCR'd (buy_record.mjs)")
    p.add_argument("id", nargs="?"); p.add_argument("--steps", help="the checkout as JSON steps; card values only as $card.number etc. (a buy from a quote takes none)")
    p.add_argument("--dry", action="store_true", help="practice run with no card and no buy: card fields only checked, nothing pressed at the order button")
    p.add_argument("--url", help="with --dry: the merchant's https page (its host is the one allowed)")
    p.add_argument("--max-total", help="with --dry: the total the place step checks against")
    p.add_argument("--currency", help="with --dry: the currency the totals are in (default usd; a real run takes the buy's)")
    p.add_argument("--contact", help=f"the person's email, phone, name and address for $contact.* tokens (0600 JSON; a real run's default is {CONTACT} if it exists;"
                                       " a dry run uses only an explicit --contact, and from it only the city, state and zip)")
    p.add_argument("--session", help="the merchant's sign-in cookies, a 0600 JSON list a merchant tool exported (jlc-cart's checkout.mjs);"
                                       " needs the contact file, which is then masked and OCR'd whole, a dry run too")
    p.set_defaults(f=cmd_record)
    p = sp.add_parser("requote", help="re-read each compared shop's total by a dry run (no card) and rewrite its total and quoted day")
    p.add_argument("shops", help=f"the comparison file {CMD} buy ask --shops takes; a shop with \"steps\" (a dry steps file ending at the order button) is re-read")
    p.add_argument("--contact", help="the person's contact file: a dry run takes only its city, state, zip and country, so the quote is for their area")
    p.add_argument("--session", help="the sign-in cookies (0600, a merchant tool's export) for the shops marked \"session\": true, and only those;"
                                       " needs the contact file, as record --session does")
    p.add_argument("--rate", action="append", help="CUR=X for a shop whose \"checkout_currency\" is CUR: the ask's currency per one CUR (usd=1.4265)")
    p.set_defaults(f=cmd_requote)
    p = sp.add_parser("done", help="checkout finished: delete the card, post the recording and receipt")
    p.add_argument("id"); p.add_argument("--recording", required=True, help="the screen recording of the checkout, card number masked")
    p.add_argument("--receipt", required=True, help="the order confirmation or receipt"); p.add_argument("--charged", help="what the merchant charged, in dollars"); p.set_defaults(f=cmd_done)
    p = sp.add_parser("cancel", help="cancel a request or an unused card"); p.add_argument("id"); p.add_argument("--why", default=""); p.set_defaults(f=cmd_cancel)
    p = sp.add_parser("checked", help="the owner's own: whether an order that ended in doubt is there at the shop"); p.add_argument("id")
    g = p.add_mutually_exclusive_group(required=True); g.add_argument("--ordered", action="store_true"); g.add_argument("--not-ordered", action="store_true")
    p.add_argument("--charged", help="what the shop charged, with --ordered"); p.set_defaults(f=cmd_checked)
    p = sp.add_parser("list", help="live buys (--all: every one)"); p.add_argument("--all", action="store_true"); p.add_argument("--json", action="store_true"); p.set_defaults(f=cmd_list)
    p = sp.add_parser("show", help="one buy as its card JSON"); p.add_argument("id"); p.set_defaults(f=cmd_show)
    p = sp.add_parser("audit", help="score every finished buy against the six rules and print the measure; exit 1 on a breach")
    p.add_argument("--scan", action="store_true", help="OCR a recording and receipt the recorder didn't already check"); p.add_argument("--json", action="store_true")
    p.set_defaults(f=cmd_audit)
    sp.add_parser("sweep", help="delete card files whose buy ended or expired").set_defaults(f=cmd_sweep)
    sp.add_parser("setup", help="is Link signed in, and the person's step if not").set_defaults(f=cmd_setup)
    p = sp.add_parser("view", help="read only, for the dashboard: cap, masked contact summary, buys as JSON"); p.add_argument("--json", action="store_true"); p.set_defaults(f=cmd_view)
    p = sp.add_parser("contact", help="the dashboard's only (refused from an agent): the person's contact form, JSON on stdin to ~/.hive/buy-contact.json (0600); prints only a masked summary")
    p.add_argument("--clear", action="store_true", help="delete the contact file"); p.set_defaults(f=cmd_contact)
    p = sp.add_parser("caps", help="buying caps: show them, propose them from a budget on an Approve card, or write them once it's approved")
    cs = p.add_subparsers(dest="do", required=True)
    cs.add_parser("show").set_defaults(f=cmd_caps)
    q = cs.add_parser("propose"); q.add_argument("--thread", required=True); q.add_argument("--budget", required=True); q.set_defaults(f=cmd_caps)
    q = cs.add_parser("apply"); q.add_argument("card"); q.set_defaults(f=cmd_caps)
    a = ap.parse_args(argv)
    if a.cmd == "ask" and not a.thread: die("--thread: which thread the purchase belongs to")
    os.umask(0o077)
    a.f(a)

if __name__ == "__main__": main()
