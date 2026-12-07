"""Decimal helpers. All money is Decimal in Python and TEXT in SQLite."""
from decimal import Decimal, ROUND_HALF_UP

PAISA = Decimal("0.01")


def D(value) -> Decimal:
    return value if isinstance(value, Decimal) else Decimal(str(value))


def q(value) -> Decimal:
    """Round to 2 decimal places (paise), half-up."""
    return D(value).quantize(PAISA, rounding=ROUND_HALF_UP)


def s(value) -> str:
    """Decimal -> string for storage / JSON."""
    return str(q(value))
