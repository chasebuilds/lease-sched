# lease-sched

Lease accounting schedules for small companies and bookkeepers. Give it a lease register (CSV or
xlsx) and a TOML settings file; it builds monthly liability and right-of-use (ROU) asset schedules,
balanced journal entries, a roll-forward, a maturity analysis and the usual weighted-average
disclosures, under an ASC 842 style two-model approach or an IFRS 16 single-model mode.

> **Not accounting advice.** This is a calculator. It is not a substitute for an accountant or an
> auditor. It does not decide your lease term, your discount rate, whether a contract contains a
> lease, or how a lease should be classified; you supply those judgments and it does the arithmetic.
> The descriptions of ASC 842 and IFRS 16 in this README and in the code are summarized from general
> knowledge, not quoted from the standards. No source was fetched or read while writing this
> project, so none is cited. Check the standards and your auditor before relying on any output.

![Overview](docs/overview.png)

- Stdlib only at runtime. `openpyxl` is an optional extra for xlsx input and output.
- Money is `Decimal` everywhere; amounts are never floats.
- No network access. The HTML report is one self-contained file (no web fonts, no CDN scripts),
  with light and dark themes.
- Synthetic example data only. Lease names are generic ("Office suite 3B"); no real companies.

## Install and run

```bash
pip install -e ".[xlsx]"                 # plain `pip install -e .` for CSV/JSON/HTML only
lease-sched generate --out examples      # synthetic register.csv + settings.toml
lease-sched run --out out                # schedules, entries, roll-forward, maturity, reports
lease-sched run --out out --standard ifrs16 --period 2026-06
lease-sched je --period 2026-03          # one month of journal entries, checks they balance
lease-sched eval                         # engine vs independent closed-form model
```

`run` and `je` read `examples/register.csv` and `examples/settings.toml` unless you pass
`--register` and `--settings`. `run --formats csv,json,xlsx,html` picks outputs (default all).

Outputs of `run` (in `--out`):

| File | Contents |
|---|---|
| `schedules.csv` | one row per lease month: liability, payment, interest, ROU, expense lines, events |
| `journal_entries.csv` | every entry from commencement through the reporting period |
| `journal_entries_YYYY-MM.csv` | the reporting month only |
| `rollforward.csv` | liability and ROU movement for the 12 months ending at the reporting period |
| `maturity.csv` | undiscounted payments by year, less imputed interest, equals the liability |
| `classification.csv` | model used per lease, the five ASC 842 tests and their ratios |
| `trial_balance.csv` | account balances from all entries through the reporting period |
| `disclosures.json` | balances, current/noncurrent split, weighted averages, 12-month lease cost, maturity, events |
| `lease_schedules.xlsx` | all of the above plus one schedule sheet per lease (needs the `xlsx` extra) |
| `report.html` | the glass report: overview, leases, schedule, maturity, roll-forward, entries, method |

![Maturity](docs/maturity.png)

## The register

One row per lease. Headers are matched after lowercasing and turning spaces into underscores.

| Column | Meaning | Default |
|---|---|---|
| `lease_id` | unique id | required |
| `commencement` | commencement date, ISO `YYYY-MM-DD` | required |
| `term_months` | lease term in months; a whole number of payment periods | required |
| `payment` | base payment per period, before escalation | required |
| `discount_rate_pct` | annual rate in percent (6.5 = 6.5%) | required |
| `description`, `asset_class` | free text | |
| `frequency` | `monthly`, `quarterly`, `semiannual`, `annual` | monthly |
| `timing` | `advance` (start of period) or `arrears` (end of period) | arrears |
| `escalation_pct` | annual step-up in percent, compounding every 12 months from commencement | 0 |
| `free_rent_months` | payment periods that start inside this window pay nothing | 0 |
| `idc` | initial direct costs | 0 |
| `incentives` | lease incentives received | 0 |
| `prepaid_rent` | payments made before commencement | 0 |
| `classification` | `auto`, `finance` or `operating` (override wins over the helper) | auto |
| `transfer_ownership`, `purchase_option_certain`, `specialized` | yes/no inputs for the tests | no |
| `economic_life_months` | remaining economic life of the asset, for the term test | blank = not tested |
| `fair_value` | fair value of the asset, for the PV test and the IFRS low-value check | blank = not tested |

