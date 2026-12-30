#!/usr/bin/env python3
"""hive order: a card for any order, whoever pays for it.

An agent drafts the order (shop, items, total, why) with a link into the service at the right page; the person presses it and pays
there. This only records: it never opens a shop, calls Link, sends anything or approves anything, and no card number goes into it
(buy's rule 4). The dashboard's Orders page lists the cards (`hive order view --json`).

`hive buy` records show as cards too, read from buy's own ledger (~/.hive/buys.jsonl) each time and never copied: their state follows
`hive buy`, so `move` refuses them. Asked is "waiting", approved is "approved" (not ordered yet), done is "ordered", and declined,
expired, failed or canceled is "cancelled". A request that was asked again shows once, as the newer one.

  hive order new --shop NAME --item TEXT [--item TEXT]... --total 12.50 --url https://... --why TEXT
               [--currency usd] [--thread T] [--state drafted] [--parts FILE] [--need-by DATE]
  hive order new --from-post POSTID [any field above to override] [--dry]
  hive order move ID STATE [--total X] [--charged X [--charged-currency cad]] [--url U] [--tracking T] [--receipt FILE] [--note TEXT] [--why TEXT] [--parts FILE] [--need-by DATE]
  hive order list [--all] [--json] | show ID | view --json
  hive order fit [ID] [--all]                       could `hive buy` take the order? "fits", or every reason it can't
  hive order shop HOST reached|refused WHAT-IT-SHOWED    what one dry load of the shop in `hive buy record --dry` met

--from-post fills what you leave out from a board post that hands the person an order (what `hive post`'s "make it a card" hint
points at): the shop and link from its first shop link (or a JLC/LCSC mention), the items from its CSV or table rows or its
priced list lines, the total from a "Total" row or the price after "total"/"comes to" (else the sum of a table's Total
column, else its only price), the currency from the shop's country or a CA$/€/£, the thread, and state waiting. It prints
what it filled; --dry prints only that (and without --from-post, the card it would add). --total unknown leaves the total
blank, for a price nobody posted. Give the all-in total: when --why or --note says the amount is "before tax and shipping", the
card's price says so too, so nobody presses expecting the smaller number. A guess is a guess: pass the field yourself where the post says it differently.

A card with --parts (a CSV of what was ordered, "LCSC Part Number,Quantity") goes into stock when moved to arrived:
modules/jlc-cart/receive.py makes and receives its InvenTree purchase order, then the card moves to stocked. If that fails the
card stays arrived, and moving it to arrived again retries without adding stock twice.

`new` also says whether `hive buy` could take the order, so one that fits is asked for there instead of paid by hand: under the caps in
force, a shop its recording browser has reached, and a total that is all in. What the browser met at each shop is in
~/.hive/buy-shops.json, written by `shop`; a refused shop is one for the person to pay at, never one to get past.
What a shop's own rules say (its robots.txt, a checkout that wants an account) is in ~/.hive/buy-rules.json, saved by whatever read them:
host -> {"verdict": "NO" or "TRY", "why", "at": the day}. A NO under 30 days old means the person pays there. With no answer that
fresh, a card that fits also says the shop's rules were not checked.

Once the person has paid, `move ID ordered --charged X` keeps what their card was really charged, and the card shows it beside its
total with the difference. Ask them or read the receipt; never copy the total. Without it `move ... ordered` says it is missing.

States: drafted, quoted, waiting (for you), ordered, shipped, arrived, stocked, returned, cancelled. Any move is allowed (people
correct mistakes) and each one is kept. Ledger: ~/.hive/orders.jsonl, one event per line; a card is its events merged in order.
A card also ends by itself: one nobody ordered goes 10 days after its last move, or 2 days after its --need-by day, and an arrived
one with no parts to stock goes after 7 days. It then says "not ordered" (or "arrived") and sits with the finished ones; nothing is
written, and a move brings it back.
HIVE_ORDER_HOME overrides the state dir (the tests use it); HIVE_BUY_HOME, buy's, as in buy.py (H2_ names work too)."""
import argparse, contextlib, datetime as dt, gzip, io, json, os, re, secrets, subprocess, sys, urllib.parse, urllib.request
from pathlib import Path

HOME = Path.home()
def env(name, default=None):
    """HIVE_<name>, or the older H2_<name>, from the environment."""
    return os.environ.get("HIVE_" + name) or os.environ.get("H2_" + name) or default
CMD = env("CMD") or ("h2" if (HOME / "core" / "h2").exists() and not (HOME / "core" / "hive").exists() else "hive")   # the hive's own command
HIVE_DIR = HOME / ".h2" if (HOME / ".h2").exists() and (CMD == "h2" or not (HOME / ".hive").exists()) else HOME / ".hive"   # its state dir
STATE = Path(env("ORDER_HOME") or HIVE_DIR)
LEDGER = STATE / "orders.jsonl"
BUYS = Path(env("BUY_HOME") or STATE) / "buys.jsonl"   # buy.py's ledger, read only here
MET = BUYS.parent / "buy-shops.json"   # host -> {"reached", "said", "at"}: what `hive buy record`'s browser met there
RULES = BUYS.parent / "buy-rules.json"   # host -> {"verdict": "NO"|"TRY", "why", "at"}: what the shop's own rules say of a robot at its checkout
RULES_DAYS = 30   # a shop can change its rules: an answer this old reads as not checked
PARTS = STATE / "order-parts"   # one copy per card, named by its id
RECEIVE = Path(env("ORDER_RECEIVE") or Path(__file__).resolve().parent.parent / "jlc-cart" / "receive.py")
STATES = {"drafted": "drafted", "quoted": "quoted", "waiting": "waiting for you", "ordered": "ordered", "shipped": "shipped",
          "arrived": "arrived", "stocked": "stocked", "returned": "returned", "cancelled": "cancelled"}
