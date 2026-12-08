"""Risk detection rules over parsed financial data and ratios."""
from __future__ import annotations

from typing import Any

from app.processors.excel_parser import FIELD_LABELS

# Демонстрационные ориентировочные пороги (не универсальны для всех отраслей).
CURRENT_RATIO_CRITICAL = 1.0
CURRENT_RATIO_MIN = 1.5
QUICK_RATIO_MIN = 1.0
DEBT_TO_EQUITY_CRITICAL = 3.0
DEBT_TO_EQUITY_MAX = 1.0
RECEIVABLE_TO_REVENUE_MAX = 0.4


def _opt_float(mapping: dict[str, Any], key: str) -> float | None:
    value = mapping.get(key)
    if value is None or isinstance(value, bool):
        return None
    return float(value)


def _risk(
    level: str,
    title: str,
    description: str,
    recommendation: str,
    metric: str | None = None,
    value: float | None = None,
    threshold: float | None = None,
) -> dict:
    return {
        "level": level,
        "title": title,
        "description": description,
        "recommendation": recommendation,
        "metric": metric,
        "value": value,
        "threshold": threshold,
    }


def detect_risks(
    balance: dict[str, Any],
    income: dict[str, Any],
    ratios: dict[str, float | None],
    *,
    missing_fields: list[str] | None = None,
    is_incomplete: bool = False,
) -> list[dict]:
    """Evaluate heuristic risk rules while respecting missing (``None``) metrics."""
    risks: list[dict] = []

    missing_list = list(missing_fields or [])
    incomplete = bool(is_incomplete) or bool(missing_list)
    if incomplete:
        if missing_list:
            missing_names = ", ".join(FIELD_LABELS.get(k, k) for k in missing_list)
            description = (
                f"В отчёте не найдены обязательные строки: {missing_names}. "
                "Часть коэффициентов не рассчитана; оценка рисков неполная."
            )
        else:
            description = (
                "В отчёте не найдены обязательные строки. "
                "Часть коэффициентов не рассчитана; оценка рисков неполная."
            )
        risks.append(
            _risk(
                "medium",
                "Неполный анализ: отсутствуют обязательные показатели",
                description,
                "Проверьте структуру и названия строк исходного отчёта и загрузите полный комплект отчётности.",
                "missingFields",
                float(len(missing_list)),
                0.0,
            )
        )

    current_ratio = _opt_float(ratios, "currentRatio")
    quick_ratio = _opt_float(ratios, "quickRatio")
    debt_to_equity = _opt_float(ratios, "debtToEquity")
    roa = _opt_float(ratios, "roa")
    net_profit = _opt_float(income, "netProfit")
    current_assets = _opt_float(balance, "currentAssets")
    current_liab = _opt_float(balance, "currentLiabilities")
    equity = _opt_float(balance, "equity")
    receivable = _opt_float(balance, "accountsReceivable")
    revenue = _opt_float(income, "revenue")

    # Liquidity — meaningful only when there ARE current liabilities to cover.
    # A ratio of 0.0 is genuine zero current assets and must NOT be skipped.
    if current_liab is not None and current_liab > 0:
        if current_ratio is not None:
            if current_ratio < CURRENT_RATIO_CRITICAL:
                risks.append(
                    _risk(
                        "critical",
                        "Критическая ликвидность",
                        (
                            f"Текущая ликвидность {current_ratio:.2f} ниже {CURRENT_RATIO_CRITICAL:.1f} — "
                            "оборотные активы не покрывают краткосрочные обязательства."
                        ),
                        "Срочно увеличьте оборотный капитал: ускорьте дебиторку, оптимизируйте запасы, реструктурируйте краткосрочный долг.",
                        "currentRatio",
                        current_ratio,
                        CURRENT_RATIO_CRITICAL,
                    )
                )
            elif current_ratio < CURRENT_RATIO_MIN:
                risks.append(
                    _risk(
                        "medium",
                        "Сниженная ликвидность",
                        f"Текущая ликвидность {current_ratio:.2f} ниже рекомендуемой нормы {CURRENT_RATIO_MIN:.1f}.",
                        "Проконтролируйте структуру оборотных активов и краткосрочных обязательств.",
                        "currentRatio",
                        current_ratio,
                        CURRENT_RATIO_MIN,
                    )
                )

        if quick_ratio is not None and quick_ratio < QUICK_RATIO_MIN:
            risks.append(
                _risk(
                    "medium",
                    "Низкая быстрая ликвидность",
                    (
                        f"Быстрая ликвидность {quick_ratio:.2f} ниже {QUICK_RATIO_MIN:.1f} — "
                        "зависимость от запасов для покрытия обязательств."
                    ),
                    "Сократите долю низколиквидных запасов в оборотных активах.",
                    "quickRatio",
                    quick_ratio,
                    QUICK_RATIO_MIN,
                )
            )

    # Debt burden
    if debt_to_equity is not None:
        if debt_to_equity > DEBT_TO_EQUITY_CRITICAL:
            risks.append(
                _risk(
                    "critical",
                    "Высокая долговая нагрузка",
                    (
                        f"Долг/капитал = {debt_to_equity:.2f}, что превышает критический порог "
                        f"{DEBT_TO_EQUITY_CRITICAL:.1f} — риск неплатёжеспособности."
                    ),
                    "Разработайте план снижения долговой нагрузки, пересмотрите структуру финансирования.",
                    "debtToEquity",
                    debt_to_equity,
                    DEBT_TO_EQUITY_CRITICAL,
                )
            )
        elif debt_to_equity > DEBT_TO_EQUITY_MAX:
            risks.append(
                _risk(
                    "medium",
                    "Повышенная долговая нагрузка",
                    f"Долг/капитал = {debt_to_equity:.2f} превышает норматив {DEBT_TO_EQUITY_MAX:.1f}.",
                    "Контролируйте привлечение новых займов и график погашения.",
                    "debtToEquity",
                    debt_to_equity,
                    DEBT_TO_EQUITY_MAX,
                )
            )

    # Profitability
    if net_profit is not None and net_profit < 0:
        risks.append(
            _risk(
                "critical",
                "Убыток",
                f"Чистый убыток составил {net_profit:,.0f}.",
                "Проведите анализ причин убыточности, пересмотрите структуру затрат и ценообразование.",
                "netProfit",
                net_profit,
                0,
            )
        )

    if roa is not None and roa < 0:
        risks.append(
            _risk(
                "medium",
                "Отрицательная рентабельность активов",
                f"ROA = {roa:.1f}% — активы генерируют убыток.",
                "Оптимизируйте использование активов и операционные расходы.",
                "roa",
                roa,
                0,
            )
        )

    if equity is not None:
        if equity < 0:
            risks.append(
                _risk(
                    "critical",
                    "Отрицательный собственный капитал",
                    "Собственный капитал отрицателен — признаки банкротства.",
                    "Необходима срочная финансовая реструктуризация и докапитализация.",
                    "equity",
                    equity,
                    0,
                )
            )
        elif equity == 0:
            risks.append(
                _risk(
                    "critical",
                    "Нулевой собственный капитал",
                    "Собственный капитал равен нулю — деятельность полностью финансируется за счёт обязательств.",
                    "Необходима докапитализация и укрепление финансовой устойчивости.",
                    "equity",
                    0.0,
                    0,
                )
            )

    # Accounts receivable share of revenue
    if (
        receivable is not None
        and revenue is not None
        and revenue > 0
        and receivable / revenue > RECEIVABLE_TO_REVENUE_MAX
    ):
        risks.append(
            _risk(
                "low",
                "Высокая доля дебиторской задолженности",
                f"Дебиторка составляет {receivable / revenue * 100:.1f}% от выручки.",
                "Усильте контроль кредитной политики и работу по взысканию.",
                "receivableToRevenue",
                round(receivable / revenue, 2),
                RECEIVABLE_TO_REVENUE_MAX,
            )
        )

    if not risks:
        # Distinguish genuine missing report fields from an uncomputable ratio
        # caused by a valid zero denominator (e.g. currentLiabilities == 0.0).
        missing_core = [
            FIELD_LABELS.get(k, k)
            for k, val in (
                ("currentAssets", current_assets),
                ("currentLiabilities", current_liab),
                ("equity", equity),
            )
            if val is None
        ]
        current_ratio_missing = current_ratio is None and not (
            current_liab is not None and current_liab == 0
        )
        debt_to_equity_missing = debt_to_equity is None and not (
            equity is not None and equity <= 0
        )
        if missing_core or current_ratio_missing or debt_to_equity_missing:
            missing_items = list(missing_core)
            if (
                current_ratio_missing
                and FIELD_LABELS["currentLiabilities"] not in missing_items
                and FIELD_LABELS["currentAssets"] not in missing_items
            ):
                missing_items.append("Текущая ликвидность")
            if debt_to_equity_missing and FIELD_LABELS["equity"] not in missing_items:
                missing_items.append("Долг / капитал")
            risks.append(
                _risk(
                    "medium",
                    "Неполный анализ: отсутствуют обязательные показатели",
                    (
                        f"В отчёте отсутствуют ключевые показатели ({', '.join(missing_items)}). "
                        "Часть коэффициентов не рассчитана; оценка рисков неполная."
                    ),
                    "Проверьте структуру и названия строк исходного отчёта и загрузите полный комплект отчётности.",
                    "missingFields",
                    float(len(missing_items)),
                    0.0,
                )
            )
        else:
            risks.append(
                _risk(
                    "low",
                    "Существенных рисков не выявлено",
                    "По демонстрационным ориентировочным порогам ключевые показатели находятся в пределах норм (пороги не универсальны для всех отраслей).",
                    "Продолжайте регулярный мониторинг показателей.",
                )
            )

    return risks
