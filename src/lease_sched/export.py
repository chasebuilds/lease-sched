"""CSV, JSON and xlsx writers.

Text cells that start with = + - @ tab or carriage return are prefixed with an
apostrophe, so a spreadsheet will not run them as formulas (CSV/formula
injection). Numbers are written as numbers and are never prefixed.
"""

from __future__ import annotations

import csv
import json
import re
from datetime import date
from decimal import Decimal
from pathlib import Path

DANGER = ("=", "+", "-", "@", "\t", "\r")
_NUMBER = re.compile(r"^-?\d+(\.\d+)?$")


def safe_cell(value: object) -> object:
    if isinstance(value, str) and value.startswith(DANGER) and not _NUMBER.match(value):
        return "'" + value
    return value


def _plain(value: object) -> object:
    if isinstance(value, Decimal):
        return f"{value:.2f}" if value == value.quantize(Decimal("0.01")) else str(value)
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, bool) or value is None:
        return "" if value is None else str(value).lower()
    return value


def write_csv(path: str | Path, rows: list[dict], fields: list[str] | None = None) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fields = fields or (list(rows[0]) if rows else [])
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({k: safe_cell(_plain(row.get(k))) for k in fields})
    return path


def to_jsonable(obj: object) -> object:
    if isinstance(obj, dict):
        return {str(k): to_jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [to_jsonable(v) for v in obj]
    if isinstance(obj, Decimal):
        return float(obj)
    if isinstance(obj, date):
        return obj.isoformat()
    return obj


def write_json(path: str | Path, data: object) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(to_jsonable(data), indent=2), encoding="utf-8")
    return path


_SHEET_BAD = re.compile(r"[\[\]:*?/\\']")


def sheet_name(text: str, used: set[str]) -> str:
    base = _SHEET_BAD.sub("_", text).strip() or "Sheet"
    name, i = base[:31], 2
    while name.lower() in used:
        suffix = f" ({i})"
        name, i = base[: 31 - len(suffix)] + suffix, i + 1
    used.add(name.lower())
    return name


def _xl_value(value: object) -> object:
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, bool):
        return str(value).lower()
    return safe_cell(value)


def write_xlsx(path: str | Path, sheets: list[tuple[str, list[str], list[dict]]]) -> Path:
    """sheets: (title, columns, rows). Needs openpyxl (the ``xlsx`` extra)."""
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Font
        from openpyxl.utils import get_column_letter
    except ImportError as exc:  # pragma: no cover - depends on extras
        raise RuntimeError("xlsx output needs openpyxl: pip install 'lease-sched[xlsx]'") from exc
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    wb = Workbook()
    wb.remove(wb.active)
    used: set[str] = set()
    for title, columns, rows in sheets:
        ws = wb.create_sheet(sheet_name(title, used))
        ws.append([safe_cell(c) for c in columns])
        for cell in ws[1]:
            cell.font = Font(bold=True)
        for row in rows:
            ws.append([_xl_value(row.get(c)) for c in columns])
            for cell in ws[ws.max_row]:
                if isinstance(cell.value, float):
                    cell.number_format = "#,##0.00"
        for i, c in enumerate(columns, start=1):
            ws.column_dimensions[get_column_letter(i)].width = max(10, min(40, len(str(c)) + 2))
        ws.freeze_panes = "A2"
    wb.save(path)
    return path
