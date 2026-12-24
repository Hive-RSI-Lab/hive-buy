#!/usr/bin/env python3
"""Tests for dk_cart_check.py. Run: python3 -I test_dk_cart_check.py"""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dk_cart_check as dk  # noqa: E402

_TMP = tempfile.TemporaryDirectory()   # every fixture goes here; removed at exit
tempfile.tempdir = _TMP.name

HEAD = "Digi-Key Part Number,Manufacturer Part Number,Manufacturer,Quantity,Customer Reference,Description,Note\n"


def _csv(body):
    fd, path = tempfile.mkstemp(suffix=".csv")
    with os.fdopen(fd, "w") as fh:
        fh.write(HEAD + body)
    return path


def _raw(text):
    fd, path = tempfile.mkstemp(suffix=".csv")
    with os.fdopen(fd, "w") as fh:
        fh.write(text)
    return path


class TestBom(unittest.TestCase):
    def keys(self, body):
        n, found = dk.check_bom(_csv(body))
        return n, sorted(k for _, _, k in found)

    def test_cut_tape_passes(self):
        self.assertEqual(self.keys("100-1234-1-ND,CC0603,Acme,24,C4,,\n100-5.10KCT-ND,RC0603,Acme,5,R1,,\n"), (2, []))

    def test_reel_numbers_flagged(self):
        n, keys = self.keys("100-1234-2-ND,X,Y,24,C4,,\n100-5.10KTR-ND,Z,Y,5,R1,,\n")
        self.assertEqual(keys, ["reel", "reel"])

    def test_digireel_is_warning_only(self):
        self.assertEqual(self.keys("296-1-6-ND,X,Y,1,U1,,\n")[1], ["digireel"])
        self.assertEqual(dk.main([_csv("296-1-6-ND,X,Y,1,U1,,\n")]), 0)

    def test_cut_off_number(self):
        self.assertEqual(self.keys("1000-ABC21A106XYZ,X,Y,4,C1,,\n")[1], ["shape"])

    def test_mpn_only_and_repeat_and_qty(self):
        _, keys = self.keys(",ABC5.0A,Acme,1,D1,,\n,ABC5.0A,Acme,0,D2,,\n")
        self.assertEqual(keys, ["mpn_only", "mpn_only", "qty", "repeat"])
        self.assertEqual(dk.main([_csv(",ABC5.0A,Acme,1,D1,,\n")]), 1)

    def test_unknown_header_is_an_error(self):  # review 1
        path = _raw("DK Part #x,Mfr Part #x,Qty\n100-1234-2-ND,X,5\n")
        self.assertRaises(dk.InputError, dk.check_bom, path)
        self.assertEqual(dk.main([path]), 2)
        self.assertEqual(dk.main([path + ".missing"]), 2)

    def test_line_numbers_follow_the_file(self):  # review 2
        _, found = dk.check_bom(_csv('\n\n,X,Y,1,"R1\nR2",,\n100-1234-2-ND,Z,Y,5,C1,,\n'))
        self.assertIn((6, "100-1234-2-ND", "reel"), found)

    def test_cp1252_file(self):  # review 3
        fd, path = tempfile.mkstemp(suffix=".csv")
        with os.fdopen(fd, "wb") as fh:
            fh.write((HEAD + "100-1234-1-ND,X,Y,2,C1,10\xb5F,\n").encode("cp1252"))
        self.assertEqual(self.keys_path(path), (1, []))

    def keys_path(self, path):
        n, found = dk.check_bom(path)
        return n, sorted(k for _, _, k in found)

    def test_dkr_digireel_and_spreadsheet_quantities(self):  # review 7, 8
        self.assertEqual(self.keys('ABC1700T-3302E/TTDKR-ND,X,Y,"1,000",U1,,\n311-1-1-ND,X,Y,10.0,R1,,\n')[1],
                         ["digireel"])

    def test_obsolete_note(self):  # review 9
        self.assertEqual(self.keys("100-1234-1-ND,X,Y,2,C1,,obsolete at Digi-Key\n")[1], ["obsolete"])
        self.assertEqual(self.keys("100-1234-1-ND,X,Y,2,C1,cap,Acme original is obsolete\n")[1], [])
        self.assertEqual(self.keys("100-1234-1-ND,X,Y,2,C1,obsolete,\n")[1], ["obsolete"])

    def test_repeat_is_a_warning(self):  # review 11
        path = _csv("311-1-1-ND,X,Y,1,R1,,\n311-1-1-ND,X,Y,1,R2,,\n")
        self.assertEqual(self.keys_path(path)[1], ["repeat"])
        self.assertEqual(dk.main([path]), 0)

    def test_space_in_number(self):  # review 12
        self.assertEqual(self.keys("311 1344-1-ND,X,Y,1,R1,,\nX-ND,X,Y,1,R2,,\n")[1], ["shape", "shape"])

    def test_quantity_headers(self):
        for h in ("Quantity 1", "Qty.", "Order Qty", "QTY"):
            path = _raw(f"Digi-Key Part Number,Customer Reference,{h},Notes\n100-1234-1-ND,C4,24,\n")
            self.assertEqual(self.keys_path(path), (1, []), h)

    def test_no_quantity_column_is_said_once(self):
        path = _raw("Digi-Key Part Number\n100-1234-1-ND\n100-1235-1-ND\n")
        self.assertEqual(self.keys_path(path), (2, ["no_qty"]))
        self.assertEqual(dk.main([path]), 1)

    def test_part_number_headers(self):
        for h in ("Part Number", "Digi-Key_PN", "Digi-Key SKU", "DigiKey Part #"):
            path = _raw(f"{h},MPN,Qty\n100-1234-1-ND,X,5\n")
            self.assertEqual(self.keys_path(path), (1, []), h)
        self.assertEqual(self.keys_path(_raw("Part Number,Qty\nABC5.0A,5\n")), (1, ["mpn_only"]))

    def test_unreadable_files_are_errors(self):
        for raw in (b"MPN,Qty\nX,1\x81\n", b"\x7fELF\0\0\x81", b"MPN,Qty\n" + b"x" * 140000 + b",1\n",
                    b"MPN;Qty\nX;1\n", b""):
            fd, path = tempfile.mkstemp()
            with os.fdopen(fd, "wb") as fh:
                fh.write(raw)
            self.assertEqual(dk.main([path]), 2, raw[:20])

    def test_obsolete_status_and_clauses(self):
        for col, text, bad in (("Part Status", "Obsolete", 1), ("Notes", "obsolete; original part has no stock", 1),
                               ("Notes", "Obsolete - no replacement", 1),
                               ("Notes", "obsolete, replacement needed", 1),
                               ("Notes", "Obsolete, needs a replacement", 1),
                               ("Notes", "Obsolete, must be replaced", 1),
                               ("Notes", "Obsolete, replace with ABC123", 1),
                               ("Notes", "this is obsolete, replacement needed", 1),
                               ("Notes", "obsolete, find a substitute", 1),
                               ("Notes", "replacement for obsolete ABC123", 0),
                               ("Notes", "replaces the obsolete ABC123", 0),
                               ("Notes", "no longer obsolete", 0),
                               ("Notes", "not obsolete", 0), ("Part Status", "Active", 0)):
            path = _raw(f"Digi-Key Part Number,Qty,{col}\n100-1234-1-ND,5,{text}\n")
            self.assertEqual(self.keys_path(path)[1], ["obsolete"] * bad, text)

    def test_quantity_without_a_part_is_a_warning(self):
        path = _csv("100-1234-1-ND,X,Y,1,R1,,\n,,,5,,mystery,\n")
        self.assertEqual(self.keys_path(path), (1, ["no_part"]))
        self.assertEqual(dk.main([path]), 0)

    def test_help(self):
        self.assertEqual(dk.main(["--help"]), 0)


