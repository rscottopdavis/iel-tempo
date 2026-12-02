"""Exact decimal helpers. Floats are never used for money or margins."""

from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

CENT = Decimal("0.01")
MARGIN_DISPLAY = Decimal("0.0001")


def parse_decimal(value) -> Decimal | None:
    """Parse a value into a finite Decimal, or return None if impossible.

    Floats are converted via str() so 100.1 becomes Decimal('100.1'), not its
    binary approximation. Booleans are rejected (True is not a price).
    """
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, Decimal):
        d = value
    else:
        text = str(value).strip()
        if not text:
            return None
        try:
            d = Decimal(text)
        except (InvalidOperation, ValueError):
            return None
    if not d.is_finite():
        return None
    return d


def decimal_places(d: Decimal) -> int:
    exponent = d.normalize().as_tuple().exponent
    return max(0, -exponent) if isinstance(exponent, int) else 0


def round_money(d: Decimal) -> Decimal:
    return d.quantize(CENT, rounding=ROUND_HALF_UP)


def round_margin(d: Decimal) -> Decimal:
    return d.quantize(MARGIN_DISPLAY, rounding=ROUND_HALF_UP)


PCT_DISPLAY = Decimal("0.01")


def fmt_pct(d: Decimal) -> str:
    """Display a percentage at 2 dp (half-up). Display only — never used for policy decisions."""
    return f"{d.quantize(PCT_DISPLAY, rounding=ROUND_HALF_UP)}%"


def fmt_eur(d: Decimal) -> str:
    return f"EUR {round_money(d):,.2f}"
