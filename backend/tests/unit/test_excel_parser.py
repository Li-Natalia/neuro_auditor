"""Unit tests for the Excel statement parser.

Covers collision-proof label matching, deterministic reporting-period choice,
balance reconciliation and the engine selection for legacy ``.xls`` files.
"""
from __future__ import annotations

import datetime as dt
from pathlib import Path

import openpyxl
import pandas as pd
import pytest

from app.processors.excel_parser import (
    BALANCE_ITEMS,
    FIELD_LABELS,
    INCOME_ITEMS,
    HeaderInfo,
    _detect_header,
    _engine_for,
    _period_key,
    _reconcile_balance,
    parse_workbook,
)
from app.processors.financial_analyzer import compute_ratios
from app.utils.data_cleaners import to_float, to_optional_float

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"

# Figures of the "На конец" column in sample_rsbu.xlsx / .xls
EXPECTED_RSBU_BALANCE = {
    "totalAssets": 1_500_000,
    "currentAssets": 300_000,
    "nonCurrentAssets": 1_200_000,
    "totalLiabilities": 900_000,
    "currentLiabilities": 800_000,
    "equity": 600_000,
    "inventory": 100_000,
    "accountsReceivable": 280_000,
    "cash": 20_000,
}


def _write_workbook(path: Path, sheets: dict[str, list[list]]) -> Path:
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for title, rows in sheets.items():
        ws = wb.create_sheet(title)
        for row in rows:
            ws.append(row)
    wb.save(path)
    return path


# ---------------------------------------------------------------------------
# Fixture workbooks
# ---------------------------------------------------------------------------
def test_parse_sample_rsbu_xlsx():
    parsed = parse_workbook(str(FIXTURES / "sample_rsbu.xlsx"))

    assert parsed["balance"] == EXPECTED_RSBU_BALANCE
    assert parsed["income"]["revenue"] == 2_000_000
    assert parsed["income"]["netProfit"] == 50_000
    assert parsed["cashflow"]["operatingCashFlow"] == 100_000
    assert parsed["cashflow"]["investingCashFlow"] == -200_000
    assert parsed["cashflow"]["financingCashFlow"] == 50_000
    assert parsed["cashflow"]["netCashFlow"] == -50_000
    assert parsed["meta"]["period"] == "На конец"
    assert parsed["meta"]["warnings"] == []
    assert parsed["meta"]["missingFields"] == []
    assert parsed["meta"]["isIncomplete"] is False


def test_parse_sample_report_large_uses_latest_period():
    parsed = parse_workbook(str(FIXTURES / "sample_report_large.xlsx"))
    balance, income, cashflow = parsed["balance"], parsed["income"], parsed["cashflow"]

    assert balance["currentAssets"] == 100_000_000
    assert balance["nonCurrentAssets"] == 150_000_000
    assert balance["totalAssets"] == 250_000_000
    assert balance["totalLiabilities"] == 130_000_000
    assert balance["equity"] == 120_000_000
    assert balance["currentLiabilities"] == 80_000_000
    assert income["revenue"] == 320_000_000
    assert income["netProfit"] == 12_000_000
    assert cashflow["operatingCashFlow"] == 30_000_000
    assert cashflow["investingCashFlow"] == -22_000_000
    assert parsed["meta"]["period"] == "на 31.12.2025"
    assert parsed["meta"]["warnings"] == []
    assert parsed["meta"]["missingFields"] == []
    assert parsed["meta"]["isIncomplete"] is False

    ratios = compute_ratios(balance, income)
    assert ratios["currentRatio"] == 1.25
    assert ratios["debtToEquity"] == pytest.approx(1.083, abs=1e-3)


def test_parse_sample_rsbu_xls_matches_xlsx():
    pytest.importorskip("xlrd")
    parsed = parse_workbook(str(FIXTURES / "sample_rsbu.xls"))

    assert parsed["balance"] == EXPECTED_RSBU_BALANCE
    assert parsed["income"]["revenue"] == 2_000_000
    assert parsed["income"]["netProfit"] == 50_000
    assert parsed["cashflow"]["netCashFlow"] == -50_000
    assert parsed["meta"]["period"] == "На конец"
    assert parsed["meta"]["isIncomplete"] is False
    assert parsed["meta"]["missingFields"] == []


