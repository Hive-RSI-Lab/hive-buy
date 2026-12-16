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
                                    quoted: a real ask refuses a quote over 7 days old: re-quote with record --dry). If the
                                    best can't take a Link card, nothing is asked: the card offers the next Link shop, a quote by
                                    email, or the person paying it themselves, and exits 7; only the person's post (--chosen) lets
                                    the Link shop go ahead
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
  hive buy cancel ID [--why TEXT]
  hive buy list [--all] [--json] | show ID | setup | sweep
  hive buy view --json | contact [--clear] < FORM.json   for the dashboard's Settings › Buying (read only, and the person's form)
  hive buy audit [--scan] [--json]    every finished buy against the six rules, and the measure; exit 1 on a breach

Ledger: ~/.hive/buys.jsonl, one event per line; a buy's state is its events merged in order. HIVE_LINK_CLI, HIVE_BUY_HOME and HIVE_BIN
override the link-cli binary, the state dir and the hive command used to post (the tests use stubs; H2_ names work too).
The state dir is ~/.hive (~/.h2 on a hive that has only that)."""
import argparse, datetime as dt, hashlib, json, math, os, re, secrets, shutil, subprocess, sys, tempfile, time, urllib.parse
from pathlib import Path

HOME = Path.home()
def env(name, default=None):
    """HIVE_<name>, or the older H2_<name>, from the environment."""
    return os.environ.get("HIVE_" + name) or os.environ.get("H2_" + name) or default
CMD = env("CMD") or ("h2" if (HOME / "core" / "h2").exists() and not (HOME / "core" / "hive").exists() else "hive")   # the hive's own command
HIVE_DIR = HOME / ".hive" if (HOME / ".hive").exists() or not (HOME / ".h2").exists() else HOME / ".h2"   # its state dir
STATE = Path(env("BUY_HOME") or HIVE_DIR)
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
LIVE = OPEN | {"approved"}
ENDED = {"denied", "expired", "failed", "canceled", "succeeded", "done"}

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
def month_spent(skip=None):
    """Minor units asked for this calendar month (UTC, by first ask) by every buy still open or done, and by every buy Link ever approved:
    once a card is handed out it may have been charged, so a later cancel, sweep or expiry doesn't take it off the month."""
    ym = now().strftime("%Y-%m")
    approved = {e.get("id") for e in events() if e.get("ev") == "status" and e.get("status") == "approved"}
    return sum(int(b.get("amount") or 0) for bid, b in buys().items() if bid != skip
               and (bid in approved or b.get("status") not in {"denied", "expired", "failed", "canceled"})
               and str(b.get("first_asked") or b.get("updated") or "")[:7] == ym)
def month_check(amount, cur, skip=None):
    m = month_cap_usd()
    spent = month_spent(skip)
    if spent + amount > round(m * 100):
        die(f"{fmt(amount, cur)} would bring this month's buying to {fmt(spent + amount, cur)}, over the {"person's" if month_set() else "default"} monthly cap of {fmt(round(m * 100), cur)}:"
            " wait for next month or ask the person; only they raise it")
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
def kv(s):
    """A value for link-cli's key:value,key:value flags: it splits on commas with no escape, so a comma becomes a semicolon."""
    return re.sub(r"\s*,\s*", "; ", str(s)).replace("\n", " ").strip()

# ---- the ledger ----
def events():
    try: lines = LEDGER.read_text(errors="replace").splitlines()
    except OSError: return []
    out = []
    for l in lines:
        try: out.append(json.loads(l))
        except ValueError: pass
    return out
def record(ev):
    STATE.mkdir(parents=True, exist_ok=True)
    ev = {"at": iso(), **ev}
    assert not re.search(r"\b\d{13,19}\b", json.dumps(ev)), "a card number must never reach the ledger"
    with LEDGER.open("a") as f: f.write(json.dumps(ev) + "\n")
def buys():
    st = {}
    for e in events():
        if e.get("id"): st.setdefault(e["id"], {}).update({k: v for k, v in e.items() if k not in ("at", "ev")}, updated=e.get("at"))
    return st
def get(bid, exact=False):
    st = buys(); b = st.get(bid)
    if not b and not exact:
        hits = [k for k in st if k.endswith(bid) or k.startswith(bid)]
        if len(hits) == 1: b = st[hits[0]]
    return b or die(f"no buy {bid!r} ({CMD} buy list --all" + (": done, cancel and card want the whole id)" if exact else ")"))