OVER = {"stocked", "returned", "cancelled"}   # nothing left to do: `list` leaves these out without --all
UNPLACED = {"drafted", "quoted", "waiting"}
LAPSE, LATE, SETTLED = 10, 2, 7   # days: an unplaced card since its last move, an unplaced one past its need-by day, an arrived one
CURRENCIES = {"usd": "US$", "cad": "CA$", "aud": "A$", "eur": "€", "gbp": "£"}   # two-decimal ones only
SHOWN = 100
WORDS = {**STATES, "approved": "approved, not ordered yet"}   # "approved" comes only from an hive buy record
BUY_STATE = {"asking": "waiting", "checkout started": "approved", "ordered, not confirmed": "ordered", "check the order": "waiting", "created": "waiting", "pending_approval": "waiting", "requires_action": "waiting", "approved": "approved", "done": "ordered",
             "succeeded": "ordered", "denied": "cancelled", "expired": "cancelled", "failed": "cancelled", "canceled": "cancelled"}
ENDINGS = {"denied": "Declined in Link: nothing bought.", "expired": "The request expired: nothing bought.",
           "failed": "Link says it failed: nothing bought.", "canceled": "Canceled: nothing bought.",
           "asking": "Link is being asked.", "checkout started": "The checkout is running.",
           "ordered, not confirmed": "The order button was pressed; the agent still has to bring the receipt."}

def die(msg): print(f"{CMD} order: {msg}", file=sys.stderr); sys.exit(1)

def luhn(d):
    s = [int(c) for c in reversed(d)]
    return (sum(s[0::2]) + sum(sum(divmod(2 * x, 10)) for x in s[1::2])) % 10 == 0

def card_like(text):
    """A 13-19 digit run (spaces or dashes between) that starts like a card (2-6) and passes its check digit. Order and tracking
    numbers are long digit runs too, so length alone would refuse real ones."""
    for m in re.finditer(r"(?<!\d)\d(?:[ -]?\d){12,18}(?!\d)", str(text)):
        d = re.sub(r"\D", "", m.group(0))
        if d[0] in "23456" and luhn(d): return True
    return False

def clean(v, what, limit=200):
    v = re.sub(r"\s+", " ", str(v or "")).strip()
    if not v: die(f"{what} is empty")
    if len(v) > limit: die(f"{what} is longer than {limit} characters")
    if not v.isprintable(): die(f"{what} has characters that don't print")
    if card_like(v) or card_like(urllib.parse.unquote(v)): die(f"{what} holds what looks like a card number; it never goes on a card (buy's rule 4)")
    return v

def link(u):
    """The hand-off link: https, a real host, no user or password in it. The page shows the host beside the button."""
    u = clean(u, "--url", 2000)
    try: p = urllib.parse.urlsplit(u); host = p.hostname or ""; p.port
    except ValueError: die("--url isn't a web address")
    if p.scheme != "https" or p.username or p.password or "\\" in u or " " in u or not re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)+", host):
        die("--url must be an https address on a named host, with no user or password in it")
    return u

def need_by(s):
    """--need-by YYYY-MM-DD: the day the order has to be in hand (an event, a build); "" clears it."""
    if s == "": return ""
    try: return dt.date.fromisoformat(s.strip()).isoformat()
    except ValueError: die(f"--need-by: a date YYYY-MM-DD, not {s[:40]!r}")

MONTHS = ("january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december")

def arrival(body, today):
    """The earliest date an Amazon item page offers delivery ("Tomorrow, December 2", "December 10 - 14"), from its
    data-csa-c-delivery-time attributes, as a signed-out visitor sees it; None when the page shows none."""
    best = None
    for v in re.findall(r'data-csa-c-delivery-time="([^"]*)"', body or ""):
        m = re.search(r"(?i)\b(" + "|".join(MONTHS) + r")\s+(\d{1,2})", v)
        if not m: continue
        try: d = today.replace(month=MONTHS.index(m.group(1).lower()) + 1, day=int(m.group(2)))
        except ValueError: continue
        if (today - d).days > 60: d = d.replace(year=today.year + 1)   # December -> January
        best = d if best is None or d < best else best
    return best

AMAZON = ("com", "ca", "co.uk", "de", "fr", "it", "es", "nl", "se", "pl", "ie", "com.be", "com.au", "com.mx", "com.br", "com.tr", "co.jp", "in", "sg", "ae", "sa", "eg")

def amazon_host(text):
    """The Amazon shop a card's text names, amazon.ca when it names none, or None for a name that only looks like one
    (amazon.evil.com). The text is an agent's, and this fetch runs outside its sandbox, so the text never makes up the host."""
    seen = [t.rstrip(".") for t in re.findall(r"(?i)(?<![\w-])amazon\.([a-z0-9.-]+)", text)]
    return f"www.amazon.{seen[0].lower() if seen else 'ca'}" if all(t.lower() in AMAZON for t in seen) else None

