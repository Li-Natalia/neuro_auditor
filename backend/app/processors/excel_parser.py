"""Excel parsing for financial statements (IFRS / RSBU).

The parser is heuristic: it scans an Excel workbook for sheets that look like the
balance sheet, income statement and cash flow statement (by sheet name hints,
then by row-label content, falling back to sheet order only when nothing matches),
and locates rows by label to extract headline figures. Missing line items are
kept as ``None`` rather than substituted with ``0.0``; genuine zeros in the
source report are preserved as ``0.0``.

Design notes
------------
* Line items are described by :class:`LineItem` specs: an ordered tuple of
  ``include`` regexes (most specific first) plus ``exclude`` regexes. A row is
  a candidate only if some include pattern matches its normalised label and no
  exclude pattern does. Rows containing a numeric value take precedence over
  blank section-header rows; among equal-valued candidates the lowest rank and
  earliest row wins.
* The reporting period is chosen deterministically: the header row is
  detected, every header cell is turned into a sortable period key and the
  column with the latest period wins (ties -> right-most). Values are read from
  that single column and a legitimate ``0`` is kept as ``0.0``.
* ``.xls`` files are read with ``xlrd`` (which only supports the legacy
  format), everything else with ``openpyxl``.
"""
from __future__ import annotations

import datetime as _dt
import logging
import numbers
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pandas as pd

from app.utils.data_cleaners import _MISSING_TOKENS, to_optional_float

logger = logging.getLogger("fin-auditor")


# ---------------------------------------------------------------------------
# Label matching
# ---------------------------------------------------------------------------
_WHITESPACE_RE = re.compile(r"\s+")


def normalise_label(label: Any) -> str:
    """Lower-case, fold ``ё``→``е`` and collapse whitespace (incl. NBSP)."""
    text = str(label).lower().replace("ё", "е")
    return _WHITESPACE_RE.sub(" ", text).strip()


@dataclass(frozen=True)
class LineItem:
    """Collision-proof spec for locating one line item by its row label.

    ``include`` patterns are ordered most-specific-first; ``exclude`` patterns
    veto a row regardless of which include pattern matched. Both are searched
    (``re.search``) against the *normalised* label, so patterns are written in
    lower case with ``е`` instead of ``ё``.
    """

    include: tuple[str, ...]
    exclude: tuple[str, ...] = ()
    _include_re: tuple[re.Pattern[str], ...] = field(
        init=False, repr=False, compare=False, default=()
    )
    _exclude_re: tuple[re.Pattern[str], ...] = field(
        init=False, repr=False, compare=False, default=()
    )

    def __post_init__(self) -> None:
        object.__setattr__(self, "_include_re", tuple(re.compile(p) for p in self.include))
        object.__setattr__(self, "_exclude_re", tuple(re.compile(p) for p in self.exclude))

    def match_rank(self, label: Any) -> int | None:
        """Index of the first include pattern matching ``label`` or ``None``.

        ``None`` is also returned when any exclude pattern matches. Lower rank
        means a more specific match.
        """
        text = normalise_label(label)
        if any(p.search(text) for p in self._exclude_re):
            return None
        for rank, pattern in enumerate(self._include_re):
            if pattern.search(text):
                return rank
        return None


