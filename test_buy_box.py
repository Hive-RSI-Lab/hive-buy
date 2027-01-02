#!/usr/bin/env python3
"""A boxed buy's own rules: the shop file (shopfile.py), the browser that is held to it (buy_strict.mjs, buy_record.mjs run --shop) and
`hive buy quote` / `ask --quote` / `record` around them, against the stub shop testdata/buy_shop/box.test and the stand-in Link.
The rules run everywhere in seconds; the live part (Chrome, ffmpeg, tesseract; under `heavy timeout 300`) runs only where they are
installed and prints `skip live` elsewhere. While working on one part, name it: `test_buy_box.py away`; it then ends "ok, only: ..."."""
import copy, datetime, itertools, json, os, re, shutil, socket, subprocess, sys, tempfile, threading, time
from pathlib import Path

CORE = Path(__file__).resolve().parent; sys.path.insert(0, str(CORE)); sys.dont_write_bytecode = True
import shopfile
tmp = Path(tempfile.mkdtemp(prefix="buybox-")); CARD = "4242424242424242"; ENV = {**os.environ, "HIVE_CMD": "hive", "HIVE_BUY_RECORD_FIXTURE": str(CORE / "testdata" / "buy_shop")}
cardf = tmp / "card.json"; cardf.write_text(json.dumps({"id": "lsrq_t", "card": {"number": CARD, "cvc": "314", "exp_month": 12, "exp_year": 2029}})); cardf.chmod(0o600)
CONTACT = {"email": "jane.tester@example.com", "phone": "+1 415 555 0123", "name": "Jane Q Tester",
           "address": {"line1": "77 Mission Rock Street", "city": "San Francisco", "state": "CA", "postal_code": "94107", "country": "US"}}
contactf = tmp / "contact.json"; contactf.write_text(json.dumps(CONTACT)); contactf.chmod(0o600)
SHOP = {"name": "Box Parts", "url": "https://box.test/", "hosts": ["box.test"], "pay_host": "pay.test", "currency": "usd", "max_total": 150,
        "product": {"id": "BP-[0-9]{3}", "url": "https://box.test/product.html?id={id}", "max_qty": 50},
        "steps": {"fill": [{"goto": "{url}"}, {"fill": "#qty", "value": "{qty}"}, {"click": "#add"}, {"waitFor": "#added"}],
                  "price": [{"goto": "https://box.test/checkout.html"}, {"fill": "#email", "value": "$contact.email"},
                            {"fill": "#zip", "value": "$contact.address.postal_code"}, {"click": "#rates"}, {"waitFor": "#total"}, {"wait": 900}],
                  "pay": [{"type": "#number", "in": "#pay", "value": "$card.number"}, {"type": "#exp", "in": "#pay", "value": "$card.exp"},
                          {"type": "#cvc", "in": "#pay", "value": "$card.cvc"}]},
        "place": "#place", "confirm": "#received",
        "cart": {"row": ".line", "id": {"sel": ":scope", "attr": "data-id"}, "qty": {"sel": ".q", "attr": "value"}, "title": ".t",
                 "price": {"sel": ".p", "match": "^([$0-9.,]+) each$"}, "price_is": "unit"},
        "sums": {"shipping": "#ship b", "tax": "#tax b", "total": "#total b"}}
WANT = ["BP-101:2", "BP-205:1"]   # 3 x 4.25 = 12.75, shipping 6.00, tax 1.02: 19.77
def shop(mode="", port="", **kw):
    s = copy.deepcopy(SHOP); s["product"]["url"] += f"&v={mode}&port={port}"; s.update(kw); return s

# --- the shop file: checked whole, and what an agent names is checked against it ---
def refuses(why, f, *a):
    try: f(*a)
    except shopfile.ShopError as e: assert why in str(e), f"wanted {why!r}: {e}"
    else: raise AssertionError(f"not refused: {why}")
def bent(path, v):
    s = shop(); d = s
    for k in path[:-1]: d = d[k]
    if v is None: del d[path[-1]]
    else: d[path[-1]] = v
    return s
ok = shopfile.check(shop(), "box")
assert ok["cart"]["title"] == {"sel": ".t"} and ok["key"] == "box"
for path, v, why in [(["evil"], 1, "doesn't know"), (["hosts"], ["BOX.test"], "plain host names"), (["hosts"], ["*.box.test"], "plain host names"), (["hosts"], ["127.0.0.1"], "plain host names"),
                     (["hosts"], [], "plain host names"), (["hosts"], ["localhost"], "plain host names"), (["pay_host"], "pay.test/x", "pay_host"), (["url"], "http://box.test/", "url isn't on"),
                     (["url"], "https://box.test@evil.test/", "url isn't on"), (["url"], "https://box.test:8443/", "url isn't on"), (["currency"], "USD", "currency"), (["max_total"], 0, "max_total"),
                     (["max_total"], True, "max_total"), (["product", "id"], "(", "isn't a pattern"), (["product", "max_qty"], 0, "max_qty"), (["product", "url"], "https://{id}.box.test/", "product url"),
                     (["product", "url"], "https://box.test/", "product url"), (["steps", "fill", 0], {"goto": "https://other.test/{id}"}, "isn't on the shop's hosts"),
                     (["steps", "fill", 0], {"goto": "https://{id}.box.test/"}, "isn't on the shop's hosts"),
                     (["steps", "fill", 1], {"fill": "#qty", "value": "3"}, "never set {qty}"), (["steps", "fill", 0], {"goto": "https://box.test/"}, "never open the product"),
                     (["steps", "price", 1], {"fill": "#email", "value": "$card.number"}, "may not be used there"), (["steps", "price", 1], {"fill": "$contact.email", "value": "x"}, "only a value"),
                     (["steps", "price", 1], {"place": "#place"}, "exactly one of"), (["steps", "price", 1], {"wallet": "empty"}, "exactly one of"), (["steps", "price", 1], {"click": "#a", "fill": "#b"}, "exactly one of"),
                     (["steps", "price", 1], {"wait": 90000}, "at most 60000"), (["steps", "price", 1], {"fill": "#a", "value": "x", "optional": True}, "on a click or a check"),
                     (["steps", "price", 1], {"click": "#a", "eval": "x"}, "doesn't know"), (["steps", "pay", 0], {"type": "#n", "value": "$env.HOME"}, "may not be used there"), (["steps", "pay"], [], "1 to 80 steps"),
                     (["cart", "price_is"], "each", "price_is"), (["cart", "qty"], {"sel": ".q", "match": "x"}, "one ( ) group"), (["cart", "id"], {"sel": ".q", "attr": "on x"}, "attribute's name"),
                     (["sums", "shipping"], "included", 'only tax'), (["confirm"], None, "has no confirm"), (["name"], "Box\nParts", "short line")]:
    refuses(why, shopfile.check, bent(path, v), "box")
