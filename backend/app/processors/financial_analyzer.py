"""Financial ratio calculations from parsed statements."""
from __future__ import annotations

from typing import Any

from app.processors.excel_parser import FIELD_LABELS


def safe_div(a: float | None, b: float | None) -> float | None:
    """Divide ``a`` by ``b``; return ``None`` if either operand is missing or ``b == 0``."""
    if a is None or b is None:
        return None
    denom = float(b)
    if denom == 0.0:
        return None
    return float(a) / denom


def safe_pos_div(a: float | None, b: float | None) -> float | None:
    """Divide ``a`` by ``b`` only when ``b > 0``; return ``None`` otherwise.

    Prevents economically meaningless ratios (e.g. positive ROE from negative
    profit divided by negative equity, or negative debt-to-equity).
    """
    if a is None or b is None:
        return None
    denom = float(b)
    if denom <= 0.0:
        return None
    return float(a) / denom


def _opt_float(mapping: dict[str, Any], key: str) -> float | None:
    value = mapping.get(key)
    if value is None or isinstance(value, bool):
        return None
    return float(value)


def _round_opt(value: float | None, ndigits: int) -> float | None:
    if value is None:
        return None
    rounded = round(value, ndigits)
    return 0.0 if rounded == 0.0 else rounded


def compute_ratios(
    balance: dict[str, Any], income: dict[str, Any]
) -> dict[str, float | None]:
    """Compute headline financial ratios; return ``None`` when operands are missing or denominator <= 0."""
    current_assets = _opt_float(balance, "currentAssets")
    inventory = _opt_float(balance, "inventory")
    current_liab = _opt_float(balance, "currentLiabilities")
    total_assets = _opt_float(balance, "totalAssets")
    equity = _opt_float(balance, "equity")
    total_liab = _opt_float(balance, "totalLiabilities")
    revenue = _opt_float(income, "revenue")
    net_profit = _opt_float(income, "netProfit")
    operating_profit = _opt_float(income, "operatingProfit")

    current_ratio = safe_pos_div(current_assets, current_liab)
    quick_numerator = (
        current_assets - inventory
        if current_assets is not None and inventory is not None
        else None
    )
    quick_ratio = safe_pos_div(quick_numerator, current_liab)
    roa_raw = safe_pos_div(net_profit, total_assets)
    roe_raw = safe_pos_div(net_profit, equity)
    ros_raw = safe_pos_div(operating_profit, revenue)
    debt_to_equity = safe_pos_div(total_liab, equity)
    asset_turnover = safe_pos_div(revenue, total_assets)

    return {
        "currentRatio": _round_opt(current_ratio, 3),
        "quickRatio": _round_opt(quick_ratio, 3),
        "roa": _round_opt(roa_raw * 100, 2) if roa_raw is not None else None,
        "roe": _round_opt(roe_raw * 100, 2) if roe_raw is not None else None,
        "ros": _round_opt(ros_raw * 100, 2) if ros_raw is not None else None,
        "debtToEquity": _round_opt(debt_to_equity, 3),
        "assetTurnover": _round_opt(asset_turnover, 3),
    }


def _fmt_num(value: Any, spec: str) -> str:
    if value is None or isinstance(value, bool):
        return "н/д"
    return format(float(value), spec)


def _fmt_pct(value: Any) -> str:
    if value is None or isinstance(value, bool):
        return "н/д"
    return f"{float(value):.1f}%"


def build_summary(
    balance: dict,
    income: dict,
    ratios: dict,
    period: str | None = None,
    meta: dict[str, Any] | None = None,
) -> str:
    """Compose a short textual summary of the financial state.

    ``period`` is the reporting-period label detected by the Excel parser
    (e.g. ``"на 31.12.2025"``); when given it prefixes the summary. Missing
    values are rendered as «н/д» and incomplete analyses append a warning.
    """
    parts: list[str] = []
    if period:
        parts.append(f"Отчётный период: {period}.")
    parts.append(
        f"Выручка составила {_fmt_num(income.get('revenue'), ',.0f')}, "
        f"чистая прибыль — {_fmt_num(income.get('netProfit'), ',.0f')}."
    )
    parts.append(
        f"Текущая ликвидность — {_fmt_num(ratios.get('currentRatio'), '.2f')}, "
        f"быстрая — {_fmt_num(ratios.get('quickRatio'), '.2f')}."
    )
    parts.append(
        f"Рентабельность: ROA {_fmt_pct(ratios.get('roa'))}, "
        f"ROE {_fmt_pct(ratios.get('roe'))}, ROS {_fmt_pct(ratios.get('ros'))}."
    )
    if meta:
        missing_fields = list(meta.get("missingFields") or [])
        if meta.get("isIncomplete") or missing_fields:
            if missing_fields:
                missing_names = ", ".join(FIELD_LABELS.get(k, k) for k in missing_fields)
                parts.append(
                    "Анализ неполный: в отчёте не найдены обязательные показатели "
                    f"({missing_names})."
                )
            else:
                parts.append(
                    "Анализ неполный: в отчёте не найдены обязательные показатели."
                )
    return " ".join(parts)