# ---------------------------------------------------------------------------
# Reporting period selection
# ---------------------------------------------------------------------------
_PERIOD_ROWS = [
    ["Внеоборотные активы", 700, 400],
    ["Оборотные активы", 300, 500],
    ["Итого актив", 1000, 900],
    ["Капитал", 600, 500],
    ["Обязательства всего", 400, 400],
]


def test_latest_period_column_wins_even_when_it_is_first(tmp_path):
    header = ["Показатель", "на 31.12.2025", "на 31.12.2024"]
    path = _write_workbook(tmp_path / "latest_first.xlsx", {"Баланс": [header, *_PERIOD_ROWS]})

    parsed = parse_workbook(str(path))

    assert parsed["balance"]["currentAssets"] == 300  # column 1, not the right-most
    assert parsed["balance"]["nonCurrentAssets"] == 700
    assert parsed["balance"]["totalAssets"] == 1000
    assert parsed["meta"]["period"] == "на 31.12.2025"


def test_latest_period_column_wins_when_it_is_last(tmp_path):
    header = ["Показатель", "на 31.12.2024", "на 31.12.2025"]
    rows = [[label, older, latest] for label, latest, older in _PERIOD_ROWS]
    path = _write_workbook(tmp_path / "latest_last.xlsx", {"Баланс": [header, *rows]})

    parsed = parse_workbook(str(path))

    assert parsed["balance"]["currentAssets"] == 300
    assert parsed["balance"]["nonCurrentAssets"] == 700
    assert parsed["meta"]["period"] == "на 31.12.2025"


def test_zero_in_latest_period_is_kept_and_blank_falls_back(tmp_path):
    rows = [
        ["Показатель", "на 31.12.2025", "на 31.12.2024"],
        ["Запасы", 0, 500],
        ["Денежные средства", None, 250],
    ]
    path = _write_workbook(tmp_path / "zero.xlsx", {"Баланс": rows})

    balance = parse_workbook(str(path))["balance"]

    assert balance["inventory"] == 0.0  # a legitimate zero is not skipped
    assert balance["cash"] == 250  # blank cell -> right-most numeric cell


def test_headerless_sheet_uses_rightmost_numeric_column(tmp_path):
    rows = [["Запасы", 5, 7], ["Итого актив", 100, 120]]
    path = _write_workbook(tmp_path / "noheader.xlsx", {"Баланс": rows})

    parsed = parse_workbook(str(path))

    assert parsed["balance"]["inventory"] == 7
    assert parsed["balance"]["totalAssets"] == 120
    assert parsed["meta"]["period"] is None


@pytest.mark.parametrize(
    "cell, expected",
    [
        (dt.datetime(2025, 12, 31), (2025, 12, 31)),
        (pd.Timestamp("2024-06-30"), (2024, 6, 30)),
        (2025, (2025, 12, 31)),
        (2025.0, (2025, 12, 31)),
        ("на 31.12.2025", (2025, 12, 31)),
        ("2025", (2025, 12, 31)),
        ("За 2024 год", (2024, 12, 31)),
        ("На конец", None),
        ("12025", None),  # not a bare year
        (1_500_000, None),
        (None, None),
        (float("nan"), None),
    ],
)
def test_period_key(cell, expected):
    assert _period_key(cell) == expected


def test_detect_header_skips_title_row_and_picks_latest_period():
    df = pd.DataFrame(
        [
            ["Бухгалтерский баланс, тыс. руб.", None, None, None],
            ["Показатель", "на 31.12.2023", "на 31.12.2025", "на 31.12.2024"],
            ["Запасы", 1, 2, 3],
        ]
    )
    assert _detect_header(df) == HeaderInfo(
        row_index=1, value_col=2, period_label="на 31.12.2025", period_cols=(1, 2, 3)
    )


def test_detect_header_without_period_keys_uses_rightmost_column():
    df = pd.DataFrame([["Статья", "На начало", "На конец"], ["Запасы", 1, 2]])
    assert _detect_header(df) == HeaderInfo(row_index=0, value_col=2, period_label="На конец")


def test_detect_header_returns_none_without_header_row():
    df = pd.DataFrame([["Запасы", 1, 2], ["Итого актив", 3, 4]])
    assert _detect_header(df) is None


