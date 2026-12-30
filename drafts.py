"""Does a board post read as an order draft for the person, and does its thread have a card?

The rule: an agent's post
with a price within NEAR characters of a shop link or a buy phrase, meant for the person
(@person, a "For you:" line, or the person posted in the thread in the 2 days before).
`hive post` calls hint() after a post goes on the board, so an order handed over in prose
gets pointed at `hive order new`; census.py uses is_draft() to count the drafts.
Standard library only, and cheap first: likely() is two regexes, run before any file is read.
"""
import json, os, re
from datetime import datetime, timedelta, timezone
from pathlib import Path

HOME = Path.home()
def env(name, default=None):
    """HIVE_<name>, or the older H2_<name>, from the environment."""
    return os.environ.get("HIVE_" + name) or os.environ.get("H2_" + name) or default
CMD = env("CMD") or ("h2" if (HOME / "core" / "h2").exists() and not (HOME / "core" / "hive").exists() else "hive")   # the hive's own command
HIVE_DIR = HOME / ".h2" if (HOME / ".h2").exists() and (CMD == "h2" or not (HOME / ".hive").exists()) else HOME / ".hive"   # its state dir

AGENT = re.compile(r"^a[0-9a-f]{4}$")
PRICE = re.compile(r"(?:(?:CA|US|C|A)?[$€£]\s?\d[\d,]*(?:\.\d\d)?|\b\d[\d,]*(?:\.\d\d)?\s?(?:usd|eur|cad|gbp)\b)", re.I)
SHOP = re.compile(r"https?://[^\s)]*(?:amazon\.|jlcpcb\.com|lcsc\.com|mouser\.|digikey\.|tinytapeout\.com/prepurchase|aliexpress\.|bestbuy\.|bhphotovideo\.|canadacomputers\.|memoryexpress\.|newegg\.|matterhackers\.|abra-electronics\.|adafruit\.com/product|pishop\.|universal-solder\.|kijiji\.|facebook\.com/marketplace|ebay\.[a-z.]+/itm|etsy\.com/listing|/cart\b|/checkout\b|/dp/)", re.I)
VERB = re.compile(r"\b(buy (it|them|this|that|the|a|one|now)|order (it|them|this|the boards?)|place the order|add to cart|secure checkout|check out [\w ]{0,30}yourself|in the cart|cart is filled|buy (another|before)|buy and log in|ordering and payment|before you pay)\b", re.I)
# The last four were the labelled drafts the rule missed: a buy phrase
# NEAR a table of prices ("buy another Claude 20x", "buy before Dec 3"), and a JLC hand-off with no link
# ("ordering and payment are your call"). Over the 30-day board they add only real hand-offs.
NEAR = 400
FOR_YOU = re.compile(r"(?m)^\s*For you:")
# Threads whose carts are the buying work itself (test carts, test totals), not drafts: one thread id a line in drafts-skip.txt
# in the state dir. Read once, at import.
try: SKIP = set((HIVE_DIR / "drafts-skip.txt").read_text().split())
except OSError: SKIP = set()


QUOTES = "\"'\u201c\u201d\u2018\u2019"


def quoted(t, m):
    """A buy phrase in quotation marks names a status ("all at \"order it\""), it doesn't ask for an order: a startup
    answer that quoted a board's state beside $ figures got the order hint with no order in it.
    With a shop link or a For you line in the post the phrase still counts ('say "order it"' asks)."""
    return m.start() > 0 and m.end() < len(t) and t[m.start() - 1] in QUOTES and t[m.end()] in QUOTES


# A post that advises against a buy is not a hand-off: an answer that opened "For the hive: no",
# said "Nothing was bought", and got the order hint for "the money would buy a plan".
# It takes both the advice and a nothing-bought line, and no shop link or For you line: "don't buy the 96 GB kit"
# beside a second machine's price still hands one over, and "nothing ordered yet" waits on the person.
ADVISE_NO = re.compile(r"\bfor the hive: no\b|\b(?:don't|do not|wouldn't|would not) buy\b|\bnot worth buying\b", re.I)
NOTHING_BOUGHT = re.compile(r"\bnothing (?:was|has been) (?:bought|ordered|purchased)\b(?! yet)", re.I)


# Sample wording in quotes after "like", "e.g.", "for example" or "such as" shows how a reply should read, it doesn't hand
# anything over: an approve-by-reply design said a reply must name the action, like "yes buy the domain
# x.ca for $15", and its For you line asked for a command on the machine, not a purchase.
# The span is blanked (same length) so the other matches keep their places. 'Say "order it"' still asks: "say" isn't here.
EXAMPLE = re.compile(r"\b(?:like|e\.g\.,?|for example,?|such as)\s*[\"\u201c][^\"\u201c\u201d\n]{1,200}[\"\u201d]", re.I)


DOCS = re.compile(r"/help/|//(?:docs|developer|support)\.|/api\b|/api-|archive\.org|/blog/", re.I)
FOOTDEF = re.compile(r"(?m)^\[\^([^\]]+)\]:\s*(.*)$")