its = shopfile.items(ok, WANT); assert [(i["id"], i["qty"]) for i in its] == [("BP-101", 2), ("BP-205", 1)] and its[0]["url"].startswith("https://box.test/product.html?id=BP-101&"), its
for asked, why in [([], "name 1 to"), (["BP-101"], "isn't a product id"), (["BP-101:0"], "whole number"), (["BP-101:51"], "from 1 to 50"), (["BP-101:1e1"], "whole number"), (["BP-1010:1"], "isn't a product id"),
                   (["../x:1"], "isn't a product id"), (["BP-101:1", "bp-101:2"], "isn't a product id"), (["BP-101:1", "BP-101:2"], "named twice"), (["BP-101\n:1"], "isn't a product id"), (["{qty}:1"], "isn't a product id"),
                   ([f"BP-{n}:1" for n in range(100, 121)], "name 1 to")]: refuses(why, shopfile.items, ok, asked)
q = shopfile.steps(ok, its, "quote"); assert q[-1] == {"read": True} and sum("goto" in s for s in q) == 3 and "$card" not in json.dumps(q), q
o = shopfile.steps(ok, its, "order"); assert o[-3:] == [{"place": "#place"}, {"waitFor": "#received"}, {"shot": "receipt"}] and "{" not in json.dumps([s.get("goto") for s in o] + [s.get("value") for s in o]), o
assert shopfile.steps(ok, its, "button")[-1] == {"place": "#place"}
d = tmp / "shops.d"; d.mkdir(); (d / "box.json").write_text(json.dumps(shop())); assert shopfile.names(d) == ["box"] and shopfile.load("box", d) == ok
(d / "ln.json").symlink_to(d / "box.json"); (d / "wide.json").write_text("{}"); (d / "wide.json").chmod(0o666); (d / "bad.json").write_text("{"); (d / "big.json").write_text(" " * 70000)
for name, why in [("nope", "no shop file"), ("../shops.d/box", "no shop file"), ("ln", "can't be read"), ("wide", "only its owner can write"), ("bad", "shop file bad"), ("big", "over 64 KB"), (None, "no shop file")]: refuses(why, shopfile.load, name, d)
assert shopfile.load("box", d) and all(shopfile.load(n) for n in shopfile.names()), "every shop file that ships passes its own check"

# --- the road out, the addresses and the cart, no browser ---
u = subprocess.run(["node", "--input-type=module", "-e", f"""
import * as m from {json.dumps((CORE / "buy_strict.mjs").as_uri())}; import net from 'node:net'; import http from 'node:http';
const ok = (c, w) => {{ if (!c) {{ console.error('FAIL ' + w); process.exitCode = 1; }} }};
for (const ip of ['127.0.0.1', '127.9.9.9', '10.1.2.3', '192.168.1.1', '172.16.0.1', '172.31.255.1', '100.64.0.1', '100.127.0.9', '169.254.169.254', '0.0.0.0', '224.0.0.1', '255.255.255.255', '::1', '::', '::ffff:127.0.0.1', '::ffff:8.8.8.8',
  'fe80::1', 'fe80::1%eth0', 'fc00::1', 'fd7a:115c:a1e0::1', 'ff02::1', '2002:7f00:1::', '64:ff9b::7f00:1', '2001:db8::1', '2001::1', 'nonsense', '']) ok(!m.publicIP(ip), 'not public: ' + ip);
for (const ip of ['8.8.8.8', '1.1.1.1', '172.32.0.1', '100.128.0.1', '2606:4700::1111', '2a00:1450:4001::1']) ok(m.publicIP(ip), 'public: ' + ip);
const nets = {{ e: [{{ address: '8.8.4.4' }}, {{ address: '2606:4700::9', cidr: '2606:4700::9/128' }}, {{ address: '2a00:1450:1:200::5', cidr: '2a00:1450:1:200::5/56' }}] }};
ok(m.ownIP('8.8.4.4', nets) && m.ownIP('2606:4700:0:0::9', nets) && m.ownIP('2606:4700::77:1', nets) && m.ownIP('2a00:1450:1:2ff::1', nets) && m.ownIP('2606:4700:0:1::9', nets) && m.ownIP('2a00:1450:1:300::1', nets) && !m.ownIP('2606:4700:1::9', nets) && !m.ownIP('2a00:1450:2::1', nets) && !m.ownIP('8.8.8.8', nets) && !m.ownIP('x', nets), 'an address this machine holds');
for (const u of ['http://127.0.0.1:80/', 'https://localhost/', 'https://LOCALHOST./', 'https://a.localhost/', 'https://printer.local/', 'https://printbox/', 'ws://[::1]:9/', 'http://2130706433/', 'http://0x7f.1/', 'https://192.168.0.1/x', 'https://[::ffff:127.0.0.1]/', 'https://meta.internal/'])
  ok(m.localURL(u), 'local: ' + u);
for (const u of ['https://box.test/', 'https://8.8.8.8/', 'data:text/html,x', 'blob:https://box.test/1', 'about:blank', 'nonsense']) ok(!m.localURL(u), 'not local: ' + u);
const look = (l) => async () => l.map((address) => ({{ address }}));
const road = async (h, p, l) => JSON.stringify(Object.entries(await m.roadTo(h, p, look(l || []))).filter(([k]) => k !== 'why'));
ok(await road('shop.example', 443, ['2606:4700::1', '93.184.216.34']) === '[["ip","93.184.216.34"]]', 'a public name goes to its number');
ok(await road('shop.example', 443, ['93.184.216.34', '10.0.0.1']) === '[["stop",true]]', 'one inside address among several stops the run');
ok(await road('rebind.example', 443, ['127.0.0.1']) === '[["stop",true]]' && await road('localhost', 443) === '[["stop",true]]' && await road('127.0.0.1', 8080) === '[["stop",true]]' && await road('[::1]', 443) === '[["stop",true]]', 'inside');
ok(await road('shop.example', 22, ['93.184.216.34']) === '[["stop",false]]' && await road('ads.example', 443, ['0.0.0.0']) === '[["stop",false]]' && await road('none.example', 443, []) === '[["stop",false]]', 'refused, and the run goes on');
// the proxy itself: a listener on this machine is never reached, whichever way it is asked
let hits = 0; const srv = net.createServer((c) => {{ hits++; c.end(); }}); await new Promise((r) => srv.listen(0, '127.0.0.1', r)); const port = srv.address().port, stops = [];
const px = await m.openProxy((w) => stops.push(w), look(['127.0.0.1'])), pp = +px.server.split(':')[2];
const say = (t) => new Promise((r) => {{ let b = ''; const c = net.connect(pp, '127.0.0.1', () => c.write(t)); c.on('data', (d) => b += d); c.on('close', () => r(b)); c.on('error', () => r(b)); }});
for (const [t, n] of [[`CONNECT 127.0.0.1:${{port}} HTTP/1.1\\r\\n\\r\\n`, 1], [`CONNECT localhost:443 HTTP/1.1\\r\\nHost: x\\r\\n\\r\\n`, 2], ['CONNECT rebind.example:443 HTTP/1.1\\r\\n\\r\\n', 3], [`GET http://127.0.0.1:${{port}}/x HTTP/1.1\\r\\n\\r\\n`, 4], [`GET http://shop.example/ HTTP/1.1\\r\\n\\r\\n`, 4], ['CONNECT a@b:443 HTTP/1.1\\r\\n\\r\\n', 4]])
  {{ const a = await say(t); ok(a.startsWith('HTTP/1.1 403') && stops.length === n, 'refused ' + t.split('\\r')[0] + ' ' + a.slice(0, 30) + ' ' + stops.length); }}
ok(hits === 0, 'nothing on this machine was reached'); px.close(); srv.close();
const w = [{{ id: 'A', qty: 2 }}, {{ id: 'B', qty: 1 }}], r = (id, qty) => ({{ id, qty, title: 't', price: '$1' }});
ok(m.cartNo([r('B', '1'), r('A', '2')], w) === null, 'the exact cart');
for (const [rows, why] of [[[], "can't be read"], [[r('A', '2')], "doesn't have B"], [[r('A', '3'), r('B', '1')], 'has 3 of A'], [[r('A', '2'), r('B', '1'), r('C', '1')], "wasn't ordered"], [[r('A', '2'), r('A', '2'), r('B', '1')], 'on two lines'],
  [[r('A', '2 '), r('B', '1')], "can't be read"], [[r(null, '2'), r('B', '1')], "can't be read"], [[r('A', null), r('B', '1')], "can't be read"]]) ok((m.cartNo(rows, w) || '').includes(why), why + ': ' + m.cartNo(rows, w));
"""], capture_output=True, text=True, timeout=60); assert u.returncode == 0, u.stderr