# ---------------------------------------------------------------------------
# Label matching (collision regressions)
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "key, label",
    [
        ("currentAssets", "Внеоборотные активы"),
        ("currentAssets", "Итого внеоборотных активов"),
        ("currentAssets", "Итого по разделу III"),
        ("nonCurrentAssets", "Итого по разделу III"),
        ("equity", "Уставный капитал"),
        ("equity", "Добавочный капитал"),
        ("equity", "Итого капитал и обязательства"),
        ("totalLiabilities", "Итого пассив"),
        ("totalLiabilities", "Итого капитал и обязательства"),
        ("totalAssets", "Итого капитал и обязательства"),
        ("currentLiabilities", "Прочие краткосрочные обязательства"),
        ("currentLiabilities", "Заёмные средства (краткосрочные)"),
        ("cash", "Чистое изменение денежных средств"),
    ],
)
def test_label_must_not_match(key, label):
    assert BALANCE_ITEMS[key].match_rank(label) is None


@pytest.mark.parametrize(
    "key, label, rank",
    [
        ("currentAssets", "Оборотные активы", 1),
        ("currentAssets", "  ИТОГО   оборотные активы", 0),
        ("currentAssets", "Итого по разделу II", 2),
        ("nonCurrentAssets", "Внеоборотные активы", 1),
        ("nonCurrentAssets", "Итого внеоборотных активов", 0),
        ("totalAssets", "Итого активов", 0),
        ("totalAssets", "БАЛАНС", 4),
        ("totalLiabilities", "Обязательства всего", 0),
        ("currentLiabilities", "Краткосрочные обязательства", 0),
        ("equity", "Капитал", 6),
        ("equity", "Капитал и резервы", 1),
        ("equity", "Итого по разделу III", 2),
        ("equity", "Собственный капитал", 3),
        ("cash", "Денежные средства и денежные эквиваленты", 0),
    ],
)
def test_label_matches_with_rank(key, label, rank):
    assert BALANCE_ITEMS[key].match_rank(label) == rank


def test_yo_is_folded_before_matching():
    # "Заёмные" must hit the "заемн" exclusion once ё is normalised to е.
    assert BALANCE_ITEMS["equity"].match_rank("Заёмный капитал") is None


# ---------------------------------------------------------------------------
# Balance reconciliation
# ---------------------------------------------------------------------------
def test_reconcile_balance_fixes_current_assets_when_totals_disagree():
    balance = {
        "totalAssets": 1_500_000.0,
        "currentAssets": 1_200_000.0,  # the old collision result
        "nonCurrentAssets": 1_200_000.0,
        "equity": 600_000.0,
        "totalLiabilities": 900_000.0,
    }
    warnings = _reconcile_balance(balance)

    assert balance["currentAssets"] == 300_000.0
    assert balance["nonCurrentAssets"] == 1_200_000.0
    assert balance["totalLiabilities"] == 900_000.0
    assert len(warnings) == 1


def test_reconcile_balance_replaces_liabilities_equal_to_balance_total():
    balance = {
        "totalAssets": 1_500.0,
        "currentAssets": 300.0,
        "nonCurrentAssets": 1_200.0,
        "equity": 600.0,
        "totalLiabilities": 1_500.0,  # "Итого пассив" mistaken for liabilities
    }
    warnings = _reconcile_balance(balance)

    assert balance["totalLiabilities"] == 900.0
    assert len(warnings) == 1


def test_reconcile_balance_leaves_consistent_figures_alone():
    balance = {
        "totalAssets": 1_500.0,
        "currentAssets": 300.0,
        "nonCurrentAssets": 1_200.0,
        "equity": 600.0,
        "totalLiabilities": 900.0,
    }
    assert _reconcile_balance(balance) == []
    assert balance["currentAssets"] == 300.0
    assert balance["totalLiabilities"] == 900.0


def test_reconcile_balance_derives_missing_totals():
    balance = {
        "totalAssets": None,
        "currentAssets": 300.0,
        "nonCurrentAssets": 1_200.0,
        "equity": 600.0,
        "totalLiabilities": None,
    }
    warnings = _reconcile_balance(balance)

    assert balance["totalAssets"] == 1_500.0
    assert balance["totalLiabilities"] == 900.0
    assert len(warnings) == 2