class SameHost(urllib.request.HTTPRedirectHandler):
    """A shop page may send the reader on to another page of the same shop, and nowhere else."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        n = urllib.parse.urlsplit(newurl)
        if n.scheme != "https" or n.netloc.lower() != req.host.lower(): return None
        return super().redirect_request(req, fp, code, msg, headers, newurl)

def late_warn(o):
    """A card not ordered yet with a need-by date and Amazon items gets a stderr line for each item
    whose earliest delivery falls after that date. A warning only: the card is written either way, and a page that
    can't be read is said so, never fatal. HIVE_ORDER_PAGES (tests) is a folder of ASIN.html pages read instead of the web."""
    try:
        nb = dt.date.fromisoformat(o.get("need_by") or "")
    except ValueError:
        return
    text = " ".join([o.get("url") or ""] + [str(i) for i in o.get("items") or []])
    if o.get("state") not in ("drafted", "quoted", "waiting") or "amazon." not in text.lower(): return
    shop = amazon_host(text)
    now = today()
    late, unread = [], []
    for asin in list(dict.fromkeys(re.findall(r"\b(B0[0-9A-Z]{8})\b", text)))[:12]:
        try:
            if env("ORDER_PAGES"):
                body = (Path(env("ORDER_PAGES")) / f"{asin}.html").read_text(errors="replace")
            else:
                if not shop: raise ValueError("not an Amazon shop")
                req = urllib.request.Request(f"https://{shop}/dp/{asin}", headers={
                    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130 Safari/537.36",
                    "Accept-Language": "en-CA,en;q=0.8"})
                with urllib.request.build_opener(SameHost).open(req, timeout=15) as r:
                    raw = r.read(4_000_000)
                    if r.headers.get("Content-Encoding") == "gzip": raw = gzip.decompress(raw)
                    body = raw.decode("utf-8", "replace")
        except Exception:
            unread.append(asin); continue
        e = arrival(body, now)
        if e is None: unread.append(asin)
        elif e > nb: late.append(f"{asin} earliest {e.isoformat()}")
    if late:
        print(f"{CMD} order: needed by {nb.isoformat()}, but Amazon's earliest delivery (signed out; Prime may be sooner) is later for "
              + "; ".join(late) + f". Say so on the card (--note) or pick another shop.", file=sys.stderr)
    if unread:
        print(f"{CMD} order: no delivery date read for {', '.join(unread)}: check it by hand before {nb.isoformat()}.", file=sys.stderr)

def money(s, cur="usd"):
    if str(s).strip().lower() == "unknown": return None   # a price nobody posted: the card shows no total, not $0.00
    m = re.fullmatch(r"(?:US)?\$?\s*(\d{1,7})(?:\.(\d{1,2}))?", str(s).strip())
    if not m: die(f"an amount like 37.63, got {s!r}")
    if cur != "usd" and str(s).strip()[:2] == "US": die(f"{s!r} is US dollars and this amount is in {cur.upper()}: give the number, and its currency with it")
    return int(m.group(1)) * 100 + int((m.group(2) or "0").ljust(2, "0"))

def fmt(minor, cur): return f"{CURRENCIES.get(cur, cur.upper() + ' ')}{minor // 100:,}.{minor % 100:02d}"

def receipt(path):
    p = Path(path).expanduser().resolve()
    if not p.is_file(): die(f"--receipt: no file at {path}")
    return clean(p.relative_to(HOME.resolve()) if p.is_relative_to(HOME.resolve()) else p, "--receipt", 500)

def parts_text(path):
    p = Path(path).expanduser()
    if not p.is_file() or p.stat().st_size > 100_000: die(f"--parts: no file under 100 kB at {path}")
    text = p.read_text(encoding="utf-8-sig", errors="replace")
    if not text.strip(): die("--parts: the file is empty")
    if card_like(text): die("--parts holds what looks like a card number; it never goes on a card (buy's rule 4)")
    return text

def parts_file(oid):
    return PARTS / f"{oid}.csv" if re.fullmatch(r"ord_[0-9a-f]+", oid) else None

def keep_parts(oid, text):
    PARTS.mkdir(parents=True, exist_ok=True)
    parts_file(oid).write_text(text)

def stock_it(oid):
    """An arrived card with a parts list: receive it into stock, then mark it stocked. Failure leaves it arrived, said aloud."""
    f = parts_file(oid)
    if not f or not f.is_file(): return
    if not RECEIVE.is_file(): die(f"{oid} is marked arrived but not stocked: {CMD} module add jlc-cart for the stock step")
    p = subprocess.run([sys.executable, "-I", str(RECEIVE), oid, str(f)], capture_output=True, text=True, timeout=600)
    if p.returncode:
        die(f"{oid} is marked arrived but not stocked: {(p.stderr or p.stdout).strip()[-400:]}\nFix it, then: {CMD} order move {oid} arrived")
    record({"id": oid, "state": "stocked", "note": ("In stock: " + p.stdout.strip())[:500]})

def events(ledger):
    try: lines = ledger.read_text(errors="replace").splitlines()
    except OSError: return []
    out = []
    for l in lines:
        try: e = json.loads(l)
        except ValueError: continue
        if isinstance(e, dict) and isinstance(e.get("id"), str): out.append(e)
    return out

