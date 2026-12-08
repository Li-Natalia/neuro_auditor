"""Unit tests for the risk analyzer."""
from app.processors.risk_analyzer import QUICK_RATIO_MIN, detect_risks
from app.services import risk_detection


def test_critical_liquidity_detected():
    balance = {"currentAssets": 50, "currentLiabilities": 100, "equity": 100, "totalLiabilities": 100, "totalAssets": 200, "accountsReceivable": 10}
    income = {"revenue": 500, "netProfit": 50, "operatingProfit": 80}
    ratios = {"currentRatio": 0.5, "quickRatio": 0.4, "debtToEquity": 1.0, "roa": 25, "roe": 50, "ros": 16}
    risks = detect_risks(balance, income, ratios)
    titles = [r["title"] for r in risks]
    assert any("ликвидн" in t.lower() for t in titles)
    assert any(r["level"] == "critical" for r in risks)


def test_no_risks_when_healthy():
    balance = {"currentAssets": 300, "currentLiabilities": 150, "equity": 500, "totalLiabilities": 100, "totalAssets": 600, "accountsReceivable": 50}
    income = {"revenue": 1000, "netProfit": 150, "operatingProfit": 200}
    ratios = {"currentRatio": 2.0, "quickRatio": 1.5, "debtToEquity": 0.2, "roa": 25, "roe": 30, "ros": 20}
    risks = detect_risks(balance, income, ratios)
    # The healthy case yields a single low "no risks" entry noting illustrative thresholds
    assert len(risks) == 1
    assert risks[0]["level"] == "low"
    assert risks[0]["title"] == "Существенных рисков не выявлено"
    assert "демонстрационн" in risks[0]["description"].lower()


def test_loss_detected():
    balance = {"currentAssets": 300, "currentLiabilities": 150, "equity": 500, "totalLiabilities": 100, "totalAssets": 600, "accountsReceivable": 50}
    income = {"revenue": 1000, "netProfit": -50, "operatingProfit": -20}
    ratios = {"currentRatio": 2.0, "quickRatio": 1.5, "debtToEquity": 0.2, "roa": -5, "roe": -6, "ros": -2}
    risks = detect_risks(balance, income, ratios)
    assert any("Убыток" in r["title"] for r in risks)


def test_quick_ratio_threshold_boundary_below_one():
    balance = {"currentAssets": 250, "currentLiabilities": 150, "equity": 500, "totalLiabilities": 100, "totalAssets": 600, "accountsReceivable": 50}
    income = {"revenue": 1000, "netProfit": 150, "operatingProfit": 200}
    ratios = {"currentRatio": 1.67, "quickRatio": 0.95, "debtToEquity": 0.2, "roa": 25, "roe": 30, "ros": 20}

    risks = detect_risks(balance, income, ratios)
    quick_risks = [r for r in risks if r["metric"] == "quickRatio"]

    assert QUICK_RATIO_MIN == 1.0
    assert len(quick_risks) == 1
    assert quick_risks[0]["title"] == "Низкая быстрая ликвидность"
    assert quick_risks[0]["level"] == "medium"
    assert quick_risks[0]["threshold"] == 1.0
    assert quick_risks[0]["value"] == 0.95


def test_quick_ratio_threshold_boundary_at_one_has_no_risk():
    balance = {"currentAssets": 250, "currentLiabilities": 150, "equity": 500, "totalLiabilities": 100, "totalAssets": 600, "accountsReceivable": 50}
    income = {"revenue": 1000, "netProfit": 150, "operatingProfit": 200}
    ratios = {"currentRatio": 1.67, "quickRatio": 1.0, "debtToEquity": 0.2, "roa": 25, "roe": 30, "ros": 20}

    risks = detect_risks(balance, income, ratios)

    assert not any(r["metric"] == "quickRatio" for r in risks)
    assert risks[0]["title"] == "Существенных рисков не выявлено"


def test_incomplete_analysis_warns_and_never_reports_no_risks():
    balance = {"totalAssets": 1000, "currentAssets": 400, "currentLiabilities": None, "totalLiabilities": None, "equity": 600}
    income = {"revenue": None, "netProfit": None, "operatingProfit": None}
    ratios = {"currentRatio": None, "quickRatio": None, "debtToEquity": None, "roa": None, "roe": None, "ros": None}

    risks = risk_detection.detect(
        balance,
        income,
        ratios,
        missing_fields=["currentLiabilities", "totalLiabilities", "revenue", "netProfit", "operatingProfit"],
        is_incomplete=True,
    )

    assert not any(r["title"] == "Существенных рисков не выявлено" for r in risks)
    incomplete_risks = [r for r in risks if r["metric"] == "missingFields"]
    assert len(incomplete_risks) == 1
    assert incomplete_risks[0]["level"] == "medium"
    assert incomplete_risks[0]["title"] == "Неполный анализ: отсутствуют обязательные показатели"
    assert incomplete_risks[0]["value"] == 5.0
    assert incomplete_risks[0]["threshold"] == 0.0
    assert "Выручка" in incomplete_risks[0]["description"]