CART = """
                  1000-2908-2-ND
                  ABC21A226XYZ
          1       Example Components                7                    Backorder              0.00000        $0.00
                                                   This item is obsolete; limited quantity available.

                  The following items were not added to your order due to an error.

                     100-1234-2-ND                24                board-a: C4      Valid options are:

                                                                                                 Duplicate manufacturer part,
                     ABC5.0A                      1                 board-a: D1

                                                                                         Quantity Unavailable In
                     400-XY02B-ABCD-TBT           1          board-a: J4
        Subtotal                                                                                  $0.00
        Total                                                                                * $0.00
"""


class TestCart(unittest.TestCase):
    def test_refused_lines_and_zero_total(self):
        fd, path = tempfile.mkstemp(suffix=".txt")
        with os.fdopen(fd, "w") as fh:
            fh.write(CART)
        total, refused, held = dk.check_cart(path)
        self.assertEqual(total, 0.0)
        self.assertEqual([p for p, _ in refused], ["100-1234-2-ND", "ABC5.0A", "400-XY02B-ABCD-TBT"])
        self.assertEqual([p for p, _ in held], ["1000-2908-2-ND"])
        self.assertIn("obsolete", held[0][1])
        self.assertIn("backordered", held[0][1])
        self.assertEqual(dk.main(["--cart", path]), 1)

    def cart(self, body):
        fd, path = tempfile.mkstemp(suffix=".txt")
        with os.fdopen(fd, "w") as fh:
            fh.write(body)
        return dk.check_cart(path)

    def test_refused_obsolete_goes_to_its_own_row(self):  # review 4, 6
        _, refused, held = self.cart(REFUSED + """
                                                                       Part number not found
                     100-9999-1-ND                3                board-a: R1
              1

                                                                       This part is obsolete
                     ABC-OLD                      2                board-a: U9
              2
        Cart Summary
        Total                                                    * $5.00
""")
        self.assertEqual(held, [])
        self.assertEqual(refused[0][0], "100-9999-1-ND")
        self.assertIn("Part number not found", refused[0][1])
        self.assertEqual(refused[1], ("ABC-OLD", "obsolete: choose a stocked replacement"))

    def test_row_number_on_part_line(self):  # review 5
        _, refused, _ = self.cart(REFUSED + """
                                                                       Quantity Unavailable In
                     400-5555-2-ND                5                board-a: FB1
              5

                                                                       Quantity Unavailable In
              6      WXYZ                         2                board-a: J2
""")
        self.assertEqual([p for p, _ in refused], ["400-5555-2-ND", "WXYZ"])

    def test_odd_refused_rows_are_never_dropped(self):
        for row in ("100-1234-2-ND      24", "100-1234-2-ND   24 x: C4   Valid options are:",
                    "ABC 5.0A     24    C4   Duplicate manufacturer part", "100-1234-2-ND 24 C4",
                    "something new here"):
            total, refused, _ = self.cart(REFUSED + f"\n   {row}\n\n  Cart Summary\n  Total   $5.00\n")
            self.assertEqual((total, len(refused)), (5.0, 1), row)

    def test_odd_row_beside_a_good_one(self):
        good = "     100-1234-2-ND      24     C4   Valid options are:\n"
        for gap in ("\n     Part number not found\n", ""):
            _, refused, _ = self.cart(REFUSED + "\n" + good + gap + "     ABC5.0A 24   C5\n\n  Total   $5.00\n")
            self.assertEqual(len(refused), 2, repr(gap))
            self.assertIn("ABC5.0A", refused[1][1])

    def test_single_spaced_row_beside_a_good_one(self):
        good = "     100-1234-2-ND      24     C4   Valid options are:\n"
        for row in ("ABC5.0A 24 C5 Part number not found", "7 ABC5.0A 24 board-a: C5", "WXYZ 2 J2", "ABC 5.0A 1,000 C5",
                    "1050170001 5 J1 Part number not found", "abc358dr 5 U1 Part number not found"):
            for gap in ("", "\n"):
                _, refused, _ = self.cart(REFUSED + "\n" + good + gap + f"     {row}\n\n  Total   $5.00\n")
                self.assertEqual(len(refused), 2, (row, gap))

    def test_footers_are_not_rows(self):
        good = "     100-1234-2-ND      24     C4   Valid options are:\n"
        for foot in ("Page 1 of 2", "Page: 1 of 2", "Page 3", "1/3", "Minimum order 10 pieces applies"):
            _, refused, _ = self.cart(REFUSED + "\n" + good + f"\n   {foot}\n\n  Total   $5.00\n")
            self.assertEqual(len(refused), 1, foot)
        for foot in ("Backordered items will ship when available, call 1-800-555-0100",
                     "Items on Backorder will ship within 3 weeks"):
            _, _, held = self.cart(f"  {foot}\n  Total   $12.34\n")
            self.assertEqual(held, [], foot)

    def test_backorder_row_with_shipping_words_is_held(self):
        _, _, held = self.cart("  100-1234-1-ND\n  ABC\n"
                               "  7   Backorder: will ship when available   0.1  $0.70\n  Total   $5.00\n")
        self.assertEqual([p for p, _ in held], ["100-1234-1-ND"])

    def test_held_rows_in_any_word_order(self):
        for row in ("7   Obsolete part number, no longer made   0.10   0.70",
                    "Backorder: will ship when available   7   0.10   0.70",
                    "7 pcs on Backorder will ship when available", "Backorder will ship 2027-01-15",
                    "Backorder qty 7 will ship when available", "7 will ship when available (Backorder)",
                    "7  Backorder: will ship within 3 weeks", "Backorder: will ship within 3 weeks",
                    "Backorder, will ship within 10-12 business days",
                    "Obsolete, last stock will ship within 2 weeks", "Obsolete part number 640-456-1234"):
            _, _, held = self.cart(f"  100-1234-1-ND\n  ABC\n  {row}\n  Total   $5.00\n")
            self.assertEqual([p for p, _ in held], ["100-1234-1-ND"], row)

    def test_not_a_cart_is_an_error(self):
        for text in ("", "hello world\n", "%PDF-1.7\n", HEAD + "100-1234-1-ND,X,Y,2,C1,,\n"):
            self.assertEqual(dk.main(["--cart", _raw(text)]), 2, text)

    def test_backorder_heading_is_not_a_held_row(self):
        _, refused, held = self.cart("  #   Quantity   Backorder   Unit Price\n"
                                     "  Items on Backorder will ship when available\n  Total   $12.34\n")
        self.assertEqual((refused, held), ([], []))

    def test_good_cart_passes(self):
        fd, path = tempfile.mkstemp(suffix=".txt")
        with os.fdopen(fd, "w") as fh:
            fh.write("        Total                     * $12.34\n")
        self.assertEqual(dk.main(["--cart", path]), 0)


