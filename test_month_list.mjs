// which option of a month list is the card's month: what it shows goes before its value, as some lists count from 0
import assert from 'node:assert/strict';
import { monthOption } from './buy_record.mjs';
const two = (n) => String(n).padStart(2, '0'), nums = [...Array(12).keys()];
const name = (lang, month = 'long') => (k) => new Intl.DateTimeFormat(lang, { month, timeZone: 'UTC' }).format(Date.UTC(2027, k, 15));
const list = (value, label, ...first) => [...first, ...nums.map((k) => ({ value: String(value(k)), label: String(label(k)) }))];
const all = (why, opts, lang = 'en') => { for (const k of nums) assert.equal(opts.indexOf(opts.find((o) => o.value === monthOption(opts, k + 1, lang)?.value)), opts.length - 12 + k, `${why}: month ${k + 1}`); };
const none = (why, opts, lang = 'en') => { for (const k of nums) assert.equal(monthOption(opts, k + 1, lang), null, `${why}: month ${k + 1}`); };
const head = { value: '', label: 'Month' }, head0 = { value: '0', label: 'Month' };
all('1 to 12', list((k) => k + 1, (k) => k + 1, head));
all('01 to 12', list((k) => two(k + 1), (k) => two(k + 1), { value: 'MM', label: 'MM' }));
all('value 1, shows 01', list((k) => k + 1, (k) => two(k + 1), head0));
for (const v of [(k) => k, two, (k) => k + 1, (k) => two(k + 1), name('en')]) {
  for (const s of ['long', 'short']) for (const l of ['en', 'fr', 'de', 'es', 'pl', 'ja']) all(`value ${v(0)}, ${s} name, ${l}`, list(v, name(l, s), head), l);
  all(`value ${v(0)}, shows 01`, list(v, (k) => two(k + 1), head));
  all(`value ${v(0)}, shows 01 - January`, list(v, (k) => `${two(k + 1)} - ${name('en')(k)}`, head));
  all(`value ${v(0)}, shows Jan (1)`, list(v, (k) => `${name('en', 'short')(k)} (${k + 1})`, head));
}
// names it can't read: the value decides, unless the list counts from 0
all('unknown names', list((k) => k + 1, (k) => 'm' + 'abcdefghijkl'[k], head));
all('unknown names, the heading has the value 0', list((k) => k + 1, (k) => 'm' + 'abcdefghijkl'[k], head0));
none('unknown names from 0', list((k) => k, (k) => 'm' + 'abcdefghijkl'[k], head));
none('unknown names from 0, January can\'t be chosen', list((k) => k, (k) => 'm' + 'abcdefghijkl'[k], head).filter((o) => o.value !== '0'));
none('unknown names from 00', list(two, (k) => 'm' + 'abcdefghijkl'[k], head));
all('Sept, from 0', list((k) => k, (k) => k === 8 ? 'Sept' : name('en', 'short')(k), head));
// month and year in one list: not a list of months
none('01/2027', nums.map((k) => ({ value: two(k + 1) + '2027', label: two(k + 1) + '/2027' })));
none('Jan 2027', nums.map((k) => ({ value: 'x' + k, label: name('en', 'short')(k) + ' 2027' })));
none('empty', []); none('only a heading', [head]);
assert.ok(monthOption(list(two, name('en')), 1, 'no such language!'), 'a page with a made-up language');
console.log('ok');