def orders():
    """id -> the card: its events merged in order, with every state it has been in under `history`."""
    st = {}
    for e in events(LEDGER):
        o = st.setdefault(e["id"], {"history": [], "created": e.get("at")})
        o.update({k: v for k, v in e.items() if k not in ("at", "source")}, updated=e.get("at"))
        if e.get("state"): o["history"].append({"state": e["state"], "at": e.get("at"), "by": e.get("by")})
    return st

def on_link(u):
    try: h = (urllib.parse.urlsplit(str(u or "")).hostname or "").lower()
    except ValueError: return False
    return h == "link.com" or h.endswith(".link.com")

def from_home(path):
    """A receipt path as order cards keep it: from home where it is under home."""
    p = Path(str(path or ""))
    return str(p.relative_to(HOME)) if path and p.is_relative_to(HOME) else path

def buys():
    """id -> an hive buy record in a card's shape. While Link waits for an answer the button goes to Link's approve screen, else to the shop."""
    st, answered = {}, set()   # answered: an ask's own line (buy.py's "asking"), once Link gave the buy its id
    for e in events(BUYS):
        if e.get("asked_from"): answered.add(e["asked_from"])
        b = st.setdefault(e["id"], {"f": {}, "history": [], "created": e.get("at")})
        b["f"].update({k: v for k, v in e.items() if k not in ("at", "ev")}); b["updated"] = e.get("at")
        s = BUY_STATE.get(str(e.get("status")))
        if s and (not b["history"] or b["history"][-1]["state"] != s): b["history"].append({"state": s, "at": e.get("at"), "by": "buy"})
    out = {}
    for bid, b in st.items():
        f = b["f"]; status = str(f.get("status") or "")
        if bid in answered or f.get("refused") or not f.get("merchant") or f.get("renewed_by") not in (None, "pending"): continue   # a stray event; or asked again: the new one shows
        state = BUY_STATE.get(status, status)
        lines = f.get("lines") if isinstance(f.get("lines"), list) else []
        items = [str(l.get("name")) + (f" x{l['quantity']}" if str(l.get("quantity", 1)) != "1" else "") for l in lines if isinstance(l, dict) and l.get("name")]
        notes = [ENDINGS.get(status, "")]
        if status == "check the order":
            notes = [f"The order button was pressed, but nobody knows if the order went through. Look at the shop, then run {CMD} buy checked {bid} --ordered or --not-ordered in your terminal."]
        if f.get("charged") is not None and f.get("charged") != f.get("amount"):
            try: notes.append(f"Charged; {fmt(int(f.get('amount')), str(f.get('currency') or 'usd'))} was approved.")
            except (TypeError, ValueError): pass
        if f.get("test"): notes.append("Link test mode: no real money.")
        via_link = state == "waiting" and status != "check the order" and on_link(f.get("approval_url"))
        out[bid] = {"id": bid, "source": "buy", "shop": f.get("merchant"), "items": items or [f.get("item") or ""],
                    "amount": f.get("amount") if f.get("charged") is None else f.get("charged"), "currency": f.get("currency"), "why": f.get("why"),
                    "state": state, "url": f.get("approval_url") if via_link else f.get("url"), "receipt": from_home(f.get("receipt")),
                    "note": " ".join(n for n in notes if n), "thread": f.get("thread"), "agent": f.get("agent"),
                    "created": b["created"], "updated": b["updated"], "history": b["history"], "test": bool(f.get("test"))}
    return out