def test_reconcile_balance_preserves_explicit_zero_and_leaves_uncomputable_none():
    # Explicit 0.0 (e.g. a debt-free company with no non-current assets) is kept, not treated as missing.
    debt_free = {
        "totalAssets": 1_000.0,
        "currentAssets": 1_000.0,
        "nonCurrentAssets": 0.0,
        "equity": 1_000.0,
        "totalLiabilities": 0.0,
    }
    assert _reconcile_balance(debt_free) == []
    assert debt_free["nonCurrentAssets"] == 0.0
    assert debt_free["totalLiabilities"] == 0.0

    # When too many pieces are None, missing sections remain None instead of being fabricated.
    incomplete = {
        "totalAssets": 1_000.0,
        "currentAssets": None,
        "nonCurrentAssets": None,
        "equity": None,
        "totalLiabilities": None,
    }
    assert _reconcile_balance(incomplete) == []
    assert incomplete["currentAssets"] is None
    assert incomplete["nonCurrentAssets"] is None
    assert incomplete["totalLiabilities"] is None


# ---------------------------------------------------------------------------
# Data cleaners: explicit zero vs missing / dash / text
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "raw, expected",
    [
        (0, 0.0),
        (0.0, 0.0),
        ("0", 0.0),
        ("0,00", 0.0),
        ("(0)", 0.0),
        ("-0", 0.0),
        ("1 234,56", 1234.56),
        ("(1 234,50)", -1234.5),
        ("−500", -500.0),
        ("1,234.56", 1234.56),
        ("1.234,56", 1234.56),
        (None, None),
        (float("nan"), None),
        (float("inf"), None),
        ("", None),
        ("   ", None),
        ("-", None),
        ("—", None),
        ("–", None),
        ("н/д", None),
        ("Н/Д", None),
        ("n/a", None),
        ("N/A", None),
        ("нет данных", None),
        ("Прим. 1", None),
        ("31.12.2025", None),
        (True, None),
    ],
)
def test_to_optional_float_distinguishes_zero_from_missing(raw, expected):
    assert to_optional_float(raw) == expected
    if expected is None:
        assert to_float(raw) == 0.0
    else:
        assert to_float(raw) == expected


def test_explicit_zero_vs_missing_row_vs_dash_in_workbook(tmp_path):
    rows = [
        ["Показатель", "2025"],
        ["Итого активов", 1_000],
        ["Оборотные активы", 400],
        ["Внеоборотные активы", 600],
        ["Запасы", "0,00"],              # explicit zero -> 0.0
        ["Денежные средства", "-"],       # dash -> None
        ["Дебиторская задолженность", "Н/Д"],  # N/A -> None
        ["Капитал", 600],
        ["Обязательства всего", 400],
        ["Краткосрочные обязательства", "(0)"],  # explicit zero -> 0.0
        # accountsReceivable is "Н/Д", cash is "-", no extra row for omitted items
    ]
    path = _write_workbook(tmp_path / "zero_vs_missing.xlsx", {"Баланс": rows})

    parsed = parse_workbook(str(path))
    bal = parsed["balance"]
    inc = parsed["income"]

    assert bal["inventory"] == 0.0
    assert bal["currentLiabilities"] == 0.0
    assert bal["cash"] is None
    assert bal["accountsReceivable"] is None
    # Income sheet was not present -> all income fields are None, never 0.0
    assert inc["revenue"] is None
    assert inc["netProfit"] is None
    assert inc["operatingProfit"] is None
    assert parsed["meta"]["isIncomplete"] is True
    assert set(parsed["meta"]["missingFields"]) == {"revenue", "netProfit", "operatingProfit"}


