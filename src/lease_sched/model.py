"""Input model: lease register rows, modifications and settings."""

from __future__ import annotations

import csv
import tomllib
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from .money import ZERO, D

FREQ_MONTHS = {"monthly": 1, "quarterly": 3, "semiannual": 6, "annual": 12}
TIMINGS = ("advance", "arrears")
CLASS_CHOICES = ("auto", "finance", "operating")
TRUE_WORDS = {"true", "yes", "y", "1", "x", "t"}
FALSE_WORDS = {"false", "no", "n", "0", "", "f", "none"}

REGISTER_COLUMNS = [
    "lease_id",
    "description",
    "asset_class",
    "commencement",
    "term_months",
    "payment",
    "frequency",
    "timing",
    "escalation_pct",
    "free_rent_months",
    "idc",
    "incentives",
    "prepaid_rent",
    "discount_rate_pct",
    "classification",
    "transfer_ownership",
    "purchase_option_certain",
    "specialized",
    "economic_life_months",
    "fair_value",
]
REQUIRED = {"lease_id", "commencement", "term_months", "payment", "discount_rate_pct"}

DEFAULT_ACCOUNTS = {
    "cash": "1000 Cash",
    "prepaid_rent": "1350 Prepaid rent",
    "deferred_rent": "1360 Deferred rent (exempt leases)",
    "rou_asset": "1610 Right-of-use asset",
    "lease_liability": "2610 Lease liability",
    "interest_expense": "7100 Lease interest expense",
    "amortization_expense": "7110 ROU asset amortization",
    "lease_cost": "7120 Operating lease cost",
    "exempt_cost": "7130 Short-term and low-value lease cost",
    "gain_loss": "7900 Gain or loss on lease changes",
}


def parse_bool(value: object) -> bool:
    if isinstance(value, bool):
        return value
    text = str(value if value is not None else "").strip().lower()
    if text in TRUE_WORDS:
        return True
    if text in FALSE_WORDS:
        return False
    raise ValueError(f"not a yes/no value: {value!r}")


def parse_date(value: object) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value).strip()[:10])


def month_index(d: date) -> int:
    """Absolute month number, so differences give whole months."""
    return d.year * 12 + d.month - 1


def parse_period(text: str) -> int:
    """'2026-03' -> absolute month index."""
    try:
        year, month = str(text).strip().split("-")[:2]
        y, m = int(year), int(month)
    except ValueError as exc:
        raise ValueError(f"period must look like 2026-03, got {text!r}") from exc
    if not 1 <= m <= 12:
        raise ValueError(f"bad month in period {text!r}")
    return y * 12 + m - 1


def period_label(index: int) -> str:
    return f"{index // 12:04d}-{index % 12 + 1:02d}"


@dataclass(frozen=True)
class Lease:
    lease_id: str
    commencement: date
    term_months: int
    payment: Decimal
    discount_rate_pct: Decimal
    description: str = ""
    asset_class: str = ""
    frequency: str = "monthly"
    timing: str = "arrears"
    escalation_pct: Decimal = ZERO
    free_rent_months: int = 0
    idc: Decimal = ZERO
    incentives: Decimal = ZERO
    prepaid_rent: Decimal = ZERO
    classification: str = "auto"
    transfer_ownership: bool = False
    purchase_option_certain: bool = False
    specialized: bool = False
    economic_life_months: int | None = None
    fair_value: Decimal | None = None

    @property
    def freq_months(self) -> int:
        return FREQ_MONTHS[self.frequency]

    @property
    def advance(self) -> bool:
        return self.timing == "advance"

    def validate(self) -> None:
        if not self.lease_id:
            raise ValueError("lease_id is empty")
        if self.term_months <= 0:
            raise ValueError("term_months must be positive")
        if self.frequency not in FREQ_MONTHS:
            raise ValueError(f"frequency must be one of {sorted(FREQ_MONTHS)}")
        if self.term_months % self.freq_months:
            raise ValueError("term_months must be a whole number of payment periods")
        if self.timing not in TIMINGS:
            raise ValueError("timing must be advance or arrears")
        if self.classification not in CLASS_CHOICES:
            raise ValueError(f"classification must be one of {CLASS_CHOICES}")
        for name in ("payment", "idc", "incentives", "prepaid_rent", "discount_rate_pct"):
            if getattr(self, name) < 0:
                raise ValueError(f"{name} cannot be negative")
        if self.escalation_pct <= -100:
            raise ValueError("escalation_pct must be above -100")
        if not 0 <= self.free_rent_months < self.term_months:
            raise ValueError("free_rent_months must be between 0 and term_months - 1")
        if self.economic_life_months is not None and self.economic_life_months <= 0:
            raise ValueError("economic_life_months must be positive")
        if self.fair_value is not None and self.fair_value <= 0:
            raise ValueError("fair_value must be positive")


