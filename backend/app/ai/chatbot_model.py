"""Chatbot model: answers via Yandex AI Studio (Responses API).

There is no offline fallback: if Yandex AI Studio is not configured or a request fails,
this module raises a typed :class:`AIServiceError` with an HTTP status code and a
user-facing detail message. Dialog context is threaded through ``previous_response_id``
(the caller stores it per chat session).
"""
from __future__ import annotations

import logging
from dataclasses import dataclass

from app.ai.prompts import build_code_interpreter_prompt, build_system_prompt
from app.ai.yandex_client import (
    Artifact,
    code_interpreter_enabled,
    get_yandex_client,
    yandex_configured,
)

logger = logging.getLogger("fin-auditor")

_OPENAI_OK = False
try:  # only needed to recognise SDK error classes
    import openai  # type: ignore

    _OPENAI_OK = True
except Exception:  # pragma: no cover
    openai = None  # type: ignore[assignment]

_HTTPX_OK = False
try:  # only needed to recognise transport timeout exceptions
    import httpx  # type: ignore

    _HTTPX_OK = True
except Exception:  # pragma: no cover
    httpx = None  # type: ignore[assignment]

# User-facing messages for AI service errors (no offline fallback).
NOT_CONFIGURED_MESSAGE = (
    "AI-чат-бот сейчас недоступен: не настроено подключение к нейросети. "
    "Обратитесь к администратору, чтобы указать ключи языковой модели (Yandex AI Studio)."
)
ERROR_MESSAGE = (
    "Ошибка модели Yandex AI Studio при генерации ответа. "
    "Проверьте подключение и повторите попытку позже."
)
EMPTY_RESPONSE_MESSAGE = (
    "Ошибка модели Yandex AI Studio при генерации ответа: получен пустой ответ. "
    "Попробуйте переформулировать вопрос или повторить запрос."
)
INCOMPLETE_EMPTY_MESSAGE = (
    "Ответ модели превысил лимит выходных токенов до формирования текста. "
    "Попробуйте упростить запрос или увеличить AI_MAX_TOKENS / AI_CI_MAX_TOKENS."
)
INCOMPLETE_TRUNCATED_NOTE = "\n\n_(Ответ был сокращён из-за лимита выходных токенов.)_"
CI_DISABLED_MESSAGE = (
    "Режим Code Interpreter выключен на сервере (AI_CODE_INTERPRETER_ENABLED). "
    "Задайте вопрос в обычном режиме."
)


class FileUnavailableError(RuntimeError):
    """The Yandex Files API no longer has the document's file — the caller should re-upload."""


class AIServiceError(RuntimeError):
    """Typed error raised when Yandex AI Studio cannot complete a request."""

    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


class AIAuthError(AIServiceError):
    """Invalid or expired Yandex AI Studio API key (HTTP 502, never 401)."""


class AIPermissionError(AIServiceError):
    """Insufficient Yandex AI Studio permissions or key scopes (HTTP 403)."""


class AITimeoutError(AIServiceError):
    """Yandex AI Studio request timed out (HTTP 504)."""


class AIRateLimitError(AIServiceError):
    """Yandex AI Studio rate limit exceeded (HTTP 503)."""


class AIModelError(AIServiceError):
    """Upstream model failure, transport error, or empty response (HTTP 502)."""