# ---------------------------------------------------------------------------
# Incomplete RSBU workbook
# ---------------------------------------------------------------------------
def test_incomplete_rsbu_workbook_reports_missing_fields_and_warnings(tmp_path):
    balance_rows = [
        ["Статья", "31.12.2025"],
        ["Внеоборотные активы", 700_000],
        ["Оборотные активы", 300_000],
        ["Итого актив", 1_000_000],
        ["Капитал", 600_000],
        ["Обязательства всего", 400_000],
        # currentLiabilities and inventory intentionally omitted
    ]
    income_rows = [
        ["Статья", "2025"],
        ["Прибыль от продаж", 150_000],
        ["Чистая прибыль", 90_000],
        # revenue intentionally omitted
    ]
    path = _write_workbook(
        tmp_path / "incomplete_rsbu.xlsx",
        {"Баланс": balance_rows, "ОПУ": income_rows},
    )

    parsed = parse_workbook(str(path))

    assert parsed["balance"]["currentLiabilities"] is None
    assert parsed["balance"]["inventory"] is None
    assert parsed["income"]["revenue"] is None
    assert parsed["income"]["grossProfit"] is None
    assert parsed["meta"]["isIncomplete"] is True
    assert set(parsed["meta"]["missingFields"]) == {"currentLiabilities", "revenue"}
    assert any("Запасы" in w for w in parsed["meta"]["warnings"])
    assert any("Анализ неполный" in w for w in parsed["meta"]["warnings"])


# ---------------------------------------------------------------------------
# IFRS workbooks (full and incomplete)
# ---------------------------------------------------------------------------
def test_parse_full_ifrs_workbook(tmp_path):
    sofp = [
        ["Statement of Financial Position, USD thousands", None, None],
        ["Line item", "2024", "2025"],
        ["Non-current assets", None, None],  # blank section header must not shadow total
        ["Property, plant and equipment", 500, 600],
        ["Total non-current assets", 500, 600],
        ["Current assets", None, None],  # blank section header
        ["Inventories", 80, 100],
        ["Trade and other receivables", 120, 150],
        ["Cash and cash equivalents", 100, 150],
        ["Total current assets", 300, 400],
        ["Total assets", 800, 1_000],
        ["Equity", None, None],  # blank section header
        ["Share capital", 100, 100],
        ["Total equity", 450, 550],
        ["Non-current liabilities", 200, 250],
        ["Total current liabilities", 150, 200],
        ["Total liabilities", 350, 450],
        ["Total equity and liabilities", 800, 1_000],
    ]
    pnl = [
        ["Statement of Profit or Loss", "2024", "2025"],
        ["Revenue", 1_800, 2_000],
        ["Cost of sales", 1_100, 1_200],
        ["Gross profit", 700, 800],
        ["Operating expenses", 400, 450],
        ["Operating profit", 300, 350],
        ["Finance costs", 40, 50],
        ["Profit for the year", 210, 240],
    ]
    cfs = [
        ["Statement of Cash Flows", "2024", "2025"],
        ["Net cash from operating activities", 250, 300],
        ["Net cash used in investing activities", -120, -180],
        ["Net cash from financing activities", -50, -70],
        ["Net increase in cash and cash equivalents", 80, 50],
    ]
    path = _write_workbook(
        tmp_path / "ifrs_full.xlsx",
        {
            "SOFP": sofp,
            "Profit or Loss": pnl,
            "Cash Flows": cfs,
        },
    )

    parsed = parse_workbook(str(path))
    bal, inc, cf = parsed["balance"], parsed["income"], parsed["cashflow"]

    assert bal == {
        "totalAssets": 1_000.0,
        "currentAssets": 400.0,
        "nonCurrentAssets": 600.0,
        "totalLiabilities": 450.0,
        "currentLiabilities": 200.0,
        "equity": 550.0,
        "inventory": 100.0,
        "accountsReceivable": 150.0,
        "cash": 150.0,
    }
    assert inc == {
        "revenue": 2_000.0,
        "costOfSales": 1_200.0,
        "grossProfit": 800.0,
        "operatingExpenses": 450.0,
        "operatingProfit": 350.0,
        "netProfit": 240.0,
        "interestExpense": 50.0,
    }
    assert cf == {
        "operatingCashFlow": 300.0,
        "investingCashFlow": -180.0,
        "financingCashFlow": -70.0,
        "netCashFlow": 50.0,
    }
    assert parsed["meta"]["period"] == "2025"
    assert parsed["meta"]["isIncomplete"] is False
    assert parsed["meta"]["missingFields"] == []
    assert parsed["meta"]["warnings"] == []


