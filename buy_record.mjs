#!/usr/bin/env node
/* buy_record.mjs: the screen-recorded checkout for `hive buy record` (buy's rules 2, 4 and 5, at the top of buy.py).

  node buy_record.mjs run --steps STEPS.json --card CARDFILE [--contact FILE] [--session FILE] --out DIR --allow-host shop.com --max-total 37.63
  node buy_record.mjs run --dry --steps STEPS.json [--contact FILE] [--session FILE] --out DIR --allow-host shop.com [--max-total 37.63]
  node buy_record.mjs scan [--card CARDFILE] [--contact FILE] FILE...   OCR video frames and images; exit 3 if any shows a card
                                                                         number or the person's contact details

--dry is the practice walk through a real merchant's checkout, with no card: --card is refused, $card.number / cvc / exp* steps
type nothing (the field is only checked: is it masked, what is it, is it in a cross-origin iframe), $card.billing_address.* are
fixed placeholders (never the person's), place reads the totals and presses nothing and ends the run, and card-used.json is never
written. From the first of those card fields on, a run with a --max-total holds each click, key, choice and tick to that total and
stops where a real run would (held_steps in the result: the steps that went through). A list for the card's expiry gets a made-up
one. The result adds card_fields, place_check and a survey of the last page's frames (cross-origin or not, canvas elements,
payment fields and their autocomplete). Chrome's own autofill popup is browser UI outside the page and a fresh headless profile
has no saved cards, so a dry run can't show it; the survey's autocomplete values say where a real profile would offer one.

`run` drives Chrome through the merchant's checkout from a steps file and records every frame. Before any page script, every frame
(cross-origin payment iframes and shadow roots included) gets a style that draws a grey bar over each text field's value, and any page text
with a run of 10+ digits (a page echoing the number back) as a grey bar too, so the card number, CVC, delivery address and contact details
never reach a frame. Card values come from the 0600 card file only through tokens in the steps ($card.number, $card.cvc,
$card.exp_month, $card.exp_year, $card.exp for MM/YY, $card.billing_address.postal_code, ...): the agent writes the steps without ever
seeing the number, and nothing here prints a resolved value. A card value goes only into a field the mask is seen covering (a
password field, or a text field whose value the mask turns to discs under its bar); anything else stops with exit 4 before a key is typed.

After the run every distinct frame (ffmpeg's mpdecimate drops near-duplicates, so a frame that differs only slightly from the last
kept one, such as a caret, is not read) and every screenshot is OCR'd twice, as is and sharpened 3x for small faint text; lines of
only digits are joined, so a number wrapped over two lines is still read. If any shows a full card number (a Luhn-valid 13-19 digit
run that starts 2 to 6, or 12 digits of this card), every recording and screenshot is deleted and it exits 3. Files are written to DIR/.stage-* and
move into DIR only after a clean scan; the stage is deleted on any exit, a kill (INT, TERM, HUP) included.

--contact FILE is the person's own details, a JSON file opened without following a symlink, owned by this user and readable by
no one else (refused otherwise): {"email", "phone", "name", "first_name", "last_name", "address": {"line1", "line2", "city",
"state", "postal_code", "country"}}. Steps use them only as $contact.email, $contact.phone, $contact.name, $contact.first_name,
$contact.last_name, $contact.address.line1/line2/city/state/state_name/postal_code/country (any other $contact path is exit 2; a
token for an empty value stops the run, line2 excepted), so no detail is ever in a steps file or printed. Page text holding one
of them (a sidebar echoing the email, an address summary, a phone split over elements) is masked like a long number, in every
frame, and so are a select's chosen option, a button's value and a placeholder. The OCR fails the recording (exit 3, everything
deleted) on the email, the phone's last 7 digits, the first and last name together, or the street number and name, and in a real
run on the card's billing name and street too; the city, state and zip are not checked (shipping quotes show them by design).
A dry run never types the person's file: it types fixed placeholders (dry-run@example.com, a 555 number, "Dry Run", 123 Test
Street) with only the file's city, state, zip and country, so the place step reads the checkout's shipping and tax for the
person's own area. With no --contact it uses a New York 10001 placeholder.

--session FILE signs the fresh browser in to the merchant: a 0600 JSON list of cookies (Playwright or CDP objects) that a merchant
tool exported from its own profile (jlc-cart's session-export.mjs). Only cookies for --allow-host and its subdomains go in, made
secure; nothing else of that profile does (no saved cards, no autofill), so the mask, the OCR and the host rule work as before. A
signed-in account shows the person's saved name, address and phone, so --session needs --contact, and then the whole contact file
is masked and OCR'd in a dry run too (the dry run still types only placeholders). A merchant's saved-address card that the text mask
can't match (a reworded street) is covered by the steps file's mask_css.

Rule 2, one card one purchase: once a card value is typed, DIR/card-used.json is written, and a later run into the same DIR that
uses $card or place is refused (exit 2). Rule: every acting step needs the top page on https on the approved host; a link or
redirect elsewhere is logged ("now at HOST") and the next acting step stops with exit 4. Popups are recorded (popup-N.webm) and
scanned like the main recording.

Steps: a JSON list, run in order, or {"mask_css": [SELECTOR, ...], "steps": [...]} where each selector's elements draw as grey
bars in every frame (a selector with { } ; < \\ or a comment, or one the page can't parse, is exit 2). A "stock_in": SELECTOR (or a list) beside them names the order's own item blocks on a shared cart: a dry run reads
its stock words from those blocks only, or from the whole page where none matches (one the page can't parse is exit 2). Each step may carry "in": "<iframe selector>" (or a list, for nested iframes) to act inside that frame.
  {"goto": "https://..."}              only https, only the approved merchant's host (--allow-host) or its subdomains; a page answered
                                       4xx, or one that is a refusal or a bot check, stops (exit 4, a dry run too) and says so
  {"click": SEL} {"fill": SEL, "value": V} {"type": SEL, "value": V} (key by key, for payment fields that need it)
  {"select": SEL, "value": V} {"check": SEL} {"uncheck": SEL} {"press": KEY, "on": SEL} {"wait": MS} {"waitFor": SEL}
  {"wallet": "empty"}                  on the payment page: stop (exit 4, a dry run too) if it shows a saved card ("**** 4242",
                                       "Visa ending in 4242") or a balance that isn't 0, or shows no balance line at all; "no-card"
                                       for a page with no balance line (any balance shown must still be 0)
  {"expect": "text"}                   stop (exit 4) unless the page shows this text
  {"shot": "name"}                     a screenshot DIR/name.png (masked like the video): the order confirmation is the receipt
  {"place": SEL, "total": "37.63"}     press the place-order button, only if the page's labelled total ("Total", "Order total",
                                       "Amount due", ...) is that total, in --currency (default usd), and no labelled total is above
                                       the approved one (--max-total, the default total); otherwise stop with exit 4, press nothing.
                                       With no labelled total, no amount on the page may be above it. The page is read twice, 0.7 s
                                       apart. A second after the press the page is read again: a total above the approved one then
                                       is exit 5 (the order may be placed; the recording is kept as evidence).
                                       In a dry run place presses nothing and ends the run; with no --max-total (and no total)
                                       it only reads the labelled totals, the amount to ask Link for (place_check.totals).
                                       A dry run also notes the stock words (backorder, out of stock, sold out, pre-order,
                                       "only N left") on every cart and checkout page it passes (place_check.stock).
Once the card is in, every step that could submit (a click, key, select, check, or a value with a newline) is checked like place.
Never a saved card, a balance or a coupon (rule 2: one card, one purchase): a click, check, select or press-on whose selector reads like
"save card", "saveCard", "save my info", "for future use", "top up", "recharge" or "buy coupon" is exit 2; one whose element says so
on the page (text, labels, aria-labelledby, its row), or a select choosing such an option, stops (exit 4); a press after which a
save-card box is ticked (it ticked one, or opened a page with one pre-ticked) must be followed by the uncheck that clears it, or
the next acting step stops (any press but an uncheck or place, made while a save-card box is ticked, stops, even if a fill
ticked it); a ticked save-card box anywhere on the page (any frame; a checkbox, switch, aria-pressed or a
"checked" class) stops place (a dry run reports save_card_ticked). The place total must equal --max-total (exit 2 otherwise), and
at the button every labelled total must be it. 3-D Secure is the person's step: a bank challenge in the page text or the URL of a
shown bank frame (50x50 or more), before a press once the card is in, or within 20 s after the order button (a jump to another
host, a new window, or a newly shown frame from a host not on --allow-host counts too), stops with exit 6. A real run's
place must be followed by a waitFor or expect (the order confirmation), else exit 2. HIVE_BUY_WATCH_PID=PID: the run wipes its
output and exits 1 if that process ends (a wrapper such as jlc-cart's checkout.mjs sets it, so a killed wrapper kills the run).
A coupon the person approved with the buy (`buy ask --coupon`, read from the ledger, never from the steps or a flag): the approved
total is what is paid after it, and the checkout takes two runs. Run 1 has no $card. step and no place: a wallet "no-card" step, then
one click on the order button, the last thing it does. That click is made once for a buy, and only when every labelled total is exactly
the approved total plus the coupon and the wallet check passes again. Any other shape is exit 2. Run 2 types the card and has the place
step, at exactly the approved total as always; the page must also show the coupon's name and amount, before the card and at the button.
Until its card is typed run 2 presses no order button either, but for one click on a plain "Pay" or "Pay now" (it opens the payment page
of the order run 1 made): only after run 1's press, and with no saved card on the page.
--shop FILE (buy.py's quote and record write it from a shop file, shopfile.py): the run is held to one shop. Pages, frames and
requests stay on its hosts and its payment host for anything that acts; a page that leaves them, opens a window elsewhere or reaches
for an address on this machine or its network ends the run (exit 4). Every connection goes through a proxy in this process that
looks the name up once and refuses private addresses; WebRTC and QUIC are off. The browser is clean: no --session. A card value is
typed only into a field that says it is one, in the shop's or the payment host's own frame, checked again at every key, and
each digit must show up there before the next. From the number's first digit on, any stop counts as an order that may be in. Before
place, and after the card is typed, the cart must hold exactly the ordered products. {"read": true}, before the card, reads the
lines, shipping, tax and total into "quote"; a real run stops there when the cart or the total isn't the approved one. A real run gives "receipt" (the last shot) and "charged" (null when the
page after the order names no total).
A dry run keeps the cart it reads at its place step: DIR/cart.json, each line as a salted hash, with no name, address, date or order
number in it, and how many days from that day a date or a delivery in it is. --cart FILE holds a run to such a cart, at the step that presses that same button (a place step, or a click that makes the
order before it is paid): if an item, count or price is another one, or the delivery takes days longer, nothing is pressed there (exit 4; a dry run says cart_same false).
A click there that went through leaves DIR/cart-checked.json, so a later run into the same DIR can pay that order without pressing the
button again. No step that presses it and no such note for the same cart, or a place step before it: exit 2. Not with --shop, whose rules
read the cart.
--ledger FILE --buy-id ID (buy.py passes them): just before the order button is pressed, one line there says so; if it can't be
written, nothing is pressed. --limit SECONDS: past that the run wipes its output and exits 1 (buy.py keeps the same limit a little
earlier; this one counts when buy.py was killed).
Exit: 0 done, 2 a refused steps file or a used card, 3 a card number was seen (all output deleted), 4 the checkout stopped,
5 a higher total showed after the order button, 6 a 3-D Secure check (stop and ask the person; never answer, cancel or retry it),
1 anything else.
Needs node, ffmpeg, tesseract and Chrome (CHROME, else google-chrome or chromium); playwright-core installs itself once into
~/.cache/hive-buy-node (HIVE_BUY_NODE). HIVE_BUY_RECORD_FIXTURE=DIR serves https://*.test/ from DIR, for the tests only. */
import { execFileSync, spawn } from 'node:child_process';
import { createHash, randomBytes } from 'node:crypto';
import { closeSync, constants as FS, existsSync, fstatSync, fsyncSync, mkdirSync, mkdtempSync, openSync, readFileSync, readSync, readdirSync, renameSync, rmSync, statSync, unlinkSync, writeFileSync, writeSync } from 'node:fs';
import { createRequire } from 'node:module';
import { availableParallelism, homedir, tmpdir } from 'node:os';
import { basename, extname, join } from 'node:path';
import { pathToFileURL } from 'node:url';
import { cartNo, cartRows, digitsIn, fieldNo, launchArgs, localURL, onHosts, openProxy, shopRules, tookDigit } from './buy_strict.mjs';

const PW = '1.62.1';
const envv = (n) => process.env['HIVE_' + n] || process.env['H2_' + n] || '';   // HIVE_<n>, or the older H2_<n>
// How many half-second looks for a bank's check follow the order button: 40 (20 s). HIVE_BUY_BANK_LOOKS lowers it only beside the
// tests' own shop: HIVE_BUY_RECORD_FIXTURE is set and every address the run may act on ends in .test, which no real shop's does
export const bankLooks = (hosts) => { const n = +envv('BUY_BANK_LOOKS'), ours = hosts?.length > 0 && hosts.every((h) => /^[a-z0-9.-]+\.test$/i.test(h));
  return ours && envv('BUY_RECORD_FIXTURE') && Number.isInteger(n) && n > 0 && n < 40 ? n : 40; };
const CMD = envv('CMD') || (existsSync(join(homedir(), 'core', 'h2')) && !existsSync(join(homedir(), 'core', 'hive')) ? 'h2' : 'hive');   // the hive's own command
const syncDir = (d) => { const fd = openSync(d, FS.O_RDONLY); try { fsyncSync(fd); } finally { closeSync(fd); } };
// one line at the ledger's end, on the disk before this returns; a line a crash cut short gets its own end first
const addLine = (file, line) => {
  const fd = openSync(file, 'a+', 0o600);
  try {
    const n = fstatSync(fd).size, last = Buffer.alloc(1); if (n) readSync(fd, last, 0, 1, n - 1);
    const all = Buffer.from((n && last[0] !== 10 ? '\n' : '') + line + '\n');
    if (writeSync(fd, all) !== all.length) throw Object.assign(new Error('short write'), { code: 'ENOSPC' });
    fsyncSync(fd);
  } finally { closeSync(fd); }
};
const die = (msg, code = 1) => { console.error('buy record: ' + msg); process.exit(code); };

export function playwright() {
  const cache = envv('BUY_NODE') || join(homedir(), '.cache', existsSync(join(homedir(), '.cache', 'h2-buy-node')) ? 'h2-buy-node' : 'hive-buy-node'), nm = join(cache, 'node_modules');
  if (!existsSync(join(nm, 'playwright-core', 'package.json'))) {
    mkdirSync(cache, { recursive: true });
    writeFileSync(join(cache, 'package.json'), JSON.stringify({ private: true, dependencies: { 'playwright-core': PW } }));
    console.error('buy record: installing playwright-core ' + PW + ' into ' + cache + ' (once)');
    try { execFileSync('npm', ['install', '--no-audit', '--no-fund', '--prefer-offline'], { cwd: cache, stdio: ['ignore', 2, 2] }); }
    catch { die('could not install playwright-core ' + PW + ' with npm (no network?); install it into ' + cache + ' and run again'); }
  }
  const pwc = join(homedir(), '.cache', 'ms-playwright');  // recordVideo needs Playwright's own ffmpeg build
  if (!(existsSync(pwc) && readdirSync(pwc).some((d) => d.startsWith('ffmpeg-')))) {
    console.error('buy record: installing Playwright\'s ffmpeg (once)');
    try { execFileSync(process.execPath, [join(nm, 'playwright-core', 'cli.js'), 'install', 'ffmpeg'], { stdio: ['ignore', 2, 2] }); }
    catch { die('could not install Playwright\'s ffmpeg (no network?): run `node ' + join(nm, 'playwright-core', 'cli.js') + ' install ffmpeg`'); }
  }
  return createRequire(join(cache, 'x.js'))('playwright-core');
}
function chrome() {
  for (const p of [process.env.CHROME, '/usr/bin/google-chrome', '/usr/bin/chromium', '/usr/bin/chromium-browser']) if (p && existsSync(p)) return p;
  die('no Chrome: set CHROME');
}

// The mask, in every frame before its own scripts: field values draw as grey bars, in shadow roots too (attachShadow is wrapped, and
// a sweep finds declarative ones), and any text with a run of 10 or more digits (a page echoing the number back) does as well.
// Selects, checkboxes, buttons and ordinary text stay readable.
const FIELDS = 'input:not([type=hidden]):not([type=checkbox]):not([type=radio]):not([type=submit]):not([type=button]):not([type=reset]):not([type=image]):not([type=range]):not([type=color]):not([type=file]), textarea, [contenteditable]:not([contenteditable=false])';
// The person's contact and address values are masked in page text as well, in every frame (a third-party iframe that echoes an
// address too). hide.words are privates()'s normalized words (normw): matched whole-word, so "1 main" is not found in "101 main".
// hide.digits are the phone's last 7 digits, matched in a text node or, for a number split over elements ("(415) <b>555</b>-0123"),
// in its parent's or grandparent's short text. Page scripts run after this and can replace any builtin: the match takes the ones
// it uses first and touches no overridable iterator or regex method with a value in hand, so no page script can read the values.
const MASK = (hide = { words: [], digits: [] }, extra = '') => `(() => {
  // A field's value turns to discs, and a grey bar as long as the value is drawn over them in place of the discs: a row of discs OCRs
  // as 0s, 2s, 6s and 8s now and then ("2080800086086 66666660066680" off the email and phone rows of a clean frame, 2026-12-28), and
  // one such run in ten passes Luhn and wipes a clean recording. An empty field stays empty and a placeholder stays readable. The discs
  // stay on underneath: they are what hides the value if a page's own style beats the bar. Page text holding a long number (an address
  // echoed with its phone, a card shown back) or one of the person's contact values becomes a plain grey bar for the same reason.
  // Whatever is masked has no transition: on a page with "transition: all" the discs would show until the page's fade to the bar ends.
  const css = '${FIELDS} { -webkit-text-security: disc !important; } :is(${FIELDS}):not(:placeholder-shown) {' +
    ' -webkit-text-fill-color: transparent !important; text-shadow: none !important; text-decoration: line-through #777 1em !important;' +
    ' transition: none !important; } [data-h2mask], [data-h2mask] * { -webkit-text-security: disc !important; color: transparent !important;' +
    ' text-shadow: none !important; transition: none !important; } [data-h2mask] { background: #777 !important; }' +
    ' [data-h2mask]::placeholder, [data-h2mask] *::placeholder { color: transparent !important; }' + ${JSON.stringify(extra)};
  const LONG = /\\d(?:[ \\u00a0.\\-]?\\d){9,}/;
  const ap = Reflect.apply, low = String.prototype.toLowerCase, cc = String.prototype.charCodeAt, inc = String.prototype.includes,
    fcc = String.fromCharCode, rtest = RegExp.prototype.test;
  const WORDS = ${JSON.stringify((hide.words || []).map((w) => ' ' + w + ' '))}, DIGITS = ${JSON.stringify(hide.digits || [])};
  const NW = WORDS.length, ND = DIGITS.length;
  const nm = (s) => {  // as normw: lowercase, runs of anything but a-z, 0-9, @ and letters past Latin-1 become one space, padded
    s = ap(low, '' + s, []); let o = ' ', gap = false;
    for (let i = 0; i < s.length; i++) {
      const c = ap(cc, s, [i]);
      if ((c >= 48 && c <= 57) || (c >= 97 && c <= 122) || c === 64 || c >= 192) { if (gap && o.length > 1) o += ' '; gap = false; o += ap(fcc, null, [c]); }
      else gap = true;
    }
    return o + ' ';
  };
  const nd = (s) => { s = '' + s; let o = ''; for (let i = 0; i < s.length; i++) { const c = ap(cc, s, [i]); if (c >= 48 && c <= 57) o += ap(fcc, null, [c]); } return o; };
  const words = (s) => { if (!NW) return false; const l = nm(s); for (let i = 0; i < NW; i++) if (ap(inc, l, [WORDS[i]])) return true; return false; };
  const digits = (s) => { if (!ND) return false; const d = nd(s); for (let i = 0; i < ND; i++) if (ap(inc, d, [DIGITS[i]])) return true; return false; };
  const mine = (s) => words(s) || digits(s);
  let sheet = null; try { sheet = new CSSStyleSheet(); sheet.replaceSync(css); } catch (e) {}
  const roots = new Set();
  const big = (p) => p === document.body || p === document.documentElement || p.tagName === 'HEAD';
  const hide = (t) => {
    if (!t || t.nodeType !== 3) return;
    const p = t.parentElement; if (!p || p.closest('[data-h2mask]')) return;
    const d = t.data;
    if (ap(rtest, LONG, [d]) || mine(d)) {
      if (big(p)) { const sp = document.createElement('span'); sp.setAttribute('data-h2mask', ''); p.insertBefore(sp, t); sp.appendChild(t); }
      else p.setAttribute('data-h2mask', '');
      return;
    }
    if (!ND || !nd(d).length) return;  // a phone split over elements: the nearest short parent that holds it all
    for (let e = p, k = 0; e && k < 2 && !big(e); e = e.parentElement, k++) {
      const tc = e.textContent || ''; if (tc.length > 200) return;
      if (digits(tc)) { e.setAttribute('data-h2mask', ''); return; }
    }
  };
  // what text nodes don't hold: a select's chosen option, a button's or field's value, a placeholder
  const controls = (root) => {
    if (!NW && !ND) return;
    const els = root.querySelectorAll('select, input, textarea, button');
    for (let i = 0; i < els.length; i++) {
      const e = els[i]; if (e.hasAttribute('data-h2mask')) continue;
      let s = ' ' + (e.getAttribute('placeholder') || '') + ' ' + (e.getAttribute('value') || '');
      if (e.tagName === 'SELECT') { const o = e.selectedOptions; for (let j = 0; j < o.length; j++) s += ' ' + o[j].text; }
      else if (e.tagName !== 'BUTTON') s += ' ' + (e.value || '');
      if (mine(s)) e.setAttribute('data-h2mask', '');
    }
  };
  const walk = (n) => {
    if (!n) return;
    if (n.nodeType === 3) return hide(n);
    if (n.nodeType !== 1 && n.nodeType !== 11 && n.nodeType !== 9) return;
    const w = document.createTreeWalker(n, 4); let t; while ((t = w.nextNode())) hide(t);
  };
  // controls() runs on every mutation batch and before every paint too (a script setting a select's index or a value makes no
  // mutation), so a new option, button or placeholder never reaches a frame unmasked
  let ctl = () => {};
  const mo = new MutationObserver((ms) => { for (const m of ms) { if (m.type === 'characterData') hide(m.target); else if (m.type === 'childList') for (const n of m.addedNodes) walk(n); } ctl(); });
  const OBS = { childList: true, subtree: true, characterData: true, attributes: true, attributeFilter: ['value', 'placeholder'] };
  const watch = (root) => {
    if (roots.has(root)) return; roots.add(root);
    try { if (sheet && !root.adoptedStyleSheets.includes(sheet)) root.adoptedStyleSheets = [...root.adoptedStyleSheets, sheet]; } catch (e) {}
    try { mo.observe(root, OBS); walk(root); } catch (e) {}
  };
  const keep = () => { try { if (sheet && !document.adoptedStyleSheets.includes(sheet)) document.adoptedStyleSheets = [...document.adoptedStyleSheets, sheet]; } catch (e) {} };
  const add = () => { if (document.documentElement && !document.getElementById('__h2mask')) { const st = document.createElement('style'); st.id = '__h2mask'; st.textContent = css; document.documentElement.appendChild(st); } };
  const att = Element.prototype.attachShadow;
  Element.prototype.attachShadow = function (o) { const r = att.call(this, o); watch(r); return r; };
  const sweep = (root) => { for (const el of root.querySelectorAll('*')) if (el.shadowRoot) { watch(el.shadowRoot); sweep(el.shadowRoot); } };
  mo.observe(document, OBS);
  new MutationObserver(add).observe(document, { childList: true, subtree: true });
  add(); keep(); walk(document);
  ctl = () => { try { controls(document); roots.forEach((r) => controls(r)); } catch (e) {} };
  const raf = window.requestAnimationFrame, frame = () => { ctl(); ap(raf, window, [frame]); }; ap(raf, window, [frame]);
  setInterval(() => { keep(); add(); try { sweep(document); } catch (e) {} ctl(); }, 100);
  document.addEventListener('DOMContentLoaded', () => { try { sweep(document); walk(document); } catch (e) {} ctl(); });
})();`;

// --- the card file, read into memory only ---
function cardOf(file) {
  if (!file) return null;
  let j = JSON.parse(readFileSync(file, 'utf8'));
  if (Array.isArray(j)) j = j[0];
  const c = (j && j.card) || j;
  if (!c || !c.number) die('the card file has no card in it');
  return c;
}
// US state codes to names, for a merchant whose state dropdown lists names ($card.billing_address.state_name)
const US_STATES = { AL: 'Alabama', AK: 'Alaska', AZ: 'Arizona', AR: 'Arkansas', CA: 'California', CO: 'Colorado', CT: 'Connecticut', DE: 'Delaware',
  DC: 'District of Columbia', FL: 'Florida', GA: 'Georgia', HI: 'Hawaii', ID: 'Idaho', IL: 'Illinois', IN: 'Indiana', IA: 'Iowa', KS: 'Kansas',
  KY: 'Kentucky', LA: 'Louisiana', ME: 'Maine', MD: 'Maryland', MA: 'Massachusetts', MI: 'Michigan', MN: 'Minnesota', MS: 'Mississippi',
  MO: 'Missouri', MT: 'Montana', NE: 'Nebraska', NV: 'Nevada', NH: 'New Hampshire', NJ: 'New Jersey', NM: 'New Mexico', NY: 'New York',
  NC: 'North Carolina', ND: 'North Dakota', OH: 'Ohio', OK: 'Oklahoma', OR: 'Oregon', PA: 'Pennsylvania', RI: 'Rhode Island', SC: 'South Carolina',
  SD: 'South Dakota', TN: 'Tennessee', TX: 'Texas', UT: 'Utah', VT: 'Vermont', VA: 'Virginia', WA: 'Washington', WV: 'West Virginia',
  WI: 'Wisconsin', WY: 'Wyoming', PR: 'Puerto Rico', GU: 'Guam', VI: 'U.S. Virgin Islands', AS: 'American Samoa', MP: 'Northern Mariana Islands',
  AA: 'Armed Forces Americas', AE: 'Armed Forces Europe', AP: 'Armed Forces Pacific' };
