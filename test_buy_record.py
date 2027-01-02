#!/usr/bin/env python3
"""buy_record.mjs (hive buy record) against the dummy shop in testdata/buy_shop: every text field is masked in every frame (the card
iframe included), the recording is OCR'd and a frame with a card number deletes everything, the order button is pressed only at the
approved total, a goto off the merchant or a literal card number in the steps is refused before Chrome starts, and the card number and
CVC never reach the terminal. The refusals, the OCR and total-matching rules and `hive buy record`'s own checks run everywhere in seconds;
the live part (Chrome, ffmpeg, tesseract, about 3 min, six browsers at a time: run it under `heavy timeout 300`) runs only where playwright-core is already
installed (~/.cache/hive-buy-node, HIVE_BUY_NODE) and prints `skip live` elsewhere, such as postland's no-network sandbox.
While working on one part, name it (`test_buy_record.py refused`): only the rules and that part run, in about 1.5 GB, and it ends "ok, only: ...", never a plain ok."""
import json, os, re, shutil, subprocess, sys, tempfile, time
from pathlib import Path

CORE = Path(__file__).resolve().parent; SHOP = CORE / "testdata" / "buy_shop"
tmp = Path(tempfile.mkdtemp(prefix="buyrec-")); CARD = "4242424242424242"; CVC = "314"
cardf = tmp / "card.json"; cardf.write_text(json.dumps({"id": "lsrq_t", "card": {"number": CARD, "cvc": CVC, "exp_month": 12, "exp_year": 2029,
                                                         "billing_address": {"postal_code": "94107"}}})); cardf.chmod(0o600)
ENV = {**os.environ, "HIVE_CMD": "hive", "HIVE_BUY_RECORD_FIXTURE": str(SHOP)}
ENV.pop("HIVE_BUY_BANK_LOOKS", None); ENV.pop("H2_BUY_BANK_LOOKS", None)
# After the order button a run watches 20 s for a bank's check. The test shop's pages do all they do within 2 s, so most parts here watch
# 5 s. The bank-check pages (3ds.html), the whole checkout ("ok") and the run through hive buy keep the full 20 s
SHORT = {"HIVE_BUY_BANK_LOOKS": "10"}
def watch(a): return {} if any(x.endswith(("/ok.json", "/tds.json", "/tdsf.json", "/tdsaway.json", "/tdsnew.json", "/tdshid.json")) for x in a) else SHORT
# the person's contact file (placeholder values): typed only through $contact.* tokens, masked in page text, looked for by the OCR
CONTACT = {"email": "jane.tester@example.com", "phone": "+1 415 555 0123", "name": "Jane Q Tester",
           "address": {"line1": "77 Mission Rock Street", "city": "San Francisco", "state": "CA", "postal_code": "94107", "country": "US"}}
contactf = tmp / "contact.json"; contactf.write_text(json.dumps(CONTACT)); contactf.chmod(0o600)
CSTEPS = [{"goto": "https://checkout.test/contact.html"}, {"fill": "#email", "value": "$contact.email"}, {"fill": "#phone", "value": "$contact.phone"},
          {"fill": "#name", "value": "$contact.name"}, {"fill": "#line1", "value": "$contact.address.line1"},
          {"fill": "#line2", "value": "$contact.address.line2"}, {"fill": "#city", "value": "$contact.address.city"},
          {"select": "#state", "value": "$contact.address.state_name"}, {"fill": "#zip", "value": "$contact.address.postal_code"},
          {"click": "#next"}, {"wait": 300}, {"shot": "side"}]
def private(o): return [v for v in ("jane", "Tester", "Mission", "555 0123", "555-0123", "5550123") if v.lower() in o.lower()]

def rec(*a, code=0, env=None):
    p = subprocess.run(["node", str(CORE / "buy_record.mjs"), *a], env={**ENV, **watch(a), **(env or {})}, capture_output=True, text=True, timeout=240)
    o = p.stdout + p.stderr
    assert p.returncode == code, f"{a[:1]}: exit {p.returncode}, wanted {code}\n{o}"
    assert CARD not in o and " ".join([CARD[i:i + 4] for i in range(0, 16, 4)]) not in o and f'"{CVC}"' not in o and f"={CVC}" not in o, "card reached the terminal"
    return o
def steps(name, l): f = tmp / f"{name}.json"; f.write_text(json.dumps(l)); return str(f)
def res_of(o): return json.loads([l for l in o.splitlines() if l.startswith("{")][-1])
def dryrun(name, l, *a, code=0, max_total="37.63", env=None):
    return rec("run", "--dry", "--steps", steps(name, l), *a, "--out", str(tmp / name), "--allow-host", "checkout.test",
               *(["--max-total", max_total] if max_total else []), code=code, env=env)
# --session: a 0600 list of cookies; another site's cookie is dropped; it needs --contact
SESSION = [{"name": "sid", "value": "ok", "domain": "checkout.test", "path": "/"}, {"name": "ad", "value": "x", "domain": ".ads.example", "path": "/"}]
sessf = tmp / "session.json"; sessf.write_text(json.dumps(SESSION)); sessf.chmod(0o600)
CONFIRM = {"waitFor": "text=Order placed"}
def confirmed(l):  # a real run needs a waitFor or expect after place: add the fixtures' "Order placed" if a test has none
    i = next((i for i, x in enumerate(l) if "place" in x), None)
    return l if i is None or any("waitFor" in x or "expect" in x for x in l[i + 1:]) else l[:i + 1] + [CONFIRM] + l[i + 1:]
def run(name, l, code=0, max_total="37.63", host="checkout.test", confirm=True):
    out = tmp / name; l = confirmed(l) if confirm else l
    return out, rec("run", "--steps", steps(name, l), "--card", str(cardf), "--out", str(out), "--allow-host", host, "--max-total", max_total, code=code)

FILL = [{"goto": "https://checkout.test/"}, {"fill": "#email", "value": "someone@example.com"}, {"fill": "#phone", "value": "415 555 0100"},
        {"fill": "#addr", "value": "1 Main St, Springfield"}, {"type": "#cc", "value": "$card.number"},
        {"fill": "#zip", "value": "$card.billing_address.postal_code"}, {"type": "#number", "value": "$card.number", "in": "#pay"},
        {"type": "#exp", "value": "$card.exp", "in": "#pay"}, {"type": "#cvc", "value": "$card.cvc", "in": "#pay"}, {"shot": "filled"}]

# --- refused before Chrome starts (exit 2, nothing written) ---
for bad, why in [([{"goto": "https://evil.example/"}], "approved merchant"), ([{"goto": "http://checkout.test/"}], "approved merchant"),
                 ([{"goto": "https://checkout.test.evil.com/"}], "approved merchant"),
                 ([{"goto": "https://checkout.test/"}, {"type": "#cc", "value": "4242 4242 4242 4242"}], "$card.number"),
                 ([{"goto": "https://checkout.test/"}, {"place": "#place", "total": "41.00"}], "is not the approved"),
                 ([{"goto": "https://checkout.test/"}, {"place": "#place", "total": "37.00"}], "is not the approved"),
                 ([{"goto": "https://checkout.test/"}, {"click": "#saveCard"}], "saving the card"),
                 ([{"goto": "https://checkout.test/"}, {"press": "Enter", "on": "#remember_card"}], "saving the card"),
                 ([{"goto": "https://checkout.test/"}, {"select": "#saveMyInfo", "value": "yes"}], "saving the card"),
                 ([{"goto": "https://checkout.test/", "click": "#x"}], "exactly one"), ([{"shot": "../x"}], "shot names"),
                 ([{"goto": "https://checkout.test/"}, {"fill": "#email", "value": "x", "optional": True}], "only a click or a check"),
                 ([{"goto": "https://checkout.test/"}, {"check": "#save-card"}], "saving the card"),
                 ([{"goto": "https://checkout.test/"}, {"click": "button.recharge"}], "adding balance"),
                 ([{"goto": "https://checkout.test/"}, {"wallet": "full"}], "wallet is"),
                 ({"mask_css": ["a{color:red}"], "steps": [{"goto": "https://checkout.test/"}]}, "mask_css"),
                 ({"stock_in": ["a\nb"], "steps": [{"goto": "https://checkout.test/"}]}, "stock_in"),
                 ({"stock_in": 7, "steps": [{"goto": "https://checkout.test/"}]}, "stock_in")]:
    out, o = run("refused", bad, code=2); assert why in o, o; assert not out.exists(), "a refused run must not start"

# --- the rules themselves, no browser ---
# --- a shop that turns the browser away: named by its answer or its words, never on a normal page that only mentions one ---
LONG = "Resistor kit, 600 pieces. " * 150
WALLS = [[403, "Access Denied", "Access Denied\nYou don't have permission to access this page.", "answered 403, a refusal page"], [403, "", "", "refused this browser (answered 403)"],
         [429, "Shop", "Slow down", "answered 429"], [200, "", "Access to this page has been denied", "(a refusal page)"], [200, "Just a moment...", "shop.test", "(a refusal page)"],
         [200, "shop.test", "Performing security verification\nThis page is displayed while the website verifies you are not a bot.", "(a bot check)"],
         [200, "", "Verify you are human", "(a bot check)"], [404, "Not found", "", "no page at this address (answered 404)"],
         [200, "Checkout", "Total $37.63\nPlace order", None], [0, "Checkout", "Total $37.63", None], [304, "Cart", "Cart (2)", None], [200, "Help", "If you see access denied, sign in again", None],
         [200, "Kit", LONG + "\nAccess denied\n", None], [200, "Badge", "Door reader with an access denied tone\nAdd to cart", None]]
w = subprocess.run(["node", "--input-type=module", "-e", f"import {{ refusal }} from {json.dumps(str(CORE / 'buy_record.mjs'))}; console.log(JSON.stringify({json.dumps(WALLS)}.map((x) => refusal(x[0], x[1], x[2]))));"],
                   capture_output=True, text=True); assert w.returncode == 0, w.stderr
for (st, ti, tx, want), got in zip(WALLS, json.loads(w.stdout), strict=True): assert (got is None) if want is None else (got and want in got), (st, ti, tx[:40], want, got)
# --- a page that is no longer the shop's: by its title and description, or a small page that says it is parked ---
TOOK = [[["Situs Judi Online"], "", "gambling"], [["Shop", "", "SBOBET login"], "", "gambling"], [["Shop"], "<p>This domain is parked</p>", "parked"],
        [["Shop"], "<script>window.location.href = '/lander'</script>", "parked"], [["Shop"], "<p>This domain is parked</p>" + "x" * 60000, None],
        [["Prints"], "<h1>Public domain for sale</h1>", None], [["Shop"], "<h1>Domain for sale</h1>", "parked"],
        [["Poker chips", "for a casino night"], "<p>online casino</p>", None], [["Slotted extrusion", "T-slot rail"], "", None], [[], "", None]]
w = subprocess.run(["node", "--input-type=module", "-e", f"import {{ taken }} from {json.dumps(str(CORE / 'buy_record.mjs'))}; console.log(JSON.stringify({json.dumps(TOOK)}.map((x) => taken(x[0], x[1]))));"],
                   capture_output=True, text=True); assert w.returncode == 0, w.stderr
