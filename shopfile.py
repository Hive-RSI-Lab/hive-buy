"""Shop files: what a boxed buy may do at one shop. An agent names a shop, products and quantities, and nothing else; every step the
browser takes comes from shops.d/NAME.json, which this module reads and checks whole. Anything it doesn't know is refused.

  name      what the owner reads in Link and on the board     url   where the shop lives (https, on one of its hosts)
  hosts     the exact host names the shop's own pages use     pay_host  the payment frame's host, or null
  currency  three letters                                     max_total optional: the largest quote this file allows
  product   {id: a pattern the whole id must match, url: the product page with {id} in it, max_qty}
  steps     {fill: run once per product ({id}, {qty} and {url} are put in), price: from the cart to the final total, pay: the card}
  place     the order button     confirm  what only the page after an order shows     cart, sums   where to read the cart and the sums

Only shops that sell their own goods get a file: on a marketplace a stranger writes the title the owner reads when they approve."""
import json, os, re, stat, urllib.parse
from pathlib import Path

DIR = Path(__file__).resolve().parent / "shops.d"
NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,40}")
ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")          # what any product id must look like, before the shop's own pattern
HOST = re.compile(r"(?=.{4,253}\Z)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{0,61}[a-z0-9]")
KINDS = {"goto", "click", "fill", "type", "select", "check", "uncheck", "press", "wait", "waitFor", "expect", "shot"}
EXTRA = {"value", "in", "on", "optional"}                    # in: the frame or frames around it; on: what a press goes to
TOKEN = re.compile(r"\$[A-Za-z_]+(?:\.[A-Za-z_0-9]+)*")
CARD = re.compile(r"\$card\.(?:number|cvc|exp|exp_month|exp_year|name|billing_address\.[a-z_0-9]+)")
CONTACT = re.compile(r"\$contact\.(?:email|phone|name|first_name|last_name|address\.(?:line1|line2|city|state|state_name|postal_code|country))")
HOLE = re.compile(r"\{([a-z]+)\}")
MAX_LINES = 20


class ShopError(ValueError):
    """Why a shop file, a product or a quantity is refused, in words for the asking agent."""


def _bad(why):
    raise ShopError(why)


def _text(v, what, most=300):
    if not isinstance(v, str) or not v.strip() or len(v) > most or any(ord(c) < 32 or ord(c) == 127 for c in v):
        _bad(f"{what} must be a short line of text")
    return v


def _keys(d, what, need, may=()):
    if not isinstance(d, dict):
        _bad(f"{what} must be an object")
    gone, more = sorted(set(need) - set(d)), sorted(set(d) - set(need) - set(may))
    if gone:
        _bad(f"{what} has no {', '.join(gone)}")
    if more:
        _bad(f"{what} has keys this version doesn't know: {', '.join(more)[:120]}")


def _regex(v, what):
    _text(v, what)
    try:
        return re.compile(v)
    except re.error as e:
        _bad(f"{what} isn't a pattern Python can read ({e})")


def _cents(v, what):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 < v < 1e6 or abs(v * 100 - round(v * 100)) > 1e-6:
        _bad(f"{what} must be an amount of money")
    return round(v * 100)


def on_hosts(url, hosts):
    """An https address whose host is exactly one of these, on the usual port, with no login in it."""
    try:
        u = urllib.parse.urlsplit(url)
        return (u.scheme == "https" and u.hostname in hosts and u.port in (None, 443) and "@" not in u.netloc
                and not re.search(r"[\\\s]", url))
    except ValueError:
        return False