## Settings (TOML)

```toml
[general]
standard = "asc842"          # or "ifrs16"
reporting_period = "2026-12"
entity = "Example Entity"

[classification]             # common practice thresholds, not rules
term_threshold = 0.75        # lease term / remaining economic life
pv_threshold = 0.90          # PV of lease payments / fair value

[asc842]
short_term_election = true   # 12 months or less, no purchase option: straight-line, off balance sheet

[ifrs16]
short_term_exemption = true
low_value_threshold = 5000   # asset value at or below this is exempt; 0 turns it off

[accounts]                   # any key you leave out keeps its default
rou_asset = "1610 Right-of-use asset"
lease_liability = "2610 Lease liability"
cash = "1000 Cash"
# also: prepaid_rent, deferred_rent, interest_expense, amortization_expense,
#       lease_cost, exempt_cost, gain_loss

[[modifications]]            # remeasure at a new rate: extend and/or change the payment
lease_id = "L-003"
effective = "2026-04-01"
kind = "modify"
extend_months = 24
new_payment = "21000"        # optional; applies to every payment due after the effective date
new_rate_pct = "7.25"        # required for a modification

[[modifications]]
lease_id = "L-006"
effective = "2026-08-01"
kind = "terminate"
termination_payment = "10875"
```

## How the numbers are built

**Discounting convention.** The discount rate is an annual nominal rate compounded monthly. The
monthly rate is `r = annual / 12`, and a payment `t` months after commencement is discounted by
`(1 + r) ** -t`. A 6% rate is 0.5% a month, an effective annual rate of about 6.168%. Annual or
quarterly payments are discounted with the same monthly rate. If your policy uses an effective
annual rate, convert it to the nominal monthly-compounded rate before entering it.

**Timing.** Time is counted in whole months. Commencement is treated as the first day of its
month (no daily proration). A payment period that starts at month `s` and lasts `f` months is paid
at `t = s` in advance or `t = s + f` in arrears. Escalation uses the period's start month to decide
which lease year it is in. Each escalated payment is rounded to cents, because it is cash.

**Initial measurement.** Liability = PV of all scheduled payments (a payment due at commencement is
included and paid in month 1). ROU asset = liability + initial direct costs + prepaid rent -
incentives. A register row where incentives exceed the rest is rejected.

**Liability.** Effective interest, carried unrounded: `L = (L - advance payment) * (1 + r) -
arrears payment`. Each month the balance is reported rounded to cents (half up), and the reported
interest is the amount that makes the row tie: `interest = close - open + payment`. That keeps
every row, entry and roll-forward exact in cents while the balance stays within half a cent of the
true present value. The last month closes at exactly zero.

**Finance model.** Interest as above plus straight-line ROU amortization over the remaining term of
the current segment (from commencement, or from the last remeasurement). The asset is amortized over
the lease term even when ownership transfers; use a shorter term in the register if that is not
your policy.

**Operating model (ASC 842).** One straight-line lease cost per month: (remaining payments + ROU -
liability) spread evenly over the remaining months. The ROU asset reduction is the plug: straight-line
cost minus liability accretion. Total cost over the life is the payments, plus prepaid rent and
IDC, less incentives.

**Straight-line rounding.** Even spreads use cumulative rounding: month `j` gets
`round(total * j / n) - round(total * (j - 1) / n)`. The running total never drifts more than half
a cent from the exact line and lands on the total in the last month.

**IFRS 16 mode.** Every lease uses the finance-style model. The short-term exemption (12 months or
less, no purchase option reasonably certain) and the low-value exemption (asset value at or below
the threshold) are settings. Exempt leases, and short-term leases under the ASC 842 election, are
expensed straight-line with a deferred rent balance that clears by the end.

**Classification helper (ASC 842).** A lease is finance when any test is met: transfer of
ownership, purchase option reasonably certain, lease term at least `term_threshold` of the
remaining economic life, PV of lease payments (plus prepaid rent, less incentives) at least
`pv_threshold` of fair value, or a specialized asset. The 75% and 90% defaults are common practice
thresholds people use to apply "major part" and "substantially all"; they are not rules, and the
helper skips the carve-out for leases that start near the end of the asset's life. A blank input
means "not tested", shown as `?` in the report.

