"""Load the synthetic CSV datasets and validate their integrity.

Integrity problems are split into two kinds:
  * errors   — the dataset cannot be trusted at all (missing file/columns, duplicate
               IDs, unparseable partner records). The engine blocks every quote.
  * warnings — a specific record is unusable (e.g. a rate with an invalid cost or
               unknown partner). Only the affected partner is excluded, with a reason.

Files are opened read-only; nothing in this module writes to disk.
"""

from __future__ import annotations

import csv
import hashlib
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from pathlib import Path

from .config import DATA_DIR, DATA_FILES
from .money import decimal_places, parse_decimal

REQUIRED_COLUMNS = {
    "markets.csv": ["country_code", "country_name"],
    "services.csv": ["service_id", "name", "unit", "billing_period", "currency"],
    "partners.csv": ["partner_id", "name", "country_code", "quality_score", "verified", "active",
                     "monthly_capacity_hours"],
    "rates.csv": ["rate_id", "partner_id", "service_id", "cost_per_hour_eur", "valid_from", "valid_to"],
    "customers.csv": ["customer_id", "name", "segment", "home_country"],
}


@dataclass(frozen=True)
class Market:
    country_code: str
    country_name: str


@dataclass(frozen=True)
class Service:
    service_id: str
    name: str
    unit: str
    billing_period: str
    currency: str


@dataclass(frozen=True)
class Partner:
    partner_id: str
    name: str
    country_code: str
    quality_score: int
    verified: bool
    active: bool
    monthly_capacity_hours: int


@dataclass(frozen=True)
class Rate:
    rate_id: str
    partner_id: str
    service_id: str
    cost_raw: str
    cost_per_hour_eur: Decimal | None
    valid_from: date | None
    valid_to: date | None
    issues: tuple[str, ...] = ()

    def is_valid_on(self, as_of: date) -> bool:
        return (self.valid_from is not None and self.valid_to is not None
                and self.valid_from <= as_of <= self.valid_to)


@dataclass(frozen=True)
class Customer:
    customer_id: str
    name: str
    segment: str
    home_country: str


@dataclass
class IntegrityReport:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


@dataclass
class Dataset:
    markets: dict[str, Market]
    services: dict[str, Service]
    partners: dict[str, Partner]
    rates: list[Rate]
    customers: dict[str, Customer]
    integrity: IntegrityReport
    snapshot: dict  # {"snapshot_id": ..., "files": {name: sha256}}
    source_dir: str