BALANCE_ITEMS: dict[str, LineItem] = {
    "totalAssets": LineItem(
        include=(
            r"\bитого актив",
            r"\bвалюта баланса",
            r"\bактивы всего",
            r"\btotal assets",
            r"\bбаланс\b",
            r"\bвсего активов\b",
            r"\bassets total\b",
        ),
        exclude=(r"\bless\b", r"\bnet of\b"),
    ),
    "currentAssets": LineItem(
        include=(
            r"\bитого оборотн\w* актив",
            r"\bоборотн\w* актив",
            r"\bитого по разделу ii\b",
            r"\bтекущ\w* актив",
            r"\btotal current assets",
            r"\bcurrent assets",
        ),
        exclude=(r"внеоборотн", r"non[- ]?current", r"other current", r"прочие оборотн", r"прочие текущ"),
    ),
    "nonCurrentAssets": LineItem(
        include=(
            r"\bитого внеоборотн\w* актив",
            r"\bвнеоборотн\w* актив",
            r"\bитого по разделу i\b",
            r"\btotal non[- ]?current assets",
            r"\bnon[- ]?current assets",
            r"\bдолгосрочн\w* актив",
        ),
        exclude=(r"other non[- ]?current", r"прочие внеоборотн"),
    ),
    "totalLiabilities": LineItem(
        include=(
            r"\bобязательства? всего",
            r"\bитого обязательств",
            r"\bвсего обязательств",
            r"\btotal liabilities",
            r"\bliabilities total\b",
        ),
        exclude=(r"капитал", r"equity", r"краткосрочн", r"долгосрочн", r"current"),
    ),
    "currentLiabilities": LineItem(
        include=(
            r"\bкраткосрочн\w* обязательств",
            r"\bитого по разделу v\b",
            r"\bтекущ\w* обязательств",
            r"\btotal current liabilities",
            r"\bcurrent liabilities",
        ),
        exclude=(r"прочие", r"долгосрочн", r"non[- ]?current", r"other current", r"отложен", r"deferred"),
    ),
    "equity": LineItem(
        include=(
            r"\bитого капитал",
            r"\bкапитал и резервы",
            r"\bитого по разделу iii\b",
            r"\bсобственн\w* капитал",
            r"\btotal equity",
            r"\bequity\b",
            r"\bкапитал\b",
            r"\btotal shareholders'? equity",
            r"\btotal stockholders'? equity",
        ),
        exclude=(
            r"уставн",
            r"добавочн",
            r"резервн",
            r"оборотн",
            r"заемн",
            r"обязательств",
            r"liabilities",
            r"share capital",
            r"working capital",
            r"non[- ]?controlling",
        ),
    ),
    "inventory": LineItem(
        include=(r"\bзапасы", r"\binventor", r"\bтоварно-материальн\w* запас"),
        exclude=(r"изменени", r"change in"),
    ),
    "accountsReceivable": LineItem(
        include=(
            r"\bдебиторск",
            r"\btrade and other receivables",
            r"\btrade receivables",
            r"\baccounts receivable",
            r"\bдебиторка",
            r"\breceivables\b",
        ),
        exclude=(r"долгосрочн", r"non[- ]?current"),
    ),
    "cash": LineItem(
        include=(
            r"\bденежные средства",
            r"\bденьги",
            r"\bcash and cash equivalents",
            r"\bcash and bank balances",
            r"\bcash\b",
        ),
        exclude=(
            r"поток",
            r"движени",
            r"изменени",
            r"flow",
            r"change",
            r"restricted",
            r"at (?:the )?(?:beginning|end)",
            r"на начало",
            r"на конец",
        ),
    ),
}