# ---- link-cli ----
def link(*args, timeout=120):
    if tuple(args[:2]) not in ALLOWED: raise SystemExit(f"{CMD} buy: refusing link-cli {' '.join(args[:2])}: only {sorted(ALLOWED)} (rules 1 and 3)")
    bad = [a for a in args if forbidden(str(a))]
    if bad: raise SystemExit(f"{CMD} buy: refusing to pass {bad} to link-cli (rules 1 and 3)")
    argv = [LINK, *args, "--format", "json"]
    try: p = subprocess.run(argv, capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError: die(f"link-cli not found at {LINK}: npm i -g --prefix ~/.local @stripe/link-cli")
    except subprocess.TimeoutExpired: return None, "link-cli timed out"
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
def scrub(s): return re.sub(r"\b(\d[ -]?){13,19}\b", "[card]", s or "")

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
def card_path(bid): return CARDS / f"{re.sub(r'[^A-Za-z0-9_-]', '_', bid)}.json"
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
def revoke(bid):
    """Cancel the spend request at Link, which revokes its card: done, cancel and sweep all call this, so a card can't be fetched again."""
    j, err = link("spend-request", "cancel", bid)
    return err
def sweep():
    """Card files go once their buy has ended, once Link's expiry has passed, or once they are older than CARD_MAX_AGE."""
    if not CARDS.exists(): return []
    gone, st, t = [], buys(), time.time()
    for p in CARDS.glob("*.json"):
        b = next((v for k, v in st.items() if card_path(k) == p), None)
        exp = parse_t((b or {}).get("expires_at"))
        if (b is None or b.get("status") in ENDED or (exp and exp < now()) or t - p.lstat().st_mtime > CARD_MAX_AGE):
            bid = (b or {}).get("id") or p.stem
            shred(bid) if b else p.unlink(missing_ok=True); gone.append(bid)
            if b and not b.get("revoked"):
                err = revoke(bid)
                record({"ev": "sweep", "id": bid, "card_file": None, **({"revoked": True} if not err else {"revoke_error": err}),
                        **({"status": "expired"} if b.get("status") not in ENDED else {})})
    return gone
def parse_t(s):
    try: t = dt.datetime.fromisoformat(str(s).replace("Z", "+00:00")) if s else None
    except ValueError: return None
    return t.replace(tzinfo=dt.timezone.utc) if t and t.tzinfo is None else t

# ---- the post: a sentence and the ```buy card the dash draws ----
def card_json(b):
    keys = ("id", "status", "merchant", "url", "item", "detail", "amount", "currency", "shipping", "tax", "lines", "last4", "expires_at",
            "approve_by", "approval_url", "agent", "thread", "test", "receipt", "recording", "charged", "why_cancel", "renew_until", "renews", "renewed_by", "shops", "shops_why", "chosen")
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
        p = subprocess.run(cmd, input=body, text=True, capture_output=True)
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
    """The comparison file: {"why": "...", "shops": [{"name", "url", "total", "shipping", "stock", "arrives", "pays", "quoted", "note"}, ...]},
    best first. Totals are whole checkout totals in the ask's currency; on a real ask each shop's "quoted" day is at most QUOTE_DAYS old."""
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
        if not re.fullmatch(r"https://[^\s,/]+\.[^\s,]+", url): die(f"--shops: {name}'s url must be its https:// page")
        pays = str(x.get("pays") or "").strip().lower()
        if pays not in PAYS: die(f"--shops: {name}'s \"pays\" must be one of {', '.join(PAYS)}")
        c = str(x.get("currency") or cur).lower()
        if c != cur: die(f"--shops: {name} is quoted in {c.upper()}: quote every shop in the ask's currency ({cur.upper()})")
        out.append({"name": name, "url": url, "total": money(x.get("total", ""), f"--shops {name} total"),
                    "shipping": money(x["shipping"], f"--shops {name} shipping") if x.get("shipping") not in (None, "") else None,
                    "stock": str(x.get("stock") or "").strip()[:80], "arrives": str(x.get("arrives") or "").strip()[:80],
                    "pays": pays, "quoted": quote_date(x, name, real), "note": str(x.get("note") or "").strip()[:200]})
    out[0]["best"] = True
    return out, why[:500]
def steps_sha(f):
    """What a walk is tied to: the steps file's bytes, hashed (16 hex), so an edit after the walk shows."""
    return hashlib.sha256(Path(f).read_bytes()).hexdigest()[:16]
def walk_check(path, name):
    """A real ask on a shop with a "steps" file: that file must have been walked by requote (its "walked" stamp), be unchanged since,
    and the shop's total and quoted day must be the ones the walk read. Else the Link card could be approved for a checkout the
    steps no longer reach, or for a total nobody read at the order button. A shop with no "steps" is quoted by hand and not checked here."""
    p = Path(path).expanduser()
    try: j = json.loads(p.read_text())
    except (OSError, ValueError) as e: die(f"--shops {path}: {e}")
    x = next((s for s in j.get("shops") or [] if isinstance(s, dict) and str(s.get("name") or "").strip()[:120].lower() == name.lower()), None)
    if not x or not x.get("steps"): return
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
def person_post(pid):
    """True if pid is a post by the person on the board: the only thing that lets a Link shop stand in for a best shop without Link."""
    if not re.fullmatch(r"[0-9a-f]{12}", pid or ""): return False
    try:
        with BOARD.open(errors="replace") as f:
            for l in f:
                if pid not in l: continue
                try: j = json.loads(l)
                except ValueError: continue
                if j.get("id") == pid: return j.get("from") == "person"
    except OSError: return False
    return False
def next_link(shops):
    return next((x for x in shops[1:] if x["pays"] == "link"), None)
def choose(a, spec, shops, why):
    """The best shop can't take a Link card: post the comparison and the three ways on, ask Link for nothing, exit 7."""
    best, cur, alt = shops[0], spec["currency"], next_link(shops)
    ways = [{"way": "link", "text": (f"Pay by Link at {alt['name']}, the next best: {fmt(alt['total'], cur)}"
                                     + (f", {fmt(alt['total'] - best['total'], cur)} more" if alt["total"] > best["total"] else "")
                                     + (f", arrives {alt['arrives']}" if alt["arrives"] else "") + ". You still approve it in Link.")
                                    if alt else "Pay by Link: none of the shops compared takes a Link card, so the agent looks for one first."},
            {"way": "quote", "text": f"Ask {best['name']} for a quote or invoice by email, through the outward mail (thread hive-mail-outbound). Nothing is paid."},
            {"way": "self", "text": f"Pay {best['name']} yourself: an order card on the Orders page with the cart and a button into the shop."}]
    c = {"status": "choose", "merchant": best["name"], "url": best["url"], "item": spec["item"], "detail": spec["detail"], "amount": best["total"],
         "currency": cur, "agent": spec["agent"], "thread": spec["thread"], "shops": shops, "shops_why": why, "ways": ways, "test": spec.get("test")}
    lead = (f"Before asking Link: the best shop for {spec['item']} is {best['name']}, {fmt(best['total'], cur)} all in, but it can't take a Link card"
            f" ({PAYS[best['pays']]}). So I haven't asked Link for anything. Reply 1, 2 or 3:\n" + "\n".join(f"{i}. {w['text']}" for i, w in enumerate(ways, 1)))
    if env("BUY_NOPOST"): print(lead); pid = None
    else:
        p = subprocess.run([HIVE, "post", "--thread", spec["thread"]], input=f"{lead}\n\n```buy\n{json.dumps(c, ensure_ascii=False, indent=1)}\n```\n",
                           text=True, capture_output=True)
        if p.returncode: die(f"posting the shop choice failed: {p.stderr.strip()[:300]}")
        pid = (re.search(r"\b[0-9a-f]{12}\b", p.stdout) or [None])[0]
    STATE.mkdir(parents=True, exist_ok=True)
    with (STATE / "buy-shops.jsonl").open("a") as f:
        f.write(json.dumps({"at": iso(), "ev": "choose", "post": pid, "agent": spec["agent"], "thread": spec["thread"], "item": spec["item"],
                            "best": best["name"], "pays": best["pays"], "next_link": alt and alt["name"]}) + "\n")
    print(f"choose  {best['name']} is the best shop but {PAYS[best['pays']]}: nothing asked in Link. The person picks a way"
          f" in thread {spec['thread']}" + (f" (post {pid})" if pid else "") + "; end your turn."
          + (f" If they pick Link: the same {CMD} buy ask for {alt['name']} with --chosen THEIR_POST_ID." if alt else ""))
    sys.exit(CHOOSE_EXIT)

# ---- commands ----
def cmd_ask(a):
    if not a.check: sweep()   # --check changes nothing: no sweep (it may revoke in Link), no post, no Link call
    cur = a.currency.lower()
    if cur not in CURRENCIES: die(f"currency {cur!r}: one of {', '.join(sorted(CURRENCIES))}")
    amount, ship, tax = money(a.amount, "--amount"), money(a.shipping, "--shipping"), money(a.tax, "--tax")
    if amount <= 0: die("--amount must be more than 0")
    if amount > min(LINK_MAX_MINOR, round(cap_usd() * 100)):
        die(f"{fmt(amount, cur)} is over the hive's cap of {fmt(round(cap_usd() * 100), cur)} a purchase (Link's is $500): split it or ask the person to raise max in {CONF}")
    month_check(amount, cur)
    if ship + tax >= amount: die("--shipping plus --tax leave nothing for the goods: --amount is the whole checkout total")
    if not re.fullmatch(r"https://[^\s,/]+\.[^\s,]+", a.url): die("--url must be the merchant's https:// page for the item (no commas or spaces)")
    if len(a.why.strip()) < 20: die("--why: a sentence the person reads in Link on why this part and this merchant")
    lines = []
    for raw in a.line or []:
        parts = [x.strip() for x in raw.split(";")]
        if len(parts) != 3 or not parts[0]: die(f"--line {raw!r}: want \"name;qty;unit price\"")
        try: q = int(parts[1])
        except ValueError: die(f"--line {raw!r}: qty must be a whole number")
        if q < 1: die(f"--line {raw!r}: qty must be at least 1")
        lines.append({"name": parts[0][:200], "quantity": q, "unit_amount": money(parts[2], f"--line {raw!r} price")})
    goods = amount - ship - tax
    if lines and sum(l["quantity"] * l["unit_amount"] for l in lines) != goods:
        have = sum(l["quantity"] * l["unit_amount"] for l in lines)
        die(f"the lines add up to {fmt(have, cur)} but --amount minus shipping and tax is {fmt(goods, cur)}: the request must be the exact checkout total")
    spec = {"merchant": a.merchant, "url": a.url, "item": a.item, "detail": a.detail, "amount": amount, "currency": cur, "shipping": ship, "tax": tax,
            "lines": lines or None, "why": a.why, "thread": a.thread, "test": bool(a.test) or None, "agent": env("NAME") or "agent"}
    if not a.shops and not a.test:
        die("--shops FILE: a real ask names the 2 or 3 best shops you compared (price, stock, shipping, arrival, how each takes payment),"
            f" best first, whether or not they take Link: see {CMD} help buy")
    if a.shops:
        shops, why = load_shops(a.shops, cur, real=not a.test)
        mine = next((x for x in shops if x["name"].lower() == a.merchant.strip().lower()), None)
        if not mine: die(f"--merchant {a.merchant!r} is not one of the shops in --shops: ask for a shop you compared")
        if mine["total"] != amount: die(f"--shops gives {mine['name']} {fmt(mine['total'], cur)} but --amount is {fmt(amount, cur)}: one quote, one total")
        if a.chosen and not person_post(a.chosen): die(f"--chosen {a.chosen}: not a post by the person on the board (only their pick lets another shop stand in)")
        if shops[0]["pays"] != "link" and not a.chosen:   # whichever shop --merchant names: the person picks
            if a.check:
                print(f"check: the best shop, {shops[0]['name']}, {PAYS[shops[0]['pays']]}: this ask would post the shop choice for the person"
                      " and ask Link for nothing (exit 7)"); sys.exit(CHOOSE_EXIT)
            choose(a, spec, shops, why)
        if mine["pays"] != "link": die(f"{mine['name']} {PAYS[mine['pays']]}, so a Link card can't pay it: take one of the other ways on")
        if not mine.get("best") and not a.chosen:
            die(f"the best shop in --shops is {shops[0]['name']}, which takes Link: ask for it, or put {mine['name']} first and say why it is best")
        if not a.test: walk_check(a.shops, mine["name"])   # its steps walked, unchanged, at this total and day
        spec.update(shops=shops, shops_why=why, chosen=a.chosen or None)
    if a.check:
        print(f"check: passes every refusal a{' test' if a.test else ' real'} ask makes; it would ask Link for {fmt(amount, cur)} at {a.merchant.strip()[:120]}"
              f" ({fmt(goods, cur)} goods, {fmt(ship, cur)} shipping, {fmt(tax, cur)} tax). Nothing was asked, posted or recorded.")
        return
    if a.no_watch: os.environ["HIVE_BUY_NOWATCH"] = "1"
    b = create(spec)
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
    return f"https://{base}/?" + urllib.parse.urlencode({"linkback": "1", "t": str(thread or "")[:40]})

def create(spec, renews=None, first=None):
    """One Link spend request for spec (the cart, its totals and why), posted as a card, with a watcher that wakes the agent on an answer."""
    cur, amount, ship, tax, agent = spec["currency"], spec["amount"], spec["shipping"], spec["tax"], spec["agent"]
    goods = amount - ship - tax
    lines = spec.get("lines") or [{"name": spec["item"][:200], "quantity": 1, "unit_amount": goods}]
    detail = spec.get("detail") or ""
    ctx = (f"Checkout total {fmt(amount, cur)} incl. shipping {fmt(ship, cur)} and tax {fmt(tax, cur)}, one time, at {spec['merchant'][:120]}."
           f" Asked by agent {agent[:40]} (thread {spec['thread'][:40]}); the card is used once for this cart only and deleted after."
           f" Item: {spec['item'].strip()[:300]}" + (f" ({detail.strip()[:400]})" if detail else "") + f". Why: {spec['why'].strip()[:500]}")
    exp = now() + dt.timedelta(hours=VALID_HOURS, minutes=10)
    argv = ["spend-request", "create", "--merchant-name", kv(spec["merchant"])[:120], "--merchant-url", spec["url"], "--context", ctx[:1500],
            "--amount", str(amount), "--currency", cur, "--request-approval", "--expires-at", exp.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "--metadata", f"h2_agent:{kv(agent)[:80]}", "--metadata", f"h2_thread:{kv(spec['thread'])[:80]}"]
    for l in lines:
        argv += ["--line-item", f"name:{kv(l['name'])},quantity:{l['quantity']},unit_amount:{l['unit_amount']}"
                 + (f",description:{kv(detail)[:300]}" if detail and len(lines) == 1 else "") + f",product_url:{spec['url']}"]
    argv += ["--total", f"type:subtotal,display_text:Items,amount:{goods}", "--total", f"type:shipping,display_text:Shipping,amount:{ship}",
             "--total", f"type:tax,display_text:Tax,amount:{tax}", "--total", f"type:total,display_text:Total,amount:{amount}"]
    cb = callback_url(spec["thread"])
    if cb: argv += ["--completion-callback-url", cb, "--nonce", secrets.token_hex(32)]   # the nonce isn't kept: the callback is never trusted
    if spec.get("test"): argv.append("--test")
    j, err = link(*argv)
    if err: die(f"Link refused the request: {err}\n({CMD} buy setup shows whether Link is signed in)")
    bid = j.get("id") or die(f"link-cli gave no id: {str(j)[:300]}")
    first = first or iso()
    b = {"id": bid, "status": j.get("status", "created"), **{k: spec.get(k) for k in ("merchant", "url", "item", "detail", "amount", "currency", "shipping", "tax", "lines", "why", "thread", "test", "agent", "shops", "shops_why", "chosen")},
         "expires_at": j.get("expires_at") or iso(exp), "approve_by": iso(now() + dt.timedelta(minutes=30)),
         "renew_until": iso(parse_t(first) + dt.timedelta(hours=RENEW_HOURS)), "first_asked": first, **({"renews": renews} if renews else {}),
         "approval_url": j.get("approval_url") or (((j.get("status_details") or {}).get("requires_action") or {}).get("next_action") or {}).get("action_url")}
    record({"ev": "ask", **b})
    b["watch"] = watch(bid)
    if b["watch"]: record({"ev": "watch", "id": bid, "pid": b["watch"]})
    item, merchant = spec["item"], spec["merchant"]
    lead = ((f"Asking Link again (the last prompt, {renews}, lapsed): " if renews else "Asking ") +
            f"to buy {item} at {merchant} for {fmt(amount, cur)} (shipping and tax included). Approve or decline it in your Link app;"
            f" Link's prompt lapses in 30 min, and the card here can send a fresh one until {hm(b['renew_until'])}. Nothing is spent unless you approve in Link." +
            (" (Link test mode: no real money.)" if spec.get("test") else ""))
    if b["status"] == "requires_action": lead = f"Link wants a step first (open the link in the card), then the approval. {lead}"
    post(b, lead, as_="buy" if renews else None)
    return b

def hm(t):
    """A short UTC time for a post: 15:30 UTC, or Nov 25 15:30 UTC when it isn't today."""
    t = parse_t(t)
    return t.strftime("%H:%M UTC") if t.date() == now().date() else t.strftime("%b %-d %H:%M UTC")

def watch(bid):
    """Start a detached `wait --wake` for this buy, so the asking agent can end its turn; the watcher's post @-names it. Returns the pid."""
    if env("BUY_NOWATCH"): return None
    d = STATE / "buy-watch"; d.mkdir(mode=0o700, exist_ok=True)
    with open(d / f"{re.sub(r'[^A-Za-z0-9_-]', '_', bid)}.log", "ab") as log:
        p = subprocess.Popen([sys.executable, "-I", str(Path(__file__).resolve()), "wait", bid, "--wake", "--timeout", str(RENEW_HOURS * 3600)],
                             stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True, env=os.environ.copy())
    return p.pid

def cmd_renew(a):
    """A fresh Link prompt for a buy whose prompt lapsed unanswered: the same merchant, cart, total and why, until renew_until (24 h from
    the first ask). It asks; it approves nothing. Run by the person's dash (the card's Ask Link again) or by the agent."""
    sweep()
    b = get(a.id, exact=True)
    if b.get("renewed_by"): die(f"{b['id']} was already asked again as {b['renewed_by']}")
    if b["status"] in OPEN and parse_t(b.get("approve_by")) and parse_t(b["approve_by"]) > now() and not a.force:
        die(f"{b['id']} is still waiting in Link (until {hm(b['approve_by'])}): approve it there")
    if b["status"] not in OPEN | {"expired"}: die(f"{b['id']} is {b['status']}: only an unanswered request can be asked again")
    until = parse_t(b.get("renew_until")) or (parse_t(b.get("first_asked") or b.get("at")) or now()) + dt.timedelta(hours=RENEW_HOURS)
    if now() > until: die(f"{b['id']} is past its {RENEW_HOURS} h: ask again with {CMD} buy ask, from the agent")
    if b["amount"] > min(LINK_MAX_MINOR, round(cap_usd() * 100)): die(f"{fmt(b['amount'], b['currency'])} is now over the hive's cap")
    month_check(b["amount"], b["currency"], skip=b["id"])
    record({"ev": "renewing", "id": b["id"], "renewed_by": "pending"})
    if b["status"] in OPEN | {"expired"}:  # a locally expired request may still be open at Link: never two prompts for one buy
        _, err = link("spend-request", "cancel", b["id"])
        if err and "already" not in err.lower(): print(f"{CMD} buy: canceling the lapsed {b['id']} at Link: {err}", file=sys.stderr)
    spec = {k: b.get(k) for k in ("merchant", "url", "item", "detail", "amount", "currency", "shipping", "tax", "lines", "why", "thread", "test", "agent", "shops", "shops_why", "chosen")}
    try: nb = create(spec, renews=b["id"], first=b.get("first_asked") or iso(until - dt.timedelta(hours=RENEW_HOURS)))
    except SystemExit:
        record({"ev": "renewing", "id": b["id"], "renewed_by": None}); raise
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
    wake = f"@{b['agent']} " if a.wake and re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,39}", str(b.get("agent", ""))) else ""
    approve_by = parse_t(b.get("approve_by")); by = "buy" if a.wake else None
    card_dir(); out = card_path(b["id"])
    if os.path.lexists(out): shred(b["id"])  # a leftover from an earlier wait: link-cli won't overwrite it, and it must not be a symlink
    deadline = time.time() + a.timeout
    while True:
        left = max(10, int(deadline - time.time()))
        j, err = link("spend-request", "retrieve", b["id"], "--interval", "3", "--timeout", str(min(left, 600)), "--include", "card",
                      "--output-file", str(out), timeout=min(left, 600) + 60)
        if j and j.get("status") not in OPEN: break
        if j and j.get("status") == "requires_action" and a.wake:
            if not b.get("action_posted"):
                record({"ev": "status", "id": b["id"], "status": "requires_action", "action_posted": True}); b = get(b["id"], exact=True)
                post(b, "Link wants a step from you before the approval: open the link in the card, then approve in your Link app.", as_="buy")
        elif j and j.get("status") == "requires_action":
            url = (((j.get("status_details") or {}).get("requires_action") or {}).get("next_action") or {}).get("action_url") or b.get("approval_url")
            print(f"{b['id']} requires_action: Link wants a step from the person first" + (f": {url}" if url else "") + f". Then: {CMD} buy wait {b['id']}"); return
        if err and "POLLING_TIMEOUT" not in err and "timed out" not in err: die(f"retrieve failed: {err}")
        if a.wake and approve_by and now() > approve_by + dt.timedelta(minutes=5):  # Link kept it open past its 30 min: count it as lapsed
            j = {"status": "expired"}; err = None; break
        if time.time() >= deadline:
            print(f"{b['id']} still {(j or {}).get('status', b['status'])} after {a.timeout}s" + (f" ({err})" if err else "")); return
        time.sleep(3)
    st = j["status"]
    ev = {"ev": "status", "id": b["id"], "status": st}
    if st == "approved":
        if out.is_file() and not out.is_symlink(): os.chmod(out, 0o600); ev.update(card_file=str(out), last4=last4_file(out) or last4(j))
        else: ev.update(card_file=None, note="approved but link-cli wrote no card file")
    elif os.path.lexists(out): shred(b["id"])
    if get(b["id"], exact=True).get("renewed_by"):  # the person asked Link again: the new request has its own watcher and card
        if os.path.lexists(out): shred(b["id"])
        print(f"{b['id']} was asked again as {get(b['id'], exact=True)['renewed_by']}"); return
    record(ev); b = get(b["id"])
    if st == "approved":
        post(b, f"{wake}Approved in Link: a one-time card ending {b.get('last4') or '????'} for {b['merchant']}, up to {fmt(b['amount'], b['currency'])}."
                f" {b['agent']} checks out now, on screen record, and posts the receipt here."
                + (f" (Card file: {CMD} buy card {b['id']}; then {CMD} buy done {b['id']} --recording PATH --receipt PATH.)" if wake else ""), as_=by)
        print(f"card file: {out} (0600; use it for this one checkout, never print it)\nthen: {CMD} buy done {b['id']} --recording PATH --receipt PATH")
    elif st == "expired" and renewable(b):
        post(b, f"Link's prompt lapsed without an answer: nothing bought. Ask Link again on this card sends a fresh prompt for the same cart"
                f" until {hm(b['renew_until'])}." + (f" (`{b['agent']}` is woken when you answer.)" if a.wake else ""), as_=by)
    else:
        post(b, (wake if st == "denied" else "") +
             {"denied": "Declined in Link: nothing bought.", "expired": "The request expired in Link without an answer: nothing bought.",
              "canceled": "Canceled: nothing bought."}.get(st, f"Link says {st}: nothing bought."), as_=by)

