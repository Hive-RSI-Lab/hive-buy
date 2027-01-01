// whether the cart at the order button is the one a practice run kept: what belongs to the day, the address, the card or the order's own number may differ
import assert from 'node:assert/strict';
import { keepCart, otherThanKept, walkedAt } from './buy_record.mjs';
const MADE = { email: 'dry-run@example.com', phone: '212 555 0100', name: 'Dry Run', address: { line1: '123 Test Street', city: 'Vancouver', state: 'BC', postal_code: 'V6B 6B1', country: 'CA' } };
const REAL = { email: 'pat@example.com', phone: '+1 604 555 0188', name: 'Pat Example', address: { line1: '77 Alder Way', city: 'Vancouver', state: 'BC', postal_code: 'V6B 6B1', country: 'CA' } };
// a line that starts with = has an amount, a count or "Free"; every line but one that starts with . belongs to the order
const page = (...l) => l.map((x) => ({ l: x.replace(/^[=.]/, ''), m: x[0] === '=', q: x[0] !== '.' }));
const DAY = (d) => new Date(2027, 0, d, 12), other = (was, now, a = MADE, b = REAL, from = 1, to = 7) => otherThanKept(keepCart([page(...was)], a, DAY(from)), [page(...now)], b, 5061, DAY(to));  // walked on 1 January, run on the 7th
const cart = (...more) => ['Steel rod', '10 mm', '=2 x $11.52', ...more, '=Shipping $37.57', '=Total $50.61'];
for (const [why, was, now, want] of [
  ['the same', cart(), cart(), false],
  ['an item more', cart(), cart('=1 x Gift cap $0.00'), true], ['an item fewer', cart('Brass tube', '=$3.00'), cart(), true], ['another name', cart(), cart().with(0, 'Copper rod'), true],
  ['another size', cart(), cart().with(1, '12 mm'), true], ['another count', cart(), cart().with(2, '=3 x $11.52'), true], ['the same item twice', cart(), [...cart().slice(0, 3), ...cart()], true],
  ['two items that change places', ['Rod', '=$1.00', 'Tube', '=$2.00'], ['Tube', '=$1.00', 'Rod', '=$2.00'], true],
  ['a word more, with no amount', cart(), cart('Saved'), false], ['a line that says the total again', cart(), [...cart(), '=You pay $50.61'], false], ['the total and another amount', cart(), [...cart(), '=You pay $50.61 and $5.00 a month'], true],
  ['another name and street', cart('Dry Run', '123 Test Street', 'Vancouver, BC V6B 6B1'), cart('Pat Example', '77 Alder Way', 'Vancouver, BC V6B 6B1'), false],
  ['mail and phone', cart('dry-run@example.com', '(212) 555-0100'), cart('pat@example.com', '(604) 555-0188'), false],
  ['a street beside an amount', cart('=To 123 Test Street, $8.50'), cart('=To 77 Alder Way, $8.50'), false], ['another amount beside a street', cart('=To 123 Test Street, $8.50'), cart('=To 77 Alder Way, $9.50'), true],
  ...[['Arrives Tue, Jan 5', 'Arrives Mon, Jan 11'], ['Jan 5 - 9', 'Jan 11 - 15'], ['Get it by Tuesday', 'Get it by Friday'], ['5 January 2027', '11 January 2027'], ['2027-01-05', '2027-01-11'], ['1/5/2027', '1/11/2027'],
    ['Order #A1001', 'Order #B2002'], ['Order number: 1001', 'Order number: 2002'], ['Arrives tomorrow', 'Arrives Monday']].map(([a, b]) => ['a day or a number: ' + a, cart(a), cart(b), false]),
  ...[['Bolt M5', 'Bolt M6'], ['Part 5-1', 'Part 5-2'], ['March pump 5', 'March pump 6'], ['Order of 5', 'Order of 6'], ['Drill 1/4', 'Drill 1/8'], ['Sunday paper 2', 'Sunday paper 3'], ['Qty 5 May apples', 'Qty 6 May apples']].map(([a, b]) => ['another item: ' + a, cart(a), cart(b), true]),
  ...[['Arrives Tue', 'Arrives Fri'], ['Arrives in 4 days', 'Arrives in 5 days'], ['Ships in 4-7 business days', 'Ships in 5 to 8 business days'], ['4-7 business days shipping', '5 to 8 business days shipping'], ['Tue delivery', 'Fri delivery'], ['Tue-Thu delivery', 'Fri-Mon delivery'], ['Tue express delivery', 'Fri express delivery'],
    ['4-7 days for delivery', '5-8 days for delivery'], ['=Standard (4-7 business days) shipping $8.50', '=Standard (5-8 business days) shipping $8.50'], ['UPS Ground 4 days, arrives Tue', 'UPS Ground 5 days, arrives Fri'], ['Ships in 1-2 weeks', 'Ships in 2 weeks'], ['Paid with Visa ending in 4242', 'Paid with Visa ending in 1881'], ['Visa •••• 4242', 'Visa •••• 1881']].map(([a, b]) => ['a delivery day or a card: ' + a, cart(a), cart(b), false]),
  ...[['Cable ending in USB-C', 'Cable ending in HDMI'], ['Cable, ends with a hook', 'Cable, ends with a ring'], ['Bolt ** 10', 'Bolt ** 12'], ['Sat light', 'Sun light'], ['7 day candle', '9 day candle'], ['Pill box 7 day, ships Monday', 'Pill box 14 day, ships Monday'], ['Pill box 14 day, ships Monday', 'Pill box 7 day, ships Monday'], ['Pill box 7 day shipping Monday', 'Pill box 14 day shipping Monday'],
    ['=Free delivery | Pill box 7 day | $5.00', '=Free delivery | Pill box 14 day | $5.00'], ['Shipping label roll 4 week', 'Shipping label roll 6 week'], ['=Ships in 4 days $8.50', '=Ships in 4 days $9.50']].map(([a, b]) => ['another item: ' + a, cart(a), cart(b), true]),
  ...[['=Delivery 2 days $15.00', '=Delivery 9 days $15.00'], ['Ships in 4-7 days', 'Ships in 4-10 days'], ['Ships in 1 week', 'Ships in 2 weeks'], ['Arrives Jan 5', 'Arrives Jan 20'], ['Arrives tomorrow', 'Arrives Jan 20'], ['Arrives Tue', 'Arrives January 20th'],
    ['Arrives in 4 days', 'Arrives by 2027-01-20'], ['Dec 30 - Jan 5', 'Jan 7 - 20'], ['5 January 2027', '20 January 2027'], ['Arrives Jan 5, tracked by Jan 3', 'Arrives Jan 20, tracked by Jan 9']].map(([a, b]) => ['a slower delivery: ' + a, cart(a), cart(b), true]),
  ...[['Arrives Jan 5', 'Arrives Jan 15'], ['Arrives Jan 20', 'Arrives Jan 9'], ['Concert, 14 March', 'Concert, 14 March'], ['Arrives Jan 20', 'Arrives Tue'], ['Arrives Dec 31', 'Arrives Jan 6']].map(([a, b]) => ['a delivery no slower: ' + a, cart(a), cart(b), false]),
  ...[['Arrives Jan 7 - 9', 'Arrives Jan 11 - Feb 2'], ['Arrives Jan 2 - 3 x Rod', 'Arrives Jan 8 - 4 x Rod'], ['Arrives Jan 7 - 9', 'Arrives Jan 30 - 2']].map(([a, b]) => ['a range: ' + a, cart(a), cart(b), true]),
  ['the card that is in now', cart(), cart('Visa ending in 4242'), false], ['a price line of a card', cart(), cart('=Card ending in 4242: fee $2.00'), true],
]) assert.equal(other(was, now), want, why);
// a number beside a date is the item's or a price, unless it stands where a day would: only then is it part of the date
for (const [a, b] of [['Size 8 - 5 January', 'Size 9 - 5 January'], ['Rod 3 - 5 January', 'Rod 6 - 5 January'], ['=Delivery $4.50 - 5 January', '=Delivery $4.95 - 5 January'], ['=Delivery £4 - 5 January', '=Delivery £9 - 5 January'], ['=Delivery $4 to 5 January', '=Delivery $9 to 5 January'],
  ['Jan 5 to 10 mm', 'Jan 5 to 12 mm'], ['Jan 5, 2027 - 3 rods', 'Jan 5, 2027 - 6 rods'], ['Jan 5 - 3 Rod', 'Jan 5 - 6 Rod'], ['Jan 5 - 3/4 in', 'Jan 5 - 3/8 in'], ['Jan 5 - 10-32 screw', 'Jan 5 - 12-32 screw'], ['Jan 5 - 9.50', 'Jan 5 - 9.95'],
  ['Arrives Jan 5 - 3 rods', 'Arrives Jan 5 - 6 rods'], ['Arrives Jan 5 to 10 mm', 'Arrives Jan 5 to 12 mm'], ['Arrives Jan 5 - 3 x Rod', 'Arrives Jan 5 - 6 x Rod'], ['Ships Jan 5 - 9V cell', 'Ships Jan 5 - 12V cell'], ['Ships Jan 5 - 3/4 in', 'Ships Jan 5 - 3/8 in'], ['Arrives Jan 5 - 9.50', 'Arrives Jan 5 - 9.95'], ['Ships Jan 5 - 8 in', 'Ships Jan 5 - 9 in']]) assert.equal(other(cart(a), cart(b)), true, a);
