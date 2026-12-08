"""Unit tests for the financial analyzer (ratios + summary)."""
from app.processors.financial_analyzer import build_summary, compute_ratios, safe_div, safe_pos_div


def test_safe_div_handles_none_and_zero():
    assert safe_div(None, 10) is None
    assert safe_div(10, None) is None
    assert safe_div(10, 0) is None
    assert safe_div(0, 10) == 0.0
    assert safe_div(15, 5) == 3.0


def test_safe_pos_div_rejects_non_positive_denominators():
    assert safe_pos_div(None, 10) is None
    assert safe_pos_div(10, None) is None
    assert safe_pos_div(10, 0) is None
    assert safe_pos_div(-200, -100) is None
    assert safe_pos_div(0, 10) == 0.0
    assert safe_pos_div(-50, 100) == -0.5


def test_compute_ratios_zero_division_safe():
    balance = {"currentAssets": 0, "currentLiabilities": 0, "totalAssets": 0, "equity": 0, "totalLiabilities": 0}
    income = {"revenue": 0, "netProfit": 0, "operatingProfit": 0}
    ratios = compute_ratios(balance, income)
    assert ratios["currentRatio"] is None
    assert ratios["quickRatio"] is None
    assert ratios["roa"] is None
    assert ratios["roe"] is None
    assert ratios["ros"] is None
    assert ratios["debtToEquity"] is None
    assert ratios["assetTurnover"] is None


def test_compute_ratios_normal():
    balance = {
        "currentAssets": 300,
        "inventory": 100,
        "currentLiabilities": 200,
        "totalAssets": 1000,
        "equity": 400,
        "totalLiabilities": 600,
    }
    income = {"revenue": 2000, "netProfit": 200, "operatingProfit": 300}
    ratios = compute_ratios(balance, income)
    assert ratios["currentRatio"] == 1.5
    assert ratios["quickRatio"] == 1.0
    assert ratios["roa"] == 20.0
    assert ratios["roe"] == 50.0
    assert ratios["ros"] == 15.0
    assert ratios["debtToEquity"] == 1.5
    assert ratios["assetTurnover"] == 2.0


def test_compute_ratios_distinguishes_explicit_zero_from_none():
    balance = {
        "currentAssets": 0.0,
        "inventory": 0.0,
        "currentLiabilities": 200.0,
        "totalAssets": 1000.0,
        "equity": 500.0,
        "totalLiabilities": 0.0,
    }
    income = {"revenue": 1000.0, "netProfit": 0.0, "operatingProfit": 0.0}
    ratios = compute_ratios(balance, income)

    assert ratios["currentRatio"] == 0.0
    assert ratios["quickRatio"] == 0.0
    assert ratios["roa"] == 0.0
    assert ratios["roe"] == 0.0
    assert ratios["ros"] == 0.0
    assert ratios["debtToEquity"] == 0.0

    # When numerator is None (missing), the ratio must be None, not 0.0.
    missing_income = {"revenue": None, "netProfit": None, "operatingProfit": None}
    missing_balance = {**balance, "totalLiabilities": None}
    missing_ratios = compute_ratios(missing_balance, missing_income)
    assert missing_ratios["roa"] is None
    assert missing_ratios["roe"] is None
    assert missing_ratios["ros"] is None
    assert missing_ratios["debtToEquity"] is None
    assert missing_ratios["assetTurnover"] is None


def test_compute_ratios_missing_inventory_leaves_quick_ratio_none():
    balance = {
        "currentAssets": 300.0,
        "inventory": None,
        "currentLiabilities": 200.0,
        "totalAssets": 1000.0,
        "equity": 500.0,
        "totalLiabilities": 500.0,
    }
    income = {"revenue": 1000.0, "netProfit": 100.0, "operatingProfit": 150.0}
    ratios = compute_ratios(balance, income)

    assert ratios["currentRatio"] == 1.5
    assert ratios["quickRatio"] is None


def test_compute_ratios_negative_equity_and_loss_returns_none_for_roe_and_debt_to_equity():
    balance = {
        "currentAssets": 200.0,
        "inventory": 50.0,
        "currentLiabilities": 300.0,
        "totalAssets": 500.0,
        "equity": -100.0,
        "totalLiabilities": 600.0,
    }
    income = {"revenue": 1_000.0, "netProfit": -200.0, "operatingProfit": -150.0}
    ratios = compute_ratios(balance, income)

    # Must NOT produce a misleading ROE = +200% or debtToEquity = -6.0.
    assert ratios["roe"] is None
    assert ratios["debtToEquity"] is None
    # Ratios with positive denominators still compute accurately.
    assert ratios["roa"] == -40.0
    assert ratios["ros"] == -15.0
    assert ratios["currentRatio"] == 0.667
    assert ratios["quickRatio"] == 0.5


def test_compute_ratios_rejects_negative_denominators_across_metrics():
    balance = {
        "currentAssets": 100.0,
        "inventory": 20.0,
        "currentLiabilities": -50.0,
        "totalAssets": -100.0,
        "equity": 0.0,
        "totalLiabilities": 100.0,
    }
    income = {"revenue": -500.0, "netProfit": -10.0, "operatingProfit": -5.0}
    ratios = compute_ratios(balance, income)

    assert all(val is None for val in ratios.values())


def test_build_summary_contains_key_figures():
    balance = {"currentAssets": 0, "currentLiabilities": 0, "totalAssets": 0, "equity": 0, "totalLiabilities": 0}
    income = {"revenue": 1000, "netProfit": 100, "operatingProfit": 150}
    ratios = {"currentRatio": 1.5, "quickRatio": 1.0, "roa": 10, "roe": 20, "ros": 15}
    summary = build_summary(balance, income, ratios)
    assert "1,000" in summary
    assert "ROA" in summary


def test_build_summary_prefixes_reporting_period():
    balance = {"currentAssets": 0, "currentLiabilities": 0, "totalAssets": 0, "equity": 0, "totalLiabilities": 0}
    income = {"revenue": 1000, "netProfit": 100, "operatingProfit": 150}
    ratios = {"currentRatio": 1.5, "quickRatio": 1.0, "roa": 10, "roe": 20, "ros": 15}
    summary = build_summary(balance, income, ratios, period="2025")
    assert summary.startswith("Отчётный период: 2025")
    assert "1,000" in summary
    # Without a period the summary is unchanged.
    assert not build_summary(balance, income, ratios).startswith("Отчётный период")


def test_build_summary_renders_none_as_nd_and_notes_incompleteness():
    summary = build_summary(
        balance={"totalAssets": None},
        income={"revenue": None, "netProfit": 0.0},
        ratios={"currentRatio": None, "quickRatio": None, "roa": None, "roe": None, "ros": None},
        period="31.12.2025",
        meta={"isIncomplete": True, "missingFields": ["revenue", "currentLiabilities"]},
    )

    assert "Выручка составила н/д" in summary
    assert "чистая прибыль — 0" in summary
    assert "Текущая ликвидность — н/д, быстрая — н/д" in summary
    assert "ROA н/д, ROE н/д, ROS н/д" in summary
    assert "Анализ неполный" in summary
    assert "Выручка" in summary
    assert "Краткосрочные обязательства" in summary