class DataLoadError(Exception):
    pass


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _read_csv(path: Path, report: IntegrityReport) -> list[dict] | None:
    if not path.exists():
        report.errors.append(f"{path.name}: file not found")
        return None
    with path.open("r", encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        columns = reader.fieldnames or []
        missing = [c for c in REQUIRED_COLUMNS[path.name] if c not in columns]
        if missing:
            report.errors.append(f"{path.name}: missing required columns {missing}")
            return None
        rows = [{k: (v or "").strip() for k, v in row.items() if k is not None} for row in reader]
    return rows


def _parse_bool(text: str) -> bool | None:
    t = text.strip().lower()
    if t == "true":
        return True
    if t == "false":
        return False
    return None


def _parse_int(text: str) -> int | None:
    d = parse_decimal(text)
    if d is None or d != d.to_integral_value():
        return None
    return int(d)


def _parse_date(text: str) -> date | None:
    try:
        return date.fromisoformat(text.strip())
    except ValueError:
        return None


def _check_unique(rows: list[dict], key: str, fname: str, report: IntegrityReport) -> None:
    seen: set[str] = set()
    for row in rows:
        k = row[key]
        if not k:
            report.errors.append(f"{fname}: blank {key}")
        elif k in seen:
            report.errors.append(f"{fname}: duplicate {key} {k}")
        seen.add(k)


def load_dataset(data_dir: str | Path = DATA_DIR) -> Dataset:
    """Load all CSVs from data_dir and return a Dataset with an integrity report."""
    data_dir = Path(data_dir)
    report = IntegrityReport()
    raw: dict[str, list[dict] | None] = {name: _read_csv(data_dir / name, report) for name in DATA_FILES}

    file_hashes = {name: _sha256(data_dir / name) for name in DATA_FILES if (data_dir / name).exists()}
    combined = hashlib.sha256("".join(f"{n}:{h};" for n, h in sorted(file_hashes.items())).encode()).hexdigest()
    snapshot = {"snapshot_id": f"sha256:{combined[:16]}", "files": file_hashes}

    markets: dict[str, Market] = {}
    services: dict[str, Service] = {}
    partners: dict[str, Partner] = {}
    rates: list[Rate] = []
    customers: dict[str, Customer] = {}

    if raw["markets.csv"] is not None:
        _check_unique(raw["markets.csv"], "country_code", "markets.csv", report)
        markets = {r["country_code"]: Market(r["country_code"], r["country_name"]) for r in raw["markets.csv"]}

    if raw["services.csv"] is not None:
        _check_unique(raw["services.csv"], "service_id", "services.csv", report)
        services = {r["service_id"]: Service(r["service_id"], r["name"], r["unit"], r["billing_period"],
                                             r["currency"]) for r in raw["services.csv"]}

    if raw["partners.csv"] is not None:
        _check_unique(raw["partners.csv"], "partner_id", "partners.csv", report)
        for r in raw["partners.csv"]:
            pid = r["partner_id"]
            quality = _parse_int(r["quality_score"])
            capacity = _parse_int(r["monthly_capacity_hours"])
            verified = _parse_bool(r["verified"])
            active = _parse_bool(r["active"])
            problems = []
            if quality is None or not 0 <= quality <= 100:
                problems.append(f"quality_score '{r['quality_score']}'")
            if capacity is None or capacity < 0:
                problems.append(f"monthly_capacity_hours '{r['monthly_capacity_hours']}'")
            if verified is None:
                problems.append(f"verified '{r['verified']}'")
            if active is None:
                problems.append(f"active '{r['active']}'")
            if problems:
                report.errors.append(f"partners.csv: {pid} has invalid " + ", ".join(problems))
                continue
            if markets and r["country_code"] not in markets:
                report.warnings.append(f"partners.csv: {pid} country {r['country_code']} is not a supported market")
            partners[pid] = Partner(pid, r["name"], r["country_code"], quality, verified, active, capacity)

    if raw["rates.csv"] is not None:
        _check_unique(raw["rates.csv"], "rate_id", "rates.csv", report)
        for r in raw["rates.csv"]:
            issues = []
            cost = parse_decimal(r["cost_per_hour_eur"])
            if cost is None:
                issues.append(f"cost '{r['cost_per_hour_eur']}' is not a number")
            elif cost <= 0:
                issues.append(f"cost {cost} is not positive")
            elif decimal_places(cost) > 2:
                issues.append(f"cost {cost} has more than two decimal places")
            cost_ok = not issues
            vfrom, vto = _parse_date(r["valid_from"]), _parse_date(r["valid_to"])
            if vfrom is None or vto is None:
                issues.append("validity dates are missing or not ISO formatted")
            elif vfrom > vto:
                issues.append(f"valid_from {vfrom} is after valid_to {vto}")
            if partners and r["partner_id"] not in partners:
                issues.append(f"unknown partner {r['partner_id']}")
            if services and r["service_id"] not in services:
                issues.append(f"unknown service {r['service_id']}")
            if issues:
                report.warnings.append(f"rates.csv: {r['rate_id']} " + "; ".join(issues))
            rates.append(Rate(r["rate_id"], r["partner_id"], r["service_id"], r["cost_per_hour_eur"],
                              cost if cost_ok else None,
                              vfrom, vto, tuple(issues)))

    if raw["customers.csv"] is not None:
        _check_unique(raw["customers.csv"], "customer_id", "customers.csv", report)
        customers = {r["customer_id"]: Customer(r["customer_id"], r["name"], r["segment"], r["home_country"])
                     for r in raw["customers.csv"]}

    return Dataset(markets, services, partners, rates, customers, report, snapshot, str(data_dir))