for (const [a, b] of [['5 - 9 January', '11 - 15 January'], ['Arrives 5 - 9 January', 'Arrives 11 - 15 January'], ['Estimated delivery: 5 - 9 January', 'Estimated delivery: 11 - 15 January'], ['Arrives between 5th to 9th January', 'Arrives between 11th to 15th January'], ['Delivery Tue 5 - Sat 9 January', 'Delivery Mon 11 - Fri 15 January'],
  ['=Jan 5 - 9 $8.50', '=Jan 11 - 15 $8.50'], ['Jan 5 - 9, 2027', 'Jan 11 - 15, 2027'], ['Jan 5 - 9 2027', 'Jan 11 - 15 2027'], ['Arrives Jan 5 - 9 with UPS', 'Arrives Jan 11 - 15 with UPS'], ['=Jan 5 - 9 | Standard | Free', '=Jan 11 - 15 | Standard | Free'], ['Arrives Jan 5 - 9.', 'Arrives Jan 11 - 15.'],
  ...['Arrives Jan 5 - 9 Change', 'Free delivery Jan 5 - 9 Details', 'Get it Jan 5 - 9 when you order today', 'Estimated arrival Jan 5 - 9 Tracked', 'Arrives Jan 5 - 9 Canada Post', 'Arrives Jan 5 - 9*', 'Jan 5 - 9* Standard', 'Arrives Tue, Jan 5 - Sat 9 Change', 'Arrives Jan 5 - 9 in most areas', 'Get it by Jan 5 - 9, 2027 Change',
    '=Standard | 5 - 9 January | $8.50', 'Get it 5 - 9 January', 'Receive it 5 - 9 January', 'Standard 5 - 9 January', 'Standard: 5 - 9 January', 'Express: 5 - 9 January',
    'Shipping estimate Jan 5 - 9 Edit', 'Economy 5 - 9 January', 'Priority: 5 - 9 January', 'UPS Ground 5 - 9 January', 'Arrives Jan 5 - 9 in 1 package', 'Arrives Jan 5 - 9 in 2 shipments', 'Arrives Jan 5 - 9 in a plastic bag',
    'Arrives Jan 5 - 9 in 2 boxes', 'Arrives Jan 5 - 9 in 3 separate packages', 'Arrives Jan 5 - 9 of 2027', 'Arrives Jan 5 - 9 Kit details', 'Arrives Jan 5 - 9 Parts ship together', 'Free 5 - 9 January', 'Overnight 5 - 9 January'].map((l) => [l, l.replace('5 -', '11 -').replace(/\b9\b/, '15')])]) assert.equal(other(cart(a), cart(b)), false, a);