for (h, src, want), got in zip(TOOK, json.loads(w.stdout), strict=True): assert (got is None) if want is None else (got and want in got), (h, src[:40], want, got)
u = subprocess.run(["node", "--input-type=module", "-e", f"""
import * as m from {json.dumps((CORE / "buy_record.mjs").as_uri())};
const ok = (c, w) => {{ if (!c) {{ console.error('FAIL ' + w); process.exitCode = 1; }} }};
ok(JSON.stringify(m.stockWords('ESP32-C6 x 1\\n1 item on backorder\\nOut of Stock\\nSOLD OUT\\nPre-order now\\nOnly 2 left in stock\\n1 item on backorder')) === JSON.stringify(['1 item on backorder', 'out of stock', 'sold out', 'pre-order', 'only 2 left in stock']), 'stock words: each once, lower case, with the count');
ok(m.stockWords('In stock\\nBack in stock soon? Ships today\\nOrder total $37.63').length === 0, 'stock words: none on an in-stock cart');
ok(m.stockWords('Sorry, we do not have enough "Black Pill" in stock to fulfill your order').length === 1, 'stock words: WooCommerce not enough in stock');
// stock_in: on a shared cart the words come from the order's own blocks only; with none matched, from the whole page
ok(m.scopedStock('Y18 x 5\\nY14 x 5\\n[C2879306] out of stock', ['Y18 x 5']).length === 0, 'scopedStock: another item short, the order in stock');
ok(JSON.stringify(m.scopedStock('Y18 x 5 out of stock\\nY14 x 5', ['Y18 x 5 out of stock'])) === '["out of stock"]', 'scopedStock: the order short');
ok(JSON.stringify(m.scopedStock('Y18 x 5\\nY14 out of stock', [])) === '["out of stock"]' && m.scopedStock('Sold out', null).length === 1, 'scopedStock: no block, the whole page');
// stockRead: the blocks and the page are read one after the other, so a cart's rows can come between them, or the page can go on to the checkout
const seq = (...x) => async () => x.length > 1 ? x.shift() : x[0], CARTP = 'Y18 x 5\\nY14 x 5\\n[C2879306] out of stock';
ok((await m.stockRead(seq([], ['Y18 x 5']), seq(CARTP))).length === 0, 'stockRead: the rows come between the two readings');
ok(JSON.stringify(await m.stockRead(seq([], ['Y18 x 5 out of stock']), seq(CARTP))) === '["out of stock"]', 'stockRead: the rows come late and the order itself is short');
ok((await m.stockRead(seq(['Y18 x 5'], []), seq(CARTP))).length === 0, 'stockRead: the page goes on to the checkout after the blocks are read');
ok(JSON.stringify(await m.stockRead(seq([]), seq('Sold out'))) === '["sold out"]', 'stockRead: a page with no block of the order counts whole');
ok(JSON.stringify(m.stockSels(null)) === '[]' && JSON.stringify(m.stockSels('.a')) === '[".a"]' && m.stockSels(['.a', '']) === null
   && m.stockSels([]) === null && m.stockSels(['a\\nb']) === null && m.stockSels(3) === null, 'stockSels');
ok(m.cartPage('https://www.universal-solder.ca/cart/?add-to-cart=1') && m.cartPage('https://www.adafruit.com/shopping_cart') && m.cartPage('https://shop.test/checkouts/cn/x') && !m.cartPage('https://www.adafruit.com/product/5337'), 'cart and checkout pages by url');
ok(m.leaks('Card 4242 4242 4242 4242'), 'spaced 4242'); ok(m.leaks('5555-5555-5555-4444'), 'dashed mastercard');
ok(m.leaks('x 424242424242 y', {{number: '4242424242424242'}}), '12 digits of this card');
ok(!m.leaks('Order 55120 total $37.63 card ending 4242 phone 415 555 0100'), 'a receipt'); ok(!m.leaks('Tracking 1Z999AA10123456784'), 'tracking');
ok(!m.leaks('1234 5678 9012 3456'), 'not Luhn');
// JLCPCB's number for a stencil is 19 digits led by a 1, and this one passes Luhn: no card starts with 1, so it isn't one
ok(!m.leaks('SO12601010935-27182812A') && !m.leaks('1260101093527182812'), 'a JLC stencil number');
ok(m.leaks('SO12601010935-27182812A\\nCard 4242 4242 4242 4242'), 'a card beside a JLC stencil number');
ok(m.leaks('1260101093527182812', {{number: '1260101093527182812'}}), 'this card is caught whatever it starts with');
for (const x of ['2223 0031 2200 3222', '3782 822463 10005', '3056 9300 0902 0004', '3566 0020 2036 0505', '4000 0566 5566 5556', '5555 5555 5555 4444', '6011 1111 1111 1117', '6200 0000 0000 0005']) ok(m.leaks(x) || x.replace(/[^0]/g, '').length * 2 > x.replace(/ /g, '').length, 'a card of each network: ' + x);
for (const x of ['1234 1234 1234 1238', '1234 1204 1234 1234', '1294 1234 1234 1234', '1234 1234 1234 1234', '1234 1234 12734 1236', '1734 1234 12734 1235', '1234 1234 134 1237']) ok(!m.leaks('Card number\\n' + x + '\\nMM / YY'), 'an empty card field\\'s hint, misread: ' + x);
// four or five of the usual slips that start with a 2-6 and pass Luhn; the last two were read off degraded frames of the fixture
for (const x of ['fizae 6 1204 1254 1054 |', '[iz5 1204 1204 1254', 'fiz24 1294 1294 1204 |', '[iz64 1294 1204 1204', '254 1204 1204 1294', '[i234 1736 1734 1238', '(i236 1734 1738 1234 |']) ok(!m.leaks('Card (cross-origin frame)\\n' + x + '\\nMM / YY'), 'the hint with its 3s misread: ' + x);
ok(m.leaks('6 1204 1254 1054', {{number: '6120412541054'}}) === 'own' && m.leaks('5204 1204 1204 1254', {{number: '5204120412041254'}}) === 'own', 'this card is caught even with a misread hint\\'s digits');
ok(m.leaks('4242 4242 4242 4242', {{number: '4242424242424242'}}) === 'own' && m.leaks('5555 5555 5555 4444\\nCard 4242 4242 4242 4242', {{number: '4242424242424242'}}) === 'own', 'own: this card, also below another');
ok(m.leaks('5555 5555 5555 4444', {{number: '4242424242424242'}}) === 'shape' && m.leaks('4242 4242\\n4242 4242') === 'shape' && m.leaks('Total $37.63', {{number: '4242424242424242'}}) === false, 'shape: a card, not this one');
ok(m.leaks('1234 1234 1234 1294', {{number: '1234123412341294'}}), 'this card is caught even when it looks like the hint');
ok(!m.leaks('Email address *\\ne000000000000006080\\nOrder number'), 'a masked field read as zeros'); ok(m.leaks('0 4242 4242 4242 4242'), 'a zero before a card');
ok(!m.leaks('Email address *\\n0200000000060000060\\nOrder number'), 'a masked field read as 02 then mostly zeros'); ok(m.leaks('4000 0566 5566 5556'), 'a card with a few zeros');
for (const x of ['Place order', 'PLACE YOUR ORDER', 'Submit Order', 'Complete purchase', 'Confirm and pay', 'Buy now', 'Pay now', 'Pay', 'Pay $37.63', 'Pay with Link', 'Order with obligation to pay', 'Confirm and book', 'Complete checkout', 'Jetzt kaufen', 'Zahlungspflichtig bestellen']) ok(m.ORDER.test(x), 'an order button: ' + x);
for (const x of ['Continue', 'Continue to payment', 'Proceed to checkout', 'Secure Checkout', 'Order summary', 'Payment method', 'Add to cart', 'Pay with card', 'Track your order', 'Edit order', 'Apply', 'Save payment details']) ok(!m.ORDER.test(x), 'not an order button: ' + x);
ok(m.shows('Total $37.63', '37.63') && m.shows('Total: 1,037.63 USD', '1037.63') && m.shows('Total 37,63 EUR', '37.63'), 'shows');
ok(!m.shows('Total $137.63', '37.63') && !m.shows('Total $37.639', '37.63') && !m.shows('Total $41.00', '37.63'), 'shows a longer number');
ok(m.hostOK('https://www.checkout.test/x', 'checkout.test') && m.hostOK('https://pay.checkout.test/', 'www.checkout.test'), 'subdomains');
ok(!m.hostOK('https://checkout.test.evil.com/', 'checkout.test') && !m.hostOK('https://evilcheckout.test/', 'checkout.test') && !m.hostOK('http://checkout.test/', 'checkout.test'), 'other hosts');
ok(m.cents('37.6') === 3760 && m.cents('$1,037.63') === 103763 && isNaN(m.cents('abc')), 'cents');
// a number wrapped over two lines (OCR of a narrow box), and what isn't one
ok(m.leaks('Review\\n\\n4242 4242\\n\\n4242 4242\\n\\nTotal $37.63'), 'wrapped Luhn number');
ok(m.leaks('Card\\n4242 4242 42\\n42 4242 4242', {{number: '4242424242424242'}}), 'wrapped, this card');
ok(!m.leaks('Phone\\n415 555 0100\\n\\n94107\\nTotal $37.63'), 'phone then zip');
// the total check: labelled totals, not just the amount somewhere on the page
const J = (t, o) => m.judge(t, {{max: 3763, ...o}});
ok(J('Subtotal $27.00 · Shipping $8.50 · Tax $2.13\\nTotal $37.63', {{total: 3763}}) === null, 'the fixture cart');
ok(J('Order total:\\n$37.63', {{total: 3763}}) === null && J('Total savings $5.00 Order total $37.63', {{total: 3763}}) === null, 'labels');
ok(J('Total tax $3.00\\nDiscount total $2.00\\nTotal (incl. tax) $37.63', {{total: 3763}}) === null, 'a part or a saving is not the total');
ok(J('Merchandise Total\\n$27.00\\nShipping Charge\\n$20.63\\nCoupon\\n-$10.00\\nGrand Total\\n$37.63', {{total: 3763}}) === null && J('Merchandise Total $27.00\\nGrand Total $35.10', {{total: 3763}}), 'JLC: merchandise and shipping charge are parts, the grand total is checked');
for (const t of ['Total $37.63\\nAmount payable: $35.10', 'Total $37.63\\nAmount to be paid: $35.10', 'Total $37.63\\nPayment amount: $35.10', 'Total $37.63\\nFinal amount $35.10', 'Order Total:\\nUSD $35.10\\nTotal $37.63', 'Total $37.63\\nTotal after coupon: $35.10', 'Total after discount $35.10', 'Discounted total: $35.10', 'Total (coupon applied) $35.10', 'Grand total (saved $2.53): $35.10'])
  ok(J(t, {{total: 3763}}), 'a lower total after a coupon stops: ' + t);
for (const t of ['Approve the payment in the app', 'Open your bank app to approve', 'We sent a code to your phone', 'Authentication required', 'Waiting for your bank'])
  ok(m.threeDS(t), '3DS wording: ' + t);
ok(m.threeDS('', ['https://hooks.stripe.com/3d_secure_2/hosted?x'], 'checkout.test') && m.threeDS('', ['https://hcaptcha.com.evil.test/challenge'], 'checkout.test'), '3DS urls: stripe hosted, a look-alike captcha host');
ok(m.balances('Credit: $5.00')[0]?.cents === 500 && m.SAVECARD.test('Set as default payment method') && m.SAVECARD.test('Bind card'), 'credit line, default card, bind card');
ok(J('Pay with a new card\\nAccount balance: $0.00\\nOrder total $37.63', {{total: 3763}}) === null, 'a pay line does not carry to a labelled balance');
ok(/45.00/.test(J('Subtotal $37.63\\nShipping $7.37\\nTotal $45.00', {{total: 3763}})), 'a subtotal at the approved amount, a higher total');
ok(/another currency/.test(J('Total 37,63 €', {{total: 3763}})) && /another currency/.test(J('Total CA$37.63', {{total: 3763}})), 'currency');
ok(J('Total 37,63 €', {{total: 3763, currency: 'eur'}}) === null, 'euro buy');
ok(/not 35.00/.test(J('Total $37.63', {{total: 3500}})), 'the stated total');
ok(/52.00/.test(J('Order placed\\nTotal charged $52.00', {{}})) && J('Order 55120. Total $37.63. Paid with card ending 4242.', {{}}) === null, 'after the button');
ok(/99.00/.test(J('Review 37.63, you might also like $99.00', {{total: 3763}})), 'no label: nothing above the approved amount');
ok(m.resolve('$card.billing_address.state_name', {{billing_address: {{state: 'NY'}}}}) === 'New York' && m.resolve('$card.billing_address.state_name', {{billing_address: {{state: 'ca'}}}}) === 'California'
   && m.resolve('$card.billing_address.state_name', {{billing_address: {{state: 'Ontario'}}}}) === 'Ontario' && m.resolve('$card.billing_address.state', {{billing_address: {{state: 'NY'}}}}) === 'NY', 'state names');
ok(m.money('Qty 3 376.30').map((x) => x.cents).join() === '37630' && m.money('Total 1.037,63 €')[0].cents === 103763, 'money');
// the contact file: tokens, a missing line2 is empty, the values to mask, and what the OCR counts as a leak
const C = {json.dumps(CONTACT)};
ok(m.resolve('$contact.address.state_name', null, C) === 'California' && m.resolve('$contact.email', null, C) === C.email
   && m.resolve('$contact.address.line2', null, C) === '' && m.resolve('$card.billing_address.line2', {{billing_address: {{}}}}) === '', 'contact tokens');
const P = m.privates(null, C);
ok(['jane tester@example com', '77 mission rock street', '77 mission', '94107', 'california', 'jane', 'tester'].every((w) => P.words.includes(w))
   && P.digits.join() === '5550123' && !P.words.includes('q'), 'privates');
ok(m.privates({{billing_address: {{name: 'Card Holder', line1: '1 Billing Way'}}}}, null).words.includes('1 billing way'), 'the card billing address in a real run');
ok(m.streetKey('77 Mission Rock St') === '77 mission' && m.streetKey('PO Box 5') === '' && m.normw('Jane.Tester@Example.com') === ' jane tester@example com ', 'normw, streetKey');
ok(m.contactLeaks('Your information\\nJANE.TESTER@EXAMPLE.COM', C) && m.contactLeaks('Phone (415) 555-0123', C) && m.contactLeaks('Jane Q Tester', C)
   && m.contactLeaks('77 Mission Rock St reet', C) && m.contactLeaks('Ship to: Tester, Jane', C) && m.contactLeaks('77 Mission Rock St', C)
   && m.contactLeaks('JaneQTester', C) && m.contactLeaks('Call\\n(415)\\n555-\\n0123', C), 'contact leaks');
ok(!m.contactLeaks('Order 55120, total $37.63, San Francisco CA 94107, phone 415 555 0100', C) && !m.contactLeaks('Jane Q Tester', null)
   && !m.contactLeaks('Jane Doe\\nMary Tester', C) && !m.contactLeaks('Ship to 1 Main St', {{address: {{line1: '101 Main Street'}}}})
   && !m.contactLeaks('Call\\n555-\\nTotal\\n0123', C), 'not a contact leak');
// what is printed: contact values become [contact], however they are spaced
m.setPriv(m.privRes(P, C.phone));
const cl = m.clean('typed JANE.TESTER@example.com at 77 Mission Rock Street, phone 415-555-0123');
ok(!/jane|mission|555/i.test(cl) && /\\[contact\\]/.test(cl), 'clean: ' + cl);
// --session: only the merchant's own cookies, made secure; a value with a line break or ; is dropped
const SC = m.sessionCookies([{{name: 'sid', value: 'ok', domain: '.jlcpcb.com', path: '/', expires: 1900000000, httpOnly: true, sameSite: 'None'}},
  {{name: 'a', value: 'b', domain: 'cart.jlcpcb.com', session: true}}, {{name: 'ad', value: 'x', domain: '.ads.example'}},
  {{name: 'e', value: 'x', domain: 'evil-jlcpcb.com'}}, {{name: 'n', value: 'a\\nb', domain: 'jlcpcb.com'}}, {{name: 's', value: 'a;b', domain: 'jlcpcb.com'}}], 'jlcpcb.com');
ok(SC.length === 2 && SC.every((c) => c.secure) && SC[0].expires === 1900000000 && SC[0].sameSite === 'None' && SC[1].expires === -1 && SC[1].sameSite === 'Lax', 'sessionCookies ' + JSON.stringify(SC));
const SP = m.sessionCookies([{{name: 'p', value: 'v', domain: '.jlcpcb.com'}}, {{name: 'c', value: 'v', domain: 'com'}}, {{name: 'e', value: 'v', domain: 'evil-jlcpcb.com'}},
  {{name: 'o', value: 'v', domain: 'other.jlcpcb.com'}}], 'cart.jlcpcb.com');
ok(SP.map((c) => c.name).join() === 'p', 'sessionCookies: a parent domain kept, a sibling and a bare suffix not ' + JSON.stringify(SP));
ok(m.sessionCookies({{}}, 'x.com') === null && m.sessionCookies([{{name: 'a', value: 'b', domain: 'www.x.com'}}], 'www.x.com').length === 1, 'sessionCookies shape');
// the wallet: no saved card, no balance
ok(/saved card/.test(m.wallet('Saved cards\\nVisa ending in 4242\\nBalance $0.00')) && /saved card/.test(m.wallet('Pay with **** 4242\\nBalance: $0.00'))
   && /saved card/.test(m.wallet('Mastercard 5454 exp 12/29\\nBalance 0.00')), 'a saved card');
ok(/balance of 12.50/.test(m.wallet('Account balance: $12.50')) && /credit of 3.00/.test(m.wallet('Store credit\\n$3.00', 'no-card')), 'a balance');
ok(m.wallet('Pay with a new card\\nAccount balance: $0.00') === null && /no balance line/.test(m.wallet('Pay with a new card'))
   && m.wallet('Pay with a new card', 'no-card') === null && m.wallet('Balance due $37.63\\nBalance: $0', 'empty') === null, 'a clean wallet');
ok(m.balances('Wallet balance: US$1,234.50').map((b) => b.cents).join() === '123450', 'balances');
ok(m.balances('Balance $0.00   Store credit $5.00').map((b) => b.cents).join() === '0,500' && /credit of 5.00/.test(m.wallet('Balance $0.00   Store credit $5.00')), 'every balance on a line');
ok(/saved card/.test(m.wallet('Visa ending 4242\\nBalance $0.00')) && /saved card/.test(m.wallet('Card last 4: 4242\\nBalance $0.00')), 'saved card wording');
// 3-D Secure: the page's words or a bank frame off the merchant's host
ok(m.threeDS('Verify your payment') && m.threeDS('3D Secure authentication') && m.threeDS('Enter the one-time passcode sent to your phone'), '3ds text');
ok(m.threeDS('', ['https://acs.bank.example/challenge'], 'jlcpcb.com') && !m.threeDS('', ['https://jlcpcb.com/challenge'], 'jlcpcb.com')
   && !m.threeDS('Order total $37.63', ['https://jlcpcb.com/pay'], 'jlcpcb.com'), '3ds frames');
ok(m.threeDS('Approve the payment in your banking app') && m.threeDS('Purchase authentication') && !m.threeDS('Order placed. Thank you')
   && !m.threeDS('', ['https://js.stripe.com/v3/elements-inner-card-abc.html#acs'], 'jlcpcb.com') && !m.threeDS('', ['https://newassets.hcaptcha.com/captcha/v1/challenge'], 'jlcpcb.com'), '3ds wording, not a card element or a captcha');
// never a saved card, a top-up or a coupon
ok(m.SAVECARD.test('Save this card for future payments') && m.SAVECARD.test('Remember my card details') && !m.SAVECARD.test('Save address'), 'SAVECARD');
ok(m.SAVECARD.test('Save my info for 1-click checkout') && m.SAVECARD.test('Use this card for future purchases') && m.SAVECARD.test('Keep it for future use')
   && m.SAVECARD.test(m.selWords('#saveCard')) && !m.SAVECARD.test('Continue to payment') && !m.SAVECARD.test('Save shipping address'), 'SAVECARD: Link, future use, camelCase');
ok(J('Total $37.63\\nTotal payable $30.00', {{total: 3763}}) && J('Total $37.63\\nOrder total $37.63', {{total: 3763}}) === null, 'judge: every labelled total is the approved one');
ok(m.TOPUP.test('Recharge') && m.TOPUP.test('Top up balance') && m.TOPUP.test('Buy coupons') && !m.TOPUP.test('Apply coupon'), 'TOPUP');
// the bank watch after the order button: 20 s, shorter only beside the tests' own shop
const looks = (v, fx, hosts = ['checkout.test']) => {{ for (const [k, x] of [['HIVE_BUY_BANK_LOOKS', v], ['HIVE_BUY_RECORD_FIXTURE', fx]]) x == null ? delete process.env[k] : process.env[k] = x; return m.bankLooks(hosts); }};
const was = process.env.HIVE_BUY_RECORD_FIXTURE; delete process.env.H2_BUY_RECORD_FIXTURE; delete process.env.H2_BUY_BANK_LOOKS;
ok(looks('10', null) === 40 && looks('10', '') === 40 && looks(null, '/x') === 40 && looks('10', '/x') === 10, 'the bank watch is cut only with the test shop');
ok([['jlcpcb.com'], ['checkout.test', 'pay.example.com'], ['checkout.test.com'], ['test'], [''], [], null].every((h) => looks('10', '/x', h) === 40), 'a real address, or one real one beside the test shop, keeps the full bank watch');
ok(['0', '-1', '1.5', 'x', '', '99'].every((v) => looks(v, '/x') === 40), 'a bank watch of 0, below 0 or over 20 s is the full one'); looks(null, was);
// mask_css: selectors only
ok(m.maskCss(null) === '' && /:is\\(#acct\\)/.test(m.maskCss(['#acct'])) && m.maskCss(['a{{}}']) === null && m.maskCss(['a;b']) === null
   && m.maskCss(['a/*x*/']) === null && m.maskCss('a') === null && m.maskCss(['']) === null, 'maskCss');
"""], capture_output=True, text=True)
assert u.returncode == 0, u.stdout + u.stderr

def ocr(f): return subprocess.run(["tesseract", str(f), "-", "--psm", "11"], capture_output=True, text=True).stdout

# --- dry runs hold no card: --card and a place step's total with no --max-total are refused ---
assert "takes no --card" in rec("run", "--dry", "--steps", steps("d0", FILL), "--card", str(cardf), "--out", str(tmp / "d0"), "--allow-host", "checkout.test", code=2)
assert "needs --max-total" in rec("run", "--dry", "--steps", steps("d1", FILL + [{"place": "#place", "total": "37.63"}]), "--out", str(tmp / "d1"), "--allow-host", "checkout.test", code=2)
assert not (tmp / "d0").exists() and not (tmp / "d1").exists()
# --- the contact file: a real run's $contact token needs it; one anyone else can read, a symlink, a missing value or a path that
# isn't a contact token is refused, before Chrome starts ---
def creal(name, l, *a, code=2):
    return rec("run", "--steps", steps(name, confirmed(l)), "--card", str(cardf), *a, "--out", str(tmp / name), "--allow-host", "checkout.test", "--max-total", "37.63", code=code)
assert "needs --contact" in creal("c0", CSTEPS)
(tmp / "open.json").write_text(json.dumps(CONTACT)); (tmp / "open.json").chmod(0o644)
assert "chmod 600" in rec("run", "--dry", "--steps", steps("c1", CSTEPS), "--contact", str(tmp / "open.json"), "--out", str(tmp / "c1"), "--allow-host", "checkout.test", code=2)
(tmp / "nostreet.json").write_text(json.dumps({"email": "a@example.com"})); (tmp / "nostreet.json").chmod(0o600)
assert "has no $contact.phone" in creal("c2", CSTEPS, "--contact", str(tmp / "nostreet.json"))
(tmp / "link.json").symlink_to(contactf)
assert "symlink" in rec("run", "--dry", "--steps", steps("c3", CSTEPS), "--contact", str(tmp / "link.json"), "--out", str(tmp / "c3"), "--allow-host", "checkout.test", code=2)
o = creal("c4", [{"goto": "https://checkout.test/contact.html"}, {"fill": "#email", "value": "$contact.notes"}], "--contact", str(contactf))
assert "not a contact token" in o and not private(o), o
assert not any((tmp / d).exists() for d in ("c0", "c1", "c2", "c3", "c4"))
assert "needs --contact" in dryrun("s0", [{"goto": "https://checkout.test/session.html"}], "--session", str(sessf), code=2)
(tmp / "sess-open.json").write_text(json.dumps(SESSION)); (tmp / "sess-open.json").chmod(0o644)
assert "chmod 600" in dryrun("s1", [{"goto": "https://checkout.test/session.html"}], "--session", str(tmp / "sess-open.json"), "--contact", str(contactf), code=2)
(tmp / "sess-other.json").write_text(json.dumps(SESSION[1:])); (tmp / "sess-other.json").chmod(0o600)
assert "no cookie for checkout.test" in dryrun("s2", [{"goto": "https://checkout.test/session.html"}], "--session", str(tmp / "sess-other.json"), "--contact", str(contactf), code=2)
assert not any((tmp / d).exists() for d in ("s0", "s1", "s2"))

# the real Adafruit steps' order button and confirmation (the real Adafruit steps file): the button by its visible text, the
# confirmation by an order number; the test shop's "Place order" and "Order 55120" match them
REAL_PLACE = "role=button[name=/^\\s*(submit|place|complete|confirm)( my| your| the)? order\\s*$/i]"
REAL_DONE = "text=/order\\s*(number|no\\.?|#)?\\s*:?\\s*#?\\s*\\d{4,}/i"

def have_live():
    nm = Path(os.environ.get("HIVE_BUY_NODE") or os.environ.get("H2_BUY_NODE") or next((d for d in (Path.home() / ".cache" / "h2-buy-node",) if d.exists()), Path.home() / ".cache" / "hive-buy-node")) / "node_modules" / "playwright-core"
    pwc = Path.home() / ".cache" / "ms-playwright"
    return (nm / "package.json").exists() and pwc.is_dir() and any(d.name.startswith("ffmpeg-") for d in pwc.iterdir()) \
        and all(shutil.which(x) for x in ("tesseract", "ffmpeg")) and Path("/usr/bin/google-chrome").exists()
LIVE = have_live()

