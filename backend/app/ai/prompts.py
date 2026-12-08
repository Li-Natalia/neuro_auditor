"""Prompt templates for the Yandex AI Studio chatbot."""
from __future__ import annotations

import json

SYSTEM_PROMPT = """Ты — AI-ассистент по финансовому анализу отчётности в системе Нейроаудитор.
Отвечай на вопросы пользователя на русском языке, опираясь на предоставленные
финансовые показатели загруженного документа. Будь кратким, точным и по делу.
Если в переданных показателях значение равно null или отсутствует — НЕ подменяй его
нулём и не додумывай, честно сообщи, что показатель не найден в отчёте.
Если в метаданных анализа указано, что данные неполные (meta.isIncomplete = true),
явно предупреди пользователя о неполноте данных и отметь отсутствующие показатели.
Если данных недостаточно — честно сообщи об этом и предложи нужные показатели."""

CONTEXT_TEMPLATE = """
Контекст документа:
- Баланс: {balance}
- ОПУ: {income}
- Коэффициенты: {ratios}
- Риски: {risks}
"""


def _serialize(value: object) -> str:
    """Serialize context values as JSON so None renders explicitly as null."""
    return json.dumps(value, ensure_ascii=False, default=str)


def build_system_prompt(context: dict | None) -> str:
    """Compose the system prompt with the document context.

    Missing context keys are tolerated (an empty document yields an empty
    context block) so the LLM path never raises on incomplete data.
    """
    context = context or {}
    context_block = CONTEXT_TEMPLATE.format(
        balance=_serialize(context.get("balance") or {}),
        income=_serialize(context.get("income") or {}),
        ratios=_serialize(context.get("ratios") or {}),
        risks=_serialize(context.get("risks") or []),
    )
    meta = context.get("meta")
    if meta:
        context_block += f"- Метаданные анализа (meta): {_serialize(meta)}\n"
    return f"{SYSTEM_PROMPT}\n{context_block}"


CODE_INTERPRETER_ADDENDUM = """
К запросу приложен файл финансовой отчётности «{filename}» — он доступен в рабочей
директории контейнера под этим именем. Все расчёты выполняй через инструмент
code_interpreter (pandas / openpyxl) по данным из файла, а не по памяти.
Пиши весь ответ и любые промежуточные пояснения строго на русском языке (без
англоязычных фраз вроде «I'll inspect the file first...»). Подписывай на русском языке
заголовки, оси, легенды графиков и названия столбцов выгружаемых таблиц.
Отвечай кратко и по делу: не пересказывай план и промежуточные шаги, приведи
исходные значения, формулу и результат. Если создаёшь файлы (таблицы, графики) — дай
в ответе ссылку на каждый созданный файл."""


def build_code_interpreter_prompt(context: dict | None, filename: str) -> str:
    """System prompt for Code Interpreter mode: document context + file-analysis instructions."""
    return build_system_prompt(context) + CODE_INTERPRETER_ADDENDUM.format(filename=filename)
