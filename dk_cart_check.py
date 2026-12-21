#!/usr/bin/env python3
"""Check a Digi-Key parts list (BOM csv) or a saved Digi-Key cart before anyone orders.

Built from a real failure (December 2026): a cart uploaded from a parts list came to
$0.00 because Digi-Key picked full-reel numbers, cut-off numbers and makers'
part numbers it could not narrow to one part. This flags those lines offline,
from the file alone. It does not look up stock or prices.

  dk_cart_check.py BOM.csv          a list with "Digi-Key Part Number" and/or
                                    "Manufacturer Part Number", "Quantity"
  dk_cart_check.py --cart CART.txt  the text of a saved cart page
                                    (pdftotext -layout cart.pdf cart.txt)

Exit 0 when nothing would stop the order, 1 when a line needs fixing,
2 when the file can't be read as a list or cart.
"""
import csv
import io
import re
import sys

REEL = re.compile(r"(-2-ND|TR-ND)$", re.I)        # tape and reel: sold by the full reel
DIGIREEL = re.compile(r"(-6-ND|DKR-ND)$", re.I)    # Digi-Reel: allowed, with a reeling fee
DK_SHAPE = re.compile(r"^\S{3,}-ND$", re.I)

FIX = {
    "reel": "full-reel number; use the cut-tape one (ends -1-ND or CT-ND)",
    "digireel": "Digi-Reel adds a reeling fee; cut tape (-1-ND or CT-ND) is cheaper for a few",
    "shape": "not a whole Digi-Key number (one word ending -ND); it looks cut off or has a space",
    "mpn_only": "no Digi-Key number: Digi-Key picks the packaging, often a full reel, "
                "or refuses a maker's number several parts share; add the cut-tape number",
    "repeat": "the same part or board reference is on more than one line",
    "qty": "quantity is not a whole number above 0",
    "obsolete": "the note says obsolete or not stocked",
}
WARN_ONLY = {"digireel", "repeat"}   # worth a look, but Digi-Key still takes the line

DK_COLS = ("digi-key part number", "digikey part number", "digi-key part #", "digikey part #",
           "dk part number", "dk part #", "digikey", "digi-key")
MPN_COLS = ("manufacturer part number", "mfr part number", "manufacturer part #", "mfr part #", "mpn")


class InputError(Exception):
    pass


def _norm(key):
    return (key or "").strip().lower()


def _col(row, *names):
    """First non-empty value among the named columns (in the order given)."""
    for name in names:
        for key, val in row.items():
            if _norm(key) == name and isinstance(val, str) and val.strip():
                return val.strip()
    return ""


def _qty_ok(qty):
    q = qty.replace(",", "").strip()
    return bool(re.fullmatch(r"[0-9]+(\.0+)?", q)) and float(q) > 0


def _read_rows(path):
    try:
        raw = open(path, "rb").read()
    except OSError as e:
        raise InputError(f"cannot read {path}: {e.strerror}")
    for enc in ("utf-8-sig", "cp1252"):  # Excel's plain CSV is cp1252
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    reader = csv.DictReader(io.StringIO(text, newline=""))
    names = {_norm(f) for f in (reader.fieldnames or [])}
    if not names & set(DK_COLS + MPN_COLS):
        raise InputError(f"{path}: no part-number column (want one of: Digi-Key Part Number, "
                         f"Manufacturer Part Number); found {sorted(names) or 'no header'}")
    for row in reader:
        yield reader.line_num, row


def check_bom(path):
    """Return (lines checked, list of (csv line, part, problem key))."""
    found, seen_part, seen_ref, n = [], {}, {}, 0
    for i, row in _read_rows(path):
        dk = _col(row, *DK_COLS)
        mpn = _col(row, *MPN_COLS)
        qty = _col(row, "quantity", "qty")
        ref = _col(row, "customer reference", "reference")
        note = " ".join(_col(row, c) for c in ("note", "description"))
        if not (dk or mpn):
            continue
        n += 1
        part = dk or mpn
        if dk:
            if REEL.search(dk):
                found.append((i, part, "reel"))
            elif DIGIREEL.search(dk):
                found.append((i, part, "digireel"))
            elif not DK_SHAPE.match(dk):
                found.append((i, part, "shape"))
        else:
            found.append((i, part, "mpn_only"))
        if not _qty_ok(qty):
            found.append((i, part, "qty"))
        if re.search(r"(?i)\bobsolete\b|not stocked", note) and \
                not re.search(r"(?i)\b(replac\w*|instead of|substitut\w*|original|previous|swapped)\b", note):
            found.append((i, part, "obsolete"))
        key = part.upper()
        if key in seen_part or (ref and ref in seen_ref and ref.lower() != "cables"):
            found.append((i, part, "repeat"))
        seen_part.setdefault(key, i)
        if ref:
            seen_ref.setdefault(ref, i)
    if n == 0:
        raise InputError(f"{path}: no rows with a part number")
    return n, found


