#!/usr/bin/env python3
"""Check a Digi-Key parts list (BOM csv) or a saved Digi-Key cart before anyone orders.

Digi-Key can refuse most of an uploaded list when it holds full-reel numbers,
cut-off numbers or makers' part numbers that match several parts. This flags
those lines offline, from the file alone. It does not look up stock or prices;
--list only reads the stock printed on the saved page.

  dk_cart_check.py BOM.csv          a list with "Digi-Key Part Number" and/or
                                    "Manufacturer Part Number", "Quantity"
                                    (or "Quantity 1", "Qty")
  dk_cart_check.py --cart CART.txt  the text of a saved cart page
                                    (pdftotext -layout cart.pdf cart.txt)
  dk_cart_check.py --list LIST.txt  the text of a saved My Lists page, made the
                                    same way: names the lines with less in stock
                                    than the list asks for, as the page showed it

Exit 0 when it finds nothing that would stop the order (--list: every line it
read has enough stock), 1 when a line needs fixing,
2 when the file can't be read as a list, a cart or a My Lists page.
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
    "no_qty": "the list has no quantity column (Quantity, Quantity 1 or Qty)",
    "no_part": "a quantity but no part number, so Digi-Key can't order it",
    "obsolete": "the note says obsolete or not stocked",
}
WARN_ONLY = {"digireel", "repeat", "no_part"}   # worth a look, but Digi-Key still takes the line

# headers after _norm: lower case, "-" "_" "." dropped, "digi key" as "digikey"
_NUMBER = r"(part (number|num|no|#)|part|pn|p/n|sku|number|#)"
DK_COL = re.compile(rf"(digikey|dk)( {_NUMBER})?")
MPN_COL = re.compile(rf"mpn|(manufacturer|mfr|mfg) {_NUMBER}")
ANY_COL = re.compile(r"part (number|num|no|#)")       # says nothing about whose number it is
QTY_COL = re.compile(r"(order )?(quantity|qty)( 1)?")
REF_COL = re.compile(r"(customer )?reference")
NOTE_COL = re.compile(r"notes?|description|(part |product )?status")


class InputError(Exception):
    pass


def _norm(key):
    key = re.sub(r"[-_\s]+", " ", (key or "").replace(".", "")).strip().lower()
    return key.replace("digi key", "digikey")


def _vals(row, col):
    """Non-empty values of the columns whose header matches, in file order."""
    return [v.strip() for k, v in row.items()
            if isinstance(v, str) and v.strip() and col.fullmatch(_norm(k))]


def _first(row, col):
    return (_vals(row, col) or [""])[0]


# words to ignore in a note: "not obsolete", and a replacement that is only
# wanted ("no replacement", "replacement needed", "find a substitute")
NOT_ABOUT_ANOTHER = re.compile(
    r"\b(not|non|no longer)[ -]obsolete\b"
    r"|\b(no|without|needs?|needed|requires?|find|choose|pick|want)( \w+){0,2} (replacement|substitut)\w*"
    r"|\b(replacement|substitute)( part)?( is| was)?( still)? (needed|required|wanted|pending|tbd|missing)\b", re.I)


def _obsolete(note):
    """True when a note says this part is obsolete, not the one it replaced."""
    for clause in re.split(r"[;\n]", note):
        if re.match(r"(?i)\s*obsolete\s*([,.:(-]|$)", clause):   # "Obsolete, replace with X"
            return True
        clause = NOT_ABOUT_ANOTHER.sub("", clause)
        if re.search(r"(?i)\bobsolete\b|not stocked", clause) and not re.search(
                r"(?i)\b(replac\w*|instead of|substitut\w*|original|previous|swapped)\b", clause):
            return True
    return False


def _qty_ok(qty):
    q = qty.replace(",", "").strip()
    return bool(re.fullmatch(r"[0-9]+(\.0+)?", q)) and float(q) > 0


def _read_rows(path):
    try:
        with open(path, "rb") as fh:
            raw = fh.read()
    except OSError as e:
        raise InputError(f"cannot read {path}: {e.strerror}")
    text = None
    for enc in ("utf-16",) if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else ("utf-8-sig", "cp1252"):
        try:  # Excel's plain CSV is cp1252
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if text is None or "\0" in text:
        raise InputError(f"{path}: not a text file")
    reader = csv.DictReader(io.StringIO(text, newline=""))
    try:
        fields = reader.fieldnames or []
        if not any(c.fullmatch(_norm(f)) for f in fields for c in (DK_COL, MPN_COL, ANY_COL)):
            hint = "; is it separated by semicolons or tabs? save it with commas" \
                if len(fields) == 1 and re.search(r"[;\t]", fields[0]) else ""
            raise InputError(f"{path}: no part-number column in the first row (want Digi-Key Part Number or "
                             f"Manufacturer Part Number); found {[f[:40] for f in fields[:12]] or 'no header'}{hint}")
        for row in reader:
            yield reader.line_num, row
    except csv.Error as e:
        raise InputError(f"{path}: not a readable CSV ({e})")


def check_bom(path):
    """Return (lines checked, list of (csv line, part, problem key))."""
    found, seen_part, seen_ref, n = [], {}, {}, 0
    for i, row in _read_rows(path):
        dk, mpn, either = (_first(row, c) for c in (DK_COL, MPN_COL, ANY_COL))
        if either and not dk and re.search(r"-ND$", either, re.I):
            dk = either
        mpn = mpn or either
        qty = _first(row, QTY_COL)
        ref = _first(row, REF_COL)
        has_qty = any(QTY_COL.fullmatch(_norm(k)) for k in row if isinstance(k, str))
        if not (dk or mpn):
            if qty:
                found.append((i, "?", "no_part"))
            continue
        if not has_qty and n == 0:
            found.append((1, "header", "no_qty"))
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
        if has_qty and not _qty_ok(qty):
            found.append((i, part, "qty"))
        if any(_obsolete(v) for v in _vals(row, NOTE_COL)):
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
# a refused row: optional row number, part (it may hold single spaces), a wide
# gap, quantity, then the reference/message
ROW = re.compile(r"^\s*(?:\d+\s+)?(?P<part>\S+(?: \S+){0,3})\s{2,}(?P<qty>\d[\d,]*)(?=\s|$)")
# looks like a row but isn't laid out like one: starts with an -ND number, or has
# one space before the quantity
LOOSE_ROW = re.compile(r"^\s*(?:\d+\s+)?(\S+-ND\b|\S+(?: \S+){0,3} \d[\d,]*(\s{2,}|\s*$))", re.I)
# a row with single spaces all through: a part number (capitals, 6+ digits, or
# small letters with a digit), a quantity, then the reference
TIGHT_ROW = re.compile(r"^\s*(?:\d+\s+)?(?:(?=[^\sa-z]*[A-Z])[^\sa-z]{3,}(?: [^\sa-z]+){0,3}|\d{6,}"
                       r"|(?=\S*[a-z])(?=\S*\d)[\w./+-]{5,}) \d[\d,]* \S")
PAGE_FOOTER = re.compile(r"^\s*(page:? \d+( (of|/) ?\d+)?|\d+ ?(/|of) ?\d+)\s*$", re.I)
# numbers a shipping footer holds: a phone number, "within 3 weeks"
FOOTER_NUMBER = re.compile(r"\b(?:1-)?\d{3}-\d{3}-\d{4}\b|\bwithin \d+( ?(-|to) ?\d+)? (business )?(day|week)s?\b", re.I)
IN_CART_NOT_A_ROW = re.compile(r"unit price|extended price|part number|when available|will ship", re.I)
NOISE = re.compile(r"^\s*(\d+|View Options|Selected Packaging|please narrow your search in|"
                   r"our Product Index\.)\s*$", re.I)


def _partlike(tok):
    return len(tok) >= 2 and bool(re.search(r"[A-Za-z0-9]", tok)) and "://" not in tok \
        and tok.upper() not in ("PART", "#")


def _reason(text):
    rs = [r for m, r in CART_REASONS if m.lower() in text.lower()]
    return "; ".join(rs)


def _less_footer_numbers(line):
    """Drop a footer's phone number or lead time; a note on one row keeps its numbers."""
    if re.search(r"\bitems\b", line, re.I) and "obsolete" not in line.lower():
        return FOOTER_NUMBER.sub("", line)
    return line


