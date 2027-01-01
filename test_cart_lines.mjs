// What the order button's page lists as ordered (CART in buy_record.mjs), on the layouts shops use: run by test_buy_record.py's part samecart6.
import { CART, MONEY, playwright } from './buy_record.mjs';
const { chromium } = playwright();
const b = await chromium.launch({ executablePath: '/usr/bin/google-chrome', args: ['--no-sandbox'] }), p = await b.newPage(); let bad = 0;
const read = async (html) => { await p.setContent(html); await p.evaluate(() => { window.k = {}; }); return p.evaluate(CART, ['k', MONEY.source]); };
const shop = (x = {}) => `<h2>Contact</h2><p>a@b.example</p><h2>Ship to</h2><p>1 Main St</p><div>Product image</div><div>Description</div><div>${x.q ?? 1}</div><div>${x.n ?? 'Steel rod'}</div><div>${x.s ?? '10 mm / M'}</div><div>$23.04</div>${x.more ?? ''}<div>Subtotal · ${x.c ?? 1} items</div><div>$23.04</div><div>Shipping</div><div>${x.ship ?? '$5.00'}</div><div>Total</div><div>USD $28.04</div><p>${x.end ?? ''}</p>`;
const boxes = (m, s) => `<div>${m}</div><div>Min</div><div>${s}</div><div>Sec</div>`;
const other = async (a, c) => { const was = await read(a); await read(c); return p.evaluate((w) => window.k.other(w, window.k.cart()), was); };
for (const [name, a, c, want] of [
  ['same', shop(), shop(), false], ['name', shop(), shop({ n: 'Brass rod' }), true], ['size', shop(), shop({ s: '12 mm / M' }), true], ['count', shop(), shop({ q: 2 }), true], ['shipping', shop(), shop({ ship: '$4.00' }), true],
  ['trial line', shop(), shop({ more: '<div>Club, free trial, then $9.99 a month</div>' }), true], ['words below', shop(), shop({ end: 'We are open until 6' }), false],
  ['countdown boxes', shop({ more: '<div>04</div><div>Min</div><div>59</div><div>Sec</div>' }), shop({ more: '<div>03</div><div>Min</div><div>01</div><div>Sec</div>' }), false],
  ['reserved', shop({ more: '<div>Reserved for 4m 10s</div>' }), shop({ more: '<div>Reserved for 4m 9s</div>' }), false],
  ['cable length', shop({ n: 'Cable 10 m' }), shop({ n: 'Cable 5 m' }), true], ['gear ratio', shop({ n: 'Gear 10:30' }), shop({ n: 'Gear 10:40' }), true], ['epoxy', shop({ n: 'Epoxy, 5 min' }), shop({ n: 'Epoxy, 30 min' }), true],
  ['product timed in minutes', shop({ n: 'Timer, 5 min' }), shop({ n: 'Timer, 30 min' }), true], ['left-hand part', shop({ n: 'Left rail 10 m' }), shop({ n: 'Left rail 5 m' }), true],
  ['count field in a card', shop({ more: '<input class="product-card qty" value=1>' }), shop({ more: '<input class="product-card qty" value=2>' }), true], ['one item twice', shop(), shop({ more: '<div>1</div><div>Steel rod</div><div>10 mm / M</div><div>$23.04</div>' }), true],
  ['size like a clock', shop({ s: '1:30' }), shop({ s: '1:50' }), true], ['ratio under a stock line', shop({ more: '<div>Only 3 left</div><div>Gear motor 1:30</div><div>$5.00</div>' }), shop({ more: '<div>Only 3 left</div><div>Gear motor 1:50</div><div>$5.00</div>' }), true],
  ['size like a clock under a stock line', shop({ n: 'Only 3 left', s: '1:30' }), shop({ n: 'Only 3 left', s: '1:50' }), true],
  ['left-hand size', shop({ n: 'Tap 8 left hand' }), shop({ n: 'Tap 10 left hand' }), true], ['hand-held', shop({ n: 'Hand-held timer, 5 min' }), shop({ n: 'Hand-held timer, 30 min' }), true],
  ...['1', '12'].map((q) => ['count after countdown boxes', boxes('04', '59') + shop({ q }).slice(shop({ q }).indexOf(`<div>${q}</div>`)), boxes('04', '59') + shop({ q: q + '3' }).slice(shop({ q: q + '3' }).indexOf(`<div>${q}3</div>`)), true]),
  ['countdown boxes, words first', shop({ more: '<div>Min</div><div>04</div><div>Sec</div><div>59</div>' }), shop({ more: '<div>Min</div><div>03</div><div>Sec</div><div>01</div>' }), false],
  ['clock under its words', shop({ more: '<div>Your cart is reserved for</div><div>04:59</div>' }), shop({ more: '<div>Your cart is reserved for</div><div>03:01</div>' }), false],
  ['free trial added', shop(), shop({ more: '<div>1</div><div>Club membership</div><div>Free trial</div>' }), true], ['free item added', shop(), shop({ more: '<div>Mystery box</div><div>FREE</div>' }), true],
  ['viewers', shop({ more: '<div>12 people are looking at this</div>' }), shop({ more: '<div>14 people are looking at this</div>' }), false],
  ['offer hides an item', shop({ n: 'Steel rod or 4 interest-free payments of $7.01' }), shop({ n: 'Brass rod or 4 interest-free payments of $7.01' }), true],
  ['select count', shop({ more: '<select name="qty"><option>1<option>2</select>' }), shop({ more: '<select name="qty"><option>1<option selected>2</select>' }), true],
  ['number field', shop({ more: '<input type=number value=1>' }), shop({ more: '<input type=number value=2>' }), true],
  ['security code', shop({ more: '<input type=number name=cvv value=1>' }), shop({ more: '<input type=number name=cvv value=2>' }), false],
]) { const got = await other(a, c); if (got !== want) { bad++; console.log('wrong:', name, got); } }
await b.close(); console.log(bad ? 'bad' : 'ok'); process.exit(bad ? 1 : 0);