INCOME_ITEMS: dict[str, LineItem] = {
    "revenue": LineItem(
        include=(
            r"\bвыручка",
            r"\btotal revenue",
            r"\brevenue",
            r"\bдоходы от реализации",
            r"\bsales revenue",
            r"\bnet sales",
            r"\bturnover\b",
        ),
        exclude=(r"cost of", r"себестоимост", r"deferred", r"отложен"),
    ),
    "costOfSales": LineItem(
        include=(
            r"\bсебестоимость",
            r"\bcost of sales",
            r"\bcost of revenue",
            r"\bcost of goods sold",
            r"\bcogs\b",
        ),
    ),
    "grossProfit": LineItem(
        include=(
            r"\bваловая прибыль",
            r"\bваловой убыток",
            r"\bgross profit",
            r"\bgross loss",
            r"\bgross income",
            r"\bgross margin",
        ),
    ),
    "operatingExpenses": LineItem(
        include=(
            r"\bкоммерческие и управленческие",
            r"\bоперационные расходы",
            r"\boperating expenses",
            r"\bselling,?\s+general\s+and\s+administrative",
            r"\bsg&a\b",
            r"\badministrative expenses",
            r"\bdistribution costs",
        ),
    ),
    "operatingProfit": LineItem(
        include=(
            r"\b(?:прибыль\s*(?:/\s*)?(?:\(?\s*убыток\s*\)?\s*)?|убыток\s+)от продаж",
            r"\boperating (?:profit|income|loss)",
            r"\b(?:profit|loss) from operations",
            r"\bresults from operating activities",
            r"\b(?:прибыль|убыток) от операций",
            r"\bоперационн(?:ая прибыль|ый убыток)",
            r"\bebit\b",
        ),
        exclude=(r"before\s+working\s+capital", r"до\s+изменения"),
    ),
    "netProfit": LineItem(
        include=(
            r"\bчист(?:ая|ый)\s+(?:прибыль|убыток)",
            r"\bnet\s+(?:profit|income|loss)",
            r"\bprofit\s*(?:/\s*)?(?:\(?\s*loss\s*\)?\s*)?for the (?:year|period)",
            r"\bloss for the (?:year|period)",
            r"\bnet earnings",
            r"\b(?:прибыль\s*(?:/\s*)?(?:\(?\s*убыток\s*\)?\s*)?|убыток\s+)за (?:отчетный )?(?:год|период)",
            r"\btotal comprehensive (?:income|loss)",
        ),
        exclude=(
            r"до налогообложения",
            r"before tax",
            r"нераспредел",
            r"retained",
            r"non[- ]?controlling",
            r"per share",
            r"на акцию",
        ),
    ),
    "interestExpense": LineItem(
        include=(
            r"\bпроценты к уплате",
            r"\binterest expense",
            r"\bfinance costs?",
            r"\bfinancial expenses?",
            r"\bфинансовые расходы",
            r"\bрасходы по процентам",
        ),
        exclude=(r"к получению", r"income", r"доход"),
    ),
}

CASHFLOW_ITEMS: dict[str, LineItem] = {
    "operatingCashFlow": LineItem(
        include=(
            r"\bоперационн\w* деятельност",
            r"\bсальдо денежных потоков от текущих операций",
            r"\bденежный поток от операционной",
            r"\bnet cash (?:from|used in|generated from|provided by) operating activities",
            r"\bcash flows? from operating activities",
            r"\boperating activities",
        ),
    ),
    "investingCashFlow": LineItem(
        include=(
            r"\bинвестиционн\w* деятельност",
            r"\bnet cash (?:from|used in|provided by) investing activities",
            r"\bcash flows? from investing activities",
            r"\binvesting activities",
        ),
    ),
    "financingCashFlow": LineItem(
        include=(
            r"\bфинансов\w* деятельност",
            r"\bnet cash (?:from|used in|provided by) financing activities",
            r"\bcash flows? from financing activities",
            r"\bfinancing activities",
        ),
    ),
    "netCashFlow": LineItem(
        include=(
            r"\bчист\w* денежн\w* поток",
            r"\bизменение денежных средств",
            r"\bnet change in cash",
            r"\bnet (?:increase|decrease|increase/\(decrease\)|increase \(decrease\)) in cash",
            r"\bnet cash flow",
            r"\bсальдо денежных потоков за отчетный период",
        ),
    ),
}

STATEMENT_ITEMS: dict[str, dict[str, LineItem]] = {
    "balance": BALANCE_ITEMS,
    "income": INCOME_ITEMS,
    "cashflow": CASHFLOW_ITEMS,
}

SHEET_HINTS: dict[str, list[str]] = {
    "balance": [
        "баланс",
        "balance",
        "активы",
        "balance sheet",
        "statement of financial position",
        "financial position",
        "sofp",
    ],
    "income": [
        "прибыль",
        "прибыл",
        "убыток",
        "убытк",
        "income",
        "p&l",
        "pnl",
        "profit or loss",
        "profit and loss",
        "comprehensive income",
        "финансовые результаты",
        "опу",
        "офр",
    ],
    "cashflow": [
        "денежн",
        "cash flow",
        "cashflow",
        "cash flows",
        "движение денежных",
        "оддс",
    ],
}