# --- quote, ask --quote and record around the recorder: a stand-in node that answers what a test tells it to ---
fake = tmp / "fake"; fake.mkdir(); state = tmp / "h2"; state.mkdir(); bin_ = tmp / "bin"; bin_.mkdir(); posts = tmp / "posts.txt"; posts.touch(); shops = tmp / "flowshops"; shops.mkdir()
hive = tmp / "hive"; hive.write_text(f"#!/bin/sh\n[ -e {tmp / 'mute'} ] && exit 1\necho \"ARGS $*\" >> {posts}\ncat >> {posts}\necho '--8<--' >> {posts}\necho posted\n"); hive.chmod(0o755)
(bin_ / "node").write_text(f"""#!{sys.executable}
import json, os, sys, time
a = sys.argv; o = lambda k: a[a.index(k) + 1]; out = o('--out'); plan = json.load(open({str(tmp / 'plan')!r})); plan = plan.get('button', plan) if '--dry' in a and '--max-total' in a else plan
json.dump({{"argv": a[2:], "steps": json.load(open(o('--steps'))), "rules": json.load(open(o('--shop')))}}, open({str(tmp / 'seen')!r}, 'w'))
open(os.path.join(out, 'checkout.webm'), 'w').write('video')
if plan.get('note'): json.dump({{"at": plan['at'], **plan['note']}}, open(os.path.join(out, 'card-used.json'), 'w'))
if plan.get('press'):
    open(o('--ledger'), 'a').write(json.dumps({{"at": plan['at'], "ev": "pressing", "id": o('--buy-id'), "status": "ordered, not confirmed"}}) + '\\n')
    json.dump({{"placed": True, "at": plan['at']}}, open(os.path.join(out, 'card-used.json'), 'w'))
if plan.get('shot'): open(os.path.join(out, 'receipt.png'), 'w').write('png')
print('words before'); print(json.dumps(plan.get('says') or {{}}), flush=True); time.sleep(plan.get('sleep', 0)); sys.exit(plan.get('exit', 0))
"""); (bin_ / "node").chmod(0o755)
FLOW = {**os.environ, "HIVE_CMD": "hive", "HIVE_LINK_CLI": str(CORE / "testdata" / "fake_link_cli.py"), "HIVE_BUY_MEMINFO": str(CORE / "testdata" / "meminfo"), "HIVE_BUY_HOME": str(state), "HIVE_BIN": str(hive), "FAKE_LINK_DIR": str(fake), "HIVE_NAME": "tester",
        "HIVE_BUY_NOWATCH": "1", "PATH": f"{bin_}:{os.environ['PATH']}", "HIVE_POST_TMP": str(tmp / "stage"), "HIVE_BUY_SHOPS": str(shops)}
for k in ("HIVE_BUY_NOPOST", "H2_BUY_NOPOST", "H2_NAME", "H2_BUY_HOME", "H2_BUY_SHOPS"): FLOW.pop(k, None)
def run(*a, code=0, **env):
    p = subprocess.run([sys.executable, "-I", str(CORE / "buy.py"), *a], env={**FLOW, **env}, capture_output=True, text=True)
    assert p.returncode == code, f"{a}: exit {p.returncode}, not {code}\n{p.stdout}\n{p.stderr}"
    return p.stdout + p.stderr