def live():
    def whole():
        # --- the whole checkout, masked: placed, recorded, scanned clean; then the same card can't be used again ---
        out, o = run("ok", FILL + [{"place": "#place"}, {"waitFor": "text=Order placed"}, {"shot": "receipt"}])
        res = json.loads([l for l in o.splitlines() if l.startswith("{")][-1])
        assert res["card_number_seen"] is False and res["stopped"] is None and res["frames_scanned"] >= 5, res
        assert (out / "checkout.webm").stat().st_size > 10000 and (out / "receipt.png").exists() and (out / "filled.png").exists()
        assert not list(out.glob(".video-*")) and not list(out.glob(".stage-*")), "the raw video dir is gone"
        assert "$card.number" in o and "$card.cvc" in o, "steps are logged by token"
        assert json.loads(rec("scan", "--card", str(cardf), str(out / "checkout.webm"), str(out / "filled.png")))["card_number_seen"] is False
        o = rec("run", "--steps", steps("again", FILL), "--card", str(cardf), "--out", str(out), "--allow-host", "checkout.test", "--max-total", "37.63", code=2)
        assert "one card, one purchase" in o and json.loads((out / "card-used.json").read_text())["placed"] is True, o
        txt = ocr(out / "filled.png")
        assert "someone@example" not in txt and "Main St" not in txt and "94107" not in txt, "a field showed in the clear:\n" + txt
        assert "Order placed" in subprocess.run(["tesseract", str(out / "receipt.png"), "-"], capture_output=True, text=True).stdout

    def totals():
        # --- a higher total at checkout: stop, press nothing, keep the (clean) recording ---
        out, o = run("higher", [{"goto": "https://checkout.test/#higher"}, {"place": "#place"}, {"shot": "after"}], code=4)
        assert "a total of 41.00" in o and (out / "checkout.webm").exists() and not (out / "after.png").exists(), o
        out, o = run("expect", [{"goto": "https://checkout.test/"}, {"expect": "Free shipping"}], code=4); assert "Free shipping" in o

    def totals2():
        # --- a subtotal at the approved amount with a higher total, a price in euros, a total that rises at the button ---
        for page, why in (("totals", "a total of 45.00"), ("eur", "another currency")):
            out, o = run(page, [{"goto": f"https://checkout.test/{page}.html"}, {"place": "#place"}, {"shot": "after"}], code=4)
            assert why in o and "not placed" in o and not (out / "after.png").exists(), o
        # --- a total in a hidden or 0x0 frame (an invisible captcha's script text) doesn't count; one in a shown frame does ---
        out, o = run("frames", [{"goto": "https://checkout.test/frames.html"}, {"wait": 500}, {"place": "#place"}], code=0)
        assert '"stopped": null' in o.replace('"stopped":null', '"stopped": null'), o
        out, o = run("framesseen", [{"goto": "https://checkout.test/frames.html#seen"}, {"wait": 500}, {"place": "#place"}], code=4)
        assert "a total of 41.00" in o, "the shown frame's total counts: " + o
        # (one that rises on the button's way down gets no click)
        out, o = run("latedown", [{"goto": "https://checkout.test/late.html"}, {"place": "#place"}, {"shot": "after"}], code=4)
        assert "the click was held back" in o and "WAS pressed" in o and not (out / "after.png").exists(), o
        out, o = run("late", [{"goto": "https://checkout.test/late.html#click"}, {"place": "#place"}, {"shot": "after"}], code=5)
        assert "after the order button" in o and "52.00" in o and (out / "checkout.webm").exists(), o
        # (and on a slow page that then takes its button away: that isn't part of the press any more, so nothing says the click was held back)
        out, o = run("lateslow", [{"goto": "https://checkout.test/late.html#click=slow"}, {"place": "#place"}, {"shot": "after"}], code=5)
        assert "after the order button" in o and "52.00" in o and "held back" not in o, o
        # (and one that takes it away in the same moment: the click may have ordered, and nothing says it was held back)
        out, o = run("latenow", [{"goto": "https://checkout.test/late.html#click=now"}, {"place": "#place"}, {"shot": "after"}], code=4)
        assert "may have gone out at another total" in o and "WAS pressed" in o and "held back" not in o, o
        # --- with the card in, a plain click is checked like the order button: no buying around the place step ---
        out, o = run("click", [{"goto": "https://checkout.test/#higher"}, {"type": "#cc", "value": "$card.number"}, {"click": "#place"}], code=4)
        assert "nothing pressed" in o and "41.00" in o, o

    def button():
        # --- the order button found by its visible text and the confirmation by the order number (the real Adafruit steps file) ---
        out, o = run("realsel", FILL + [{"place": REAL_PLACE}, {"waitFor": REAL_DONE}, {"shot": "receipt"}])
        assert '"stopped": null' in o.replace('"stopped":null', '"stopped": null') and json.loads((out / "card-used.json").read_text())["placed"], o
        # --- no order button: stop with nothing pressed, keep the clean recording, say to cancel the (used) card ---
        out, o = run("nobutton", FILL + [{"place": "text=Submit Order"}, {"shot": "after"}], code=4)
        assert "is not on the page" in o and "may have ordered" in o and "order was not placed" not in o, o   # a page can order by its own script
        assert (out / "checkout.webm").stat().st_size > 10000 and not (out / "after.png").exists(), "the recording is kept; no step after the stop"
        assert '"card_number_seen": false' in o.replace('"card_number_seen":false', '"card_number_seen": false'), o
        assert not json.loads((out / "card-used.json").read_text()).get("placed"), "a button never found is never marked pressed"
        assert "Order placed" not in ocr(out / "filled.png")

    def noconf():
        # --- the button pressed but no confirmation: the run says the order may be placed and not to cancel ---
        out, o = run("noconf", FILL + [{"place": "#place"}, {"waitFor": "text=Thank you for shopping"}], code=4)
        assert "WAS pressed" in o and "do not cancel" in o and (out / "checkout.webm").exists(), o
        # --- a dry run at a page with no such button: would_press is false ---
        o = rec("run", "--dry", "--steps", steps("drynob", [{"goto": "https://checkout.test/"}, {"place": "text=Submit Order"}]), "--out", str(tmp / "drynob"),
                "--allow-host", "checkout.test", "--max-total", "37.63")
        pc = json.loads([l for l in o.splitlines() if l.startswith("{")][-1])["place_check"]
        assert pc["would_press"] is False and pc["button_found"] is False and "not on the page" in pc["why"], pc

    # a buy with a coupon: what both of its tests use
    ask = {"ev": "ask", "id": "lsrq_c", "status": "approved", "amount": 5061, "currency": "usd", "coupon": {"name": "NEW10", "amount": 1000}}
    def go(name, l, code, says=(), ledger=ask, top="50.61", out=None, more=()):
        led = tmp / f"{name}.jsonl"; led.write_text(json.dumps(ledger) + "\n"); out = out or tmp / name
        o = rec("run", "--steps", steps(name, l), "--card", str(cardf), "--out", str(out), "--allow-host", "checkout.test", "--max-total", top,
                "--ledger", str(led), "--buy-id", "lsrq_c", *more, code=code)
        for x in (says,) if isinstance(says, str) else says: assert x in o, (name, x, o)
        return out, o
    page, card = "https://checkout.test/coupon.html#", {"type": "#cc", "value": "$card.number"}
    first = lambda h="", mid=(): [{"goto": page + "submit" + h}, *mid, {"wallet": "no-card"}, {"expect": "60.61"}, {"click": "#submit"}, {"wait": 300}, {"shot": "made"}]
    pay = lambda h="": [{"goto": page + "pay" + h}, {"wallet": "no-card"}, card, {"place": "#pay"}, CONFIRM]
    made = lambda out: (out / "order-submitted.json").exists()
    def coupon():
        # --- a buy with a coupon (50.61 approved, NEW10 takes 10.00 off): run 1 makes the unpaid order at 60.61, run 2 pays 50.61 ---
        # the shape of run 1, before Chrome starts
        sub, no = {"click": "#submit"}, {"wallet": "no-card"}
        for i, (l, says) in enumerate((
                ([{"goto": page + "submit"}, sub], "must come right before that click"),
                ([{"goto": page + "submit"}, {"wallet": "empty"}, sub], "must come right before that click"),
                ([{"goto": page + "submit"}, no, {"click": "#next"}, sub], "must come right before that click"),
                ([{"goto": page + "submit"}, no, sub, {"goto": page + "pay"}], "the last thing it does"),
                ([{"goto": page + "submit"}, no, {**sub, "optional": True}], "the last thing it does"),
                ([{"goto": page + "submit"}, no, {"press": "Enter"}], "the last thing it does"))):
            out, _ = go(f"cshape{i}", l, 2, says); assert not out.exists()
        # a card step makes it run 2, whatever else it does: 60.61 is then over what was approved
        out, o = go("ccard1", [{"goto": page + "submit"}, no, card, sub], 4, "more than the approved 50.61"); assert not made(out) and not (out / "card-used.json").exists(), o
        # a ledger that doesn't fit the run
        go("cother", first(), 2, "not the --max-total", top="60.61"); go("cbad", first(), 2, "no name or amount", ledger={**ask, "coupon": {"name": "NEW10", "amount": "1000"}})
        # run 1: pressed at exactly 60.61, once
        out, o = go("cmade", first(mid=[{"click": "#next"}]), 0); assert made(out) and (out / "made.png").exists() and not (out / "card-used.json").exists(), o
        go("cmade2", first(), 2, "already pressed the order button", out=out)
        for name, l, says in (("c160", first("&total=160.61"), "160.61"), ("clow", first("&total=60.60"), "60.60"),
                              ("ctwo", first("&more=Total payable $55.61"), "55.61"), ("cnone", first("&label=Here"), "no labelled total"),
                              ("ccard", first("&w=card"), "saved card"), ("cbal", first("&w=balance"), "12.50"),
                              ("cearly", [{"goto": page + "submit"}, {"click": "text=Submit Order"}, *first()[1:]], "presses it once"),
                              ("cwrong", first()[:3] + [{"click": "#next"}], "doesn't read as an order button")):
            l = [x for x in l if x != {"expect": "60.61"}]; out, o = go(name, l, 4, says); assert not made(out), (name, o)
        # the page is replaced after its total was read: between the last look and the press (the 2nd look, at the button), or at the look
        # before; on a busy machine the new page can come up late, and then that one too stops only at the press
        early, late = "changed to another one after its total was read", "just as its order button was to be pressed"
        for name, n in (("cswap", 2), ("cswap1", 1)):
            out, o = go(name, first(f"&swap={n}"), 4); assert late in o or n == 1 and early in o, (name, o)
            assert made(out) == (late in o) and res_of(o)["popups"] == [] and not (out / "made.png").exists(), (name, o)
    def redrawn():
        # a button the page draws again several times a second is still pressed (at every 60 ms no press lands in 30 s when the machine is very busy)
        out, o = go("cdraw", first("&redraw=150"), 0); assert made(out) and (out / "made.png").exists(), o
        out, o = go("cpaydraw", pay("&redraw=150"), 0); assert json.loads((out / "card-used.json").read_text())["placed"], o
        # drawn again so often that no press lands, on a page that is replaced while its button is looked for again (at the 4th look for
        # run 1, the 80th for run 2, which has looked over 40 times before it presses, and more often on a busy machine, so then a later one):
        # the button of the page that came up is never pressed
        late = "just as its order button was to be pressed"
        out, o = go("cdrawswap", first("&redraw=1&swap=4"), 4, late); assert made(out) and res_of(o)["popups"] == [] and not (out / "made.png").exists(), o
        for n in (80, 160, 320):
            out, o = go(f"cpaydrawswap{n}", pay(f"&redraw=1&swap={n}"), 4); assert res_of(o)["popups"] == [], o
            if json.loads((out / "card-used.json").read_text()).get("placed"): break
        else: raise AssertionError("the page always changed before the press: " + o)
    def redrawn2():
        # drawn again so often that no press ever lands: it says so, and nothing counts as ordered
        kept = "kept drawing its order button again for 30 s. Nothing was pressed"
        out, o = go("cdrawever", first("&storm=36000"), 4, (kept, "cancel the buy")); assert opened(o) == 0 and not (out / "made.png").exists(), o
        out, o = go("cpaydrawever", pay("&storm=36000"), 4, kept); assert opened(o) == 0 and "WAS pressed" not in o and "no longer written down as ordered" in o, o
        assert not json.loads((out / "card-used.json").read_text())["placed"], o
    def redrawn3():
        # one that took the press and then answered nothing for 40 s, drawing its button again or not: the owner looks at the shop
        for name, h in (("chang", ""), ("changdraw", "&redraw=60")):
            out, o = go(name, pay("&touch=first&hang=40000" + h), 4, "WAS pressed"); assert "othing was pressed" not in o and json.loads((out / "card-used.json").read_text())["placed"], (name, o)
    def redrawn4():
        # the page writes itself anew as the press comes, so the guard hears nothing more, and orders on the touch by a plain GET: never "not ordered"
        out, o = go("cpayanew", pay("&anew=2"), 4, ("WAS pressed", "already seen a press of it")); assert "othing was pressed" not in o and json.loads((out / "card-used.json").read_text())["placed"], o
        out, o = go("canew", first("&anew=2"), 4, "n unpaid order may still have been made"); assert "othing was pressed" not in o and not (out / "made.png").exists(), o
    def moved():
        # the order button is switched off after its total was read, and comes back beside another total: not pressed at that one
        why, placed = "just as the order button was to be pressed", lambda out: json.loads((out / "card-used.json").read_text()).get("placed")
        out, o = go("cmoved", first("&recalc=2"), 4, (why, "160.61", "Nothing was pressed")); assert not (out / "made.png").exists(), o
        out, o = go("cpaymoved", pay("&recalc=40"), 4, "160.61"); assert "WAS pressed" not in o and (why not in o or not placed(out) and "Nothing was pressed" in o and "no longer written down as ordered" in o), o
    def moved2():
        # beside the same total it is pressed, also when the page took longer over it than a reading of the total holds for (3 s)
        for name, h in (("csame", ""), ("csamelong", "&for=4500")):
            out, o = go(name, first("&recalc=2&to=60.61" + h), 0); assert made(out) and (out / "made.png").exists(), o
    def moved3():
        # nor by a plain click with the card in, which may be the press that buys (which look comes last before it varies a little)
        for n in (15, 24):
            out, o = go(f"cclick{n}", [{"goto": page + f"pay&recalc={n}"}, {"wallet": "no-card"}, card, {"click": "#pay"}, {"shot": "clicked"}, {"place": "#none"}, CONFIRM], 4, "160.61")
            assert not (out / "clicked.png").exists() and "othing" in o, o
    def fee():
        # a page that adds a fee when the card field is left: seen before the press, on the order button and on a plain click with the card in
        for f in ("blur", "later"):
            out, o = go("cfee" + f, pay("&fee=" + f), 4, "160.61"); assert "Order placed" not in o and "WAS pressed" not in o, o
        out, o = go("cfeeclick", [{"goto": page + "pay&fee=blur"}, {"wallet": "no-card"}, card, {"click": "#pay"}, {"shot": "clicked"}, {"place": "#none"}, CONFIRM], 4, "160.61")
        assert not (out / "clicked.png").exists(), o
        # a wait between the card and the click changes nothing
        out, o = go("cfeewait", [{"goto": page + "pay&fee=blur"}, {"wallet": "no-card"}, card, {"wait": 100}, {"click": "#pay"}, {"shot": "clicked"}, {"place": "#none"}, CONFIRM], 4, "160.61")
        assert not (out / "clicked.png").exists(), o
    def menus():
        # a menu that closes when its field is left still gets its click, with the card in
        for m, s in (("in", {"type": "#addr", "value": "12 Ex"}), ("open", {"click": "#addr"})):
            out, o = go("cmenu" + m, [{"goto": page + "pay&menu=" + m}, {"wallet": "no-card"}, card, s, {"shot": "menu"}, {"click": "#pick"}, {"place": "#pay"}, CONFIRM], 0)
            assert (out / "menu.png").exists() and json.loads((out / "card-used.json").read_text())["placed"], o
    def fee2():
        # one that changes the total while the button is on its way down gets no click, and as it saw part of the press the owner looks
        why = "changed while its order button was being pressed"
        out, o = go("cfeedown", pay("&fee=down"), 4, (why, "WAS pressed")); assert json.loads((out / "card-used.json").read_text())["placed"], o
        out, o = go("cclickdown", [{"goto": page + "pay&fee=down"}, {"wallet": "no-card"}, card, {"click": "#pay"}, {"shot": "clicked"}, {"place": "#none"}, CONFIRM], 4, (why, "may have ordered"))
        assert not (out / "clicked.png").exists(), o
        # also when that amount was on the page before, as another option's price
        out, o = go("cclicktwice", [{"goto": page + "pay&fee=down&more=Express option $160.61"}, {"wallet": "no-card"}, card, {"click": "#pay"}, {"shot": "clicked"}, {"place": "#none"}, CONFIRM], 4, why)
        assert not (out / "clicked.png").exists(), o
        out, o = go("csubdown", first("&fee=down"), 4, (why, "An unpaid order may still have been made")); assert not (out / "made.png").exists(), o
    opened = lambda o: len(res_of(o)["popups"])
    def touch():
        # a page that orders the moment its button is touched: never told as "Nothing was pressed"
        plain = lambda h: [{"goto": page + "pay" + h}, {"wallet": "no-card"}, card, {"click": "#pay"}, {"shot": "clicked"}, {"place": "#none"}, CONFIRM]
        for t in ("first", "rewritten"):
            for name, l, says in (("sub", first("&touch=" + t), "n unpaid order may still have been made"), ("pay", pay("&touch=" + t), "WAS pressed"), ("click", plain("&touch=" + t), "may have ordered")):
                out, o = go(f"ct{name}{t}", l, 4, says); assert opened(o) == 1 and "othing was pressed" not in o, (name, t, o)
    def touch2():
        # one whose total changed just before that never sees the press, so nothing is ordered. If it wrote itself anew, it may have seen it
        out, o = go("ctmoved1", first("&move=2&touch=first"), 4, ("160.61", "Nothing was pressed")); assert opened(o) == 0, o
        out, o = go("ctmoved2", first("&move=2&touch=rewritten"), 4, "n unpaid order may still have been made"); assert opened(o) == 1 and "othing was pressed" not in o, o
        # changed as the mouse came over the button: read again before anything is pressed
        for t in ("first", "rewritten"):
            out, o = go("ctover" + t, first("&move=1&touch=" + t), 4, ("160.61", "Nothing was pressed")); assert opened(o) == 0, (t, o)
    def touch3():
        # one that shows no change and draws its button again isn't pressed twice
        out, o = go("ctsame1", first("&touch=first&same"), 4, "n unpaid order may still have been made"); assert opened(o) == 1 and "othing was pressed" not in o, o
        out, o = go("ctsame2", pay("&touch=first&same"), 4, "WAS pressed"); assert opened(o) == 1 and "othing was pressed" not in o, o
        # one that goes on to another page after it ordered: that page's button isn't pressed too
        for ms in (0, 200):
            out, o = go(f"ctnext{ms}", [{"goto": page + f"pay&touch=first&next={ms}"}, {"wallet": "no-card"}, card, {"click": "#pay"}, {"place": "#none"}, CONFIRM], 4, "may have ordered"); assert opened(o) == 1, o
    def touch4():
        # one that also keeps drawing its button again by itself is pressed once, and the owner looks at the shop
        for ms in (60, 200):
            out, o = go(f"ctdraw{ms}", pay(f"&touch=first&same&redraw={ms}"), 4, "WAS pressed"); assert opened(o) == 1 and "othing was pressed" not in o, (ms, o)
        # one that draws it again just before the press goes down: the page gets nothing of that press, and the new button gets one
        out, o = go("ctrenew", pay("&renew=2&touch=first&same"), 4, "WAS pressed"); assert opened(o) == 1 and "othing was pressed" not in o, o
        out, o = go("crenew", pay("&renew=2"), 0); assert json.loads((out / "card-used.json").read_text())["placed"], o
        for name, l, says in (("sub", first("&touch=first&same&redraw=60"), "n unpaid order may still have been made"),
                ("click", [{"goto": page + "pay&touch=first&same&redraw=60"}, {"wallet": "no-card"}, card, {"click": "#pay"}, {"place": "#none"}, CONFIRM], "may have ordered")):
            out, o = go(f"ctdraw{name}", l, 4, says); assert opened(o) == 1 and "othing was pressed" not in o, (name, o)
    def touch5():
        # one that lays something over its button for a moment as it takes the touch isn't pressed again once that is gone
        out, o = go("ctover300", pay("&touch=first&over=300"), 4, ("WAS pressed", "a second time")); assert opened(o) == 1, o
    def hover():
        # a button the page draws again when the mouse comes over it still gets its press: the order buttons, and a plain click with the card in
        for a in ("", "&each"):
            out, o = go("chsub" + a[1:], first("&hover=submit" + a), 0); assert made(out) and (out / "made.png").exists(), o
            out, o = go("chpay" + a[1:], pay("&hover=pay" + a), 0); assert json.loads((out / "card-used.json").read_text())["placed"], o
        out, o = go("chpick", [{"goto": page + "pay&menu=in&hover=pick"}, {"wallet": "no-card"}, card, {"type": "#addr", "value": "12 Ex"}, {"click": "#pick"}, {"place": "#pay"}, CONFIRM], 0)
        assert json.loads((out / "card-used.json").read_text())["placed"], o
    def gone():
        # the total rises to an amount another line showed until that moment: the higher amount is new beside the total's words
        # or an amount set over several lines rises beside a total that stays
        for i, more in enumerate(("Express option $160.61&gone", "Express option<br>$160.61&gone", "$<br><i>50</i><br>61", "<i>50</i><br>USD")):
            out, o = go(f"cgone{i}", [{"goto": page + f"pay&fee=down&more={more}"}, {"wallet": "no-card"}, card, {"click": "#pay"}, {"shot": "clicked"}, {"place": "#none"}, CONFIRM], 4, ("changed while its order button was being pressed", "may have ordered"))
            assert not (out / "clicked.png").exists(), (more, o)
        # a higher amount that stays on its line stops nothing
        out, o = go("cmenuhigh", [{"goto": page + "pay&menu=in&more=Express option $160.61"}, {"wallet": "no-card"}, card, {"type": "#addr", "value": "12 Ex"}, {"click": "#pick"}, {"place": "#pay"}, CONFIRM], 0)
        assert json.loads((out / "card-used.json").read_text())["placed"], o
    byKey = lambda h, *x: [{"goto": page + "pay&pop&enter=" + h}, {"wallet": "no-card"}, card, *x, {"place": "#none"}, CONFIRM]
    zipEnter = {"press": "Enter", "on": "#zip"}
    def enter():
        # Enter or Space with the card in can order as a click can: never at a total the page changed just before it (a fee as the card field is left)
        for i, (name, x) in enumerate((("form", zipEnter), ("key", zipEnter), ("form", {"type": "#zip", "value": "94107\n"}), ("form", {"press": "Space", "on": "#pay"}))):
            out, o = go(f"cefee{i}", byKey(name + "&fee=blur", x), 4, ("160.61", "just as the key was to be pressed", "Nothing was pressed")); assert opened(o) == 0, (name, x, o)
    def enter2():
        # changed by the page's own listener on the key's way down: the form isn't sent, and as the page saw the key the owner looks
        for i, x in enumerate((zipEnter, {"press": "Enter"}, {"press": "Space", "on": "#pay"})):
            out, o = go(f"cedown{i}", byKey("form&fee=key", x), 4, ("changed while the key was being pressed", "may have ordered")); assert opened(o) == 0 and "Nothing was pressed" not in o, (x, o)
        # the keyboard went to another frame, whose total nobody held: never told as "Nothing was pressed"
        out, o = go("ceaway", byKey("away", zipEnter), 4, ("did not reach the page", "may have ordered")); assert "Nothing was pressed" not in o, o
    def enter3():
        # beside the approved total the key goes through, once: in a field, wherever the keyboard is
        for i, (h, x) in enumerate((("form", zipEnter), ("key", zipEnter), ("form", {"press": "Enter"}))): sent(f"ceok{i}", h, x)
    def sent(name, h, x):
        out, o = go(name, byKey(h, x), 4, "may have ordered"); assert opened(o) == 1 and "Nothing was pressed" not in o and "held back" not in o, (h, x, o)
    def enter4():
        # so does a newline typed into a field, and Space on the button
        sent("cenl", "form", {"type": "#zip", "value": "94107\n"}); sent("cespace", "form", {"press": "Space", "on": "#pay"})
        # one that only opens the review page: the order button there is pressed as always
        out, o = go("cenext", [{"goto": page + "pay&enter=next"}, {"wallet": "no-card"}, card, zipEnter, {"waitFor": "body:not(:has(#zip)) #pay"}, {"place": "#pay"}, CONFIRM], 0); assert json.loads((out / "card-used.json").read_text())["placed"], o
    box, lab, land = {"check": "#agree"}, {"check": "#lab"}, {"select": "#land", "value": "CA"}
    byBox = lambda h, *x: [{"goto": page + "pay&pop&order=" + h}, {"wallet": "no-card"}, card, *x, {"place": "#none"}, CONFIRM]
    def boxHeld(name, h, x, says):  # nothing is ordered, and the run says why
        box, pressed = ("choice", "made") if x is land else ("box", "pressed")
        out, o = go(name, byBox(h, x), 4, [w.replace("BOX", box).replace("PRESSED", pressed) for w in says]); assert opened(o) == 0, (h, x, o); return o
    def boxSent(name, h, x, n=1):
        out, o = go(name, byBox(h, x), 4, "may have ordered"); assert opened(o) == n and "Nothing was pressed" not in o and "held back" not in o, (h, x, o)
    before, during = ("160.61", "just as the BOX was to be PRESSED", "Nothing was pressed"), ("changed while the BOX was being PRESSED", "may have ordered")
    def tick():
        # ticking a box or choosing from a list with the card in can order as a click can: never at a total the page changed just before it
        for i, (h, x) in enumerate((("box&fee=blur", box), ("box&fee=wait", lab))): boxHeld(f"ckfee{i}", h, x, before)
    def tick2():
        for i, (h, x) in enumerate((("box&ticked&fee=blur", {"uncheck": "#agree"}), ("list&fee=wait", land))): boxHeld(f"ckfeeb{i}", h, x, before)
    def tick3():
        # changed by the page itself as the box goes down or is clicked: the page isn't told the rest
        for f in ("down", "click"): assert "Nothing was pressed" not in boxHeld("ckdown" + f, "box&fee=" + f, box, during)
    def tick4():
        # or as the list tells of its choice, in a shadow root too
        for f in ("", "&shadow"): assert "Nothing was pressed" not in boxHeld("ckland" + f[1:], "list&fee=down" + f, land, during)
    def tick5():
        # beside the approved total each goes through, once
        boxSent("ckbox", "box", box); boxSent("cklab", "box", lab); boxSent("ckoff", "box&ticked", {"uncheck": "#agree"})
    def tick6():
        # a box that is already as wanted isn't touched; one drawn by a script may show its tick later
        boxSent("ckason", "box&ticked", box, 0); boxSent("ckdrawn", "drawn", box); boxSent("cklist", "list", land)
    def tick7():
        # one that only comes on later, at the approved total, is waited for; and the order button is pressed as always after a tick
        boxSent("cklate0", "list&fee=wait&to=50.61", land); boxSent("cklate1", "box&fee=wait&to=50.61", box)
        out, o = go("ckplace", [{"goto": page + "pay&order=box&ticked"}, {"wallet": "no-card"}, card, box, {"place": "#pay"}, CONFIRM], 0); assert json.loads((out / "card-used.json").read_text())["placed"], o
    def tick8():
        # a box in a shadow root, whose change never gets to the window: clicked itself, or by the words beside it that are outside the root
        boxHeld("ckroot", "box&shadow&fee=click", box, during)
        out, o = go("ckrootout", byBox("box&shadow=out&fee=click", {"click": "#words"}), 4, ("changed while its order button was being pressed", "may have ordered")); assert opened(o) == 0, o
    def tick9():
        # a list in a label that belongs to another field is the one that is held, not that field
        for w in ("in", "for"): boxHeld("cklabel" + w, "list&fee=down&lab=" + w, land, during)
    def tick10():
        # and beside the approved total these go through too, once
        boxSent("ckrootok", "box&shadow", box); boxSent("ckrootoutok", "box&shadow=out", {"click": "#words"}); boxSent("cklabelok", "list&lab=in", land)
    def unseen():
        # a choice the hold never saw may have ordered at any total: the run stops and the owner looks
        out, o = go("ckunseen", byBox("list&lab=lie", {"select": "#lie", "value": "CA"}), 4, ("not seen on the list whose total was read", "may have ordered")); assert opened(o) == 1 and "Nothing was pressed" not in o, o
    byClick = lambda h, *x: [{"goto": page + "pay&touch=first&" + h}, {"wallet": "no-card"}, card, *x, CONFIRM]
    click, none = {"click": "#pay"}, {"place": "#none"}
    def letgo():
        # a page that orders as a key comes back up, at a total it raised on the key's way down: nothing is ordered, and the owner looks
        for k in ("ArrowDown", "F2"):
            out, o = go("clkey" + k, byKey("up&fee=key", {"press": k, "on": "#zip"}), 4, ("changed while the key was being pressed", "may have ordered")); assert opened(o) == 0 and "Nothing was pressed" not in o, (k, o)
    def letgo2():
        # the same as the mouse button comes back up, for a click and for the order button; and one that raised it one event before
        for i, (h, x, says) in enumerate((("at=pointerup&fee=touch", (click, none), "may have ordered"), ("at=mouseup&fee=down", (click, none), "may have ordered"),
                                          ("at=mouseup&fee=down", ({"place": "#pay"},), "WAS pressed"), ("at=mousedown&fee=touch", (click, none), "may have ordered"))):
            out, o = go(f"clmouse{i}", byClick(h, *x), 4, ("changed while its order button was being pressed", says)); assert opened(o) == 0 and "Nothing was pressed" not in o, (h, x, o)
    def letgo3():
        # beside the approved total they go through, once
        for k in ("ArrowDown", "F2"): sent("clok" + k, "up", {"press": k, "on": "#zip"})
        for t in ("pointerup", "mouseup"):
            out, o = go("clok" + t, byClick("at=" + t, click, none), 4, "may have ordered"); assert opened(o) == 1 and "held back" not in o and "Nothing was pressed" not in o, (t, o)
    def letgo4():
        # a line break typed first into a field that keeps being drawn again, on a page that has seen the key: not pressed a second time
        out, o = go("clbreak", byKey("key&touch=rewritten&restless=36000", {"type": "#zip", "value": "\n"}), 4, ("drew the field again as the key was being pressed", "already seen a press of it", "may have ordered")); assert opened(o) == 0 and "ressed nothing" not in o and "Nothing was pressed" not in o, o
    byField = lambda h, *x: [{"goto": page + "pay&pop&field=" + h}, {"wallet": "no-card"}, card, *x, CONFIRM]
    down, line, odd = {"press": "ArrowDown", "on": "#odd"}, {"type": "#odd", "value": "94107\n"}, {"click": "#odd"}
    def fieldHeld(name, h, x, what="its order button", says="may have ordered"):
        out, o = go(name, byField(h, *x), 4, (f"changed while {what} was being ", says)); assert opened(o) == 0 and "Nothing was pressed" not in o, (h, x, o)
    def fieldSent(name, h, x):
        out, o = go(name, byField(h, *x), 4, "may have ordered"); assert opened(o) == 1 and "Nothing was pressed" not in o and "held back" not in o, (h, x, o)
    def letgo5():
        # a page that orders on a field's own change, at a total it raised on the key or on the field's input: an arrow in a list, a typed line break
        for i, (h, x) in enumerate((("list&raise=keydown", down), ("list&raise=input", down), ("text&raise=keypress", line))): fieldHeld(f"clchange{i}", h, (x, none), "the key")
    def letgo6():
        # a click on a list that stands open, or on a slider
        for h, x in (("open", {"click": "#ca"}), ("range", odd)): fieldHeld("clinput" + h, h + "&raise=input", (x, none))
    def letgo7():
        # a button whose form goes out after the click that raised the total, and a list that sends its form
        fieldHeld("clsend", "send&raise=click", (odd, none)); fieldHeld("clsendplace", "send&raise=click", ({"place": "#odd"},), says="WAS pressed")
        fieldHeld("clauto", "auto&raise=input", ({"select": "#odd", "value": "CA"}, none), "the choice")
    def letgo8():
        # beside the approved total each goes through, once
        for h, x in (("list", down), ("text", line), ("open", {"click": "#ca"}), ("range", odd)): fieldSent("clfield" + h, h, (x, none))
    def letgo9():
        # the forms too, and a button that no longer names the total once it is pressed
        fieldSent("clautook", "auto", ({"select": "#odd", "value": "CA"}, none)); fieldSent("clbusy", "send&busy", (odd, none))
        out, o = go("clbusyplace", [{"goto": page + "pay&field=send&busy"}, {"wallet": "no-card"}, card, {"place": "#odd"}, CONFIRM], 0); assert json.loads((out / "card-used.json").read_text())["placed"], o
    def heldPay(name, h, back, says=()):
        # an order press with the total going up: back: the ledger says at the end that nothing was ordered
        out, o = go(name, pay(h), 4, says); ls = [json.loads(x) for x in (tmp / f"{name}.jsonl").read_text().splitlines()][1:]; u = json.loads((out / "card-used.json").read_text())
        assert [x["ev"] for x in ls] == ["pressing", "held"][:1 + back] and ls[-1]["status"] == ("checkout started" if back else "ordered, not confirmed") and {x["id"] for x in ls} == {"lsrq_c"}, (name, ls, o)
        assert u["placed"] is not back and ("no longer written down as ordered" in o) is back and ("buy checked" in o) is not back, (name, u, o)
        assert not back or u["at_button"] and not u.get("after", 0) > 1 and "Nothing was pressed" in o and opened(o) == 0, (name, u, o)
        return o
    def heldclose():
        # the page never saw the press: the line that says ordered is taken back. Also on a page that would order at a touch
        heldPay("chback", "&move=2", True, "160.61"); heldPay("chback1", "&move=1&touch=first", True, "160.61"); heldPay("chback2", "&move=2&touch=first", True, "160.61")
    def heldclose2():
        # it may have seen part of it: still ordered, and the owner looks
        heldPay("chdown", "&fee=down", False, "WAS pressed"); assert opened(heldPay("chsaw", "&move=2&touch=rewritten", False, "WAS pressed")) == 1
    def heldclose3():
        # it saw nothing, but something else may have ordered: a button that is off now, a bank's check, a frame from a host nobody knows
        for name, h in (("chgrey", "&grey"), ("chbank", "&then=Please verify your payment"), ("chframe", "&frame=https://pay.test/card.html")): heldPay(name, "&move=1" + h, False, "Nothing was pressed")
    def heldclose4():
        # an order sent as the mouse came over the button, to the shop or elsewhere, done long before anyone looks; one sent, or a window opened, a little later
        for name, h in (("chsent", "&post=/order"), ("chaway", "&post=https://pay.test/order"), ("chlate", "&post=/order&after=2000"), ("chwin", "&win&after=1500")): heldPay(name, "&move=1" + h, False, "Nothing was pressed")
    # a page that raises the total and orders as a field is left: nothing of the order goes out, and the run stops at the new total
    def leftHeld(name, h, *then, n=0, says="160.61"):
        l = [{"goto": page + "pay&pop&" + h}, {"wallet": "no-card"}, card, *then, {"place": "#pay"}, CONFIRM]
        out, o = go(name, l, 4, says); assert opened(o) == n and "Order placed" not in o and "WAS pressed" not in o, (name, o); return o
    def leftfield():
        for i, how in enumerate(("own", "soon", "blur")): leftHeld(f"cleft{i}", "left=" + how)
    def leftfield2():
        for i, how in enumerate(("out", "form")): leftHeld(f"cleftb{i}", "left=" + how)
        leftHeld("clefttab", "left=own", {"press": "Tab"})  # left by a key
    def leftfield3():
        # as the field after the card is left: for the button, for a field, by a click
        zipped = {"type": "#zip", "value": "90210"}
        leftHeld("cleftnext", "enter=none&next&left=own", zipped); leftHeld("clefttype", "enter=none&left=own", zipped); leftHeld("cleftclick", "enter=none&next&left=blur", zipped, {"click": "#pay"}, says="the click was held back")
    def leftfield4():
        # at the approved total it gets all of it, as before
        out, o = go("cleftalone", [{"goto": page + "pay&pop&left=own&alone"}, {"wallet": "no-card"}, card, {"place": "#pay"}, CONFIRM], 4); assert opened(o) == 1, o
    def leftfield5():
        # the keyboard goes straight from one field to the next: an address sheet that closes when it is left stays open between its own two
        # fields. And a field that is off until the one before it is left still gets typed in (type; a fill waits for it to come on by itself, as before)
        for name, h, then in (("cleftsheet", "sheet", [{"click": "#edit"}, {"fill": "#a1", "value": "12 Example Street"}, {"fill": "#a2", "value": "90210"}]), ("cleftwake", "wake", [{"type": "#zip", "value": "90210"}])):
            out, o = go(name, [{"goto": page + "pay&" + h}, {"wallet": "no-card"}, card, *then, {"place": "#pay"}, CONFIRM], 0)  # 0: the order went out, and the shop said so
    def leftfield6():
        # a line with a bigger amount that is no total, as the field is left: it orders. As the field changes, just before: the page gets no more
        # of that moment, so a button it turns on then stays off, and the run stops with nothing ordered
        for name, how, code in (("cleftoffer", "blur", 0), ("cleftoffer2", "change", 4)):
            out, o = go(name, [{"goto": page + "pay&offer=" + how}, {"wallet": "no-card"}, card, {"place": "#pay"}, CONFIRM], code); assert code == 0 or "switched off" in o and "Order placed" not in o, (name, o)
    sub, tail = {"click": "#submit"}, [{"goto": page + "pay"}, card, {"place": "#pay"}, CONFIRM]
    shelf = "https://checkout.test/cart.html#"
    def cartPay(name, h, code, says=()):
        # an order press on a page that lists what is ordered, where something other than the total changes. code 4: no order goes out
        out, o = go(name, [{"goto": shelf + h}, {"wallet": "no-card"}, card, {"place": "#pay"}, CONFIRM], code, says); u = json.loads((out / "card-used.json").read_text())
        last = json.loads((tmp / f"{name}.jsonl").read_text().splitlines()[-1]); assert code == 0 or "Order placed" not in o, (name, o)
        return u["placed"], last["status"], o
    OTHER = "the cart changed while the total stayed the same"
    def cartHeld(name, h):  # the page never saw the press, so the buy isn't written down as ordered either
        placed, status, o = cartPay(name, h, 4, (OTHER, "Nothing was pressed", "no longer written down as ordered")); assert not placed and status == "checkout started", (name, o)
    def samecart():
        # another item, or another size of it, at the same total, just as the button is to be pressed
        cartHeld("scname", "do=name&move=2"); cartHeld("scsize", "do=size&move=1&lay=block"); cartHeld("scdrop", "do=drop&move=2")
    def samecart2():
        # another count of it, on the line, on a line of its own or in a field; and two counts that change places
        cartHeld("scqty", "do=qty&move=2"); cartHeld("scfield", "do=qty&move=2&lay=field"); cartHeld("sctrade", "do=trade&move=2&lay=block")
    def samecart3():
        # the prices of two items, a line more that is free for now, and two counts in fields that change places
        cartHeld("scprice", "do=price&move=2"); cartHeld("sctrial", "do=trial&move=1"); cartHeld("sctradef", "do=trade&move=1&lay=field")
    def samecart4():
        # as the mouse button goes down: the page saw part of the press, so the owner looks. And the order made without paying (run 1 of a coupon)
        for name, h in (("scdown", "do=name&down"), ("scdownq", "do=qty&down&lay=field")):
            placed, status, o = cartPay(name, h, 4, "changed while its order button was being pressed"); assert placed and status == "ordered, not confirmed", (name, o)
        out, o = go("scsub", [{"goto": shelf + "submit&do=name&move=2"}, {"wallet": "no-card"}, {"expect": "60.61"}, {"click": "#submit"}, {"shot": "made"}], 4, (OTHER, "Nothing was pressed")); assert not (out / "made.png").exists(), o
    def samecart5():
        # what is no other cart is pressed as before: a countdown, the stock count, an offer to pay in parts, a word of the page's own, the button's words
        for name, h in (("scclock", "clock"), ("scleft", "do=left&move=2"), ("sclater", "do=later&move=2&lay=block"), ("sctoast", "do=toast&move=2&lay=field"), ("scbusy", "do=busy&down")): cartPay(name, h, 0)
    def samecart7():
        # a size that reads like a clock, and a free trial with no amount on its lines
        cartHeld("scratio", "do=ratio&move=2&lay=block"); cartHeld("scclub", "do=club&move=2")
    # the cart a practice run read at the order button, and a real run held to it (--cart)
    WALKED, CONTACT = "the cart at the order button (its items, prices or delivery days) is not the one the practice run saw", {"email": "pat@example.com", "phone": "+1 604 555 0188", "name": "Pat Example",
        "address": {"line1": "77 Alder Way", "city": "Vancouver", "state": "BC", "postal_code": "V6B 6B1", "country": "CA"}}
    def whoever(name): f = tmp / f"{name}-c.json"; f.write_text(json.dumps(CONTACT)); f.chmod(0o600); return str(f)
    def walkTo(name, h="", *x, top="50.61", page_=shelf, mid=(), code=0):
        o = rec("run", "--dry", "--steps", steps(name, [{"goto": page_ + h}, *mid, {"place": "#pay"}]), "--contact", whoever(name), "--out", str(tmp / name),
                "--allow-host", "checkout.test", *(["--max-total", top] if top else []), *x, code=code)
        return tmp / name / "cart.json", res_of(o)["place_check"], o
    def bought(name, cart, h="", code=0, says=(), l=None):
        led = tmp / f"{name}.jsonl"; led.write_text(json.dumps({k: v for k, v in ask.items() if k != "coupon"}) + "\n"); out = tmp / name
        o = rec("run", "--steps", steps(name, l or [{"goto": shelf + h}, {"wallet": "no-card"}, card, {"place": "#pay"}, CONFIRM]), "--card", str(cardf), "--contact", whoever(name), "--out", str(out),
                "--allow-host", "checkout.test", "--max-total", "50.61", "--ledger", str(led), "--buy-id", "lsrq_c", "--cart", str(cart), code=code)
        for x in (says,) if isinstance(says, str) else says: assert x in o, (name, x, o)
        u = json.loads((out / "card-used.json").read_text()) if (out / "card-used.json").exists() else {}
        assert code == 0 or "Order placed" not in o and not u.get("placed"), (name, u, o)
        return o
    def walkcart():
        # the cart of the practice run gets its order, days later and with the real name, address and order number on the page; one with an item more, one item
        # fewer or another name for it doesn't
        from urllib.parse import quote, urlencode
        due = lambda n: time.strftime("%a, %b %-d", time.localtime(time.time() + n * 86400))
        days = lambda w, d, o: "&" + urlencode([("who", w), ("who", "Order #" + o), ("due", "Arrives " + d)], quote_via=quote)
        f, pc, o = walkTo("wkept", days("Dry Run, 123 Test Street, Vancouver BC V6B 6B1", due(4), "A1001"))
        assert pc["cart_kept"] is True and pc["would_press"] is True and f.stat().st_mode & 0o777 == 0o600, pc
        kept = f.read_text(); assert not any(x in kept for x in ("Steel", "Vancouver", "50.61")), kept
        bought("wsame", f, days("Pat Example, 77 Alder Way, Vancouver BC V6B 6B1", due(7), "B2002"))
        bought("wslow", f, days("Pat Example, 77 Alder Way, Vancouver BC V6B 6B1", due(18), "B2002"), 4, (WALKED, "buy cancel"))  # the same cart, two weeks later
    def walkcart5():
        f = walkTo("wkept5")[0]
        for name, h in (("wmore", "with=1 x Gift cap $0.00"), ("wname", "named=Copper rod")): bought(name, f, h, 4, (WALKED, "buy cancel"))
    def walkcart6():
        # the first run of a coupon, which makes the order without paying it: held to the cart its walk read at Submit Order
        sub = [{"wallet": "no-card"}, {"expect": "60.61"}, {"click": "#submit"}, {"wait": 300}]
        o = rec("run", "--dry", "--steps", steps("wcoup", [{"goto": shelf + "submit"}, {"place": "#submit"}]), "--out", str(tmp / "wcoup"), "--allow-host", "checkout.test", "--max-total", "60.61")
        f = tmp / "wcoup" / "cart.json"; assert res_of(o)["place_check"]["cart_kept"] is True, o
        for name, h, code in (("wcsame", "", 0), ("wcmore", "&with=1 x Gift cap $0.00", 4)):
            out, o = go(name, [{"goto": shelf + "submit" + h}, *sub], code, more=("--cart", str(f))); assert made(out) == (code == 0) == (out / "cart-checked.json").exists() and (WALKED in o) == (code == 4), (name, o)
        go("wcsame", pay(), 0, out=tmp / "wcsame", more=("--cart", str(f)))  # the run that pays it has no step for Submit Order
    def walkcart7():
        # the order is made by one run and paid by the next, which has no step for that button: only after the first one pressed it on the walked cart
        f, g = walkTo("wtwo")[0], walkTo("wtwo2")[0]; l = [{"goto": page + "pay"}, {"wallet": "no-card"}, card, {"place": "#pay:visible"}, CONFIRM]
        make = lambda h="": [{"goto": shelf + h}, {"click": "#pay"}]; note = lambda name: (tmp / name / "cart-checked.json"); NO = "no earlier run of this buy pressed it on that cart"
        bought("wmade", f, l=make()); assert note("wmade").stat().st_mode & 0o777 == 0o600
        bought("wmade", g, code=2, says=NO, l=l)  # another walk's cart
        bought("wmade", f, l=l); assert json.loads((tmp / "wmade" / "card-used.json").read_text())["placed"]
        # a press held back for its cart, and one that never went through, leave no note
        for name, h, says in (("wheld", "with=1 x Gift cap $0.00", WALKED), ("woff", "off", ())):
            bought(name, f, code=4, says=says, l=make(h)); assert not note(name).exists(), name; bought(name, f, code=2, says=NO, l=l)
    def walkcart2():
        # a practice run with no --max-total (requote's) keeps it as well, also when the shop writes its items a little later; the next one can be held to it with no card
        f, pc, o = walkTo("wread", "late", top=None); assert pc["cart_kept"] is True, pc
        assert walkTo("wsame2", "late", "--cart", str(f))[1]["cart_same"] is True
        pc = walkTo("wless", "with=Sale $1.00", "--cart", str(f))[1]; assert pc["cart_same"] is False and pc["would_press"] is False and pc["why"] == WALKED, pc
    def walkcart3():
        # a shop that makes the order before it is paid (JLCPCB): the practice run ends at that button, the real run clicks it and pays on the page after it
        lst = lambda h="": [{"goto": shelf + h}, {"click": "#pay"}]
        f = walkTo("wsub")[0]; then = [{"goto": page + "pay"}, {"wallet": "no-card"}, card, {"place": "#pay:visible"}, CONFIRM]
        bought("wsubsame", f, l=lst() + then); o = bought("wsubmore", f, code=4, says=(WALKED, "stopped before step 2, nothing pressed"), l=lst("with=1 x Gift cap $0.00") + then)
        assert not (tmp / "wsubmore" / "card-used.json").exists(), o
        # steps that never press that button, or press an order button before it, don't start; nor does a file that is no kept cart
        for name, l, says in (("wnone", then, "no step presses #pay,"), ("wearly", [{"goto": shelf}, {"place": "#odd"}, {"click": "#pay"}, CONFIRM], "before step 3")): bought(name, f, code=2, says=says, l=l)
        bad = tmp / "wbad.json"; bad.write_text('{"v": 1}'); bad.chmod(0o600); bought("wbadrun", bad, code=2, says="is not a cart that a practice run kept")
    def walkcart4():
        r = subprocess.run(["node", str(CORE / "test_kept_cart.mjs")], capture_output=True, text=True, timeout=200); assert r.returncode == 0 and r.stdout.strip() == "ok", r.stdout + r.stderr
    def practice(name, h, *x, top="50.61", code=0):
        # a practice run that gets to the card field (nothing is typed there), then does x
        o = rec("run", "--dry", "--steps", steps(name, [{"goto": page + "pay&pop&" + h}, card, *x, {"place": "#pay"}]), "--out", str(tmp / name),
                "--allow-host", "checkout.test", *(["--max-total", top] if top else []), code=code)
        r = json.loads([l for l in o.splitlines() if l.startswith("{")][-1]); assert opened(o) == 0 and not (tmp / name / "card-used.json").exists(), o
        return r, o
    def dryhold():
        # past the card field a practice run holds a box, a list, a click and a key to the total as a real run does, and they go through beside it
        tick, pick, year = {"check": "#agree"}, {"select": "#land", "value": "CA"}, time.localtime().tm_year + 3
        r, o = practice("dhbox", "order=box&calm", tick, {"click": "h1"}, {"press": "Tab"}, {"uncheck": "#agree"}); assert r["held_steps"] == [3, 4, 5, 6] and r["place_check"]["would_press"] is True, o
        # the lists for the card's expiry get a made-up one, as a real run would choose it
        r, o = practice("dhlist", "order=list&calm&exp", pick, {"select": "#mm", "value": "$card.exp_month"}, {"select": "#yyyy", "value": "$card.exp_year"}, {"expect": f"Expires 12 in {year}"})
        assert r["held_steps"] == [3, 4, 5] and r["place_check"]["would_press"] is True, o
    def dryhold3():
        # the card says 1 and 2030, and the shop's lists say 01 and 30, or 1 and 2030: in a real run the month and the year are chosen either way
        jan = tmp / "jan.json"; c = json.loads(cardf.read_text()); c["card"].update(exp_month=1, exp_year=time.localtime().tm_year + 3); jan.write_text(json.dumps(c)); jan.chmod(0o600)
        dates = [{"select": "#mm", "value": "$card.exp_month"}, {"select": "#yyyy", "value": "$card.exp_year"}]
        for name, h, says in (("dhshort", "exp=short", f"Expires 01 in {str(c['card']['exp_year'])[-2:]}"), ("dhlong", "exp", f"Expires 1 in {c['card']['exp_year']}")):
            rec("run", "--steps", steps(name, [{"goto": page + "pay&" + h}, {"wallet": "no-card"}, card, *dates, {"expect": says}, {"place": "#pay"}, CONFIRM]), "--card", str(jan), "--out", str(tmp / name),
                "--allow-host", "checkout.test", "--max-total", "50.61")
    def dryhold2():
        # the total goes up as the box is clicked, or as the list changes; and it is above the approved one before the step
        for i, (h, x, says) in enumerate((("order=box&calm&fee=click", {"check": "#agree"}, "while the box was being pressed"), ("order=list&calm&fee=down", {"select": "#land", "value": "CA"}, "while the choice was being made"))):
            r, o = practice(f"dhup{i}", h, x, code=4); assert says in r["stopped"] and r["held_steps"] == [] and "may have ordered" not in o, o
        r, o = practice("dhlow", "order=box&calm", {"check": "#agree"}, top="40.00", code=4); assert "50.61" in r["stopped"] and "stopped before step 3, nothing pressed" in r["stopped"], o
        # with no total to hold to, the steps are done and not held
        r, o = practice("dhnone", "order=box&calm", {"check": "#agree"}, top=None); assert "held_steps" not in r and r["place_check"]["totals"] == ["50.61"], o
    def dryhold4():
        # which option is the card's month, on the lists shops use; and a list that counts from 0, where the value 01 is February
        r = subprocess.run(["node", str(CORE / "test_month_list.mjs")], capture_output=True, text=True, timeout=200); assert r.returncode == 0 and r.stdout.strip() == "ok", r.stdout + r.stderr
        jan = tmp / "jan0.json"; c = json.loads(cardf.read_text()); c["card"].update(exp_month=1, exp_year=time.localtime().tm_year + 3); jan.write_text(json.dumps(c)); jan.chmod(0o600)
        rec("run", "--steps", steps("dhzero", [{"goto": page + "pay&exp=zero"}, {"wallet": "no-card"}, card, {"select": "#mm", "value": "$card.exp_month"}, {"select": "#yyyy", "value": "$card.exp_year"}, {"expect": f"Expires 00 in {c['card']['exp_year']}"},
            {"place": "#pay"}, CONFIRM]), "--card", str(jan), "--out", str(tmp / "dhzero"), "--allow-host", "checkout.test", "--max-total", "50.61")
        # a box that presses the order button by the page's own script: held back, and the step isn't one that went through
        r, o = practice("dhorder", "order=box", {"check": "#agree"}, code=4); assert "held back" in r["stopped"] and r["held_steps"] == [], o
    def samecart6():
        # what counts as another cart, on the layouts shops use
        r = subprocess.run(["node", str(CORE / "test_cart_lines.mjs")], capture_output=True, text=True, timeout=200)
        assert r.returncode == 0 and r.stdout.strip() == "ok", r.stdout + r.stderr
    def coupon2():
        # --- the run that pays, after run 1 left its note in the buy's folder ---
        out, o = go("cmade3", first(), 0); assert made(out), o
        # run 2 never makes an order: Submit Order before the card is typed is refused, whatever the page shows and whether run 1 was done
        bad = [{"goto": page + "submit&total=160.61&w=card"}, sub]
        for name, l, o2 in (("crun2", bad + tail, None), ("crun2b", bad + tail[:1] + tail[2:], None), ("crun2c", [{"goto": page + "submit"}, sub] + tail, tmp / "cmade3"),
                            ("crun2d", [{"goto": page + "submit"}, {"press": "Enter", "on": "#next"}] + tail, tmp / "cmade3")):
            out, o = go(name, l, 4, "only the run without the card makes the order", out=o2); assert not (out / "card-used.json").exists() and (o2 or not made(out)), (name, o)

    def coupon3():
        out, o = go("cmade5", first(), 0); assert made(out), o   # its own run 1: the parts run at the same time
        # its one "Pay" on the order's row opens the payment page: after run 1 only, once, saying no more than that, with no saved card
        row, opened = lambda h="": [{"goto": page + "list" + h}, {"click": "#topay"}], {"waitFor": "text=Amount due"}
        go("cpay0", row() + tail[1:], 4, "only the run without the card makes the order")
        for name, l, says in (("cpaytwice", [*row(), opened, *row()] + tail[1:], "only the run without"), ("cpaysum", row("&words=Pay $60.61") + tail[1:], "only the run without"),
                              ("cpayword", row("&words=Submit order <b>Pay</b>")[:1] + [{"click": "#topay b"}] + tail[1:], "only the run without"),
                              ("cpaysaved", row("&w=card") + tail[1:], "saved card"), ("cpayplace", [{"goto": page + "pay"}, {"click": "#pay"}] + tail[1:], "only the run without")):
            out, o = go(name, l, 4, says, out=tmp / "cmade5"); assert not (out / "card-used.json").exists(), (name, o)
        out, o = go("cpayrow", [*row(), opened] + tail[1:], 0, out=tmp / "cmade5"); assert json.loads((out / "card-used.json").read_text())["placed"], o

    def coupon4():
        # run 2: exactly 50.61, with the approved coupon named; nothing typed otherwise
        out, o = go("cpay", pay(), 0); assert json.loads((out / "card-used.json").read_text())["placed"], o
        for name, h, says in (("cgone", "&nocoupon=1&total=60.61", "60.61"), ("cless", "&off=5.00&total=55.61", "55.61"), ("cmore", "&off=20.00&total=40.61", "40.61"),
                              ("cname", "&coupon=NEW100", "doesn't name the approved coupon"), ("cunnamed", "&nocoupon=1", "doesn't name the approved coupon"),
                              ("coff", "&off=9.00", "coupon's 10.00"), ("cstill", "&more=Grand total $60.61", "60.61")):
            out, o = go(name, pay(h), 4, says); assert not (out / "card-used.json").exists(), (name, o)

    def coupon5():
        out, o = go("clate", pay("&late=1"), 4, "60.61"); assert not json.loads((out / "card-used.json").read_text()).get("placed"), o
        # no coupon in the ask: as before, a run without the card isn't held to any of this
        plain = {k: v for k, v in ask.items() if k != "coupon"}
        out, o = go("cplain", [{"goto": page + "submit&total=70.00"}, sub, {"goto": page + "pay"}], 0, ledger=plain); assert not made(out), o
        go("cplainpay", pay("&nocoupon=1"), 0, ledger=plain)

    # what the pressing parts use: a ledger file of the part's own, and a run that writes to it
    def ledger_of(part): f = tmp / f"{part}.jsonl"; f.write_text(""); return f
    def gol(name, l, ledger, code, top="37.63"):
        out = tmp / name
        return out, rec("run", "--steps", steps(name, confirmed(l)), "--card", str(cardf), "--out", str(out), "--allow-host", "checkout.test", "--max-total", top,
                        "--ledger", str(ledger), "--buy-id", "lsrq_p", code=code)
    used = lambda out: json.loads((out / "card-used.json").read_text())
    def pressing():
        # --- the ledger's line is written before the press; a ledger that can't be written stops it with nothing pressed ---
        go, led, shut = gol, ledger_of("pressing"), tmp / "nodir" / "buys.jsonl"
        go("pressno", FILL + [{"place": "text=Submit Order"}], led, 4); assert led.read_text() == "", "no button, no line"
        out, o = go("pressyes", FILL + [{"place": "#place"}], led, 0); l = [json.loads(x) for x in led.read_text().splitlines()]
        assert len(l) == 1 and (l[0]["ev"], l[0]["id"], l[0]["status"]) == ("pressing", "lsrq_p", "ordered, not confirmed") and l[0]["at"].endswith("+00:00"), l
        out, o = go("pressshut", FILL + [{"place": "#place"}], shut, 4)
        assert "ledger could not be written" in o and "nothing pressed" in o and not json.loads((out / "card-used.json").read_text()).get("placed"), o
        led.write_text('{"torn'); go("presstorn", FILL + [{"place": "#place"}], led, 0); l = led.read_text().splitlines(); assert l[0] == '{"torn' and json.loads(l[1])["ev"] == "pressing", l

    def pressing2():
        go, led = gol, ledger_of("pressing2")
        # --- pressed after the card and no order button after it: the order may be in. The button still there: it isn't ---
        out, o = go("clickgone", FILL + [{"press": "Tab"}, {"place": "text=Submit Order"}], led, 4); u = used(out)
        assert u["after"] == 2 and not u["at_button"] and "may have ordered" in o and "was not placed" not in o, (u, o)
        out, o = go("clickthere", FILL + [{"press": "Tab"}, {"place": "#place"}], led, 4, "40.00"); assert used(out)["at_button"] and not used(out).get("placed"), o
        for i, x in enumerate(({"press": "Enter", "on": "#zip"}, {"click": "text=Place order"})):   # a press that may be the order button itself
            out, o = go(f"unsure{i}", FILL + [x, {"place": "#place"}], led, 4, "40.00"); assert used(out)["unsure"] and not used(out)["at_button"], (x, o)

    def pressing3():
        go, led = gol, ledger_of("pressing3")
        # the order button already shows: a click on its wrapper or on a second button, or a typed newline, may have ordered it
        cc = lambda h: [{"goto": "https://checkout.test/buttons.html" + h}, {"type": "#cc", "value": "$card.number"}]
        for i, x in enumerate(({"click": "#wrap"}, {"click": "#second"}, {"type": "#zip", "value": "10001\n"})):
            out, o = go(f"maybe{i}", cc("#all") + [x, {"place": "#place"}], led, 4, "40.00"); u = used(out)
            assert u["unsure"] and not u["at_button"] and "may have ordered" in o and "was not placed" not in o, (x, u, o)
        # the button only showed up after the last press: that press can't have ordered it
        out, o = go("stepthere", cc("#step") + [{"click": "#go"}, {"place": "#place"}], led, 4, "40.00"); u = used(out)
        assert u["at_button"] and not u.get("unsure") and "was not placed" in o and "may have ordered" not in o, (u, o)

    def pressing4():
        go, led = gol, ledger_of("pressing4")
        # its own time limit: the run ends and leaves nothing unscanned behind
        t = time.time(); out = tmp / "limit"
        o = rec("run", "--steps", steps("limit", confirmed(FILL + [{"wait": 30000}, {"place": "#place"}])), "--card", str(cardf), "--out", str(out), "--allow-host", "checkout.test",
                "--max-total", "37.63", "--ledger", str(led), "--buy-id", "lsrq_p", "--limit", "8", code=1)
        assert time.time() - t < 28 and "killed" in o and not list(out.glob(".stage-*")) and not (out / "checkout.webm").exists(), o
        out, o = go("onlytyped", FILL + [{"place": "text=Submit Order"}], led, 4); u = used(out); assert u["typed"] and not u["at_button"] and "may have ordered" in o and "was not placed" not in o, (u, o)
        assert "go together" in rec("run", "--steps", steps("half", []), "--card", str(cardf), "--out", str(tmp / "half"), "--allow-host", "checkout.test", "--max-total", "1", "--ledger", str(led), code=2)

    def mask():
        # --- a page that echoes the number as text: the echoed line is masked too ---
        out, o = run("echo", [{"goto": "https://checkout.test/echo.html"}, {"type": "#cc", "value": "$card.number"}, {"wait": 500}, {"shot": "typed"}])
        assert "Total" in ocr(out / "typed.png")
        # --- echoed in separate 4-digit spans (no long run to mask): caught by OCR, everything deleted, exit 3 ---
        out, o = run("echospans", [{"goto": "https://checkout.test/echospans.html"}, {"type": "#cc", "value": "$card.number"}, {"wait": 500}, {"shot": "typed"}], code=3)
        assert "card number showed" in o and not [f for f in out.iterdir() if f.name != "card-used.json"], "nothing unscanned is left: " + o
        # --- an address echoed with its phone is masked as a plain bar: rows of discs OCR as digit runs (one passed Luhn on Adafruit) ---
        out, o = run("addr", [{"goto": "https://checkout.test/address.html"}, {"wait": 300}, {"shot": "addr"}])
        sharp = tmp / "addr-sharp.png"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(out / "addr.png"), "-vf", "scale=iw*3:ih*3:flags=lanczos,format=gray,lutyuv=y='if(lt(val,235),0,255)'", str(sharp)], check=True)
        for f in (out / "addr.png", sharp):
            t = ocr(f); assert "Total" in t or f == sharp, t; assert not re.search(r"\d{4}", re.sub(r"37\.63", "", t)), f"digits read from the masked address: {t}"
        # --- a dry run that fills an email the recorder draws as discs, a tick beside it: recorded and scanned clean ---
        o = dryrun("mtick", [{"goto": "https://checkout.test/masked-tick.html"}, {"fill": "#email", "value": "dry-run@example.com"}, {"wait": 300}, {"shot": "filled"}])
        r = json.loads([l for l in o.splitlines() if l.startswith("{")][-1]); assert r["card_number_seen"] is False and (tmp / "mtick" / "filled.png").exists(), r
        # --- a filled field is one plain bar, not a row of discs: the discs of two fields read as "2080800086086 66666660066680" in a clean
        # frame (2026-12-28), and one such run in ten passes Luhn. An empty field shows nothing, a placeholder still reads ---
        dryrun("mrows", [{"goto": "https://checkout.test/masked-rows.html"}, {"fill": "#email", "value": "dry-run@example.com"}, {"fill": "#phone", "value": "415 555 0100"},
                         {"fill": "#addr", "value": "1 Example Street, Unit"}, {"fill": "#pw", "value": "not-a-password"}, {"wait": 300}, {"shot": "rows"}])
        def edges(y, rows=tmp / "mrows" / "rows.png"):  # light-to-dark and dark-to-light changes along one pixel row of the field: a bar has 2, 19 discs have 38
            px = subprocess.run(["ffmpeg", "-v", "error", "-i", str(rows), "-vf", f"crop=420:1:20:{y},format=gray", "-f", "rawvideo", "-"], capture_output=True, check=True).stdout
            assert len(px) == 420, len(px); dark = [b < 200 for b in px]; return sum(a != b for a, b in zip([False] + dark, dark + [False]))
        got = {name: [edges(y + k) for k in (12, 15, 18)] for name, y in (("email", 20), ("phone", 70), ("addr", 120), ("pw", 170), ("empty", 220))}
        assert got.pop("empty") == [0, 0, 0] and all(v == [2, 2, 2] for v in got.values()), got
        t = ocr(tmp / "mrows" / "rows.png"); assert "Apartment" in t and "37.63" in t and not re.search(r"\d{4}", t), t
        # --- a page that fades every style over a minute ("transition: all"): the bar is there at once, in a field and over an echoed phone ---
        dryrun("mfade", [{"goto": "https://checkout.test/masked-fade.html"}, {"fill": "#email", "value": "dry-run@example.com"}, {"fill": "#phone", "value": "415 555 0100"},
                         {"fill": "#addr", "value": "1 Example Street, Unit"}, {"fill": "#pw", "value": "not-a-password"}, {"shot": "fade"}])
        got = {name: [edges(y + k, tmp / "mfade" / "fade.png") for k in (12, 15, 18)] for name, y in (("email", 20), ("phone", 70), ("addr", 120), ("pw", 170), ("echo", 270), ("empty", 220))}
        assert got.pop("empty") == [0, 0, 0] and all(v == [2, 2, 2] for v in got.values()), got
        # --- card fields in shadow roots (attachShadow and declarative) are masked ---
        out, o = run("shadow", [{"goto": "https://checkout.test/shadow.html"}, {"type": "#open >> #in", "value": "$card.number"},
                                {"type": "#decl >> #in", "value": "$card.number"}, {"wait": 300}, {"shot": "typed"}])
        assert json.loads([l for l in o.splitlines() if l.startswith("{")][-1])["card_number_seen"] is False
        # --- a field that turns the mask off, or an element that isn't a field: nothing typed ---
        for sel in ("#cc", "#div"):
            out, o = run("unmasked" + sel[1:], [{"goto": "https://checkout.test/unmasked.html"}, {"type": sel, "value": "$card.number"}], code=4)
            assert "not a text field the mask covers" in o and not (out / "card-used.json").exists(), o

    def hosts():
        # --- a link off the merchant: no step acts on the other host; a popup is recorded and scanned too ---
        out, o = run("nav", [{"goto": "https://checkout.test/nav.html"}, {"click": "#go"}, {"type": "#cc", "value": "$card.number"}], code=4)
        assert "now at other.test" in o and "not https on checkout.test" in o and not (out / "card-used.json").exists(), o
        out, o = run("popup", [{"goto": "https://checkout.test/nav.html"}, {"click": "#pop"}, {"wait": 1500}])
        assert (out / "popup-1.webm").exists() and "a popup opened: other.test" in o, o
        # --- killed halfway: the unscanned recording is deleted ---
        pr = subprocess.Popen(["node", str(CORE / "buy_record.mjs"), "run", "--steps", steps("kill", [{"goto": "https://checkout.test/"}, {"wait": 30000}]),
                               "--card", str(cardf), "--out", str(tmp / "kill"), "--allow-host", "checkout.test", "--max-total", "37.63"],
                              env=ENV, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        for l in pr.stdout:
            if l.startswith("step 2"): break
        time.sleep(2); pr.terminate(); pr.wait(30)
        assert pr.returncode != 0 and not list((tmp / "kill").iterdir()), list((tmp / "kill").iterdir())

    def dry():
        # --- a dry run: card fields only checked, address placeholders, totals read at the button and nothing pressed, no card-used ---
        out = tmp / "dry"
        o = rec("run", "--dry", "--steps", steps("dry", FILL + [{"place": "#place"}, {"shot": "after"}]), "--out", str(out), "--allow-host", "checkout.test", "--max-total", "37.63")
        res = json.loads([l for l in o.splitlines() if l.startswith("{")][-1])
        assert res["dry"] is True and res["stopped"] is None and res["card_number_seen"] is False, res
        cf = res["card_fields"]; assert [c["token"] for c in cf] == ["$card.number", "$card.billing_address.postal_code", "$card.number", "$card.exp", "$card.cvc"], cf
        assert all(c["masked"] for c in cf) and [c["cross_origin"] for c in cf] == [False, False, True, True, True], cf
        assert res["place_check"]["would_press"] is True and "37.63" in res["place_check"]["totals"] and res["place_check"]["button_found"], res
        assert any(f["cross_origin"] and any(x["autocomplete"] == "cc-number" for x in f["fields"]) for f in res["survey"]), res["survey"]
        assert not (out / "card-used.json").exists() and not (out / "after.png").exists(), "place ends a dry run; nothing marks a card"
        assert "Order placed" not in subprocess.run(["tesseract", str(out / "filled.png"), "-"], capture_output=True, text=True).stdout
        o = rec("run", "--dry", "--steps", steps("dryhi", [{"goto": "https://checkout.test/#higher"}, {"place": "#place"}]), "--out", str(tmp / "dryhi"),
                "--allow-host", "checkout.test", "--max-total", "37.63")
        pc = json.loads([l for l in o.splitlines() if l.startswith("{")][-1])["place_check"]
        assert pc["would_press"] is False and "41.00" in pc["why"], pc
        # an unmasked field is a finding in a dry run, not a stop
        o = rec("run", "--dry", "--steps", steps("dryun", [{"goto": "https://checkout.test/unmasked.html"}, {"fill": "#cc", "value": "$card.number"}]),
                "--out", str(tmp / "dryun"), "--allow-host", "checkout.test")
        assert "NOT masked" in o, o
        # an optional click that isn't on the page is skipped; one that is, is pressed
        o = rec("run", "--dry", "--steps", steps("dryopt", [{"goto": "https://checkout.test/"}, {"click": "#no-such-button", "optional": 1500},
                                                            {"fill": "#email", "value": "x@example.com"}]), "--out", str(tmp / "dryopt"), "--allow-host", "checkout.test")
        assert "optional: not on the page, skipped" in o and "step 3" in o and '"stopped": null' in o.replace('"stopped":null', '"stopped": null'), o

    def contact():
        # --- a dry run types placeholders, never the file's own email, phone, name or street; it keeps the file's city, state and
        # zip, so the place check reads the quote for the person's area, and masks those three ---
        out = tmp / "cdry"
        o = rec("run", "--dry", "--steps", steps("cdry", CSTEPS + [{"place": "#place"}]), "--contact", str(contactf), "--out", str(out),
                "--allow-host", "checkout.test", "--max-total", "37.63")
        res = json.loads([l for l in o.splitlines() if l.startswith("{")][-1])
        assert res["contact_seen"] is False and res["stopped"] is None and "$contact.email" in o and not private(o), o
        assert res["place_check"]["would_press"] is True and res["place_check"]["totals"] == ["37.63"], res["place_check"]  # the San Francisco quote
        t = ocr(out / "side.png"); assert "Your information" in t and "37.63" in t and "Dry Run" in t and not private(t) and "Francisco" not in t, t
        # a different total for the address: the place check says a real run would stop
        o = rec("run", "--dry", "--steps", steps("cdry2", CSTEPS + [{"place": "#place"}]), "--contact", str(contactf), "--out", str(tmp / "cdry2"),
                "--allow-host", "checkout.test", "--max-total", "35.00")
        assert "would stop" in o and "37.63" in o, o
        # no --contact: the New York placeholder, $5.87 shipping
        o = rec("run", "--dry", "--steps", steps("cdry3", CSTEPS + [{"place": "#place"}]), "--out", str(tmp / "cdry3"), "--allow-host", "checkout.test", "--max-total", "35.00")
        assert '"would_press": true' in o.replace('"would_press":true', '"would_press": true') and "35.00" in o, o
        # a real run types the file: echoed in the sidebar but masked, logged only by token
        o = creal("creal", CSTEPS + [{"place": "#place"}], "--contact", str(contactf), code=0)
        res = json.loads([l for l in o.splitlines() if l.startswith("{")][-1])
        assert res["contact_seen"] is False and res["card_number_seen"] is False and not private(o), o
        t = ocr(tmp / "creal" / "side.png"); assert "Your information" in t and "37.63" in t and not private(t), t
        # the name over two elements: each word is masked on its own
        split = [dict(s, goto="https://checkout.test/contact.html#split") if "goto" in s else s for s in CSTEPS]
        o = creal("csplit", split, "--contact", str(contactf), code=0)
        assert '"contact_seen": false' in o.replace('"contact_seen":false', '"contact_seen": false'), o
        t = ocr(tmp / "csplit" / "side.png"); assert "Your information" in t and not private(t), t
        # a chosen option, a button's value, a placeholder, a phone over three elements, a same-origin and a cross-origin frame
        echo = [{"goto": "https://checkout.test/contact-echo.html"}, {"fill": "#email", "value": "$contact.email"},
                {"fill": "#phone", "value": "$contact.phone"}, {"fill": "#name", "value": "$contact.name"},
                {"fill": "#line1", "value": "$contact.address.line1"}, {"fill": "#city", "value": "$contact.address.city"},
                {"fill": "#zip", "value": "$contact.address.postal_code"}, {"click": "#next"}, {"wait": 1500}, {"shot": "echo"}]
        o = creal("cecho", echo, "--contact", str(contactf), code=0)
        assert '"contact_seen": false' in o.replace('"contact_seen":false', '"contact_seen": false'), o
        t = ocr(tmp / "cecho" / "echo.png"); assert "Echoes" in t and "Frame" in t and not private(t), t  # the split phone masks its whole short line
        # the name drawn on a canvas, which the mask can't see: the OCR reads it, everything is deleted, exit 3
        o = creal("ccanvas", [{"goto": "https://checkout.test/canvas-name.html"}, {"fill": "#name", "value": "$contact.name"}, {"click": "#next"},
                              {"wait": 800}, {"shot": "canvas"}], "--contact", str(contactf), code=3)
        assert "contact details" in o and not private(o) and not [f for f in (tmp / "ccanvas").iterdir()], o

    def session():
        # --- --session signs the fresh browser in; the account's saved address (the contact file's values) is masked in a dry run ---
        o = dryrun("sess", [{"goto": "https://checkout.test/session.html"}, {"expect": "Signed in as"}, {"wait": 300}, {"shot": "acct"}],
                   "--session", str(sessf), "--contact", str(contactf), max_total=None)
        r = res_of(o); assert "signed in: 1 cookies" in o and r["stopped"] is None and r["contact_seen"] is False and not private(o), o
        t = ocr(tmp / "sess" / "acct.png"); assert "Signed in" in t and not private(t), t  # the saved-address box draws masked
        # no session: signed out (the expect stops it)
        o = dryrun("nosess", [{"goto": "https://checkout.test/session.html"}, {"expect": "Signed in as"}], max_total=None, code=4)
        assert "Signed in as" in o, o
        # mask_css draws the selected element as a grey bar; without it the words read
        dryrun("mcss0", [{"goto": "https://checkout.test/session.html"}, {"wait": 300}, {"shot": "a"}], max_total=None)
        assert "ZEBRA" in ocr(tmp / "mcss0" / "a.png")
        dryrun("mcss", {"mask_css": ["#acct", "#nothing .here"], "steps": [{"goto": "https://checkout.test/session.html"}, {"wait": 300}, {"shot": "a"}]}, max_total=None)
        t = ocr(tmp / "mcss" / "a.png"); assert "ZEBRA" not in t and "QUOKKA" not in t and "Account page" in t, t
        o = dryrun("mcssbad", {"mask_css": ["#x:nth-child("], "steps": [{"goto": "https://checkout.test/session.html"}]}, max_total=None, code=2)
        assert "isn't valid CSS" in o and not (tmp / "mcssbad" / "checkout.webm").exists(), o
        o = dryrun("stockbad", {"stock_in": [".item:has-text("], "steps": [{"goto": "https://checkout.test/session.html"}]}, max_total=None, code=2)
        assert "stock_in has a selector" in o and not (tmp / "stockbad" / "checkout.webm").exists(), o

    def refused():
        # --- a refused page and a bot check stop at the goto, named, before the next step; a normal page goes on ---
        L = lambda url: [{"goto": "https://checkout.test/" + url}, {"shot": "landed"}]
        for name, url, want in (("ref403", "refused.html?status=403", "the shop refused this browser (answered 403, a refusal page)"),
                                ("refbot", "botcheck.html", "the shop refused this browser (a bot check)"), ("ref404", "nothing-here.html", "the shop has no page at this address (answered 404)")):
            r = res_of(dryrun(name, L(url), code=4)); assert want in r["stopped"] and "stopped at step 1" in r["stopped"] and not r["shots"], r
            assert not (tmp / name / "landed.png").exists() and (tmp / name / "checkout.webm").is_file(), name
        r = res_of(dryrun("refnone", L("index.html"))); assert r["stopped"] is None and (tmp / "refnone" / "landed.png").is_file(), r
    def refused2():
        out, o = run("refreal", [{"goto": "https://checkout.test/botcheck.html"}] + FILL[1:], code=4)   # a real run: the card is never typed
        assert "the shop refused this browser (a bot check)" in o and "step 2" not in o and not (out / "card-used.json").exists(), o
        # refused after the order button: the order may be placed, so never "cancel"
        out, o = run("reflate", FILL + [{"place": "#place"}, {"goto": "https://checkout.test/refused.html"}, {"shot": "after"}], code=4)
        assert "the shop refused this browser (a refusal page)" in o and "WAS pressed" in o and "do not cancel" in o and not (out / "after.png").exists(), o
    def takenover():
        # --- a shop's name that is a gambling or parked site now: the run ends there and nothing is typed (typing anything opens typed.html) ---
        U = "https://checkout.test/"; mail = {"fill": "#email", "value": "someone@example.com"}
        for name, l, want, at in (("tktitle", [{"goto": U + "taken-title.html"}, mail], 'a gambling site now ("Situs Slot")', "stopped at step 1, nothing typed"),
                                  ("tkmeta", [{"goto": U + "taken-meta.html"}, mail], 'a gambling site now ("online casino")', "stopped at step 1, nothing typed"),
                                  ("tkpark", [{"goto": U + "taken-parked.html"}, mail], "parked or its name is for sale", "stopped at step 1, nothing typed"),
                                  # the click's page comes up 1.5 s later, while the next step waits for its field
                                  ("tklater", [{"goto": U + "taken-later.html"}, {"click": "#next"}, mail, {"shot": "typed"}], "a gambling site now", "stopped before step 3, nothing typed"),
                                  # the page it leaves has the same field hidden, the same button off, or another covered: none of them is the one to wait on
                                  *((f"tkhid{i}", [{"goto": U + "taken-hidden.html"}, {"click": "#next"}, x, {"shot": "typed"}], "a gambling site now", "stopped before step 3, nothing typed")
                                    for i, x in enumerate((mail, {"click": "#go"}, {"click": "#under"})))):
            o = dryrun(name, l, code=4); r = res_of(o); assert want in r["stopped"] and at in r["stopped"] and "typed.html" not in o and not r["shots"], o
        r = res_of(dryrun("tknot", [{"goto": U + "taken-not.html"}, mail, {"shot": "typed"}])); assert r["stopped"] is None and (tmp / "tknot" / "typed.png").is_file(), r
        out, o = run("tkreal", [{"goto": U + "taken-later.html"}, {"click": "#next"}, {"type": "#cc", "value": "$card.number"}, {"place": "#go"}], code=4)   # a real run: the card is never typed
        assert "a gambling site now" in o and "stopped before step 3" in o and not (out / "card-used.json").exists(), o
        # the card went in on the shop's page and the order button is on the page that opens next, at the approved total: not pressed
        out, o = run("tkplace", [{"goto": U + "taken-card.html"}, {"type": "#cc", "value": "$card.number"}, {"click": "#next"}, {"place": "#place"}], code=4)
        assert "a gambling site now" in o and "WAS pressed" not in o and not json.loads((out / "card-used.json").read_text()).get("placed"), o
    def typing():
        # --- a page that changes after a field's fourth key gets no more of it (the page it goes to opens typed.test on any key) ---
        U = "https://checkout.test/typing.html?to="; text = "leave it at the back door"
        for name, l, want in (("tytaken", [{"goto": U + "typing-taken.html"}, {"type": "#note", "value": text}, {"shot": "typed"}], "a gambling site now"),
                              ("tynext", [{"goto": U + "typing-next.html"}, {"type": "#note", "value": text}, {"shot": "typed"}], "the page changed to another one"),
                              ("tytitle", [{"goto": U + "title"}, {"type": "#note", "value": text}, {"shot": "typed"}], "a gambling site now"),
                              ("tyframe", [{"goto": "https://checkout.test/typing-frame.html"}, {"type": "#note", "value": text, "in": "#pay"}, {"shot": "typed"}], "the page changed to another one")):
            o = dryrun(name, l, code=4); r = res_of(o)
            assert want in r["stopped"] and "stopped while typing in step 2, the rest was not typed, nothing ordered" in r["stopped"] and "typed.test" not in o and not r["shots"], o
        # the keyboard may move to the next box of the same page: all twelve keys land
        dryrun("tyboxes", [{"goto": "https://checkout.test/typing-boxes.html"}, {"type": "#b0", "value": "abcdefghijkl"}, {"expect": "abcd-efgh-ijkl"}])
        # the card number, in a real run: a page that has some of it can work out the rest, so the owner looks, and no second run types it again
        L = lambda at, *l: [{"goto": U + f"typing-taken.html&at={at}"}, {"type": "#cc", "value": "$card.number"}, *l, {"place": "#place"}]
        for name, at in (("tycard", 4), ("tycard15", 15)):
            out, o = run(name, L(at), code=4); u = json.loads((out / "card-used.json").read_text())
            assert "stopped while typing in step 2, the rest was not typed. The card number was being typed, and a page can order without its button: the owner looks at the shop" in o and "nothing ordered" not in o, o
            assert "typed.test" not in o and u["begun"] and not u.get("typed") and not u["at_button"] and not u.get("placed"), (o, u)
        assert "part of the card number was typed" in run("tycard15", L(15), code=2)[1]
        # with the number in, a page that leaves by itself may have ordered: the owner looks (17 keys: the number and the code's first)
        out, o = run("tycode", L(17, {"type": "#cvc", "value": "$card.cvc"}), code=4); u = json.loads((out / "card-used.json").read_text())
        assert "stopped while typing in step 3" in o and "it may have ordered: the owner looks at the shop" in o and u["after"] == 1 and not u["at_button"], (o, u)
    def lastkey():
        # --- a page that goes on by itself on the last key of the card's code or number: it may have ordered, and no run says otherwise ---
        U = "https://checkout.test/typing.html?to="; MAY = "The card number was in, and the page went on by itself, so it may have ordered: the owner looks at the shop"
        CODE = {"type": "#cvc", "value": "$card.cvc"}
        L = lambda url, inn={}: [{"goto": url}, {"type": "#cc", "value": "$card.number", **inn}, {**CODE, **inn}, {"place": "#place"}]
        used = lambda out: json.loads((out / "card-used.json").read_text())
        for name, url, want in (("lkcode", U + "lastkey-next.html&at=19", "the order button (#place) is not on the page"),
                                ("lktaken", U + "typing-taken.html&at=19", "a gambling site now"),
                                ("lknumber", U + "lastkey-next.html&at=16", "step 3: "),
                                ("lklate", U + "lastkey-next.html&at=19&late=1500", "the order button (#place) is not on the page"),
                                ("lkbutton", U + "lastkey-next.html&at=19&late=1500&button", "the order button (#place) is not on the page"),  # its button showed until then
                                ("lkaway", U + "https://pay.test/card.html&at=19", "pay.test")):
            out, o = run(name, L(url), code=4); u = used(out); why = res_of(o)["stopped"]
            assert want in why and MAY in why and "not placed" not in why and "nothing ordered" not in why, (name, o)
            assert u["after"] and not u["at_button"] and not u.get("placed"), (name, u)
        assert "the page went on by itself" in run("lkcode", L(U + "lastkey-next.html&at=19"), code=2)[1]  # one card, one purchase
        # a frame of the card's own that goes on, with no order button on the page
        F = "https://checkout.test/lastkey-frame.html"
        out, o = run("lkframe", L(F, {"in": "#pay"}), code=4); u = used(out); assert MAY in res_of(o)["stopped"] and u["after"] and not u["at_button"], (o, u)
    def lastkey2():
        U = "https://checkout.test/typing.html?to="; F = "https://checkout.test/lastkey-frame.html"
        CODE = {"type": "#cvc", "value": "$card.cvc"}
        L = lambda url, inn={}: [{"goto": url}, {"type": "#cc", "value": "$card.number", **inn}, {**CODE, **inn}, {"place": "#place"}]
        used = lambda out: json.loads((out / "card-used.json").read_text())
        # still bought: a review page after the last digit, at once or a moment later, and a card frame that goes on under a waiting button
        for name, url, inn in (("lkreview", U + "lastkey-review.html&at=19", {}), ("lkreview2", U + "lastkey-review.html&at=19&late=1500", {}), ("lkframe2", F + "#button", {"in": "#pay"})):
            out, o = run(name, L(url, inn)); u = used(out); assert u["placed"] and bool(u.get("unsure")) == (name == "lkframe2"), (name, o, u)
        # a review page with another total: the button is there, so nothing was ordered and the buy can be canceled
        out, o = run("lkhigher", L(U + "totals.html&at=19"), code=4); u = used(out); assert not u.get("placed") and u["at_button"] and "the order was not placed" in res_of(o)["stopped"], (o, u)
    def reread():
        # --- a page that is replaced between the read of its total and the press: the new page's own total is what counts ---
        U = "https://checkout.test/typing.html?reread&button&at=19&to="; used = lambda out: json.loads((out / "card-used.json").read_text())
        L = lambda to: [{"goto": U + to}, {"type": "#cc", "value": "$card.number"}, {"type": "#cvc", "value": "$card.cvc"}, {"place": "#place"}]
        # the second page is replaced between the looks at the page and at its card fields: that is a page gone, not a frame of it
        for name, l in (("rrhigher", L("totals.html")), ("rrbetween", [{"goto": U.replace("reread", "reread=doc") + "totals.html"}, *L("")[1:]])):
            out, o = run(name, l, code=4); u = used(out); why = res_of(o)["stopped"]
            assert "45.00" in why and "the order was not placed" in why and not u.get("placed") and u["at_button"] and not u.get("unsure"), (name, o, u)
        out, o = run("rrsame", L("lastkey-review.html")); assert used(out)["placed"], o
        out, o = run("rrgone", L("lastkey-next.html"), code=4); u = used(out)   # and one with no order button may have ordered
        assert "went on by itself" in res_of(o)["stopped"] and not u["at_button"] and not u.get("placed"), (o, u)
    def lastkey3():
        # --- a page that orders by its own script on the last digit and opens no other page: with no order button after it, it may have ordered ---
        U = "https://checkout.test/typing.html?to="; MAY = "The card number was in and the order button did not show, or could not be pressed, after that, so the page may have ordered: the owner looks at the shop"
        NUM = {"type": "#cc", "value": "$card.number"}; CODE = {"type": "#cvc", "value": "$card.cvc"}; PLACE = {"place": "#place"}
        used = lambda out: json.loads((out / "card-used.json").read_text())
        for name, at in (("lsnumber", 16), ("lscode", 19)):
            out, o = run(name, [{"goto": U + f"script&at={at}&button"}, NUM, CODE, PLACE], code=4); u = used(out); why = res_of(o)["stopped"]
            assert MAY in why and "not placed" not in why and "nothing ordered" not in why and u["typed"] and not u["at_button"] and not u.get("placed"), (name, o, u)
        assert "the whole card number was typed" in run("lscode", [{"goto": U + "script&at=19&button"}, NUM, CODE, PLACE], code=2)[1]  # one card, one purchase
        # a page that leaves 4 s after the last digit, its button showing until then, and one still sending to the shop: the button isn't pressed
        out, o = run("lsslow", [{"goto": U + "lastkey-next.html&at=19&late=4000&button"}, NUM, CODE, PLACE], code=4); u = used(out)
        assert "went on by itself" in res_of(o)["stopped"] and u["left"] and not u["at_button"] and not u.get("placed"), (o, u)
        out, o = run("lssend", [{"goto": U + "send&at=19&button"}, NUM, CODE, PLACE], code=4); u = used(out)
        assert "was still sending something to the shop" in res_of(o)["stopped"] and u["typed"] and not u["at_button"] and not u.get("placed"), (o, u)
        # a run that stops between the card and the button, with the button still there: nothing was ordered, and the buy can be canceled
        out, o = run("lsstop", [{"goto": U + "script&at=99&button"}, NUM, CODE, {"expect": "no such words"}, PLACE], code=4); u = used(out)
        assert "may have ordered" not in o and u["at_button"] and not u.get("after") and not u.get("placed"), (o, u)
    def deadbutton():
        # --- a page that orders by its own script on the last digit, then greys its button out or covers it: it may have ordered ---
        U = "https://checkout.test/typing.html?at=19&button&to="; F = "https://checkout.test/dead-frame.html"
        MAY = "the order button did not show, or could not be pressed, after that, so the page may have ordered: the owner looks at the shop"
        NUM = {"type": "#cc", "value": "$card.number"}; CODE = {"type": "#cvc", "value": "$card.cvc"}; PLACE = {"place": "#place"}
        used = lambda out: json.loads((out / "card-used.json").read_text())
        for how in ("grey", "cover"):
            for name, steps, want in ((f"db{how}", [PLACE], "is on the page but switched off or covered"), (f"db{how}2", [{"expect": "no such words"}, PLACE], "")):
                out, o = run(name, [{"goto": U + how}, NUM, CODE, *steps], code=4); u = used(out); why = res_of(o)["stopped"]
                assert want in why and MAY in why and "not placed" not in why and "nothing ordered" not in why, (name, o)
                assert u["typed"] and not u["at_button"] and not u.get("placed"), (name, u)
        # the same for a button in a frame that the page around it covers; not covered, nothing was ordered and the buy can be canceled
        for name, url, there in (("dbframe", F + "#cover", False), ("dbframe2", F, True), ("dbframe3", F + "#bar", True)):
            out, o = run(name, [{"goto": url}, NUM, CODE, {"expect": "no such words"}, {**PLACE, "in": "#pay"}], code=4); u = used(out)
            assert u["at_button"] == there and (MAY in o) == (not there) and not u.get("placed"), (name, o, u)
        # a button that is off for a moment while the page checks the card still gets pressed
        out, o = run("dbback", [{"goto": U + "greyback"}, NUM, CODE, PLACE]); assert used(out)["placed"], o
    def deadbutton2():
        # --- a button that only needs scrolling clear is one a person can press: under a bar fixed to an edge of the screen, or taller than it ---
        U = "https://checkout.test/typing.html?at=99&button&to=script&lay="
        NUM = {"type": "#cc", "value": "$card.number"}; CODE = {"type": "#cvc", "value": "$card.cvc"}; PLACE = {"place": "#place"}
        used = lambda out: json.loads((out / "card-used.json").read_text())
        for lay in ("bar", "head", "tall"):
            out, o = run(f"db{lay}", [{"goto": U + lay}, {"click": "#more"}, {"expect": "Details open"}, NUM, CODE, PLACE, {"expect": "Order placed"}]); assert used(out)["placed"], (lay, o)
        for lay in ("bar", "tall"):
            out, o = run(f"db{lay}2", [{"goto": U + lay}, NUM, CODE, {"expect": "no such words"}, PLACE], code=4); u = used(out)
            assert u["at_button"] and "may have ordered" not in o and not u.get("placed"), (lay, o, u)
    def unread():
        # --- a frame tesseract can't read is read once more: read then, the recording is kept; failing twice deletes it ---
        real = shutil.which("tesseract")
        def reader(name, body):  # a stand-in tesseract first on the PATH
            d = tmp / name; (d / "seen").mkdir(parents=True); f = d / "tesseract"
            f.write_text(f"#!/bin/sh\nbad() {{ echo 'no memory for the page' >&2; exit 1; }}\n{body.replace('SEEN', str(d / 'seen'))}\nexec {real} \"$@\"\n"); f.chmod(0o755)
            return {"PATH": f"{d}:{os.environ['PATH']}"}
        once = reader("rd1", 'mkdir "SEEN/$(echo "$1" | tr / _)" 2>/dev/null && bad')   # every frame's first read fails
        never = reader("rd2", 'case "$1" in */a0.png) bad;; *.txt) grep -q /a0.png "$1" && bad;; esac')                      # one frame never reads
        L = [{"goto": "https://checkout.test/"}, {"shot": "landed"}]
        r = res_of(dryrun("un1", L, env=once)); assert r["frames_reread"] >= 4 and "exit 1: no memory for the page" in r["reread_why"], r
        assert (tmp / "un1" / "checkout.webm").is_file() and (tmp / "un1" / "landed.png").is_file() and r["card_number_seen"] is False, r
        o = dryrun("un2", L, code=1, env=never); assert "twice (exit 1: no memory for the page; then exit 1" in o and "is deleted" in o, o
        assert not list((tmp / "un2").rglob("*.webm")) and not list((tmp / "un2").rglob("*.png")), "an unread frame's recording must go"
        # the second read still looks for a card number, and a reader that isn't there says so
        leak = tmp / "unleak.png"; h = tmp / "unleak.html"; h.write_text('<body style="font:22px sans-serif;margin:30px">Card 4242 4242 4242 4242</body>')
        subprocess.run(["/usr/bin/google-chrome", "--headless", "--disable-gpu", "--no-sandbox", f"--user-data-dir={tmp / 'chrome-un'}",
                        "--window-size=1100,400", f"--screenshot={leak}", h.as_uri()], capture_output=True, timeout=120)
        r = json.loads(rec("scan", str(leak), code=3, env=once)); assert r["card_number_seen"] is True and r["frames_reread"] == 2, r
        # several pictures go to one start; a start that comes back a page short isn't trusted: its pictures are read one by one, and the number is seen
        count = reader("rd3", 'echo "$1" >> SEEN/starts'); starts = lambda d: (tmp / d / "seen" / "starts").read_text().split()
        r = json.loads(rec("scan", str(leak), str(leak), *[str(tmp / "un1" / "landed.png")] * 8, code=3, env=count)); n = starts("rd3")
        assert r["card_number_seen"] is True and r["in"] == ["unleak.png"] * len(r["in"]) and r["frames_scanned"] == 10 and len(n) <= 10 and all(x.endswith(".txt") for x in n), (r, n)
        short = reader("rd4", 'echo "$1" >> SEEN/starts; case "$1" in *.txt) sed "\\$d;s/.*/nothing here\\f/" "$1"; exit 0;; esac')
        r = json.loads(rec("scan", str(leak), *[str(tmp / "un1" / "landed.png")] * 9, code=3, env=short)); n = starts("rd4")
        assert r["card_number_seen"] is True and "frames_reread" not in r and len([x for x in n if x.endswith(".png")]) == 20, (r, n)
        bare = tmp / "bare"; bare.mkdir()
        for x in ("node", "ffmpeg"): (bare / x).symlink_to(shutil.which(x))
        assert "tesseract isn't installed" in rec("scan", str(leak), code=1, env={"PATH": str(bare)})
    def tall():
        # --- a full-page shot taller than tesseract takes once scaled 3x (10922 px) is read in strips, and a number on a cut is still seen ---
        card = tmp / "tcard.png"; h = tmp / "tcard.html"; h.write_text('<body style="font:22px sans-serif;margin:30px">Card 4242 4242 4242 4242</body>')
        subprocess.run(["/usr/bin/google-chrome", "--headless", "--disable-gpu", "--no-sandbox", f"--user-data-dir={tmp / 'chrome-tall'}",
                        "--window-size=1100,400", f"--screenshot={card}", h.as_uri()], capture_output=True, timeout=120)
        def page(name, vf):
            f = tmp / f"{name}.png"; subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(card), "-vf", vf, "-frames:v", "1", str(f)], check=True); return str(f)
        blank = "crop=iw:200:0:200,"  # the part of the picture under the number
        r = json.loads(rec("scan", page("tblank", blank + "pad=iw:12000:0:0:white"))); assert r["card_number_seen"] is False and r["frames_scanned"] == 16, r
        for y in (957, 11600):  # the number's line lies across the first strip's lower edge; and near the page's end
            r = json.loads(rec("scan", page(f"tcard{y}", f"pad=iw:12000:0:{y}:white"), code=3)); assert r["card_number_seen"] is True, (y, r)
    def guards():
        # --- the payment page: a saved card or a balance stops (a dry run too); a clean one passes ---
        W = lambda h, mode="empty": [{"goto": f"https://checkout.test/wallet.html#{h}"}, {"wait": 200}, {"wallet": mode}, {"place": "#place"}]
        r = res_of(dryrun("wclean", W("clean"))); assert r["stopped"] is None and r["place_check"]["would_press"] is True, r
        assert "saved card" in dryrun("wcard", W("card"), code=4)
        assert "balance of 12.50" in dryrun("wbal", W("balance"), code=4)
        assert "no balance line" in dryrun("wnobal", W("nobal"), code=4)
        dryrun("wnobal2", W("nobal", "no-card"))

    # --- a dry run never presses an order button, whatever step names it (a real order would leave for other.test) ---
    OP = "https://checkout.test/order-press.html"
    def held(name, h, *l, why="the order button", out=None):
        o = dryrun("op" + name, [{"goto": OP + h}, *l], max_total=None, code=4)
        assert why in o and "a dry run never presses it" in o and "now at other.test" not in o, o

    def orderpress():
        held("click", "", {"click": "#place"}, why="step 2 would press the order button (Place order)")
        held("div", "#div", {"click": "#in"}, why="(Pay now)")
        held("icon", "#icon", {"click": "#in"}, why="(Complete purchase)")
        held("frame", "#frame", {"click": "#b", "in": "#fr"}, why="(Jetzt kaufen)")
        held("shadow", "#shadow", {"click": "#host >> #b"}, why="(Place your order)")
        held("plain", "#plain", {"click": "#b"}, {"place": "#b"}, why="the one the place step names")  # a wordless one the steps name themselves

    def orderpress2():
        held("enter", "", {"press": "Enter", "on": "#zip"}, why="a key with the order button (Place order) on the page")
        held("line", "", {"type": "#zip", "value": "94158\n"}, why="a key with the order button")
        held("space", "#frame", {"press": "Space"}, why="(Jetzt kaufen)")  # in any frame
        held("csp", "#csp", {"press": "Enter", "on": "#zip"}, why="a key with the order button")

    def orderpress3():  # what the step's own look can't see is held back on its way to the page
        gone = "held back before the page got it"
        held("wrap", "#wrap", {"click": "#wrap"}, why=gone)
        held("swap", "#swap", {"click": "#b"}, why=gone)
        held("down", "#down", {"click": "#b"}, why=gone)
        held("script", "#script", {"click": "#b"}, why=gone)

    def orderpress5():  # the words of a real button, however it puts them
        from urllib.parse import quote
        for i, w in enumerate(("Buy for $37.63", "Pay - $37.63", "Place orders")): held(f"say{i}", "#say=" + quote(w), {"click": "#b"}, why=f"({w})")
        held("slide", "#slide", {"click": "#b"}, why="(Slide to pay)")
        held("small", "#small", {"click": "#b"}, why="the order button (Place order")
        held("range", "#range", {"press": "ArrowRight", "on": "#b"}, why="(Slide to pay)")

    def orderpress6():  # a wordless order button is the place step's, whatever way that step finds it
        P, own = {"place": "text=Next"}, "the one the place step names"
        held("textsel", "#bland", {"click": "#b"}, P, why=own)
        held("around", "#bland", {"click": "#lone"}, P, why=own)
        held("hastext", "#bland", {"press": "Enter", "on": "#b"}, {"place": 'button:has-text("Next")'}, why=own)
        held("infr", "#inframe", {"click": "#b", "in": "#fr"}, {"place": "text=Next", "in": "#fr"}, why=own)
        held("redraw", "#redraw", {"click": "#go"}, P, why="held back before the page got it")  # pressed by the page's own script, on a new copy

    def orderpress7():  # keys: only the ones that move, delete or type a character, and text only into a text field
        key = "a key with the order button"
        for i, k in enumerate(("\n", "\r", "Control+Enter", "NumpadEnter", " ", "Alt+p")): held(f"key{i}", "", {"press": k, "on": "#zip"}, why=key)
        held("keysh", "#shadow", {"press": "Enter", "on": "#zip"}, why=key)
        held("keydiv", "#div", {"press": "Enter", "on": "#zip"}, why=key)
        o = dryrun("opfield", [{"goto": OP + "#bland"}, {"type": "#b", "value": "a b"}, {"place": "text=Next"}], max_total=None, code=4); assert "isn't a text field" in o and "other.test" not in o, o
        held("focus", "#focus", {"type": "#q", "value": "a b"}, {"place": "text=Next"}, why="held back before the page got it")  # the page moves the focus while it types

    def orderpress4():  # the ordinary steps of a checkout still go through, up to the place step
        r = res_of(dryrun("opok", [{"goto": OP}, {"type": "#zip", "value": "94158"}, {"press": "Tab", "on": "#zip"}, {"click": "text=Pay with card"}, {"check": "#terms"}, {"uncheck": "#terms"},
                                   {"click": "#agree"}, {"click": "#sum"}, {"click": "#next"}, {"place": "#place"}]))
        assert r["place_check"]["would_press"] is True, r
        out, o = run("opreal", [{"goto": OP}, {"click": "#next"}, {"place": "#place"}], code=6); assert "the page went to other.test" in o, o  # a real run presses it as before

    def savebox():
        # --- never tick save-card, never top up: the element's own words stop it; a ticked box stops place ---
        o = dryrun("sv1", [{"goto": "https://checkout.test/savebox.html"}, {"check": "#keep"}], code=4); assert "save-card box" in o, o
        o = dryrun("sv2", [{"goto": "https://checkout.test/savebox.html"}, {"click": "#b1"}], code=4); assert "adding balance" in o, o
        o = dryrun("sv2b", [{"goto": "https://checkout.test/savebox.html"}, {"click": "span >> nth=0"}], code=4); assert "save-card box" in o, o  # the label's own words
        o = dryrun("sv3", [{"goto": "https://checkout.test/savebox.html#ticked"}, {"check": "#terms"}, {"place": "#place"}], code=4)
        assert "a save-card box is ticked before step 2" in o, o
        o = dryrun("sv11", [{"goto": "https://checkout.test/savebox.html#fill"}, {"fill": "#email", "value": "a@example.com"}, {"check": "#terms"}], code=4)
        assert "a save-card box is ticked before step 3" in o, o  # ticked by a fill, like Link's save-my-info

    def savebox2():
        S2 = "https://checkout.test/savebox2.html"
        r = res_of(dryrun("sv3b", [{"goto": "https://checkout.test/savebox.html#ticked"}, {"place": "#place"}]))
        assert r["place_check"]["would_press"] is False and r["place_check"]["save_card_ticked"] is True and "save-card" in r["place_check"]["why"], r
        r = res_of(dryrun("sv4", [{"goto": "https://checkout.test/savebox.html#ticked"}, {"uncheck": "#keep"}, {"place": "#place"}]))
        assert r["place_check"]["would_press"] is True and r["place_check"]["save_card_ticked"] is False, r
        o = dryrun("sv6", [{"goto": S2}, {"check": "#link"}], code=4); assert "save-card box" in o, o  # aria-labelledby: Link's wording
        o = dryrun("sv7", [{"goto": S2}, {"select": "#sv", "value": "keep"}], code=4); assert "Nothing" in o, o

    def savebox3():
        S2 = "https://checkout.test/savebox2.html"
        o = dryrun("sv8", [{"goto": S2}, {"click": "#opts"}, {"click": "#next"}], code=4); assert "left a save-card box ticked" in o, o  # a hidden box a press ticked
        r = res_of(dryrun("sv9", [{"goto": S2}, {"click": "#next"}, {"place": "#place"}]))  # a class toggle turned on: the place check refuses it
        assert r["place_check"]["would_press"] is False and r["place_check"]["save_card_ticked"] is True, r
        o = dryrun("sv10", [{"goto": S2}, {"click": "#tog"}, {"click": "#next"}], code=4); assert "step 2 left a save-card box ticked" in o, o  # a wordless toggle, read by its row
        out, o = run("sv5", [{"goto": "https://checkout.test/savebox.html#ticked"}, {"place": "#place"}], code=4)
        assert "save-card box is ticked" in o and "WAS pressed" not in o, o

    def cents():
        # --- a total a cent off stops the run with nothing pressed ---
        out, o = run("cent", [{"goto": "https://checkout.test/"}, {"place": "#place", "total": "37.62"}, {"shot": "after"}], max_total="37.62", code=4)
        assert "37.63" in o and not (out / "after.png").exists(), o
        out, o = run("cent2", [{"goto": "https://checkout.test/"}, {"place": "#place", "total": "37.64"}, {"shot": "after"}], max_total="37.64", code=4)
        assert "not 37.64" in o and not (out / "after.png").exists(), o
        # --- a dry place with no --max-total reads the totals only: the amount to ask Link for ---
        r = res_of(dryrun("dnomax", FILL + [{"place": "#place"}], max_total=None))
        assert r["place_check"]["would_press"] is None and r["place_check"]["totals"] == ["37.63"] and r["place_check"]["three_ds_text"] is False, r

    def tds():
        # --- 3-D Secure after the order button: exit 6, the person's step, the recording kept ---
        for name, h in (("tds", ""), ("tdsf", "#frame")):
            out, o = run(name, [{"goto": f"https://checkout.test/3ds.html{h}"}, {"place": "#place"}], code=6)
            assert "the person's step" in o and "WAS pressed" not in o and (out / "checkout.webm").exists(), o
        out, o = run("tdsaway", [{"goto": "https://checkout.test/3ds.html#away"}, {"place": "#place"}], code=6); assert "the page went to acs.test" in o, o

    def tds2():
        out, o = run("tdsnew", [{"goto": "https://checkout.test/3ds.html#newframe"}, {"place": "#place"}], code=6); assert "a frame from pay.test showed" in o, o
        o = rec("run", "--steps", steps("noconfirm", [{"goto": "https://checkout.test/"}, {"place": "#place"}]), "--card", str(cardf), "--out", str(tmp / "noconfirm"),
                "--allow-host", "checkout.test", "--max-total", "37.63", code=2); assert "needs a waitFor or expect after place" in o, o
        out, o = run("tdshid", [{"goto": "https://checkout.test/3ds.html#hidden"}, {"place": "#place"}])  # hidden or 1x1 bank frames: no challenge
        # --session needs every contact value the account may show
        (tmp / "nophone.json").write_text(json.dumps({k: v for k, v in CONTACT.items() if k != "phone"})); (tmp / "nophone.json").chmod(0o600)
        o = dryrun("snoph", [{"goto": "https://checkout.test/session.html"}], "--session", str(sessf), "--contact", str(tmp / "nophone.json"), code=2)
        assert "has no phone" in o, o

    def scans():
        # --- scan on its own: an unmasked screenshot is caught, a receipt with long non-card numbers isn't ---
        def png(name, html):
            h = tmp / f"{name}.html"; h.write_text(html); p = tmp / f"{name}.png"
            subprocess.run(["/usr/bin/google-chrome", "--headless", "--disable-gpu", "--no-sandbox", f"--user-data-dir={tmp / 'chrome'}",
                            "--window-size=1100,400", f"--screenshot={p}", h.as_uri()], capture_output=True, timeout=60)
            assert p.exists(); return str(p)
        leak = png("leak", '<body style="font:22px sans-serif;margin:30px">Card <input value="4242 4242 4242 4242" style="font:22px monospace;width:400px"></body>')
        assert json.loads(rec("scan", leak, code=3))["card_number_seen"] is True
        other = png("other", '<body style="font:22px sans-serif;margin:30px">Paid with 5555555555554444</body>')
        rec("scan", other, code=3)  # any Luhn-valid number counts, not only this card's
        # a JLCPCB stencil line, read by OCR: clean; with a card number on the same page it is still caught
        jlc = '<body style="font:22px sans-serif;margin:30px"><p>SO12601010935-27182812A</p>%s<p>Total $23.04</p></body>'
        assert json.loads(rec("scan", png("jlcso", jlc % "")))["card_number_seen"] is False
        rec("scan", png("jlcsoleak", jlc % "<p>Card 4242 4242 4242 4242</p>"), code=3)
        # small grey text and a number wrapped over two lines: the second, sharpened OCR pass reads them
        rec("scan", png("faint", '<body style="font:22px sans-serif;margin:30px"><p style="font:11px sans-serif;color:#aaa">Paid with 4242 4242 4242 4242</p>'
                        '<p style="font:16px sans-serif;color:#ccc">Card 5555 5555 5555 4444</p></body>'), code=3)
        rec("scan", png("wrapped", '<body style="font:22px sans-serif;margin:30px"><div style="width:120px;font:22px monospace">4242 4242 4242 4242</div></body>'), code=3)
        okp = png("clean", '<body style="font:22px sans-serif;margin:30px">Order 55120 placed, total $37.63, card ending 4242. Phone 415 555 0100. Tracking 1Z999AA10123456784</body>')
        rec("scan", "--card", str(cardf), okp)
        # the person's email or phone in a frame fails the scan; the same receipt without them doesn't
        for name, html in (("email", "Ship to jane.tester@example.com"), ("phone", "Call (415) 555-0123 on delivery")):
            r = json.loads(rec("scan", "--contact", str(contactf), png("c" + name, f'<body style="font:22px sans-serif;margin:30px">{html}</body>'), code=3))
            assert r["contact_seen"] is True and r["card_number_seen"] is False, r
        assert json.loads(rec("scan", "--contact", str(contactf), "--card", str(cardf), okp))["contact_seen"] is False
        # a disc-masked email with a tick beside it, as real pages draw it: in 26px monospace and 21px serif the disc row OCRs as a
        # Luhn-valid run led by 0s ("0200000000060000060"); it scans clean, while a card number shown on the same page is still caught
        page = (SHOP / "checkout.test" / "masked-tick.html").read_text()
        for name, html in (("mtmono", page), ("mtserif", page.replace("font:26px monospace;letter-spacing:1px", "font:21px serif;letter-spacing:2px"))):
            assert json.loads(rec("scan", png(name, html)))["card_number_seen"] is False, name
        r = json.loads(rec("scan", png("mtleak", page.replace("<p>Order number</p>", "<p>Card 4242 4242 4242 4242</p>")), code=3))
        assert r["card_number_seen"] is True, r

    # independent cases, a few browsers at a time (one after another this takes about 6 min). For a small memory limit: BUY_TEST_JOBS=1
    # and a few parts named on the command line; the parts "after" and "after2" are everything below live()
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(int(os.environ.get("BUY_TEST_JOBS") or 6)) as ex:
        parts = (coupon, redrawn, redrawn2, redrawn3, redrawn4, moved, moved2, moved3, fee, fee2, menus, touch, touch2, touch3, touch4, touch5, hover, gone, enter, enter2, enter3, enter4, tick, tick2, tick3, tick4, tick5, tick6, tick7, tick8, tick9, tick10, unseen, letgo, letgo2, letgo3, letgo4, letgo5, letgo6, letgo7, letgo8, letgo9, heldclose, heldclose2, heldclose3, heldclose4, dryhold, dryhold2, dryhold3, dryhold4, samecart, samecart2, samecart3, samecart4, samecart5, samecart6, samecart7, walkcart, walkcart2, walkcart3, walkcart4, walkcart5, walkcart6, walkcart7, leftfield, leftfield2, leftfield3, leftfield4, leftfield5, leftfield6, coupon2, coupon3, coupon4, coupon5, whole, totals, totals2, button, pressing, pressing2, pressing3, pressing4, mask, hosts, scans, dry, contact, session, noconf, refused, refused2, takenover, typing, reread, lastkey, lastkey2, lastkey3, deadbutton, deadbutton2, unread, tall,
                 guards, savebox, savebox2, savebox3, cents, tds, tds2, orderpress, orderpress2, orderpress3, orderpress4, orderpress5, orderpress6, orderpress7); only = sys.argv[1:]
        assert not set(only) - {t.__name__ for t in parts}, f"parts: {' '.join(t.__name__ for t in parts)}"
        for f in [ex.submit(t) for t in parts if not only or t.__name__ in only]: f.result()