REQUIRED_BALANCE_FIELDS: tuple[str, ...] = (
    "totalAssets",
    "currentAssets",
    "currentLiabilities",
    "totalLiabilities",
    "equity",
)
REQUIRED_INCOME_FIELDS: tuple[str, ...] = (
    "revenue",
    "netProfit",
    "operatingProfit",
)

FIELD_LABELS: dict[str, str] = {
    "totalAssets": "Итого активов",
    "currentAssets": "Оборотные активы",
    "nonCurrentAssets": "Внеоборотные активы",
    "totalLiabilities": "Обязательства всего",
    "currentLiabilities": "Краткосрочные обязательства",
    "equity": "Собственный капитал",
    "inventory": "Запасы",
    "accountsReceivable": "Дебиторская задолженность",
    "cash": "Денежные средства",
    "revenue": "Выручка",
    "costOfSales": "Себестоимость",
    "grossProfit": "Валовая прибыль",
    "operatingExpenses": "Коммерческие и управленческие расходы",
    "operatingProfit": "Прибыль от продаж",
    "netProfit": "Чистая прибыль",
    "interestExpense": "Проценты к уплате",
}


# ---------------------------------------------------------------------------
# Cell helpers
# ---------------------------------------------------------------------------
def _is_blank(cell: Any) -> bool:
    """True for ``None``, NaN/NaT and empty/whitespace-only strings."""
    if cell is None:
        return True
    if isinstance(cell, str):
        return not cell.strip()
    try:
        return bool(pd.isna(cell))
    except (TypeError, ValueError):
        return False


def _is_missing_marker(cell: Any) -> bool:
    """True for explicit missing-value placeholders such as ``-``, ``—``, ``н/д``, ``n/a``."""
    if not isinstance(cell, str):
        return False
    compact = re.sub(r"[\s\xa0\u202f]+", "", cell).lower()
    return compact in _MISSING_TOKENS


def _is_number(cell: Any) -> bool:
    return isinstance(cell, numbers.Real) and not isinstance(cell, bool)


def _is_numeric_cell(cell: Any) -> bool:
    """A real number or a string that parses cleanly as a finite float."""
    return to_optional_float(cell) is not None


def _cell_to_optional_float(cell: Any) -> float | None:
    """Convert a cell to float, preserving ``0.0`` and returning ``None`` when missing."""
    if _is_blank(cell):
        return None
    return to_optional_float(cell)


# ---------------------------------------------------------------------------
# Reporting period / header detection
# ---------------------------------------------------------------------------
_HEADER_SCAN_ROWS = 10
_DATE_RE = re.compile(r"(\d{2})[./](\d{2})[./](\d{4})")
_ISO_DATE_RE = re.compile(r"((?:19|20)\d{2})[-/](\d{2})[-/](\d{2})")
_BARE_YEAR_RE = re.compile(r"(?<!\d)((?:19|20)\d{2})(?!\d)")
_YEAR_MIN, _YEAR_MAX = 1990, 2100


@dataclass(frozen=True)
class HeaderInfo:
    """Where the header row is and which column holds the reporting period."""

    row_index: int
    value_col: int
    period_label: str | None
    #: Columns whose header cell carries a period key (used as the fallback
    #: pool when the chosen cell is blank); empty when no header cell had one.
    period_cols: tuple[int, ...] = ()