def record(ev):
    STATE.mkdir(parents=True, exist_ok=True)
    ev = {"at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "by": env("NAME") or "person", **ev}
    fd = os.open(LEDGER, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    with os.fdopen(fd, "a") as f: f.write(json.dumps(ev, ensure_ascii=False) + "\n")   # one write per line: two agents don't interleave

def get(oid):
    st = {**buys(), **orders()}
    if oid in st: return st[oid]
    hits = [k for k in st if k.startswith(oid) or k.endswith(oid)] if len(oid) >= 4 else []
    if len(hits) == 1: return st[hits[0]]
    die(f"no order {oid!r} ({CMD} order list --all)")

def today(): return dt.date.fromisoformat(env("ORDER_TODAY")) if env("ORDER_TODAY") else dt.date.today()

def ended(o):
    """Is there nothing left to do on this card? Its state says so, or its time has passed (LAPSE, LATE, SETTLED). An `hive buy` record
    only ends by its state (Link expires a request itself), and an arrived card whose parts never went into stock stays open."""
    state = o.get("state")
    if state in OVER or o.get("test"): return True
    if o.get("source") == "buy": return False
    def days(day):
        try: return (today() - day()).days
        except (TypeError, ValueError): return 0
    moved = days(lambda: dt.datetime.fromisoformat(str(o.get("updated"))).astimezone().date())
    if state in UNPLACED: return moved > LAPSE or days(lambda: dt.date.fromisoformat(str(o.get("need_by")))) > LATE
    if state == "arrived":
        f = parts_file(o["id"])
        return moved > SETTLED and not (f and f.is_file())
    return False

EXTRA = r"(?:sales )?(?:tax(?:es)?|shipping|delivery|duty|duties|hst|gst)"
SHORT = re.compile(rf"\b(?:before|excluding|not including|without|plus) (?:any |the )?{EXTRA}\b(?:(?:, and |, or |, | and | or |/){EXTRA}\b)*", re.I)

def short_of(o):
    """What the order's own words say its amount leaves out ("before tax and shipping"), or "". A `hive buy` amount is what Link is asked for."""
    if o.get("source") == "buy": return ""
    m = SHORT.search(f"{o.get('why') or ''}\n{o.get('note') or ''}")
    return m.group(0)[0].lower() + m.group(0)[1:] if m else ""

def short_warn(o):
    if o.get("amount") and short_of(o):
        print(f'{o["id"]}: the card\'s price will read "{short_of(o)}": the shop will charge more than it. Better: pass the all-in --total, and a --why that no longer says so.', file=sys.stderr)

def shops(path=MET):
    try: got = json.loads(path.read_text())
    except (OSError, ValueError): return {}
    return {h: v for h, v in got.items() if isinstance(v, dict)} if isinstance(got, dict) else {}

def host_of(url):
    """The host a browser opens for this address: it takes "\\" for "/", and "shop.com." is shop.com."""
    try: return (urllib.parse.urlsplit(str(url or "").replace("\\", "/")).hostname or "").lower().removesuffix(".")
    except ValueError: return ""

def rules_of(url):
    """The saved answer on the shop's own rules for a card's link, or None: none saved, no clear answer, or not under RULES_DAYS old.
    A subdomain is its shop's; another country's site is not, it has its own robots.txt."""
    host, known = host_of(url), shops(RULES)
    r = next((known[h] for h in sorted(known, key=len, reverse=True) if host == h or host.endswith("." + h)), None)
    try: age = (today() - dt.date.fromisoformat(str((r or {}).get("at")))).days
    except ValueError: return None
    return r if r.get("verdict") in ("NO", "TRY") and 0 <= age < RULES_DAYS else None

def shop_of(url):
    """(host, what is known of it) for a card's link. A subdomain is its shop's; a refusal also counts at the shop's other countries
    (digikey.ca for digikey.com), a "reached" doesn't: it was seen on that one site."""
    host, known = host_of(url), shops()
    for h in sorted(known, key=len, reverse=True):
        if host == h or host.endswith("." + h): return host, known[h]
    for h, v in known.items():
        if not v.get("reached") and h.split(".")[0] in host.split(".")[:-1]: return host, v
    return host, None

def buy_module():
    """buy.py beside this file, reading the same state dir: the caps and the month's spend are its to say."""
    os.environ["HIVE_BUY_HOME"] = str(BUYS.parent)
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import buy
    return buy

def fit(o):
    """Why `hive buy` can't take this order as it stands, every reason; [] when it fits. The same caps `hive buy ask` refuses on."""
    why, amount, cur = [], o.get("amount"), str(o.get("currency") or "usd")
    if not Path(__file__).resolve().with_name("buy.py").exists(): return [f"{CMD} buy isn't installed here"]
    if not amount: why.append("no total on it")
    else:
        b = buy_module(); cap = round(b.cap_usd() * 100); month = round(b.month_cap_usd() * 100)
        if amount > b.LINK_MAX_MINOR: why.append(f"over the {fmt(b.LINK_MAX_MINOR, cur)} Link lets an agent pay at once, whatever the cap is: the person pays there")
        elif amount > cap: why.append(f"over the {fmt(cap, cur)} cap a purchase")
        elif b.month_spent() + amount > month: why.append(f"over what is left of this month's {fmt(month, cur)} cap")
        if short_of(o): why.append(f"its price is {short_of(o)}, not all in")
    host, seen = shop_of(o.get("url"))
    if not seen: why.append(f"nobody has tried {host or 'the shop'} in the {CMD} buy record browser: load one page there with --dry, then {CMD} order shop")
    elif not seen.get("reached"): why.append(f"the shop refuses the browser ({seen.get('said')}, {seen.get('at')}): the person pays there")
    rules = rules_of(o.get("url"))
    if rules and rules["verdict"] == "NO": why.append(f"{' '.join(str(rules.get('why') or 'its own rules bar us').split())[:200]}, read {rules['at']}: the person pays there")
    return why

def fit_line(o):
    why = fit(o)
    if why: return f"{CMD} buy: can't take it: " + "; ".join(why)
    unread = "" if rules_of(o.get("url")) else f". The shop's own rules were not checked in the last {RULES_DAYS} days: read its robots.txt first"
    return f"{CMD} buy: fits: ask for it with {CMD} buy ask instead of a hand-paid cart" + unread

def charged_of(o):
    """What the person's card was charged against the card's total: "charged the same", "charged US$39.10 (US$1.50 more)"; "" when not known."""
    try: paid = int(o["charged"])
    except (KeyError, TypeError, ValueError): return ""
    cur = str(o.get("currency") or "usd"); pcur = str(o.get("charged_currency") or cur)
    try: gap = paid - int(o.get("amount")) if pcur == cur else None
    except (TypeError, ValueError): gap = None
    if gap == 0: return "charged the same"
    return f"charged {fmt(paid, pcur)}" + ("" if gap is None else f" ({fmt(abs(gap), cur)} {'more' if gap > 0 else 'less'})")

def card(o):
    """One card as the dashboard gets it. The link is checked again: the ledger is a file any agent can write."""
    cur = str(o.get("currency") or "usd")
    try: total = fmt(int(o.get("amount")), cur)
    except (TypeError, ValueError): total = ""
    if total and short_of(o): total += " " + short_of(o)   # the price beside the shop's name must not read as what the card will be charged
    if charged_of(o): total = ", ".join(x for x in (total, charged_of(o)) if x)
    url = str(o.get("url") or "")
    try:
        with contextlib.redirect_stderr(io.StringIO()): url = link(url) if url else ""   # a bad link is dropped quietly: `view`'s output is read by the page
    except SystemExit: url = ""
    items = o.get("items") if isinstance(o.get("items"), list) else []
    state = str(o.get("state") or ""); over = ended(o)
    words = "not ordered" if over and state in UNPLACED and not o.get("test") else WORDS.get(state, state or "unknown")
    if o.get("test"): words = "test run"   # nothing was bought: "ordered" on a test reads as a purchase
    t = lambda k, n=200: str(o.get(k) or "")[:n]
    return {"id": o["id"], "shop": t("shop"), "items": [str(i)[:200] for i in items[:50]], "total": total, "why": t("why", 500),
            "state": state, "state_words": words, "over": over, "url": url, "source": o.get("source") or "order",
            "host": (urllib.parse.urlsplit(url).hostname or "") if url else "", "tracking": t("tracking"), "receipt": t("receipt", 500), "need_by": t("need_by", 10),
            "note": t("note", 500), "thread": t("thread"), "agent": t("agent"), "created": o.get("created"), "updated": o.get("updated"),
            "history": [{"state": h["state"], "at": h["at"]} for h in o["history"][-20:]], "test": bool(o.get("test"))}

def cards():
    return sorted((card(o) for o in {**buys(), **orders()}.values()), key=lambda c: str(c["updated"] or ""), reverse=True)

def line(c): return f"{c['id']}  {c['state_words']:<15} {c['total']:>12}  {c['shop']}: {', '.join(c['items'])}"

BOARD = Path(env("ORDER_BOARD") or HOME / "board.jsonl")
SHOPLINK = re.compile(r"https://[^\s)<>\]\"'`*]*(?:amazon\.|jlcpcb\.com|lcsc\.com|mouser\.|digikey\.|tinytapeout\.com/prepurchase|aliexpress\.|bestbuy\.|bhphotovideo\.|/cart\b|/checkout\b|/dp/)[^\s)<>\]\"'`*]*", re.I)
SHOPS = [("jlcpcb.", "JLCPCB"), ("lcsc.", "LCSC"), ("amazon.ca", "Amazon.ca"), ("amazon.com", "Amazon"), ("mouser.", "Mouser"),
         ("digikey.", "DigiKey"), ("aliexpress.", "AliExpress"), ("bestbuy.", "Best Buy"), ("bhphotovideo.", "B&H"), ("tinytapeout.", "Tiny Tapeout")]
NAMED = [(re.compile(r"\bJLC(?:PCB)?\b"), "https://cart.jlcpcb.com/shopcart/cart"), (re.compile(r"\bLCSC\b"), "https://www.lcsc.com/cart")]
AMT = re.compile(r"(?:(?:CA|US|C|A)\s?)?[$€£]\s?(\d[\d,]*(?:\.\d\d)?)(?:\s?(?:USD|CAD)\b)?|\b(\d[\d,]*\.\d\d)\b(?:\s?(?:USD|CAD)\b)?")
NOT_ITEM = re.compile(r"^(?:item|items|subtotal|total|hst.*|gst.*|tax.*|shipping.*|-+|:?-+:?)$", re.I)

def amt(m): return (m.group(1) or m.group(2)).replace(",", "")

def said_currency(t):
    """The currency an amount names itself ("US$5", "US $5", "5.00 USD"), or None: a bare $ names none."""
    return "usd" if re.search(r"^US\s?\$|USD$", t) else "cad" if re.search(r"^CA?\s?\$|CAD$", t) else None

def board_post(pid):
    try:
        with open(BOARD, encoding="utf-8", errors="replace") as fh:
            for ln in fh:
                if pid in ln:
                    p = json.loads(ln)
                    if p.get("id") == pid: return p
    except (OSError, ValueError): pass
    die(f"--from-post: no post {pid} on the board")

def rows(text):
    """Cells of CSV lines inside ``` blocks and of markdown table lines, header first per table."""
    import csv
    out, block = [], False
    for ln in text.splitlines():
        t = ln.strip()
        if t.startswith("```"): block = not block; continue
        if t.startswith("|") and t.endswith("|"): out.append([c.strip(" *") for c in t.strip("|").split("|")])
        elif block and "," in t:
            try: out.append([c.strip() for c in next(csv.reader([t]))])
            except (csv.Error, StopIteration): pass
    return out

def from_post(p):
    """Fields guessed from the post's text: {shop, url, items, total, currency, thread, why, state}."""
    text = p.get("text") or ""
    f = {"thread": p.get("thread"), "state": "waiting",
         "why": f"From post {p.get('id')} by {p.get('from')} (filled by {CMD} order new --from-post)."}
    links = [u.rstrip(".,;:!?") for u in SHOPLINK.findall(text)]
    carts = [u for u in links if re.search(r"/cart|/checkout", u, re.I)]
    url = (carts or links or [None])[0]
    if not url:
        url = next((u for r, u in NAMED if r.search(text)), None)
    if url:
        f["url"] = url
        host = (urllib.parse.urlsplit(url).hostname or "").lower()
        f["shop"] = next((n for k, n in SHOPS if k in host), re.sub(r"^www\.", "", host))
        f["currency"] = "cad" if host.endswith(".ca") or "CA$" in text else "eur" if "€" in text else "gbp" if "£" in text else "usd"
    rs = rows(text)
    items, total, said = [], None, ""   # said: the total as the post wrote it
    for r in rs:
        if not r or not r[0]: continue
        if r[0].strip(" *").lower() == "total":
            m = next((AMT.search(c) for c in r[1:] if AMT.search(c)), None)
            if m: total, said = amt(m), m.group(0)
        elif not NOT_ITEM.match(r[0].strip(" *")) and any(AMT.search(c) for c in r[1:]):
            items.append(r[0].strip(" *"))
    if not items:
        for ln in text.splitlines():
            m = re.match(r"^\s*(?:\d+[.)]|[-*])\s+(.+)$", ln)
            if m and AMT.search(m.group(1)) and SHOPLINK.search(m.group(1)):
                items.append(re.sub(r"[\s:]*https?://\S+", "", m.group(1)).strip(" :*"))
    if items: f["items"] = items[:50]
    if total is None:
        m = re.search(r"(?:\btotal\b|\bcomes to\b)[^$€£\d\n]{0,40}?(?=(?:(?:CA|US|C|A)\s?)?[$€£]\s?\d|\d[\d,]*\.\d\d\s?(?:USD|CAD)\b)", text, re.I)
        m = m and AMT.search(text, m.end())
        if m: total, said = amt(m), m.group(0)
    if total is None:
        for i, r in enumerate(rs):
            if r and r[-1].strip(" *").lower() == "total":
                col = []
                for q in rs[i + 1:]:
                    if len(q) != len(r) or (q[0] or "").strip(" *").lower() == "total": break
                    m = AMT.search(q[-1])
                    if m: col.append((float(amt(m)), m.group(0)))
                if col: total, said = f"{sum(v for v, _ in col):.2f}", col[0][1] if len({said_currency(t) for _, t in col}) == 1 else ""; break
    if total is None:
        prices = {amt(m): m.group(0) for m in AMT.finditer(text)}
        if len(prices) == 1: total, said = prices.popitem()
    if total: f["total"] = total
    f["said"] = said_currency(said)
    if f["said"] and "currency" in f: f["currency"] = f["said"]   # a .ca shop's cart can be in US dollars
    return f

def cmd_new(a):
    if a.from_post:
        got = from_post(board_post(clean(a.from_post, "--from-post", 40)))
        if a.currency and a.total is None and got.get("said") and a.currency.lower() != got["said"]:
            die(f"--currency {a.currency}: the post gives its total in {got['said'].upper()}. Leave --currency out, or pass --total in {a.currency.upper()} too")
        for k in ("shop", "url", "total", "currency", "thread", "why", "state"):
            if getattr(a, k) is None and got.get(k) is not None: setattr(a, k, got[k])
        if a.item is None and got.get("items"): a.item = got["items"]
        print(json.dumps({k: getattr(a, k) for k in ("shop", "url", "total", "currency", "thread", "state", "why")} | {"items": a.item}, ensure_ascii=False, indent=1), file=sys.stderr)
        missing = [f"--{k}" for k in ("shop", "url", "total", "item") if getattr(a, k) is None]
        if missing: die(f"--from-post couldn't tell {', '.join(missing)} from post {a.from_post}: pass {'it' if len(missing) == 1 else 'them'} yourself")
        if a.dry: return
    missing = [f"--{k}" for k in ("shop", "url", "total", "why", "item") if getattr(a, k) is None]
    if missing: die(f"new needs {', '.join(missing)} (or --from-post POSTID)")
    a.currency = a.currency or "usd"; a.state = a.state or "drafted"
    cur = a.currency.lower()
    if cur not in CURRENCIES: die(f"--currency: one of {', '.join(sorted(CURRENCIES))}")
    if len(a.item) > 50: die("more than 50 --item lines: put the rest on the shop's page")
    ev = {"id": "ord_" + secrets.token_hex(5), "shop": clean(a.shop, "--shop", 120), "items": [clean(i, "--item") for i in a.item],
          "amount": money(a.total, cur), "currency": cur, "why": clean(a.why, "--why", 500), "url": link(a.url), "state": a.state,
          "agent": env("NAME") or ""}
    if a.thread: ev["thread"] = clean(a.thread, "--thread", 80)
    if a.need_by: ev["need_by"] = need_by(a.need_by)
    if a.dry: print(json.dumps(ev, ensure_ascii=False, indent=1)); return   # --dry records nothing, with or without --from-post
    if a.parts is not None:
        if a.state in ("arrived", "stocked"): die("--parts: add the card first, then move it to arrived")
        keep_parts(ev["id"], parts_text(a.parts))
    record(ev); print(ev["id"]); short_warn(ev)
    if ev["state"] in UNPLACED: print(fit_line(ev), file=sys.stderr)
    if ev.get("need_by"): late_warn(ev)

def cmd_move(a):
    o = get(a.id)
    if o.get("source") == "buy": die(f"{o['id']} is an {CMD} buy record: its state follows {CMD} buy (done, cancel)")
    ev = {"id": o["id"], "state": a.state}
    if a.total is not None: ev["amount"] = money(a.total, str(o.get("currency") or "usd"))
    if a.charged is None and a.charged_currency: die("--charged-currency goes with --charged")
    if a.charged is not None:
        if a.state in UNPLACED: die(f"--charged: nothing is charged while a card is {a.state}; move it to ordered")
        ev["charged_currency"] = a.charged_currency or str(o.get("currency") or "usd"); ev["charged"] = money(a.charged, ev["charged_currency"])
    if a.url is not None: ev["url"] = link(a.url)
    if a.tracking is not None: ev["tracking"] = clean(a.tracking, "--tracking", 120)
    if a.receipt is not None: ev["receipt"] = receipt(a.receipt)
    if a.note is not None: ev["note"] = clean(a.note, "--note", 500)
    if a.why is not None: ev["why"] = clean(a.why, "--why", 500)   # the card's own words went stale: same state, new text
    if a.need_by is not None: ev["need_by"] = need_by(a.need_by)
    if a.parts is not None: keep_parts(o["id"], parts_text(a.parts))
    record(ev)
    if a.state == "arrived": stock_it(o["id"])
    print(line(card(get(o["id"]))))
    if a.total is not None or a.why is not None: short_warn(get(o["id"]))
    if a.need_by: late_warn(card(get(o["id"])))
    if a.state == "ordered" and "charged" not in get(o["id"]):
        print(f"{CMD} order: what was the card really charged? Read the receipt or ask the person, then: {CMD} order move {o['id']} ordered --charged X", file=sys.stderr)

def cmd_list(a):
    cs = [c for c in cards() if a.all or not c["over"]]   # a Link test-mode buy moved no money: finished, not open
    if a.json: print(json.dumps(cs, ensure_ascii=False)); return
    print("\n".join(line(c) for c in cs) if cs else "no open orders" + ("" if a.all else " (--all shows finished ones)"))

def cmd_fit(a):
    """Read only: each order not placed yet (one with ID), and whether `hive buy` could take it."""
    st = {a.id: get(a.id)} if a.id else orders()
    todo = [o for o in st.values() if a.id or (o.get("state") in UNPLACED and (a.all or not ended(o)))]
    if a.id and todo[0].get("source") == "buy": die(f"{todo[0]['id']} is an {CMD} buy record already")
    for o in todo: print(f"{o['id']}  {card(o)['total'] or 'no total':>12}  {o.get('shop')}\n    {fit_line(o)}")
    if not todo: print("no order is waiting")

def cmd_shop(a):
    host = clean(a.host, "HOST", 120).lower()
    if not re.fullmatch(r"(?:[a-z0-9-]+\.)+[a-z]{2,}", host): die("HOST: the shop's own name, like digikey.ca")
    host = host.removeprefix("www.")
    known = {**shops(), host: {"reached": a.met == "reached", "said": clean(a.said, "WHAT-IT-SHOWED", 200), "at": today().isoformat()}}
    MET.parent.mkdir(parents=True, exist_ok=True)
    tmp = MET.with_name(f".{MET.name}.{os.getpid()}"); tmp.write_text(json.dumps(known, indent=1, ensure_ascii=False) + "\n"); os.replace(tmp, MET)
    print(f"{host}: {a.met}, {today()}")

def cmd_show(a): print(json.dumps(card(get(a.id)), indent=1, ensure_ascii=False))

def cmd_view(a):
    """Read only, for the dashboard."""
    cs = cards()
    print(json.dumps({"orders": cs[:SHOWN], "more": max(0, len(cs) - SHOWN)}, ensure_ascii=False))

def main(argv=None):
    ap = argparse.ArgumentParser(prog=f"{CMD} order", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    n = sp.add_parser("new")
    for f in ("--shop", "--total", "--url", "--why"): n.add_argument(f)
    n.add_argument("--item", action="append")
    n.add_argument("--currency"); n.add_argument("--thread"); n.add_argument("--parts"); n.add_argument("--need-by")
    n.add_argument("--from-post"); n.add_argument("--dry", action="store_true")
    n.add_argument("--state", choices=list(STATES)); n.set_defaults(fn=cmd_new)
    m = sp.add_parser("move")
    m.add_argument("id"); m.add_argument("state", choices=list(STATES))
    for f in ("--total", "--charged", "--url", "--tracking", "--receipt", "--note", "--why", "--parts", "--need-by"): m.add_argument(f)
    m.add_argument("--charged-currency", choices=list(CURRENCIES))
    m.set_defaults(fn=cmd_move)
    l = sp.add_parser("list"); l.add_argument("--all", action="store_true"); l.add_argument("--json", action="store_true"); l.set_defaults(fn=cmd_list)
    f = sp.add_parser("fit"); f.add_argument("id", nargs="?"); f.add_argument("--all", action="store_true"); f.set_defaults(fn=cmd_fit)
    k = sp.add_parser("shop"); k.add_argument("host"); k.add_argument("met", choices=["reached", "refused"]); k.add_argument("said"); k.set_defaults(fn=cmd_shop)
    s = sp.add_parser("show"); s.add_argument("id"); s.set_defaults(fn=cmd_show)
    v = sp.add_parser("view"); v.add_argument("--json", action="store_true"); v.set_defaults(fn=cmd_view)
    a = ap.parse_args(argv)
    a.fn(a)

if __name__ == "__main__":
    main()
