// What a boxed buy's browser is held to (buy_record.mjs run --shop FILE): the shop's own hosts, the shop's or its payment host's fields,
// the exact cart, and no road to this machine or its network. FILE is written by shopfile.py from a reviewed shops.d file.
import { readFileSync } from 'node:fs';
import { createServer, connect, isIP, BlockList } from 'node:net';
import { networkInterfaces } from 'node:os';
import { lookup } from 'node:dns/promises';

const HOST = /^(?=.{4,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{0,61}[a-z0-9]$/;
const isText = (x) => typeof x === 'string' && x.trim() && x.length <= 300;
const isCell = (c) => c && isText(c.sel) && (c.attr == null || isText(c.attr)) && (c.match == null || isText(c.match));

export function shopRules(file) {  // null without --shop; throws on anything it can't hold the run to
  if (!file) return null;
  const r = JSON.parse(readFileSync(file, 'utf8')), bad = (w) => { throw new Error('--shop: ' + w); };
  if (r?.v !== 1) bad('not a rules file this version knows');
  if (!Array.isArray(r.hosts) || !r.hosts.length || !r.hosts.every((h) => typeof h === 'string' && HOST.test(h))) bad('hosts');
  if (r.pay_host !== null && !(typeof r.pay_host === 'string' && HOST.test(r.pay_host))) bad('pay_host');
  if (!isText(r.confirm)) bad('confirm');
  if (!r.cart || !isText(r.cart.row) || !['unit', 'line'].includes(r.cart.price_is) || !['id', 'qty', 'title', 'price'].every((k) => isCell(r.cart[k]))) bad('cart');
  if (!r.sums || !['shipping', 'tax', 'total'].every((k) => isText(r.sums[k]))) bad('sums');
  if (!Array.isArray(r.want) || !r.want.length || !r.want.every((w) => isText(w?.id) && Number.isInteger(w.qty) && w.qty > 0)) bad('want');
  return r;
}

export function onHosts(url, hosts) {  // https, exactly one of these names, the usual port
  let u; try { u = new URL(url); } catch { return false; }
  return u.protocol === 'https:' && u.port === '' && !u.username && !u.password && hosts.includes(u.hostname);
}

// --- the road out: a proxy that only opens https to public addresses ---
const NOT4 = new BlockList(), OK6 = new BlockList(), NOT6 = new BlockList();
for (const [a, n] of [['0.0.0.0', 8], ['10.0.0.0', 8], ['100.64.0.0', 10], ['127.0.0.0', 8], ['169.254.0.0', 16], ['172.16.0.0', 12], ['192.0.0.0', 24], ['192.0.2.0', 24],
  ['192.88.99.0', 24], ['192.168.0.0', 16], ['198.18.0.0', 15], ['198.51.100.0', 24], ['203.0.113.0', 24], ['224.0.0.0', 4], ['240.0.0.0', 4]]) NOT4.addSubnet(a, n, 'ipv4');
OK6.addSubnet('2000::', 3, 'ipv6');
for (const [a, n] of [['2001::', 23], ['2001:db8::', 32], ['2002::', 16], ['3fff::', 20]]) NOT6.addSubnet(a, n, 'ipv6');
export function publicIP(ip) {
  const v = isIP(ip);
  return v === 4 ? !NOT4.check(ip, 'ipv4') : v === 6 ? !ip.includes('%') && OK6.check(ip, 'ipv6') && !NOT6.check(ip, 'ipv6') : false;
}
const nobody = (ip) => ip === '0.0.0.0' || ip === '::';     // what an ad-blocking name server answers: no address, not this machine
// An address this machine itself holds, a public one too. In IPv6 its neighbours' addresses are public as well, so there it is the whole
// /48, the most a home or an office is given: its other networks are inside it.
// (The router's own public IPv4 address isn't known here, so it isn't covered.)
export function ownIP(ip, nets = networkInterfaces()) {
  const list = new BlockList(); let any = false;
  for (const n of Object.values(nets).flat()) if (n && isIP(n.address)) {
    if (!publicIP(n.address)) continue;   // refused anyway; and ::1's own /64 would hold every IPv4 address
    if (isIP(n.address) === 4) list.addAddress(n.address, 'ipv4');
    else list.addSubnet(n.address.replace(/%.*$/, ''), 48, 'ipv6');
    any = true;
  }
  return any && !!isIP(ip) && list.check(ip, isIP(ip) === 4 ? 'ipv4' : 'ipv6');
}
const bare = (h) => h.toLowerCase().replace(/^\[|\]$/g, '').replace(/\.$/, '');
const localName = (h) => h === 'localhost' || h.endsWith('.localhost') || h.endsWith('.local') || h.endsWith('.internal') || !(h.includes('.') || h.includes(':'));
export function localURL(url) {  // a page's own request that names this machine or its network, before any name is looked up
  let u; try { u = new URL(url); } catch { return false; }
  if (!/^(?:https?|wss?|ftp):$/.test(u.protocol)) return false;
  const h = bare(u.hostname);
  return isIP(h) ? !publicIP(h) || ownIP(h) : localName(h);
}
// Where a name may be connected to: {ip}, or {why, stop}. stop: the page reached for this machine or its network, so the run ends.
export async function roadTo(host, port, look = (h) => lookup(h, { all: true })) {
  const h = bare(host), inside = `the page tried to reach this machine or its network (${h.slice(0, 80)})`;
  if (isIP(h) ? !publicIP(h) || ownIP(h) : localName(h)) return { why: inside, stop: true };
  if (port !== 443) return { why: 'only https on port 443', stop: false };
  let ips; try { ips = isIP(h) ? [h] : (await look(h)).map((x) => x.address); } catch { return { why: 'no such name', stop: false }; }
  if (!ips.length || ips.every(nobody)) return { why: 'no address', stop: false };
  if (ips.some((ip) => !publicIP(ip) || ownIP(ip))) return { why: inside, stop: true };
  return { ip: ips.find((ip) => isIP(ip) === 4) || ips[0] };   // connected to by number: a second lookup can't answer differently
}
export async function openProxy(onStop, look) {
  const socks = new Set(), keep = (s) => { socks.add(s); s.on('close', () => socks.delete(s)); s.on('error', () => s.destroy()); return s; };
  const srv = createServer((c) => {
    keep(c); let head = Buffer.alloc(0); c.setTimeout(30000, () => c.destroy());
    const no = (why) => c.end(`HTTP/1.1 403 Refused\r\nConnection: close\r\nContent-Length: 0\r\nX-Why: ${why.replace(/[^ -~]/g, '')}\r\n\r\n`);
    const read = async (d) => {
      head = Buffer.concat([head, d]); const end = head.indexOf('\r\n\r\n');
      if (end < 0) { if (head.length > 16384) c.destroy(); return; }
      c.off('data', read); c.pause();
      const line = head.subarray(0, head.indexOf('\r\n')).toString('latin1'), m = /^CONNECT (\[[0-9a-fA-F:.]+\]|[^\s:/@]+):(\d{1,5}) HTTP\/1\.[01]$/.exec(line);
      if (!m) {  // a plain http request: never passed on; one that names this machine still ends the run
        const u = /^[A-Z]+ (\S+) /.exec(line)?.[1] || ''; if (localURL(u)) onStop(`the page tried to reach this machine or its network (${new URL(u).hostname.slice(0, 80)})`);
        return no('only https');
      }
      const to = await roadTo(m[1], +m[2], look); if (to.stop) onStop(to.why); if (!to.ip) return no(to.why);
      if (c.destroyed) return;
      const s = keep(connect({ host: to.ip, port: 443 }));
      s.on('close', () => c.destroy()); c.on('close', () => s.destroy());
      s.once('connect', () => { c.setTimeout(0); c.write('HTTP/1.1 200 Connected\r\n\r\n'); const rest = head.subarray(end + 4); if (rest.length) s.write(rest); s.pipe(c); c.pipe(s); });
    };
    c.on('data', read);
  });
  await new Promise((ok, no) => { srv.once('error', no); srv.listen(0, '127.0.0.1', ok); });
  return { server: 'http://127.0.0.1:' + srv.address().port, close: () => { srv.close(); for (const s of socks) s.destroy(); } };
}
// Everything goes to the proxy, loopback too; Chrome looks up no name itself; WebRTC and QUIC, which go round a proxy, are off.
export const launchArgs = (server) => ({ proxy: { server, bypass: '<-loopback>' }, args: ['--host-resolver-rules=MAP * ~NOTFOUND , EXCLUDE 127.0.0.1', '--disable-quic',
  '--force-webrtc-ip-handling-policy=disable_non_proxied_udp', '--webrtc-ip-handling-policy=disable_non_proxied_udp'] });

// --- fields ---
const CARD_NO = /^\$card\.(?:number|cvc|exp|exp_month|exp_year)$/;
// Why a value may not go into this field, or null. el: the element's handle, so the field checked is the field typed into.
export async function fieldNo(el, value, r) {
  const f = await el.ownerFrame(), url = f ? f.url() : '', pay = !!r.pay_host && onHosts(url, [r.pay_host]);
  if (!pay && !onHosts(url, r.hosts)) return 'the field is in a frame that is neither the shop\'s nor its payment host\'s';
  if (typeof value === 'string' && CARD_NO.test(value) && !pay) {
    const ac = await el.getAttribute('autocomplete') || '';
    if (!/(?:^|\s)cc-(?:number|csc|exp|exp-month|exp-year)\s*$/i.test(ac)) return `${value} would go into a field that doesn't say it is a card field`;
  }
  return null;
}

// read in Playwright's own world, where a page's script can't stand in for the field's value; what isn't a text field reads as empty
export const digitsIn = async (el) => (await el.inputValue({ timeout: 5000 }).catch(() => '')).replace(/\D/g, '');
export async function tookDigit(page, el, had, c) {  // the field holds one digit more than before, and it is this one (a field may write it a moment later)
  for (let i = 0; i < 20; i++) {
    const has = await digitsIn(el); if (has.length > had.length && has.endsWith(c)) return true;
    await page.waitForTimeout(50);
  }
  return false;
}

// --- the cart ---
export async function cartRows(page, cart) {  // [{id, qty, title, price}] as the page writes them; a cell that isn't there exactly once is null
  return page.mainFrame().evaluate((c) => [...document.querySelectorAll(c.row)].map((row) => Object.fromEntries(['id', 'qty', 'title', 'price'].map((k) => {
    const { sel, attr, match } = c[k], els = sel === ':scope' ? [row] : [...row.querySelectorAll(sel)];
    if (els.length !== 1) return [k, null];
    const e = els[0]; let v = attr ? (attr === 'value' && 'value' in e ? e.value : e.getAttribute(attr)) : e.innerText;
    if (v != null && match) v = (new RegExp(match).exec(v) || [])[1] ?? null;
    return [k, v == null ? null : String(v).replace(/\s+/g, ' ').trim().slice(0, 300)];
  }))), cart);
}
export function cartNo(rows, want) {  // why the cart isn't exactly the order, or null
  const got = new Map();
  if (!rows.length) return 'the cart can\'t be read on this page';
  for (const x of rows) {
    if (!x.id || !/^\d{1,5}$/.test(x.qty || '')) return 'a cart line\'s product or quantity can\'t be read';
    if (got.has(x.id)) return 'the cart has the same product on two lines';
    got.set(x.id, +x.qty);
  }
  for (const w of want) {
    if (!got.has(w.id)) return `the cart doesn't have ${w.id}`;
    if (got.get(w.id) !== w.qty) return `the cart has ${got.get(w.id)} of ${w.id}, not ${w.qty}`;
    got.delete(w.id);
  }
  return got.size ? `the cart has something that wasn't ordered (${[...got.keys()][0].slice(0, 60)})` : null;
}