def _period_key(cell: Any) -> tuple[int, int, int] | None:
    """Sortable ``(year, month, day)`` for a header cell, or ``None``.

    * datetime / ``pd.Timestamp`` → ``(y, m, d)``
    * integral number in 1990..2100 → ``(y, 12, 31)``
    * string with ``dd.mm.yyyy`` / ``dd/mm/yyyy`` / ``yyyy-mm-dd`` → ``(y, m, d)``
    * string containing a bare four-digit year → ``(y, 12, 31)``
    """
    if _is_blank(cell):
        return None
    if isinstance(cell, _dt.date):  # datetime.datetime / pd.Timestamp subclass date
        return (cell.year, cell.month, cell.day)
    if _is_number(cell):
        value = float(cell)
        if value.is_integer() and _YEAR_MIN <= int(value) <= _YEAR_MAX:
            return (int(value), 12, 31)
        return None
    if isinstance(cell, str):
        m = _DATE_RE.search(cell)
        if m:
            day, month, year = (int(g) for g in m.groups())
            if 1 <= month <= 12 and 1 <= day <= 31 and _YEAR_MIN <= year <= _YEAR_MAX:
                return (year, month, day)
        m = _ISO_DATE_RE.search(cell)
        if m:
            year, month, day = (int(g) for g in m.groups())
            if 1 <= month <= 12 and 1 <= day <= 31 and _YEAR_MIN <= year <= _YEAR_MAX:
                return (year, month, day)
        m = _BARE_YEAR_RE.search(cell)
        if m:
            return (int(m.group(1)), 12, 31)
    return None


def _period_label(cell: Any) -> str:
    if isinstance(cell, _dt.date):
        return cell.strftime("%d.%m.%Y")
    if _is_number(cell) and float(cell).is_integer():
        return str(int(cell))
    return str(cell).strip()


def _is_header_cell(cell: Any) -> bool:
    """Blank, period-like (date / year) or non-numeric text."""
    if _is_blank(cell):
        return True
    if _period_key(cell) is not None:
        return True
    if isinstance(cell, str):
        return not _is_numeric_cell(cell)
    return False


def _detect_header(df: pd.DataFrame) -> HeaderInfo | None:
    """Locate the header row within the first rows of a statement sheet.

    Prefers the first candidate row that carries at least one recognised
    period/date key (so unit rows such as ``["Баланс", "тыс. руб.", None]``
    above the period header do not shadow it). Falls back to the first
    non-numeric candidate row when no row carries a period key.
    """
    n_cols = df.shape[1]
    if n_cols < 2:
        return None
    fallback: HeaderInfo | None = None
    for row_index in range(min(_HEADER_SCAN_ROWS, len(df))):
        cells = [df.iat[row_index, col] for col in range(1, n_cols)]
        if not all(_is_header_cell(c) for c in cells):
            if fallback is not None:
                # We have entered numeric data rows; stop searching so footnotes
                # below the table cannot steal a non-dated header row.
                break
            continue
        if all(_is_blank(c) or _is_missing_marker(c) for c in cells):
            continue
        keyed = [(key, offset) for offset, c in enumerate(cells) if (key := _period_key(c))]
        if keyed:
            _, best = max(keyed)  # latest period; on ties the larger offset wins
            return HeaderInfo(
                row_index=row_index,
                value_col=best + 1,
                period_label=_period_label(cells[best]),
                period_cols=tuple(offset + 1 for _, offset in keyed),
            )
        if fallback is None:
            best = max(
                offset
                for offset, c in enumerate(cells)
                if not _is_blank(c) and not _is_missing_marker(c)
            )
            fallback = HeaderInfo(
                row_index=row_index,
                value_col=best + 1,
                period_label=_period_label(cells[best]),
                period_cols=(),
            )
    return fallback


def _rightmost_numeric_col(df: pd.DataFrame) -> int:
    """Right-most column (after the label column) containing any numeric cell."""
    for col in range(df.shape[1] - 1, 0, -1):
        if any(_is_numeric_cell(c) for c in df.iloc[:, col]):
            return col
    return df.shape[1] - 1