def test_parse_incomplete_ifrs_workbook(tmp_path):
    sofp = [
        ["Line item", "2025"],
        ["Total non-current assets", 600],
        ["Total current assets", 400],
        ["Total assets", 1_000],
        ["Total equity", 550],
        ["Total liabilities", 450],
        # Total current liabilities and Inventories missing
    ]
    pnl = [
        ["Line item", "2025"],
        ["Revenue", 2_000],
        ["Cost of sales", 2_200],  # negative gross profit should be derived accurately (-200)
        ["Operating expenses", 100],  # operating profit derived as -300
        # Profit for the year missing
    ]
    path = _write_workbook(
        tmp_path / "ifrs_incomplete.xlsx",
        {"Statement of Financial Position": sofp, "Comprehensive Income": pnl},
    )

    parsed = parse_workbook(str(path))

    assert parsed["balance"]["currentLiabilities"] is None
    assert parsed["balance"]["inventory"] is None
    assert parsed["income"]["grossProfit"] == -200.0
    assert parsed["income"]["operatingProfit"] == -300.0
    assert parsed["income"]["netProfit"] is None
    assert parsed["meta"]["isIncomplete"] is True
    assert set(parsed["meta"]["missingFields"]) == {"currentLiabilities", "netProfit"}


# ---------------------------------------------------------------------------
# Non-standard sheet names, shuffled order and varied period formats
# ---------------------------------------------------------------------------
def test_non_standard_sheet_names_in_shuffled_order_and_excel_dates(tmp_path):
    # Shuffled order: Cashflow -> Income -> Balance, with non-standard sheet names
    # and different period representations (dd.mm.yyyy, integer year, Excel datetime).
    cf_rows = [
        ["Показатель", 2024, 2025],
        ["Операционная деятельность", 100, 180],
        ["Инвестиционная деятельность", -40, -60],
        ["Финансовая деятельность", -10, -20],
        # netCashFlow omitted -> should be derived as 100.0
    ]
    inc_rows = [
        ["Показатель", "31.12.2024", "31.12.2025"],
        ["Выручка", 900, 1_200],
        ["Себестоимость", 600, 700],
        ["Операционные расходы", 150, 200],
        ["Прибыль от продаж", 150, 300],
        ["Чистая прибыль", 110, 220],
    ]
    bal_rows = [
        ["Показатель", dt.datetime(2024, 12, 31), dt.datetime(2025, 12, 31)],
        ["Внеоборотные активы", 500, 650],
        ["Оборотные активы", 300, 350],
        ["Запасы", 90, 100],
        ["Дебиторская задолженность", 150, 180],
        ["Денежные средства", 60, 70],
        ["Итого актив", 800, 1_000],
        ["Капитал", 450, 600],
        ["Краткосрочные обязательства", 200, 250],
        ["Обязательства всего", 350, 400],
    ]
    path = _write_workbook(
        tmp_path / "shuffled_nonstandard.xlsx",
        {
            "Data_CF": cf_rows,
            "Отчет_2": inc_rows,
            "Форма_1": bal_rows,
        },
    )

    parsed = parse_workbook(str(path))

    assert parsed["balance"]["totalAssets"] == 1_000.0
    assert parsed["balance"]["currentAssets"] == 350.0
    assert parsed["balance"]["currentLiabilities"] == 250.0
    assert parsed["balance"]["equity"] == 600.0
    assert parsed["income"]["revenue"] == 1_200.0
    assert parsed["income"]["grossProfit"] == 500.0
    assert parsed["income"]["netProfit"] == 220.0
    assert parsed["cashflow"]["operatingCashFlow"] == 180.0
    assert parsed["cashflow"]["netCashFlow"] == 100.0
    assert parsed["meta"]["period"] == "31.12.2025"
    assert parsed["meta"]["isIncomplete"] is False
    assert parsed["meta"]["missingFields"] == []