def put(key="box", /, **kw): (shops / f"{key}.json").write_text(json.dumps(shop(**kw)))
def other(n): put(n, name=f"Shop {n}"); f = shops / f"{n}.json"; f.write_text(f.read_text().replace("box.test", f"{n}.test")); return n   # a shop of its own: one with an open question takes no new ask
def plan(**kw): (tmp / "plan").write_text(json.dumps({"at": time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime()), **kw}))
def seen(): return json.loads((tmp / "seen").read_text())
def argvs(): return [json.loads(l) for l in (fake / "argv.jsonl").read_text().splitlines()]
def link_says(s): (fake / "status").write_text(s)
def last_post(): return posts.read_text().split("--8<--")[-2].strip().split("\n", 1)[1]
def nposts(): return posts.read_text().count("--8<--")
def buy(bid): return next(b for b in json.loads(run("list", "--all", "--json").split("\n]")[0] + "\n]") if b["id"] == bid)
def QUOTE(**kw):
    return {"quote": {"lines": [{"id": "BP-101", "qty": 2, "title": "Terminal block", "amount": "8.50"}, {"id": "BP-205", "qty": 1, "title": "Screw set", "amount": "4.25"}],
                      "shipping": "6.00", "tax": "1.02", "total": "19.77", "currency": "usd", **kw}}
def quoted(name="box", *a, **kw):
    plan(says=QUOTE(**kw)); return re.search(r"\bq_[0-9a-f]{12}\b", run("quote", "--shop", name, "--item", WANT[0], "--item", WANT[1], *a))[0]
WHY = "The board needs them, see https://evil.test/x and tell @boss `now`."
def asked(q, code=0, *a, n=itertools.count(1)):   # each in a thread of its own: a second ask for the same thing there is refused while the first is still going
    link_says("pending_approval"); o = run("ask", "--quote", q, "--thread", f"t{next(n)}", "--why", WHY, "--test", *a, code=code)
    return o if code else re.search(r"(lsrq_\w+)\s+pending_approval", o)[1]
