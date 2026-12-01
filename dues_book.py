#!/usr/bin/env python3
"""dues-book: offline maintenance dues ledger for small housing societies.

Define what the monthly maintenance is made of (security, cleaning, lift,
water...), charge every flat with an itemized snapshot each month, record
payments, and show any flat exactly what its bill contains and what is still
due.

Zero-dependency. Python 3.9+. Single JSON store written with atomic replace.

Data model
----------
head:    id, name (unique), amount (rupees per flat per month)
flat:    id, label (unique, e.g. "A-101")
charge:  flat id, month (YYYY-MM), head name, amount (snapshot at charge time)
payment: id, flat id, month, amount, on (date)

Charging snapshots the current heads into per-flat charge lines, so changing
a head later never rewrites a bill that was already issued. Payments apply
against a flat's month total (the sum of its charge lines for that month).
"""

import argparse
import csv
import datetime
import json
import os
import sys
import tempfile
from decimal import Decimal, InvalidOperation

DB_VERSION = 1


class DuesError(Exception):
    """User-facing error: printed with exit code 2."""


def parse_money(value, field):
    try:
        amount = Decimal(str(value).strip())
    except (InvalidOperation, AttributeError):
        raise DuesError("invalid %s amount %r" % (field, value))
    return amount.quantize(Decimal("0.01"))


def parse_month(value):
    text = str(value).strip()
    try:
        year, month = text.split("-")
        datetime.date(int(year), int(month), 1)
    except (ValueError, AttributeError):
        raise DuesError("invalid month %r (want YYYY-MM)" % value)
    return "%04d-%02d" % (int(year), int(month))


def parse_date(value, field):
    try:
        return datetime.date.fromisoformat(str(value).strip()).isoformat()
    except (ValueError, AttributeError):
        raise DuesError("invalid %s date %r (want YYYY-MM-DD)" % (field, value))


def today_iso():
    return datetime.date.today().isoformat()


def empty_db():
    return {
        "version": DB_VERSION,
        "heads": [],
        "flats": [],
        "charges": [],
        "payments": [],
        "counters": {"flat": 0, "payment": 0},
    }


def load_db(path):
    if not os.path.exists(path):
        return empty_db()
    with open(path, "r", encoding="utf-8") as handle:
        try:
            data = json.load(handle)
        except json.JSONDecodeError as exc:
            raise DuesError("store %s is not valid JSON: %s" % (path, exc))
    if data.get("version") != DB_VERSION:
        raise DuesError("store %s has unsupported version %r" % (path, data.get("version")))
    return data


def save_db(path, data):
    directory = os.path.dirname(os.path.abspath(path))
    fd, tmp_path = tempfile.mkstemp(prefix=".dues-book-", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=2, sort_keys=True)
            handle.write("\n")
        os.replace(tmp_path, path)
    except BaseException:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def find_flat(data, label):
    for flat in data["flats"]:
        if flat["label"] == label or flat["id"] == label:
            return flat
    raise DuesError("unknown flat %r" % label)


def flat_month_charges(data, flat_id, month):
    return [c for c in data["charges"]
            if c["flat_id"] == flat_id and c["month"] == month]


def flat_month_paid(data, flat_id, month):
    return sum(Decimal(p["amount"]) for p in data["payments"]
               if p["flat_id"] == flat_id and p["month"] == month)


def flat_month_total(data, flat_id, month):
    return sum(Decimal(c["amount"]) for c in flat_month_charges(data, flat_id, month))


def cmd_add_head(args):
    data = load_db(args.db)
    amount = parse_money(args.amount, "head amount")
    if amount <= 0:
        raise DuesError("head amount must be positive")
    name = args.name.strip().lower()
    if not name:
        raise DuesError("head name is empty")
    if any(h["name"] == name for h in data["heads"]):
        raise DuesError("a head named %r already exists" % name)
    data["heads"].append({"name": name, "amount": str(amount)})
    save_db(args.db, data)
    print("added head %r at %.2f per flat per month" % (name, amount))