# ---------------------------------------------------------------------------
# Audit edge cases: parenthesised expenses, explicit dashes, unit header rows, loss wording
# ---------------------------------------------------------------------------
def test_parenthesised_expenses_are_subtracted_when_deriving_profits(tmp_path):
    bal = [
        ["Показатель", "2025"],
        ["Итого активов", 1_000],
        ["Оборотные активы", 400],
        ["Внеоборотные активы", 600],
        ["Запасы", 100],
        ["Капитал", 600],
        ["Обязательства всего", 400],
        ["Краткосрочные обязательства", 200],
    ]
    inc = [
        ["Показатель", "2025"],
        ["Выручка", 2_000],
        ["Себестоимость", "(1 200)"],
        ["Коммерческие и управленческие расходы", "(300)"],
        ["Чистая прибыль", 400],
    ]
    path = _write_workbook(tmp_path / "paren_expenses.xlsx", {"Баланс": bal, "ОПУ": inc})

    parsed = parse_workbook(str(path))

    assert parsed["income"]["costOfSales"] == -1_200.0
    assert parsed["income"]["operatingExpenses"] == -300.0
    assert parsed["income"]["grossProfit"] == 800.0
    assert parsed["income"]["operatingProfit"] == 500.0
    assert parsed["meta"]["isIncomplete"] is False


def test_explicit_dash_in_latest_period_does_not_borrow_prior_year(tmp_path):
    rows = [
        ["Показатель", "на 31.12.2025", "на 31.12.2024"],
        ["Запасы", "-", 500],
        ["Дебиторская задолженность", "—", 300],
        ["Денежные средства", "н/д", 250],
        ["Краткосрочные обязательства", "n/a", 400],
        ["Оборотные активы", None, 900],  # genuinely blank cell still falls back
    ]
    path = _write_workbook(tmp_path / "dash_no_fallback.xlsx", {"Баланс": rows})

    bal = parse_workbook(str(path))["balance"]

    assert bal["inventory"] is None
    assert bal["accountsReceivable"] is None
    assert bal["cash"] is None
    assert bal["currentLiabilities"] is None
    assert bal["currentAssets"] == 900.0


def test_detect_header_prefers_period_row_over_unit_row(tmp_path):
    df = pd.DataFrame(
        [
            ["Бухгалтерский баланс", "тыс. руб.", None],
            ["Наименование показателя", "на 31.12.2024", "на 31.12.2025"],
            ["Итого активов", 900, 1_100],
        ]
    )
    assert _detect_header(df) == HeaderInfo(
        row_index=1, value_col=2, period_label="на 31.12.2025", period_cols=(1, 2)
    )

    # Also verify full workbook parsing picks 2025 column, not the "тыс. руб." column.
    bal_rows = [
        ["Бухгалтерский баланс", "тыс. руб.", None],
        ["Наименование показателя", "на 31.12.2024", "на 31.12.2025"],
        ["Внеоборотные активы", 500, 600],
        ["Оборотные активы", 400, 500],
        ["Итого активов", 900, 1_100],
        ["Капитал", 500, 700],
        ["Обязательства всего", 400, 400],
        ["Краткосрочные обязательства", 200, 250],
    ]
    path = _write_workbook(tmp_path / "unit_row_above_dates.xlsx", {"Баланс": bal_rows})

    parsed = parse_workbook(str(path))
    assert parsed["meta"]["period"] == "на 31.12.2025"
    assert parsed["balance"]["totalAssets"] == 1_100.0
    assert parsed["balance"]["equity"] == 700.0


@pytest.mark.parametrize(
    "key, label",
    [
        ("netProfit", "Profit/(loss) for the year"),
        ("netProfit", "Profit / (loss) for the period"),
        ("netProfit", "Чистый убыток"),
        ("netProfit", "Чистая прибыль (убыток)"),
        ("operatingProfit", "Прибыль (убыток) от продаж"),
        ("operatingProfit", "Прибыль / убыток от продаж"),
        ("operatingProfit", "Убыток от продаж"),
        ("operatingProfit", "Operating profit/(loss)"),
    ],
)
def test_ifrs_and_rsbu_loss_wordings_match(key, label):
    assert INCOME_ITEMS[key].match_rank(label) is not None


def test_operating_expenses_field_label_matches_pdf_label():
    assert FIELD_LABELS["operatingExpenses"] == "Коммерческие и управленческие расходы"


# ---------------------------------------------------------------------------
# Engine selection
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "name, engine",
    [
        ("report.xls", "xlrd"),
        ("REPORT.XLS", "xlrd"),
        ("report.xlsx", "openpyxl"),
        ("report.xlsm", "openpyxl"),
    ],
)
def test_engine_for(name, engine):
    assert _engine_for(name) == engine
    assert _engine_for(Path("/uploads") / name) == engine