// Canadian province and territory codes to names (no code is also a US one)
const CA_PROVINCES = { AB: 'Alberta', BC: 'British Columbia', MB: 'Manitoba', NB: 'New Brunswick', NL: 'Newfoundland and Labrador',
  NS: 'Nova Scotia', NT: 'Northwest Territories', NU: 'Nunavut', ON: 'Ontario', PE: 'Prince Edward Island', QC: 'Quebec',
  SK: 'Saskatchewan', YT: 'Yukon' };
// $card.* from the card file, $contact.* from the contact file (--contact). An address's line2 may be missing: it is then empty.
// A $contact token may name only these paths: each is a value privates() masks and contactLeaks() knows (or one they leave out by
// design, the country), so no other key of the file can be typed unwatched.
const CONTACT_PATHS = ['email', 'phone', 'name', 'first_name', 'last_name', 'address.line1', 'address.line2', 'address.city', 'address.state',
  'address.state_name', 'address.postal_code', 'address.country'];
export function resolve(v, card, contact) {
  if (typeof v !== 'string') return v;
  const [kind, obj] = v.startsWith('$card.') ? ['card', card] : v.startsWith('$contact.') ? ['contact', contact] : [];
  if (!kind) return v;
  const path = v.slice(kind.length + 2);
  if (kind === 'contact' && !CONTACT_PATHS.includes(path)) die(`${v} is not a contact token: use one of ${CONTACT_PATHS.map((x) => '$contact.' + x).join(', ')}`, 2);
  if (!obj) die(`a $${kind} token needs --${kind}`, 2);
  if (kind === 'card' && path === 'exp') return String(card.exp_month).padStart(2, '0') + '/' + String(card.exp_year).slice(-2);
  const dig = (p) => { let x = obj; for (const k of p.split('.')) x = x == null ? undefined : x[k]; return x; };
  if (path.endsWith('state_name')) {
    const st = String(dig(path.slice(0, -5)) ?? '').trim();  // ...state_name reads ...state
    if (!st) die(`the ${kind} file has no ${v.slice(0, -5)}`, 2);
    return stateName(st, dig(path.slice(0, -10) + 'country'));
  }
  const x = dig(path);
  if ((x == null || x === '') && /(^|\.)line2$/.test(path)) return '';
  if (x == null || typeof x === 'object' || (kind === 'contact' && x === '')) die(`the ${kind} file has no ${v}`, 2);
  return String(x);
}
// a US or Canadian code to its name, by the address's country (US when it has none); already a name, or another code: as it is
const stateName = (st, country) => {
  const c = String(st ?? '').trim(), k = c.toUpperCase(), cc = String(country ?? '').trim().toUpperCase();
  return (['CA', 'CAN', 'CANADA'].includes(cc) ? CA_PROVINCES[k] : US_STATES[k] || CA_PROVINCES[k]) || c;
};
// --contact: the person's email, phone, name and delivery address, from a JSON file only the owning account can read
//   {"email": "...", "phone": "...", "name": "...", "address": {"line1", "line2", "city", "state", "postal_code", "country"}}
// (first_name and last_name are optional: they default to the name's first and last word). It is opened without following a
// symlink and checked on the open file (a regular file, the account's own, mode 0600 or tighter), so it can't be swapped between the check
// and the read. Its values are typed only through $contact.* tokens, masked in page text (MASK) and looked for in every frame (scan).
function ownJSON(file, flag) {  // a JSON file only this account can read, checked on the open file (no symlink, no swap)
  let fd; try { fd = openSync(file, FS.O_RDONLY | FS.O_NOFOLLOW); }
  catch (e) { die(e.code === 'ELOOP' ? `${flag}: ${file} is a symlink: give the file itself` : flag + ': no file ' + file, 2); }
  try {
    const st = fstatSync(fd);
    if (!st.isFile()) die(`${flag}: ${file} is not a plain file`, 2);
    if (st.uid !== process.getuid()) die(`${flag}: ${file} is not this user's own file`, 2);
    if (st.mode & 0o077) die(`${flag}: ${file} can be read by others: chmod 600 it`, 2);
    try { return JSON.parse(readFileSync(fd, 'utf8')); } catch { die(flag + ': ' + file + ' is not JSON', 2); }
  } finally { try { closeSync(fd); } catch {} }
}
export function contactOf(file) {
  if (!file) return null;
  const j = ownJSON(file, '--contact');
  if (!j || typeof j !== 'object' || Array.isArray(j)) die('--contact: ' + file + ' is not a JSON object', 2);
  const t = (x) => (x == null || typeof x === 'object' ? '' : String(x).trim());
  const ad = j.address && typeof j.address === 'object' ? j.address : {}, name = t(j.name), parts = name.split(/\s+/).filter(Boolean);
  return { email: t(j.email), phone: t(j.phone), name, first_name: t(j.first_name) || parts[0] || '',
    last_name: t(j.last_name) || (parts.length > 1 ? parts[parts.length - 1] : ''),
    address: { line1: t(ad.line1), line2: t(ad.line2), city: t(ad.city), state: t(ad.state), postal_code: t(ad.postal_code), country: t(ad.country) } };
}
// --session FILE: a signed-in merchant session, the cookies a merchant tool exported from its own browser profile (jlc-cart's
// session-export.mjs), as Playwright or CDP cookie objects. Opened like --contact (no symlink, this account's own file, 0600). Only
// cookies for the approved host and its subdomains are kept, each made secure; they go into this run's fresh context and nothing
// else of that profile does (no saved cards, no autofill, no history), so the mask, the OCR and the host rule are unchanged. A
// value is never printed: the log says only how many cookies went in.
export function sessionCookies(list, allow) {
  if (!Array.isArray(list)) return null;
  const base = String(allow).toLowerCase().replace(/^www\./, ''), SS = { strict: 'Strict', lax: 'Lax', none: 'None' };
  const out = [];
  for (const c of list) {
    if (!c || typeof c !== 'object' || typeof c.name !== 'string' || !c.name || typeof c.value !== 'string' || /[\r\n;]/.test(c.name + c.value)) continue;
    const d = String(c.domain || '').toLowerCase(), h = d.replace(/^\./, '');
    // the host's own, a subdomain's, or a parent domain's (allow cart.jlcpcb.com keeps .jlcpcb.com); another site's (an ad network's) stays out
    if (!h || !(h === base || h.endsWith('.' + base) || (h.includes('.') && base.endsWith('.' + h)))) continue;
    const exp = Number(c.expires);
    out.push({ name: c.name, value: c.value, domain: d, path: typeof c.path === 'string' && c.path.startsWith('/') ? c.path : '/',
      expires: c.session || !(exp > 0) ? -1 : Math.floor(exp), httpOnly: !!c.httpOnly, secure: true, sameSite: SS[String(c.sameSite || '').toLowerCase()] || 'Lax' });
  }
  return out;
}
export function sessionOf(file, allow) {
  if (!file) return null;
  const c = sessionCookies(ownJSON(file, '--session'), allow);
  if (!c) die('--session: ' + file + ' is not a JSON list of cookies', 2);
  if (!c.length) die(`--session: ${file} has no cookie for ${allow}`, 2);
  return c;
}
// A steps file may be {"mask_css": [SELECTOR, ...], "steps": [...]}: each selector's elements draw as grey bars in every frame, like
// page text holding a contact value (a merchant's saved-address card, an account menu with the person's name). A selector is one
// CSS selector list, nothing that could close the rule ({ } ; < \\ or a comment).
export function maskCss(sels) {
  if (sels == null) return '';
  if (!Array.isArray(sels) || !sels.every((x) => typeof x === 'string' && x.trim() && x.length <= 300 && !/[{};<\\\r\n]|\/\*|\*\//.test(x)))
    return null;
  return sels.map((x) => ` :is(${x}), :is(${x}) * { -webkit-text-security: disc !important; color: transparent !important; text-shadow: none !important; transition: none !important; }` +
    ` :is(${x}) { background: #777 !important; } :is(${x})::placeholder, :is(${x}) *::placeholder { color: transparent !important; }`).join('');
}
// {"wallet": "empty"} on the merchant's payment page: the account must hold no saved card and no balance (rule 2: the
// account stays card-free and balance-free). A saved card shows as a masked number ("**** 4242", "Visa ending in 4242", "Mastercard
// 4242"). "empty" also needs a balance the page shows, every one 0 (a page that shows none fails: it can't be told apart from a
// page that hides one); "no-card" checks the card and any balance shown, for a page with no balance line.
const MASKED_CARD = [/(?:[*•·●x]\s?){2,}[\s-]*\d{4}(?!\d)/i, /\b(?:ending|ends)(?:\s+(?:in|with))?\s*:?\s*\d{4}(?!\d)/i, /\blast\s*(?:4|four)(?:\s*digits)?\s*:?\s*\d{4}(?!\d)/i,
  /\b(?:visa|master\s?card|amex|american express|discover|jcb|union\s?pay|diners(?: club)?|maestro)\b\W{0,6}\d{4}(?!\d)/i];
const BALANCE = /\b(?:balance|store credit|account credit|gift card credit|wallet|credits?(?=\s*:))\b(?!\s*(?:due|to pay|owed))/gi;
export function balances(text) {  // the amounts the page labels as a balance: the first number after each label (up to the next
  const out = [], lines = String(text).split('\n');  // label on that line), or on the next line; every label on a line counts
  for (let i = 0; i < lines.length; i++) {
    const ms = [...lines[i].matchAll(BALANCE)];
    ms.forEach((m, j) => {
      const after = lines[i].slice(m.index + m[0].length, ms[j + 1]?.index ?? undefined), next = (lines.slice(i + 1).find((l) => l.trim()) || '');
      const num = /(-?)\D{0,8}?(\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d{1,2}))?/.exec(/\d/.test(after) ? after : j === ms.length - 1 ? next : '');
      if (num) out.push({ label: m[0], cents: (num[1] ? -1 : 1) * (+num[2].replace(/,/g, '') * 100 + +(num[3] || '0').padEnd(2, '0')) });
    });
  }
  return out;
}
export function wallet(text, mode = 'empty') {
  for (const re of MASKED_CARD) { const m = re.exec(text); if (m) return `the account has a saved card (${m[0].replace(/\d(?=\d{0,3}$)/g, '#').trim()}): it must stay card-free; remove it by hand, nothing pressed`; }
  const b = balances(text), some = b.find((x) => x.cents !== 0);
  if (some) return `the account shows a ${some.label} of ${(some.cents / 100).toFixed(2)}: it must stay balance-free, nothing pressed`;
  if (mode === 'empty' && !b.length) return 'the page shows no balance line, so an empty balance can\'t be checked: nothing pressed';
  return null;
}
// A 3-D Secure (or any bank) challenge is the person's step: the run stops with exit 6 and an agent never answers one.
const THREEDS = /\b3-?d\s?secure\b|\b3ds\b|verified by visa|mastercard (?:id check|securecode)|\bsecurecode\b|\bsafekey\b|\bprotectbuy\b|(?:verify|authenticate|confirm) (?:this|your|the) (?:payment|purchase|transaction)|one-?time (?:passcode|password|code)|(?:code|otp) (?:was |has been )?sent to your (?:phone|mobile|bank)|enter the (?:verification )?code (?:we|sent)|purchase authentication|approve (?:it |this |the )?(?:payment |purchase |transaction )?(?:in|on|with|using) your (?:bank(?:ing)?|mobile|card issuer'?s?) app|(?:code|otp) from your (?:bank|card issuer)|approve (?:it |this |the )?(?:payment |purchase |transaction )?in (?:the|your) app|open your (?:bank(?:ing)?|mobile) app|(?:we )?sent (?:a |the )?(?:code|otp) to your (?:phone|mobile)|authentication (?:is )?required|waiting for (?:your )?bank|bank (?:verification|authentication)/i;
const THREEDS_URL = /3ds|3d[_-]?secure|three[_-]?d|threeds|\/acs[\/?]|\bacs\.|challenge|authenticat|cardinalcommerce|arcot|securecode|safekey/i;
const NOT3DS_URL = /^https:\/\/(?:[^/]+\.)?(?:hcaptcha\.com|recaptcha\.net)(?=[/:?#]|$)|^https:\/\/(?:www\.)?google\.com\/recaptcha\/|^https:\/\/js\.stripe\.com\/v3\/elements-inner/i;
export const threeDS = (text, urls = [], allow = '') => THREEDS.test(text) ||
  urls.some((u) => { try { return !hostOK(u, allow || '-') && !NOT3DS_URL.test(u) && THREEDS_URL.test(u); } catch { return false; } });
// A shop that turns this browser away: an answer of 4xx, or a refusal or bot-check page sent with a 200. The run stops there and never
// tries to get past it. Only the top page's own words count (a captcha box a normal checkout carries sits in a frame), and only on a
// page with little else on it, so a product page or a help article that mentions one of these isn't taken for it.
const WALL = /^\s*(?:error\s*\d*:?\s*)?(?:access(?: to this page)? (?:has been )?(?:denied|blocked)|403 forbidden|forbidden|request blocked|you have been blocked|sorry, you have been blocked|pardon our interruption|just a moment\.*|attention required!?.*|are you (?:a )?(?:human|robot)\??)\s*$/im;
const BOTCHECK = /perform(?:s|ing) (?:a )?security (?:verification|check)|(?:verify|verifying|confirm|make sure|check(?:ing)?) (?:that )?you(?:'|\u2019)?(?:re| are) (?:not a (?:ro)?bot|(?:a )?human)|checking your browser before|unusual (?:traffic|activity) from your|press (?:&|and) hold to confirm|enter the characters you see below/i;
export function refusal(status, title = '', text = '') {  // why the page isn't the shop's, or null
  if (status === 404 || status === 410) return `the shop has no page at this address (answered ${status})`;
  const short = text.length <= 3000, bot = short && BOTCHECK.test(title + '\n' + text), wall = short && WALL.test(title + '\n' + text);
  if (!(status >= 400 && status < 500) && !bot && !wall) return null;
  return 'the shop refused this browser (' + [status >= 400 ? 'answered ' + status : '', bot ? 'a bot check' : wall ? 'a refusal page' : ''].filter(Boolean).join(', ') + ')';
}
// A shop's name that lapsed: a gambling site or a parked page answers there now, and can carry a form that looks like the shop's. Read
// from the page's title and description only (a shop may sell poker chips), and a parked page only when it is a small one. The same words
// as projects/h2-buy/tools/shopcheck.py, which looks at the front page before an ask; this looks at every page a run is about to act on.
const TAKEN = /\b(?:togel|hondatoto|sbobet|slot gacor|judi (?:online|bola|slot)|(?:situs|agen|bandar) (?:slot|judi|toto|lotto|bola|casino)|(?:slot|toto) (?:online )?terpercaya|online casino|casino online)\b/i;
const PARKED = /(?<!public )domain (?:name )?(?:is |may be )?for sale|buy this domain|this domain is parked|sedoparking|parkingcrew|window\.location\.href\s*=\s*["']\/lander/i;
export function taken(heads, source = '') {  // why this page is no longer the shop's, or null
  const hit = heads.map((h) => String(h || '').match(TAKEN)).find(Boolean);
  if (hit) return `this page is a gambling site now ("${hit[0]}"), not the shop`;
  return source.length < 60000 && PARKED.test(source) ? 'this page is parked or its name is for sale, there is no shop here' : null;
}
// Runs in the page: its title and descriptions, and its source when it is small enough to be a parked page
const HEADS = () => {
  const src = document.documentElement ? document.documentElement.outerHTML : '';
  return [[document.title, ...[...document.querySelectorAll('meta')].filter((m) => ['name', 'property', 'itemprop'].some((k) => /^(?:og:|twitter:)?(?:title|description|site_name)$/i.test(m.getAttribute(k) || '')))
    .map((m) => m.getAttribute('content') || '')], src.length < 60000 ? src : ''];
};
// Never tick "save this card", add balance or buy a coupon (rule 2: one card, one purchase). A click or check whose element reads like one stops.
export const SAVECARD = /\b(?:save|remember|store|keep)\b[^.\n]{0,40}\b(?:card|payment|details|method|info|information)s?\b|\b(?:for|in) (?:future|later|next time) (?:use|purchases?|payments?|orders?|checkouts?)\b|\b(?:use|charge) this card (?:again|next time|for future)|\b1-?click checkout\b|\b(?:set|make) (?:it |this |as )*(?:my |the )?default (?:card|payment)|\bbind (?:this |the |a |my )?(?:bank )?card\b|\badd (?:it |this card )?to (?:my |your )?wallet\b/i;
// a selector's words: "#saveCard", "save_card" and "save-card" all read "save card"
export const selWords = (x) => String(x).replace(/([a-z])([A-Z])/g, '$1 $2').replace(/[-_]/g, ' ');
export const TOPUP = /\b(?:recharge|top[\s-]?up|add (?:balance|funds|credit|money)|buy (?:a )?coupons?|purchase (?:a )?coupons?)\b/i;
// What an order button says. A dry run never presses one, whatever step names it: a click, a key, a form's own submit.
// Asking twice is cheap and an order isn't, so "Confirm order" on a shop where another page follows is refused too.
const OBJ = '(?:orders?|purchases?|payments?|bid)', ITS = '(?:(?:my|your|the|this|an?|secure) )*';
export const ORDER = new RegExp([
  `\\b(?:place|submit|complete|confirm|finali[sz]e|finish|send|process|make|authori[sz]e|approve) ${ITS}${OBJ}\\b(?! (?:method|details|info|information|history|status|address)\\b)`,
  '\\bcommit to buy\\b', '\\b(?:buy|order|purchase|pay|donate) (?:it |this )?(?:now|today)\\b', '^(?:pay|order|buy|purchase|place|donate)[ !.]*$',
  '\\bpay (?:the )?(?:total|balance|securely|in full)\\b', '\\bpay (?:[a-z]{2,3} ?)?[$€£¥₩₹]? ?\\d', '\\bpay [^a-z0-9 ]{1,3} ?\\d',
  // a verb and its amount, whatever stands between: "Buy for $37.63", "Pay - $37.63" (not "Checkout $37.63", a cart's own way on)
  '\\b(?:pay|buy|order|purchase|confirm|complete|donate)(?: (?:for|of|now|only))*[^a-z0-9]{1,5}(?:[a-z]{2,3} ?)?(?:[$€£¥₩₹] ?\\d|\\d[\\d,]*[.,]\\d\\d\\b)',
  '\\b(?:slide|swipe|drag|hold|press|tap) (?:right )?to (?:pay|order|buy|purchase|confirm|place)\\b',
  '\\b(?:agree|accept|submit|confirm|order|book|buy|checkout|check out|continue|save) (?:and|&|\\+) (?:pay|order|buy|place|book)\\b', '\\bobligation to pay\\b', '\\bcomplete (?:(?:my|your|the|secure) )*(?:checkout|booking|reservation)\\b', '\\b(?:pay|buy|checkout|check out) with (?:link|paypal|venmo|(?:apple|google|shop|amazon|samsung) ?pay|gpay|klarna|affirm|afterpay|alipay|wechat)\\b',
  '\\b(?:start|confirm|activate) (?:my |your |the )?(?:subscription|membership)\\b',
  'zahlungspflichtig|kostenpflichtig|\\bjetzt (?:kaufen|bestellen|bezahlen|zahlen)\\b|bestellung (?:abschicken|aufgeben|absenden|abschlie|best)|kauf abschlie',
  '\\b(?:passer|valider|confirmer|finaliser) (?:la |ma |votre )?(?:commande|paiement|achat)|\\b(?:payer|acheter|commander) (?:maintenant|\\d)|^(?:payer|commander)$',
  '\\b(?:realizar|hacer|confirmar|finalizar|enviar|efetuar|completar) (?:el |la |mi |o |a )?(?:pedido|compra|pago|pagamento)|\\b(?:pagar|comprar) (?:ahora|ya|agora|\\d)|^pagar$',
  "\\b(?:acquista|paga|ordina) ora\\b|\\b(?:effettua|conferma|invia|completa) (?:l['\u2019 ])?(?:ordine|acquisto)", '\\bnu (?:kopen|betalen|bestellen)\\b|bestelling (?:plaatsen|bevestigen|afronden)',
  '(?:提交|确认|確認|送出|提出)(?:订单|訂單|付款|支付)|(?:立即|马上|去|立刻)(?:支付|付款|购买|購買|下单|下單|结算)|下单并支付', '注文を?(?:確定|する)|購入(?:する|を確定)|今すぐ(?:買う|購入)|支払う', '결제하기|주문하기|구매하기',
].join('|'), 'i');
// The same without a bare "Pay" or "Pay now": what opens the payment page of an order that was already made
export const MAKES = new RegExp('^(?!pay(?: now)?[ !.]*$)[\\s\\S]*?(?:' + ORDER.source + ')', 'i');
// Runs in the page: what the thing at e says when pressing it orders, or ''. A press goes up to every parent, so each one that can be
// pressed (or is no more than a few words) is read; place(n) says whether n is the button the place step names. With a = [source, 'any']
// it looks for anything in e that shows and reads like an order button instead, open shadow roots included.
const ORDERAT = function at(e, a, place) {
  const [src, any] = [].concat(a), re = new RegExp(src, 'i'), t = (x) => String(x || '').replace(/\s+/g, ' ').trim();
  const BTN = 'button, a, input, [role=button], [role=link], [role=menuitem], [role=switch], [role=slider]', sw = (x) => t(x).replace(/([a-z])([A-Z])/g, '$1 $2').replace(/[-_]/g, ' ');
  if (any) {
    const roots = [e];
    for (const r of roots) for (const b of r.querySelectorAll('*')) {
      if (b.shadowRoot) roots.push(b.shadowRoot);
      if (!b.matches(BTN + ', summary, [onclick], [tabindex]') && (b.childElementCount || t(b.textContent).length > 40 || !re.test(t(b.textContent)))) continue;
      const w = !/^(?:script|style|title|option|template)$/.test(b.localName) && b.getClientRects().length && at(b, src); if (w) return w;
    }
    return '';
  }
  for (let n = e, i = 0; n && i < 40; n = n.parentElement || (n.getRootNode && n.getRootNode().host) || null, i++) {
    if (!n.matches) continue;
    if (place && place(n)) return t(n.innerText || n.value) || 'the place step\'s button';
    if (n.matches('input:not([type=submit]):not([type=button]):not([type=image]):not([type=range]), select, textarea, [role=checkbox], [role=radio]')) return '';
    if (n.matches('label') && n.control && /^(?:checkbox|radio)$/.test(n.control.type)) return '';
    const btn = n.matches(BTN), press = btn || n.matches('summary, [onclick]') || (n.localName || '').includes('-'), raw = String(n.innerText || ''), text = t(raw);
    const said = [text.length <= (btn ? 1000 : press ? 120 : 40) ? text : ''], by = (n.getAttribute('aria-labelledby') || '').split(/\s+/).filter(Boolean).map((id) => document.getElementById(id));
    if (press) said.push(t(n.getAttribute('aria-label')), t(n.title), ...by.map((x) => t(x && x.innerText)));
    if (btn) said.push(...(text.length <= 1000 ? raw.split('\n').map(t) : []),  // "Pay" over a line of small print
      t(n.value), t(n.alt), sw(n.id), sw(n.getAttribute('name')), ...[...n.querySelectorAll('img[alt], [aria-label]')].slice(0, 5).map((x) => t(x.alt || x.getAttribute('aria-label'))));
    const hit = said.find((x) => x && x.length <= 1000 && re.test(x)); if (hit) return hit;
    if (n.matches('[role=switch]')) return '';  // a setting, unless its own words order ("Slide to pay")
  }
  return '';
};
// A dry run's second lock, in every page before the page's own scripts: an event that would press an order button never gets to the
// page, so a button that changes its words during the wait, a wrapper around it or a script that presses it orders nothing either.
// Before each step the run hands it the place step's button (window[key](button)), found the way the step itself would find it. One
// that looks just the same counts too: a page may draw the button again between that look and the press.
const HOLD = (src, sel, key, at) => {
  const say = console.debug.bind(console), told = (w) => say(key + String(w).slice(0, 120)), seen = new Set();
  const look = (e) => [e.localName, e.id, e.getAttribute('class'), e.getAttribute('name'), String(e.innerText || e.value || '').trim()].join('\n');
  Object.defineProperty(window, key, { value: (e) => { seen.add(look(e)); mine.add(e); return true; } });
  const mine = new WeakSet(), css = () => { try { return sel ? document.querySelector(sel) : null; } catch { return null; } };
  const why = (e) => { const c = css(); return at(e, src, (n) => n === c || mine.has(n) || (seen.size > 0 && seen.has(look(n)))); };
  const stop = (ev, w) => { ev.preventDefault(); ev.stopImmediatePropagation(); told(w); };
  const from = (ev) => (ev.composedPath && ev.composedPath()[0]) || ev.target;
  for (const k of ['pointerdown', 'mousedown', 'touchstart', 'pointerup', 'mouseup', 'touchend', 'click', 'dblclick', 'auxclick']) window.addEventListener(k, (ev) => {
    const w = why(from(ev)); if (w) stop(ev, w); }, { capture: true, passive: false });
  // every key but the ones that only move on: an arrow slides a "slide to pay"
  for (const k of ['keydown', 'keypress', 'keyup']) window.addEventListener(k, (ev) => { if (/^(?:Tab|Escape|Shift)$/.test(ev.key)) return; const w = why(from(ev)); if (w) stop(ev, w); }, true);
  window.addEventListener('submit', (ev) => {
    const f = from(ev), b = ev.submitter ? [ev.submitter] : [...(f.elements || [])].filter((x) => /^(?:submit|image)$/.test(x.type));
    for (const x of b) { const w = why(x); if (w) return stop(ev, w); } }, true);
};
// The keys a dry run may press while an order button shows: they move, delete or type one character. Any other (Enter by any of its
// names, Space, a shortcut) goes wherever the page sends it.
const CALMKEY = /^(?:Shift\+)?(?:Tab|Escape|Arrow(?:Up|Down|Left|Right)|Backspace|Delete|Home|End|Page(?:Up|Down)|[!-~])$/;
// The words the mask and the log compare: lowercase, every run of anything but a-z, 0-9, @ and letters past Latin-1 one space,
// padded with a space each side (MASK's nm does the same in the page), so "A.Name@example.com" and "a name@example com" are one value
export const normw = (s) => ' ' + String(s ?? '').toLowerCase().replace(/[^a-z0-9@À-￿]+/g, ' ').trim() + ' ';
const digitsOf = (s) => String(s ?? '').replace(/\D/g, '');
// "77 Mission Rock St" -> "77 mission": the house number and the street's first word, what any rewording of the street keeps
export const streetKey = (line1) => { const w = normw(line1).trim().split(' '); return w.length >= 2 && /^\d+[a-z]?$/.test(w[0]) ? w[0] + ' ' + w[1] : ''; };
const nameToks = (n) => normw(n).trim().split(' ').filter((x) => x.length >= 3);
// The person's values to keep off the recording: from the contact file, and in a real run the card's billing name and address.
// words: normalized (normw, unpadded), 3+ characters; digits: the phone's last 7 digits.
export function privates(card, contact) {
  const ba = card?.billing_address || {}, ad = contact?.address || {};
  const vals = [contact?.email, contact?.name, contact?.first_name, contact?.last_name, ...nameToks(contact?.name),
    ad.line1, ad.line2, ad.city, ad.postal_code, ad.state && stateName(ad.state, ad.country), streetKey(ad.line1),
    ba.name, ...nameToks(ba.name), ba.line1, ba.line2, ba.city, ba.postal_code, streetKey(ba.line1)];
  const words = vals.map((v) => normw(v).trim()).filter((w) => w.length >= 3);
  const p = digitsOf(contact?.phone), digits = p.length >= 7 ? [p.slice(-7)] : [];
  return { words: [...new Set(words)], digits };
}
// In the OCR: the email, the phone's digits, the name and the street show. The city, state and zip alone are too common to count:
// they are masked in the page but not looked for.
export function contactLeaks(text, contact, card) {
  if (!contact && !card?.billing_address) return false;
  const ba = card?.billing_address || {}, ad = contact?.address || {}, cmp = (s) => String(s ?? '').toLowerCase().replace(/[^a-z0-9@À-￿]/g, '');
  const email = cmp(contact?.email), phone = digitsOf(contact?.phone).slice(-7);
  // a name: its first and last word on one line, in any order ("Tester, Jane"), or the whole name run together
  const names = [];
  const addName = (full, first, last) => {
    const w = normw(full).trim().split(' ').filter(Boolean), f = normw(first || w[0]).trim(), l = normw(last || (w.length > 1 ? w[w.length - 1] : '')).trim();
    if (f.length >= 2 && l.length >= 2) names.push({ f: ' ' + f + ' ', l: ' ' + l + ' ', whole: cmp(full) });
  };
  if (contact) addName(contact.name, contact.first_name, contact.last_name);
  if (ba.name) addName(ba.name);
  // a street: "77 Mission" as words, however the rest is spelled; a line1 with no house number as a whole
  const streets = [];
  for (const l1 of [ad.line1, ba.line1]) {
    const k = streetKey(l1);
    if (k) { const [n, w] = k.split(' '); streets.push(new RegExp(`(^|[^a-z0-9])${n}\\s+${w}([^a-z0-9]|$)`)); }
    else if (normw(l1).trim().length >= 6) streets.push(normw(l1));
  }
  let run = '';
  for (const line of text.split('\n')) {
    const lc = line.toLowerCase(), lw = normw(line), lcmp = cmp(line);
    if (email.length >= 6 && lcmp.includes(email)) return true;
    if (phone.length === 7) {
      if (digitsOf(line).includes(phone)) return true;
      if (/^[\s\d().+-]*$/.test(line)) { run += digitsOf(line); if (run.includes(phone)) return true; } else run = '';
    }
    for (const n of names) if ((lw.includes(n.f) && lw.includes(n.l)) || (n.whole.length >= 6 && lcmp.includes(n.whole))) return true;
    for (const st of streets) if (typeof st === 'string' ? lw.includes(st) : st.test(lc)) return true;
  }
  return false;
}
// The option of a month list that is month m, for selectOption, or null when none surely is. A list may count from 0 (value 0 or 00 is January),
// so what an option shows goes before its value: a number, or a month's name in English, French or the page's own language.
// opts: [{ value, label }], the ones that can be chosen
export function monthOption(opts, m, lang) {
  const words = (s) => s.normalize('NFD').replace(/\p{M}/gu, '').toLowerCase().match(/\p{L}{3,}/gu) || [], names = new Map();
  for (const l of ['en', 'en-GB', 'fr', lang]) for (const month of ['long', 'short']) try {
    const f = new Intl.DateTimeFormat(l || 'en', { month, timeZone: 'UTC' });
    for (let k = 1; k <= 12; k++) for (const w of words(f.format(Date.UTC(2027, k - 1, 15)))) names.set(w, (names.get(w) || new Set()).add(k));
  } catch {}
  const shows = (o) => {  // the months its words or its number may stand for; null: none that is known
    const nums = o.label.match(/\d+/g) || []; if (nums.length > 1 || nums[0]?.length > 2) return null;
    const named = words(o.label).flatMap((w) => [...(names.get(w) || [])]);
    return named.length ? named : nums.length ? [+nums[0]] : null;
  };
  const is = (o, n) => /^\d{1,2}$/.test(o.value.trim()) && +o.value === n, from0 = !opts.some((o) => is(o, 12));
  const said = opts.filter((o) => { const s = shows(o); return s?.length && s.every((k) => k === m); });
  const o = said.find((x) => is(x, m)) || said[0] || (from0 ? null : opts.find((x) => is(x, m) && !shows(x)));
  return o ? { value: o.value, label: o.label } : null;
}
// --dry: placeholders for the address tokens, never the person's; the card's own fields are never typed (a list for its expiry gets a
// made-up one, in the form a real run would choose it)
const SECRET = /^\$card\.(number|cvc|exp|exp_month|exp_year)$/;
const DRY = { exp_month: 12, exp_year: new Date().getFullYear() + 3, billing_address: { name: 'Dry Run', line1: '123 Test Street', line2: '', city: 'New York', state: 'NY', postal_code: '10001', country: 'US' } };
// A dry run types placeholders for who and where; from a --contact file it takes only the city, state, zip and country, so the
// checkout quotes the person's own shipping and tax without their name, street, email or phone ever going in.
const DRY_CONTACT = { email: 'dry-run@example.com', phone: '212 555 0100', name: 'Dry Run', first_name: 'Dry', last_name: 'Run',
  address: { line1: '123 Test Street', line2: '', city: 'New York', state: 'NY', postal_code: '10001', country: 'US' } };
const secrets = (card) => card ? [String(card.number).replace(/\D/g, ''), String(card.cvc || '')].filter((s) => s.length >= 3) : [];
let PRIV = [];  // regexes for the person's contact values, set by run: printed as [contact]
const esc = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
export function privRes(hide, phone) {
  const res = [...hide.words].sort((x, y) => y.length - x.length)
    .map((w) => new RegExp('(?<![a-z0-9\\u00c0-\\uffff])' + w.split(' ').map(esc).join('[^a-z0-9@\\u00c0-\\uffff]+') + '(?![a-z0-9\\u00c0-\\uffff])', 'gi'));
  const p = digitsOf(phone);
  for (const d of p.length >= 7 ? [p, p.slice(-7)] : []) res.push(new RegExp(d.split('').join('[\\s().+-]*'), 'g'));
  return res;
}
export function clean(s, card) {  // anything we print: no card-length digit run, no value of this card, no contact value
  s = String(s).replace(/\b(\d[ -]?){12,19}\b/g, '[digits]');
  for (const x of secrets(card)) s = s.split(x).join('[card]');
  for (const re of PRIV) s = s.replace(re, '[contact]');
  return s;
}
export const setPriv = (res) => { PRIV = res; };  // for the tests

// --- the OCR check ---
const luhn = (d) => { let s = 0; for (let i = 0; i < d.length; i++) { let n = +d[d.length - 1 - i]; if (i % 2) { n *= 2; if (n > 9) n -= 9; } s += n; } return s % 10 === 0; };
// A card-shaped run: 13-19 digits that pass Luhn once leading zeros are dropped. No card number starts with 0, and a masked field's
// row of discs OCRs as zeros ("dry-run@example.com" as 18 of them, then "6080" from the tick beside it): leading zeros never change
// Luhn, so without this every such row ahead of a few stray digits could pass and wipe a clean recording. The 13-19 bound is still
// taken on the whole run first, so this only ever flags less than before (a masked card field's zeros joined to the next line's
// digits made a run over 19 that the dropped zeros brought back into range).
// Discs don't always read as zeros first: in some fonts the row starts "02" or carries 8s and 6s ("0200000000060000060" from a
// masked email in 26px monospace), so a run more than half zeros is not taken for a card either. A random card number is that
// rich in zeros about 1 time in 350,000 at 16 digits (1 in 20,000 at 13), and this card's own digits are still caught whole by `mine` below.
// An empty card field's usual hint is "1234 1234 1234 1234", and OCR gets a digit or two of it wrong now and then ("1234 1234 1234
// 1238", read off a compressed frame, passes Luhn and would delete a clean recording), or adds or drops one ("1734 1234 12734 1234"):
// a run at most 3 wrong, added or dropped digits off that pattern is the hint, not a card.
// A compressed frame blown up 3x gets more of the grey hint wrong, in the same few ways each time ("[i234 1736 1734 1238",
// read off a degraded frame 2026-12-25): four such slips can start with a 2-6 and pass Luhn. Those slips count half.
// A random card number that starts with a 2-6 is taken for the hint 1 time in 300,000 at 13 digits, 1 in 2 million at 14, 1 in 14
// million at 15 and 1 in 100 million at 16 (counted exactly). The worst first six digits, 412341, lose 1 in 4,800 at 16.
// This card's own digits are still caught whole by `mine`.
const SLIP = { 1: '7', 2: '07', 3: '059', 4: '68' };
const isHint = (d) => {  // edit distance to the best-fitting stretch of 1234 repeated, a usual slip counted as half
  const h = '1234'.repeat(7), off = (x, y) => x === y ? 0 : SLIP[y].includes(x) ? 0.5 : 1; let row = Array(h.length + 1).fill(0);
  for (let i = 0; i < d.length; i++) { const next = [i + 1]; for (let j = 0; j < h.length; j++) next.push(Math.min(row[j] + off(d[i], h[j]), row[j + 1] + 1, next[j] + 1)); row = next; }
  return Math.min(...row) <= 3;
};
// A card's first digit is 2 to 6 (Visa 4, Mastercard 2 and 5, Amex, Diners and JCB 3, Discover, UnionPay and Maestro 5 and 6), as
// buy.py and order.py already hold. JLCPCB numbers a stencil SO<11 digits>-<8 digits>A, 19 digits led by a 1; one in ten passes Luhn
// and wiped a clean recording (2026-12-25). This card's own digits are still caught whole by `mine`, whatever they start with.
const cardLike = (d) => d.length >= 13 && d.length <= 19 && d.replace(/^0+/, '').length >= 13 && /^0*[2-6]/.test(d) && d.replace(/[^0]/g, '').length * 2 <= d.length && !isHint(d) && luhn(d);
// 'own': 12 digits in a row of this card. 'shape': a number that could be a card, this one misread or another. false: neither.
export function leaks(text, card) {
  const num = card ? String(card.number).replace(/\D/g, '') : '';
  const mine = (d) => num.length >= 13 && (d.includes(num.slice(0, 12)) || d.includes(num.slice(-12)));
  // A number wrapped over lines ("4242 4242" / "4242 4242"): lines of only digits are joined (blank lines don't break the run).
  // Any joined run holding 12 digits of this card counts; a Luhn-valid 13-19 digit run counts only if built from card-shaped groups
  // of 4-6 digits, so a phone number next to a zip code isn't taken for a card.
  let run = '', groups = '', shape = false;
  const broken = () => { const r = run, g = groups; run = groups = ''; if (cardLike(g)) shape = true; return mine(r); };
  for (const line of text.split('\n')) {
    for (const m of line.matchAll(/\d(?:[ -]?\d){12,18}/g)) { if (cardLike(m[0].replace(/\D/g, ''))) shape = true; }
    if (mine(line.replace(/\D/g, ''))) return 'own';
    if (!line.trim()) continue;
    if (/^[\d\s-]+$/.test(line)) {
      run += line.replace(/\D/g, '');
      if (line.trim().split(/[\s-]+/).every((x) => /^\d{4,6}$/.test(x))) groups += line.replace(/\D/g, '');
      else { if (cardLike(groups)) shape = true; groups = ''; }
      if (mine(run)) return 'own';
      continue;
    }
    if (broken()) return 'own';
  }
  return broken() ? 'own' : shape && 'shape';
}
function ocr(img) {  // { text }, or { why } it couldn't be read ({ missing } when tesseract isn't there at all)
  return new Promise((ok) => {
    // one thread each: several tesseracts with OpenMP threads of their own fight over the cores and run far slower
    const p = spawn('tesseract', [img, '-', '--psm', '11'], { stdio: ['ignore', 'pipe', 'pipe'], env: { ...process.env, OMP_THREAD_LIMIT: '1' } }); let out = '', err = '';
    p.stdout.on('data', (d) => { out += d; }); p.stderr.on('data', (d) => { err = (err + d).slice(-2000); });
    p.on('close', (c, sig) => ok(c === 0 ? { text: out } : { why: (sig ? 'killed by ' + sig : 'exit ' + c) + (err.trim() ? ': ' + err.trim().split('\n').pop().slice(0, 160) : '') }));
    p.on('error', (e) => ok({ why: e.code || e.message, missing: e.code === 'ENOENT' }));
  });
}
// Many pictures in one tesseract start, which costs far less than a start each: { texts }, one per picture in order, or null when the
// start failed or didn't give one page per picture. The caller then reads them one by one, so a picture is never passed over.
async function ocrList(imgs, list) {
  writeFileSync(list, imgs.join('\n') + '\n');
  const r = await ocr(list); if (r.text == null) return null;
  const n = imgs.length, t = r.text.split('\f'); if (t.length === n + 1 && !t[n].trim()) t.pop();  // tesseract 5 puts a form feed between pages, 4 after each
  return t.length === n && t[n - 1].trim() ? t : null;  // an empty last page looks the same as a page too few, so that start isn't trusted
}
// Each frame is read twice: as it is, and scaled 3x with everything darker than near-white turned black, which reads the small and
// faint grey text (an 11px #aaa "Paid with 4242 ...") that tesseract misses on the plain frame.
// A full-page screenshot is read in strips: tesseract refuses an image over 32767 px on a side, so a page taller than 10922 px failed
// every time once scaled 3x (a long product page is), and one reader on a tall page needs several hundred MB. The strips overlap by
// more than a wrapped card number's height, so a number on a cut is whole in one of them.
const STRIP = 1000, OVERLAP = 240;
export function strips(h) { const y = [0]; while (y[y.length - 1] + STRIP < h) y.push(y[y.length - 1] + STRIP - OVERLAP); return y; }
const pngHeight = (f) => readFileSync(f).readUInt32BE(20);  // the header's own height
const SHARP = "scale=iw*3:ih*3:flags=lanczos,format=gray,lutyuv=y='if(lt(val,235),0,255)',format=monob";  // only black and white by then, so one bit a pixel holds all of it and reads in about half the time
const AT_ONCE = 12;  // most pictures per tesseract start; a short recording is shared out evenly over the readers
export const scanDirs = new Set();  // removed on exit, so a killed scan leaves no frames behind
// A frame that can't be read is read once more, alone, after the others are done (on a loaded machine one of the parallel readers can
// fail); one that fails twice throws: the caller deletes what it can't vouch for.
async function scan(files, card, contact = null) {
  const work = mkdtempSync(join(process.env.TMPDIR || tmpdir(), 'h2buyscan-')); scanDirs.add(work); const imgs = [];
  try {
    for (const [n, f] of files.entries()) {
      const dir = join(work, String(n)); mkdirSync(dir);
      const video = ['.webm', '.mp4', '.mkv', '.mov'].includes(extname(f).toLowerCase());
      const ff = (vf, pat, src) => execFileSync('ffmpeg', ['-v', 'error', '-i', src, '-vf', vf, '-frames:v', '1', join(dir, pat)], { stdio: ['ignore', 'ignore', 'pipe'] });
      // mpdecimate keeps every frame that differs visibly from the last kept one (small changes count: hi=256 per 8x8 block)
      if (video) execFileSync('ffmpeg', ['-v', 'error', '-i', f, '-filter_complex', `[0:v]mpdecimate=hi=64*4:lo=64*2:frac=0,split[p][q];[p]format=rgb24[a];[q]${SHARP}[b]`,
        '-map', '[a]', '-fps_mode', 'vfr', join(dir, 'a%05d.png'), '-map', '[b]', '-fps_mode', 'vfr', join(dir, 'b%05d.png')], { stdio: ['ignore', 'ignore', 'pipe'] });
      else {
        const whole = join(work, n + '-whole.png');  // drawn once first, so a photo turned by its own tag is cut the way it's read
        execFileSync('ffmpeg', ['-v', 'error', '-i', f, '-vf', 'format=rgb24', '-frames:v', '1', whole], { stdio: ['ignore', 'ignore', 'pipe'] });
        for (const [k, y] of strips(pngHeight(whole)).entries()) {
          const cut = `crop=iw:min(ih-${y}\\,${STRIP}):0:${y}`; ff(cut, `a${k}.png`, whole); ff(cut + ',' + SHARP, `b${k}.png`, whole);
        }
      }
      for (const x of readdirSync(dir).sort()) imgs.push({ img: join(dir, x), from: f });
      if (!imgs.some((x) => x.from === f)) throw new Error('no frames in ' + basename(f));
    }
    const hits = new Set(), own = new Set(), personal = new Set(), again = []; let i = 0;
    const judge = (it, text) => { const l = leaks(text, card); if (l) hits.add(it.from); if (l === 'own') own.add(it.from); if (contactLeaks(text, contact, card)) personal.add(it.from); };
    const read = async (it) => { const r = await ocr(it.img); if (r.text == null) return r; judge(it, r.text); return null; };
    const readers = Math.max(2, Math.min(8, availableParallelism() >> 1)), each = Math.min(AT_ONCE, Math.ceil(imgs.length / readers));
    await Promise.all(Array.from({ length: readers }, async () => {
      while (i < imgs.length) {
        const at = i, some = imgs.slice(at, i += each), texts = some.length > 1 ? await ocrList(some.map((x) => x.img), join(work, `list${at}.txt`)) : null;
        if (texts) { some.forEach((it, k) => judge(it, texts[k])); continue; }
        for (const it of some) { const bad = await read(it); if (bad) again.push({ it, bad }); }
      }
    }));
    if (again.some((x) => x.bad.missing)) throw new Error("tesseract isn't installed, so no frame could be read");
    for (const { it, bad } of again) { const b = await read(it); if (b) throw new Error('tesseract could not read a frame of ' + basename(it.from) + ' twice (' + bad.why + '; then ' + b.why + ')'); }
    const reread = again.length ? { frames_reread: again.length, reread_why: again[0].bad.why } : {};
    return { frames: imgs.length / 2, hits: [...hits], own: [...own], contact: [...personal], reread };
  } finally { rmSync(work, { recursive: true, force: true }); scanDirs.delete(work); }
}
process.on('exit', () => { for (const d of scanDirs) try { rmSync(d, { recursive: true, force: true }); } catch {} });

// --- run ---
function arg(a, k) { const i = a.indexOf(k); return i >= 0 ? a[i + 1] : undefined; }
export function hostOK(url, allow) {
  let u; try { u = new URL(url); } catch { return false; }
  const h = u.hostname.toLowerCase(), base = allow.toLowerCase().replace(/^www\./, '');
  return u.protocol === 'https:' && (h === base || h.endsWith('.' + base));
}
export const cents = (s) => { const m = /^\$?(\d+)(?:\.(\d{1,2}))?$/.exec(String(s).trim().replace(/,/g, '')); return m ? +m[1] * 100 + +(m[2] || '0').padEnd(2, '0') : NaN; };

// A frame the person can see: every iframe element on its way up is visible and bigger than a dot. Hidden frames (an invisible
// captcha whose body is minified script, a tracking pixel) hold numbers next to words like "total" that aren't on screen.
async function shown(f, w = 20, h = 10) {
  for (let x = f; x.parentFrame(); x = x.parentFrame()) {
    try {
      const el = await x.frameElement(), box = await el.boundingBox();
      if (!box || box.width < w || box.height < h || !(await el.isVisible())) return false;
    } catch { return false; }
  }
  return true;
}
async function pageText(page) {  // every shown frame's text, so a total drawn in a payment iframe counts too
  const parts = [];
  for (const f of page.frames()) { try { if (await shown(f)) parts.push(await f.evaluate(() => document.body ? document.body.innerText : '')); } catch {} }
  return parts.join('\n');
}
// The figures drawn struck through in every shown frame (<s>, <del>, <strike>, or text-decoration line-through): a was-price beside the
// charged one, as cents. Read only, nothing on the page changes.
async function struckFigures(page) {
  const out = new Set();
  for (const f of page.frames()) {
    try {
      if (!(await shown(f))) continue;
      const ts = await f.evaluate(() => [...document.querySelectorAll('body *')].filter((e) => /^(S|DEL|STRIKE)$/.test(e.tagName)
        || getComputedStyle(e).textDecorationLine.includes('line-through')).map((e) => e.innerText || '').filter((t) => t.length < 40));
      for (const t of ts) for (const m of money(t)) out.add(m.cents);
    } catch {}
  }
  return out;
}
export function shows(text, total) {  // "37.63", "$37.63", "37,63" ... the amount as a number on the page, not a part of a longer one
  const [d, c] = (cents(total) / 100).toFixed(2).split('.');
  const dd = Number(d).toLocaleString('en-US');
  return new RegExp(`(^|[^\\d.,])(${d}|${dd.replace(/,/g, '[,.\\s]?')})[.,]${c}(?!\\d)`).test(text);
}

// --- what the page says the order costs ---
// Money on the page: an amount with cents ("37.63", "1,037.63", "37,63") or with a currency mark ("$45", "45 EUR").
const CODES = 'USD|EUR|GBP|CAD|AUD|NZD|JPY|CNY|INR|CHF|SEK|NOK|DKK|PLN|MXN|BRL|SGD|HKD|KRW|ZAR';
export const MONEY = new RegExp(`(?<![\\w.,])(?:(US\\$|[A-Z]{1,2}\\$|\\$|€|£|¥|₹|₩|\\b(?:${CODES}))\\s?)?(\\d{1,3}(?:[,.\\u00a0\\u202f]\\d{3})+(?:[.,]\\d{2})?|\\d+(?:[.,]\\d{2})?)(?![\\d.,]?\\d)(?:\\s?(€|£|\\b(?:${CODES})\\b|kr|zł))?`, 'g');
const MARK = { '$': ['usd', 'cad', 'aud', 'nzd', 'sgd', 'hkd', 'mxn'], 'us$': ['usd'], 'c$': ['cad'], 'ca$': ['cad'], 'a$': ['aud'], 'au$': ['aud'],
  'nz$': ['nzd'], 's$': ['sgd'], 'hk$': ['hkd'], 'mx$': ['mxn'], 'r$': ['brl'], '€': ['eur'], '£': ['gbp'], '¥': ['jpy', 'cny'], '₹': ['inr'],
  '₩': ['krw'], 'kr': ['sek', 'nok', 'dkk'], 'zł': ['pln'] };
export function money(text) {
  const out = [];
  for (const m of text.matchAll(MONEY)) {
    const mark = (m[1] || m[3] || '').toLowerCase(), n = m[2], dec = /[.,]\d{2}$/.test(n) && !/^\d{1,3}([,.]\d{3})+$/.test(n);
    if (!mark && !dec) continue;
    const whole = (dec ? n.slice(0, -3) : n).replace(/\D/g, ''), c = +(whole || '0') * 100 + (dec ? +n.slice(-2) : 0);
    out.push({ cents: c, cur: mark ? (MARK[mark] || [mark]) : null, at: m.index, end: m.index + m[0].length });
  }
  return out;
}
const TOTAL = /\b(total|amount due|balance due|due today|due now|you pay|to pay|pay|payable|to be paid|payment amount|final amount|amount paid|order amount|charged?)\b/i, NOTSUB = /sub-?\s?total/i;
// a label that is only a saving or one part ("Total savings", "Discount total:", "Total tax", JLC's "Merchandise Total" and "Shipping Charge"); "Total after coupon" or "Discounted total"
// are the order's total and still count
const PART = /^[^\p{L}]*(?:total\s+)?(?:savings?|you save|discounts?|coupons?|tax(?:es)?|vat|gst|(?:shipping|freight)(?:\s+(?:charges?|fees?|costs?))?|dut(?:y|ies)|weight|merchandise)(?:\s+total)?[^\p{L}]*$/iu;
const CODE_WORD = new RegExp(`\\b(?:${CODES}|US|CA|AU|NZ|HK|SG|C|A)\\b`, 'gi');  // "USD $35.10" on the line after "Order Total:" is still its amount
const isTotal = (label) => TOTAL.test(label) && !NOTSUB.test(label) && !PART.test(label);
// A was/now pair: a struck-through figure with the charged one right after it, no words between (JLC's "Shipping Estimate $9.35 $1.50",
// the $9.35 drawn with a line through it). struck is the set of cents drawn struck through on the page (struckFigures); the figure
// read for a label is the first one after it that isn't struck, so the old price never stands for the charged one.
function unstruck(line, ms, k, struck) {
  while (struck && struck.has(ms[k].cents) && k + 1 < ms.length && !/\p{L}/u.test(line.slice(ms[k].end, ms[k + 1].at).replace(CODE_WORD, ''))) k++;
  return k;
}
// The amounts the page labels as a total (not a subtotal): an amount whose own label (the text before it on its line, after any
// earlier amount) says total, amount due, pay ...; a label line with no amount takes the first amount on the next line if that
// amount has no label of its own ("Pay with a new card" then "Account balance: $0.00" is not a total).
export function totals(text, struck = null) {
  const found = []; let carry = false;
  for (const line of text.split('\n')) {
    if (!line.trim()) continue;
    const ms = money(line); let from = 0;
    if (carry && ms.length && !/\p{L}/u.test(line.slice(0, ms[0].at).replace(CODE_WORD, ''))) { const k = unstruck(line, ms, 0, struck); found.push(ms[k]); from = ms[k].end; ms.splice(0, k + 1); }
    carry = false;
    for (let k = 0; k < ms.length; k++) { const label = line.slice(from, ms[k].at); if (isTotal(label)) { k = unstruck(line, ms, k, struck); found.push(ms[k]); } from = ms[k].end; }
    const tail = line.slice(from); carry = isTotal(tail) && !money(tail).length;
  }
  return found;
}
// The shipping line beside the total ("Shipping: $8.50", "Shipping\tStandard (tracking): C$12.61", "Estimated delivery" then "$4.00"
// on the next line; "Shipping  Free" is 0.00); a free-shipping banner ("Free shipping on orders over $50") is not a figure.
// Distinct figures only, so the same line drawn twice counts once.
const SHIP = /^[^\p{L}]*(?:[\p{L}-]+\s+){0,2}?(?:shipping|delivery|postage|freight)\b/iu, NOTSHIP = /\b(?:over|orders?|spend|away|qualif\w*|threshold|above|min(?:imum)?|free\s+(?:shipping|delivery)\s+(?:on|for|when))\b/i;
const isShip = (label) => SHIP.test(label) && !NOTSHIP.test(label);
export function shippings(text, struck = null) {
  const found = new Set(); let carry = false;
  for (const line of text.split('\n')) {
    if (!line.trim()) continue;
    const ms = money(line); let from = 0;
    if (carry && ms.length && !/\p{L}/u.test(line.slice(0, ms[0].at).replace(CODE_WORD, ''))) { const k = unstruck(line, ms, 0, struck); found.add(ms[k].cents); from = ms[k].end; ms.splice(0, k + 1); }
    else if (carry && !ms.length && /^\s*free\s*$/i.test(line)) found.add(0);
    carry = false;
    for (let k = 0; k < ms.length; k++) { const label = line.slice(from, ms[k].at); if (isShip(label)) { k = unstruck(line, ms, k, struck); found.add(ms[k].cents); } from = ms[k].end; }
    const tail = line.slice(from);
    if (isShip(tail) && !money(tail).length) { if (/\bfree\s*$/i.test(tail) && !/^[^\p{L}]*free\b/iu.test(tail)) found.add(0); else carry = true; }
  }
  return [...found].map((c) => (c / 100).toFixed(2));
}
// Stock words on a cart or checkout page (Universal-Solder's "1 item on backorder", "Out of stock", "Sold out", "Pre-order", "Only 2
// left", WooCommerce's "not enough ... in stock"): the phrase as shown, with its count, lower case and distinct, so a re-quote can say
// whether stock moved; a page with none of them reads as in stock. The words only, never the line they sit on.
const STOCK = /\b(?:\d+\s+(?:items?|units?|pcs)\s+(?:(?:is|are)\s+)?)?(?:(?:available\s+)?on\s+back-?\s?order|back-?\s?order(?:ed|s)?|out\s+of\s+stock|sold\s+out|pre-?\s?orders?|only\s+\d+\s+(?:left|remaining)(?:\s+in\s+stock)?|not\s+(?:have\s+)?enough\b[^\n]{0,80}?\bin\s+stock)\b/gi;
export function stockWords(text) {
  const found = new Set();
  for (const m of text.matchAll(STOCK)) found.add(m[0].toLowerCase().replace(/\s+/g, ' ').trim().slice(0, 60));
  return [...found];
}
// a cart or checkout page by its host and path (/cart/, /shopping_cart, /checkout, /checkouts/..., /basket, /bag)
// A steps file may name "stock_in": the selector (or a list) of the order's own item blocks on a shared cart page (JLC's cart lists every
// file the account has; a part short on another file is no word about this order). When one matches, the stock words are read from
// those blocks only; when none does (a checkout page that lists only the ticked items) the whole page is read, as with no key.
export function scopedStock(page, blocks) { return stockWords(blocks && blocks.length ? blocks.join('\n') : page); }
export async function stockRead(blocks, text) {
  const first = await blocks(), page = await text();
  return scopedStock(page, first.length || !stockWords(page).length ? first : await blocks());
}
export function stockSels(x) {
  if (x == null) return [];
  const l = [].concat(x);
  return l.length && l.every((v) => typeof v === 'string' && v.trim() && v.length <= 300 && !/[\r\n]/.test(v)) ? l : null;
}
export const cartPage = (u) => { try { const x = new URL(u); return /cart|basket|\bbag\b|checkout/i.test(x.hostname + x.pathname); } catch { return false; } };
// The named lines a shop's shipping is the sum of (Adafruit's "DHL Express Worldwide Customs Prepaid $34.19" and "Prepaid Duties
// and Taxes: $2.49"), for a page that labels its carrier by name, not "Shipping": for each label, the first amount after it on a line
// that names it, or with none there, the first amount on the next two lines when no words come before it ("Prepaid Duties and Taxes:",
// a help icon, then "$2.49"). The same label in a "Shipping Method" box with no amount beside it reads nothing. Distinct figures per label.
export function namedLines(text, labels) {
  const lines = text.split('\n').filter((l) => l.trim()), out = {};
  for (const label of labels) {
    const found = new Set(), low = label.toLowerCase();
    lines.forEach((line, i) => {
      const at = line.toLowerCase().indexOf(low); if (at < 0) return;
      const ms = money(line.slice(at + low.length)); if (ms.length) { found.add(ms[0].cents); return; }
      for (const next of lines.slice(i + 1, i + 3)) {
        const nm = money(next);
        if (nm.length && !/\p{L}/u.test(next.slice(0, nm[0].at).replace(CODE_WORD, ''))) { found.add(nm[0].cents); return; }
        if (/\p{L}/u.test(next.replace(CODE_WORD, ''))) return;
      }
    });
    out[label] = [...found].map((c) => (c / 100).toFixed(2));
  }
  return out;
}
// The checkout's verdict, before the order button and after every step once the card is in: refuse a price in another currency, a
// labelled total above the approved amount, and (at the button) a page whose labelled totals don't include the stated one.
export function judge(text, { max, total = null, currency = 'usd' }) {
  const all = money(text), foreign = all.find((m) => m.cur && !m.cur.includes(currency));
  if (foreign) return `the page shows a price in another currency (${text.slice(foreign.at, foreign.end).trim()}), not ${currency.toUpperCase()}`;
  const t = totals(text), over = t.find((m) => m.cents > max);
  if (over) return `the page shows a total of ${(over.cents / 100).toFixed(2)}, more than the approved ${(max / 100).toFixed(2)}`;
  if (total == null) return null;
  // every labelled total must be the approved one: a lower "Total payable" beside it (a coupon that applied itself) is a different order
  if (t.length) return t.every((m) => m.cents === total) ? null : `the page's total is ${t.map((m) => (m.cents / 100).toFixed(2)).join(' / ')}, not ${(total / 100).toFixed(2)}`;
  // no labelled total on the page: the stated total must show, and no amount on the page may be above the approved one
  if (!shows(text, (total / 100).toFixed(2))) return `the page doesn't show the total ${(total / 100).toFixed(2)}`;
  const big = all.find((m) => m.cents > max);
  return big ? `the page shows ${(big.cents / 100).toFixed(2)}, more than the approved ${(max / 100).toFixed(2)}` : null;
}

// Put in the page of an order button just before it is pressed: a press only gets through while every amount the page shows is the one
// it showed when the total was read, under 3 s ago. A shop can switch its button off after that reading, work out another total, and
// switch the button on again; a click waits for the button, not for the total. It sees the frames of the button's own site; what
// another site's frame shows was read under 3 s ago. It decides on the pointer's way down, and the rest of that press goes the same way.
// Amounts that change after the way down hold back whatever is left of the press, the button's way up too (late): the page has seen part
// of a press by then, and a page may order on any part of it.
// Before the order button (not exact) that takes a new amount of money above max, in cents: a click may only be opening a menu with prices in it
// FIRST puts its listeners in every document before the page's own scripts run, so no listener of the page sees a press before it does.
// A page that writes itself anew (document.open) drops them: they are then put back when the button is armed, and a listener the page set
// in between may have seen a press that is held back (first: false). Every touch the page may have seen is told to the run (say)
// With key the press is a key: Enter in a field sends its form, Enter or Space presses a button. It is decided on the key's way down, and
// what follows (the keypress, the click or the submit, and the key's way up) is held back when the amounts changed since (late)
// What a click or a key does to a field comes after it, as an input and a change: a box ticked, an arrow in a list, a click on a slider, a typed
// line break. Those are held back the same way, and so is the form a click sends. A choice from a list (how: 'choose') is made by the run's own
// script, so its input and change, and a form the page sends on them, are all the page gets, and it is decided on the input
// exact (the order button): any other amount on the page holds the rest back, and so does another cart (CART). Not for the form its click
// sends: a page may draw that button anew by then ("Pay $50.61" becomes "Please wait"), so there it takes a new amount above max too
// With leave nothing is pressed: a field is left. What the page gets for that (a change, a blur, a focusout), and a click or a form its own
// script sends on it, is held back from the moment a new amount above max shows. That goes for a field left by a press too, and for such a click
// A change inside a shadow root never gets to the window, so every root on a touch's way is listened to as well, from that touch on
const FIRST = (e, key) => {
  if (window[key]) return;
  const g = e ? { first: false } : {}, say = console.debug.bind(console), see = (ev) => g.see && g.see(ev); Object.defineProperty(window, key, { value: g });
  g.say = () => say(key); g.put = (to = window) => { for (const t of ['pointerdown', 'mousedown', 'pointerup', 'mouseup', 'click', 'input', 'change', 'keydown', 'keypress', 'keyup', 'submit', 'blur', 'focusout']) to.addEventListener(t, see, true); };  // one that is still there keeps its place
  g.put(); window.addEventListener(key, () => { g.there = true; });
};
const GATE = (e, [key, money, max, how, exact]) => {
  const keyed = how === 'key', choose = how === 'choose', leaving = how === 'leave', list = () => g.btn.matches('select') ? g.btn : g.btn.closest('label')?.control || g.btn;  // the list that selectOption takes
  const figures = () => {
    const out = [], go = (w) => { try { out.push(...((w.document.body && w.document.body.innerText) || '').match(new RegExp(money, 'g')) || []); } catch {} for (let i = 0; i < w.length; i++) go(w[i]); };
    go(window.top); return out.join('|');
  };
  // each amount with the words of its line, or of the line before too when it has none of its own: another option at $160.61 that goes away
  // just as the total rises to $160.61 is not the same line. The amounts are found in the whole text, as figures does: $ and 160 can be two lines
  const lines = () => {
    const out = [], go = (w) => {
      try {
        const text = (w.document.body && w.document.body.innerText) || '', ms = [...text.matchAll(new RegExp(money, 'g'))].map((m) => [m[0], m.index + m[0].search(/\d/)]);
        let last = '', from = 0;
        for (const l of text.split('\n')) {
          const words = l.replace(/[^\p{L}]+/gu, ' ').trim().toLowerCase(), said = /\p{L}{4}/u.test(words) ? words : last + ' ' + words, end = from + l.length;
          for (; ms.length && ms[0][1] <= end; ms.shift()) out.push([ms[0][0], said]);
          if (words) last = words; from = end + 1;
        }
      } catch {}
      for (let i = 0; i < w.length; i++) go(w[i]);
    };
    go(window.top); return out;
  };
  const over = (now, was, max) => now.some(([x, said]) => {  // new: shown more times than before beside the same words
    const i = was.findIndex((o) => o[0] === x && o[1] === said); if (i >= 0) { was.splice(i, 1); return false; }
    if (!/[^\d.,\s]|[.,]\d{2}$/.test(x)) return false;
    const n = x.replace(/[^\d.,]/g, ''), d = /[.,]\d{2}$/.test(n); return +n.replace(/\D/g, '') * (d ? 1 : 100) > max;
  });
  const g = window[key]; if (exact) g.mine = e;
  const carts = () => { const out = [], go = (w) => { try { const h = w[key]; if (h && h.cart) out.push([h, h.cart()]); } catch {} for (let i = 0; i < w.length; i++) go(w[i]); }; if (exact) go(window.top); return out; };
  const other = () => g.carts.some(([h, was]) => { try { return h.other(was, h.cart()); } catch { return true; } });
  if (g.first !== false) { g.there = false; window.dispatchEvent(new Event(key)); g.first = g.there; }  // dropped once, never first again
  g.see = (ev) => {
    if (!g.on) return;
    for (const r of ev.composedPath()) if (r.nodeType === 11) g.put(r);
    const left = ev.type === 'blur' || ev.type === 'focusout', own = !ev.isTrusted && (ev.type === 'click' || ev.type === 'submit');  // own: the page's script clicks
    if (!(ev.isTrusted || choose || own)) return;
    // once the click (or the key, or the choice) has got through, a field that is left later is no part of it: a page takes away the button
    // that was pressed, and the browser says it was left. Only what the page does in that same moment still is
    if (left && g.through && performance.now() - g.through > 50) return;
    const told = ev.type === 'input' || ev.type === 'change', at = ev.composedPath()[0];
    if (choose && !left && !own && (told ? at !== list() : ev.type !== 'submit')) return;
    const down = !leaving && !own && ev.currentTarget === window && ev.type === (choose ? 'input' : keyed ? 'keydown' : 'pointerdown');
    // a button the page drew again in the last moment: the press would land on the new one, so the page gets none of it and the run finds that
    // one first (missed). And a button that got the press gets no second one: the browser's driver presses again when something came over it
    if (down) g.missed = !g.btn.isConnected;
    if (down) g.again = !keyed && !choose && g.hit; if (down && ev.composedPath().includes(g.btn)) g.hit = true;
    if (down) g.held = (keyed && g.held) || g.missed || g.again || figures() !== g.was || performance.now() - g.at > 3000 || other();  // (Control, then Enter: held from the first one on)
    if (down && !(g.held && g.first)) { g.seen = true; g.say(); }
    if (!down && !g.held && !g.late) g.late = exact && !left && !own && ev.type !== 'submit' ? figures() !== g.was || other() : figures() !== g.was && over(lines(), [...g.lines], max);
    if (left && g.through && g.late) g.gone = true;  // the click was through by then: it may have ordered
    if (g.held || g.late) { ev.preventDefault(); ev.stopImmediatePropagation(); }
    else if (ev.isTrusted && ev.type === (keyed ? 'keyup' : 'click') || choose && ev.type === 'change') g.through = performance.now();
  };
  g.put();
  Object.assign(g, { on: true, btn: e, through: 0, held: false, missed: false, hit: false, again: false, gone: false, late: false, seen: false, at: performance.now(), was: figures(), lines: lines(), carts: carts() });
  return g.first;
};

// What the order button's page lists as ordered: put in every shown frame when the total is read, compared again up to the press. An item or a
// count that changes at the same total is another cart. cart() gives the page's lines, each marked when it belongs to the cart (q): one with an
// amount, a count or a price of "Free", the lines before an amount back to the one before it (20 at most: the item's name, its size), and the two before a count;
// the count fields come after them. Left out: the order button's own words, clocks, stock counts, an offer of interest-free payments.
// other() says whether those lines are still there, in that order and as often, with no line more that has an amount, a count or "Free"
export const CART = ([key, money]) => {
  const g = window[key], body = document.body; if (!g || !body) return null;
  const flat = (x) => String(x || '').normalize('NFKC').replace(/\s+/g, ' ').trim();
  const paid = (l) => (l.match(new RegExp(money, 'g')) || []).some((x) => /[^\d.,\s]|[.,]\d{2}$/.test(x.trim()));
  const COUNT = /\b(?:qty|quantity|quantité|anzahl|menge|cantidad)\b|(?:^|\s)\d{1,5}\s?[x×](?:\s|$)|(?:^|\s)[x×]\s?\d{1,5}(?:\s|$)|\b\d+\s+(?:items?|pcs|pieces?|units?)\b/i;
  const CLOCK = /\b(?:ends?|expires?|left(?![ -]?hand)|remaining|within|reserved|(?<!hand[ -]?)held|hurry)\b/i, UNIT = /^(?:days?|hours?|hrs?|min(?:ute)?s?|sec(?:ond)?s?)$/i;
  const unit = (x) => UNIT.test(x || ''), timed = (x) => CLOCK.test((x || '').replace(/\b\d+ left\b/gi, ''));  // ("3 left" tells of stock)
  const calm = (l, i, all) => {
    if (/^\d{1,3}$/.test(l)) {  // countdown boxes, "04 Min 59 Sec" or "Min 04 Sec 59": the count that comes right after the first kind is none of them
      let s = i; while (s > 0 && (unit(all[s]) ? /^\d{1,3}$/.test(all[s - 1]) : unit(all[s - 1]))) s--;
      if (unit(all[s]) ? unit(all[i - 1]) : unit(all[i + 1])) return '~';
    }
    if (timed(l) || !/\p{L}/u.test(l) && (timed(all[i - 1]) || timed(all[i + 1]))) l = l.replace(/\b\d{1,3}(?::\d\d){1,2}\b/g, '~');
    if (CLOCK.test(l)) l = l.replace(/\b(?:\d+\s?[dhms]\s+)+\d+\s?[hms]\b|\b\d+\s?(?:days?|hours?|hrs?|min(?:ute)?s?|sec(?:ond)?s?)\b/gi, '~');  // (10 m alone is a length)
    return l.replace(/\b\d+\+?(?= (?:left(?![ -]?hand)|in stock|available|sold|people|others|shoppers|customers|viewers|watching)\b)/gi, '~');
  };
  g.cart = () => {
    const OFFER = /(?:\bor\s+)?\d+\s+interest-free\s+(?:payments?|instal+ments?)\s+of\s+\S*\d/gi;  // nothing else of its line
    let all = (document.body ? document.body.innerText : '').split('\n').map((l) => flat(flat(l).replace(OFFER, ''))).filter(Boolean);
    for (const w of ((g.mine && g.mine.innerText) || '').split('\n').map(flat).filter(Boolean)) {
      const i = [all.indexOf(w), all.findIndex((l) => l.endsWith(w)), all.findIndex((l) => l.includes(w))].find((x) => x >= 0);
      if (i != null) all[i] = flat(all[i].replace(w, () => ''));
    }
    all = all.filter(Boolean);
    const out = all.map((l, i) => { const p = paid(l); return { l: calm(l, i, all), p, m: p || COUNT.test(l) || /(?:^|\s)free(?: trial)?$/i.test(l), q: false }; });
    out.forEach((x, i) => { if (x.m) for (let j = i, n = x.p ? 20 : 2; j >= 0 && j >= i - n && (j === i || !out[j].p); j--) out[j].q = true; });
    for (const e of document.querySelectorAll('input, select')) {
      const says = [e.name, e.id, e.getAttribute('class'), e.getAttribute('aria-label'), e.getAttribute('autocomplete'), ...[...(e.labels || [])].map((x) => x.innerText)].join(' ');
      if (!(/qty|quantit|anzahl|menge|cantidad/i.test(says) || e.type === 'number' && !/card|cc-|cvc|cvv|expir/i.test(says)) || /^(?:hidden|checkbox|radio|button|submit)$/.test(e.type) || !e.getClientRects().length) continue;
      out.push({ l: 'count ' + flat(e.value), m: true, q: true });
    }
    return out;
  };
  g.other = (was, now) => {
    const many = (list) => { const n = new Map(); for (const x of list) n.set(x.l, (n.get(x.l) || 0) + 1); return n; }, a = many(was), b = many(now), kept = was.filter((x) => x.q);
    let i = 0; for (const x of now) if (i < kept.length && x.l === kept[i].l) i++;
    return i < kept.length || kept.some((x) => (b.get(x.l) || 0) < a.get(x.l)) || now.some((x) => x.m && b.get(x.l) > (a.get(x.l) || 0));
  };
  return g.cart();
};

class Stop extends Error { constructor(why, code = 4) { super(why); this.code = code; } }
const unpressed = (why) => Object.assign(new Stop(why + '. Nothing was pressed'), { unpressed: true });
// The coupon the person approved with this buy, from its lines in the ledger: {coupon} or {} when it has none, {no} when it can't be trusted.
export function couponOf(file, id, maxC) {
  let text; try { text = readFileSync(file, 'utf8'); } catch (e) { return e.code === 'ENOENT' ? {} : { no: `the buy ledger can't be read (${e.code || 'error'})` }; }
  const b = {};
  for (const l of text.split('\n')) { let e; try { e = JSON.parse(l); } catch { continue; } if (e && typeof e === 'object' && e.id === id) Object.assign(b, e); }
  if (b.coupon == null) return {};
  const { name, amount } = b.coupon;
  if (typeof name !== 'string' || !name.trim() || !Number.isSafeInteger(amount) || amount <= 0) return { no: 'the coupon in the buy ledger has no name or amount' };
  if (b.amount !== maxC) return { no: `the buy ledger says ${(b.amount / 100).toFixed(2)} was approved, not the --max-total` };
  return { coupon: { name: name.trim(), amount } };
}
// Why the page doesn't show that coupon, or null: its name as a whole word (case and spaces aside) and its amount.
export function couponNo(text, { name, amount }) {
  const flat = (x) => x.normalize('NFKC').replace(/\s+/g, ' ').trim().toLowerCase(), n = flat(name).replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  if (!new RegExp(`(?<![\\p{L}\\p{N}])${n}(?![\\p{L}\\p{N}])`, 'u').test(flat(text))) return `the page doesn't name the approved coupon (${name})`;
  return shows(text, (amount / 100).toFixed(2)) ? null : `the page doesn't show the approved coupon's ${(amount / 100).toFixed(2)}`;
}
// Run 1 of a buy with a coupon: {at} the one press on the order button, or {no} why these steps aren't that run.
export function couponPress(steps) {
  const acts = (s) => ['goto', 'read', ...ACTIVE].some((k) => k in s), at = steps.findLastIndex(acts), s = steps[at];
  if (!s || !('click' in s) || s.optional || s.in != null) return { no: 'the last thing it does must be one click on the order button, not optional and not in a frame' };
  let w = at - 1; while (w >= 0 && !acts(steps[w]) && !('wallet' in steps[w])) w--;
  return w >= 0 && steps[w].wallet === 'no-card' ? { at } : { no: `a wallet "no-card" step must come right before that click (step ${at + 1})` };
}
const ACTIVE = ['click', 'fill', 'type', 'select', 'check', 'uncheck', 'press', 'place'];
// a step that can submit the order: a click, a key, a choice; or text with a newline in it, which presses Enter
const presses = (kind, s) => ['click', 'select', 'check', 'uncheck', 'press', 'place'].includes(kind) || (['fill', 'type'].includes(kind) && /[\r\n]/.test(String(s.value)));
// What an element says it does: its text, labels and names, and for a checkbox its row's text (a "Save this card" box is often an
// unlabelled input next to a span). Read in the page, matched here.
const SAYS = (e, ticked = false) => {
  // a box's row: the nearest parent with real words (not only a "?" icon); a long row counts by its start (a whole form's text would
  // match any box). A ticked thing savedBoxes found (a toggle drawn with classes too) is read like a box.
  const t = (x) => String(x || '').slice(0, 300), box = ticked || e.matches('input[type=checkbox], input[type=radio], [role=checkbox], [role=switch]');
  let row = ''; for (let p = e.parentElement, i = 0; box && p && i < 4 && !/[a-z]{3}/i.test(row); p = p.parentElement, i++) row = p.innerText || '';
  const by = (e.getAttribute('aria-labelledby') || '').split(/\s+/).filter(Boolean).map((id) => document.getElementById(id)?.innerText);
  return [e.innerText, e.getAttribute('aria-label'), e.getAttribute('title'), e.getAttribute('name'), e.id, e.className?.baseVal ?? e.className, e.value, ...by,
    ...(e.labels ? [...e.labels].map((l) => l.innerText) : []), e.closest('label')?.innerText, row.length <= 200 ? row : row.slice(0, 120)].map(t).join('\n');
};
// Every ticked save-card box on the page, in any frame (a card iframe's own "save card" box included)
async function savedBoxes(page) {
  let n = 0;
  for (const f of page.frames()) {  // locators, not an eval'd string: a page's CSP may forbid eval
    let boxes = []; try { boxes = await f.locator('input[type=checkbox], [role=checkbox], [role=switch], [aria-pressed=true], .is-checked, .checked').all(); } catch { continue; }
    for (const el of boxes) {
      if (!(await el.evaluate((e) => e.checked || e.getAttribute('aria-checked') === 'true' || e.getAttribute('aria-pressed') === 'true'
        || /(?:^|\s)(?:is-)?checked(?:\s|$)/.test(e.getAttribute('class') || '')).catch(() => false))) continue;
      if (SAVECARD.test(await el.evaluate(SAYS, true).catch(() => ''))) n++;
    }
  }
  return n;
}
// A quote: the cart's own lines, the shipping, the tax and the total the shop file points at. The total must be the page's one labelled
// total, and the goods, the shipping and the tax must add up to it to the cent.
async function sumsOf(page, R, currency) {
  const one = (text, what) => {
    const m = money(text); if (!m.length && /\b(?:free|included)\b/i.test(text)) return 0;
    if (m.length !== 1) throw new Stop(`the ${what} can't be read as one amount: no quote`);
    if (m[0].cur && !m[0].cur.includes(currency)) throw new Stop(`the ${what} is in another currency, not ${currency.toUpperCase()}: no quote`);
    return m[0].cents;
  };
  const cell = async (sel, what) => {
    const l = page.locator(sel); if (await l.count() !== 1 || !(await l.isVisible())) throw new Stop(`the ${what} isn't on the page once: no quote`);
    return one(await l.innerText(), what);
  };
  const lines = (await cartRows(page, R.cart)).map((x) => ({ id: x.id, qty: +x.qty, title: x.title || '', price: one(x.price || '', `price of ${x.id}`) }));
  if (lines.some((l) => !l.title)) throw new Stop('a cart line has no title: no quote');
  const inTax = R.sums.tax === 'included', ship = await cell(R.sums.shipping, 'shipping'), tax = inTax ? 0 : await cell(R.sums.tax, 'tax'), total = await cell(R.sums.total, 'total');
  const seen = [...new Set(totals(await pageText(page), await struckFigures(page)).map((m) => m.cents))], f = (c) => (c / 100).toFixed(2);
  if (seen.length !== 1 || seen[0] !== total) throw new Stop(`the page's labelled total is ${seen.map(f).join(' / ') || 'missing'}, not the ${f(total)} the shop file points at: no quote`);
  const goods = lines.reduce((n, l) => n + l.price * (R.cart.price_is === 'unit' ? l.qty : 1), 0);
  if (!(total > 0) || goods + ship + tax !== total) throw new Stop(`the lines (${f(goods)}), shipping (${f(ship)}) and tax (${f(tax)}) don't add up to the total ${f(total)}: no quote`);
  return { lines: lines.map((l) => ({ id: l.id, qty: l.qty, title: l.title, amount: f(l.price * (R.cart.price_is === 'unit' ? l.qty : 1)) })), shipping: f(ship), tax: inTax ? 'included' : f(tax), total: f(total), currency };
}

// The cart a practice run read at the order button (CART), for the real run to be held to: cart.json in the practice run's folder, and --cart.
// The two runs are days apart and the practice run types a made-up name and street, so what tells of the day, the address, the card or the
// order's own number is left out. A line is kept as a salted hash, in letters only: a page can hold anything, and a digit run looks like a card
const MON = '(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\\b\\.?';
const DOW = '(?:mon|tues?|wed(?:nes)?|thu(?:rs)?|fri|sat(?:ur)?|sun)(?:day)?\\b\\.?', DAY = '\\d{1,2}(?:st|nd|rd|th)?\\b', TO = '\\s?(?:[-–—]|\\bto\\b)\\s?', YEAR = '(?:,?\\s+20\\d\\d\\b)?';
// a date, or two of them as one ("Jan 5 - 9", "Jan 30 - Feb 3", "5 - 9 January"). A number beside a date can be a size, a count or a price too ("Size 8 - 5 January",
// "Jan 5 - 3 rods"). One with no month of its own is a day before the date only at the start of the line or of a table's cell, or after a word such as "arrives" (SAID). After the date it is a day when
// such a word leads the date and no unit follows (UNIT), and else only with the line's end, a mark, a price or a word of the delivery behind it (THEN)
const SAID = `\\b(?:arriv\\w*|deliver\\w*|ship(?:s|ping|ped)?|dispatch\\w*|estimated?|expected|date|between|from|by|on|(?:get|receive) (?:it|them)|receive|standard|express|economy|priority|ground|overnight|free)\\b[\\s:(]*`, WHEN = `(?:${DOW},?\\s+)?`;
// "3 of 4", "3 steel rods", "9 AA cells" are counts too
const MADEOF = '(?:(?:stainless )?steel|brass|copper|alumini?um|metal|nylon|plastic|wood(?:en)?|rubber|ball|stepper|servo|dc|hex|m\\d{1,2}|lithium|aaa?|18650|spare|small|large|black|white)';
const UNIT = `(?![.,]?\\d|[/%"\'″”°]|-\\d|\\s*(?:[x×](?![a-z])|(?:in(?!\\s+(?:[a-z~]|\\d+ (?:separate )?(?:packages?|parcels?|shipments?|box(?:es)?|deliver(?:y|ies))\\b))|of\\s+(?!20\\d\\d)\\d+|inch(?:es)?|ft|feet|yards?|[mck]?m|[mk]?g|oz|lbs?|ml|l|lit(?:er|re)s?|k?v|ma|m?ah|k?wh|k?w|hz|ohms?|k|awg|ga|(?:${MADEOF} )?(?:pcs?|pieces?|packs?|pk|ct|items?|units?|sets?|pairs?|rolls?|sheets?|box(?:es)?|bags?|rods?|bars?|tubes?|bolts?|screws?|nuts?|washers?|boards?|parts?(?!\\s+ships?\\b)|pins?|motors?|batter(?:y|ies)|cells?|bearings?|hinges?|gears?|magnets?|springs?|wires?|cables?|plates?|wheels?|sensors?|fans?|pumps?|kits|each|ea))\\b))`;
const THEN = '(?=\\s*(?:$|[|·•;:()~*]|[.,](?!\\d))|\\s+(?:[-–—]\\s|(?:ca|us|c)?[$€£]|(?:,?\\s*20\\d\\d|to|with|by|via|for|from|and|or|if|at|free|standard|express|economy|priority|ground|ups|fedex|usps|dhl|delivery|shipping|arriv\\w*|estimated|cad|usd)\\b))';
const DATES = new RegExp(`\\b${WHEN}(?:(?:(?<=${SAID}${WHEN})${MON}\\s+${DAY}${TO}${WHEN}${DAY}${UNIT}|${MON}\\s+${DAY}(?:${YEAR}${TO}${WHEN}${MON}\\s+${DAY}|${TO}${WHEN}${DAY}${THEN})?)${YEAR}`
  + `|(?<!(?:qty|quantity|[x×])\\s?:?\\s?)(?:(?:${DAY}\\s+${MON}${YEAR}|(?<=(?:^|[|·•]\\s*|${SAID})${WHEN})${DAY})${TO}${WHEN})?${DAY}\\s+${MON}${YEAR})|\\b20\\d\\d-\\d\\d-\\d\\d\\b|\\b\\d{1,2}/\\d{1,2}/(?:20)?\\d\\d\\b|\\b(?:mon|tues|wednes|thurs|fri|satur|sun)day\\b|\\b(?:today|tomorrow)\\b`, 'gi');
const REFS = /\b((?:order|reference|ref|quote|cart|invoice|session|checkout)\s*(?:no\.?|number|id|#)\s*[:#]?\s*)[a-z0-9-]*\d[a-z0-9-]*/gi, CARDS = /(?:\b(?:ending|ends) (?:in|with)[\s:•●∙*·]*|[•●∙*·]{2,}\s?)\d{4}(?!\d)/gi;
// on a line about the delivery, its day by a short name and how many days it takes: they move with the day of the run
const SENDS = /\b(?:arriv|deliver|ship|dispatch|estimated|expected|get (?:it|them) )/i, SOON = new RegExp(`\\b${DOW}|\\b\\d{1,2}(?:\\s?(?:[-–—]|to)\\s?\\d{1,2})?\\s+(?:business |working )?(?:day|week)s?\\b`, 'gi');
// How long each day left out of a line is from now, for slower() to compare: "takes 7" (a number of days, the longer end of "4-7 days"), "by 12"
// (a date, in days from today; "on 12" when it has no year), "week" (a weekday by its name), null (1/5/2027 can be May or January)
const MONTHS = 'janfebmaraprmayjunjulaugsepoctnovdec', dayNo = (y, m, d) => Math.round(Date.UTC(y, m, d) / 864e5);
function waitOf(x, now) {
  const t = x.toLowerCase(), today = dayNo(now.getFullYear(), now.getMonth(), now.getDate()), by = (n) => 'by ' + (n - today), iso = t.match(/^(\d{4})-(\d\d)-(\d\d)$/);
  if (iso) return by(dayNo(+iso[1], iso[2] - 1, +iso[3]));
  if (/^(?:today|tomorrow)$/.test(t)) return by(today + (t === 'tomorrow'));
  const n = t.match(/(\d{1,2})\s+(?:business |working )?(day|week)s?$/); if (n) return 'takes ' + n[1] * (n[2] === 'week' ? 7 : 1);
  if (t.includes('/')) return null;
  const rest = t.replace(new RegExp(`\\b${DOW},?\\s*`, 'g'), ''); if (!rest) return 'week';
  const year = rest.match(/20\d\d$/), days = rest.replace(/\b20\d\d\b/g, '').match(/\d{1,2}/g), d = +days.at(-1), names = rest.match(new RegExp(MON, 'g'));
  const next = names.length === 1 && days.length > 1 && !/^\d/.test(rest) && d < +days[0], m = (MONTHS.indexOf(names.at(-1).slice(0, 3)) / 3 + next) % 12;  // "Dec 30 - 2" ends in January
  if (year) return by(dayNo(+year[0], m, d));
  return 'on ' + ([-1, 0, 1].map((y) => dayNo(now.getFullYear() + y, m, d) - today).sort((a, b) => Math.abs(a) - Math.abs(b))[0]);  // no year: the nearest one
}
// whether one of a line's days is another than the practice run read. A number of days may differ by 2. A date may come up to 4 days later, for a
// weekend and a missed hour in between, or sooner, for a date that stays the same comes closer. A weekday says only that it is within a week,
// and a date with no year in it, half a year away, may be read as last year's in one run and as this year's in the other: 365 days apart, less
// the days between the two runs
const slower = (was, now) => was.length !== now.length || was.some((w, i) => {
  const [a, n] = w === 'week' ? ['by', 6] : (w || '').split(' '), [b, k] = (now[i] || '').split(' ');
  if (n == null || k == null) return false;
  if (a === 'takes' && b === 'takes') return Math.abs(k - n) > 2;
  if (b === 'on' && k < -7 && n - k > 15) return true;  // "Jan 5" that became "Jul 10" or "Nov 20": more than half a year later reads as last year's
  return k - n > 4 && !((a === 'on' || b === 'on') && k - n > 350 && k - n < 370);
});
const figuresIn = (l) => (l.match(new RegExp(MONEY.source, 'g')) || []).map((x) => x.trim()).filter((x) => /[^\d.,\s]|[.,]\d{2}$/.test(x));
// who: every contact the page may show (a practice run has the made-up one, and a signed-in page shows the file's own)
export const cartLines = (list, who, now = new Date()) => [].concat(who ?? []).reduce(nobodys, list).map((x) => {
  const days = [], out = (m) => `~\ue000${String.fromCharCode(0xe100 + days.push(waitOf(m, now)))}`, at = /\ue000(.)/gu;  // marked, to read them in the line's order
  let l = x.l.replace(/[\ue000-\uf8ff]/g, '').replace(DATES, out).replace(REFS, '$1~').replace(CARDS, '~'); if (SENDS.test(l)) l = l.replace(SOON, out);
  const d = [...l.matchAll(at)].map((m) => days[m[1].charCodeAt(0) - 0xe101]); l = l.replace(at, '');
  return !/[\p{L}\p{N}]/u.test(l) && !d.length ? null : { ...x, l, d };
}).filter(Boolean);
// every contact's own lines are cut before any day is read: the practice run goes by two contacts and the real run by one, and both must read the same
function nobodys(list, contact) {
  const ad = contact?.address || {}, esc = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'), street = streetKey(ad.line1), phone = digitsOf(contact?.phone).slice(-7);
  const own = [contact?.email, contact?.name, ad.line1, ad.line2, ad.city, ad.state && stateName(ad.state, ad.country), ad.postal_code].map((x) => String(x ?? '').trim()).filter((x) => x.length > 2).sort((p, q) => q.length - p.length);
  const word = (s, flags) => new RegExp(`(?<![\\p{L}\\p{N}])${esc(s).replace(/\s+/g, '\\s*')}(?![\\p{L}\\p{N}])`, flags), own2 = String(ad.state ?? '').trim();
  return list.map((x) => {
    let l = x.l;
    if (street && new RegExp(`(^|[^a-z0-9])${street.replace(' ', '\\s+')}([^a-z0-9]|$)`).test(l.toLowerCase()) || phone.length === 7 && digitsOf(l).includes(phone)) l = figuresIn(l).join(' ');
    for (const v of own) l = l.replace(word(v, 'giu'), '~');
    if (own2.length === 2) l = l.replace(word(own2, 'gu'), '~');
    return { ...x, l };
  });
}
const lineHash = (salt, l) => [...createHash('sha256').update(salt + '\n' + l).digest('hex').slice(0, 20)].map((c) => 'abcdefghijklmnop'[parseInt(c, 16)]).join('');
// frames: each frame's lines. Only what belongs to the order is kept, and per line the days left out of it (waitOf); null when the page lists nothing
export function keepCart(frames, contact, day) {
  const salt = [...randomBytes(12).toString('hex')].map((c) => 'abcdefghijklmnop'[parseInt(c, 16)]).join('');
  const kept = frames.map((f) => cartLines(f, contact, day).filter((x) => x.q)).filter((f) => f.length);
  return kept.length ? { v: 2, salt, frames: kept.map((f) => f.map((x) => lineHash(salt, x.l))), days: kept.map((f) => f.map((x) => x.d)) } : null;
}
// whether that is another cart than the one kept: a line of it is missing, comes less often or in another order, or there is a line more that
// has an amount, a count or "Free" (not one that only says the total again, as a page does once the card is in), or its days are others (slower)
export function otherThanKept(kept, frames, contact, total, day) {
  const now = frames.map((f) => cartLines(f, contact, day).map((x) => ({ ...x, h: lineHash(kept.salt, x.l) })));
  const many = (list) => { const n = new Map(); for (const h of list) n.set(h, (n.get(h) || 0) + 1); return n; };
  const a = many(kept.frames.flat()), b = many(now.flat().map((x) => x.h)), more = many(now.flat().filter((x) => x.q).map((x) => x.h));
  const says = (l) => { const f = figuresIn(l); return f.length > 0 && f.every((x) => cents(x.replace(/[^\d.,]/g, '')) === total); };
  const inOrder = (k, n) => now.some((f) => { let i = 0; for (const x of f) if (i < k.length && x.h === k[i] && !slower(kept.days[n][i], x.d)) i++; return i === k.length; });
  return !kept.frames.every(inOrder) || [...a].some(([h, n]) => (b.get(h) || 0) < n) || now.flat().some((x) => x.m && more.get(x.h) > (a.get(x.h) || 0) && !says(x.l));
}
// the button that a step presses, and which of a list's steps is the kept cart's own: the practice run ended at it. A real run may press it by
// a click (JLCPCB's Submit Order comes before its payment page). -1: none of them
const pressesAt = (s) => s && !s.optional && ('place' in s || 'click' in s) ? [...(s.in == null ? [] : [].concat(s.in)), s.place ?? s.click] : null;
const sameAt = (a, b) => !!a && !!b && a.length === b.length && a.every((x, i) => x === b[i]);
const nthAt = (steps, n) => steps.slice(0, n).filter((x) => sameAt(pressesAt(x), pressesAt(steps[n]))).length;
export const walkedAt = (steps, c) => steps.findIndex((s, n) => sameAt(pressesAt(s), c.at) && nthAt(steps, n) === c.nth);
function keptCart(file) {
  const c = ownJSON(file, '--cart');
  if (c?.v !== 2 || !Array.isArray(c.at) || !c.at.length || !c.at.every((x) => typeof x === 'string') || !Number.isInteger(c.nth) || !/^[a-p]{24}$/.test(c.salt) || !Array.isArray(c.frames) || !c.frames.length || !c.frames.every((f) => Array.isArray(f) && f.length && f.every((h) => /^[a-p]{20}$/.test(h)))
    || !Array.isArray(c.days) || !c.frames.every((f, i) => Array.isArray(c.days[i]) && c.days[i].length === f.length && c.days[i].every((d) => Array.isArray(d) && d.every((x) => x === null || /^(?:week|takes \d{1,3}|(?:by|on) -?\d{1,6})$/.test(x))))) die('--cart: ' + file + ' is not a cart that a practice run kept', 2);
  return c;
}

async function run(a) {
  const stepsFile = arg(a, '--steps'), out = arg(a, '--out'), allow = arg(a, '--allow-host'), max = arg(a, '--max-total');
  const currency = (arg(a, '--currency') || 'usd').toLowerCase(), dry = a.includes('--dry');
  if (dry && a.includes('--card')) die('--dry takes no --card: a dry run never holds a card', 2);
  if (!stepsFile || !out || !allow || (!max && !dry)) die('run needs --steps, --out, --allow-host and --max-total', 2);
  // --shop FILE (a boxed buy): the browser is held to a reviewed shop file, see buy_strict.mjs. R is null for every other run
  let R; try { R = shopRules(arg(a, '--shop')); } catch (e) { die(clean(e.message.split('\n')[0]), 2); }
  if (a.includes('--shop') && !R) die('--shop needs a file', 2);
  if (R && arg(a, '--session')) die('--shop takes no --session: a boxed buy starts signed out', 2);
  const ok = (u) => R ? onHosts(u, R.hosts) : hostOK(u, allow);
  const tds = (text, urls) => R ? threeDS(text, urls.filter((u) => !ok(u))) : threeDS(text, urls, allow);
  if (a.includes('--cart') && (R || !arg(a, '--cart'))) die(R ? '--shop takes no --cart: its rules read the cart' : '--cart needs a file', 2);
  const walkedCart = a.includes('--cart') ? keptCart(arg(a, '--cart')) : null; let cartKept = null;
  const ledger = arg(a, '--ledger'), buyId = arg(a, '--buy-id');
  if (!ledger !== !buyId) die('--ledger and --buy-id go together', 2);
  let steps; try { steps = JSON.parse(readFileSync(stepsFile, 'utf8')); } catch (e) { die('--steps: ' + e.message, 2); }
  let maskSels = [];  // {"mask_css": [...], "steps": [...]}: selectors the mask draws as grey bars too
  let stockIn = [];  // {"stock_in": SELECTOR or [...]}: the order's own item blocks, where the stock words are read
  if (steps && typeof steps === 'object' && !Array.isArray(steps)) { maskSels = steps.mask_css ?? []; stockIn = stockSels(steps.stock_in); steps = steps.steps; }
  if (stockIn == null) die('--steps: stock_in is a selector or a list of them (one line each, at most 300 characters)', 2);
  if (!Array.isArray(steps) || !steps.length) die('--steps must be a JSON list of steps (or {"mask_css": [...], "steps": [...]})', 2);
  const extraCss = maskCss(maskSels);
  if (extraCss == null) die('--steps: mask_css is a list of CSS selectors, none with { } ; < \\ or a comment in it', 2);
  const card = dry ? null : cardOf(arg(a, '--card')), file = contactOf(arg(a, '--contact')), maxC = max ? cents(max) : null;
  // --session: a signed-in account shows the person's own saved name, address and phone on its pages, so it needs --contact even in a
  // dry run, and the whole contact file is then masked and OCR'd (not only the city, state and zip a dry run types)
  const session = sessionOf(arg(a, '--session'), allow || '');
  if (session && !file) die('--session needs --contact: a signed-in account shows the person\'s saved address, which the mask and the OCR must know', 2);
  if (session) {  // every value the account may show must be known to the mask and the OCR: a missing one would pass unmasked and unseen
    const miss = [['email', file.email], ['phone', file.phone], ['name', file.name || (file.first_name && file.last_name)], ['address.line1', file.address?.line1]]
      .filter(([, v]) => !(typeof v === 'string' && v.trim())).map(([k]) => k);
    if (miss.length) die(`--session: the contact file has no ${miss.join(', ')}; a signed-in account shows them, so the mask and the OCR must know them`, 2);
  }
  // a dry run types DRY_CONTACT with the file's city, state, zip and country, and watches only those (its placeholders are no secret)
  const where = file && { city: file.address.city, state: file.address.state, postal_code: file.address.postal_code, country: file.address.country };
  const contact = dry ? { ...DRY_CONTACT, address: { ...DRY_CONTACT.address, ...(where ? Object.fromEntries(Object.entries(where).filter(([, v]) => v)) : {}) } } : file;
  const seen = dry && !session ? (where ? { address: where } : null) : file;
  const hide = privates(card, seen); PRIV = privRes(hide, seen?.phone);
  if (max && !(maxC > 0)) die('--max-total must be an amount', 2);
  // --shipping-lines '["Customs Prepaid", "Prepaid Duties"]': the lines a dry run reads at the order button and sums for the shipping
  let lineLabels = null;
  if (arg(a, '--shipping-lines') != null) {
    try { lineLabels = JSON.parse(arg(a, '--shipping-lines')); } catch {}
    if (!Array.isArray(lineLabels) || !lineLabels.length || !lineLabels.every((l) => typeof l === 'string' && l.trim()))
      die('--shipping-lines: a JSON list of the labels of the lines the shipping is the sum of', 2);
    lineLabels = lineLabels.map((l) => l.trim());
  }
  const valOf = (v) => dry && typeof v === 'string' && v.startsWith('$card.') ? (/^\$card\.(?:number|cvc)$/.test(v) ? '' : resolve(v, DRY)) : resolve(v, card, contact);
  // what a list may call it: the card's year is 2030, and a shop's list may have 30. The month: monthOption
  const formsOf = (v) => { const x = String(valOf(v)); return v === '$card.exp_year' ? [x, x.slice(-2)] : [x]; };
  const KNOWN = ['goto', 'click', 'fill', 'type', 'select', 'check', 'uncheck', 'press', 'wait', 'waitFor', 'expect', 'shot', 'wallet', 'place', ...(R ? ['read'] : [])];
  const usesCard = steps.some((s) => typeof s?.value === 'string' && s.value.startsWith('$card.'));
  steps.forEach((s, n) => {
    if (!s || typeof s !== 'object' || Array.isArray(s)) die(`step ${n + 1}: each step is an object`, 2);
    const k = KNOWN.filter((x) => x in s);
    if (k.length !== 1) die(`step ${n + 1}: needs exactly one of ${KNOWN.join(', ')}`, 2);
    if (s.goto && !ok(s.goto)) die(`step ${n + 1}: ${clean(s.goto)} is not https on ${R ? 'the shop\'s hosts' : allow + ', the approved merchant'}`, 2);
    if ('read' in s && steps.slice(0, n).some((x) => SECRET.test(x.value || ''))) die(`step ${n + 1}: read comes before the card`, 2);
    if (R && 'place' in s && s.in != null) die(`step ${n + 1}: the order button must be on the shop's own page`, 2);
    if ('place' in s && (max || !dry) && cents(s.total ?? max) !== maxC) die(`step ${n + 1}: total ${s.total} is not the approved ${max}: the order button is pressed only at exactly the total the person approved`, 2);
    if ('place' in s && !max && s.total != null) die(`step ${n + 1}: a place total needs --max-total`, 2);
    if ('place' in s && !dry && !steps.slice(n + 1).some((x) => x && ('waitFor' in x || 'expect' in x)))
      die(`step ${n + 1}: a real run needs a waitFor or expect after place, the order's confirmation: without it a silent bank check would look like a finished order`, 2);
    if ('wallet' in s && !['empty', 'no-card'].includes(s.wallet)) die(`step ${n + 1}: wallet is "empty" (no saved card, a balance shown and 0) or "no-card"`, 2);
    for (const k of ['click', 'check', 'on', 'select']) if (typeof s[k] === 'string' && (SAVECARD.test(selWords(s[k])) || TOPUP.test(selWords(s[k]))))
      die(`step ${n + 1}: ${k} ${clean(s[k])} reads like saving the card, adding balance or buying a coupon, which a run never does`, 2);
    if ('optional' in s && !['click', 'check'].includes(k[0])) die(`step ${n + 1}: only a click or a check can be optional`, 2);
    if ('shot' in s && !/^[\w-]{1,40}$/.test(s.shot)) die(`step ${n + 1}: shot names are letters, digits, - and _`, 2);
    if ('in' in s && !(typeof s.in === 'string' || (Array.isArray(s.in) && s.in.length && s.in.every((x) => typeof x === 'string'))))
      die(`step ${n + 1}: "in" is an iframe selector, or a list of them for nested frames`, 2);
    valOf(s.value);  // a missing card field fails here, before Chrome starts, not halfway through the checkout
    for (const v of [s.value, s.goto, s.expect]) if (typeof v === 'string' && /\d{12}/.test(v.replace(/[ -]/g, ''))) die(`step ${n + 1}: a card number in the steps file; use $card.number`, 2);
  });
  // One card, one purchase: once a run has typed the card and then acted on the page, this buy's card is spent; a second run could
  // place a second order, so it is refused. (A run that stopped before acting after the card can be run again.)
  const used = join(out, 'card-used.json');
  if (!dry && (usesCard || steps.some((s) => 'place' in s)) && existsSync(used)) {
    let u = {}; try { u = JSON.parse(readFileSync(used, 'utf8')); } catch {}
    if (u.after || u.placed || (u.typed || u.begun) && !u.at_button) die('an earlier run of this buy already entered the card and went on from there (' + (u.placed ? 'it pressed the order button' : u.left ? 'the page went on by itself' : u.typed && !(u.after > 1) ? 'the whole card number was typed' : u.begun && !u.after ? 'part of the card number was typed' : u.after + ' presses after the card') + ') at ' + u.at + ': one card, one purchase. '
      + (u.placed || !u.at_button ? 'The order may be in: only the owner closes this buy, once they have looked at the shop (' + CMD + ' buy checked)' : 'Nothing was ordered: ' + CMD + ' buy cancel, then ask again'), 2);
  }
  // a buy with a coupon: the total before it is worked out here, from the ledger, for the one press that only makes the unpaid order
  const cp = ledger && !dry && !R ? couponOf(ledger, buyId, maxC) : {}, coupon = cp.coupon || null, sent = join(out, 'order-submitted.json');
  if (cp.no) die(cp.no + ': nothing was started', 2);
  let submitAt = -1, payOpened = false; const before = coupon ? maxC + coupon.amount : 0;
  if (coupon && !usesCard && !steps.some((s) => 'place' in s)) {
    const c = couponPress(steps); if (c.no) die('this buy has a coupon, and a run of it without the card only makes the unpaid order: ' + c.no, 2);
    if (existsSync(sent)) die('an earlier run of this buy already pressed the order button without a card: pay that order (the run with the card), or cancel it at the shop and ' + CMD + ' buy cancel, then ask again', 2);
    submitAt = c.at;
  }
  const walkAt = walkedCart ? walkedAt(steps, walkedCart) : -1, early = steps.findIndex((s) => s && 'place' in s);
  // an order that is made before it is paid takes two runs: the one that pressed that button on the kept cart leaves a note here, and only then may one without it pay
  const checked = join(out, 'cart-checked.json'), cartId = walkedCart && createHash('sha256').update(JSON.stringify(walkedCart)).digest('hex');
  const wasChecked = () => { try { return JSON.parse(readFileSync(checked, 'utf8')).cart === cartId; } catch { return false; } };
  const noteCart = () => { if (!dry) { writeFileSync(checked, JSON.stringify({ at: new Date().toISOString(), cart: cartId }) + '\n', { mode: 0o600, flush: true }); syncDir(out); } };
  if (walkedCart && walkAt < 0 && (dry || !wasChecked())) die(`--cart: no step presses ${walkedCart.at.join(' >> ')}, the order button where the practice run ended, and no earlier run of this buy pressed it on that cart: practise with the same button`, 2);
  if (walkAt >= 0 && early >= 0 && early < walkAt) die(`--cart: step ${early + 1} presses an order button before step ${walkAt + 1}, where the practice run ended`, 2);
  mkdirSync(out, { recursive: true, mode: 0o700 });
  const { chromium } = playwright();
  // Everything is recorded into a staging dir and moves into DIR only after the scan finds no card number; on any failure, a kill
  // (SIGINT, SIGTERM, SIGHUP) or a crash the staging dir is deleted, so nothing unscanned is ever left behind.
  const stage = mkdtempSync(join(out, '.stage-')), wipe = () => { try { rmSync(stage, { recursive: true, force: true }); } catch {} };
  process.on('exit', wipe);
  const limit = +arg(a, '--limit'); if (limit > 0) setTimeout(() => process.kill(process.pid, 'SIGTERM'), limit * 1000).unref();
  for (const sig of ['SIGINT', 'SIGTERM', 'SIGHUP']) process.on(sig, () => { wipe(); console.error('buy record: killed; the unscanned recording is deleted'); process.exit(1); });
  // HIVE_BUY_WATCH_PID: a caller (jlc-cart's checkout.mjs) that holds a session for this run; if it dies, even by SIGKILL, the run
  // stops rather than go on toward the order button with nobody watching
  const watch = +envv('BUY_WATCH_PID') || 0;
  if (watch > 1) setInterval(() => { try { process.kill(watch, 0); } catch (e) { if (e.code === 'ESRCH') { wipe(); console.error('buy record: the caller (pid ' + watch + ') is gone; stopped and the unscanned recording is deleted'); process.exit(1); } } }, 1000).unref();
  const gateKey = 'gate-' + randomBytes(12).toString('hex');
  let touched = false;  // the page may have seen a touch of the button that is being pressed: it can order on that, before any click
  let holdKey = '', heldBtn = '';  // a dry run: what the order button said that a step, or the page itself, tried to press
  let browser, ctx, page, proxy = null, away = '';  // away: why a --shop run must stop, looked at before and after every step
  const off = (w) => { away = away || w; };
  try {
    if (R) proxy = await openProxy(off);
    const held = R ? launchArgs(proxy.server) : { args: [] };
    browser = await chromium.launch({ executablePath: chrome(), headless: true, handleSIGINT: false, handleSIGTERM: false, handleSIGHUP: false,
      ...held, args: ['--disable-features=AutofillServerCommunication', ...held.args] });
    ctx = await browser.newContext({ viewport: { width: 1280, height: 800 }, recordVideo: { dir: stage, size: { width: 1280, height: 800 } }, ...(R ? { serviceWorkers: 'block', acceptDownloads: false } : {}) });
    if (!dry || max) ctx.on('console', (m) => { if (m.text() === gateKey) touched = true; });
    if (!dry || max) await ctx.addInitScript(`(${FIRST})(null, ${JSON.stringify(gateKey)})`);
    await ctx.addInitScript(MASK(hide, extraCss));
    if (session) { try { await ctx.addCookies(session); } catch { throw new Error('--session: the browser refused the cookies'); } console.log(`signed in: ${session.length} cookies for ${allow} from --session`); }
    if (dry) {
      const pl = steps.find((s) => 'place' in s), key = holdKey = 'hold-' + randomBytes(12).toString('hex') + ':';
      ctx.on('console', (m) => { const x = m.text(); if (x.startsWith(key)) heldBtn = heldBtn || x.slice(key.length) || 'an order button'; });
      await ctx.addInitScript(`(${HOLD})(${JSON.stringify(ORDER.source)}, ${JSON.stringify(pl && pl.in == null ? pl.place : null)}, ${JSON.stringify(key)}, ${ORDERAT})`);
    }
    const fx = envv('BUY_RECORD_FIXTURE');
    if (fx) await ctx.route(/^https:\/\/[^/]+\.test\//, (r) => {
      const u = new URL(r.request().url()); if (u.searchParams.has('hang')) return;  // a request the shop never answers
      const f = join(fx, u.hostname, u.pathname.endsWith('/') ? u.pathname + 'index.html' : u.pathname);
      // a page at a path with no extension (JLC's /shopcart/cart) is HTML, not a download
      return existsSync(f) ? r.fulfill({ path: f, status: +u.searchParams.get('status') || 200, ...(extname(f) ? {} : { contentType: 'text/html' }) }) : r.fulfill({ status: 404, body: 'no fixture' });
    });
    if (R) ctx.on('request', (q) => { if (localURL(q.url())) off(`the page tried to reach this machine or its network (${clean(hostOf(q.url()))})`); });
    page = await ctx.newPage();
  } catch (e) { try { await browser?.close(); } catch {} wipe(); die(clean(e.message.split('\n')[0], card)); }
  const badSel = await page.evaluate((l) => l.filter((x) => { try { document.querySelector(x); return false; } catch { return true; } }), maskSels).catch(() => maskSels);
  if (badSel.length) { try { await browser.close(); } catch {} wipe(); die('--steps: mask_css has a selector that isn\'t valid CSS: ' + clean(badSel[0]), 2); }
  for (const x of stockIn) if (!(await page.locator(x).count().then(() => true, () => false))) {
    try { await browser.close(); } catch {} wipe(); die('--steps: stock_in has a selector the page can\'t parse: ' + clean(x), 2);
  }
  // the stock words of the page as it stands: the stock_in blocks' text in every shown frame when any matches, else the whole page
  // (the blocks are looked for before the page is read, and again after it when the page has such words and no block was there: on a busy
  // machine a cart's rows can come between the two, and another file's "out of stock" then counted as the order's)
  const stockNow = async () => {
    const blocks = async () => {
      const l = []; if (stockIn.length) for (const f of page.frames()) { try { if (await shown(f)) for (const x of stockIn) l.push(...await f.locator(x).allInnerTexts()); } catch {} }
      return l;
    };
    return stockRead(blocks, () => pageText(page));
  };
  // the frames a bank challenge could be in: shown and at least 50x50 (a hidden fraud-check or captcha frame is no challenge)
  const frameUrls = async () => { const u = []; for (const f of page.frames()) if (await shown(f, 50, 50).catch(() => false)) u.push(f.url()); return u; };
  // a shown frame from another host that wasn't there before: a bank's challenge on a URL no pattern knows is the person's too
  const newFrame = (urls, before) => urls.find((u) => !before.has(u) && !ok(u) && !NOT3DS_URL.test(u));
  const strayed = (f, p) => { if (R && f === p.mainFrame() && f.url() && f.url() !== 'about:blank' && !ok(f.url())) off(`the ${p === page ? 'page went' : 'shop opened a window'} to ${clean(hostOf(f.url()) || 'an address')}, which is not one of the shop's hosts`); };
  const popups = []; ctx.on('page', (p) => { if (p !== page) { popups.push(p); strayed(p.mainFrame(), p); p.on('framenavigated', (f) => strayed(f, p)); console.log('a popup opened: ' + clean(hostOf(p.url()), card)); } });
  let host = '';
  page.on('framenavigated', (f) => { strayed(f, page); if (f === page.mainFrame()) { const h = hostOf(f.url()); if (h !== host) { host = h; console.log('  now at ' + clean(h, card)); } } });
  const shots = [], cardFields = []; let code = 0, why = '', cardIn = null, pressed = false, placeCheck = null, survey = null, quote = null, receipt = null, charged = null, ticked = 0;
  const stockSeen = new Set();  // a dry run's stock words on every cart and checkout page it passes
  // a dry run with a --max-total, from the first field of the card's own on (it types nothing there): each step is held to the total as a real run's is
  let rehearse = false; const rehearsed = [], withCard = () => !!cardIn || rehearse;
  // on the disk, not only in memory, before the press it tells of: a power cut must not lose it
  const mark = (x) => { if (dry) return; cardIn = { ...cardIn, ...x }; writeFileSync(used + '.tmp', JSON.stringify(cardIn) + '\n', { mode: 0o600, flush: true }); renameSync(used + '.tmp', used); syncDir(out); };
  // something pressed after the card was typed may have ordered it, and nothing has shown since that it didn't
  // (begun: the number's first digit is in, and its last can be worked out from the others; typed: the whole number is, and a page's
  // script can order on its last digit without going anywhere)
  const maybe = () => !!cardIn && (cardIn.after > 0 || !!cardIn.begun || !!cardIn.typed) && !cardIn.at_button;
  const PRESSED = 'Something was pressed after the card was typed, and that may have ordered it: the owner looks at the shop';
  const TYPING = 'The card number was being typed, and a page can order without its button: the owner looks at the shop';
  let MAYBE = R ? TYPING : PRESSED;
  // A page can also go on by itself once the whole card number is in: a form that sends itself on its last key. So from the first card
  // field on, the page's document and the frame of each card field are remembered, and wentOn() says whether one of them has been replaced
  // since. If none of the run's own presses did that, the page may have ordered. A page that then shows the order button was only the
  // review page (the place step looks). A page that orders without opening another one is noticed by its missing order button (typed), or by
  // what it is still sending (settled); one that has sent its order and keeps the button can't be told from a page that waits for the press.
  // Not for --shop: there the number's first digit counts already
  let numbered = false, home = null;  // numbered: the whole card number is in
  const LEFT = 'The card number was in, and the page went on by itself, so it may have ordered: the owner looks at the shop';
  const same = (x) => x ? x.evaluate((e) => (e.ownerDocument || e).defaultView === window).catch(() => false) : false;
  const topDoc = async () => {
    for (let i = 0; i < 20; i++) { const h = await page.evaluateHandle(() => document).catch(() => null); if (h) return h; await page.waitForTimeout(250); }
    return null;
  };
  const TYPED = 'The card number was in and the order button did not show, or could not be pressed, after that, so the page may have ordered: the owner looks at the shop';
  const BUSY = 'The card number was in and the page was still sending something to the shop, so it may have ordered: the owner looks at the shop';
  let typedAt = 0;  // the last key of the last card field
  const begunIn = () => { if (!dry && !R && !numbered) { mark({ begun: true, at_button: false }); MAYBE = TYPING; } };
  const wholeIn = () => { numbered = true; if (!dry && !R) { mark({ typed: true, at_button: false }); MAYBE = TYPED; } typedAt = Date.now(); };
  // what the page sends the shop once the number is in: a page it opens, a form, a script's order. A beacon is no order
  // (posts counts everything that could carry an order, to any address, from the run's first page on: takeBack asks whether it moved)
  const busy = new Set(); let posts = 0;
  ctx.on('request', (q) => {
    let main = false; try { main = q.frame() === page.mainFrame(); } catch { main = true; }  // a page on its way has no frame yet
    if (q.isNavigationRequest() && main || q.method() !== 'GET' && (q.resourceType() !== 'ping' || ok(q.url()))) posts++;
    if (!numbered || dry || R) return;
    if (q.isNavigationRequest() ? main || ok(q.url()) : q.method() !== 'GET' && q.resourceType() !== 'ping' && ok(q.url())) busy.add(q);
  });
  for (const ev of ['requestfinished', 'requestfailed']) ctx.on(ev, (q) => busy.delete(q));
  // Before the order button counts: 6 s from the card's last key, for a page that leaves late, then up to 20 s more while it is still sending
  const settled = async () => {
    if (!numbered || dry || R || pressed) return true;
    const rest = typedAt + 6000 - Date.now(); if (rest > 0) await page.waitForTimeout(rest);
    for (let i = 0; i < 80 && busy.size; i++) await page.waitForTimeout(250);
    return !busy.size;
  };
  // a run that stops between the card and the place step: the order button still there, on and not covered, says that nothing was ordered
  const look = async () => {
    if (!cardIn || !cardIn.typed || cardIn.at_button || cardIn.unsure || pressed || MAYBE !== TYPED) return;
    if (!(await settled())) { MAYBE = BUSY; return; }
    await wentOn(); if (MAYBE !== TYPED) return;
    const pl = steps.slice(now).find((x) => 'place' in x);
    if (pl && await live(pl, 2000) && !(await wentOn())) mark({ at_button: true });
  };
  const leftAlone = () => { MAYBE = LEFT; mark({ after: (cardIn.after || 0) + 1, at_button: false, left: true }); };
  // the page and the frame a button is in, held from before its total is read until it is pressed: kept() says whether both are still
  // there. A button the page draws again is still the same page's
  // The field typed in last is left first, as the press would do anyway: a page may add a fee or work out the total again when it is
  // With the card in, a page may order on that (or on run 1's way to the order button), so it is held to the total (GATE, leave): a page that
  // shows too much already isn't left at all, and why is returned. to: where the keyboard goes next: a field that has it already isn't left.
  // act: what leaves the field, when it isn't a blur
  const ACTIVEIN = (act) => { let e = document.activeElement; while (e && e.shadowRoot && e.shadowRoot.activeElement) e = e.shadowRoot.activeElement;
    if (!e || e === document.body || e === document.documentElement || /^I?FRAME$/.test(e.tagName) || !e.blur) return false; if (act) e.blur(); return true; };
  const leave = async ({ to = null, act = null, max = maxC } = {}) => {
    const at = (l) => l.evaluate((e) => e.getRootNode().activeElement === e && e.ownerDocument.hasFocus(), null, { timeout: 2000 }).catch(() => false);
    if (to && await at(to)) return null;
    const every = (fn, none) => Promise.race([Promise.all(page.frames().map((f) => fn(f).catch(() => none))), page.waitForTimeout(2000).then(() => [true])]);
    if (!act && !(await every((f) => f.evaluate(ACTIVEIN, false), false)).some(Boolean)) return null;
    const hold = withCard() || !dry && submitAt >= 0 && now === submitAt; let bad = null;
    if (hold) {
      await every(async (f) => {
        const root = await f.evaluateHandle(() => { let e = document.activeElement; while (e && e.shadowRoot && e.shadowRoot.activeElement) e = e.shadowRoot.activeElement; return e || document.documentElement; });
        await root.evaluate(FIRST, gateKey); await root.evaluate(GATE, [gateKey, MONEY.source, max, 'leave', false]);
        await root.evaluate((e, k) => { for (let r = e.getRootNode(); r && r.host; r = r.host.getRootNode()) window[k].put(r); }, gateKey);
      });
      bad = judged(await pageText(page), { max, currency });
    }
    if (!bad) {
      if (act) await act();
      else {  // the keyboard goes straight to the next field, as it does for a person: a box that closes when it is left stays open between two
        // of its own fields. Where the next field doesn't take it (it may be off until this one is left), the old one is left with nothing next
        if (to) await to.focus({ timeout: 2000 }).catch(() => {});
        if (!to || !(await at(to))) await every((f) => f.evaluate(ACTIVEIN, true), false);
      }
      await page.waitForTimeout(50);
    }
    if (hold) await every((f) => f.evaluate((k) => { if (window[k]) window[k].on = false; }, gateKey));
    return bad;
  };
  // (a click after another field stays in it: a menu under an address field closes when that field is left)
  const fromCard = (n) => /^\$card\./.test(steps.slice(0, n).findLast((x) => !['wait', 'waitFor', 'shot', 'expect', 'wallet'].some((k) => k in x))?.value ?? '');
  const pin = async (l, first = true, max = maxC) => {
    if (first) await leave({ max });
    const top = await topDoc(), btn = await l.elementHandle({ timeout: 5000 }).catch(() => null);
    return { btn, kept: async () => await same(top) && await same(btn) };
  };
  // presses that page's own button, never one of a page that comes up meanwhile, and only beside the total that opts asks for: the page
  // holds back a press whose amounts are no longer the ones just read, and then the total is read again. A button the page has drawn again
  // is found again, for up to 30 s: a page may draw it many times a second
  // what the page of that order button lists as ordered (CART), frame by frame, and whether it has become another cart since
  const OTHER = 'the cart changed while the total stayed the same';
  const cartOf = async (read) => {
    await read.btn.evaluate((e, k) => { if (window[k]) window[k].mine = e; }, gateKey).catch(() => {});
    const out = new Map();
    for (const f of page.frames()) if (await shown(f)) { const c = await f.evaluate(CART, [gateKey, MONEY.source]).catch(() => null); if (c ? c.some((x) => x.q) : f === page.mainFrame()) out.set(f, c); }
    return out;
  };
  const otherCart = async (was) => (await Promise.all([...was].map(([f, c]) => !c || f.evaluate(([k, x]) => { const g = window[k]; return !g || !g.cart || g.other(x, g.cart()); }, [gateKey, c]).catch(() => true)))).includes(true);
  // and whether it is the cart that the practice run kept (--cart). A page that can't be read counts as another cart
  const whose = [contact, file].filter(Boolean);
  const WALKED = 'the cart at the order button (its items, prices or delivery days) is not the one the practice run saw';
  const notWalked = (cart, total = maxC) => cart && cart.size && ![...cart.values()].includes(null) && !otherThanKept(walkedCart, [...cart.values()], whose, total) ? null : WALKED;
  // the cart beside that button, with no press held: a practice run that only reads the totals puts no guard (FIRST) in the page
  const cartBy = async (l) => {
    const btn = await l.elementHandle({ timeout: 1000 });
    if (dry && !max) for (const f of page.frames()) await f.evaluate((k) => { if (!window[k]) Object.defineProperty(window, k, { value: {}, configurable: true }); }, gateKey).catch(() => {});
    return cartOf({ btn });
  };
  // reads it until ok(cart), 20 times at most, because a shop may still be writing its cart; returns the last one read
  const cartWhen = async (l, ok) => { for (let i = 0, was = null; ; i++) { const c = await cartBy(l).catch(() => null); if (i === 20 || c && ok(c, was)) return c; was = c; await page.waitForTimeout(500); } };
  const pressHeld = async (read, l, opts) => {
    const open = () => read.btn.evaluate((e, k) => { const g = window[k]; if (!g) return {}; g.on = g.there = false; window.dispatchEvent(new Event(k)); return { there: g.there, held: g.held, missed: g.missed, again: g.again, late: g.late, seen: g.seen, gone: g.gone }; }, gateKey).catch(() => ({})).then((r) => { if (r.seen) touched = true; return r; });
    const choose = opts.choose != null, tick = opts.tick != null, made = choose ? 'made' : 'pressed';
    const the = opts.key ? 'the key' : choose ? 'the choice' : tick ? 'the box' : 'the order button', it = the === 'the order button' ? 'its order button' : the;
    const on = opts.key ? 'the field' : choose ? 'the list' : the;
    const late = (why) => Object.assign(new Stop(why), { late: true }), SAW = `, and the page had already seen ${choose ? 'part of it' : 'a press of it'}`;
    // the mouse goes there first: a page may draw its button again when the mouse comes over it, and that must not look like the answer to a
    // touch. Always the button whose total was read, never one of a page that comes up; the total is read again below
    // (a key's field gets the keyboard first, for the same reason: a shop may add a card fee when the field before it is left)
    if (opts.key) { if (!(await leave({ to: read.btn }))) await read.btn.focus().catch(() => {}); await page.waitForTimeout(50); } else if (!choose) await read.btn.hover({ timeout: 3000 }).catch(() => {});
    touched = false;
    let sent = 0, back = 0;  // presses sent, and those the page itself said were held back before it saw them. An answer that never came counts as seen
    const REDRAWN = `the page kept drawing ${on === 'the order button' ? it : on} again for 30 s`;
    const none = (why) => Object.assign(unpressed(why), { unseen: sent === back });
    for (let end = Date.now() + 30000, lost = null; ;) {
      await read.btn.evaluate(FIRST, gateKey);  // only for a document that somehow came up without it
      const first = await read.btn.evaluate(GATE, [gateKey, MONEY.source, opts.max, opts.key ? 'key' : choose ? 'choose' : '', opts.total != null]);
      const bad = judged(await pageText(page), opts) || (opts.cart && await otherCart(opts.cart) ? OTHER : null);
      if (bad) { const w = `${bad}: the page changed it just as ${the} was to be ${made}`; await open(); throw touched ? late(w + SAW) : none(w); }
      if (lost) {
        // found first, then the old button's page and frame looked at: a page that comes up in between is seen before its button is taken
        const again = await l.elementHandle({ timeout: 5000 }).catch((e) => { throw touched ? late(`${on} was gone${SAW}`) : e; }); if (!(await read.kept())) throw lost;
        read.btn = again; lost = null;
        await again.evaluate((e, k) => { const g = window[k]; if (g) { g.btn = e; if (g.mine) g.mine = e; } }, gateKey);  // the page's guard looks after the new one from here
      }
      // a box drawn again, or on a page that came up, may be as wanted by now: a click would turn it back
      if (tick && await read.btn.isChecked().catch(() => null) === opts.tick) { await open(); return; }
      sent++;
      try { await (opts.key ? read.btn.press(opts.key) : choose ? read.btn.selectOption(opts.choose) : read.btn.click()); }
      catch (e) {
        const r = await open(), off = /not attached/i.test(e.message.split('\n')[0]); if (!first) touched = true;  // (the page may have seen it before anything here did)
        // a page that wrote itself anew on the press's way (document.open) dropped the guard's listeners, and its own may have heard the press alone
        if (r.there === false) touched = true;
        // the button was drawn again before the press got to it: nothing was sent, when the page's guard still listens and heard nothing either
        if (off && !choose && !touched && r.there) back++;
        if (off && Date.now() > end && !touched && sent === back && await read.kept()) throw none(REDRAWN);
        if (Date.now() > end || !/not attached/i.test(e.message)) throw touched && await read.kept() ? late(`${the} could not be ${made} to the end (${e.message.split('\n')[0]})${SAW}`) : e;
        // drawn again after the page saw the touch: it may have taken that as an order, and a second press could order twice. A page that draws
        // its button again all by itself doesn't get that far: a touch that would land on the new one is held back before the page sees it
        if (touched && await read.kept()) throw late(`the page drew ${on === 'the order button' ? it : on} again as ${opts.key || choose ? the : 'it'} was being ${made}${SAW}`);
        lost = e; continue;
      }
      const r = await open();
      if (r.held && !r.there) touched = true;  // dropped after the way down: the page may have heard the rest
      if (r.late && r.gone) throw late(`the amounts on the page changed just as ${it} had been ${made}, so that may have gone out at another total`);
      if (r.late) throw late(`the amounts on the page changed while ${it} was being ${made}, so the ${opts.key || choose ? 'rest of it' : 'click'} was held back`);
      if (r.held && r.missed && touched) throw late(`the page drew ${on === 'the order button' ? it : on} again as ${opts.key || choose ? the : 'it'} was being ${made}${SAW}`);
      if (r.held && r.again && touched) throw late(`something came over ${on === 'the order button' ? it : on} as it was being ${made}, so it was not ${made} a second time${SAW}`);
      if (r.held && touched) throw late(`the amounts on the page changed just as ${it} was to be ${made}, so ${choose ? 'it' : 'the press'} was held back${SAW}`);
      if ((opts.key || choose) && !r.held) {  // keys go to whatever has the keyboard by then: the page whose total was read must have got it
        for (let i = 0; i < 20 && !touched; i++) await page.waitForTimeout(50);
        if (!touched) throw late(choose ? 'the choice was made, but not seen on the list whose total was read, so it was not held to that total' : 'the key did not reach the page whose total was read, so another page or frame got it');
      }
      if (!r.held) return;
      if (!r.seen) back++;
      if (Date.now() > end) throw none(r.missed ? REDRAWN : 'the amounts on the page kept changing for 30 s');
    }
  };
  // a click or a key with the card in: it may be the press that buys, so it is held to the total like the order button's. l is what is
  // pressed; for a key, HERE is whatever has the keyboard. more: tick: the state a box should get, choose: the option of a list
  const HERE = { waitFor: async () => {}, elementHandle: async () => {
    for (let f = page.mainFrame(); ;) {
      const h = (await f.evaluateHandle(() => { let e = document.activeElement || document.documentElement; while (e.shadowRoot && e.shadowRoot.activeElement) e = e.shadowRoot.activeElement; return e; })).asElement();
      const inner = h && await h.contentFrame(); if (!inner) return h; f = inner;
    }
  } };
  const pressBuy = async (n, l, what, key = '', first = false, more = {}) => {
    for (let i = 0; ; i++) {
      const read = await pin(l, first); if (!read.btn && i < 2) { await l.waitFor({ timeout: 30000 }); continue; }
      if (!read.btn) throw new Stop(`step ${n + 1}: ${what} could not be held to press it. Nothing pressed` + (maybe() ? '. ' + MAYBE : ''));
      try { await pressHeld(read, l, { max: maxC, currency, key, ...more }); return; }
      catch (e) { if ((e.unpressed || e.late) && maybe()) e.message += '. ' + MAYBE; if (e instanceof Stop || await read.kept()) throw e;
        if (touched) throw new Stop(`the page changed to another one after it had seen ${more.choose != null ? 'part of the choice' : `the press of ${key ? 'the key' : more.tick != null ? 'the box' : 'its button'}`}` + (maybe() ? '. ' + MAYBE : ''));
        if (i === 2) throw e; }  // another page came up before the press: its own button, its own total
    }
  };
  // what check() and uncheck() do, with the press held: a box that is already as wanted isn't touched, and one that doesn't change stops the run
  const tickHeld = async (n, l, want, what) => {
    if (await l.isChecked({ timeout: 30000 }) === want) return;
    await pressBuy(n, l, what, '', fromCard(n), { tick: want });
    for (let i = 0; await l.isChecked({ timeout: 1000 }).catch(() => want) !== want; i++) {
      if (i === 20) throw new Stop(`step ${n + 1}: the box didn't change when it was pressed` + (maybe() ? '. ' + MAYBE : ''));
      await page.waitForTimeout(100);
    }
  };
  const buys = (c) => !!cardIn && !dry && /[\r\n]/.test(c);  // a typed newline is the Enter key
  const watchCard = async (field) => { if (!home || !numbered) home = { top: await topDoc(), fields: [], after: cardIn.after || 0 }; home.fields.push(field); };
  const wentOn = async () => {
    if (dry || R || pressed || !cardIn || !numbered || !home) return false;
    // the fields first, the page last: a page replaced between the two looks is then a page that went on, never only a frame of it
    const alive = await Promise.all(home.fields.map(same)), top = await same(home.top);
    const own = home.goto || (cardIn.after || 0) !== home.after;  // the run opened a page or pressed something since the last look: noted already
    const gone = !top || alive.includes(false);
    if (gone) {
      home.fields = top ? home.fields.filter((_, i) => alive[i]) : []; if (!top) home.top = await topDoc();
      if (!own) {
        leftAlone();
        // only a frame went on, on a page that shows its order button all along: seeing the button proves nothing then
        const pl = top && steps.slice(now).find((x) => 'place' in x);
        if (pl && await (pl.in == null ? [] : [].concat(pl.in)).reduce((f, sel) => f.frameLocator(sel), page).locator(pl.place).first().isVisible().catch(() => true)) mark({ unsure: true });
      }
    }
    home.after = cardIn.after || 0; home.goto = false;
    return gone;
  };
  // after the order button the same thing may be the bank's page: exit 6, as below
  const stay = (n) => { if (away) throw new Stop(`${away}: stopped at step ${n + 1}${pressed ? '. That may be the bank\'s check, the person\'s step: do not answer it, cancel or run again' : maybe() ? '. ' + MAYBE : ', nothing ordered'}`, pressed ? 6 : 4); };
  // a boxed order at the button: the cart is exactly the order, and the page doesn't already show what only an order's page shows
  const boxedNo = async () => !R ? null : cartNo(await cartRows(page, R.cart), R.want)
    || (await page.locator(R.confirm).first().isVisible().catch(() => false) ? 'the page already shows the shop\'s order confirmation' : null);
  // a dry run at an order button: why the step isn't done, or null
  const DRYNO = (w) => `the order button (${clean(String(w).slice(0, 80))})`, DRYWHY = 'a dry run never presses it: name it in a place step, where the dry run ends';
  const heldBack = (n) => { if (heldBtn) throw new Stop(`step ${n} sent a press to ${DRYNO(heldBtn)}, held back before the page got it: ${DRYWHY}. Nothing ordered`); };
  // the buttons the next place step's selector finds on the page now, each one handed to the page's own lock
  const placeBtns = async (n) => {
    const pl = steps.slice(n).find((x) => 'place' in x); if (!pl) return [];
    const l = (pl.in == null ? [] : [].concat(pl.in)).reduce((f, sel) => f.frameLocator(sel), page).locator(pl.place);
    await l.first().waitFor({ state: 'attached', timeout: 400 }).catch(() => {});
    const all = await l.elementHandles().catch(() => []); if (!dry) return all;  // only a dry run locks them
    const locked = await Promise.all(all.map((b) => b.evaluate((e, k) => !!(window[k] && window[k](e)), holdKey).catch(() => true)));
    if (locked.includes(false)) throw new Stop(`step ${n + 1}: the order button could not be locked, so a dry run goes no further. Nothing pressed`);
    return all;
  };
  const TEXTBOX = (e) => e.localName === 'textarea' || e.isContentEditable || (e.localName === 'input' && !/^(?:button|submit|image|reset|checkbox|radio|range|file|color)$/.test(e.type));
  const NAMED = 'the one the place step names';
  // is e the button b, in it, or around it (through shadow roots)
  const TOUCHES = (e, b) => { const up = (x, y) => { for (let n = x; n; n = n.parentNode || n.host) if (n === y) return true; return false; }; return up(e, b) || up(b, e); };
  const placeIs = async (n, s, loc) => {  // does this click land on the button the place step names?
    for (const b of await placeBtns(n)) if (await loc(s.click).evaluate(TOUCHES, b, { timeout: 2000 }).catch(() => false)) return true;
    return false;
  };
  const orderPress = async (n, s, kind, loc) => {
    const btns = await placeBtns(n), sel = kind === 'press' ? s.on : s[kind], typed = kind === 'fill' || kind === 'type';
    if (typed && !(await loc(sel).evaluate(TEXTBOX, null, { timeout: 30000 }).catch(() => false)))
      throw new Stop(`step ${n + 1} types into something that isn't a text field: ${dry ? 'a dry run' : 'this run'} types only into those, since a key can press a button. Name the field itself. Nothing typed`);
    if (sel && !typed) {
      let w = await loc(sel).evaluate(ORDERAT, ORDER.source, { timeout: 30000 }).catch(() => 'a button that could not be read');
      for (const b of w ? [] : btns) if (await loc(sel).evaluate(TOUCHES, b, { timeout: 2000 }).catch(() => false)) w = NAMED;  // another frame's can't be compared, and can't be in it
      if (w) return DRYNO(w);
    }
    if (typed ? !/[\r\n]/.test(String(s.value)) : kind !== 'press' || CALMKEY.test(s.press || '')) return null;
    // Enter and Space go wherever the page sends them: not while an order button shows, in any frame
    let w = '';
    for (const b of btns) if (await b.isVisible().catch(() => true)) w = NAMED;
    for (const f of w ? [] : page.frames()) w = w || await f.locator('html').first().evaluate(ORDERAT, [ORDER.source, 'any'], { timeout: 2000 }).catch(() => '');
    return w ? `a key with ${DRYNO(w)} on the page` : null;
  };
  // paying a buy with a coupon: the total alone could be another coupon's, so the approved one must be on the page too
  const judged = (text, opts) => judge(text, opts) || (coupon && opts.total === maxC ? couponNo(text, coupon) : null);
  const check = async (opts) => {  // the total check reads twice, 700 ms apart: a total that is still changing isn't trusted
    const r1 = judge(await pageText(page), opts); if (r1) return r1;
    await page.waitForTimeout(700); return judged(await pageText(page), opts);
  };
  // why the page on the screen is no longer the shop's, or null; a page on its way to another one is read again once it is there
  const takenNow = async () => {
    for (let i = 0; i < 20; i++) {
      const r = await page.evaluate(HEADS).catch(() => null); if (r) return taken(...r);
      await page.waitForTimeout(250);
    }
    return 'the page\'s title could not be read';
  };
  const uncovered = (el) => el.evaluate((e) => {
    e.scrollIntoViewIfNeeded?.();
    const r = [...e.getClientRects()].find((x) => x.width && x.height); if (!r) return false;
    const t = e.getRootNode().elementFromPoint(r.x + r.width / 2, r.y + r.height / 2);
    for (let x = t; x; x = x.assignedSlot || x.parentNode || x.host) if (x === e) return true;  // e or anything drawn in it
    return !!t && (t.closest('label')?.control === e || t.contains(e) && t.closest('button,a,label') === t);
  }, null, { timeout: 1000 }).catch(() => false);
  // moves a button to the middle of the screen, out from under a bar fixed to the top or bottom edge. scrollIntoViewIfNeeded leaves one
  // alone that is on screen but under such a bar, and one too tall for the screen
  const centre = (el) => el.evaluate((e) => e.scrollIntoView({ block: 'center', inline: 'nearest', behavior: 'instant' }), null, { timeout: 1000 }).catch(() => {});
  // an order button a person could press now: shown, on and not covered, by the page around its frame either. It only looks: no trial
  // click, because that sends the shop's page real mouse events
  const live = async (s, ms) => {
    const fr = s.in == null ? [] : [].concat(s.in), el = fr.reduce((f, sel) => f.frameLocator(sel), page).locator(s.place).first();
    const clear = async () => {
      if (!await uncovered(el)) return false;
      const b = fr.length ? await el.boundingBox({ timeout: 1000 }).catch(() => null) : null;
      return !fr.length || !!b && page.locator(fr[0]).first().evaluate((f, [x, y]) => f.getRootNode().elementFromPoint(x, y) === f,
        [b.x + b.width / 2, b.y + b.height / 2], { timeout: 1000 }).catch(() => false);
    };
    for (const end = Date.now() + ms; ; await page.waitForTimeout(200)) {
      if (await el.isVisible().catch(() => false) && await el.isEnabled({ timeout: 1000 }).catch(() => false)) {
        if (await clear()) return true;
        await centre(el); if (await clear()) return true;
      }
      if (Date.now() >= end) return false;
    }
  };
  // the order button's press was held back, and the page said it saw none of it: the line that says "ordered" is taken back, so that nobody has to
  // look at the shop. Only when nothing else may have ordered either. Since the total was read (was) and for 3 s from now, no page sent or
  // opened anything and no window or frame came up; the page is still the same one, asks for no bank check, and shows its order button, on
  // and not covered. True once both notes are written; until then the buy counts as ordered
  const takeBack = async (read, s, was) => {
    pressed = false;
    try {
      await page.waitForTimeout(3000);
      const same = !away && await settled() && !(await wentOn()) && await live(s, 5000) && !tds(await pageText(page), await frameUrls()) && !newFrame(await frameUrls(), was.frames) && await read.kept();
      if (same && !away && !maybe() && popups.length === was.pops && posts === was.posts) {  // nothing waits between this look and the line
        if (ledger) addLine(ledger, JSON.stringify({ at: new Date().toISOString().replace(/\.\d+Z$/, '+00:00'), ev: 'held', id: buyId, status: 'checkout started' }));
        if (cardIn) mark({ placed: false });
        return true;
      }
    } catch {}
    pressed = true; return false;
  };
  // waits as the step's own action does: a fill for a field it can change, a click for a button that is on, in view and not covered, a
  // select for its option. Typing and keys go to a field as soon as it is there, so those wait for no more than that
  const usable = async (kind, el, opt, month) => {
    await el.waitFor({ state: 'attached', timeout: 30000 });
    if (kind === 'type' || kind === 'press') return;
    let on = false;
    for (const end = Date.now() + 30000; Date.now() < end; await page.waitForTimeout(100)) {
      if ((kind === 'check' || kind === 'uncheck') && await el.isChecked({ timeout: 1000 }).catch(() => null) === (kind === 'check')) return;
      on = await el.isVisible().catch(() => false) && await el.isEnabled({ timeout: 1000 }).catch(() => false);
      if (on && kind === 'fill') on = await el.isEditable({ timeout: 1000 }).catch((e) => !/timeout/i.test(e.message));
      if (on && kind === 'select') {  // opt: the forms the option may have; the one the list has is returned. month: of the card's expiry
        const list = month && await el.evaluate((e) => { const x = e.matches('select') ? e : e.closest('label')?.control || e; return x.options ? { lang: x.closest('[lang]')?.lang || document.documentElement.lang, opts: [...x.options].filter((o) => !o.disabled).map((o) => ({ value: o.value, label: o.label })) } : null; }, null, { timeout: 1000 }).catch(() => ({ opts: [] }));
        const has = list ? monthOption(list.opts, month, list.lang) : await el.evaluate((e, vs) => { const x = e.matches('select') ? e : e.closest('label')?.control || e; return x.options ? vs.find((v) => [...x.options].some((o) => [o.value, o.label, o.text.trim()].includes(v))) ?? null : vs[0]; }, opt, { timeout: 1000 }).catch(() => null);
        if (has != null) return has; on = false;
      }
      if (!on) continue;
      if (kind === 'fill') return;
      if (await uncovered(el)) return;
      await centre(el);
    }
    // on but covered all that time: the click says what covers it. Off or hidden: it could only wait for another page
    if (!on) throw new Error(`the step's ${kind === 'fill' ? 'field' : kind === 'select' ? 'list or its option' : 'button or box'} was hidden or switched off for 30 s` + (month ? ', or no option in it was surely the month the card expires in' : ''));
  };
  // Types into a field one key at a time, on the page and in the frame it started in. Keys go to whatever page is showing, so before each
  // one after the first both must still be there and still the shop's; if not, the rest isn't typed. The keyboard may move on to the next
  // box of the same page, as it does in a card number split in four. Returns why it stopped, or null
  const typeHere = async (el, text, start = () => {}, last = () => {}) => {  // called just before the first key, and just before the last
    const [first, ...rest] = [...text]; let top, h;
    for (let i = 0; ; i++) {
      top = await page.evaluateHandle(() => document); h = await el.elementHandle({ timeout: 30000 });
      const no = await takenNow(); if (no) return no;
      try { if (first === undefined) await h.focus(); else { start(); await (buys(first) ? pressBuy(now, el, 'the field', 'Enter') : h.type(first, { delay: 40 })); } break; }  // a field drawn again before its first key: find it again. Not after a Stop, which also names the field that was gone: the page may have seen that key
      catch (e) { if (i >= 5 || e instanceof Stop || !/not attached/i.test(e.message)) throw e; }
    }
    for (const [i, c] of rest.entries()) {
      if (!(await same(top)) || !(await same(h))) return await takenNow() || 'the page changed to another one';
      const no = await takenNow(); if (no) return no;
      if (i === rest.length - 1) last();
      await (buys(c) ? pressBuy(now, HERE, 'the field', 'Enter') : page.keyboard.type(c, { delay: 40 }));
    }
    return null;
  };
  let now = 0;
  try {
    for (const [n, s] of steps.entries()) {
      now = n; await wentOn(); stay(n); heldBack(n); const wasIn = withCard(); let option;
      if (dry && cartPage(page.url())) for (const w of await stockNow()) stockSeen.add(w);  // the page the last step left
      const ins = s.in == null ? [] : [].concat(s.in);
      const at = ins.reduce((f, sel) => f.frameLocator(sel), page), loc = (sel) => at.locator(sel).first();
      const label = Object.entries(s).map(([k, v]) => `${k}=${typeof v === 'string' && /^\$(card|contact)\./.test(v) ? v : clean(JSON.stringify(v), card)}`).join(' ');
      console.log(`step ${n + 1}: ${label}`);
      const kind = KNOWN.find((x) => x in s), val = s.value, isCard = typeof val === 'string' && val.startsWith('$card.');
      if (ACTIVE.includes(kind)) {
        // act only on the approved merchant's https page (its card iframes may be on any host); after a link or a redirect off it, stop
        if (!ok(page.url())) throw new Stop(`the page is now ${clean(hostOf(page.url()) || page.url(), card)}, not https on ${R ? 'the shop\'s hosts' : allow}: stopped before step ${n + 1}`);
        // with the card in, every press may be the one that buys: check the totals before it, not only at the place step
        if (cardIn && presses(kind, s) && tds(await pageText(page), await frameUrls()))
          throw new Stop(`a 3-D Secure or bank check is on the page before step ${n + 1}: that is the person's step. Stop and ask the person; nothing pressed`, 6);
        if (withCard() && kind !== 'place' && presses(kind, s)) { const bad = await check({ max: maxC, currency }); if (bad) throw new Stop(`${bad}: stopped before step ${n + 1}, nothing pressed`); }
        // never save the card, add balance or buy a coupon: read what the element says before a click or a tick
        // a box ticked by a press, a page load or a fill (Link's "save my info" can come pre-ticked once the email is typed): the next
        // press must be the uncheck that clears it; the place step has its own check below
        if (kind !== 'uncheck' && kind !== 'place' && presses(kind, s) && (await savedBoxes(page)))
          throw new Stop(ticked ? `step ${ticked} left a save-card box ticked and step ${n + 1} is not an uncheck: a run never saves the card. Nothing pressed`
            : `a save-card box is ticked before step ${n + 1}, which is not an uncheck: a run never saves the card; untick it first. Nothing pressed`);
        const target = kind === 'press' ? s.on : ['click', 'check', 'select'].includes(kind) ? s[kind] : null;
        if (target) {
          const el = loc(target), said = await el.waitFor({ state: 'attached', timeout: 30000 }).then(() => el.evaluate(SAYS), () => '');
          // a check, a box, its label or a short button ("Save card"); not a big container that only holds such a box somewhere
          const small = kind === 'check' || kind === 'select' || await el.evaluate((e) => /checkbox|switch|radio/.test(e.type || e.getAttribute('role') || '') || e.tagName === 'LABEL'
            || (e.innerText || '').length <= 200).catch(() => true);
          if (SAVECARD.test(said) && small) throw new Stop(`step ${n + 1} would tick a save-card box or save the card: a run never saves the card. Nothing pressed`);
          if (TOPUP.test(said)) throw new Stop(`step ${n + 1} reads like adding balance or buying a coupon (${clean(said.match(TOPUP)[0])}): a run never does. Nothing pressed`);
        }
        if (kind === 'select' && (SAVECARD.test(String(valOf(val))) || TOPUP.test(String(valOf(val)))))
          throw new Stop(`step ${n + 1} chooses ${clean(String(valOf(val)))}, which reads like saving the card or adding balance: a run never does. Nothing chosen`);
      }
      if (s.optional && !(await loc(s[kind]).waitFor({ state: 'visible', timeout: +s.optional > 1 ? Math.min(+s.optional, 30000) : 5000 }).then(() => true, () => false))) {
        console.log('  optional: not on the page, skipped'); continue;
      }
      if (dry && kind !== 'place' && ACTIVE.includes(kind)) {
        const w = await orderPress(n, s, kind, loc);
        if (w) throw new Stop(`step ${n + 1} would press ${w}: ${DRYWHY}. Nothing pressed`);
      }
      if (submitAt > n && ACTIVE.includes(kind)) {  // before the one press this run is for, nothing may press an order button
        const w = await orderPress(n, s, kind, loc);
        if (w) throw new Stop(`step ${n + 1} would press ${w}: a run without the card presses it once, as its last step. Nothing pressed`);
      }
      // paying a buy with a coupon: until the card is typed nothing presses an order button, or a second order could go in with nothing
      // checked. One plain click may say just "Pay": it opens the payment page of the order run 1 made, with no saved card in sight
      if (coupon && submitAt < 0 && !cardIn && kind !== 'place' && ACTIVE.includes(kind)) {
        const w = await orderPress(n, s, kind, loc), only = ': only the run without the card makes the order. Nothing pressed';
        const opens = w && kind === 'click' && !payOpened && existsSync(sent) && !(await placeIs(n, s, loc)) && !(await loc(s.click).evaluate(ORDERAT, MAKES.source, { timeout: 2000 }).catch(() => 'unread'));
        if (w && !opens) throw new Stop(`step ${n + 1} would press ${w}${only}`);
        if (opens) { const no = wallet(await pageText(page), 'no-card'); if (no) throw new Stop(no); payOpened = true; }
      }
      // the last look before anything is typed or pressed. First the wait the step itself would do: its field or button may be on a page the
      // last click is still opening, and that page is the one to read (the place step waits for its own button, and looks again there)
      if (ACTIVE.includes(kind)) {
        const on = kind === 'press' ? s.on : kind === 'place' ? null : s[kind];
        if (on) option = await usable(kind, loc(on), kind === 'select' ? formsOf(val) : [], kind === 'select' && val === '$card.exp_month' ? +valOf(val) : 0);
        const no = await takenNow();
        if (no) throw new Stop(`${no}: stopped before step ${n + 1}, nothing typed or pressed in it` + (maybe() ? '. ' + MAYBE : ''));
      }
      // a press that ticks a save-card box on its own (a label, a toggle drawn with classes, a script) is caught right after it
      const ticksBefore = presses(kind, s) && kind !== 'place' ? await savedBoxes(page) : null;
      // a press while the order button already shows may be the one that orders (the button itself, its wrapper, a second button of the
      // form, Enter), and the button can still be there afterwards: seeing it again proves nothing then
      if (cardIn && !cardIn.unsure && kind !== 'place' && presses(kind, s)) {
        const key = kind === 'fill' || kind === 'type' || /enter|return|space|^[ \r\n]$/i.test(s.press || '');
        const pl = steps.slice(n).find((x) => 'place' in x);
        const btn = pl && await (pl.in == null ? [] : [].concat(pl.in)).reduce((f, sel) => f.frameLocator(sel), page).locator(pl.place).first().elementHandle({ timeout: 500 }).catch(() => null);
        const there = kind === 'click' && btn && (await btn.isVisible().catch(() => true) ||
          await loc(s.click).evaluate((e, x) => e === x || x.contains(e) || e.contains(x), btn, { timeout: 2000 }).catch(() => false));
        if (key || there) mark({ unsure: true });
      }
      // at_button: no press since the card can have ordered it, because the order button is still there (the place step looks)
      if (cardIn && presses(kind, s)) {
        mark({ after: (cardIn.after || 0) + 1, at_button: kind === 'place' && !!(cardIn.at_button || !cardIn.after && !cardIn.typed) });
        if (kind !== 'place' && MAYBE === TYPED) MAYBE = PRESSED;
      }
      if (home && kind === 'place') home.after = cardIn.after;  // counted, but nothing is pressed yet: a page that leaves during its wait went by itself
      // --shop: nothing is pressed or typed outside the shop's own frames and its payment host's; the field checked is the one typed into
      const hit = kind === 'press' ? s.on : ['click', 'fill', 'type', 'select', 'check', 'uncheck'].includes(kind) ? s[kind] : null;
      const held = R && hit ? await loc(hit).elementHandle({ timeout: 30000 }) : null;
      if (held) { const no = await fieldNo(held, val, R); if (no) throw new Stop(`step ${n + 1}: ${no}: nothing typed or pressed` + (maybe() ? '. ' + MAYBE : '')); }
      if (isCard && (kind === 'fill' || kind === 'type')) {
        const el = held || loc(s[kind]); if (!held) await el.waitFor({ state: 'attached', timeout: 30000 });
        let masked = false;
        for (let i = 0; i < 20 && !masked; i++) {
          masked = await el.evaluate((e) => (e instanceof HTMLInputElement && e.type === 'password') ||
            ((e instanceof HTMLInputElement || e instanceof HTMLTextAreaElement || e.isContentEditable) && getComputedStyle(e).webkitTextSecurity === 'disc'));
          if (!masked) await page.waitForTimeout(100);
        }
        if (dry) {  // record what the field is; a field the mask misses is a finding here, where a real run would stop
          const what = await el.evaluate((e) => ({ tag: e.tagName.toLowerCase(), type: e.getAttribute('type') || '', autocomplete: e.getAttribute('autocomplete') || '' }));
          const fr = await el.evaluate(() => location.origin), top = new URL(page.url()).origin;
          cardFields.push({ step: n + 1, token: s.value, selector: clean(s[kind]), masked, ...what, frame: clean(fr), cross_origin: fr !== top });
          console.log(`  dry: ${s.value} field is ${masked ? 'masked' : 'NOT masked (a real run stops here)'}, a ${what.tag}${fr !== top ? ' in a cross-origin frame (' + clean(hostOf(fr)) + ')' : ''}`);
          if (SECRET.test(val)) { rehearse = !!maxC; await page.waitForTimeout(300); continue; }  // the card's own fields: nothing typed
        } else if (!masked) throw new Stop(`step ${n + 1}: ${clean(s[kind], card)} is not a text field the mask covers, so the card value would show: nothing typed`);
        if (coupon && !cardIn) {  // the total and the coupon, before the card is typed: when they don't fit, the buy is canceled with its card unused
          const bad = await check({ max: maxC, total: maxC, currency }); if (bad) throw new Stop(`${bad}: the card was not typed, nothing pressed`);
        }
        const no = await takenNow(); if (no) throw new Stop(`${no}: stopped before step ${n + 1}, nothing typed in it` + (maybe() ? '. ' + MAYBE : ''));  // the waits above take a while
        if (!cardIn) mark({ at: new Date().toISOString(), after: 0 });
        if (!dry && !R) await watchCard(await el.elementHandle({ timeout: 30000 }));
      }
      // the keyboard goes to another field: the one before it is left first, held to the total
      if (wasIn && (kind === 'fill' || kind === 'type')) {
        const bad = await leave({ to: held || loc(s[kind]) });
        if (bad) throw new Stop(`${bad}: stopped before step ${n + 1}, nothing typed in it` + (maybe() ? '. ' + MAYBE : ''));
      }
      if ('goto' in s) {
        if (home) home.goto = true;
        const res = await page.goto(s.goto, { waitUntil: 'domcontentloaded' });  // null when only the #part changed
        await page.waitForTimeout(300);
        const [title, text] = await page.evaluate(() => [document.title, document.body ? document.body.innerText : '']).catch(() => ['', '']);
        const no = refusal(res ? res.status() : 0, title, text);
        if (no) throw new Stop(`${no}: stopped at step ${n + 1}. Don't try to get past it`);
        const gone = await takenNow(); if (gone) throw new Stop(`${gone}: stopped at step ${n + 1}, nothing typed`);
      }
      else if (held && (kind === 'fill' || kind === 'type')) {
        if (kind === 'fill') await held.fill(isCard ? '' : valOf(val));
        // one character at a time, looking each time that the field is still the shop's and that it took the last one: a page that keeps
        // moving the keyboard to a field of its own gets one digit at most. From the number's first digit on the page may order by itself
        // (a script, a form that sends itself; the last digit can be worked out from the others), whatever it shows, so a run that stops
        // after that is one the owner looks at
        const whole = valOf(val), halt = (no) => { throw new Stop(`step ${n + 1}: ${no}: stopped while typing` + (maybe() ? '. ' + MAYBE : ', nothing ordered')); };
        if (kind === 'type' || isCard) for (const [i, c] of [...whole].entries()) {
          stay(n); const no = await fieldNo(held, val, R); if (no) halt(no);
          if (val === '$card.number' && i === 0) mark({ after: (cardIn.after || 0) + 1, at_button: false });
          const had = isCard ? await digitsIn(held) : '';
          await (buys(c) ? pressBuy(n, { waitFor: async () => {}, elementHandle: async () => held }, 'the field', 'Enter') : held.type(c, { timeout: 10000 })); await page.waitForTimeout(40);
          if (isCard && /\d/.test(c) && !(await tookDigit(page, held, had, c))) halt('the field didn\'t take what was typed into it');
        }
      }
      else if ('read' in s) {  // the end of a quote: what the shop asks for exactly this cart. Anything that doesn't add up is no quote
        // (a real run reads here too, before the card: a cart or total that changed stops it while nothing can have been ordered)
        const bad = await check(dry ? { max: Infinity, currency } : { max: maxC, total: cents(max), currency }) || await boxedNo();
        if (bad) throw new Stop(bad + (dry ? ': no quote' : ': the card was not typed, the order was not placed'));
        quote = await sumsOf(page, R, currency);
        console.log(`  read: ${quote.lines.length} lines, total ${quote.total}`);
      }
      else if (n === submitAt) {
        const end = ': the order button was not pressed';
        if (!(await loc(s.click).evaluate(ORDERAT, ORDER.source, { timeout: 30000 }).catch(() => ''))) throw new Stop(`step ${n + 1}: ${clean(s.click)} doesn't read as an order button${end}`);
        const read = await pin(loc(s.click), true, before), cart = await cartOf(read), bad = await check({ max: before, total: before, currency }), text = await pageText(page), no = wallet(text, 'no-card');
        if (bad) throw new Stop(`${bad} (the approved total plus the coupon)${end}`);
        if (!totals(text).length) throw new Stop(`the page has no labelled total to check against ${(before / 100).toFixed(2)}${end}`);
        if (no) throw new Stop(no);
        if (n === walkAt && notWalked(cart, before)) throw new Stop(WALKED + end);
        const gone = await takenNow(); if (gone) throw new Stop(gone + end);
        if (!(await read.kept())) throw new Stop(`the page changed to another one after its total was read${end}`);
        stay(n);
        writeFileSync(sent, JSON.stringify({ at: new Date().toISOString(), total: (before / 100).toFixed(2) }) + '\n', { mode: 0o600, flush: true }); syncDir(out);
        try { await pressHeld(read, loc(s.click), { max: before, total: before, currency, cart }); }
        catch (e) {
          if (e.late) throw new Stop(`${e.message}. An unpaid order may still have been made: look at the orders at the shop, then ` + CMD + ' buy cancel');
          if (await read.kept()) { if (e.unpressed) e.message += ': cancel the buy (' + CMD + ' buy cancel), then ask again'; throw e; }
          throw new Stop('the page changed to another one just as its order button was to be pressed. Nothing was pressed on the new page, but an unpaid order may have been made on the old one: look at the orders at the shop, then ' + CMD + ' buy cancel');
        }
        if (n === walkAt) noteCart();
      }
      else if ('click' in s && n === walkAt && notWalked(await cartWhen(loc(s.click), (c) => !notWalked(c)))) throw new Stop(`${WALKED}: stopped before step ${n + 1}, nothing pressed` + (maybe() ? '. ' + MAYBE : `. Look at the cart, cancel the buy (${CMD} buy cancel), practise again and ask again`));
      else if ('click' in s && withCard()) await pressBuy(n, loc(s.click), clean(s.click, card), '', fromCard(n));
      else if ('click' in s) { await loc(s.click).click(); if (n === walkAt) noteCart(); }
      else if ('fill' in s) {
        if (val === '$card.number' && cardIn) {  // a fill puts it in whole: a field that takes nothing stops here, with nothing in it
          const h = await loc(s.fill).elementHandle({ timeout: 30000 }); for (const x of ['visible', 'editable']) await h.waitForElementState(x, { timeout: 30000 });
          wholeIn();
        }
        await loc(s.fill).fill(valOf(val));
      }
      else if ('type' in s) {
        const no = await typeHere(loc(s.type), String(valOf(val)), ...(val === '$card.number' && cardIn ? [begunIn, wholeIn] : []));
        if (no) {
          if (cardIn && numbered && !(await wentOn())) leftAlone();
          throw new Stop(`${no}: stopped while typing in step ${n + 1}, the rest was not typed` + (maybe() ? '. ' + MAYBE : ', nothing ordered'));
        }
      }
      else if ('select' in s && withCard()) await pressBuy(n, loc(s.select), clean(s.select, card), '', fromCard(n), { choose: option ?? valOf(val) });
      else if (('check' in s || 'uncheck' in s) && withCard()) await tickHeld(n, loc(s[kind]), kind === 'check', clean(s[kind], card));
      else if ('select' in s) await loc(s.select).selectOption(option ?? valOf(val));
      else if ('check' in s) await loc(s.check).check();
      else if ('uncheck' in s) await loc(s.uncheck).uncheck();
      else if ('wallet' in s) {  // the payment page: no saved card, no balance (stops in a dry run too)
        const bad = wallet(await pageText(page), s.wallet); if (bad) throw new Stop(bad);
        console.log('  wallet: no saved card' + (balances(await pageText(page)).length ? ', balance 0' : ''));
      }
      else if ('press' in s && withCard() && !/^(?:Shift\+)?(?:Tab|Escape)$/.test(s.press)) await pressBuy(n, s.on ? loc(s.on) : HERE, s.on ? clean(s.on, card) : 'the field with the keyboard', s.press);
      else if ('press' in s && withCard()) await leave({ act: () => s.on ? loc(s.on).press(s.press) : page.keyboard.press(s.press) }).then((bad) => { if (bad) throw new Stop(`${bad}: stopped before step ${n + 1}, nothing pressed` + (maybe() ? '. ' + MAYBE : '')); });
      else if ('press' in s) await (s.on ? loc(s.on).press(s.press) : page.keyboard.press(s.press));
      else if ('wait' in s) await page.waitForTimeout(Math.min(+s.wait || 0, 60000));
      else if ('waitFor' in s) await loc(s.waitFor).waitFor({ timeout: 30000 });
      else if ('expect' in s) { if (!(await pageText(page)).includes(s.expect)) throw new Stop(`the page doesn't show ${JSON.stringify(s.expect)}`); }
      else if ('shot' in s) { const p = join(stage, s.shot + '.png'); await page.screenshot({ path: p, fullPage: true }); shots.push(p); if (R && pressed) receipt = p; }
      else if ('place' in s && dry) {  // read the totals, press nothing, and end the dry run here
        // with no --max-total it only reads them (the amount to ask Link for); with one it checks them as a real run would
        const text = await pageText(page), struck = await struckFigures(page), bad = maxC ? await check({ max: maxC, total: cents(s.total ?? max), currency }) : null;
        const found = await loc(s.place).count() > 0, saved = await savedBoxes(page), bank = tds(text, await frameUrls());
        const lines = (c) => JSON.stringify([...c.values()]); let still = 0;  // kept once it has stood still for 3 s: a shop may write its items after its total
        const cart = R || !found ? null : await cartWhen(loc(s.place).first(), (c, was) => (still = was && lines(c) === lines(was) ? still + 1 : 0) >= 6);
        cartKept = cart && ![...cart.values()].includes(null) ? keepCart([...cart.values()], whose) : null;
        if (cartKept) Object.assign(cartKept, { at: pressesAt(s), nth: nthAt(steps, n) });
        const other = walkedCart && found ? notWalked(cart) : null;
        const stop = bad || other || await boxedNo() || (saved ? 'a save-card box is ticked' : null) || (found ? null : 'the order button is not on the page');
        placeCheck = { would_press: maxC ? !stop : null, why: maxC ? stop : 'no --max-total: the totals are only read', totals: totals(text, struck).map((m) => (m.cents / 100).toFixed(2)), shipping: shippings(text, struck),
          ...(lineLabels ? { shipping_lines: namedLines(text, lineLabels) } : {}),
          stock: [...new Set([...stockSeen, ...await stockNow()])],
          ...(R ? {} : { cart_kept: !!cartKept, cart_read: !!cart && ![...cart.values()].includes(null), ...(walkedCart ? { cart_same: !other } : {}) }), button_found: found, save_card_ticked: saved > 0, three_ds_text: bank };
        console.log('  dry: at the order button: ' + (!maxC ? 'totals read (' + (placeCheck.totals.join(' / ') || 'none labelled') + '), shipping read (' + (placeCheck.shipping.join(' / ') || 'none') + ')'
          + (lineLabels ? ', lines read (' + lineLabels.map((l) => l + ': ' + (placeCheck.shipping_lines[l].join(' / ') || 'none')).join('; ') + ')' : '')
          + ', stock words (' + (placeCheck.stock.join(' / ') || 'none') + ')' : stop ? 'a real run would stop: ' + stop : 'the total check passes') + '; nothing pressed');
        break;
      }
      else if ('place' in s) {
        // the button first: a selector that doesn't match stops here with nothing pressed, not on a click timeout after marking it placed
        // (a page that goes on by itself while this waits is waited for again: the button has to be on the page it went to)
        // and a form that sent itself on the card's last key needs a moment to leave: pressing a button that still shows could order twice
        // and one that is greyed out or covered may be a page busy with an order it sent by its own script
        // Then the total and the rest, read on the page that gets the press: if another page came up since, all of it is done again on that one
        const total = cents(s.total ?? max); let read, was, cart;
        for (let again = 0; ; again++) {
          let shows = false, on = false;
          for (let i = 0; i < 5; i++) {
            await leave();
            if (!(await settled())) {
              MAYBE = BUSY; await wentOn(); mark({ at_button: false });
              throw new Stop('the page was still sending something to the shop more than 20 s after the card was typed, so the order button was not pressed. ' + MAYBE);
            }
            shows = await loc(s.place).waitFor({ state: 'visible', timeout: 20000 }).then(() => true, () => false);
            on = shows && await live(s, 20000); read = await pin(loc(s.place));
            if (!(await wentOn())) break;
            shows = on = false;
          }
          if (!on)
            throw new Stop(`the order button (${clean(s.place, card)}) is ${shows ? 'on the page but switched off or covered' : 'not on the page'}. ` +
              (maybe() ? MAYBE : 'The order was not placed.' + (cardIn ? ' The card was typed: cancel the buy (' + CMD + ' buy cancel), then ask again' : '')));
          // the button showed up only after the last press, so no press before it placed the order
          // (not with --shop: such a page isn't trusted to order only by its button)
          if (!R && cardIn && !cardIn.at_button && !cardIn.unsure) mark({ at_button: true });
          was = { posts, pops: popups.length, frames: new Set(await frameUrls()) };
          cart = await cartOf(read);
          if (n === walkAt && notWalked(cart)) cart = await cartWhen(loc(s.place), (c) => !notWalked(c)) || cart;
          const bad = await check({ max: maxC, total, currency });
          let went = await wentOn() || !(await read.kept());
          if (!went) {
            if (bad) throw new Stop(bad + (maybe() ? '. ' + MAYBE : ': the order was not placed. If the cart came out different or higher, cancel it (' + CMD + ' buy cancel) and ask again'));
            const saved = await savedBoxes(page), box = saved ? null : await boxedNo(), gone = await takenNow(), other = await otherCart(cart);  // the button may be on a page that opened during the wait above
            went = await wentOn() || !(await read.kept());
            if (gone) throw new Stop(gone + (maybe() ? '. ' + MAYBE : ': the order was not placed'));
            if (!went && saved) throw new Stop('a save-card box is ticked' + (maybe() ? '. ' + MAYBE : ': the order was not placed') + '. A run never saves the card: untick it (an uncheck step) and run again');
            if (!went && other) throw new Stop(OTHER + (maybe() ? '. ' + MAYBE : ': the order was not placed. Look at the cart, cancel the buy (' + CMD + ' buy cancel) and ask again'));
            const walked = went || n !== walkAt ? null : notWalked(cart);
            if (walked) throw new Stop(walked + (maybe() ? '. ' + MAYBE : ': the order was not placed. Look at the cart, cancel the buy (' + CMD + ' buy cancel), practise again and ask again'));
            if (!went && box) throw new Stop(box + (maybe() ? '. ' + MAYBE : ': the order was not placed'));
          }
          if (!went) break;
          if (cardIn) mark({ at_button: false });  // seen on the page before: it says nothing about this one
          if (again === 2) throw new Stop('the page changed to another one each time its total was read, so the order button was not pressed' + (maybe() ? '. ' + MAYBE : ': the order was not placed'));
        }
        stay(n);
        // on the books before the press, never after: from this line on nobody cancels the buy or runs it again. If it can't be written, nothing is pressed
        if (!dry && ledger) {
          try { addLine(ledger, JSON.stringify({ at: new Date().toISOString().replace(/\.\d+Z$/, '+00:00'), ev: 'pressing', id: buyId, status: 'ordered, not confirmed' })); }
          catch (e) { throw new Stop('the buy ledger could not be written (' + (e.code || 'error') + '): nothing pressed' + (maybe() ? '. ' + MAYBE : ', the order was not placed')); }
        }
        pressed = true;
        if (cardIn) mark({ placed: true });
        const pops = popups.length, framesBefore = new Set((await frameUrls()).filter((u) => !ok(u)));
        try { await pressHeld(read, loc(s.place), { max: maxC, total, currency, cart }); }
        catch (e) { if (e.unpressed && e.unseen) e.undone = await takeBack(read, s, was); throw e; }
        // a bank's 3-D Secure challenge within 20 s, in the page, a frame, a new window or a redirect to another host: the person's
        // step, never the agent's
        for (let i = 0, looks = bankLooks(R ? [...R.hosts, ...(R.pay_host ? [R.pay_host] : [])] : [allow]); i < looks; i++) {
          await page.waitForTimeout(500);
          const text = await pageText(page), urls = await frameUrls();
          const fresh = newFrame(urls, framesBefore);
          const gone = !ok(page.url()) ? 'the page went to ' + clean(hostOf(page.url()) || 'another site', card) : popups.length > pops ? 'a new window opened'
            : fresh ? 'a frame from ' + clean(hostOf(fresh) || 'another site', card) + ' showed' : '';
          if (gone || tds(text, urls))
            throw new Stop(`${gone || 'a 3-D Secure or bank check showed'} after the order button: that may be the bank's check, the person's step. Stop and ask the person; do not answer it, cancel or run again`, 6);
        }
        // the charge the page reports afterwards: above the approved amount is a breach to report, with the recording kept
        const after = judge(await pageText(page), { max: maxC, currency });
        if (after) throw new Stop('after the order button ' + after + '. The order may be charged more than approved: check the order and say so in the thread', 5);
      }
      if (isCard) typedAt = Date.now();
      await page.waitForTimeout(300);  // let each step reach a frame
      heldBack(n + 1); await wentOn();
      if (rehearse && wasIn && kind !== 'place' && presses(kind, s)) { rehearsed.push(n + 1); console.log(`  dry: held to ${(maxC / 100).toFixed(2)} as with a card in, and it went through`); }
      // a box this step ticked (or a page it opened with the box pre-ticked): the next acting step must be the uncheck that clears it
      if (ticksBefore != null && (await savedBoxes(page)) > ticksBefore) { ticked = n + 1; console.log('  a save-card box is ticked now: the next acting step must untick it'); }
      else if (ticked && kind === 'uncheck' && !(await savedBoxes(page))) ticked = 0;
      stay(n);
    }
    if (R && pressed) {  // what the shop's own confirmation page says it charged: one labelled total, else unknown
      const t = [...new Set(totals(await pageText(page), await struckFigures(page)).map((m) => m.cents))];
      stay(now);
      if (t.length === 1) charged = (t[0] / 100).toFixed(2);
    }
  } catch (e) {
    await wentOn().catch(() => {}); await look().catch(() => {});
    if (e instanceof Stop && cardIn && cardIn.typed && !maybe()) e.message = e.message.replace('. ' + TYPED, ', nothing ordered');  // look() saw the button
    if (away && !(e instanceof Stop)) try { stay(now); } catch (w) { e = w; }  // a step that failed because the page had left: say that
    // or because the page went on by itself with the card in it
    if (R && !pressed && maybe() && !(e instanceof Stop)) e = new Stop(`step ${now + 1}: ${e.message.split('\n')[0].replace(/\.$/, '')}. ${MAYBE}`);
    // the same outside --shop: the next field never came, or the page left just as another stop was being put into words
    if (cardIn && (cardIn.left || cardIn.begun && !cardIn.typed || MAYBE === TYPED || MAYBE === BUSY) && !pressed && maybe() && !(e instanceof Stop && (e.code !== 4 || e.message.includes(MAYBE))))
      e = new Stop((e instanceof Stop ? e.message.replace(/(?:, nothing ordered|[:.,] [Tt]he order was not placed.*)$/s, '') : `step ${now + 1}: ${e.message.split('\n')[0].replace(/\.$/, '')}`) + '. ' + MAYBE);
    code = e instanceof Stop ? e.code : 4; why = clean(e instanceof Stop ? e.message : e.message.split('\n')[0], card);
    // a stop after the order button was pressed: the order may exist, and a cancel would only hide it
    if (e.undone) why += '. The buy is no longer written down as ordered: cancel it (' + CMD + ' buy cancel), then ask again';
    else if (pressed && e.unpressed) why += '. The buy was written down as ordered just before that: the owner looks at the shop and closes it (' + CMD + ' buy checked)';
    else if (pressed && code === 4) why += '. The order button WAS pressed, so the order may be placed: do not cancel it or run it again; the owner looks at the shop and closes it (' + CMD + ' buy checked)';
  }
  if (dry) try {  // what the last page is made of: which frames are cross-origin, canvas-drawn fields, payment fields' autocomplete
    const top = new URL(page.url()).origin; survey = [];
    for (const f of page.frames()) {
      let o = ''; try { o = new URL(f.url()).origin; } catch {}
      const r = await f.evaluate(() => {
        const pay = /card|cc-|cvc|cvv|csc|expir|exp-|security.?code/i;
        return { canvases: document.querySelectorAll('canvas').length, fields: [...document.querySelectorAll('input, select, textarea')]
          .filter((e) => pay.test([e.name, e.id, e.getAttribute('autocomplete'), e.getAttribute('aria-label'), e.getAttribute('placeholder')].join(' ')))
          .map((e) => ({ tag: e.tagName.toLowerCase(), type: e.getAttribute('type') || '', name: e.name || '', id: e.id || '', autocomplete: e.getAttribute('autocomplete') || '' })) };
      }).catch(() => null);
      survey.push({ frame: clean(hostOf(f.url()) || f.url().slice(0, 40)), cross_origin: o !== top, ...(r || { unreadable: true }) });
    }
  } catch (e) { survey = [{ error: clean(e.message.split('\n')[0]) }]; }
  proxy?.close();
  const files = []; let still = null;
  try {
    await page.waitForTimeout(800);
    // on a loaded machine the screencast can miss a static page's only paint (a 1 s all-white video, nothing for the OCR to read),
    // so a still of the last page is scanned too; it stays in the staging dir and is never kept
    try { still = join(stage, 'last-page.png'); await page.screenshot({ path: still }); } catch { still = null; }
    const vids = [page, ...popups].map((p) => p.video());
    await ctx.close(); await browser.close();
    for (const [i, v] of vids.entries()) if (v) { const f = join(stage, i ? `popup-${i}.webm` : 'checkout.webm'); renameSync(await v.path(), f); files.push(f); }
    files.push(...shots);
  } catch (e) { wipe(); die('the recording failed (' + clean(e.message.split('\n')[0], card) + '); nothing is kept' + (code ? '. Before that: ' + why : ''), 1); }
  let r;
  try { r = await scan(still ? [...files, still] : files, card, seen); } catch (e) { wipe(); die('the OCR check failed (' + clean(e.message.split('\n')[0], card) + '): the unscanned recording is deleted' + (code ? '. Before that: ' + why : ''), 1); }
  if (r.hits.length) {
    wipe();
    die(`a card number showed in ${r.hits.map((f) => basename(f)).join(', ')}: the recording and screenshots are deleted. Do not post any of it; say so in the thread.` + (r.own.length ? ` This card's own number was in ${r.own.map((f) => basename(f)).join(', ')}.` : card ? " Neither the first nor the last 12 digits of this card were read whole: it may be this card misread, or something else." : '') + (code ? ' Before that: ' + why : ''), 3);
  }
  if (r.contact.length) {
    wipe();
    die(`the person's contact details (email, phone, name or street) showed in ${r.contact.map((f) => basename(f)).join(', ')}: the recording and screenshots are deleted. Do not post any of it; say so in the thread.` + (code ? ' Before that: ' + why : ''), 3);
  }
  const kept = files.map((f) => { const to = join(out, basename(f)); renameSync(f, to); return to; }); wipe();
  if (cartKept && !code) writeFileSync(join(out, 'cart.json'), JSON.stringify(cartKept) + '\n', { mode: 0o600 });
  console.log(JSON.stringify({ recording: kept[0], popups: kept.filter((f) => basename(f).startsWith('popup-')), shots: kept.filter((f) => f.endsWith('.png')),
    frames_scanned: r.frames, ...r.reread, card_number_seen: false, contact_seen: false, stopped: code ? why : null, ...(R && !dry ? { receipt: receipt && !code ? join(out, basename(receipt)) : null, charged: code ? null : charged } : {}), ...(quote ? { quote } : {}), ...(dry ? { dry: true, card_fields: cardFields, ...(rehearse ? { held_steps: rehearsed } : {}), place_check: placeCheck, survey } : {}) }));
  if (code) die('stopped: ' + why, code);
}
const hostOf = (u) => { try { return new URL(u).host; } catch { return ''; } };

const a = process.argv.slice(2), main = process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href;  // importable, for the tests
if (!main) {}
else if (a[0] === 'run') await run(a.slice(1));
else if (a[0] === 'scan') {
  const card = cardOf(arg(a, '--card')), contact = contactOf(arg(a, '--contact'));
  const files = a.slice(1).filter((x, i, l) => !['--card', '--contact'].includes(x) && !['--card', '--contact'].includes(l[i - 1]));
  if (!files.length) die('scan FILE...', 2);
  for (const f of files) if (!existsSync(f) || !statSync(f).isFile()) die('no file ' + f, 2);
  let r; try { r = await scan(files, card, contact); } catch (e) { die(e.message); }
  console.log(JSON.stringify({ frames_scanned: r.frames, ...r.reread, card_number_seen: r.hits.length > 0, ...(r.hits.length ? { own_card_in: card ? r.own.map((f) => basename(f)) : null } : {}), in: r.hits.map((f) => basename(f)),
    contact_seen: r.contact.length > 0, contact_in: r.contact.map((f) => basename(f)) }));
  process.exit(r.hits.length || r.contact.length ? 3 : 0);
} else die('usage: buy_record.mjs run [--dry] --steps F --card F [--contact F] --out DIR --allow-host HOST --max-total N | scan [--card F] [--contact F] FILE...', 2);