def renewable(b):
    """An unanswered ask that hive buy renew (the card's Ask Link again) may still send again."""
    t = parse_t(b.get("renew_until"))
    return bool(t and t > now() and not b.get("renewed_by") and b.get("status") in OPEN | {"expired"})

def cmd_card(a):
    sweep()
    b = get(a.id, exact=True); p = card_path(b["id"])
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
    if a.dry: return record_dry(a)
    if not a.id: die("record needs the buy id (or --dry --url URL for a practice run with no card)")
    sweep()
    b = get(a.id, exact=True); p = card_path(b["id"])
    if b["status"] != "approved" or not p.is_file(): die(f"{b['id']} has no live card (status {b['status']})")
    host = (urllib.parse.urlsplit(b.get("url") or "").hostname or "").lower()
    if not host: die(f"{b['id']} has no merchant url")
    host = host.removeprefix("www.")  # the approved merchant and its subdomains (www., checkout., ...)
    out = RECS / re.sub(r"[^A-Za-z0-9_-]", "_", b["id"]); out.mkdir(parents=True, exist_ok=True, mode=0o700); os.chmod(out, 0o700)
    for d in list(out.glob(".stage-*")) + list(out.glob(".video-*")): shutil.rmtree(d, ignore_errors=True)  # a killed run's unscanned files
    total = f"{b['amount'] / 100:.2f}"; cf = contact_file(a)
    rc = run_node(["node", str(Path(__file__).resolve().parent / "buy_record.mjs"), "run", "--steps", a.steps, "--card", str(p),
                   *(["--contact", str(cf)] if cf else []), *session_args(a), "--out", str(out), "--allow-host", host, "--max-total", total,
                   "--currency", (b.get("currency") or "usd").lower()])
    kept = rc in (0, 4, 5, 6) and (out / "checkout.webm").is_file()
    record({"ev": "record", "id": b["id"], "recording_exit": rc, **({"recording": str(out / "checkout.webm")} if kept else {}),
            **({"contact": str(cf)} if cf else {})})
    if rc == 3: die("a card number or the person's contact details showed in the recording; it is deleted. Post that in the thread (never the image), and finish by hand.", 3)
    if rc == 5: die(f"the page showed a total above the approved {fmt(b['amount'], b.get('currency', 'usd'))} after the order button: check the order,"
                    f" post the recording ({out / 'checkout.webm'}) and say so in the thread", 5)
    if rc == 6: die(f"3-D Secure: the bank asked to verify the payment, which is the person's step. Stop and ask the person in the thread;"
                    f" do not answer it, cancel or run again. The recording is {out / 'checkout.webm'}", 6)
    if rc == 4: print(f"the checkout stopped. Unless it says the order button WAS pressed (then never cancel): if the total differs from the approved {fmt(b['amount'], b.get('currency', 'usd'))} by even a cent"
                      f" or the cart changed, {CMD} buy cancel {b['id']} and ask again with the new total", file=sys.stderr)
    if rc == 0: print(f"then: {CMD} buy done {b['id']} --recording {out / 'checkout.webm'} --receipt {out}/<the receipt shot>.png --charged AMOUNT")
    sys.exit(rc)