def check_cart(path):
    """Read a cart page's text.

    Return (total, refused, held): refused is a list of (part, reason) for rows
    Digi-Key did not add (a row it can't read is listed as "?"); held is rows in the cart with a stock problem.
    """
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            text = fh.read()
    except OSError as e:
        raise InputError(f"cannot read {path}: {e.strerror}")
    total = None
    m = re.search(r"^\s*Total\s+\*?\s*(?:CA|US)?\$?([0-9,]+\.[0-9]{2})", text, re.M)
    if m:
        total = float(m.group(1).replace(",", ""))
    if total is None and REFUSED_HEAD not in text:
        raise InputError(f"{path}: not a saved cart's text (no Total line and no refused list); "
                         "make it with: pdftotext -layout cart.pdf cart.txt")
    lines = text.splitlines()
    cut = next((k for k, l in enumerate(lines) if REFUSED_HEAD in l), len(lines))
    end = next((k for k, l in enumerate(lines) if k > cut and "Cart Summary" in l), len(lines))

    held = []  # in-cart rows: a backorder/obsolete note, the number sits above it
    for i in range(cut):
        r = _reason(lines[i])
        if not r or (IN_CART_NOT_A_ROW.search(lines[i])
                     and not re.search(r"\d", _less_footer_numbers(lines[i]))):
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
        if PAGE_FOOTER.match(line):
            continue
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
        read = {k for k, _ in rows}
        for k, l in enumerate(block):
            if k not in read and (LOOSE_ROW.match(l) or TIGHT_ROW.match(l)):
                refused.append(("?", f"refused row this can't read: {' '.join(l.split())}"))
                read.add(k)
        if not read and _reason(" ".join(block)):
            refused.append(("?", f"refused row this can't read: {' '.join(' '.join(block).split())}"))
        block = []
    if cut < len(lines) and not refused:
        refused.append(("?", "the page says items were refused, but no row could be read"))
    return total, refused, held