def _steps(steps, what, hosts, holes=(), card=False):
    if not isinstance(steps, list) or not 1 <= len(steps) <= 80:
        _bad(f"{what} must be a list of 1 to 80 steps")
    for n, s in enumerate(steps, 1):
        w = f"{what} step {n}"
        if not isinstance(s, dict):
            _bad(f"{w} must be an object")
        kind = sorted(KINDS & set(s))
        if len(kind) != 1:
            _bad(f"{w} needs exactly one of {', '.join(sorted(KINDS))}")
        _keys(s, w, kind, EXTRA)
        for k, v in [(k, x) for k, v in s.items() for x in (v if k == "in" and isinstance(v, list) and 1 <= len(v) <= 4 else [v])]:
            if k == "optional" and v is True and kind[0] in ("click", "check"):
                continue
            if k in ("wait", "optional"):
                if isinstance(v, bool) or not isinstance(v, int) or not 1 <= v <= 60000 or (k == "optional" and kind[0] not in ("click", "check")):
                    _bad(f"{w}: {k} is a whole number of milliseconds, at most 60000" + (" (or true), on a click or a check only" if k == "optional" else ""))
            else:
                _text(v, f"{w}: {k}")
                bad = [h for h in HOLE.findall(v) if h not in holes]
                if bad and k in ("goto", "value"):
                    _bad(f"{w}: {{{bad[0]}}} can't be put in here")
                for t in TOKEN.findall(v) if k == "value" else ():
                    if not (CONTACT.fullmatch(t) or (card and CARD.fullmatch(t))):
                        _bad(f"{w}: {t} may not be used there")
                if k != "value" and re.search(r"\$(?:card|contact)\b", v):
                    _bad(f"{w}: only a value may hold $card or $contact")
        if "goto" in s and s["goto"] != "{url}" and not on_hosts(HOLE.sub("1", s["goto"]), hosts):
            _bad(f"{w}: the address isn't on the shop's hosts")
        if "goto" in s and "{" in s["goto"].split("//", 1)[-1].split("/", 1)[0] and s["goto"] != "{url}":
            _bad(f"{w}: a host name can't be put together from a product")


def _cell(v, what, attr=False):
    """Where one value sits inside a cart row: a selector, or {sel, attr, match}."""
    v = {"sel": v} if isinstance(v, str) else v
    _keys(v, what, ["sel"], ["attr", "match"])
    _text(v["sel"], what)
    if "attr" in v and not re.fullmatch(r"[a-z][a-z0-9-]{0,40}", str(v["attr"])):
        _bad(f"{what}: attr is an attribute's name")
    if "match" in v and _regex(v["match"], f"{what} match").groups != 1:
        _bad(f"{what}: match needs exactly one ( ) group")
    return dict(v)


def check(d, name):
    """The shop file's own contents, checked whole; returns it with every cart cell in one shape."""
    _keys(d, "the shop file", ["name", "url", "hosts", "pay_host", "currency", "product", "steps", "place", "confirm", "cart", "sums"],
          ["max_total", "note"])
    _text(d["name"], "name", 60)
    hosts = d["hosts"]
    if not isinstance(hosts, list) or not 1 <= len(hosts) <= 8 or not all(isinstance(h, str) and HOST.fullmatch(h) for h in hosts):
        _bad("hosts must be 1 to 8 plain host names in small letters")
    if d["pay_host"] is not None and not (isinstance(d["pay_host"], str) and HOST.fullmatch(d["pay_host"])):
        _bad("pay_host must be one plain host name, or null")
    if not on_hosts(_text(d["url"], "url"), hosts):
        _bad("url isn't on the shop's hosts")
    if not isinstance(d["currency"], str) or not re.fullmatch(r"[a-z]{3}", d["currency"]):
        _bad("currency must be three small letters")
    if "max_total" in d:
        _cents(d["max_total"], "max_total")
    p = d["product"]
    _keys(p, "product", ["id", "url", "max_qty"])
    _regex(p["id"], "product id")
    if isinstance(p["max_qty"], bool) or not isinstance(p["max_qty"], int) or not 1 <= p["max_qty"] <= 10000:
        _bad("product max_qty must be a whole number from 1 to 10000")
    _text(p["url"], "product url")
    if HOLE.findall(p["url"]).count("id") != 1 or len(HOLE.findall(p["url"])) != 1 or "{" in p["url"].split("//", 1)[-1].split("/", 1)[0] \
            or not on_hosts(p["url"].replace("{id}", "1"), hosts):
        _bad("product url must be an address on the shop's hosts with {id} once in its path")
    st = d["steps"]
    _keys(st, "steps", ["fill", "price", "pay"])
    _steps(st["fill"], "fill", hosts, ("id", "qty", "url"))
    _steps(st["price"], "price", hosts)
    _steps(st["pay"], "pay", hosts, card=True)
    if not any("{url}" == s.get("goto") or "{id}" in json.dumps(s) for s in st["fill"]):
        _bad("the fill steps never open the product")
    if not any("{qty}" in s.get("value", "") for s in st["fill"]) and p["max_qty"] != 1:
        _bad("the fill steps never set {qty}, so max_qty must be 1")
    _text(d["place"], "place")
    _text(d["confirm"], "confirm")
    c = d["cart"]
    _keys(c, "cart", ["row", "id", "qty", "title", "price", "price_is"])
    if c["price_is"] not in ("unit", "line"):
        _bad('cart price_is must be "unit" or "line"')
    cart = {"row": _text(c["row"], "cart row"), "price_is": c["price_is"], **{k: _cell(c[k], f"cart {k}") for k in ("id", "qty", "title", "price")}}
    s = d["sums"]
    _keys(s, "sums", ["shipping", "tax", "total"])
    for k in s:
        _text(s[k], f"sums {k}")
    if s["total"] == "included" or s["shipping"] == "included":
        _bad('only tax may be "included"')
    return {**d, "cart": cart, "key": name}