def test_missing_key_ratios_without_flag_still_blocks_no_risks():
    risks = detect_risks({}, {}, {"currentRatio": None, "quickRatio": None, "debtToEquity": None})

    assert not any(r["title"] == "Существенных рисков не выявлено" for r in risks)
    assert any(r["metric"] == "missingFields" for r in risks)


def test_missing_quick_ratio_does_not_trigger_false_quick_liquidity_risk():
    balance = {"currentAssets": 300, "currentLiabilities": 150, "equity": 500, "totalLiabilities": 100, "totalAssets": 600, "inventory": None}
    income = {"revenue": 1000, "netProfit": 150, "operatingProfit": 200}
    ratios = {"currentRatio": 2.0, "quickRatio": None, "debtToEquity": 0.2, "roa": 25, "roe": 30, "ros": 20}

    risks = detect_risks(balance, income, ratios)

    assert not any(r["metric"] == "quickRatio" for r in risks)


def test_explicit_zero_current_ratio_still_triggers_critical_liquidity():
    balance = {"currentAssets": 0.0, "currentLiabilities": 100.0, "equity": 500.0, "totalLiabilities": 100.0}
    income = {"revenue": 1000.0, "netProfit": 50.0}
    ratios = {"currentRatio": 0.0, "quickRatio": None, "debtToEquity": 0.2, "roa": 5.0}

    risks = detect_risks(balance, income, ratios)

    assert any(r["metric"] == "currentRatio" and r["level"] == "critical" for r in risks)


def test_zero_equity_triggers_critical_risk():
    balance = {
        "totalAssets": 500.0,
        "currentAssets": 200.0,
        "currentLiabilities": 100.0,
        "totalLiabilities": 500.0,
        "equity": 0.0,
    }
    income = {"revenue": 1_000.0, "netProfit": 50.0, "operatingProfit": 80.0}
    ratios = {"currentRatio": 2.0, "quickRatio": 1.5, "debtToEquity": None, "roa": 10.0, "roe": None}

    risks = detect_risks(balance, income, ratios)
    equity_risks = [r for r in risks if r["metric"] == "equity"]

    assert len(equity_risks) == 1
    assert equity_risks[0]["level"] == "critical"
    assert equity_risks[0]["title"] == "Нулевой собственный капитал"
    assert equity_risks[0]["value"] == 0.0
    assert equity_risks[0]["threshold"] == 0


def test_zero_current_liabilities_in_complete_report_is_not_flagged_incomplete():
    balance = {
        "totalAssets": 1_000.0,
        "currentAssets": 600.0,
        "inventory": 100.0,
        "currentLiabilities": 0.0,
        "totalLiabilities": 0.0,
        "equity": 1_000.0,
        "accountsReceivable": 50.0,
    }
    income = {"revenue": 2_000.0, "netProfit": 200.0, "operatingProfit": 300.0}
    ratios = {
        "currentRatio": None,
        "quickRatio": None,
        "debtToEquity": 0.0,
        "roa": 20.0,
        "roe": 20.0,
        "ros": 15.0,
    }

    risks = detect_risks(balance, income, ratios, missing_fields=[], is_incomplete=False)

    assert not any(r["metric"] == "missingFields" for r in risks)
    assert len(risks) == 1
    assert risks[0]["title"] == "Существенных рисков не выявлено"


def test_critical_debt_burden_description_matches_critical_threshold():
    balance = {
        "totalAssets": 500.0,
        "currentAssets": 200.0,
        "currentLiabilities": 100.0,
        "totalLiabilities": 420.0,
        "equity": 100.0,
    }
    income = {"revenue": 1_000.0, "netProfit": 50.0, "operatingProfit": 80.0}
    ratios = {"currentRatio": 2.0, "quickRatio": 1.5, "debtToEquity": 4.2, "roa": 10.0, "roe": 50.0}

    risks = detect_risks(balance, income, ratios)
    debt_risks = [r for r in risks if r["metric"] == "debtToEquity"]

    assert len(debt_risks) == 1
    assert debt_risks[0]["level"] == "critical"
    assert debt_risks[0]["threshold"] == 3.0
    assert "3.0" in debt_risks[0]["description"]
    assert "1.0" not in debt_risks[0]["description"]