**Modifications.** At the effective date (treated as the start of its month), the remaining
payments are rebuilt: an extension continues the original payment pattern and escalation; a new
payment replaces every payment due after the date (escalating again from the effective date). The
liability is remeasured at the new rate and the ROU asset moves by the same amount. If that would
take the ROU asset below zero, the asset stops at zero and the excess is a gain. The schedule then
continues on the new terms. Every modification is handled as a remeasurement of the existing lease,
never as a separate contract.

**Early termination.** At the effective date both balances are derecognized and the gain or loss is
`liability - ROU asset - termination payment`.

**Journal entries.** Commencement (Dr ROU, Cr liability, Cr prepaid rent, Cr cash for IDC, Dr cash
for incentives), a monthly accrual (finance: interest and amortization; operating: one lease cost
line, Cr liability for accretion, Cr ROU for the plug), the payment, and any remeasurement or
termination. The ROU asset is carried net, with no separate accumulated amortization account. Every
entry is checked to balance before it is written.

**Disclosures.** Maturity analysis by year after the period end (operating and finance separately):
undiscounted payments, less imputed interest, equals the liability on the balance sheet. Current
liability = the drop in the liability over the next 12 months. Weighted-average remaining lease term
and discount rate are weighted by each lease's liability at period end (one common convention). The
lease cost table covers the 12 months ending at the reporting period.

## Evaluation

There is no ground truth for a lease schedule, so `lease-sched eval` is a consistency check, not an
accuracy score. It builds random leases (all four frequencies, advance and arrears, escalation, free
rent, IDC, incentives, prepaid rent, rates from 0% to about 16%, terms up to 15 years) and compares
the engine with an independent closed-form model written separately in `evalcheck.py`. The closed
form uses binary floats, never walks the month-by-month recurrence, and computes every balance
directly as a sum of geometric series (one per escalation year). It shares only the contract inputs
and the rule that each payment is rounded to cents.

`lease-sched eval` (500 random leases, seed 2026; one was skipped because its incentives exceeded the
asset):

| Metric | Comparisons | Max abs diff | Mean abs diff | Within 1 cent |
|---|---:|---:|---:|---|
| initial liability | 499 | 0.004991 | 0.002487 | yes |
| liability, every month | 47,289 | 0.005000 | 0.002406 | yes |
| interest, every month | 47,289 | 0.009968 | 0.003214 | yes |
| ROU asset, every month | 47,289 | 0.009984 | 0.003037 | yes |
| total expense over life | 499 | 0.000000 | 0.000000 | yes |

What this shows: the engine's balances are the true present values rounded to cents, and the
differences are rounding, not drift. What it does not show: that the conventions (monthly
compounding, first-of-month commencement, how modifications rebuild payments) match your policy or
the standards. Both sides implement the same conventions, so a wrong convention would pass.

## Tests

```bash
pip install -e ".[dev,xlsx]"
ruff check .
pytest -q
```

The tests include small leases checked against the annuity formula with the arithmetic written out
in comments, liabilities and ROU assets running off to zero, operating cost equal to payments net of
incentives plus IDC, IFRS 16 and ASC 842 total expense being equal over the life, balanced entries,
a trial balance that ties to the schedules, the maturity table reconciling to the liability (and to
an independent PV of the remaining payments), roll-forwards that foot, modification and termination
cases, CSV formula-injection guards, xlsx round trips and a CLI run in a path with a space.

## Limits

- Not covered: variable payments, residual value guarantees, nonlease components, partial
  terminations, modifications that are separate contracts, sale and leaseback, lessor accounting,
  ROU impairment, foreign currency, and lease reassessments that do not come from a modification you
  enter.
- Monthly granularity only; mid-month commencements and payments are moved to month boundaries.
- One modification per lease per month; modifications on exempt leases are rejected.
- The report and workbook are built for a few hundred leases, not tens of thousands.

## Related projects

- [fixed-assets](https://github.com/chasebuilds/fixed-assets): fixed asset register and depreciation
- [je-testing](https://github.com/chasebuilds/je-testing): journal entry testing for audit
- [loan-amort](https://github.com/chasebuilds/loan-amort): loan amortization schedules and covenant tests

## License

MIT, see `LICENSE`.
