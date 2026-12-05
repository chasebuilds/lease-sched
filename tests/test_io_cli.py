import csv
import json
from pathlib import Path

import pytest

from lease_sched.cli import main
from lease_sched.evalcheck import run_eval
from lease_sched.export import safe_cell, sheet_name, write_csv
from lease_sched.model import read_register
from lease_sched.synth import write_example

ROOT = Path(__file__).resolve().parents[1]


def test_formula_injection_guard():
    assert safe_cell("=HYPERLINK(1)") == "'=HYPERLINK(1)"
    assert safe_cell("@SUM(A1)") == "'@SUM(A1)"
    assert safe_cell("+1+1") == "'+1+1"
    assert safe_cell("-1234.50") == "-1234.50"  # plain negative numbers stay numbers
    assert safe_cell("Office") == "Office"
    assert safe_cell(5) == 5


def test_csv_export_guards_text(tmp_path):
    p = write_csv(tmp_path / "x.csv", [{"a": "=cmd", "b": "-5.00"}], ["a", "b"])
    rows = list(csv.reader(p.open(encoding="utf-8")))
    assert rows[1] == ["'=cmd", "-5.00"]


def test_sheet_names_are_safe():
    used = set()
    assert sheet_name("Sch L/001:[x]", used) == "Sch L_001__x_"
    long = "y" * 40
    a, b = sheet_name(long, used), sheet_name(long, used)
    assert len(a) <= 31 and len(b) <= 31 and a != b


def test_register_validation_errors(tmp_path):
    reg, _ = write_example(tmp_path, n=3)
    text = reg.read_text(encoding="utf-8").splitlines()
    text.append(text[1])  # duplicate id
    bad = tmp_path / "bad.csv"
    bad.write_text("\n".join(text), encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate"):
        read_register(bad)


def test_cli_end_to_end(tmp_path, capsys):
    data = tmp_path / "in put"  # a space in the path on purpose
    assert main(["generate", "--out", str(data), "-n", "12"]) == 0
    out = tmp_path / "out"
    assert main(["run", "--register", str(data / "register.csv"), "--settings", str(data / "settings.toml"), "--out", str(out)]) == 0
    for name in ("schedules.csv", "journal_entries.csv", "rollforward.csv", "maturity.csv", "classification.csv", "disclosures.json", "report.html"):
        assert (out / name).exists(), name
    disc = json.loads((out / "disclosures.json").read_text(encoding="utf-8"))
    assert disc["standard"] == "asc842"
    html = (out / "report.html").read_text(encoding="utf-8")
    assert "http://" not in html and "https://" not in html
    assert "Not accounting advice" in html
    assert main(["je", "--register", str(data / "register.csv"), "--settings", str(data / "settings.toml"), "--period", "2026-03"]) == 0
    assert "balanced" in capsys.readouterr().out
    assert main(["run", "--register", str(data / "register.csv"), "--settings", str(data / "settings.toml"), "--out", str(out), "--standard", "ifrs16", "--formats", "json"]) == 0
    assert json.loads((out / "disclosures.json").read_text(encoding="utf-8"))["standard"] == "ifrs16"


def test_xlsx_round_trip(tmp_path):
    openpyxl = pytest.importorskip("openpyxl")
    data = tmp_path / "d"
    reg, settings = write_example(data, n=8)
    out = tmp_path / "o"
    assert main(["run", "--register", str(reg), "--settings", str(settings), "--out", str(out), "--formats", "xlsx"]) == 0
    wb = openpyxl.load_workbook(out / "lease_schedules.xlsx", read_only=True)
    assert "Journal entries" in wb.sheetnames and any(s.startswith("Sch L-") for s in wb.sheetnames)
    wb.close()
    # xlsx register input
    wb = openpyxl.Workbook()
    ws = wb.active
    rows = list(csv.reader(reg.open(encoding="utf-8")))
    for r in rows:
        ws.append(r)
    xp = tmp_path / "register.xlsx"
    wb.save(xp)
    assert [x.lease_id for x in read_register(xp)] == [x.lease_id for x in read_register(reg)]


def test_cli_bad_input_returns_error(tmp_path, capsys):
    assert main(["run", "--register", str(tmp_path / "missing.csv"), "--out", str(tmp_path / "o")]) == 2
    assert "error" in capsys.readouterr().err


def test_eval_small_run_within_a_cent():
    report = run_eval(60, seed=5)
    assert report["leases"] > 40
    assert all(r["within_1_cent"] for r in report["rows"])


def test_no_em_dash_anywhere():
    dash = chr(0x2014)
    skip = {".git", ".venv", "out", "__pycache__", ".pytest_cache", ".ruff_cache", "build", "dist"}
    for p in ROOT.rglob("*"):
        if p.is_file() and not skip.intersection(p.relative_to(ROOT).parts) and p.suffix in {".py", ".md", ".toml", ".yml", ".csv", ".css", ".txt", ".html"}:
            assert dash not in p.read_text(encoding="utf-8"), p
