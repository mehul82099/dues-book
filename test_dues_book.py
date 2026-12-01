import csv
import json
import os
import subprocess
import sys
import tempfile
import unittest

REPO_ROOT = os.path.dirname(os.path.abspath(__file__))
CLI = os.path.join(REPO_ROOT, "dues_book.py")


def run_cli(db, *args):
    cmd = [sys.executable, CLI, "--db", db] + list(args)
    return subprocess.run(cmd, capture_output=True, text=True, cwd=REPO_ROOT)


class DuesBookTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.tmp.name, "store.json")

    def tearDown(self):
        self.tmp.cleanup()

    def load_db(self):
        with open(self.db, "r", encoding="utf-8") as handle:
            return json.load(handle)

    def add_head(self, name="security", amount="600.00"):
        result = run_cli(self.db, "add-head", name, "--amount", amount)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result

    def add_flat(self, label="A-101"):
        result = run_cli(self.db, "add-flat", label)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result

    def charge(self, month="2026-11", expect=0):
        result = run_cli(self.db, "charge", "--month", month)
        self.assertEqual(result.returncode, expect, result.stderr or result.stdout)
        return result

    def pay(self, flat, month, amount, on=None, expect=0):
        args = ["pay", flat, "--month", month, "--amount", amount]
        if on:
            args += ["--on", on]
        result = run_cli(self.db, *args)
        self.assertEqual(result.returncode, expect, result.stderr or result.stdout)
        return result

    def setup_two_heads_two_flats(self):
        self.add_head("security", "600.00")
        self.add_head("cleaning", "400.00")
        self.add_flat("A-101")
        self.add_flat("A-102")

    def test_add_head(self):
        result = self.add_head()
        self.assertIn("added head 'security' at 600.00", result.stdout)

    def test_add_head_duplicate(self):
        self.add_head()
        result = run_cli(self.db, "add-head", "Security", "--amount", "100")
        self.assertEqual(result.returncode, 2)
        self.assertIn("already exists", result.stderr)

    def test_add_head_bad_amount(self):
        result = run_cli(self.db, "add-head", "lift", "--amount", "abc")
        self.assertEqual(result.returncode, 2)
        self.assertIn("invalid", result.stderr)

    def test_add_head_nonpositive(self):
        result = run_cli(self.db, "add-head", "lift", "--amount", "0")
        self.assertEqual(result.returncode, 2)
        self.assertIn("positive", result.stderr)

    def test_add_flat_duplicate(self):
        self.add_flat()
        result = run_cli(self.db, "add-flat", "A-101")
        self.assertEqual(result.returncode, 2)
        self.assertIn("already exists", result.stderr)

    def test_charge_snapshots_heads(self):
        self.setup_two_heads_two_flats()
        result = self.charge("2026-11")
        self.assertIn("charged 2 flat(s) for 2026-11: 1000.00 each (2000.00 total)",
                      result.stdout)
        data = self.load_db()
        self.assertEqual(len(data["charges"]), 4)
        # Changing a head afterwards does not rewrite the frozen month.
        self.add_head("lift", "200.00")
        data = self.load_db()
        nov = [c for c in data["charges"] if c["month"] == "2026-11"]
        self.assertEqual(len(nov), 4)

    def test_charge_twice_same_month_rejected(self):
        self.setup_two_heads_two_flats()
        self.charge("2026-11")
        result = self.charge("2026-11", expect=2)
        self.assertIn("already charged", result.stderr)

    def test_charge_without_heads(self):
        self.add_flat()
        result = self.charge("2026-11", expect=2)
        self.assertIn("no heads defined", result.stderr)

    def test_charge_without_flats(self):
        self.add_head()
        result = self.charge("2026-11", expect=2)
        self.assertIn("no flats added", result.stderr)

    def test_charge_bad_month(self):
        self.setup_two_heads_two_flats()
        result = run_cli(self.db, "charge", "--month", "2026-13")
        self.assertEqual(result.returncode, 2)
        self.assertIn("invalid month", result.stderr)

    def test_pay_full(self):
        self.setup_two_heads_two_flats()
        self.charge("2026-11")
        result = self.pay("A-101", "2026-11", "1000.00", on="2026-11-05")
        self.assertIn("outstanding now 0.00", result.stdout)

    def test_pay_partial_then_rest(self):
        self.setup_two_heads_two_flats()
        self.charge("2026-11")
        self.pay("A-101", "2026-11", "400.00", on="2026-11-05")
        result = self.pay("A-101", "2026-11", "600.00", on="2026-11-20")
        self.assertIn("outstanding now 0.00", result.stdout)

    def test_pay_overpayment_rejected(self):
        self.setup_two_heads_two_flats()
        self.charge("2026-11")
        result = self.pay("A-101", "2026-11", "1000.01", on="2026-11-05", expect=2)
        self.assertIn("exceeds outstanding", result.stderr)
        self.pay("A-101", "2026-11", "600.00", on="2026-11-05")
        result = self.pay("A-101", "2026-11", "400.01", on="2026-11-06", expect=2)
        self.assertIn("exceeds outstanding 400.00", result.stderr)

    def test_pay_without_charges(self):
        self.setup_two_heads_two_flats()
        result = self.pay("A-101", "2026-11", "100.00", on="2026-11-05", expect=2)
        self.assertIn("no charges for 2026-11", result.stderr)

    def test_pay_unknown_flat(self):
        self.setup_two_heads_two_flats()
        self.charge("2026-11")
        result = run_cli(self.db, "pay", "Z-999", "--month", "2026-11",
                         "--amount", "100")
        self.assertEqual(result.returncode, 2)
        self.assertIn("unknown flat", result.stderr)

    def test_pay_bad_amount(self):
        self.setup_two_heads_two_flats()
        self.charge("2026-11")
        result = self.pay("A-101", "2026-11", "-10", on="2026-11-05", expect=2)
        self.assertIn("positive", result.stderr)

    def test_breakdown_itemized(self):
        self.setup_two_heads_two_flats()
        self.charge("2026-11")
        self.pay("A-101", "2026-11", "400.00", on="2026-11-05")
        result = run_cli(self.db, "breakdown", "A-101", "--month", "2026-11")
        self.assertIn("security: 600.00", result.stdout)
        self.assertIn("cleaning: 400.00", result.stdout)
        self.assertIn("total: 1000.00, paid: 400.00, outstanding: 600.00",
                      result.stdout)

    def test_breakdown_no_charges(self):
        self.setup_two_heads_two_flats()
        result = run_cli(self.db, "breakdown", "A-101", "--month", "2026-11")
        self.assertEqual(result.returncode, 2)
        self.assertIn("no charges", result.stderr)

    def test_status_states(self):
        self.setup_two_heads_two_flats()
        self.charge("2026-11")
        self.pay("A-101", "2026-11", "1000.00", on="2026-11-05")
        self.pay("A-102", "2026-11", "250.00", on="2026-11-06")
        result = run_cli(self.db, "status", "--month", "2026-11")
        self.assertIn("A-101: 1000.00 due, 1000.00 paid, 0.00 outstanding (PAID)",
                      result.stdout)
        self.assertIn("A-102: 1000.00 due, 250.00 paid, 750.00 outstanding (part-paid)",
                      result.stdout)
        self.assertIn("month 2026-11: 2000.00 due, 1250.00 collected, 750.00 outstanding",
                      result.stdout)

    def test_status_unpaid(self):
        self.setup_two_heads_two_flats()
        self.charge("2026-11")
        result = run_cli(self.db, "status", "--month", "2026-11")
        self.assertIn("(unpaid)", result.stdout)

    def test_status_no_charges(self):
        result = run_cli(self.db, "status", "--month", "2026-11")
        self.assertIn("no charges for 2026-11", result.stdout)

    def test_report_per_head(self):
        self.setup_two_heads_two_flats()
        self.charge("2026-11")
        self.add_head("lift", "200.00")
        # lift head added after charging: not part of November.
        result = run_cli(self.db, "report", "--month", "2026-11")
        self.assertIn("security: 1200.00 billed across flats", result.stdout)
        self.assertIn("cleaning: 800.00 billed across flats", result.stdout)
        self.assertNotIn("lift", result.stdout)
        self.assertIn("flats charged: 2, total billed: 2000.00, collected: 0.00",
                      result.stdout)

    def test_report_no_charges(self):
        result = run_cli(self.db, "report", "--month", "2026-11")
        self.assertIn("no charges for 2026-11", result.stdout)

    def test_export_csv(self):
        self.setup_two_heads_two_flats()
        self.charge("2026-11")
        self.pay("A-101", "2026-11", "1000.00", on="2026-11-05")
        out = os.path.join(self.tmp.name, "out.csv")
        result = run_cli(self.db, "export", out)
        self.assertEqual(result.returncode, 0, result.stderr)
        with open(out, newline="", encoding="utf-8") as handle:
            rows = list(csv.DictReader(handle))
        kinds = [r["kind"] for r in rows]
        self.assertEqual(kinds.count("charge"), 4)
        self.assertEqual(kinds.count("payment"), 1)
        payment_row = [r for r in rows if r["kind"] == "payment"][0]
        self.assertEqual(payment_row["flat"], "A-101")
        self.assertEqual(payment_row["on"], "2026-11-05")

    def test_persistence_across_invocations(self):
        self.setup_two_heads_two_flats()
        self.charge("2026-11")
        result = run_cli(self.db, "status", "--month", "2026-11")
        self.assertIn("A-101", result.stdout)

    def test_store_file_valid_json_no_temp_leftovers(self):
        self.setup_two_heads_two_flats()
        self.charge("2026-11")
        with open(self.db, "r", encoding="utf-8") as handle:
            self.assertEqual(json.load(handle)["version"], 1)
        leftovers = [n for n in os.listdir(self.tmp.name)
                     if n.startswith(".dues-book-")]
        self.assertEqual(leftovers, [])

    def test_corrupt_store_rejected(self):
        with open(self.db, "w", encoding="utf-8") as handle:
            handle.write("{bad")
        result = run_cli(self.db, "status", "--month", "2026-11")
        self.assertEqual(result.returncode, 2)
        self.assertIn("not valid JSON", result.stderr)

    def test_unsupported_version_rejected(self):
        with open(self.db, "w", encoding="utf-8") as handle:
            json.dump({"version": 99}, handle)
        result = run_cli(self.db, "status", "--month", "2026-11")
        self.assertEqual(result.returncode, 2)
        self.assertIn("unsupported version", result.stderr)

    def test_paise_precision(self):
        self.add_head("water", "99.99")
        self.add_flat("B-1")
        self.charge("2026-11")
        self.pay("B-1", "2026-11", "99.99", on="2026-11-05")
        result = run_cli(self.db, "status", "--month", "2026-11")
        self.assertIn("0.00 outstanding (PAID)", result.stdout)

    def test_months_are_independent(self):
        self.setup_two_heads_two_flats()
        self.charge("2026-11")
        self.charge("2026-12")
        self.pay("A-101", "2026-11", "1000.00", on="2026-11-05")
        nov = run_cli(self.db, "status", "--month", "2026-11")
        dec = run_cli(self.db, "status", "--month", "2026-12")
        self.assertIn("A-101: 1000.00 due, 1000.00 paid", nov.stdout)
        self.assertIn("A-101: 1000.00 due, 0.00 paid", dec.stdout)


if __name__ == "__main__":
    unittest.main()