def cmd_add_flat(args):
    data = load_db(args.db)
    label = args.label.strip()
    if not label:
        raise DuesError("flat label is empty")
    if any(f["label"] == label for f in data["flats"]):
        raise DuesError("a flat named %r already exists" % label)
    data["counters"]["flat"] += 1
    flat_id = "F%d" % data["counters"]["flat"]
    data["flats"].append({"id": flat_id, "label": label})
    save_db(args.db, data)
    print("added flat %s %r" % (flat_id, label))


def cmd_charge(args):
    data = load_db(args.db)
    month = parse_month(args.month)
    if not data["heads"]:
        raise DuesError("no heads defined yet (use add-head first)")
    if not data["flats"]:
        raise DuesError("no flats added yet (use add-flat first)")
    already = [c["flat_id"] for c in data["charges"] if c["month"] == month]
    if already:
        raise DuesError("month %s is already charged (use a new month or remove nothing; "
                        "charged months are frozen)" % month)
    total = Decimal("0")
    for flat in data["flats"]:
        for head in data["heads"]:
            data["charges"].append({
                "flat_id": flat["id"],
                "month": month,
                "head": head["name"],
                "amount": head["amount"],
            })
            total += Decimal(head["amount"])
    save_db(args.db, data)
    per_flat = sum(Decimal(h["amount"]) for h in data["heads"])
    print("charged %d flat(s) for %s: %.2f each (%.2f total)"
          % (len(data["flats"]), month, per_flat, total))


def cmd_pay(args):
    data = load_db(args.db)
    flat = find_flat(data, args.flat)
    month = parse_month(args.month)
    amount = parse_money(args.amount, "payment")
    if amount <= 0:
        raise DuesError("payment amount must be positive")
    if not flat_month_charges(data, flat["id"], month):
        raise DuesError("flat %r has no charges for %s (run charge first)"
                        % (flat["label"], month))
    on = parse_date(args.on, "payment") if args.on else today_iso()
    outstanding = flat_month_total(data, flat["id"], month) - \
        flat_month_paid(data, flat["id"], month)
    if amount > outstanding:
        raise DuesError("payment %.2f exceeds outstanding %.2f for %s"
                        % (amount, outstanding, month))
    data["counters"]["payment"] += 1
    data["payments"].append({
        "id": "Y%d" % data["counters"]["payment"],
        "flat_id": flat["id"],
        "month": month,
        "amount": str(amount),
        "on": on,
    })
    save_db(args.db, data)
    left = outstanding - amount
    print("recorded payment Y%d: %s %s %.2f on %s (outstanding now %.2f)"
          % (data["counters"]["payment"], flat["label"], month, amount, on, left))


def cmd_breakdown(args):
    data = load_db(args.db)
    flat = find_flat(data, args.flat)
    month = parse_month(args.month)
    charges = flat_month_charges(data, flat["id"], month)
    if not charges:
        raise DuesError("flat %r has no charges for %s" % (flat["label"], month))
    print("%s breakdown for %s:" % (flat["label"], month))
    for charge in charges:
        print("  %s: %.2f" % (charge["head"], Decimal(charge["amount"])))
    total = flat_month_total(data, flat["id"], month)
    paid = flat_month_paid(data, flat["id"], month)
    print("  total: %.2f, paid: %.2f, outstanding: %.2f"
          % (total, paid, total - paid))


def cmd_status(args):
    data = load_db(args.db)
    month = parse_month(args.month)
    rows = [f for f in data["flats"] if flat_month_charges(data, f["id"], month)]
    if not rows:
        print("no charges for %s" % month)
        return
    total_due = Decimal("0")
    total_paid = Decimal("0")
    for flat in sorted(rows, key=lambda f: f["label"]):
        due = flat_month_total(data, flat["id"], month)
        paid = flat_month_paid(data, flat["id"], month)
        total_due += due
        total_paid += paid
        state = "PAID" if paid >= due else ("part-paid" if paid > 0 else "unpaid")
        print("%s: %.2f due, %.2f paid, %.2f outstanding (%s)"
              % (flat["label"], due, paid, due - paid, state))
    print("month %s: %.2f due, %.2f collected, %.2f outstanding"
          % (month, total_due, total_paid, total_due - total_paid))