// after such a word, a count with its unit or its thing is still the item's
for (const l of ['3 motors', '3 batteries', '3 bearings', '3 steel rods', '3 litres', '3 AA cells', '3 Ah', '3 of 4', '3 in 1 tool', '3 stainless steel bolts', '3 M5 bolts', '3 of 100', '3 kits', '3 hinges'])
  assert.equal(other(cart('Arrives Jan 5 - ' + l), cart('Arrives Jan 5 - ' + l.replace('3', '6'))), true, l);
// a date half a year away that did move, or that was near
for (const [a, b] of [['Arrives Jul 3', 'Arrives Jul 20'], ['Arrives Jan 5', 'Arrives Jul 10'], ['Arrives Jan 5', 'Arrives Jun 20'], ['Arrives Jan 5', 'Arrives Oct 20'], ['Arrives Jan 5', 'Arrives Nov 20'], ['Arrives Jan 20', 'Arrives Dec 20']]) assert.equal(other(cart(a), cart(b), MADE, REAL, 1, 6), true, b);
// a range that comes to cross a month in the real run, or the year: the same order
for (const [a, b, from, to] of [['Arrives Jan 28 - 30', 'Arrives Jan 30 - Feb 3', 24, 28], ['Arrives 28 - 30 January', 'Arrives 30 January - 3 February', 24, 28], ['Arrives Jan 28 - 30', 'Arrives Jan 30 - 3', 24, 28], ['Arrives Dec 30 - 2', 'Arrives Jan 4 - 7', -3, 2],
  ['Arrives Dec 31', 'Arrives Jan 4', -3, 2], ['Membership until Jul 1', 'Membership until Jul 1', -2, 2], ['Member since Jul 3', 'Member since Jul 3', 1, 4],
  ['Arrives Jul 3', 'Arrives Jul 3', 1, 6], ['Arrives Jul 3', 'Arrives Jul 3', 1, 8], ['Arrives Jul 1', 'Arrives Jul 1', -3, 7]]) assert.equal(other(cart(a), cart(b), MADE, REAL, from, to), false, a);
