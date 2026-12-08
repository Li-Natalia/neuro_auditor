"""Chat service: answer generation + session/message persistence."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import logging
import uuid
from typing import Any

from fastapi import HTTPException, status
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.chatbot_model import (
    CI_DISABLED_MESSAGE,
    NOT_CONFIGURED_MESSAGE,
    AIAuthError,
    AIModelError,
    AIPermissionError,
    AIServiceError,
    AITimeoutError,
    ChatReply,
    FileUnavailableError,
    classify_ai_error,
    generate_answer,
)
from app.ai.mode_router import wants_code_interpreter
from app.ai.yandex_client import code_interpreter_enabled, get_yandex_client, yandex_configured
from app.core.config import settings
from app.models.chat_history import ChatArtifact, ChatMessage, ChatSession, MessageRole
from app.models.document import Document
from app.models.user import User

logger = logging.getLogger("fin-auditor")


def _new_id() -> str:
    return uuid.uuid4().hex


async def _build_context(db: AsyncSession, document_id: int | None, user: User) -> dict:
    if not document_id:
        return {}
    from app.services.analysis_service import get_analysis_by_document

    analysis = await get_analysis_by_document(db, document_id, user)
    if not analysis:
        return {}
    context: dict[str, Any] = {
        "balance": analysis.balance_sheet,
        "income": analysis.income_statement,
        "ratios": analysis.ratios,
        "risks": [
            {
                "level": r.level.value if hasattr(r.level, "value") else r.level,
                "title": r.title,
            }
            for r in (analysis.risks or [])
        ],
    }
    meta = getattr(analysis, "meta", None)
    if meta:
        context["meta"] = meta
    return context


async def list_sessions(db: AsyncSession, user: User) -> list[ChatSession]:
    result = await db.execute(
        select(ChatSession)
        .where(ChatSession.user_id == user.id)
        .order_by(ChatSession.created_at.desc())
    )
    return list(result.scalars().all())


async def get_session(db: AsyncSession, session_id: str, user: User) -> ChatSession | None:
    result = await db.execute(
        select(ChatSession).where(ChatSession.id == session_id, ChatSession.user_id == user.id)
    )
    return result.scalar_one_or_none()


async def delete_session(db: AsyncSession, session_id: str, user: User) -> bool:
    session = await get_session(db, session_id, user)
    if not session:
        return False
    file_ids = [a.file_id for m in (session.messages or []) for a in (m.artifacts or [])]
    await db.delete(session)
    if file_ids and yandex_configured():
        # best-effort cleanup of the Code Interpreter outputs on the Yandex side
        client = get_yandex_client()
        for file_id in file_ids:
            await run_in_threadpool(client.delete_file, file_id)
    return True


# --------------------------------------------------------------- Code Interpreter

async def _ensure_yc_file(db: AsyncSession, doc: Document) -> str:
    """Upload the document's workbook to the Yandex Files API once and cache the id.

    Tries the configured ``purpose`` first and falls back to ``assistants`` (both are
    valid for Code Interpreter containers). Auth, permission, timeout, and missing-file
    errors propagate immediately without retrying another purpose.
    """
    if doc.yc_file_id:
        return doc.yc_file_id

    client = get_yandex_client()
    purposes = [settings.AI_CI_FILE_PURPOSE]
    if "assistants" not in purposes:
        purposes.append("assistants")

    last_exc: Exception | None = None
    for purpose in purposes:
        try:
            file_id = await run_in_threadpool(
                client.upload_file,
                doc.file_path,
                purpose=purpose,
                filename=doc.original_filename,  # the name the model sees in the container
            )
        except FileNotFoundError as exc:
            logger.warning("Files API: локальный файл документа %s не найден: %s", doc.id, exc)
            raise AIServiceError(
                status.HTTP_404_NOT_FOUND,
                "Исходный файл документа не найден на сервере.",
            ) from exc
        except Exception as exc:  # noqa: BLE001
            classified = classify_ai_error(exc)
            if isinstance(classified, (AIAuthError, AIPermissionError, AITimeoutError)):
                logger.warning("Files API: ошибка загрузки (purpose=%s): %s", purpose, exc)
                raise classified from exc
            logger.warning("Files API: загрузка (purpose=%s) не удалась: %s", purpose, exc)
            last_exc = exc
            continue
        doc.yc_file_id = file_id
        await db.flush()
        return file_id

    assert last_exc is not None
    raise classify_ai_error(last_exc) from last_exc


async def _answer_with_code_interpreter(
    db: AsyncSession, doc: Document, message: str, context: dict, previous_response_id: str | None
) -> ChatReply:
    file_id = await _ensure_yc_file(db, doc)

    last_file_exc: FileUnavailableError | None = None
    for attempt in range(2):
        try:
            reply = await run_in_threadpool(
                generate_answer,
                message,
                context,
                previous_response_id=previous_response_id,
                mode="code_interpreter",
                file_id=file_id,
                filename=doc.original_filename,
            )
        except FileUnavailableError as exc:
            last_file_exc = exc
            if attempt:
                break
            # the file vanished on the Yandex side — re-upload once and retry
            logger.warning("Files API: файл %s недоступен, перезаливаю", file_id)
            doc.yc_file_id = None
            file_id = await _ensure_yc_file(db, doc)
            continue
        # the model may cite the uploaded workbook itself — that's not a new artifact
        reply.artifacts = tuple(a for a in reply.artifacts if a.file_id != file_id)
        return reply

    raise AIModelError(
        status.HTTP_502_BAD_GATEWAY,
        "Файл документа недоступен в Yandex Files API после повторной загрузки. "
        "Попробуйте повторить запрос позже.",
    ) from last_file_exc


# --------------------------------------------------------------------------- ask


async def _last_assistant_mode(db: AsyncSession, session_id: str) -> str | None:
    """Return the mode of the most recent assistant message in ``session_id``."""
    result = await db.execute(
        select(ChatMessage.mode)
        .where(
            ChatMessage.session_id == session_id,
            ChatMessage.role == MessageRole.assistant,
        )
        .order_by(ChatMessage.created_at.desc())
        .limit(1)
    )
    return result.scalar_one_or_none()


async def ask(
    db: AsyncSession,
    user: User,
    message: str,
    document_id: int | None = None,
    session_id: str | None = None,
    mode: str = "auto",
    *,
    document_id_provided: bool = False,
) -> dict[str, Any]:
    # Validate the document up-front: prevents a FK-violation 500 and stops a
    # user attaching another user's document to their chat session.
    from app.services.document_service import get_document

    doc: Document | None = None
    if document_id is not None:
        doc = await get_document(db, document_id, user)
        if not doc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Документ не найден")

    existing_session: ChatSession | None = None
    if session_id:
        existing_session = await get_session(db, session_id, user)

    doc_cleared = (
        existing_session is not None
        and document_id_provided
        and document_id is None
        and existing_session.document_id is not None
    )
    doc_switched = doc_cleared or (
        existing_session is not None
        and document_id is not None
        and existing_session.document_id != document_id
    )
    if existing_session is not None:
        effective_doc_id = document_id if doc_switched else existing_session.document_id
        previous_response_id = None if doc_switched else existing_session.last_response_id
    else:
        effective_doc_id = document_id
        previous_response_id = None

    context = await _build_context(db, effective_doc_id, user)

    # Resolve the effective mode. "auto" (the default) keeps the fast path unless the
    # question clearly needs the workbook itself (a file, table, chart, recalculation);
    # "code_interpreter" forces it and therefore needs an attached document.
    use_ci = False
    if mode == "code_interpreter":
        if not yandex_configured():
            logger.warning(
                "Ошибка Yandex AI Studio (%s): %s",
                status.HTTP_503_SERVICE_UNAVAILABLE,
                NOT_CONFIGURED_MESSAGE,
            )
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=NOT_CONFIGURED_MESSAGE,
            )
        if not code_interpreter_enabled():
            logger.warning(
                "Ошибка Yandex AI Studio (%s): %s",
                status.HTTP_400_BAD_REQUEST,
                CI_DISABLED_MESSAGE,
            )
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=CI_DISABLED_MESSAGE,
            )
        if effective_doc_id is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Для расчёта по файлу выберите документ",
            )
        use_ci = True
    elif mode == "auto":
        if wants_code_interpreter(message):
            if effective_doc_id is None:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail=(
                        "Для расчёта, таблицы, графика или экспорта по файлу выберите документ "
                        "в поле «Контекст документа»."
                    ),
                )
            use_ci = code_interpreter_enabled()

    effective_mode = "code_interpreter" if use_ci else "context"
    last_mode = (
        await _last_assistant_mode(db, existing_session.id)
        if existing_session is not None
        else None
    )
    mode_switched = last_mode is not None and effective_mode != last_mode
    if mode_switched:
        # Never carry previous_response_id across context <-> code_interpreter switches,
        # so container tool-calls stay isolated from plain context replies.
        previous_response_id = None

    if use_ci:
        if doc is None or doc.id != effective_doc_id:
            doc = await get_document(db, effective_doc_id, user)
        if doc is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Документ не найден")

    try:
        if use_ci:
            assert doc is not None
            reply = await _answer_with_code_interpreter(
                db, doc, message, context, previous_response_id
            )
        else:
            # generate_answer performs a blocking network call, so run it off the event loop.
            reply = await run_in_threadpool(
                generate_answer, message, context, previous_response_id=previous_response_id
            )
    except AIServiceError as exc:
        logger.warning("Ошибка Yandex AI Studio (%s): %s", exc.status_code, exc)
        await db.rollback()
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc

    if existing_session is None:
        session = ChatSession(
            id=_new_id(),
            user_id=user.id,
            document_id=effective_doc_id,
            title=message[:60],
        )
        db.add(session)
        await db.flush()
    else:
        session = existing_session
        if doc_switched:
            # The user switched or cleared the document mid-session: restart the dialog chain
            # so the model doesn't carry the previous document's context.
            session.document_id = effective_doc_id
            session.last_response_id = None

    if reply.response_id:
        session.last_response_id = reply.response_id
    elif reply.context_reset or mode_switched:
        session.last_response_id = None

    now = datetime.now(timezone.utc)
    db.add(
        ChatMessage(
            id=_new_id(),
            session_id=session.id,
            role=MessageRole.user,
            content=message,
            created_at=now,
        )
    )
    db.add(
        ChatMessage(
            id=_new_id(),
            session_id=session.id,
            role=MessageRole.assistant,
            content=reply.answer,
            mode=effective_mode,
            created_at=now + timedelta(microseconds=1),
            # ownership record for downloads (see download_artifact)
            artifacts=[ChatArtifact(file_id=a.file_id, filename=a.filename) for a in reply.artifacts],
        )
    )
    await db.commit()
    return {
        "answer": reply.answer,
        "sources": [],
        "sessionId": session.id,
        "mode": effective_mode,
        "artifacts": [{"fileId": a.file_id, "filename": a.filename} for a in reply.artifacts],
    }


# --------------------------------------------------------------------- artifacts

async def get_artifact(db: AsyncSession, file_id: str, user: User) -> ChatArtifact | None:
    """The artifact row for ``file_id`` if it was produced in one of the user's sessions."""
    result = await db.execute(
        select(ChatArtifact)
        .join(ChatMessage, ChatMessage.id == ChatArtifact.message_id)
        .join(ChatSession, ChatSession.id == ChatMessage.session_id)
        .where(ChatArtifact.file_id == file_id, ChatSession.user_id == user.id)
        .limit(1)
    )
    return result.scalars().first()