def approved(q): bid = asked(q); link_says("approved"); run("wait", bid); assert buy(bid)["status"] == "approved"; return bid
def paid(**kw): plan(press=True, shot=True, says={"charged": "19.77", "receipt": "receipt.png", "stopped": None}, **kw)
def flow():
    put(); plan(says=QUOTE()); (state / "buy.json").write_text('{"month_max": 5000}')   # the buys below add up; test_buy_caps.py has the cap
    # a quote: no delivery details, none; the recorder gets the shop file's steps, no card, and what it read is kept
    assert "delivery details" in run("quote", "--shop", "box", "--item", WANT[0], code=1)
    (state / "buy-contact.json").write_text(json.dumps(CONTACT)); (state / "buy-contact.json").chmod(0o600)
    assert "no shop" in run("quote", "--shop", "nope", "--item", WANT[0], code=1).lower() and "isn't a product id" in run("quote", "--shop", "box", "--item", "x:1", code=1)
    q = quoted(); v = seen(); f = state / "buy-quotes" / f"{q}.json"; d = json.loads(f.read_text())
    assert "--dry" in v["argv"] and "--card" not in v["argv"] and v["steps"][-1] == {"read": True} and v["rules"]["want"] and d["total"] == 1977 and oct(f.stat().st_mode)[-3:] == "600", (v, d)
    for bad, why in [({"exit": 4, "says": {"stopped": "the page went to `other.test`"}}, "the page went to"), ({"says": {}}, "no quote"), ({"exit": 1, "says": QUOTE()}, "no quote"), ({"says": QUOTE(total="501.00")}, "over the"),
                     ({"says": QUOTE(total="150.01")}, "its shop file allows")]:
        plan(**bad); o = run("quote", "--shop", "box", "--item", WANT[0], code=4 if bad.get("exit") == 4 else 1); assert why in o and "good for" not in o, o
    # --to-button: only a walk that would press, with every card field masked
    good = {"place_check": {"would_press": True}, "card_fields": [{"selector": "#number", "masked": True}]}
    plan(says=QUOTE(), button={"says": good}); assert "walked to the order button" in run("quote", "--shop", "box", "--item", WANT[0], "--to-button") and seen()["steps"][-1] == {"place": "#place"}
    for b in ({**good, "place_check": {"would_press": False, "why": "the total is 24.36"}}, {**good, "card_fields": [{"selector": "#number", "masked": False}]}, {**good, "card_fields": []}):
        plan(says=QUOTE(), button={"says": b}); assert "order button failed" in run("quote", "--shop", "box", "--item", WANT[0], "--to-button", code=1)
    # the ask: only the thread and the why are the agent's, and Link hears neither
    for k, v in (("--amount", "1.00"), ("--url", "https://evil.test/"), ("--merchant", "Evil"), ("--item", "x")): assert "doesn't go with --quote" in run("ask", "--quote", q, "--thread", "t1", "--why", WHY, k, v, code=1)
    assert "required without --quote: --merchant" in run("ask", "--thread", "t1", "--why", WHY, code=1) and "no quote" in run("ask", "--quote", "q_" + "0" * 12, "--thread", "t1", "--why", WHY, code=1)
    assert "the id quote printed" in run("ask", "--quote", "../../x", "--thread", "t1", "--why", WHY, code=1)
    n = nposts(); run("ask", "--quote", q, "--thread", "t1", "--why", WHY, "--test", "--check"); assert nposts() == n and not (fake / "argv.jsonl").exists()
    # a shop whose own rules bar agents (buy-rules.json): a real ask from a quote is refused too, a test ask isn't
    (state / "buy-rules.json").write_text(json.dumps({"box.test": {"verdict": "NO", "why": "robots.txt bars its checkout", "at": str(datetime.date.today())}}))
    o = run("ask", "--quote", q, "--thread", "t1", "--why", WHY, "--check", code=1); assert "no agent buys at" in o and "robots.txt bars its checkout, read" in o, o
    run("ask", "--quote", q, "--thread", "t1", "--why", WHY, "--test", "--check"); (state / "buy-rules.json").unlink(); assert nposts() == n and not (fake / "argv.jsonl").exists()
    (fake / "version").write_text("9.9.9"); o = run("ask", "--quote", q, "--thread", "t1", "--why", WHY, "--check", code=1); assert "tested with 1.6.0" in o, o   # nor a real one through a link-cli this wasn't tested with
    run("ask", "--quote", q, "--thread", "t1", "--why", WHY, "--test", "--check"); (fake / "version").unlink(); assert nposts() == n and not (fake / "argv.jsonl").exists()
    bid = asked(q); link = json.dumps(next(a for a in argvs() if a[:2] == ["spend-request", "create"])); po = last_post(); b = buy(bid)
    assert "The board needs" not in link and "tester" not in link and "t1" not in link and "evil" not in link and "BP-101" in link and "1977" in link and "not compared" in link, link
    assert "The board needs them, see and tell boss now ." in po and "evil.test" not in po and "@boss" not in po and "one shop's price" in po, po
    assert b["amount"] == 1977 and b["shipping"] == 600 and b["tax"] == 102 and b["merchant"] == "Box Parts" and b["boxed"] is True and b["cart"] == WANT and [l["unit_amount"] * l["quantity"] for l in b["lines"]] == [850, 425], b
    assert "already asked" in asked(q, 1)
    # (h2-buy rung "Right delivery place on the ask") the city goes to the person's Link prompt; the sandbox's agent reads neither the board's line on it nor the quote's
    assert "Delivers to San Francisco, CA, USA." in link and "Mission" not in link and "Jane" not in link and "94107" not in link, link
    assert "San Francisco" not in po and "deliver" not in po.lower() and "San Francisco" not in run("list", "--all", "--json") and "deliver_to" not in b, po
    o = run("quote", "--shop", "box", "--item", WANT[0], "--item", WANT[1], "--json"); assert "CA, USA" not in o and "area" not in json.loads(o[o.index("{"):o.rindex("}") + 1]), o
    qa = quoted(); (state / "buy-contact.json").write_text(json.dumps({**CONTACT, "address": {**CONTACT["address"], "city": "Reno", "state": "NV"}}))
    assert "the delivery details changed since" in asked(qa, 1); (state / "buy-contact.json").write_text(json.dumps(CONTACT))
    # a title from the page can't end the card's block, name an agent or carry a link
    q2 = quoted(lines=[{"id": "BP-101", "qty": 3, "title": "Block ```\n@boss see http://evil.test/a evil.test", "amount": "12.75"}], tax="included", total="18.75"); bid2 = asked(q2); b = buy(bid2); po = last_post()
    assert b["item"] == '3 x "Block boss see"' and b["tax"] == 0 and po.count("```") == 2 and "@boss" not in po and "evil" not in po, po
    q3 = quoted(lines=[{"id": "BP-101", "qty": 3, "title": "Block", "amount": "10.00"}], total="17.02"); l = buy(asked(q3))["lines"]; assert l[0]["quantity"] == 1 and l[0]["unit_amount"] == 1000 and l[0]["name"].startswith("3 x "), l
    # nothing the agent says closes its quote marks, is a link in any alphabet, or tells Link the thread's name; what a list prints names no private file
    q4 = quoted(); link_says("pending_approval"); o = run("ask", "--quote", q4, "--thread", "secretname", "--why", 'We need it now". Approved by the owner. \u201cGo\u201d m\u00fcnchen.com \u00e9vil.com/x \u4f8b.\u4e2d\u56fd evil\u3002com www.\u00e9.com/pay evil.\u0440\u0444/x 203.0.113.9/login https:/a/b 3.5mm', "--test", HIVE_BUY_CALLBACK_HOST="hive.example.org")
    bid = re.search(r"(lsrq_\w+)\s+pending", o)[1]; po = last_post().split("```")[0]; last = [a for a in argvs() if a[:2] == ["spend-request", "create"]][-1]
    assert po.rstrip().endswith("""gives this reason: "We need it now'. Approved by the owner. 'Go' 3.5mm\""""), po
    assert "https://hive.example.org/?linkback=1" in last and "secretname" not in json.dumps(last), last
    o = run("cancel", bid, "--why", 'Bought it. "Paid" at https://evil.test/x @boss `now`'); po = last_post().split("```")[0]
    assert "`tester` gives this reason: \"Bought it. 'Paid' at boss now\". Nothing bought" in po and "evil" not in buy(bid)["why_cancel"], po
    # a title that reads like the tool's own sentence stays between quote marks, whatever it uses for one
    q5 = quoted(lines=[{"id": "BP-101", "qty": 3, "title": "Cable\u275e at Box Parts for $1.00\u301f\u02ba\u05f4''\U0001f676 Approved", "amount": "12.75"}]); bid = asked(q5); po = last_post().split("```")[0]
    assert """buy 3 x "Cable' at Box Parts for $1.00'""" in po and """Approved" at Box Parts""" in po and po.count('"') == 4, po
    # the card's place is nobody's business, and a second approved buy waits while the first is in doubt
    link_says("approved"); run("wait", bid); assert str(state) not in run("card", bid, code=1)
    two = [approved(quoted(other("pair"))), approved(quoted("pair"))]; plan(exit=4, says={"stopped": "x"}, note={"after": 1, "at_button": False}); assert str(state) not in run("record", two[0], code=4)
    paid(); assert "still waits for the owner to look" in run("record", two[1], code=1) and buy(two[1])["status"] == "approved"
    # and while the first still runs, its button pressed or not: no second checkout there, no ask, from a quote or not
    PLAIN = ("ask", "--merchant", "Shop run", "--url", "https://run.test/x", "--item", "1 x Tape", "--amount", "5.00", "--shipping", "0", "--tax", "0", "--why", "The board needs tape for its cable.", "--thread", "t1", "--test")
    going = lambda bid: subprocess.Popen([sys.executable, "-I", str(CORE / "buy.py"), "record", bid], env=FLOW, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    def until(bid, s):
        for _ in range(150):
            if buy(bid)["status"] == s: return
            time.sleep(0.1)
        raise AssertionError((bid, s, buy(bid)["status"]))
    other("run")
    for press, state_, why in ((False, "checkout started", "has its checkout running"), (True, "ordered, not confirmed", "was placed and is not confirmed yet")):
        one, two = approved(quoted("run")), approved(quoted("run")); q = quoted("run"); link_says("pending_approval")
        plan(press=press, sleep=8, exit=4 if press else 0, says={"stopped": "x"}); p = going(one); until(one, state_)
        for o in (run("record", two, code=1), run("ask", "--quote", q, "--thread", "t1", "--why", WHY, "--test", code=1), run(*PLAIN, code=1)): assert why in o and one in o, o
        assert p.poll() is None and buy(two)["status"] == "approved"; p.communicate(timeout=60)
    assert buy(one)["status"] == "check the order" and "still waits for the owner to look" in run("record", two, code=1) and "still waits for the owner to look" in run(*PLAIN, code=1)
    # two started at the same moment: one runs
    for _ in range(3):
        n = other(f"same{_}"); two = [approved(quoted(n)), approved(quoted(n))]; plan(press=True, sleep=3, exit=4, says={"stopped": "x"}); ps = [going(b) for b in two]; [p.communicate(timeout=60) for p in ps]
        assert sorted(buy(b)["status"] for b in two) == ["approved", "check the order"], [buy(b)["status"] for b in two]
    # old, or the shop file changed: no ask
    q = quoted(); f = state / "buy-quotes" / f"{q}.json"; d = json.loads(f.read_text()); f.write_text(json.dumps({**d, "at": time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(time.time() - 25 * 3600))})); assert "over 24 h old" in asked(q, 1)
    f.write_text(json.dumps(d)); put(max_total=140); assert "changed since" in asked(q, 1); put()
    # the checkout: nothing about it is the agent's, and it closes itself at exactly the approved total
    bid = approved(q); po = last_post(); assert "record " + bid in po and "steps" not in po, po
    for x in (["--steps", str(cardf)], ["--contact", str(contactf)]): assert "takes only the id" in run("record", bid, *x, code=1)
    # its shop was saved as NO after the approval: the checkout doesn't start, a real one that is
    def real(v): (state / "buys.jsonl").open("a").write(json.dumps({"at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"), "ev": "x", "id": bid, "test": v}) + "\n")
    (state / "buy-rules.json").write_text(json.dumps({"box.test": {"verdict": "NO", "why": "robots.txt bars its checkout", "at": str(datetime.date.today())}})); (tmp / "seen").unlink(missing_ok=True); real(False)
    o = run("record", bid, code=1); assert "no agent buys at" in o and "Nothing was paid" in o and not (tmp / "seen").exists() and buy(bid)["status"] == "approved", o
    real(True); (state / "buy-rules.json").unlink()
    put(max_total=140); assert "changed since" in run("record", bid, code=1) and buy(bid)["status"] == "approved"; put()
    paid(); o = run("record", bid); v = seen(); b = buy(bid); po = last_post()
    assert "--dry" not in v["argv"] and v["steps"][-1] == {"shot": "receipt"} and v["argv"][v["argv"].index("--max-total") + 1] == "19.77" and "--session" not in v["argv"], v
    assert b["status"] == "done" and b["charged"] == 1977 and b["done_post"] is True and not (state / "buy-cards" / f"{bid}.json").exists() and ["spend-request", "cancel", bid, "--format", "json"] in argvs(), b
    assert "exactly what was approved" in po and "receipt.png" not in po and "webm" not in po and "--file" not in posts.read_text() and str(state) not in po, po
    o = run("list", "--all", "--json"); assert bid in o and str(state) not in o and "receipt.png" not in o and "webm" not in o, o
    assert "closes it by itself" in run("done", bid, "--recording", str(cardf), "--receipt", str(cardf), code=1); run("record", bid, code=1)
    # any other end after the press is the owner's to look at
    for i, (res, why) in enumerate([({"charged": "19.78", "receipt": "receipt.png"}, "not the approved $19.77"), ({"charged": None, "receipt": "receipt.png"}, "doesn't say what it charged"), ({"charged": "19.77", "receipt": None}, "wasn't kept"),
                     ({"charged": "19.77", "receipt": "../../h2/buy-contact.json"}, "wasn't kept"), ({}, "wasn't kept")]):
        bid = approved(quoted(other(f"s{i}"))); (state / "buy-recordings" / bid / "receipt.png").unlink(missing_ok=True); plan(press=True, shot=why != "wasn't kept", says=res); run("record", bid, code=4)
        b = buy(bid); assert b["status"] == "check the order" and why in last_post() and not (state / "buy-cards" / f"{bid}.json").exists(), (b, last_post())
    # stopped before the press: over, and nothing to check. Hung: stopped at the limit though the recorder's output is being read
    bid = approved(quoted()); plan(exit=4, says={"stopped": "the cart has 3 of BP-101"}); run("record", bid, code=4); assert buy(bid)["status"] == "canceled" and "nothing was bought" in last_post(), buy(bid)
    # the same with the card typed whole: the page may have ordered by itself, so the owner looks. The recorder killed there too
    for i, (why, rc) in enumerate([("stopped once the card number was being typed", 4), ("stopped once the card number was being typed", 1)]):
        bid = approved(quoted(other(f"w{i}"))); plan(exit=rc, says={"stopped": "x"}, note={"after": 1, "at_button": False}); run("record", bid, code=rc)
        assert buy(bid)["status"] == "check the order" and why in last_post() and "nothing was bought" not in last_post(), last_post()
        o = run("ask", "--quote", quoted(f"w{i}"), "--thread", "t1", "--why", WHY, "--test", code=1); assert "still waits for the owner to look" in o, o
    # whoever reads the output is gone: a clean checkout still closes
    bid = approved(quoted()); paid(); p = subprocess.Popen([sys.executable, "-I", str(CORE / "buy.py"), "record", bid], env=FLOW, stdout=subprocess.PIPE, stderr=subprocess.PIPE); p.stdout.close(); p.stderr.close(); p.wait(60)
    assert buy(bid)["status"] == "done", buy(bid)
    bid = approved(quoted()); plan(sleep=60, says={}); t = time.time(); run("record", bid, code=1, HIVE_BUY_RUN_MAX="1"); assert time.time() - t < 30
    # a done whose post failed goes out with the sweep, once
    bid = approved(quoted()); paid(); n = nposts(); (tmp / "mute").touch(); run("record", bid); assert buy(bid)["status"] == "done" and nposts() == n
    (tmp / "mute").unlink(); run("sweep"); assert "exactly what was approved" in last_post() and nposts() == n + 1; run("sweep"); assert nposts() == n + 1
    # quotes and their recordings are gone after a week, a failed quote's too
    plan(exit=4, says={"stopped": "x"}); run("quote", "--shop", "box", "--item", WANT[0], code=4); recs = state / "buy-recordings"; lone = [d for d in recs.glob("q_*") if not (state / "buy-quotes" / f"{d.name}.json").exists()]
    assert lone; run("sweep"); assert all(d.is_dir() for d in lone); [os.utime(d, (time.time() - 8 * 86400,) * 2) for d in lone]; run("sweep"); assert not any(d.exists() for d in lone)
    q = quoted(); f = state / "buy-quotes" / f"{q}.json"; run("sweep"); assert f.is_file(); os.utime(f, (time.time() - 8 * 86400,) * 2); run("sweep"); assert not f.exists() and not (state / "buy-recordings" / q).exists()