def run_node(cmd, capture=False):
    """Run the recorder and pass a kill on to it: killed alone, node would be orphaned with its unscanned staging dir; told, it
    deletes the staging dir itself before it exits. capture: its stdout goes to stderr line by line and comes back with the exit code."""
    import signal
    p = subprocess.Popen(cmd, **({"stdout": subprocess.PIPE, "text": True} if capture else {})); old = {}; lines = []
    def fwd(sig, _f):
        try: p.send_signal(sig)
        except OSError: pass
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP): old[sig] = signal.signal(sig, fwd)
    try:
        if capture:
            for l in p.stdout: print(l, end="", file=sys.stderr, flush=True); lines.append(l.rstrip("\n"))
        while True:
            try: rc = p.wait(); return (rc, lines) if capture else rc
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
    A shop re-read clean is stamped "walked" (its steps file's hash, the total, the day): a real ask on it checks that stamp (walk_check)."""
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
        read = money(t[0], f"{name}'s read total")
        new = round(read * rates[ccur]) if ccur else read
        note = f" ({ccur.upper()} {t[0]} at {rates[ccur]})" if ccur else ""
        m = re.fullmatch(r"\$?\s*(\d{1,6})(?:\.(\d{1,2}))?", str(x.get("total") or "").strip())
        was = int(m[1]) * 100 + int((m[2] or "0").ljust(2, "0")) if m else None
        x["total"], x["quoted"] = f"{new / 100:.2f}", today; changed = True
        # the walk: what a real ask checks (walk_check), so a steps file edited after this run, or a total typed by hand, is refused
        x["walked"] = {"steps": steps_sha(steps), "total": x["total"], "date": today}
        print(f"{name}: {old} -> {new / 100:.2f} (quoted {today}){note}" + ("" if was is None or was == new else f", {'up' if new > was else 'down'} {abs(new - was) / 100:.2f}")
              + ("; \"note\" is not re-read: check it against the shots" if x.get("note") not in (None, "") else ""))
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
    if b["status"] == "done" and next((e.get("done_post") for e in reversed(events()) if e.get("id") == b["id"] and e.get("ev") == "posted"), None) is False:
        return repost_done(b, a)
    if b["status"] not in ("approved", "expired"): die(f"{b['id']} is {b['status']}: done is for an approved buy")
    if not a.recording or not a.receipt: die("--recording PATH (the screen recording of the checkout) and --receipt PATH are both required (rule 5)")
    for f in (a.recording, a.receipt):
        if not Path(f).expanduser().is_file(): die(f"no file {f}")
    charged = money(a.charged, "--charged") if a.charged else None
    shred(b["id"]); err = None if b.get("revoked") else revoke(b["id"])
    record({"ev": "done", "id": b["id"], "status": "done", "card_file": None, "receipt": a.receipt, "recording": a.recording,
            "charged": charged, **({"revoked": True} if not err else {"revoke_error": err})})
    b = get(b["id"])
    over = charged is not None and charged > b["amount"]
    lead = (f"Bought: {b['item']} at {b['merchant']}" + (f", charged {fmt(charged, b['currency'])}" if charged is not None else "") +
            ". The card file is deleted" + (" and the card is canceled at Link." if not err else f"; canceling the card at Link FAILED ({err}): {CMD} buy sweep retries.") +
            " Recording and receipt attached." + (" CHARGED MORE THAN APPROVED: this is a breach of the rule, say why." if over else ""))
    ok = post(b, lead, files=[a.recording, a.receipt])
    record({"ev": "posted", "id": b["id"], "done_post": ok is not False})

def repost_done(b, a):
    """done ran, but its post failed: post the recorded files again (nothing at Link or in the card dir changes)."""
    done = next(e for e in reversed(events()) if e.get("id") == b["id"] and e.get("ev") == "done")
    files = [done.get("recording"), done.get("receipt")]
    if not all(f and Path(f).expanduser().is_file() for f in files): die(f"the recording or receipt of {b['id']} is gone: {files}")
    ch = done.get("charged")
    lead = (f"Bought: {b['item']} at {b['merchant']}" + (f", charged {fmt(ch, b['currency'])}" if ch is not None else "") +
            ". The card file is deleted" + (" and the card is canceled at Link." if b.get("revoked") else f"; the card is not yet canceled at Link ({b.get('revoke_error')}).") +
            " Recording and receipt attached (posted again: the first post failed).")
    ok = post(b, lead, files=files)
    record({"ev": "posted", "id": b["id"], "done_post": ok is not False})

def cmd_cancel(a):
    b = get(a.id, exact=True)
    shred(b["id"])
    if b["status"] in ENDED:
        if b.get("revoked"): print(f"{b['id']} already {b['status']}, card canceled at Link"); return
        err = revoke(b["id"]); record({"ev": "revoke", "id": b["id"], "card_file": None, **({"revoked": True} if not err else {"revoke_error": err})})
        print(f"{b['id']} already {b['status']}; " + ("card canceled at Link" if not err else f"Link refused the cancel: {err}")); return
    err = revoke(b["id"])
    if err:
        record({"ev": "cancel_failed", "id": b["id"], "card_file": None, "why_cancel": a.why, "revoke_error": err})
        post(get(b["id"]), f"Tried to cancel the request for {b['item']} at {b['merchant']}, but Link refused ({err}). The card file here is deleted,"
             f" but the request is still live at Link: decline or cancel it in the Link app. Retry: {CMD} buy cancel {b['id']}")
        die(f"Link refused the cancel: {err}")
    record({"ev": "cancel", "id": b["id"], "status": "canceled", "card_file": None, "why_cancel": a.why, "revoked": True})
    post(get(b["id"]), f"Canceled the request for {b['item']} at {b['merchant']}" + (f": {a.why}" if a.why else "") + ". Nothing bought; the card is canceled at Link.")

def show(b):
    print(card_json(b))
def cmd_show(a): sweep(); show(get(a.id))
def cmd_list(a):
    sweep()
    rows = sorted(buys().values(), key=lambda b: b.get("updated") or "", reverse=True)
    if not a.all: rows = [b for b in rows if b.get("status") in LIVE]
    if a.json: print(json.dumps(rows, indent=1)); return
    if not rows: print("no live buys" + ("" if a.all else " (--all for the finished ones)")); return
    for b in rows:
        print(f"{b['id'][-12:]:12}  {b.get('status', '?'):16} {fmt(b.get('amount', 0), b.get('currency', 'usd')):>10}  {b.get('merchant', '')[:20]:20}"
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
        ("breach", "no approval from Link in the ledger")
    ch, amt = done.get("charged"), b.get("amount")
    r["total"] = ("unmet", "charged not recorded") if ch is None else ("breach", f"charged {fmt(ch, b.get('currency', 'usd'))} > approved {fmt(amt, b.get('currency', 'usd'))}") \
        if amt is None or ch > amt else ("ok", "")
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
def read_contact():
    """The contact file as a dict, or None if it is missing, a symlink, not 0600 or not JSON."""
    try:
        fd = os.open(str(CONTACT), os.O_RDONLY | os.O_NOFOLLOW)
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
    g = sweep(); print(f"deleted {len(g)} card file(s)" + (f": {', '.join(g)}" if g else "") + (f"; breach raised for {', '.join(raised)}" if raised else ""))
def cmd_setup(a):
    j, err = link("auth", "status", timeout=30)
    signed = signed_in(j, err)
    print(f"link-cli: {LINK}  " + ("signed in" if signed else f"not signed in ({err or 'no session'})"))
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
    p.add_argument("--merchant", required=True); p.add_argument("--url", required=True, help="the merchant's page for the item")
    p.add_argument("--item", required=True, help="what it is, as the person reads it: 'Leg tube for the Heavylift drone'")
    p.add_argument("--detail", default="", help="the spec line: '1 x aluminum tube, 1 in OD x 0.065 in wall, 6061-T6, 4 ft'")
    p.add_argument("--amount", required=True, help="the WHOLE checkout total, shipping and tax included, in dollars")
    p.add_argument("--shipping", required=True, help="shipping in that total (0 if free)"); p.add_argument("--tax", required=True, help="tax in that total (0 if none)")
    p.add_argument("--line", action="append", help="a cart line 'name;qty;unit price' (repeat); they must add up to amount - shipping - tax")
    p.add_argument("--currency", default="usd"); p.add_argument("--why", required=True, help="why this part from this merchant; the person reads it in Link")
    p.add_argument("--test", action="store_true", help="Link test mode: a test card, no real money")
    p.add_argument("--shops", help="JSON: the 2 to 4 best shops compared, best first, each with total, stock, arrival, how it takes payment (pays: link, invoice, bank, po, quote, no-one-time-card) and the day quoted (quoted: YYYY-MM-DD, at most 7 days old on a real ask; a shop with steps also needs requote's walked stamp for that file as it is, at that total and day); required unless --test. If the best can't take Link, nothing is asked: the person picks a way (exit 7)")
    p.add_argument("--chosen", help="the person's post choosing to pay by Link at a shop that isn't the best one in --shops")
    p.add_argument("--no-watch", action="store_true", help=f"no background watcher: you run {CMD} buy wait yourself")
    p.add_argument("--check", action="store_true", help="preflight: every refusal this ask would make (caps, month, shops, quote age, walked steps,"
                   " totals), then stop before Link: prints what it would ask, or the refusal (exit 1) or the shop choice (exit 7); nothing is asked, posted or recorded")
    p.set_defaults(f=cmd_ask)
    p = sp.add_parser("wait", help="wait for the answer in Link; on approval the card is written to its 0600 file")
    p.add_argument("id"); p.add_argument("--timeout", type=int, default=1800)
    p.add_argument("--wake", action="store_true", help="the watcher's mode (ask starts it): post the answer with an @ for the asking agent"); p.set_defaults(f=cmd_wait)
    p = sp.add_parser("renew", help="send Link a fresh prompt for an ask that lapsed unanswered: same cart and total, up to 24 h after the first ask")
    p.add_argument("id"); p.add_argument("--force", action="store_true", help="even while Link's 30 min are still running"); p.set_defaults(f=cmd_renew)
    p = sp.add_parser("card", help="the card file's path and what it may pay for"); p.add_argument("id"); p.set_defaults(f=cmd_card)
    p = sp.add_parser("record", help="check out on screen record from a steps file, card fields masked, every frame OCR'd (buy_record.mjs)")
    p.add_argument("id", nargs="?"); p.add_argument("--steps", required=True, help="the checkout as JSON steps; card values only as $card.number etc.")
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
