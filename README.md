# dues-book

Offline maintenance dues ledger for small housing societies. Define what the
monthly maintenance is made of (security, cleaning, lift, water), charge
every flat with an itemized snapshot each month, record payments, and show
any flat exactly what its bill contains and what is still due. The answer to
"1250 kis cheez ka hai" without a WhatsApp argument.

Zero dependencies. Python 3.9+. Single file. Data lives in one JSON store
written with atomic replace.

## Why this exists

Razorpay's [Fix My Itch](https://razorpay.com/m/fix-my-itch/) list includes
the problem "Why do apartment maintenance payments lack itemized
breakdowns?" (Payment Issues, itch score 72.2, entry re-verified live on the
itch page on 2026-12-01). The list is AI-curated from crowdsourced problems;
inclusion is not proof of market demand. This tool is for the society
committee side: it makes the itemized bill exist, per flat, every month.

## Landscape (checked 2026-12-01)

A web search on 2026-12-01 for housing society maintenance billing software
surfaced several commercial products: Mygate ERP, OGSetu, SocioPlex,
KeyMatrix, BuildingSetup, Futrahood, HousingMS, Ekvasa, and others. Society
billing is a well-covered SaaS category, usually bundled with gate
management and payment collection; this repo makes no uniqueness claim. It
differs only in scope: free, offline, single file, no resident app or
payment gateway - a ledger a small self-managed society can run from one
computer.

## Install

```sh
curl -O https://raw.githubusercontent.com/mehul82099/dues-book/main/dues_book.py
python3 dues_book.py --help
```

No pip install, no dependencies. Python 3.9 or newer.

## Usage

The demo below was run verbatim. Define heads, add flats, charge the month
(this freezes the current heads into per-flat bills), then record payments:

```console
$ python3 dues_book.py --db demo.json add-head security --amount 600.00
added head 'security' at 600.00 per flat per month
$ python3 dues_book.py --db demo.json add-head cleaning --amount 400.00
added head 'cleaning' at 400.00 per flat per month
$ python3 dues_book.py --db demo.json add-head lift --amount 250.00
added head 'lift' at 250.00 per flat per month
$ python3 dues_book.py --db demo.json add-flat A-101
added flat F1 'A-101'
$ python3 dues_book.py --db demo.json add-flat A-102
added flat F2 'A-102'
$ python3 dues_book.py --db demo.json add-flat B-201
added flat F3 'B-201'
$ python3 dues_book.py --db demo.json charge --month 2026-11
charged 3 flat(s) for 2026-11: 1250.00 each (3750.00 total)
$ python3 dues_book.py --db demo.json pay A-101 --month 2026-11 --amount 1250.00 --on 2026-11-05
recorded payment Y1: A-101 2026-11 1250.00 on 2026-11-05 (outstanding now 0.00)
$ python3 dues_book.py --db demo.json pay A-102 --month 2026-11 --amount 600.00 --on 2026-11-08
recorded payment Y2: A-102 2026-11 600.00 on 2026-11-08 (outstanding now 650.00)
```

The itemized bill any flat can ask for, plus collection status:

```console
$ python3 dues_book.py --db demo.json breakdown A-101 --month 2026-11
A-101 breakdown for 2026-11:
  security: 600.00
  cleaning: 400.00
  lift: 250.00
  total: 1250.00, paid: 1250.00, outstanding: 0.00
$ python3 dues_book.py --db demo.json status --month 2026-11
A-101: 1250.00 due, 1250.00 paid, 0.00 outstanding (PAID)
A-102: 1250.00 due, 600.00 paid, 650.00 outstanding (part-paid)
B-201: 1250.00 due, 0.00 paid, 1250.00 outstanding (unpaid)
month 2026-11: 3750.00 due, 1850.00 collected, 1900.00 outstanding
$ python3 dues_book.py --db demo.json report --month 2026-11
dues-book report for 2026-11
  cleaning: 1200.00 billed across flats
  lift: 750.00 billed across flats
  security: 1800.00 billed across flats
  flats charged: 3, total billed: 3750.00, collected: 1850.00
```

Export everything for a spreadsheet or the AGM:

```console
$ python3 dues_book.py --db demo.json export november.csv
wrote november.csv
```

## How charging works

`charge --month YYYY-MM` snapshots the current heads into per-flat charge
lines. A charged month is frozen: charging the same month twice is rejected,
and heads added or changed afterwards only affect future months. Payments
apply against a flat's month total; partial payments are fine, overpayment
beyond the outstanding amount is rejected. Every amount is rupees to the
paisa.

## Limits

- A ledger, not a collection tool: it does not send payment links,
  reminders or receipts, and has no UPI or gateway integration.
- Every flat pays the same per-head amount; no sq-ft based or per-head
  per-wing rates, no late fees or interest.
- Heads apply from the month after they are defined; there is no retroactive
  edit of a frozen month (charge a correction head next month instead).
- Not accounting, audit, tax or society-law advice.
- Durability is limited to the tested behavior: the JSON store is written by
  atomic replace, so a failed write does not truncate the previous store.
  Keep your own backups; nothing else is guaranteed.

## Tests

```sh
python3 -m unittest -v
```

30 tests cover head/flat validation, charge-time snapshotting (frozen months
never rewritten), double-charge rejection, partial and full payments,
overpayment rejection, itemized breakdowns, paid/part-paid/unpaid status,
per-head report totals, month independence, CSV export, persistence, corrupt
and wrong-version stores, and atomic-write behavior. CI runs the same suite
on Ubuntu and Windows with Python 3.9 and 3.13.

## License

MIT. Copyright (c) 2026 Mehul Jhabak. See [LICENSE](LICENSE).