def classify_ai_error(exc: Exception) -> AIServiceError:
    """Map an OpenAI SDK / transport exception to a typed :class:`AIServiceError`."""
    if isinstance(exc, AIServiceError):
        return exc

    if isinstance(exc, TimeoutError) or (
        _HTTPX_OK and isinstance(exc, httpx.TimeoutException)
    ):
        return AITimeoutError(
            504,
            "Превышено время ожидания ответа от Yandex AI Studio. "
            "Попробуйте повторить запрос или упростить задачу.",
        )

    if _OPENAI_OK:
        if isinstance(exc, openai.APITimeoutError):
            return AITimeoutError(
                504,
                "Превышено время ожидания ответа от Yandex AI Studio. "
                "Попробуйте повторить запрос или упростить задачу.",
            )
        if isinstance(exc, openai.AuthenticationError):
            # Mapped to 502 instead of 401 so the frontend does not trigger JWT logout.
            return AIAuthError(
                502,
                "Ошибка авторизации в Yandex AI Studio: проверьте API-ключ (AI_YC_API_KEY) — "
                "возможно, он неверен или истёк срок действия.",
            )
        if isinstance(exc, openai.PermissionDeniedError):
            return AIPermissionError(
                403,
                "Недостаточно прав в Yandex AI Studio (403): проверьте AI_YC_FOLDER_ID, "
                "роли ai.languageModels.user / ai.assistants.editor и область действия ключа "
                "yc.ai.foundationModels.execute.",
            )
        if isinstance(exc, openai.RateLimitError):
            return AIRateLimitError(
                503,
                "Превышен лимит запросов к Yandex AI Studio. Попробуйте повторить позже.",
            )
        if isinstance(exc, openai.BadRequestError):
            return AIModelError(
                502,
                "Ошибка модели Yandex AI Studio при генерации ответа (некорректный запрос). "
                "Проверьте настройки модели и повторите попытку.",
            )
        if isinstance(exc, openai.NotFoundError):
            return AIModelError(
                502,
                "Ошибка модели Yandex AI Studio при генерации ответа (модель или ресурс не найдены). "
                "Проверьте AI_MODEL и AI_YC_FOLDER_ID.",
            )
        if isinstance(exc, openai.APIConnectionError):
            return AIModelError(
                502,
                "Ошибка модели Yandex AI Studio при генерации ответа (нет связи с сервисом). "
                "Попробуйте повторить запрос позже.",
            )
        if isinstance(exc, openai.APIStatusError):
            return AIModelError(
                502,
                f"Ошибка модели Yandex AI Studio при генерации ответа (HTTP {exc.status_code}). "
                "Попробуйте повторить запрос позже.",
            )

    return AIModelError(502, ERROR_MESSAGE)


@dataclass
class ChatReply:
    answer: str
    response_id: str | None = None
    # True when the stored previous_response_id was rejected and the chain restarted.
    context_reset: bool = False
    artifacts: tuple[Artifact, ...] = ()


def generate_answer(
    question: str,
    context: dict | None = None,
    *,
    previous_response_id: str | None = None,
    mode: str = "context",
    file_id: str | None = None,
    filename: str | None = None,
) -> ChatReply:
    """Answer via Yandex AI Studio, raising :class:`AIServiceError` on failure.

    ``mode="code_interpreter"`` attaches the document's Yandex file (``file_id``) and lets
    the model analyse it; a missing file raises :class:`FileUnavailableError` so the
    caller can re-upload and retry.
    """
    if not yandex_configured():
        raise AIServiceError(503, NOT_CONFIGURED_MESSAGE)
    if mode == "code_interpreter" and not code_interpreter_enabled():
        raise AIServiceError(400, CI_DISABLED_MESSAGE)
    if mode == "code_interpreter" and not file_id:
        raise ValueError("file_id is required for code_interpreter mode")

    client = get_yandex_client()
    try:
        if mode == "code_interpreter":
            reply = client.respond_with_code_interpreter(
                question,
                build_code_interpreter_prompt(context, filename or "отчёт"),
                previous_response_id,
                file_ids=[file_id],  # type: ignore[list-item]
            )
        else:
            reply = client.respond(question, build_system_prompt(context), previous_response_id)
    except Exception as exc:  # noqa: BLE001
        if mode == "code_interpreter" and _OPENAI_OK and isinstance(exc, openai.NotFoundError):
            # stale previous_response_id is already retried inside the client, so a 404
            # here means the attached file is gone on the Yandex side
            raise FileUnavailableError(str(exc)) from exc
        classified = classify_ai_error(exc)
        logger.warning("Yandex AI Studio недоступен (%s): %s", classified.status_code, exc)
        raise classified from exc

    text = reply.text
    if reply.incomplete:
        if not text:
            logger.warning(
                "Yandex AI Studio вернул неполный пустой ответ (reason=%s, response_id=%s)",
                reply.incomplete_reason,
                reply.response_id,
            )
            raise AIModelError(502, INCOMPLETE_EMPTY_MESSAGE)
        text = f"{text}{INCOMPLETE_TRUNCATED_NOTE}"

    if not text:
        logger.warning("Yandex AI Studio вернул пустой ответ (response_id=%s)", reply.response_id)
        raise AIModelError(502, EMPTY_RESPONSE_MESSAGE)
    return ChatReply(text, reply.response_id, reply.context_reset, reply.artifacts)