@dataclass(frozen=True)
class Modification:
    lease_id: str
    effective: date
    kind: str  # "modify" or "terminate"
    extend_months: int = 0
    new_payment: Decimal | None = None
    new_rate_pct: Decimal | None = None
    termination_payment: Decimal = ZERO


@dataclass
class Settings:
    standard: str = "asc842"
    reporting_period: str = "2026-12"
    currency: str = "USD"
    entity: str = "Example Entity"
    term_threshold: Decimal = Decimal("0.75")
    pv_threshold: Decimal = Decimal("0.90")
    asc_short_term_election: bool = False
    ifrs_short_term_exemption: bool = True
    ifrs_low_value_threshold: Decimal | None = Decimal("5000")
    accounts: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_ACCOUNTS))
    modifications: list[Modification] = field(default_factory=list)

    def validate(self) -> None:
        if self.standard not in ("asc842", "ifrs16"):
            raise ValueError("standard must be asc842 or ifrs16")
        parse_period(self.reporting_period)
        for name in ("term_threshold", "pv_threshold"):
            v = getattr(self, name)
            if not 0 < v <= 1:
                raise ValueError(f"{name} must be in (0, 1]")


def _norm_header(h: object) -> str:
    return str(h or "").strip().lower().replace(" ", "_").replace("-", "_")


def _opt_int(v: object) -> int | None:
    text = str(v if v is not None else "").strip()
    return None if text == "" else int(D(text))


def _opt_dec(v: object) -> Decimal | None:
    text = str(v if v is not None else "").strip()
    return None if text == "" else D(text)


def lease_from_row(row: dict[str, object]) -> Lease:
    def s(key: str, default: str = "") -> str:
        v = row.get(key)
        return default if v is None or str(v).strip() == "" else str(v).strip()

    lease = Lease(
        lease_id=s("lease_id"),
        description=s("description"),
        asset_class=s("asset_class"),
        commencement=parse_date(row["commencement"]),
        term_months=int(D(row["term_months"])),
        payment=D(row["payment"]),
        frequency=s("frequency", "monthly").lower(),
        timing=s("timing", "arrears").lower(),
        escalation_pct=D(row.get("escalation_pct")),
        free_rent_months=int(D(row.get("free_rent_months"))),
        idc=D(row.get("idc")),
        incentives=D(row.get("incentives")),
        prepaid_rent=D(row.get("prepaid_rent")),
        discount_rate_pct=D(row["discount_rate_pct"]),
        classification=s("classification", "auto").lower(),
        transfer_ownership=parse_bool(row.get("transfer_ownership")),
        purchase_option_certain=parse_bool(row.get("purchase_option_certain")),
        specialized=parse_bool(row.get("specialized")),
        economic_life_months=_opt_int(row.get("economic_life_months")),
        fair_value=_opt_dec(row.get("fair_value")),
    )
    lease.validate()
    return lease