// the practice run goes by the made-up contact and the person's own, the real run by theirs: a day on a line with their street or phone is read the same by both
for (const [a, b] of [['Ships in 4 days, call 604 555 0188', 'Ships in 4 days, call 604 555 0188'], ['=Delivery to 77 Alder Way by Jan 5 $8.50', '=Delivery to 77 Alder Way by Jan 11 $8.50'], ['Arrives Jan 5 to 77 Alder Way', 'Arrives Jan 11 to 77 Alder Way'], ['Pat Example, arrives Jan 5', 'Pat Example, arrives Jan 9']])
  for (const real of [REAL, [REAL, REAL]]) assert.equal(other(cart(a), cart(b), [MADE, REAL], real), false, a);
assert.equal(other(cart('Pat Example, arrives Jan 5'), cart('Pat Example, arrives Jan 20'), [MADE, REAL], REAL), true);
// a signed-in page shows the person's own address in the practice run too
assert.equal(other(cart('Pat Example', '77 Alder Way'), cart('Pat Example', '77 Alder Way'), [MADE, REAL], [REAL, REAL]), false);
// what is kept names nothing and has no digit in it; nothing is kept of a page that lists nothing
assert.deepEqual(keepCart([page('Rod', 'Arrives Tue, Jan 5 - 9', 'Ships in 4-7 days', 'Arrives Fri', 'By 1/5/2027', 'Jan 3', '=$1.00')], MADE, DAY(1)).days, [[[], ['on 8'], ['takes 7'], ['week'], [null], ['on 2'], []]]);
// a date with no year in it is the nearest one; a range ends at its last day, in the month after when that is the lower number
const dec = new Date(2026, 11, 30), reads = (l, d = dec) => keepCart([page(l, '=$1.00')], MADE, d).days[0][0];
for (const [l, want] of [['Arrives Jan 2', ['on 3']], ['Dec 30 - 2', ['on 3']], ['Dec 30 - Jan 2', ['on 3']], ['Wed, Dec 30 – Sat, Jan 2, 2027', ['by 3']], ['Dec 30, 2026 to Jan 2, 2027', ['by 3']], ['30 Dec - 2 Jan', ['on 3']], ['30 December 2026 - 2 January 2027', ['by 3']],
  ['1 - 2 January', ['on 3']], ['Jan 1 to 2', ['on 3']], ['Jan 2 - 3 x Rod', ['on 3']], ['Jan 2 - 3 pcs', ['on 3']], ['Jan 2 - 9.50', ['on 3']], ['tomorrow - Jan 2', ['by 1', 'on 3']], ['Ships Mon - Fri', ['week', 'week']]]) assert.deepEqual(reads(l), want, l);
const kept = JSON.stringify(keepCart([page(...cart())], MADE).frames); assert.match(kept, /^[a-p\[\]",]+$/); assert.equal(keepCart([page('.Hello')], MADE), null);
assert.notEqual(JSON.stringify(keepCart([page(...cart())], MADE).frames), kept);
// the items may sit in another frame
const two = keepCart([page('Rod', '=$1.00'), page('=Total $50.61')], MADE); assert.equal(otherThanKept(two, [page('=Total $50.61'), page('Rod', '=$1.00')], REAL, 5061), false); assert.equal(otherThanKept(two, [page('=Total $50.61')], REAL, 5061), true);
// the step that presses the button where the practice run ended: the same one of them, by a place or a click
const s = [{ click: '#next' }, { click: '#next' }, { place: '#go' }], at = (sel, nth) => ({ at: [].concat(sel), nth });
assert.deepEqual([walkedAt(s, at('#go', 0)), walkedAt(s, at('#next', 1)), walkedAt(s, at('#next', 2)), walkedAt(s, at(['#f', '#go'], 0)), walkedAt([{ in: '#f', click: '#go' }], at(['#f', '#go'], 0)), walkedAt([{ click: '#go', optional: true }], at('#go', 0))], [2, 1, -1, -1, 0, -1]);
console.log('ok');