PART = sys.argv[1] if sys.argv[1:] in (["after"], ["after2"]) else ""
if PART: pass
elif LIVE: live()
else: print("skip live: playwright-core isn't installed here (or Chrome, ffmpeg or tesseract is missing)")
if sys.argv[1:] and not PART: shutil.rmtree(tmp, ignore_errors=True); print("ok, only:", *sys.argv[1:]) if LIVE else None; sys.exit(0 if LIVE else 1)

# --- through hive buy: an approved buy at checkout.test is recorded under its own 0700 dir ---
st = tmp / "h2"; fake = tmp / "fake"; fake.mkdir(); stub = tmp / "h2stub"; stub.write_text("#!/bin/sh\ncat >/dev/null\necho posted\n"); stub.chmod(0o755)
BENV = {**ENV, "HIVE_LINK_CLI": str(CORE / "testdata" / "fake_link_cli.py"), "HIVE_BUY_MEMINFO": str(CORE / "testdata" / "meminfo"), "HIVE_BUY_HOME": str(st), "HIVE_BIN": str(stub), "FAKE_LINK_DIR": str(fake), "HIVE_NAME": "tester"}
def buy(*a, code=0):
    p = subprocess.run([sys.executable, "-I", str(CORE / "buy.py"), *a], env=BENV, capture_output=True, text=True, timeout=280)
    assert p.returncode == code, f"{a[:1]}: exit {p.returncode}\n{p.stdout}\n{p.stderr}"; assert CARD not in p.stdout + p.stderr; return p.stdout + p.stderr
