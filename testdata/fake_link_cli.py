#!/usr/bin/env python3
"""A stand-in for link-cli in test_buy.py: logs its argv, answers like link-cli --format json (a list), writes a fake card file."""
import json, os, sys
d = os.environ["FAKE_LINK_DIR"]; a = sys.argv[1:]
if a == ["--version"]:   # not logged: the tests count what reaches Link
    v = os.path.join(d, "version"); print(open(v).read() if os.path.exists(v) else "1.6.0"); sys.exit()
open(os.path.join(d, "argv.jsonl"), "a").write(json.dumps(a) + "\n")
def opt(k): return a[a.index(k) + 1] if k in a else None
# an empty file is one a test is writing just now: not answered yet
st = lambda: (open(os.path.join(d, "status")).read().strip() if os.path.exists(os.path.join(d, "status")) else "") or "pending_approval"
def buffer(when):   # a file buffer_create or buffer_retrieve holds the fields that answer carries, as JSON
    f = os.path.join(d, "buffer_" + when); return json.loads(open(f).read()) if os.path.exists(f) else {}
if a[:2] == ["auth", "status"]: print(json.dumps([{"authenticated": not os.path.exists(os.path.join(d, "signed_out"))}]))
elif a[:2] == ["spend-request", "create"]:
    if os.path.exists(os.path.join(d, "no_answer")): sys.exit(0)   # it may have reached Link, but nothing came back
    if int(opt("--amount")) > 50000 or os.path.exists(os.path.join(d, "refuse")): print(json.dumps({"code": "INVALID_INPUT", "message": "too much"})); sys.exit(1)
    print(json.dumps([{"id": "lsrq_test" + str(len(open(os.path.join(d, "argv.jsonl")).readlines())), "status": open(os.path.join(d, "born")).read() if os.path.exists(os.path.join(d, "born")) else "pending_approval",
                       "approval_url": "https://app.link.com/approve/x", "expires_at": "2099-01-01T00:00:00Z", **buffer("create")}]))
elif a[:2] == ["spend-request", "retrieve"]:
    pt = os.path.join(d, "poll_timeouts")  # answer POLLING_TIMEOUT this many times first, as the real one does after --timeout
    left = int(open(pt).read() or 0) if os.path.exists(pt) else 0
    if left > 0:
        open(pt, "w").write(str(left - 1))
        print(json.dumps({"code": "POLLING_TIMEOUT", "message": "Timed out after 600s waiting for a status change"})); sys.exit(1)
    s = st(); out = {"id": a[2], "status": s, **buffer("retrieve")}
    if os.path.exists(os.path.join(d, "nostatus")): del out["status"]   # an answer that says nothing about how it stands
    if s == "requires_action": out["status_details"] = {"requires_action": {"next_action": {"action_url": "https://app.link.com/verify/x"}}}
    nc = os.path.join(d, "no_card")   # so many approved answers carry no card yet: the real link-cli then writes no file and says nothing
    bare = int(open(nc).read() or 0) if os.path.exists(nc) else 0
    if s == "approved" and opt("--output-file") and bare: open(nc, "w").write(str(bare - 1))
    elif s == "approved" and opt("--output-file"):
        f = opt("--output-file")
        if os.path.exists(f): print(json.dumps({"code": "OUTPUT_FILE_EXISTS", "message": "exists"})); sys.exit(1)
        fd = os.open(f, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        os.write(fd, json.dumps({"card": {"number": "4242424242424242", "cvc": "123", "exp_month": 12, "exp_year": 2030}}).encode()); os.close(fd)
        # the real link-cli leaves card out of stdout when it writes the file
    print(json.dumps([out]))
elif a[:2] == ["spend-request", "cancel"]:
    if os.path.exists(os.path.join(d, "cancel_mute")): sys.exit(0)   # nothing came back
    if os.path.exists(os.path.join(d, "cancel_fail")): print(json.dumps({"code": "INVALID_STATE", "message": "cannot cancel"})); sys.exit(1)
    cs = os.path.join(d, "cancel_says")   # what the cancel's answer says instead of canceled; an empty file leaves the status out
    word = open(cs).read() if os.path.exists(cs) else "canceled"
    print(json.dumps([{"id": a[2], **({"status": word} if word else {})}]))
else: print(json.dumps({"code": "UNKNOWN", "message": "fake: " + " ".join(a)})); sys.exit(1)