def _row(n, part, stock, qty, note="", above="", far=""):
    """One My Lists row, laid out as pdftotext prints it (made-up parts)."""
    pad = " " * 28
    return ((f"{pad}{above}\n" if above else "")
            + f"{pad}{part} \uf045".ljust(60) + f"{stock}\n"
            + f"{pad}RES 1K OHM".ljust(124) + f"{qty}\n"
            + f"   \uf055         {n}".ljust(57) + f"{note}".ljust(103) + f"{far}\n"
            + "                  Quick View".ljust(57) + "View Substitutes\n" + " " * 124 + "Add Quantity\n\n\n")


LIST_TOP = " " * 90 + "ASSEMBLIES\n\n" + " " * 92 + "1\n\n"
LIST_HEAD = LIST_TOP + "   \uf055         # PRODUCT          AVAILABILITY          QUANTITY\n\n"


class ListPage(unittest.TestCase):
    def page(self, *rows):
        return dk.check_list(_raw(LIST_HEAD + "".join(rows)))

    def test_short_rows_are_named_with_the_pages_note(self):
        n, short = self.page(_row(1, "ABC-1", "1,200 In Stock", "1,000"),
                             _row(2, "ABC-2", "0 In Stock", 10, "10 expected in stock on 18-Feb-2030"),
                             _row(3, "ABC-3", "4 In Stock", 5), _row(4, "ABC-4", "5 In Stock", 5))
        self.assertEqual(n, 4)
        self.assertEqual(short, [("ABC-2", "0 in stock, the list wants 10 (10 expected in stock on 18-Feb-2030)"),
                                 ("ABC-3", "4 in stock, the list wants 5")])

    def test_wrapped_part_number_and_numbers_in_other_columns(self):
        n, short = self.page(_row(1, "16C/L1", "0 In Stock", 1, above="XYZ-PT1-", far="1 Cut Tape (CT) (540"))
        self.assertEqual((n, short), (1, [("XYZ-PT1-16C/L1", "0 in stock, the list wants 1")]))

    def test_a_row_it_cannot_read_is_never_a_pass(self):
        for row in (_row(1, "ABC-1", "", 5), _row(1, "ABC-1", "9 In Stock", ""), _row(1, "ABC-1", "9 In Stock", 0)):
            self.assertEqual(len(self.page(row)[1]), 1, row)

    def test_repeated_part_is_added_up(self):
        rows = [_row(1, "ABC-1", "15 In Stock", 10), _row(2, "ABC-1", "15 In Stock", 10)]
        self.assertEqual(self.page(*rows)[1], [("ABC-1", "15 in stock, its 2 rows want 20 together")])
        self.assertEqual(self.page(rows[0], _row(2, "ABC-1", "15 In Stock", 5))[1], [])
        self.assertIn("want 30 together", self.page(rows[0], _row(2, "ABC-1", "15 In Stock", 20))[1][-1][1])

    def test_one_part_written_two_ways_is_added_up(self):
        for other in ("abc-1", "ABC 1", "ABC1", "ABC\u20111"):
            rows = _row(1, "ABC-1", "15 In Stock", 10), _row(2, other, "15 In Stock", 10)
            self.assertEqual(self.page(*rows)[1], [("ABC-1", f"15 in stock, its 2 rows want 20 together (also written {other})")])
        self.assertEqual(self.page(_row(1, "ABC-1.5", "15 In Stock", 10), _row(2, "ABC-15", "15 In Stock", 10))[1], [])
        for one, two in (("ABC1-10", "ABC11-0"), ("ABC1-10", "ABC110"), ("311-1-1-ND", "31-111-ND")):
            self.assertEqual(self.page(_row(1, one, "15 In Stock", 10), _row(2, two, "15 In Stock", 10))[1], [])
        rows = _row(1, "AB-C1-10-ND", "15 In Stock", 10), _row(2, "abc1 10 nd", "15 In Stock", 10)
        self.assertIn("want 20 together", self.page(*rows)[1][0][1])

    def test_assemblies_other_than_one_is_never_a_pass(self):
        row = _row(1, "ABC-1", "15 In Stock", 10)
        for old, new in (("1\n\n", "1,000\n\n"), ("1\n\n", "\n\n"), ("ASSEMBLIES", "")):
            _, short = dk.check_list(_raw(LIST_HEAD.replace(old, new, 1) + row))
            self.assertEqual([p for p, _ in short], ["ASSEMBLIES"], new)

    def test_missing_row_is_said(self):
        for nums in ((1, 3), (2, 3)):
            _, short = self.page(*(_row(k, f"ABC-{k}", "9 In Stock", 1) for k in nums))
            self.assertEqual([p for p, _ in short], ["?"], nums)

    def test_exit_codes(self):
        good = _raw(LIST_HEAD + _row(1, "ABC-1", "9 In Stock", 1))
        bad = _raw(LIST_HEAD + _row(1, "ABC-1", "0 In Stock", 1))
        self.assertEqual([dk.main(["--list", p]) for p in (good, bad, _raw("hello\n"), _raw(LIST_HEAD), "/no/such")],
                         [0, 1, 2, 2, 2])


REFUSED = "                  The following items were not added to your order due to an error.\n"


if __name__ == "__main__":
    unittest.main()