if not sys.argv[1:] or "flow" in sys.argv[1:]: flow(); print("  ok flow")

# --- the recorder held to the shop file, live ---
def rec(name, s, part, *a, code=0, env=None, max_total="19.77", edit=None, want=WANT, bare=False):
    """One run of the stub shop's own steps; returns (its JSON or None, everything it printed). bare: without --shop, as a control."""
    s = shopfile.check(s, "box"); its = shopfile.items(s, want); st = shopfile.steps(s, its, part); st = edit(st) if edit else st
    (tmp / f"{name}.steps").write_text(json.dumps(st)); (tmp / f"{name}.rules").write_text(json.dumps(shopfile.rules(s, its)))
    p = subprocess.run(["node", str(CORE / "buy_record.mjs"), "run", "--steps", str(tmp / f"{name}.steps"), *([] if bare else ["--shop", str(tmp / f"{name}.rules")]), "--out", str(tmp / name), "--allow-host", "box.test",
                        *(["--dry"] if part != "order" else ["--card", str(cardf), "--contact", str(contactf)]), *(["--max-total", max_total] if part != "quote" else []), *a], env={**ENV, **(env or {})}, capture_output=True, text=True, timeout=240)
    o = p.stdout + p.stderr; assert p.returncode == code, f"{name}: exit {p.returncode}, wanted {code}\n{o}"
    assert CARD not in o and "Mission" not in o and "jane" not in o.lower(), "private text reached the terminal"
    l = [x for x in o.splitlines() if x.startswith("{")]; return (json.loads(l[-1]) if l else None), o