# ---------------------------------------------------------------------------
# Extraction
# ---------------------------------------------------------------------------
def _prepare(df: pd.DataFrame) -> pd.DataFrame:
    """Drop fully blank rows/columns, renumber and use plain Python scalars."""
    df = df.astype(object)
    row_mask = [
        any(not _is_blank(c) for c in row)
        for row in df.itertuples(index=False, name=None)
    ]
    df = df.loc[row_mask]
    if df.empty:
        return df.reset_index(drop=True)
    col_mask = [
        any(not _is_blank(c) for c in df.iloc[:, i]) for i in range(df.shape[1])
    ]
    df = df.loc[:, col_mask].reset_index(drop=True)
    df.columns = range(df.shape[1])
    return df


def _row_value(
    row: pd.Series, value_col: int, fallback_cols: tuple[int, ...]
) -> float | None:
    """Value of the period column (``0.0`` is kept; explicit dash returns ``None``).

    Only a genuinely blank cell in ``value_col`` falls back to ``fallback_cols``;
    an explicit dash/placeholder (``-``, ``—``, ``–``, ``н/д``, ``n/a``) does
    not borrow figures from prior periods.
    """
    cell = row[value_col]
    val = _cell_to_optional_float(cell)
    if val is not None:
        return val
    if not _is_blank(cell):
        return None
    for col in reversed(fallback_cols):
        if col == value_col:
            continue
        candidate = _cell_to_optional_float(row[col])
        if candidate is not None:
            return candidate
    return None


def _extract(
    df: pd.DataFrame | None, items: dict[str, LineItem]
) -> tuple[dict[str, float | None], HeaderInfo | None]:
    """Extract every line item from a statement sheet (``None`` when not found)."""
    result: dict[str, float | None] = {key: None for key in items}
    if df is None or df.empty:
        return result, None
    df = _prepare(df)
    if df.shape[1] < 2 or df.empty:
        return result, None

    header = _detect_header(df)
    if header is not None:
        first_data_row = header.row_index + 1
        value_col = header.value_col
        fallback_cols = header.period_cols or tuple(range(1, df.shape[1]))
    else:
        first_data_row = 0
        value_col = _rightmost_numeric_col(df)
        fallback_cols = tuple(range(1, df.shape[1]))

    labels = [normalise_label(v) for v in df.iloc[:, 0].tolist()]
    for key, item in items.items():
        # Tuple: (is_missing, rank, row_pos, value). Rows with an actual number
        # (including 0.0) always beat blank section-header rows.
        best: tuple[bool, int, int, float | None] | None = None
        for pos in range(first_data_row, len(labels)):
            rank = item.match_rank(labels[pos])
            if rank is None:
                continue
            val = _row_value(df.iloc[pos], value_col, fallback_cols)
            candidate = (val is None, rank, pos, val)
            if best is None or candidate[:2] < best[:2]:
                best = candidate
            if rank == 0 and val is not None:
                break  # most specific pattern with a value, earliest row
        if best is not None:
            result[key] = best[3]
    return result, header