def _rows_from_xlsx(path: Path) -> list[dict[str, object]]:
    try:
        from openpyxl import load_workbook
    except ImportError as exc:  # pragma: no cover - depends on extras
        raise RuntimeError("reading .xlsx needs openpyxl: pip install 'lease-sched[xlsx]'") from exc
    wb = load_workbook(path, read_only=True, data_only=True)
    try:
        rows = list(wb.worksheets[0].iter_rows(values_only=True))
    finally:
        wb.close()
    if not rows:
        return []
    headers = [_norm_header(h) for h in rows[0]]
    return [dict(zip(headers, r, strict=False)) for r in rows[1:] if any(c not in (None, "") for c in r)]


def read_register(path: str | Path) -> list[Lease]:
    path = Path(path)
    if path.suffix.lower() in (".xlsx", ".xlsm"):
        raw = _rows_from_xlsx(path)
    else:
        with path.open(newline="", encoding="utf-8-sig") as fh:
            reader = csv.DictReader(fh)
            raw = [{_norm_header(k): v for k, v in r.items()} for r in reader]
    if raw:
        missing = REQUIRED - set(raw[0])
        if missing:
            raise ValueError(f"register is missing columns: {', '.join(sorted(missing))}")
    leases, errors, seen = [], [], set()
    for i, row in enumerate(raw, start=2):
        try:
            lease = lease_from_row(row)
        except (ValueError, KeyError) as exc:
            errors.append(f"row {i}: {exc}")
            continue
        if lease.lease_id in seen:
            errors.append(f"row {i}: duplicate lease_id {lease.lease_id}")
            continue
        seen.add(lease.lease_id)
        leases.append(lease)
    if errors:
        raise ValueError("register has errors:\n  " + "\n  ".join(errors))
    return leases


def _modification(item: dict[str, object]) -> Modification:
    kind = str(item.get("kind", "modify")).strip().lower()
    kind = {"extend": "modify", "payment_change": "modify", "extension": "modify"}.get(kind, kind)
    if kind not in ("modify", "terminate"):
        raise ValueError(f"modification kind must be modify or terminate, got {kind!r}")
    mod = Modification(
        lease_id=str(item["lease_id"]),
        effective=parse_date(item["effective"]),
        kind=kind,
        extend_months=int(item.get("extend_months", 0)),
        new_payment=_opt_dec(item.get("new_payment")),
        new_rate_pct=_opt_dec(item.get("new_rate_pct")),
        termination_payment=D(item.get("termination_payment", 0)),
    )
    if mod.kind == "modify" and mod.new_rate_pct is None:
        raise ValueError(f"{mod.lease_id}: a modification needs new_rate_pct (remeasurement rate)")
    return mod


def settings_from_dict(data: dict) -> Settings:
    general = data.get("general", {})
    cls = data.get("classification", {})
    asc = data.get("asc842", {})
    ifrs = data.get("ifrs16", {})
    accounts = dict(DEFAULT_ACCOUNTS)
    accounts.update({k: str(v) for k, v in data.get("accounts", {}).items()})
    low = ifrs.get("low_value_threshold", 5000)
    s = Settings(
        standard=str(general.get("standard", "asc842")).lower(),
        reporting_period=str(general.get("reporting_period", "2026-12")),
        currency=str(general.get("currency", "USD")),
        entity=str(general.get("entity", "Example Entity")),
        term_threshold=D(cls.get("term_threshold", "0.75")),
        pv_threshold=D(cls.get("pv_threshold", "0.90")),
        asc_short_term_election=bool(asc.get("short_term_election", False)),
        ifrs_short_term_exemption=bool(ifrs.get("short_term_exemption", True)),
        ifrs_low_value_threshold=None if low in (None, 0, "") else D(low),
        accounts=accounts,
        modifications=[_modification(m) for m in data.get("modifications", [])],
    )
    s.validate()
    return s


def load_settings(path: str | Path | None) -> Settings:
    if path is None:
        return Settings()
    with Path(path).open("rb") as fh:
        return settings_from_dict(tomllib.load(fh))
