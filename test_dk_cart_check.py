#!/usr/bin/env python3
"""Tests for dk_cart_check.py. Run: python3 -I test_dk_cart_check.py"""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dk_cart_check as dk  # noqa: E402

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
        self.assertEqual(self.keys("311-1344-1-ND,CC0603,YAGEO,24,C4,,\n311-5.10KHRCT-ND,RC0603,YAGEO,5,R1,,\n"), (2, []))

    def test_reel_numbers_flagged(self):
        n, keys = self.keys("311-1344-2-ND,X,Y,24,C4,,\n311-5.10KHRTR-ND,Z,Y,5,R1,,\n")
        self.assertEqual(keys, ["reel", "reel"])

    def test_digireel_is_warning_only(self):
        self.assertEqual(self.keys("296-1-6-ND,X,Y,1,U1,,\n")[1], ["digireel"])
        self.assertEqual(dk.main([_csv("296-1-6-ND,X,Y,1,U1,,\n")]), 0)

    def test_cut_off_number(self):
        self.assertEqual(self.keys("1276-CL21A106KAYNN,X,Y,4,C1,,\n")[1], ["shape"])

    def test_mpn_only_and_repeat_and_qty(self):
        _, keys = self.keys(",SMF5.0A,Littelfuse,1,D1,,\n,SMF5.0A,Littelfuse,0,D2,,\n")
        self.assertEqual(keys, ["mpn_only", "mpn_only", "qty", "repeat"])
        self.assertEqual(dk.main([_csv(",SMF5.0A,Littelfuse,1,D1,,\n")]), 1)

    def test_unknown_header_is_an_error(self):  # review 1
        path = _raw("DK Part #x,Mfr Part #x,Qty\n311-1344-2-ND,X,5\n")
        self.assertRaises(dk.InputError, dk.check_bom, path)
        self.assertEqual(dk.main([path]), 2)
        self.assertEqual(dk.main([path + ".missing"]), 2)

    def test_line_numbers_follow_the_file(self):  # review 2
        _, found = dk.check_bom(_csv('\n\n,X,Y,1,"R1\nR2",,\n311-1344-2-ND,Z,Y,5,C1,,\n'))
        self.assertIn((6, "311-1344-2-ND", "reel"), found)

    def test_cp1252_file(self):  # review 3
        fd, path = tempfile.mkstemp(suffix=".csv")
        with os.fdopen(fd, "wb") as fh:
            fh.write((HEAD + "311-1344-1-ND,X,Y,2,C1,10\xb5F,\n").encode("cp1252"))
        self.assertEqual(self.keys_path(path), (1, []))

    def keys_path(self, path):
        n, found = dk.check_bom(path)
        return n, sorted(k for _, _, k in found)

    def test_dkr_digireel_and_spreadsheet_quantities(self):  # review 7, 8
        self.assertEqual(self.keys('MCP1700T-3302E/TTDKR-ND,X,Y,"1,000",U1,,\n311-1-1-ND,X,Y,10.0,R1,,\n')[1],
                         ["digireel"])

    def test_obsolete_note(self):  # review 9
        self.assertEqual(self.keys("311-1344-1-ND,X,Y,2,C1,,obsolete at Digi-Key\n")[1], ["obsolete"])
        self.assertEqual(self.keys("311-1344-1-ND,X,Y,2,C1,cap,Samsung original is obsolete\n")[1], [])
        self.assertEqual(self.keys("311-1344-1-ND,X,Y,2,C1,obsolete,\n")[1], ["obsolete"])

    def test_repeat_is_a_warning(self):  # review 11
        path = _csv("311-1-1-ND,X,Y,1,R1,,\n311-1-1-ND,X,Y,1,R2,,\n")
        self.assertEqual(self.keys_path(path)[1], ["repeat"])
        self.assertEqual(dk.main([path]), 0)

    def test_space_in_number(self):  # review 12
        self.assertEqual(self.keys("311 1344-1-ND,X,Y,1,R1,,\nX-ND,X,Y,1,R2,,\n")[1], ["shape", "shape"])


CART = """
                  1276-2908-2-ND
                  CL21A226MAQNNNE
          1       Samsung Electro-Mechanics                7                    Backorder              0.00000        $0.00
                                                   This item is obsolete; limited quantity available.

                  The following items were not added to your order due to an error.

                     311-1344-2-ND                24                doxie-core: C4      Valid options are:

                                                                                                 Duplicate manufacturer part,
                     SMF5.0A                      1                 doxie-core: D1

                                                                                         Quantity Unavailable In
                     455-SM02B-SRSS-TBT           1          doxie-core: J4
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
        self.assertEqual([p for p, _ in refused], ["311-1344-2-ND", "SMF5.0A", "455-SM02B-SRSS-TBT"])
        self.assertEqual([p for p, _ in held], ["1276-2908-2-ND"])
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
                     311-9999-1-ND                3                doxie-core: R1
              1

                                                                       This part is obsolete
                     ABC-OLD                      2                doxie-core: U9
              2
        Cart Summary
        Total                                                    * $5.00
""")
        self.assertEqual(held, [])
        self.assertEqual(refused[0][0], "311-9999-1-ND")
        self.assertIn("Part number not found", refused[0][1])
        self.assertEqual(refused[1], ("ABC-OLD", "obsolete: choose a stocked replacement"))

    def test_row_number_on_part_line(self):  # review 5
        _, refused, _ = self.cart(REFUSED + """
                                                                       Quantity Unavailable In
                     490-1037-2-ND                5                doxie-core: FB1
              5

                                                                       Quantity Unavailable In
              6      SHRV                         2                doxie-core: J2
""")
        self.assertEqual([p for p, _ in refused], ["490-1037-2-ND", "SHRV"])

    def test_good_cart_passes(self):
        fd, path = tempfile.mkstemp(suffix=".txt")
        with os.fdopen(fd, "w") as fh:
            fh.write("        Total                     * $12.34\n")
        self.assertEqual(dk.main(["--cart", path]), 0)


REFUSED = "                  The following items were not added to your order due to an error.\n"


if __name__ == "__main__":
    unittest.main()