def names(folder=None):
    d = Path(folder or DIR)
    return sorted(p.stem for p in d.glob("*.json") if NAME.fullmatch(p.stem)) if d.is_dir() else []


def load(name, folder=None):
    """One shop by its file's exact name. A link, or a file somebody else may write, isn't read."""
    d = Path(folder or DIR)
    if not isinstance(name, str) or not NAME.fullmatch(name) or name not in names(d):
        _bad(f"no shop file {str(name)[:40]!r}. Shops with one: {', '.join(names(d)) or 'none yet'}. For any other shop use an order "
             "(hive order new): the owner places it")
    try:
        fd = os.open(d / f"{name}.json", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    except OSError as e:
        _bad(f"the shop file {name} can't be read ({e.strerror})")
    with os.fdopen(fd, "rb") as f:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_uid not in (0, os.getuid()) or st.st_mode & 0o002:
            _bad(f"the shop file {name} must be a plain file only its owner can write")
        raw = f.read(65537)
    if len(raw) > 65536:
        _bad(f"the shop file {name} is over 64 KB")
    try:
        return check(json.loads(raw), name)
    except (ValueError, RecursionError) as e:
        _bad(f"shop file {name}: {e}")


def items(shop, asked):
    """["ID:QTY", ...] as [{id, qty, url}], each checked against the shop file before anything opens."""
    if not isinstance(asked, (list, tuple)) or not 1 <= len(asked) <= MAX_LINES:
        _bad(f"name 1 to {MAX_LINES} products, each as ID:QTY")
    out, p = [], shop["product"]
    for a in asked:
        pid, colon, qty = str(a).rpartition(":")
        if not colon or not ID.fullmatch(pid) or not re.fullmatch(p["id"], pid):
            _bad(f"{str(a)[:80]!r} isn't a product id {shop['name']} uses, followed by :QTY")
        if not re.fullmatch(r"[1-9][0-9]{0,4}", qty) or int(qty) > p["max_qty"]:
            _bad(f"the quantity for {pid} must be a whole number from 1 to {p['max_qty']}")
        if any(pid.lower() == o["id"].lower() for o in out):
            _bad(f"{pid} is named twice: put it in one line")
        out.append({"id": pid, "qty": int(qty), "url": p["url"].replace("{id}", urllib.parse.quote(pid, safe=""))})
    return out


def _put(step, it):
    def one(v, web):
        vals = {"id": urllib.parse.quote(it["id"], safe="") if web else it["id"], "qty": str(it["qty"]), "url": it["url"]}
        return HOLE.sub(lambda m: vals.get(m[1], m[0]), v)
    return {k: one(v, k == "goto") if isinstance(v, str) else v for k, v in step.items()}


def steps(shop, its, part):
    """The recorder's whole list of steps. part: "quote" stops at the final total, "button" goes on to the order button (a practice
    run), "order" presses it. All three read the cart and the total before the card."""
    st = shop["steps"]
    out = [_put(s, it) for it in its for s in st["fill"]] + [dict(s) for s in st["price"]]
    out.append({"read": True})
    if part == "quote":
        return out
    if part not in ("button", "order"):
        raise ValueError(part)
    out += [dict(s) for s in st["pay"]] + [{"place": shop["place"]}]
    return out + ([{"waitFor": shop["confirm"]}, {"shot": "receipt"}] if part == "order" else [])


def rules(shop, its):
    """What the recorder holds the browser to (its --shop file)."""
    return {"v": 1, "hosts": shop["hosts"], "pay_host": shop["pay_host"], "cart": shop["cart"], "sums": shop["sums"],
            "confirm": shop["confirm"], "want": [{"id": i["id"], "qty": i["qty"]} for i in its]}
