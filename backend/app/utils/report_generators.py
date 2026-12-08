"""PDF report generation using reportlab."""
from __future__ import annotations

from io import BytesIO
from typing import Any, Callable
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import (
    SimpleDocTemplate,
    Paragraph,
    Spacer,
    Table,
    TableStyle,
)

from app.processors.excel_parser import FIELD_LABELS
from app.utils.pdf_fonts import register_cyrillic_fonts

RISK_COLORS = {
    "critical": colors.HexColor("#EF4444"),
    "medium": colors.HexColor("#F59E0B"),
    "low": colors.HexColor("#10B981"),
}

# Russian labels for the camelCase keys produced by the analyzers.
# Unknown keys are shown as-is.
BALANCE_LABELS = {
    "totalAssets": "Итого активов",
    "currentAssets": "Оборотные активы",
    "nonCurrentAssets": "Внеоборотные активы",
    "totalLiabilities": "Обязательства всего",
    "currentLiabilities": "Краткосрочные обязательства",
    "equity": "Собственный капитал",
    "inventory": "Запасы",
    "accountsReceivable": "Дебиторская задолженность",
    "cash": "Денежные средства",
}
INCOME_LABELS = {
    "revenue": "Выручка",
    "costOfSales": "Себестоимость",
    "grossProfit": "Валовая прибыль",
    "operatingExpenses": "Коммерческие и управленческие расходы",
    "operatingProfit": "Прибыль от продаж",
    "netProfit": "Чистая прибыль",
    "interestExpense": "Проценты к уплате",
}
RATIO_LABELS = {
    "currentRatio": "Текущая ликвидность",
    "quickRatio": "Быстрая ликвидность",
    "roa": "ROA, %",
    "roe": "ROE, %",
    "ros": "ROS, %",
    "debtToEquity": "Долг / капитал",
    "assetTurnover": "Оборачиваемость активов",
}
RISK_LEVEL_LABELS = {
    "critical": "Критический",
    "medium": "Средний",
    "low": "Низкий",
}

DEMO_THRESHOLDS_NOTE = (
    "Примечание: пороговые значения в данном примере финансового анализа носят "
    "демонстрационный характер и не универсальны для всех отраслей."
)


def _attr(obj: Any, name: str, default: Any = None) -> Any:
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)


def _fmt_amount(value: Any) -> str:
    """Money amounts: no decimals, space as thousands separator (1 234 567)."""
    if value is None or isinstance(value, bool):
        return "—"
    if isinstance(value, (int, float)):
        return f"{value:,.0f}".replace(",", " ")
    return str(value)


def _fmt_ratio(value: Any) -> str:
    """Ratios: two decimals (roa/roe/ros are already percentages)."""
    if value is None or isinstance(value, bool):
        return "—"
    if isinstance(value, (int, float)):
        return f"{value:.2f}"
    return str(value)