def _reconcile_balance(balance: dict[str, float | None]) -> list[str]:
    """Fill gaps / fix inconsistencies between the balance-sheet totals.

    Derives a missing total or section only when both other components are
    present (``is not None``); otherwise leaves missing fields as ``None``.
    Mutates ``balance`` in place and returns human-readable warnings.
    """
    warnings: list[str] = []
    total = balance.get("totalAssets")
    current = balance.get("currentAssets")
    non_current = balance.get("nonCurrentAssets")
    equity = balance.get("equity")

    if non_current is None and total is not None and current is not None:
        non_current = max(total - current, 0.0)
        balance["nonCurrentAssets"] = non_current
        warnings.append(
            "Внеоборотные активы не найдены — рассчитаны как итого активов минус "
            f"оборотные активы ({non_current:,.0f})."
        )

    if current is None and total is not None and non_current is not None:
        current = max(total - non_current, 0.0)
        balance["currentAssets"] = current
        warnings.append(
            "Оборотные активы не найдены — рассчитаны как итого активов минус "
            f"внеоборотные активы ({current:,.0f})."
        )

    if (
        total is not None
        and current is not None
        and non_current is not None
        and total > 0
        and abs(current + non_current - total) > 0.01 * total
    ):
        fixed = max(total - non_current, 0.0)
        warnings.append(
            f"Оборотные ({current:,.0f}) + внеоборотные ({non_current:,.0f}) активы "
            f"не сходятся с итогом активов ({total:,.0f}); оборотные активы "
            f"заменены на {fixed:,.0f}."
        )
        current = fixed
        balance["currentAssets"] = current

    if total is None and current is not None and non_current is not None:
        total = current + non_current
        balance["totalAssets"] = total
        warnings.append(
            "Итого активов не найдено — рассчитано как сумма оборотных и "
            f"внеоборотных активов ({total:,.0f})."
        )

    total_liabilities = balance.get("totalLiabilities")
    if (
        total_liabilities is not None
        and total is not None
        and total > 0
        and total_liabilities == total
        and equity is not None
        and equity != 0
    ):
        fixed = max(total - equity, 0.0)
        warnings.append(
            f"Обязательства ({total_liabilities:,.0f}) совпадают с итогом баланса — "
            "вероятно, взят итог пассива; заменены на итого активов минус капитал "
            f"({fixed:,.0f})."
        )
        balance["totalLiabilities"] = fixed
    elif total_liabilities is None and total is not None and equity is not None:
        fixed = max(total - equity, 0.0)
        balance["totalLiabilities"] = fixed
        warnings.append(
            "Обязательства не найдены — рассчитаны как итого активов минус "
            f"капитал ({fixed:,.0f})."
        )

    for message in warnings:
        logger.info("Balance reconciliation: %s", message)
    return warnings


# ---------------------------------------------------------------------------
# Workbook level
# ---------------------------------------------------------------------------
def _engine_for(file_path: str | Path) -> str:
    """``xlrd`` for legacy ``.xls`` workbooks, ``openpyxl`` for everything else."""
    return "xlrd" if Path(file_path).suffix.lower() == ".xls" else "openpyxl"


def _score_sheet_content(df: pd.DataFrame | None, items: dict[str, LineItem]) -> int:
    """Count distinct line-item specs matching labels in column 0 of ``df``."""
    if df is None or df.empty:
        return 0
    prepared = _prepare(df)
    if prepared.shape[1] < 2 or prepared.empty:
        return 0
    header = _detect_header(prepared)
    first_data_row = header.row_index + 1 if header is not None else 0
    labels = [normalise_label(v) for v in prepared.iloc[first_data_row:, 0].tolist()]
    if not labels:
        return 0
    return sum(
        1 for item in items.values() if any(item.match_rank(lbl) is not None for lbl in labels)
    )


def _find_sheets(xls: pd.ExcelFile) -> dict[str, pd.DataFrame | None]:
    """Locate balance / income / cashflow sheets by name hints, then content, then position."""
    found: dict[str, pd.DataFrame | None] = {"balance": None, "income": None, "cashflow": None}
    assigned: set[str] = set()
    parsed_cache: dict[str, pd.DataFrame] = {}

    def _get_df(sheet_name: str) -> pd.DataFrame:
        if sheet_name not in parsed_cache:
            # keep_default_na=False preserves explicit "n/a"/"N/A" strings so
            # _row_value can distinguish them from genuinely blank cells.
            parsed_cache[sheet_name] = xls.parse(
                sheet_name=sheet_name, header=None, keep_default_na=False
            )
        return parsed_cache[sheet_name]

    # 1. Sheet-name hint matching (one sheet maps to at most one statement type).
    for sheet in xls.sheet_names:
        name = normalise_label(sheet)
        for key, hints in SHEET_HINTS.items():
            if found[key] is None and any(h in name for h in hints):
                found[key] = _get_df(sheet)
                assigned.add(sheet)
                break

    # 2. Content-based detection for remaining keys across unassigned sheets.
    missing_keys = [k for k, v in found.items() if v is None]
    unassigned_sheets = [s for s in xls.sheet_names if s not in assigned]
    any_content_match = False
    if missing_keys and unassigned_sheets:
        candidates: list[tuple[int, float, int, str, str]] = []
        for idx, sheet in enumerate(unassigned_sheets):
            df = _get_df(sheet)
            for key in missing_keys:
                items = STATEMENT_ITEMS[key]
                score = _score_sheet_content(df, items)
                if score > 0:
                    candidates.append((score, score / len(items), -idx, key, sheet))
        if candidates:
            any_content_match = True
            candidates.sort(reverse=True)
            for _, _, _, key, sheet in candidates:
                if found[key] is None and sheet not in assigned:
                    found[key] = _get_df(sheet)
                    assigned.add(sheet)

    # 3. Positional fallback only when content-based detection matched nothing.
    if not any_content_match:
        sheets = xls.sheet_names
        for key, idx in zip(("balance", "income", "cashflow"), range(3)):
            if found[key] is None and len(sheets) > idx and sheets[idx] not in assigned:
                found[key] = _get_df(sheets[idx])
                assigned.add(sheets[idx])

    return found


