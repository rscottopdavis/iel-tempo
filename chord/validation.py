"""Opportunity input validation.

Business rules (approved): monthly service hours only (whole hours, no headcount
conversion); price per hour in EUR with at most two decimal places; both strictly
positive. Customer is optional and display-only, so an unknown customer is a
warning, not a block. All problems are reported, not just the first one found.
"""

from __future__ import annotations

from .data_loader import Dataset
from .models import FAILED, NOT_APPLICABLE, NOT_PERFORMED, PASSED, WARNING, Check, Issue, ValidatedInput
from .money import decimal_places, parse_decimal

REQUIRED_FIELDS = ("country_code", "service_id", "monthly_hours", "customer_price_per_hour_eur")


def _blank(value) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def validate_input(raw: dict, dataset: Dataset):
    """Return (ValidatedInput | None, block_reasons, errors, warnings, checks)."""
    raw = raw or {}
    errors: list[Issue] = []
    warnings: list[str] = []
    checks: list[Check] = []

    missing = [f for f in REQUIRED_FIELDS if _blank(raw.get(f))]
    for f in missing:
        errors.append(Issue("missing_input", f"Required field '{f}' is missing", field=f))
    checks.append(Check("input.required_fields", "All required inputs provided",
                        FAILED if missing else PASSED,
                        f"Missing: {', '.join(missing)}" if missing else "country, service, hours and price provided"))

    # Monthly hours: whole, positive service hours.
    hours = None
    if "monthly_hours" in missing:
        checks.append(Check("input.monthly_hours", "Monthly hours are whole and positive", NOT_PERFORMED,
                            "Field missing"))
    else:
        value = raw.get("monthly_hours")
        d = parse_decimal(value)
        if d is None:
            msg = f"Monthly hours '{value}' is not a finite number"
        elif d != d.to_integral_value():
            msg = f"Monthly hours {d} must be whole service hours"
        elif d <= 0:
            msg = f"Monthly hours {d} must be greater than zero"
        else:
            msg = None
            hours = int(d)
        if msg:
            errors.append(Issue("invalid_input", msg, field="monthly_hours"))
        checks.append(Check("input.monthly_hours", "Monthly hours are whole and positive",
                            FAILED if msg else PASSED, msg or f"{hours} service hours per month"))

    # Price: positive EUR with at most two decimal places.
    price = None
    if "customer_price_per_hour_eur" in missing:
        checks.append(Check("input.price", "Customer price is positive with at most 2 decimals", NOT_PERFORMED,
                            "Field missing"))
    else:
        value = raw.get("customer_price_per_hour_eur")
        d = parse_decimal(value)
        if d is None:
            msg = f"Price '{value}' is not a finite number"
        elif d <= 0:
            msg = f"Price {d} must be greater than zero"
        elif decimal_places(d) > 2:
            msg = f"Price {d} has more than two decimal places"
        else:
            msg = None
            price = d
        if msg:
            errors.append(Issue("invalid_input", msg, field="customer_price_per_hour_eur"))
        checks.append(Check("input.price", "Customer price is positive with at most 2 decimals",
                            FAILED if msg else PASSED, msg or f"EUR {price} per hour"))

    # Market and service must exist in the reference data.
    country = None if "country_code" in missing else str(raw["country_code"]).strip().upper()
    if country is None:
        checks.append(Check("input.market_supported", "Target market is supported", NOT_PERFORMED, "Field missing"))
    elif country in dataset.markets:
        checks.append(Check("input.market_supported", "Target market is supported", PASSED,
                            dataset.markets[country].country_name, ["markets.csv:" + country]))
    else:
        errors.append(Issue("unsupported_market", f"Market '{country}' is not supported", field="country_code"))
        checks.append(Check("input.market_supported", "Target market is supported", FAILED,
                            f"'{country}' not in markets.csv"))

    service = None if "service_id" in missing else str(raw["service_id"]).strip().upper()
    if service is None:
        checks.append(Check("input.service_supported", "Service is supported", NOT_PERFORMED, "Field missing"))
    elif service in dataset.services:
        checks.append(Check("input.service_supported", "Service is supported", PASSED,
                            dataset.services[service].name, ["services.csv:" + service]))
    else:
        errors.append(Issue("unsupported_service", f"Service '{service}' is not supported", field="service_id"))
        checks.append(Check("input.service_supported", "Service is supported", FAILED,
                            f"'{service}' not in services.csv"))

    # Optional, display-only customer.
    customer_id = raw.get("customer_id")
    customer_id = None if _blank(customer_id) else str(customer_id).strip().upper()
    if customer_id is None:
        checks.append(Check("input.customer", "Optional customer reference", NOT_APPLICABLE, "No customer selected"))
    elif customer_id in dataset.customers:
        checks.append(Check("input.customer", "Optional customer reference", PASSED,
                            "Display only; does not affect pricing", ["customers.csv:" + customer_id]))
    else:
        warnings.append(f"Customer '{customer_id}' not found; ignored (display-only field)")
        checks.append(Check("input.customer", "Optional customer reference", WARNING,
                            f"'{customer_id}' not found; ignored"))
        customer_id = None

    block_reasons = sorted({e.code for e in errors}, key=_block_order)
    if block_reasons:
        return None, block_reasons, errors, warnings, checks
    return ValidatedInput(country, service, hours, price, customer_id), [], errors, warnings, checks


_ORDER = ["missing_input", "invalid_input", "unsupported_market", "unsupported_service"]


def _block_order(code: str) -> int:
    return _ORDER.index(code) if code in _ORDER else len(_ORDER)