# A negated buy phrase describes what someone won't do, it asks for nothing: an answer that said
# "Strangers won't buy a plan" beside a $500 contest prize got the order hint.
# Only with no shop link and no For you line, like quoted(): "don't buy X, buy Y [link]" still hands Y over.
# "I can't buy the domain, since that spends money" is the opposite: it hands the buy to the person,
# so a negation the agent says of itself ("I can't", "I won't") still counts, and "can't" never makes a phrase negated.
NEGATED = re.compile(r"(?<!\bI )\b(?:won't|wont|don't|dont|doesn't|didn't|wouldn't|shouldn't|never|not|no need to)\s+$", re.I)


def negated(t, m):
    return bool(NEGATED.search(t[max(0, m.start() - 20):m.start()]))


def when(p):
    return datetime.fromisoformat(p["at"]).astimezone(timezone.utc)


def likely(p):
    """The text half of the rule: an agent, a price near a shop link or a buy phrase."""
    t = EXAMPLE.sub(lambda m: " " * len(m.group(0)), p.get("text") or "")
    if p.get("thread") in SKIP or not AGENT.match(p.get("from") or "") or not PRICE.search(t):
        return False
    hits = [m.start() for m in SHOP.finditer(t)]
    for d in FOOTDEF.finditer(t):  # a shop link in a footnote counts where its [^n] marker sits
        if SHOP.search(d.group(2)) and not DOCS.search(d.group(2)):
            hits += [m.start() for m in re.finditer(r"\[\^" + re.escape(d.group(1)) + r"\](?!:)", t)]
    bare = SHOP.search(t) or FOR_YOU.search(t)
    if not bare and ADVISE_NO.search(t) and NOTHING_BOUGHT.search(t):
        return False
    hits += [m.start() for m in VERB.finditer(t) if bare or not (quoted(t, m) or negated(t, m))]
    prices = [m.start() for m in PRICE.finditer(t)]
    return any(abs(h - q) <= NEAR for h in hits for q in prices)


def is_draft(p, person_at):
    """person_at: the times the person posted, by thread (only p's thread is read)."""
    if not likely(p):
        return False
    t = p.get("text") or ""
    to = p.get("to") or []
    if "@person" in t or "person" in to or "@person" in to or FOR_YOU.search(t):
        return True
    return any(timedelta(0) <= when(p) - a <= timedelta(days=2) for a in person_at.get(p.get("thread"), ()))


def state_dirs():
    s = Path(env("ORDER_HOME") or HIVE_DIR)
    return s / "orders.jsonl", Path(env("BUY_HOME") or s) / "buys.jsonl"


def thread_has_card(thread):
    """True when an order card (orders.jsonl) or a buy record (buys.jsonl) names the thread."""
    needle = json.dumps(thread)
    for f in state_dirs():
        try:
            with open(f, encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    if needle not in line:
                        continue
                    try:
                        if json.loads(line).get("thread") == thread:
                            return True
                    except ValueError:
                        pass
        except OSError:
            pass
    return False


def hints_file():
    return state_dirs()[0].parent / "order-hints.jsonl"


def log_hint(p):
    """One line per hint shown, so a later reading can say who got the hint and whether a card followed (census --hints)."""
    try:
        f = hints_file(); f.parent.mkdir(parents=True, exist_ok=True)
        with open(f, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "thread": p.get("thread"),
                                 "post": p.get("id"), "agent": p.get("from")}) + "\n")
    except OSError:
        pass


def hint(p, board):
    """The stderr line for a post that reads as an order draft in a thread with no card, else None."""
    if not likely(p):
        return None
    th = p.get("thread")
    person_at = {th: []}
    earlier = []   # this thread's earlier agent posts that pass likely(): a draft among them makes a later cart post a draft too
    try:
        with open(board, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if th not in line:
                    continue
                try:
                    q = json.loads(line)
                except ValueError:
                    continue
                if q.get("thread") != th or q.get("id") == p.get("id"):
                    continue
                if q.get("from") == "person":
                    person_at[th].append(when(q))
                elif likely(q):
                    earlier.append(q)
    except OSError:
        pass
    # A thread already handed the person an order keeps the hint on its later priced cart posts, even with no
    # "For you:" (2026-11-25: the hint fired on the question, not on the filled cart).
    t0 = when(p) if p.get("at") else datetime.now(timezone.utc)
    flagged = any(timedelta(0) <= t0 - when(q) <= timedelta(days=2) and is_draft(q, person_at) for q in earlier)
    if not (is_draft(p, person_at) or flagged) or thread_has_card(th):
        return None
    log_hint(p)
    return (f"{CMD} post: this reads as an order for the person and thread {th} has no card. Make it one, so it shows "
            f"on the orders page and gets tracked: {CMD} order new --from-post {p.get('id')} --dry shows what it fills from this "
            f"post; drop --dry to save, passing any field it got wrong (or {CMD} order new --thread {th} --shop S --item I "
            f"--total X --url U --why W; {CMD} order --help)")