def parse_workbook(file_path: str) -> dict:
    """Parse an Excel workbook into balance / income / cashflow dicts.

    Returns ``{"balance": {...}, "income": {...}, "cashflow": {...},
    "meta": {"period": <label or None>, "warnings": [...],
    "missingFields": [...], "isIncomplete": <bool>}}``. Missing line items
    remain ``None`` rather than being replaced with ``0.0``.
    """
    with pd.ExcelFile(file_path, engine=_engine_for(file_path)) as xls:
        sheets = _find_sheets(xls)

    balance, balance_header = _extract(sheets["balance"], BALANCE_ITEMS)
    income, income_header = _extract(sheets["income"], INCOME_ITEMS)
    cashflow, cashflow_header = _extract(sheets["cashflow"], CASHFLOW_ITEMS)

    warnings = _reconcile_balance(balance)

    # Derive OPU / ODDS subtotals only when every required component is present.
    # Expenses may be formatted in parentheses as negative numbers (e.g. "(1 200)"),
    # so subtract their magnitude to avoid adding expenses to revenue/gross profit.
    if (
        income.get("grossProfit") is None
        and income.get("revenue") is not None
        and income.get("costOfSales") is not None
    ):
        income["grossProfit"] = income["revenue"] - abs(income["costOfSales"])

    if (
        income.get("operatingProfit") is None
        and income.get("grossProfit") is not None
        and income.get("operatingExpenses") is not None
    ):
        income["operatingProfit"] = income["grossProfit"] - abs(income["operatingExpenses"])

    if (
        cashflow.get("netCashFlow") is None
        and cashflow.get("operatingCashFlow") is not None
        and cashflow.get("investingCashFlow") is not None
        and cashflow.get("financingCashFlow") is not None
    ):
        cashflow["netCashFlow"] = (
            cashflow["operatingCashFlow"]
            + cashflow["investingCashFlow"]
            + cashflow["financingCashFlow"]
        )

    missing_fields: list[str] = [
        k for k in REQUIRED_BALANCE_FIELDS if balance.get(k) is None
    ] + [
        k for k in REQUIRED_INCOME_FIELDS if income.get(k) is None
    ]

    if balance.get("inventory") is None:
        warnings.append(
            "Строка «Запасы» не найдена — коэффициент быстрой ликвидности не рассчитан."
        )

    if missing_fields:
        missing_labels = ", ".join(FIELD_LABELS.get(k, k) for k in missing_fields)
        warnings.append(
            f"Анализ неполный: не найдены обязательные строки отчётности — {missing_labels}."
        )

    headers = (balance_header, income_header, cashflow_header)
    period = next((h.period_label for h in headers if h and h.period_label), None)
    return {
        "balance": balance,
        "income": income,
        "cashflow": cashflow,
        "meta": {
            "period": period,
            "warnings": warnings,
            "missingFields": missing_fields,
            "isIncomplete": bool(missing_fields),
        },
    }