COPY_ICON, ROW_ICON = "\uf045", "\uf055"     # drawn after each part number, before each row number
IN_STOCK = re.compile(r"(?<![\w,.])(\d[\d,]*) In Stock\b")
STOCK_NOTE = re.compile(r"(Estimated in-stock|\d[\d,]* (?:expected|estimated|past due|in stock at))(?: ?\S+)*")


def check_list(path):
    """Read a My Lists page's text.

    Return (rows, short): short is a list of (part, what is wrong), one for each
    row with less in stock than it asks for, each row that can't be read, each
    repeated part whose rows together want too many, and an ASSEMBLIES box that isn't 1.
    """
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            lines = fh.read().splitlines()
    except OSError as e:
        raise InputError(f"cannot read {path}: {e.strerror}")
    starts = [i for i, l in enumerate(lines) if COPY_ICON in l]
    numbers = [int(m.group(1)) for l in lines if (m := re.match(rf"\s*{ROW_ICON}\s+(\d+)(?=\s|$)", l))]
    if not starts or not numbers:
        raise InputError(f"{path}: not a saved My Lists page's text (no rows with a part number); "
                         "make it with: pdftotext -layout list.pdf list.txt")
    short, wants = [], {}
    label = next(((i, m.start()) for i, l in enumerate(lines[:starts[0]]) if (m := re.search(r"\bASSEMBLIES\b", l))), None)
    boxes = [m.group() for l in lines[label[0] + 1:label[0] + 7] for m in re.finditer(r"(?<!\S)\d[\d,]*(?!\S)", l)
             if abs(m.start() - label[1]) <= 12] if label else []
    if boxes != ["1"]:       # the list may need more of every part than its rows say
        short.append(("ASSEMBLIES", f"the page is set to {boxes[0]}, and this only checks one; set it to 1, or multiply by hand"
                      if len(boxes) == 1 else "can't read this box; check that it says 1"))
    for start, end in zip(starts, starts[1:] + [len(lines)]):
        part = lines[start].split(COPY_ICON)[0].strip()
        above = lines[start - 1].strip() if start else ""
        if above.endswith("-") and " " not in above:      # a long number wraps after a dash
            part = above + part
        block = lines[start:end]
        stock = [m.group(1) for l in block for m in IN_STOCK.finditer(l)]
        # the quantity box sits right above "Add Quantity"
        col = next((l.index("Add Quantity") for l in block if "Add Quantity" in l), None)
        qty = [m.group() for l in block for m in re.finditer(r"(?<!\S)\d[\d,]*(?!\S)", l)
               if col is not None and abs(m.start() - col) <= 10]
        if len(stock) != 1 or len(qty) != 1:
            what = " or ".join(w for w, v in (("stock", stock), ("quantity", qty)) if len(v) != 1)
            short.append((part or "?", f"can't read its {what}; look at the page"))
            continue
        have, want = (int(v[0].replace(",", "")) for v in (stock, qty))
        # "ABC-1", "abc-1" and "ABC 1" are one part; between two digits the dash counts: "ABC1-10" is not "ABC11-0"
        name = re.sub(r"(?<=\d)[-_\s\u2010-\u2015]+(?=\d)", "-", part)
        name = re.sub(r"(?<!\d)[-_\s\u2010-\u2015]+|[-_\s\u2010-\u2015]+(?!\d)", "", name)
        wants.setdefault(name.upper() or part, []).append((part, have, want))
        if want < 1:
            short.append((part, FIX["qty"]))
        elif have < want:
            note = next((m.group() for l in block if (m := STOCK_NOTE.search(l))), "")
            short.append((part, f"{have} in stock, the list wants {want}" + (f" ({note})" if note else "")))
    for rows in wants.values():
        have, want = min(h for _, h, _ in rows), sum(w for _, _, w in rows)
        names = list(dict.fromkeys(p for p, _, _ in rows))
        if len(rows) > 1 and have < want:
            short.append((names[0], f"{have} in stock, its {len(rows)} rows want {want} together"
                          + (f" (also written {', '.join(names[1:])})" if names[1:] else "")))
    if sorted(numbers) != list(range(1, len(starts) + 1)):
        short.append(("?", f"the page numbers its rows up to {max(numbers)} and {len(starts)} part numbers "
                           "could be read; a row is missing or cut off"))
    return len(starts), short


def main(argv):
    if argv in (["-h"], ["--help"]):
        print(__doc__.strip())
        return 0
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
        if len(argv) == 2 and argv[0] == "--list":
            n, short = check_list(argv[1])
            for part, reason in short:
                print(f"  {part}: {reason}")
            print(f"{n} lines; {len(short)} short of stock or unreadable, as the saved page showed it; check that your list has {n} lines")
            return 1 if short else 0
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