def _is_not_found(exc: Exception) -> bool:
    try:
        import openai
    except Exception:  # pragma: no cover
        return False
    return isinstance(exc, openai.NotFoundError)


async def download_artifact(db: AsyncSession, file_id: str, user: User) -> tuple[bytes, str]:
    """Fetch a Code Interpreter output from the Yandex Files API for its owner.

    Yandex file ids are not tied to a user, so the ownership check against
    ``chat_artifacts`` is what stops one user from downloading another's files.
    Returns the file bytes and the name the model gave the file.
    """
    artifact = await get_artifact(db, file_id, user)
    if artifact is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Файл не найден")
    if not yandex_configured():
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Подключение к Yandex AI Studio не настроено",
        )
    try:
        data = await run_in_threadpool(get_yandex_client().download_file, file_id)
    except Exception as exc:  # noqa: BLE001
        if _is_not_found(exc):
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Файл больше недоступен в Files API",
            ) from exc
        classified = classify_ai_error(exc)
        logger.warning(
            "Files API: не удалось скачать %s (%s): %s", file_id, classified.status_code, exc
        )
        if isinstance(classified, AIPermissionError):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Недостаточно прав в Yandex AI Studio (403) для скачивания файла.",
            ) from exc
        if isinstance(classified, AIAuthError):
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Ошибка авторизации в Yandex AI Studio: проверьте API-ключ.",
            ) from exc
        if isinstance(classified, AITimeoutError):
            raise HTTPException(
                status_code=status.HTTP_504_GATEWAY_TIMEOUT,
                detail="Превышено время ожидания при скачивании файла из Yandex AI Studio.",
            ) from exc
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Не удалось скачать файл из Files API",
        ) from exc
    return data, artifact.filename
