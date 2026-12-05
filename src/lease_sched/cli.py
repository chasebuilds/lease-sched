"""Command line: lease-sched generate | run | je | eval."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__
from .engine import ROW_FIELDS, run_all
from .evalcheck import format_table, run_eval
from .export import write_csv, write_json, write_xlsx
from .journal import JE_FIELDS, journal, trial_balance
from .model import load_settings, parse_period, period_label, read_register
from .reports import BUCKETS, RF_FIELDS, disclosures, maturity, rollforward, rollforward_total
from .synth import write_example

DEFAULT_REGISTER = Path("examples") / "register.csv"
DEFAULT_SETTINGS = Path("examples") / "settings.toml"


def _load(args: argparse.Namespace):
    settings = load_settings(args.settings if args.settings and Path(args.settings).exists() else None)
    if getattr(args, "standard", None):
        settings.standard = args.standard
    if getattr(args, "period", None) and args.cmd == "run":
        parse_period(args.period)
        settings.reporting_period = args.period
    leases = read_register(args.register)
    return leases, settings, run_all(leases, settings)


def cmd_generate(args: argparse.Namespace) -> int:
    reg, settings = write_example(args.out, n=args.n, seed=args.seed, reporting_period=args.period, standard=args.standard)
    print(f"wrote {reg}")
    print(f"wrote {settings}")
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    _, settings, results = _load(args)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    period = settings.reporting_period
    p = parse_period(period)
    rf_from = period_label(p - 11)
    schedules = [row for res in results for row in res.rows]
    je_all = journal(results, settings, through=period)
    je_period = [line for line in je_all if line["period"] == period]
    rf = rollforward(results, rf_from, period)
    rf_rows = [*rf, rollforward_total(rf)]
    mat = maturity(results, period)
    mat_rows = [{"model": m, **t} for m, t in mat.items()]
    disc = disclosures(results, period)
    cls_rows = [
        {
            "lease_id": r.lease.lease_id,
            "asset_class": r.lease.asset_class,
            "model": r.model,
            "asc842_class": r.cls.asc_class,
            "reason": r.cls.reason,
            **{k: ("" if v is None else v) for k, v in r.cls.tests.items()},
            "term_ratio": "" if r.cls.term_ratio is None else round(r.cls.term_ratio, 4),
            "pv_ratio": "" if r.cls.pv_ratio is None else round(r.cls.pv_ratio, 4),
            "initial_liability": r.initial_liability,
            "initial_rou": r.initial_rou,
        }
        for r in results
    ]
    cls_fields = list(cls_rows[0]) if cls_rows else ["lease_id"]
    mat_fields = ["model", *BUCKETS, "total_undiscounted", "imputed_interest", "lease_liability"]
    tb = [{"account": a, "balance": b} for a, b in trial_balance(je_all).items()]
    fmts = {f.strip() for f in args.formats.split(",") if f.strip()}
    written = []
    if "csv" in fmts:
        written += [
            write_csv(out / "schedules.csv", schedules, ROW_FIELDS),
            write_csv(out / "journal_entries.csv", je_all, JE_FIELDS),
            write_csv(out / f"journal_entries_{period}.csv", je_period, JE_FIELDS),
            write_csv(out / "rollforward.csv", rf_rows, RF_FIELDS),
            write_csv(out / "maturity.csv", mat_rows, mat_fields),
            write_csv(out / "classification.csv", cls_rows, cls_fields),
            write_csv(out / "trial_balance.csv", tb, ["account", "balance"]),
        ]
    if "json" in fmts:
        written.append(
            write_json(
                out / "disclosures.json",
                {"standard": settings.standard, "disclosures": disc, "maturity": mat, "events": {r.lease.lease_id: r.events for r in results if r.events}},
            )
        )
    if "xlsx" in fmts:
        sheets = [
            ("Classification", cls_fields, cls_rows),
            ("Maturity", mat_fields, mat_rows),
            ("Roll-forward", RF_FIELDS, rf_rows),
            ("Journal entries", JE_FIELDS, je_all),
            ("Trial balance", ["account", "balance"], tb),
            ("Disclosures", ["item", "operating", "finance"], _disc_rows(disc)),
        ]
        sheets += [(f"Sch {r.lease.lease_id}", ROW_FIELDS, r.rows) for r in results]
        try:
            written.append(write_xlsx(out / "lease_schedules.xlsx", sheets))
        except RuntimeError as exc:
            print(f"skipped xlsx: {exc}", file=sys.stderr)
    if "html" in fmts:
        from .html_report import write_html

        written.append(write_html(out / "report.html", results, settings, disc, je_period))
    for path in written:
        print(f"wrote {path}")
    total_l = disc["operating"]["lease_liability"] + disc["finance"]["lease_liability"]
    print(f"{len(results)} leases, {settings.standard}, period {period}: liability {total_l:,.2f}, {len(je_period)} JE lines this period")
    return 0


def _disc_rows(disc: dict) -> list[dict]:
    keys = list(disc["operating"])
    rows = [{"item": k, "operating": disc["operating"][k], "finance": disc["finance"][k]} for k in keys]
    rows += [{"item": f"12m {k}", "operating": v, "finance": ""} for k, v in disc["lease_cost_12m"].items()]
    return rows


def cmd_je(args: argparse.Namespace) -> int:
    _, settings, results = _load(args)
    lines = journal(results, settings, period=args.period)
    if args.out:
        print(f"wrote {write_csv(args.out, lines, JE_FIELDS)}")
    else:
        for line in lines:
            amt = f"Dr {line['debit']:>14,.2f}" if line["debit"] else f"   Cr {line['credit']:>14,.2f}"
            print(f"{line['je_id']:<22} {line['date']}  {line['account']:<40} {amt}")
    dr = sum(x["debit"] for x in lines)
    cr = sum(x["credit"] for x in lines)
    print(f"{len(lines)} lines, debits {dr:,.2f}, credits {cr:,.2f}, {'balanced' if dr == cr else 'OUT OF BALANCE'}")
    return 0 if dr == cr else 1


def cmd_eval(args: argparse.Namespace) -> int:
    report = run_eval(args.n, args.seed)
    print(format_table(report))
    if args.json:
        write_json(args.json, report)
    return 0 if all(r["within_1_cent"] for r in report["rows"]) else 1


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="lease-sched", description="Lease accounting schedules (ASC 842 style, IFRS 16 mode). Not accounting advice.")
    ap.add_argument("--version", action="version", version=f"lease-sched {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True)

    g = sub.add_parser("generate", help="write a synthetic register and settings file")
    g.add_argument("--out", default="examples")
    g.add_argument("-n", type=int, default=24)
    g.add_argument("--seed", type=int, default=7)
    g.add_argument("--period", default="2026-12", help="reporting period YYYY-MM")
    g.add_argument("--standard", choices=["asc842", "ifrs16"], default="asc842")
    g.set_defaults(func=cmd_generate)

    def inputs(p: argparse.ArgumentParser) -> None:
        p.add_argument("--register", default=str(DEFAULT_REGISTER), help="lease register, .csv or .xlsx")
        p.add_argument("--settings", default=str(DEFAULT_SETTINGS), help="TOML settings")
        p.add_argument("--standard", choices=["asc842", "ifrs16"], help="override the settings file")

    r = sub.add_parser("run", help="build schedules, entries, roll-forward, maturity and reports")
    inputs(r)
    r.add_argument("--out", default="out")
    r.add_argument("--period", help="reporting period YYYY-MM (default from settings)")
    r.add_argument("--formats", default="csv,json,xlsx,html")
    r.set_defaults(func=cmd_run)

    j = sub.add_parser("je", help="journal entries for one month")
    inputs(j)
    j.add_argument("--period", required=True, help="YYYY-MM")
    j.add_argument("--out", help="write CSV here instead of printing")
    j.set_defaults(func=cmd_je)

    e = sub.add_parser("eval", help="cross-check the engine against an independent closed-form model")
    e.add_argument("-n", type=int, default=500)
    e.add_argument("--seed", type=int, default=2026)
    e.add_argument("--json", help="also write the report as JSON")
    e.set_defaults(func=cmd_eval)
    return ap


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except (ValueError, FileNotFoundError, RuntimeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
