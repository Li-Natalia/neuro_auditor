"""Unit tests for PDF report generation (Cyrillic-capable fonts, labels, formatting)."""
from datetime import datetime
from types import SimpleNamespace

import pytest
from reportlab.pdfbase import pdfmetrics

from app.schemas.analysis import analysis_to_out
from app.utils import pdf_fonts
from app.utils.pdf_fonts import register_cyrillic_fonts
from app.utils.report_generators import _fmt_amount, _fmt_ratio, generate_analysis_pdf


def _analysis(**overrides):
    base = dict(
        id=1,
        document_id=1,
        created_at=datetime.now(),
        summary="Выручка составила 320 000 000, чистая прибыль — 12 000 000.",
        balance_sheet={"totalAssets": 250_000_000, "currentAssets": 100_000_000},
        income_statement={"revenue": 320_000_000, "netProfit": 12_000_000},
        cash_flow_statement={"operatingCashFlow": 30_000_000},
        ratios={"currentRatio": 1.25, "roa": 4.8},
        meta={"period": "31.12.2025", "isIncomplete": False, "missingFields": [], "warnings": []},
        risks=[
            SimpleNamespace(
                id=10,
                level="medium",
                title="Сниженная ликвидность",
                description="Текущая ликвидность ниже 1.5.",
                recommendation=(
                    "Проконтролируйте структуру оборотных активов и краткосрочных обязательств."
                ),
                metric="currentRatio",
                value=1.25,
                threshold=1.5,
            )
        ],
    )
    base.update(overrides)
    return SimpleNamespace(**base)


def test_generate_analysis_pdf_embeds_cyrillic_font():
    pdf = generate_analysis_pdf(_analysis())

    assert pdf[:4] == b"%PDF"
    assert "DejaVuSans" in pdfmetrics.getRegisteredFontNames()
    # reportlab embeds the TrueType subset under its face name (/XXXXXX+DejaVuSans).
    assert b"DejaVuSans" in pdf


def test_generate_analysis_pdf_survives_empty_sections_and_markup_chars():
    a = _analysis(
        summary="",
        balance_sheet={},
        income_statement={"unknownKey": None},
        ratios={},
        meta={},
        risks=[SimpleNamespace(level="critical", title="Долг & капитал <3", recommendation="")],
    )

    pdf = generate_analysis_pdf(a)

    assert pdf[:4] == b"%PDF"


def test_generate_analysis_pdf_with_none_metrics_and_incomplete_meta():
    a = _analysis(
        summary=(
            "Отчётный период: 31.12.2025. Выручка составила н/д, чистая прибыль — 0. "
            "Анализ неполный: в отчёте не найдены обязательные показатели (Выручка, Краткосрочные обязательства)."
        ),
        balance_sheet={
            "totalAssets": 1_000_000,
            "currentAssets": 400_000,
            "currentLiabilities": None,
            "inventory": None,
            "totalLiabilities": 0.0,
        },
        income_statement={"revenue": None, "netProfit": 0.0},
        ratios={"currentRatio": None, "quickRatio": None, "roa": 0.0, "roe": None},
        meta={
            "period": "31.12.2025",
            "isIncomplete": True,
            "missingFields": ["revenue", "currentLiabilities"],
            "warnings": [
                "Строка «Запасы» не найдена — коэффициент быстрой ликвидности не рассчитан.",
                "Анализ неполный: не найдены обязательные строки отчётности — Выручка, Краткосрочные обязательства.",
            ],
        },
        risks=[
            SimpleNamespace(
                id=11,
                level="medium",
                title="Неполный анализ: отсутствуют обязательные показатели",
                description="В отчёте не найдены обязательные строки: Выручка, Краткосрочные обязательства.",
                recommendation="Загрузите полный комплект отчётности.",
                metric="missingFields",
                value=2.0,
                threshold=0.0,
            )
        ],
    )

    pdf = generate_analysis_pdf(a)

    assert pdf[:4] == b"%PDF"
    assert "DejaVuSans" in pdfmetrics.getRegisteredFontNames()
    assert b"DejaVuSans" in pdf

    # Also verify schema conversion preserves None values and meta without turning them into 0.
    out = analysis_to_out(a)
    assert out.balanceSheet.currentLiabilities is None
    assert out.balanceSheet.totalLiabilities == 0.0
    assert out.incomeStatement.revenue is None
    assert out.incomeStatement.netProfit == 0.0
    assert out.ratios.currentRatio is None
    assert out.ratios.roa == 0.0
    assert out.meta.isIncomplete is True
    assert out.meta.missingFields == ["revenue", "currentLiabilities"]
    assert len(out.meta.warnings) == 2


def test_register_cyrillic_fonts_falls_back_to_helvetica(monkeypatch):
    monkeypatch.setattr(pdf_fonts, "_FONT_DIRS", [])
    register_cyrillic_fonts.cache_clear()
    try:
        assert register_cyrillic_fonts() == ("Helvetica", "Helvetica-Bold")
    finally:
        # Don't leak the cached fallback into other tests.
        register_cyrillic_fonts.cache_clear()


@pytest.mark.parametrize(
    "value, expected",
    [
        (320_000_000, "320 000 000"),
        (1234.56, "1 235"),
        (-1500, "-1 500"),
        (0, "0"),
        (None, "—"),
        ("n/a", "n/a"),
    ],
)
def test_fmt_amount(value, expected):
    assert _fmt_amount(value) == expected


@pytest.mark.parametrize(
    "value, expected",
    [(1.256, "1.26"), (4.8, "4.80"), (2, "2.00"), (0.0, "0.00"), (None, "—")],
)
def test_fmt_ratio(value, expected):
    assert _fmt_ratio(value) == expected
