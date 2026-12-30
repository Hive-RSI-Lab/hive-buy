#!/usr/bin/env python3
"""hive buy's Link completion callback (Link's approve screen shown over the chat): when the dashboard
has an outside name, every spend request carries --completion-callback-url https://NAME/?linkback=1&t=THREAD and a fresh --nonce,
so Link's approve screen, opened as a pop-up, comes back to the dashboard. No outside name, or a bad one: no callback flags at all."""
import json, os, re, subprocess, sys, tempfile, urllib.parse
from pathlib import Path

CORE = Path(__file__).resolve().parent
ASK = ["ask", "--thread", "t9", "--merchant", "Test Shop", "--url", "https://shop.example/item", "--item", "Test part",
       "--amount", "12.34", "--shipping", "2.00", "--tax", "0.34", "--why", "A test purchase so the callback path is exercised end to end.", "--test"]

def creates_with(web=None, host=None):
    tmp = Path(tempfile.mkdtemp(prefix="buycb-")); fake = tmp / "fake"; fake.mkdir(); state = tmp / "h2"; state.mkdir()
    stub = tmp / "h2stub"; stub.write_text("#!/bin/sh\ncat >/dev/null\necho posted\n"); stub.chmod(0o755)
    if web is not None: (state / "web.json").write_text(json.dumps(web))
    env = {**os.environ, "HIVE_CMD": "hive", "HIVE_LINK_CLI": str(CORE / "testdata" / "fake_link_cli.py"), "HIVE_BUY_MEMINFO": str(CORE / "testdata" / "meminfo"), "HIVE_BUY_HOME": str(state), "HIVE_BIN": str(stub),
           "FAKE_LINK_DIR": str(fake), "HIVE_NAME": "tester", "HIVE_BUY_NOWATCH": "1"}
    env.pop("HIVE_BUY_CALLBACK_HOST", None); env.pop("H2_BUY_CALLBACK_HOST", None)
    if host is not None: env["HIVE_BUY_CALLBACK_HOST"] = host
    p = subprocess.run([sys.executable, "-I", str(CORE / "buy.py"), *ASK], env=env, capture_output=True, text=True)
    assert p.returncode == 0, p.stdout + p.stderr
    return [a for a in (json.loads(l) for l in (fake / "argv.jsonl").read_text().splitlines()) if a[:2] == ["spend-request", "create"]]

def opt(a, k): return a[a.index(k) + 1] if k in a else None

# the name starting with the hive's command (hive.) is preferred over the other outside names
c = creates_with(web={"outside": {"sites": {"dash.example.org": {}, "hive.example.org": {}}}})[-1]
u = urllib.parse.urlsplit(opt(c, "--completion-callback-url"))
assert (u.scheme, u.netloc, u.path) == ("https", "hive.example.org", "/"), u
assert urllib.parse.parse_qs(u.query) == {"linkback": ["1"], "t": ["t9"]}, u.query
n1 = opt(c, "--nonce"); assert re.fullmatch(r"[0-9a-f]{64}", n1 or ""), n1
assert "--request-approval" in c, "the push to the Link app still goes out"
n2 = opt(creates_with(web={"outside": {"sites": {"hive.example.org": {}}}})[-1], "--nonce")
assert n2 != n1, "a fresh nonce per request"

# no web.json, a web.json with no outside names, or a malformed name: no callback, as before
# web.json's own form: a list of names
c = creates_with(web={"outside": {"sites": ["dash.example.org", "hive.example.org"]}})[-1]
assert urllib.parse.urlsplit(opt(c, "--completion-callback-url")).netloc == "hive.example.org", c

for kw in ({}, {"web": {"outside": {}}}, {"web": {"outside": {"sites": "hive.example.org"}}}, {"web": {"outside": {"sites": ["bad host/x"]}}},
           {"host": "evil.example/x?y="}, {"host": ""}):
    c = creates_with(**kw)[-1]
    assert "--completion-callback-url" not in c and "--nonce" not in c, (kw, c)

# the override wins over web.json
c = creates_with(web={"outside": {"sites": {"hive.example.org": {}}}}, host="dash.example.net")[-1]
assert urllib.parse.urlsplit(opt(c, "--completion-callback-url")).netloc == "dash.example.net"
print("test_buy_callback: ok")