def generate_analysis_pdf(analysis: Any) -> bytes:
    """Generate a PDF report for an Analysis object/dict."""
    regular, bold = register_cyrillic_fonts()

    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=15 * mm,
        rightMargin=15 * mm,
        topMargin=15 * mm,
        bottomMargin=15 * mm,
    )
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "Title2", parent=styles["Title"], fontName=bold, textColor=colors.HexColor("#2563EB")
    )
    normal = ParagraphStyle("Body", parent=styles["Normal"], fontName=regular)
    cell = ParagraphStyle("Cell", parent=normal, fontSize=8, leading=10)
    warn_heading = ParagraphStyle(
        "WarnHeading", parent=normal, fontName=bold, fontSize=9, textColor=colors.HexColor("#92400E")
    )
    warn_body = ParagraphStyle(
        "WarnBody", parent=normal, fontSize=8.5, leading=11, textColor=colors.HexColor("#78350F")
    )
    note_style = ParagraphStyle(
        "Note", parent=normal, fontSize=8, leading=11, textColor=colors.HexColor("#4B5563")
    )

    elements: list = []
    elements.append(Paragraph("Отчёт по финансовому анализу", title_style))
    elements.append(Spacer(1, 6 * mm))

    meta = _attr(analysis, "meta") or {}
    period = meta.get("period") if isinstance(meta, dict) else None
    header_line = f"<b>Документ:</b> #{escape(str(_attr(analysis, 'document_id', '-')))}"
    if period:
        header_line += f"&nbsp;&nbsp;|&nbsp;&nbsp;<b>Отчётный период:</b> {escape(str(period))}"
    elements.append(Paragraph(header_line, normal))
    elements.append(Spacer(1, 4 * mm))

    is_incomplete = bool(meta.get("isIncomplete")) if isinstance(meta, dict) else False
    missing_fields = list(meta.get("missingFields") or []) if isinstance(meta, dict) else []
    warnings = [str(w) for w in (meta.get("warnings") or [])] if isinstance(meta, dict) else []

    if is_incomplete or missing_fields or warnings:
        warn_paragraphs: list[Any] = [Paragraph("Предупреждения / неполнота данных", warn_heading)]
        if is_incomplete and missing_fields:
            missing_labels = ", ".join(FIELD_LABELS.get(k, k) for k in missing_fields)
            warn_paragraphs.append(
                Paragraph(
                    f"Отсутствуют обязательные показатели: {escape(missing_labels)}.",
                    warn_body,
                )
            )
        for warning in warnings:
            warn_paragraphs.append(Paragraph(f"• {escape(warning)}", warn_body))
        warn_box = Table([[warn_paragraphs]], colWidths=[170 * mm])
        warn_box.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#FEF3C7")),
                    ("LINEBEFORE", (0, 0), (0, -1), 3, colors.HexColor("#F59E0B")),
                    ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#F59E0B")),
                    ("LEFTPADDING", (0, 0), (-1, -1), 8),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                    ("TOPPADDING", (0, 0), (-1, -1), 6),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                ]
            )
        )
        elements.append(warn_box)
        elements.append(Spacer(1, 4 * mm))

    balance = _attr(analysis, "balance_sheet") or {}
    income = _attr(analysis, "income_statement") or {}
    ratios = _attr(analysis, "ratios") or {}
    summary = _attr(analysis, "summary", "") or ""

    elements.append(Paragraph("<b>Сводка</b>", normal))
    elements.append(Paragraph(escape(summary) or "—", normal))
    elements.append(Spacer(1, 4 * mm))

    def _table(
        title: str, data: dict[str, Any], labels: dict[str, str], fmt: Callable[[Any], str]
    ) -> None:
        elements.append(Paragraph(f"<b>{title}</b>", normal))
        rows = [["Показатель", "Значение"]]
        for key, value in data.items():
            rows.append([labels.get(key, key), fmt(value)])
        t = Table(rows, colWidths=[90 * mm, 60 * mm])
        t.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#2563EB")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("FONTNAME", (0, 0), (-1, 0), bold),
                    ("FONTNAME", (0, 1), (-1, -1), regular),
                    ("FONTSIZE", (0, 0), (-1, -1), 9),
                    ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.whitesmoke, colors.white]),
                    ("GRID", (0, 0), (-1, -1), 0.25, colors.grey),
                ]
            )
        )
        elements.append(t)
        elements.append(Spacer(1, 4 * mm))

    _table("Баланс", balance, BALANCE_LABELS, _fmt_amount)
    _table("ОПУ", income, INCOME_LABELS, _fmt_amount)
    _table("Коэффициенты", ratios, RATIO_LABELS, _fmt_ratio)

    risks = _attr(analysis, "risks", []) or []
    if risks:
        elements.append(Paragraph("<b>Риски</b>", normal))
        rows: list[list[Any]] = [["Уровень", "Название", "Рекомендация"]]
        style = [
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#7C3AED")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), bold),
            ("FONTNAME", (0, 1), (-1, -1), regular),
            ("FONTSIZE", (0, 0), (-1, -1), 8),
            ("GRID", (0, 0), (-1, -1), 0.25, colors.grey),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ]
        for row_idx, r in enumerate(risks, start=1):
            level = _attr(r, "level", "low")
            level = level.value if hasattr(level, "value") else str(level)
            rows.append(
                [
                    RISK_LEVEL_LABELS.get(level, level),
                    # Paragraphs wrap long text inside the cell (plain strings don't).
                    Paragraph(escape(str(_attr(r, "title", "") or "")), cell),
                    Paragraph(escape(str(_attr(r, "recommendation", "") or "")), cell),
                ]
            )
            if level in RISK_COLORS:
                style.append(("BACKGROUND", (0, row_idx), (0, row_idx), RISK_COLORS[level]))
                style.append(("TEXTCOLOR", (0, row_idx), (0, row_idx), colors.white))
        t = Table(rows, colWidths=[25 * mm, 45 * mm, 100 * mm])
        t.setStyle(TableStyle(style))
        elements.append(t)

    elements.append(Spacer(1, 4 * mm))
    elements.append(Paragraph(DEMO_THRESHOLDS_NOTE, note_style))

    doc.build(elements)
    return buffer.getvalue()