o = buy("ask", "--thread", "t1", "--merchant", "Dummy shop", "--url", "https://checkout.test/", "--item", "Leg tube", "--detail", "1 x aluminum tube, 4 ft",
        "--amount", "37.63", "--shipping", "8.50", "--tax", "2.13", "--why", "the test fixture's cart, to check hive buy record end to end", "--test")
bid = re.search(r"(lsrq_\w+)\s+pending_approval", o).group(1)
(tmp / "nozip.json").write_text(json.dumps({"card": {"number": CARD, "cvc": CVC}}))
assert "no $card.billing_address" in rec("run", "--steps", steps("zip", FILL), "--card", str(tmp / "nozip.json"), "--out", str(tmp / "nozip"),
                                         "--allow-host", "checkout.test", "--max-total", "37.63", code=2)
assert not (tmp / "nozip").exists(), "a missing card field is refused before Chrome starts"
FILL = [s for s in FILL if s.get("fill") != "#zip"]  # the fake link-cli's card has no billing address
assert "no live card" in buy("record", bid, "--steps", steps("b", FILL), code=1)
(fake / "status").write_text("approved"); buy("wait", bid)
assert "not https on checkout.test" in buy("record", bid, "--steps", steps("c", [{"goto": "https://other.test/"}]), code=2)
if LIVE:
    # the cart the walk kept goes along with the buy to the recorder, in the buy's own private folder
    def walked(b, name, l):
        rec("run", "--dry", "--steps", steps(name, l), "--out", str(tmp / name), "--allow-host", "checkout.test")
        with (st / "buys.jsonl").open("a") as f: f.write(json.dumps({"id": b, "ev": "note", "walk_cart": json.loads((tmp / name / "cart.json").read_text())}) + "\n")
    cards = st / "buy-cards"; n = 0 if PART == "after2" else 1
    if PART == "after2": buy("cancel", bid)
    else:
        d = st / "buy-recordings" / bid; (d / ".stage-old").mkdir(parents=True); (d / ".stage-old" / "checkout.webm").write_text("a killed run's")
        walked(bid, "bwalk", [x for x in FILL if "shot" not in x] + [{"place": "#place"}])
        o = buy("record", bid, "--steps", steps("b", FILL + [{"place": "#place"}, {"waitFor": "text=Order placed"}, {"shot": "receipt"}]))
        assert "then: hive buy done" in o and (d / "checkout.webm").exists() and (d / "receipt.png").exists() and (d.stat().st_mode & 0o777) == 0o700, o
        assert not (d / ".stage-old").exists(), "a killed run's unscanned stage is deleted"
        assert (d / "walk-cart.json").stat().st_mode & 0o777 == 0o600 and json.loads((d / "walk-cart.json").read_text())["at"] == ["#place"]
        assert "one card, one purchase" in buy("record", bid, "--steps", steps("b", FILL), code=2)  # rule 2: the card is spent
        # the full rehearsal: done deletes the card and posts the recording and receipt; audit finds all six conditions met
        board = tmp / "board.jsonl"; board.write_text(json.dumps({"thread": "t1", "at": "2000-01-01T00:00:00", "text": "a clean thread"}) + "\n")
        BENV["HIVE_BUY_BOARD"] = str(board)
        assert list(cards.glob("*.json")), "the card file is there until done"
        o = buy("done", bid, "--recording", str(d / "checkout.webm"), "--receipt", str(d / "receipt.png"), "--charged", "37.63")
        assert not list(cards.iterdir()), "no card file left after done"
        o = buy("audit")
        assert "test buys done 1 (met 1); breaches 0" in o and "real buys done 0" in o, o
        assert "all met" in o, o
    if PART != "after":
        # the total goes up just before the press, and the page never sees it: nobody has to close that buy, and the next ask goes out. If the page
        # saw part of the press, the owner looks first and no agent asks at that shop
        def again(code=0): return buy("ask", "--thread", "t1", "--merchant", "Dummy shop", "--url", "https://checkout.test/", "--item", "Rod", "--detail", "1 x rod", "--amount", "50.61", "--shipping", "8.50",
                                      "--tax", "2.13", "--why", "the test fixture's other cart, whose total goes up at the button", "--test", code=code)
        def held(h, name, walk=None):
            (fake / "status").write_text("pending_approval"); b = re.search(r"(lsrq_\w+)\s+pending_approval", again()).group(1); (fake / "status").write_text("approved"); buy("wait", b)
            if walk: walked(b, name + "walk", [{"goto": walk}, {"place": "#pay"}])
            o = buy("record", b, "--steps", steps(name, [{"goto": "https://checkout.test/coupon.html#pay&nocoupon&" + h}, {"type": "#cc", "value": "$card.number"}, {"place": "#pay"}, CONFIRM]), code=4)
            return b, o, next(x["status"] for x in json.loads(buy("list", "--all", "--json")) if x["id"] == b)
        b, o, s = held("move=2", "heldback"); assert s == "approved" and "no longer written down as ordered" in o and "stopped before the order button" in o and "asked to look" not in o, (s, o)
        buy("cancel", b); assert not list(cards.iterdir()) and json.loads(buy("list", "--json")) == [], "nothing is open"
        o = buy("audit"); assert f"test buys done {n} (met {n}); breaches 0" in o and re.search(re.escape(b[-12:]) + r" +canceled +test .*card gone", o), o
        b, o, s = held("", "heldwalk", "https://checkout.test/cart.html#"); assert s == "approved" and "is not the one the practice run saw: the order was not placed" in o, (s, o)
        buy("cancel", b)
        # a shop that makes the order before it is paid: the run that pays it has no step for the button the walk ended at, and starts only after the one that pressed it
        (fake / "status").write_text("pending_approval"); b = re.search(r"(lsrq_\w+)\s+pending_approval", again()).group(1); (fake / "status").write_text("approved"); buy("wait", b)
        walked(b, "madewalk", [{"goto": "https://checkout.test/cart.html#"}, {"place": "#pay"}])
        settles = lambda code: buy("record", b, "--steps", steps("madepay", [{"goto": "https://checkout.test/coupon.html#pay&nocoupon&total=55.61"}, {"place": "#pay:visible"}, CONFIRM]), code=code)
        assert "no earlier run of this buy pressed it" in settles(2)
        buy("record", b, "--steps", steps("made", [{"goto": "https://checkout.test/cart.html#"}, {"click": "#pay"}])); assert "55.61, more than the approved" in settles(4); buy("cancel", b)
        b, o, s = held("fee=down", "helddown"); assert s == "check the order" and "WAS pressed" in o, (s, o)
        assert "waits for the owner" in again(1) or "still waits" in again(1); assert "only they close it" in buy("cancel", b, code=1)
    if PART != "after2":
        # a dry run never picks up the person's own contact file: a world-readable one there would be refused if it did
        (st / "buy-contact.json").write_text(json.dumps(CONTACT)); (st / "buy-contact.json").chmod(0o644)
        o = buy("record", "--dry", "--url", "https://checkout.test/", "--max-total", "37.63", "--steps", steps("bd", [{"goto": "https://checkout.test/"}, {"place": "#place"}]))
        assert "dry run in" in o and "the total check passes" in o and '"dry"' not in (st / "buys.jsonl").read_text(), o
assert "takes no buy id" in buy("record", bid, "--dry", "--url", "https://checkout.test/", "--steps", steps("bd", [{"goto": "https://checkout.test/"}]), code=1)
assert "needs --url" in buy("record", "--dry", "--steps", steps("bd", [{"goto": "https://checkout.test/"}]), code=1)
assert '"ev": "record"' in (st / "buys.jsonl").read_text() and CARD not in (st / "buys.jsonl").read_text()
shutil.rmtree(tmp, ignore_errors=True)
print("ok")