def cmd_report(args):
    data = load_db(args.db)
    month = parse_month(args.month)
    charges = [c for c in data["charges"] if c["month"] == month]
    if not charges:
        print("no charges for %s" % month)
        return
    print("dues-book report for %s" % month)
    by_head = {}
    for charge in charges:
        by_head.setdefault(charge["head"], Decimal("0"))
        by_head[charge["head"]] += Decimal(charge["amount"])
    for head in sorted(by_head):
        print("  %s: %.2f billed across flats" % (head, by_head[head]))
    flats = {c["flat_id"] for c in charges}
    paid = sum(Decimal(p["amount"]) for p in data["payments"] if p["month"] == month)
    print("  flats charged: %d, total billed: %.2f, collected: %.2f"
          % (len(flats), sum(by_head.values()), paid))


def cmd_export(args):
    data = load_db(args.db)
    labels = {f["id"]: f["label"] for f in data["flats"]}
    with open(args.out, "w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["kind", "flat", "month", "head", "amount", "on"])
        for charge in sorted(data["charges"],
                             key=lambda c: (c["month"], labels.get(c["flat_id"], ""),
                                            c["head"])):
            writer.writerow(["charge", labels.get(charge["flat_id"], charge["flat_id"]),
                             charge["month"], charge["head"], charge["amount"], ""])
        for payment in sorted(data["payments"],
                              key=lambda p: (p["month"], labels.get(p["flat_id"], ""),
                                             int(p["id"][1:]))):
            writer.writerow(["payment", labels.get(payment["flat_id"], payment["flat_id"]),
                             payment["month"], "", payment["amount"], payment["on"]])
    print("wrote %s" % args.out)


def build_parser():
    parser = argparse.ArgumentParser(
        prog="dues-book",
        description="Offline housing-society maintenance dues ledger "
                    "(zero-dependency).")
    parser.add_argument("--db", default="dues-book.json",
                        help="path to the JSON store (default: dues-book.json)")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("add-head", help="define a monthly expense head")
    p.add_argument("name", help="head name, e.g. security")
    p.add_argument("--amount", required=True, help="rupees per flat per month")
    p.set_defaults(func=cmd_add_head)

    p = sub.add_parser("add-flat", help="add a flat")
    p.add_argument("label", help="flat label, e.g. A-101")
    p.set_defaults(func=cmd_add_flat)

    p = sub.add_parser("charge", help="freeze this month's heads into per-flat bills")
    p.add_argument("--month", required=True, help="YYYY-MM")
    p.set_defaults(func=cmd_charge)

    p = sub.add_parser("pay", help="record a payment against a flat's month")
    p.add_argument("flat", help="flat label or id")
    p.add_argument("--month", required=True, help="YYYY-MM")
    p.add_argument("--amount", required=True, help="rupees")
    p.add_argument("--on", help="payment date YYYY-MM-DD (default: today)")
    p.set_defaults(func=cmd_pay)

    p = sub.add_parser("breakdown", help="itemized bill for one flat and month")
    p.add_argument("flat", help="flat label or id")
    p.add_argument("--month", required=True, help="YYYY-MM")
    p.set_defaults(func=cmd_breakdown)

    p = sub.add_parser("status", help="collection status for a month")
    p.add_argument("--month", required=True, help="YYYY-MM")
    p.set_defaults(func=cmd_status)

    p = sub.add_parser("report", help="per-head billing totals for a month")
    p.add_argument("--month", required=True, help="YYYY-MM")
    p.set_defaults(func=cmd_report)

    p = sub.add_parser("export", help="write charges and payments to a CSV")
    p.add_argument("out", help="output CSV path")
    p.set_defaults(func=cmd_export)

    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        args.func(args)
    except DuesError as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