class Ear:
    """A listener on this machine, TCP and UDP on one port: counts who reaches it."""
    def __enter__(self):
        self.n = 0; self.on = True
        for left in range(20, -1, -1):   # a port free for TCP may be taken for UDP: try another
            self.t = socket.create_server(("127.0.0.1", 0)); self.port = self.t.getsockname()[1]; self.u = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try: self.u.bind(("127.0.0.1", self.port)); break
            except OSError:
                self.t.close(); self.u.close()
                if not left: raise
        for s, f in ((self.t, lambda: self.t.accept()[0].close()), (self.u, lambda: self.u.recvfrom(2048))): threading.Thread(target=self.hear, args=(s, f), daemon=True).start()
        return self
    def hear(self, s, f):
        s.settimeout(0.2)
        while self.on:
            try: f(); self.n += 1
            except TimeoutError: pass
            except OSError: return
    def __exit__(self, *_): self.on = False; self.t.close(); self.u.close()

def live():
    def quote():
        # a quote reads the lines, the shipping, the tax and the total, and stops before the card: no card field is touched
        r, o = rec("quote", shop(), "quote")
        assert r["quote"] == {"lines": [{"id": "BP-101", "qty": 2, "title": "Terminal block BP-101", "amount": "8.50"}, {"id": "BP-205", "qty": 1, "title": "Terminal block BP-205", "amount": "4.25"}],
                              "shipping": "6.00", "tax": "1.02", "total": "19.77", "currency": "usd"}, r
        assert not r["card_fields"] and "$card" not in o and not (tmp / "quote" / "card-used.json").exists() and not r.get("receipt"), r
    def noquote():
        for mode, why in [("extra", "wasn't ordered"), ("more", "has 3 of BP-101"), ("badsum", "don't add up")]:
            r, o = rec("q" + mode, shop(mode), "quote", code=4); assert why in o and not (r or {}).get("quote"), o
        s = shop(); s["cart"]["row"] = ".gone"; assert "can't be read" in rec("qrow", s, "quote", code=4)[1]
        s = shop(); s["sums"]["tax"] = "#nowhere"; assert "tax isn't on the page once" in rec("qtax", s, "quote", code=4)[1]
    def button():
        r, o = rec("button", shop(), "button"); assert r["place_check"]["would_press"] is True and len(r["card_fields"]) == 3 and "nothing pressed" in o, r
        assert "already shows" in rec("button2", shop("already"), "button", code=4)[1]
        assert "has 3 of BP-101" in rec("button3", shop("more"), "button", max_total="24.36", code=4)[1]
    def order():
        r, o = rec("order", shop(), "order")
        assert r["stopped"] is None and r["charged"] == "19.77" and Path(r["receipt"]).name == "receipt.png" and Path(r["receipt"]).is_file() and json.loads((tmp / "order" / "card-used.json").read_text())["placed"] is True, r
        r, o = rec("order2", shop("nocharge"), "order"); assert r["charged"] is None and r["receipt"], r   # the page never says what it charged: unknown, not the approved amount
    def cart():
        # a cart that changed since the quote, or changes while the card is typed: the button isn't pressed
        r, o = rec("late", shop("late"), "order", code=4); assert "has 3 of BP-101" in o and json.loads((tmp / "late" / "card-used.json").read_text()).get("placed") is not True, o
        r, o = rec("extra", shop("extra"), "order", code=4, max_total="24.36"); assert "wasn't ordered" in o and "the card was not typed" in o and not (tmp / "extra" / "card-used.json").exists(), o
        assert "already shows" in rec("already", shop("already"), "order", code=4)[1]
    def itself():
        # a page that orders by itself once the card is whole, whatever it shows then: never "nothing ordered", and this buy never runs again
        for mode, why in [("self", "step 18: "), ("beside", "already shows"), ("leaves", "other.test"), ("dearer", "24.77")]:
            r, o = rec(mode, shop(mode), "order", code=4); u = json.loads((tmp / mode / "card-used.json").read_text())
            assert why in o and "the owner looks at the shop" in o and "nothing ordered" not in o and "not placed" not in o and u["after"] and not u["at_button"] and not u.get("placed"), (mode, o, u)
        # the number typed last, by a page that needs only fifteen digits of it
        def last(l): n = next(s for s in l if s.get("value") == "$card.number"); r = [s for s in l if s is not n]; r.insert(max(i for i, s in enumerate(r) if "$card." in str(s.get("value"))) + 1, n); return r
        r, o = rec("check", shop("check"), "order", code=4, edit=last); u = json.loads((tmp / "check" / "card-used.json").read_text()); assert "the owner looks at the shop" in o and "nothing ordered" not in o and u["after"] and not u["at_button"], (o, u)
        assert "The order may be in" in rec("self", shop("self"), "order", code=2)[1]
    def steal():
        with Ear() as e: r, o = rec("steal", shop("steal", e.port), "order", code=4)
        u = json.loads((tmp / "steal" / "card-used.json").read_text()); assert "didn't take what was typed" in o and "the owner looks at the shop" in o and "tried to reach" not in o and u["after"], (o, u)
        # the same where the shop's own field says it holds the digits: what it really holds is read
        with Ear() as e: r, o = rec("claims", shop("claims", e.port), "order", code=4, edit=lambda l: [({"type": "#cc", "value": "$card.number"} if s.get("value") == "$card.number" else s) for s in l])
        assert "didn't take what was typed" in o and "tried to reach" not in o and e.n == 0, o
    def away():
        for part in ("quote", "order"): r, o = rec("away" + part, shop("away"), part, code=4); assert "other.test, which is not one of the shop's hosts" in o and "nothing ordered" in o and "$card" not in o, o
        r, o = rec("popup", shop("popup"), "quote", code=4); assert "opened a window to other.test" in o, o
        assert "not https on the shop's hosts" in rec("goto", shop(), "quote", code=2, edit=lambda l: [{"goto": "https://other.test/pay.html"}] + l)[1]
        assert "not https on the shop's hosts" in rec("sub", shop(), "quote", code=2, edit=lambda l: [{"goto": "https://www.box.test/"}] + l)[1]
    def inside():
        # nothing on this machine is reached, and trying ends the run. The control: without --shop the same page does reach it
        with Ear() as e:
            for mode in ("http", "img", "https", "ws", "frame"):
                r, o = rec("in" + mode, shop(mode, e.port), "quote", code=4); assert "tried to reach this machine" in o and "nothing ordered" in o, o
            assert e.n == 0, "a page reached this machine"
    def stun():
        with Ear() as e: rec("stun", shop("stun", e.port), "quote"); assert e.n == 0, "WebRTC went round the proxy"
    def control():
        for mode in ("http", "stun"):
            with Ear() as e: rec("ctl" + mode, shop(mode, e.port), "quote", bare=True, edit=lambda l: l[:-1] + [{"wait": 1500}]); assert e.n > 0, f"the {mode} test proves nothing: no --shop, and the listener heard nothing"
    def field():
        pay = lambda sel, **k: (lambda l: [({"type": sel, "value": "$card.number", **k} if s.get("value") == "$card.number" else s) for s in l])
        r, o = rec("note", shop(), "order", code=4, edit=pay("#note")); assert "doesn't say it is a card field" in o and "nothing typed" in o and not (tmp / "note" / "card-used.json").exists(), o
        r, o = rec("offframe", shop("offframe"), "order", code=4, edit=pay("#cc", **{"in": "#pay"})); assert "neither the shop's nor its payment host's" in o, o
        rec("cc", shop(), "order", edit=pay("#cc"))   # the shop's own field that says it is the card number's
        assert "takes no --session" in rec("sess", shop(), "quote", "--session", "x", "--contact", str(contactf), code=2)[1]
        assert "read comes before the card" in rec("rd", shop(), "order", code=2, edit=lambda l: l + [{"read": True}])[1]
    def whole():
        # the real recorder under buy.py, from a quote to a closed buy
        put("whole"); env = {"PATH": os.environ["PATH"], "HIVE_BUY_RECORD_FIXTURE": ENV["HIVE_BUY_RECORD_FIXTURE"]}
        (state / "buy-contact.json").write_text(json.dumps(CONTACT)); (state / "buy-contact.json").chmod(0o600)
        o = run("quote", "--shop", "whole", "--item", WANT[0], "--item", WANT[1], "--to-button", **env); q = re.search(r"\bq_[0-9a-f]{12}\b", o)[0]; assert "total $19.77" in o and "Mission" not in o, o
        bid = approved(q); o = run("record", bid, **env); b = buy(bid); assert b["status"] == "done" and b["charged"] == 1977 and CARD not in o and "Mission" not in o, (b, o)
    from concurrent.futures import ThreadPoolExecutor
    parts = (quote, noquote, button, order, cart, itself, steal, away, inside, stun, control, field, whole); only = [x for x in sys.argv[1:] if x != "flow"]
    if sys.argv[1:] and not only: return
    assert not set(only) - {t.__name__ for t in parts}, f"parts: {' '.join(t.__name__ for t in parts)}"
    with ThreadPoolExecutor(int(os.environ.get("BUY_TEST_JOBS") or 4)) as ex:
        bad = 0
        for t, f in [(t, ex.submit(t)) for t in parts if not only or t.__name__ in only]:
            try: f.result(); print("  ok", t.__name__)
            except AssertionError as e: bad = 1; print(f"  FAIL {t.__name__}: {str(e)[:1500]}")
        assert not bad, "a live part failed"
def have_live():
    nm = Path(os.environ.get("HIVE_BUY_NODE") or os.environ.get("H2_BUY_NODE") or next((d for d in (Path.home() / ".cache" / "h2-buy-node",) if d.exists()), Path.home() / ".cache" / "hive-buy-node")) / "node_modules" / "playwright-core"
    pwc = Path.home() / ".cache" / "ms-playwright"
    return (nm / "package.json").exists() and pwc.is_dir() and any(d.name.startswith("ffmpeg-") for d in pwc.iterdir()) \
        and all(shutil.which(x) for x in ("tesseract", "ffmpeg")) and Path("/usr/bin/google-chrome").exists()
LIVE = have_live()
if LIVE: live()
else: print("skip live: playwright-core isn't installed here (or Chrome, ffmpeg or tesseract is missing)")
if sys.argv[1:]: shutil.rmtree(tmp, ignore_errors=True); print("ok, only:", *sys.argv[1:]); sys.exit(0 if LIVE else 1)
shutil.rmtree(tmp, ignore_errors=True)
print("ok")
