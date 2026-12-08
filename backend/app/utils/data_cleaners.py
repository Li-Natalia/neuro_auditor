"""Data cleaning helpers for parsed financial data."""
from __future__ import annotations

import math
import numbers
import re
from typing import Any


_WHITESPACE_RE = re.compile(r"[\s\xa0\u202f]+")
_DATE_STRING_RE = re.compile(r"^\d{2}\.\d{2}\.\d{4}$")
_PURE_NUMBER_RE = re.compile(r"^(?:\d[\d.,]*|[.,]\d+)$")
_CURRENCY_SYMBOLS = "₽$€£¥"
_LEADING_SIGNS = "-−–—"
_MISSING_TOKENS = frozenset({
    "",
    "-",
    "—",
    "–",
    "−",
    "--",
    "---",
    "н/д",
    "н.д.",
    "n/a",
    "na",
    "none",
    "null",
    "nan",
})


def _normalize_separators(core: str) -> str:
    """Normalize thousands/decimal separators to a Python-parseable string.

    - If both ',' and '.' are present, the right-most one is the decimal
      separator and the other groups thousands.
    - If only ',' is present, it is the decimal separator unless it looks like
      a thousands grouping (1-3 digits, then exactly 3 digits), or repeats.
    - If only '.' is present, a lone dot is decimal; repeated dots group
      thousands.
    """
    has_comma = "," in core
    has_dot = "." in core
    if has_comma and has_dot:
        if core.rfind(",") > core.rfind("."):
            return core.replace(".", "").replace(",", ".")  # comma is decimal
        return core.replace(",", "")  # dot is decimal
    if has_comma:
        if core.count(",") > 1:
            return core.replace(",", "")  # thousands grouping
        int_part, dec_part = core.split(",")
        if len(dec_part) == 3 and 1 <= len(int_part) <= 3:
            return int_part + dec_part  # thousands separator
        return int_part + "." + dec_part  # decimal separator
    if has_dot and core.count(".") > 1:
        return core.replace(".", "")  # thousands grouping
    return core


def to_optional_float(value: Any) -> float | None:
    """Convert an Excel cell value to float, or return ``None`` if absent/non-numeric.

    Distinguishes explicit zero (``0``, ``0.0``, ``"0,00"``, ``"(0)"`` -> ``0.0``)
    from missing/placeholder values (``None``, ``NaN``, blanks, dashes, ``"н/д"``,
    ``"n/a"``, arbitrary text -> ``None``).
    """
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, numbers.Real):
        num = float(value)
        if not math.isfinite(num):
            return None
        return 0.0 if num == 0.0 else num
    if isinstance(value, str):
        s = _WHITESPACE_RE.sub("", value)
        if not s or s.lower() in _MISSING_TOKENS:
            return None
        negative = False
        if s.startswith("(") and s.endswith(")"):
            negative = True
            s = s[1:-1]
        s = s.strip(_CURRENCY_SYMBOLS)
        if s and s[0] in _LEADING_SIGNS:
            negative = not negative
            s = s[1:]
        elif s.startswith("+"):
            s = s[1:]
        s = s.strip(_CURRENCY_SYMBOLS)
        if not s or _DATE_STRING_RE.fullmatch(s) or not _PURE_NUMBER_RE.fullmatch(s):
            return None
        core = _normalize_separators(s)
        try:
            val = float(core)
        except ValueError:
            return None
        if not math.isfinite(val):
            return None
        if val == 0.0:
            return 0.0
        return -val if negative else val
    return None


def to_float(value: Any) -> float:
    """Best-effort conversion of Excel cell values to float (0.0 when missing)."""
    parsed = to_optional_float(value)
    return 0.0 if parsed is None else parsed


def clean_numeric_dict(data: dict[str, Any], keys: list[str]) -> dict[str, float]:
    return {k: to_float(data.get(k)) for k in keys}