CART_REASONS = [
    ("Quantity Unavailable In", "packaging: that number is sold by the reel; pick cut tape"),
    ("Valid options are", "packaging: Digi-Key wants another package option; pick cut tape"),
    ("Duplicate manufacturer part", "the maker's number matches several parts; give the Digi-Key number"),
    ("obsolete", "obsolete: choose a stocked replacement"),
    ("Backorder", "not in stock: backordered"),
]
REFUSED_HEAD = "were not added to your order"
# a refused row: optional row number, part, quantity, then the reference/message
ROW = re.compile(r"^\s*(?:\d+\s+)?(?P<part>\S+)\s+(?P<qty>\d[\d,]*)\s{2,}")
NOISE = re.compile(r"^\s*(\d+|View Options|Selected Packaging|please narrow your search in|"
                   r"our Product Index\.)\s*$", re.I)


def _partlike(tok):
    return len(tok) >= 2 and bool(re.search(r"[A-Za-z0-9]", tok)) and "://" not in tok \
        and tok.upper() not in ("PART", "#")


def _reason(text):
    rs = [r for m, r in CART_REASONS if m.lower() in text.lower()]
    return "; ".join(rs)


def check_cart(path):
    """Read a cart page's text.

    Return (total, refused, held): refused is a list of (part, reason) for rows
    Digi-Key did not add; held is rows in the cart with a stock problem.
    """
    try:
        text = open(path, encoding="utf-8", errors="replace").read()
    except OSError as e:
        raise InputError(f"cannot read {path}: {e.strerror}")
    total = None
    m = re.search(r"^\s*Total\s+\*?\s*(?:CA|US)?\$?([0-9,]+\.[0-9]{2})", text, re.M)
    if m:
        total = float(m.group(1).replace(",", ""))
    lines = text.splitlines()
    cut = next((k for k, l in enumerate(lines) if REFUSED_HEAD in l), len(lines))
    end = next((k for k, l in enumerate(lines) if k > cut and "Cart Summary" in l), len(lines))

    held = []  # in-cart rows: a backorder/obsolete note, the number sits above it
    for i in range(cut):
        r = _reason(lines[i])
        if not r:
            continue
        for j in range(i - 1, max(i - 8, -1), -1):
            cells = lines[j].split()
            if cells and cells[0].endswith("-ND"):
                held.append((j, cells[0], r))
                break
        else:
            held.append((i, "?", r))
    merged = {}
    for at, part, r in held:
        merged.setdefault((at, part), []).append(r)
    held = [(p, "; ".join(rs)) for (_, p), rs in merged.items()]

    # refused rows: blank-line-separated blocks after the heading; every row
    # with a part counts, known messages word the reason, else the raw text
    refused, block = [], []
    for line in lines[cut + 1:end] + [""]:
        if line.strip():
            block.append(line)
            continue
        rows = [(k, ROW.match(l)) for k, l in enumerate(block)]
        rows = [(k, m) for k, m in rows if m and _partlike(m.group("part"))]
        for k, m in rows:
            words = " ".join(l.strip() for x, l in enumerate(block) if x != k and not NOISE.match(l))
            tail = block[k][m.end():].strip()
            msg = (words + " " + tail).strip()
            refused.append((m.group("part"), _reason(msg) or f"refused: {msg or 'no reason shown'}"))
        block = []
    return total, refused, held


def main(argv):
    try:
        if len(argv) == 2 and argv[0] == "--cart":
            total, refused, held = check_cart(argv[1])
            print(f"cart total: {'not found' if total is None else f'${total:.2f}'}")
            for part, reason in refused:
                print(f"  {part}: {reason}")
            print(f"{len(refused)} line(s) refused")
            for part, reason in held:
                print(f"  in cart, {part}: {reason}")
            if held:
                print(f"{len(held)} line(s) in the cart with a stock problem")
            return 1 if refused or held or not total else 0
        if len(argv) == 1:
            n, found = check_bom(argv[0])
            for line, part, key in found:
                warn = " (warning)" if key in WARN_ONLY else ""
                print(f"  line {line} {part}: {FIX[key]}{warn}")
            stop = sorted({f[0] for f in found if f[2] not in WARN_ONLY})
            print(f"{n} lines; {len(stop)} would likely be refused")
            return 1 if stop else 0
    except InputError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    print(__doc__.strip(), file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
