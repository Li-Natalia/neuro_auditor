"""Unit tests for chat_service: auto routing, error propagation, and DB rollback on failure."""
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import StaticPool

pytest.importorskip("aiosqlite")

from app.ai.chatbot_model import (  # noqa: E402
    AIModelError,
    AIPermissionError,
    AITimeoutError,
    ChatReply,
    FileUnavailableError,
)
from app.ai.yandex_client import Artifact  # noqa: E402
from app.core.database import Base  # noqa: E402
from app.models.chat_history import ChatArtifact, ChatMessage, ChatSession, MessageRole  # noqa: E402
from app.models.document import Document, DocumentStatus, DocumentTemplate  # noqa: E402
from app.services import analysis_service, chat_service, document_service  # noqa: E402

TABLES = [
    Document.__table__,
    ChatSession.__table__,
    ChatMessage.__table__,
    ChatArtifact.__table__,
]
USER = SimpleNamespace(id=1)


async def _db(tmp_path) -> tuple[AsyncSession, Document]:
    engine = create_async_engine(
        "sqlite+aiosqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all, tables=TABLES)
    db = AsyncSession(engine, expire_on_commit=False)
    workbook = tmp_path / "sample.xlsx"
    workbook.write_bytes(b"xlsx")
    doc = Document(
        id=10,
        name="Отчёт 2024",
        original_filename="sample.xlsx",
        template=DocumentTemplate.RSBU,
        status=DocumentStatus.completed,
        file_size=4,
        file_path=str(workbook),
        uploaded_by_id=USER.id,
    )
    db.add(doc)
    await db.commit()
    return db, doc


def _stub_doc_and_analysis(monkeypatch, doc: Document, analysis=None):
    async def fake_get_document(db, document_id, user):
        return doc if document_id == doc.id and user.id == doc.uploaded_by_id else None

    async def fake_get_analysis(db, document_id, user):
        return analysis

    monkeypatch.setattr(document_service, "get_document", fake_get_document)
    monkeypatch.setattr(analysis_service, "get_analysis_by_document", fake_get_analysis)


async def test_auto_mode_routes_chart_request_to_code_interpreter(monkeypatch, tmp_path):
    db, doc = await _db(tmp_path)
    _stub_doc_and_analysis(monkeypatch, doc)

    uploads = []
    fake_client = SimpleNamespace(
        upload_file=lambda path, *, purpose, filename=None: (
            uploads.append((path, purpose, filename)) or "yc_file_1"
        )
    )
    calls = []

    def fake_generate(question, context=None, **kwargs):
        calls.append((question, kwargs))
        return ChatReply(
            answer="График готов",
            response_id="resp_ci_1",
            artifacts=(Artifact("art_1", "chart.png"), Artifact("yc_file_1", "sample.xlsx")),
        )

    monkeypatch.setattr(chat_service, "yandex_configured", lambda: True)
    monkeypatch.setattr(chat_service, "code_interpreter_enabled", lambda: True)
    monkeypatch.setattr(chat_service, "get_yandex_client", lambda: fake_client)
    monkeypatch.setattr(chat_service, "generate_answer", fake_generate)

    result = await chat_service.ask(
        db, USER, "Построй график по файлу", document_id=doc.id, mode="auto"
    )

    assert result["mode"] == "code_interpreter"
    assert result["answer"] == "График готов"
    # Uploaded source file must be filtered out of artifacts
    assert result["artifacts"] == [{"fileId": "art_1", "filename": "chart.png"}]
    assert len(uploads) == 1
    assert calls[0][1]["mode"] == "code_interpreter"
    assert calls[0][1]["file_id"] == "yc_file_1"

    messages = list((await db.execute(select(ChatMessage))).scalars().all())
    assert len(messages) == 2
    await db.close()


async def test_auto_mode_routes_plain_question_to_context(monkeypatch, tmp_path):
    db, doc = await _db(tmp_path)
    _stub_doc_and_analysis(monkeypatch, doc)

    calls = []

    def fake_generate(question, context=None, **kwargs):
        calls.append((question, kwargs))
        return ChatReply(answer="Выручка составила 100 млн", response_id="resp_ctx_1")

    monkeypatch.setattr(chat_service, "yandex_configured", lambda: True)
    monkeypatch.setattr(chat_service, "code_interpreter_enabled", lambda: True)
    monkeypatch.setattr(chat_service, "generate_answer", fake_generate)

    result = await chat_service.ask(
        db, USER, "Какая выручка у компании?", document_id=doc.id, mode="auto"
    )

    assert result["mode"] == "context"
    assert result["answer"] == "Выручка составила 100 млн"
    assert "mode" not in calls[0][1]
    await db.close()


@pytest.mark.parametrize(
    ("ai_error", "expected_status"),
    [
        (AIPermissionError(403, "Недостаточно прав (403)"), 403),
        (AITimeoutError(504, "Таймаут"), 504),
        (AIModelError(502, "Ошибка модели"), 502),
    ],
)
async def test_ask_propagates_ai_errors_without_saving_messages(
    monkeypatch, tmp_path, ai_error, expected_status
):
    db, doc = await _db(tmp_path)
    _stub_doc_and_analysis(monkeypatch, doc)

    def failing_generate(*args, **kwargs):
        raise ai_error

    monkeypatch.setattr(chat_service, "yandex_configured", lambda: True)
    monkeypatch.setattr(chat_service, "code_interpreter_enabled", lambda: False)
    monkeypatch.setattr(chat_service, "generate_answer", failing_generate)

    with pytest.raises(HTTPException) as exc:
        await chat_service.ask(db, USER, "Какие риски?", document_id=doc.id, mode="auto")

    assert exc.value.status_code == expected_status
    assert exc.value.detail == ai_error.detail
    # Neither a new session nor user/assistant messages should be persisted on failure.
    sessions = list((await db.execute(select(ChatSession))).scalars().all())
    messages = list((await db.execute(select(ChatMessage))).scalars().all())
    assert sessions == []
    assert messages == []
    await db.close()


async def test_ask_error_preserves_existing_session_messages(monkeypatch, tmp_path):
    db, doc = await _db(tmp_path)
    _stub_doc_and_analysis(monkeypatch, doc)

    existing = ChatSession(id="s_existing", user_id=USER.id, document_id=doc.id, title="чат")
    db.add(existing)
    db.add(
        ChatMessage(id="m_old", session_id=existing.id, role=MessageRole.user, content="Старый вопрос")
    )
    await db.commit()

    def failing_generate(*args, **kwargs):
        raise AITimeoutError(504, "Таймаут")

    monkeypatch.setattr(chat_service, "yandex_configured", lambda: True)
    monkeypatch.setattr(chat_service, "code_interpreter_enabled", lambda: False)
    monkeypatch.setattr(chat_service, "generate_answer", failing_generate)

    with pytest.raises(HTTPException) as exc:
        await chat_service.ask(
            db, USER, "Новый вопрос", document_id=doc.id, session_id=existing.id, mode="context"
        )

    assert exc.value.status_code == 504
    messages = list((await db.execute(select(ChatMessage))).scalars().all())
    assert [m.id for m in messages] == ["m_old"]
    await db.close()


async def test_ensure_yc_file_propagates_403_without_retrying_second_purpose(monkeypatch, tmp_path):
    openai = pytest.importorskip("openai")
    httpx = pytest.importorskip("httpx")
    db, doc = await _db(tmp_path)
    _stub_doc_and_analysis(monkeypatch, doc)

    tried_purposes = []

    def upload_forbidden(path, *, purpose, filename=None):
        tried_purposes.append(purpose)
        raise openai.PermissionDeniedError(
            "forbidden",
            response=httpx.Response(403, request=httpx.Request("POST", "https://example")),
            body=None,
        )

    monkeypatch.setattr(chat_service, "yandex_configured", lambda: True)
    monkeypatch.setattr(chat_service, "code_interpreter_enabled", lambda: True)
    monkeypatch.setattr(
        chat_service, "get_yandex_client", lambda: SimpleNamespace(upload_file=upload_forbidden)
    )

    with pytest.raises(HTTPException) as exc:
        await chat_service.ask(
            db, USER, "Построй график по файлу", document_id=doc.id, mode="auto"
        )

    assert exc.value.status_code == 403
    assert len(tried_purposes) == 1  # must NOT silently retry a second purpose on 403
    assert list((await db.execute(select(ChatMessage))).scalars().all()) == []
    await db.close()


async def test_ensure_yc_file_retries_second_purpose_on_bad_request(monkeypatch, tmp_path):
    openai = pytest.importorskip("openai")
    httpx = pytest.importorskip("httpx")
    db, doc = await _db(tmp_path)

    tried_purposes = []

    def upload_bad_request(path, *, purpose, filename=None):
        tried_purposes.append(purpose)
        raise openai.BadRequestError(
            "bad purpose",
            response=httpx.Response(400, request=httpx.Request("POST", "https://example")),
            body=None,
        )

    monkeypatch.setattr(
        chat_service, "get_yandex_client", lambda: SimpleNamespace(upload_file=upload_bad_request)
    )

    with pytest.raises(AIModelError) as exc:
        await chat_service._ensure_yc_file(db, doc)

    assert exc.value.status_code == 502
    assert len(tried_purposes) == 2
    await db.close()


async def test_ensure_yc_file_missing_local_file_raises_404(monkeypatch, tmp_path):
    db, doc = await _db(tmp_path)
    doc.file_path = str(tmp_path / "missing.xlsx")
    _stub_doc_and_analysis(monkeypatch, doc)

    def upload_open(path, *, purpose, filename=None):
        raise FileNotFoundError(path)

    monkeypatch.setattr(chat_service, "yandex_configured", lambda: True)
    monkeypatch.setattr(chat_service, "code_interpreter_enabled", lambda: True)
    monkeypatch.setattr(
        chat_service, "get_yandex_client", lambda: SimpleNamespace(upload_file=upload_open)
    )

    with pytest.raises(HTTPException) as exc:
        await chat_service.ask(
            db, USER, "Построй график по файлу", document_id=doc.id, mode="auto"
        )

    assert exc.value.status_code == 404
    await db.close()


async def test_code_interpreter_repeated_file_unavailable_raises_502(monkeypatch, tmp_path):
    db, doc = await _db(tmp_path)
    _stub_doc_and_analysis(monkeypatch, doc)

    upload_count = 0

    def upload_ok(path, *, purpose, filename=None):
        nonlocal upload_count
        upload_count += 1
        return f"yc_file_{upload_count}"

    def always_gone(*args, **kwargs):
        raise FileUnavailableError("404 file not found")

    monkeypatch.setattr(chat_service, "yandex_configured", lambda: True)
    monkeypatch.setattr(chat_service, "code_interpreter_enabled", lambda: True)
    monkeypatch.setattr(
        chat_service, "get_yandex_client", lambda: SimpleNamespace(upload_file=upload_ok)
    )
    monkeypatch.setattr(chat_service, "generate_answer", always_gone)

    with pytest.raises(HTTPException) as exc:
        await chat_service.ask(
            db, USER, "Построй график по файлу", document_id=doc.id, mode="auto"
        )

    assert exc.value.status_code == 502
    assert upload_count == 2  # initial upload + 1 re-upload retry
    assert list((await db.execute(select(ChatMessage))).scalars().all()) == []
    await db.close()


async def test_build_context_includes_meta_when_present(monkeypatch, tmp_path):
    db, doc = await _db(tmp_path)
    analysis = SimpleNamespace(
        balance_sheet={"cash": None},
        income_statement={"revenue": 100},
        ratios={"currentRatio": 1.5},
        risks=[],
        meta={"isIncomplete": True, "missingFields": ["cash"]},
    )
    _stub_doc_and_analysis(monkeypatch, doc, analysis=analysis)

    ctx = await chat_service._build_context(db, doc.id, USER)
    assert ctx["meta"] == {"isIncomplete": True, "missingFields": ["cash"]}

    analysis_without_meta = SimpleNamespace(
        balance_sheet={}, income_statement={}, ratios={}, risks=[]
    )
    _stub_doc_and_analysis(monkeypatch, doc, analysis=analysis_without_meta)
    ctx_no_meta = await chat_service._build_context(db, doc.id, USER)
    assert "meta" not in ctx_no_meta
    await db.close()


async def test_mode_switch_context_to_ci_and_back_drops_previous_response_id(
    monkeypatch, tmp_path
):
    db, doc = await _db(tmp_path)
    _stub_doc_and_analysis(monkeypatch, doc)

    session = ChatSession(
        id="s_switch",
        user_id=USER.id,
        document_id=doc.id,
        title="чат",
        last_response_id="resp_ctx_1",
    )
    db.add(session)
    db.add(
        ChatMessage(
            id="m_ctx_1",
            session_id=session.id,
            role=MessageRole.assistant,
            content="Ответ по контексту",
            mode="context",
        )
    )
    await db.commit()

    received_prev_ids: list[tuple[str, str | None]] = []

    def fake_generate(question, context=None, **kwargs):
        mode = kwargs.get("mode", "context")
        received_prev_ids.append((mode, kwargs.get("previous_response_id")))
        return ChatReply(
            answer=f"ok:{mode}",
            response_id=f"resp_{mode}_{len(received_prev_ids)}",
        )

    monkeypatch.setattr(chat_service, "yandex_configured", lambda: True)
    monkeypatch.setattr(chat_service, "code_interpreter_enabled", lambda: True)
    monkeypatch.setattr(
        chat_service,
        "get_yandex_client",
        lambda: SimpleNamespace(upload_file=lambda *a, **kw: "yc_file_switch"),
    )
    monkeypatch.setattr(chat_service, "generate_answer", fake_generate)

    # context -> code_interpreter: must drop previous_response_id
    await chat_service.ask(
        db, USER, "Построй график по файлу", document_id=doc.id, session_id=session.id, mode="auto"
    )
    assert received_prev_ids[-1] == ("code_interpreter", None)

    # code_interpreter -> code_interpreter: keeps previous_response_id
    await chat_service.ask(
        db, USER, "Выгрузи таблицу в CSV", document_id=doc.id, session_id=session.id, mode="auto"
    )
    assert received_prev_ids[-1] == ("code_interpreter", "resp_code_interpreter_1")

    # code_interpreter -> context: must drop previous_response_id
    await chat_service.ask(
        db, USER, "Какая выручка у компании?", document_id=doc.id, session_id=session.id, mode="auto"
    )
    assert received_prev_ids[-1] == ("context", None)

    # context -> context: keeps previous_response_id
    await chat_service.ask(
        db, USER, "А чистая прибыль?", document_id=doc.id, session_id=session.id, mode="auto"
    )
    assert received_prev_ids[-1] == ("context", "resp_context_3")
    await db.close()


async def test_explicit_document_clear_resets_session_document_and_chain(monkeypatch, tmp_path):
    db, doc = await _db(tmp_path)
    analysis = SimpleNamespace(
        balance_sheet={"totalAssets": 500}, income_statement={}, ratios={}, risks=[]
    )
    _stub_doc_and_analysis(monkeypatch, doc, analysis=analysis)

    session = ChatSession(
        id="s_clear",
        user_id=USER.id,
        document_id=doc.id,
        title="чат",
        last_response_id="resp_doc_1",
    )
    db.add(session)
    db.add(
        ChatMessage(
            id="m_1",
            session_id=session.id,
            role=MessageRole.assistant,
            content="Анализ",
            mode="context",
        )
    )
    await db.commit()

    calls = []

    def fake_generate(question, context=None, **kwargs):
        calls.append((context, kwargs.get("previous_response_id")))
        return ChatReply(answer="Ответ без документа", response_id="resp_no_doc")

    monkeypatch.setattr(chat_service, "yandex_configured", lambda: True)
    monkeypatch.setattr(chat_service, "code_interpreter_enabled", lambda: True)
    monkeypatch.setattr(chat_service, "generate_answer", fake_generate)

    # Omitting documentId keeps the session's existing document and response chain
    await chat_service.ask(
        db,
        USER,
        "Повтори итоги",
        document_id=None,
        session_id=session.id,
        mode="context",
        document_id_provided=False,
    )
    assert calls[-1][0]["balance"] == {"totalAssets": 500}
    assert calls[-1][1] == "resp_doc_1"

    # Explicitly sending documentId=None clears document_id and restarts chain
    await chat_service.ask(
        db,
        USER,
        "Что такое EBITDA?",
        document_id=None,
        session_id=session.id,
        mode="auto",
        document_id_provided=True,
    )
    assert calls[-1] == ({}, None)
    refreshed = await chat_service.get_session(db, session.id, USER)
    assert refreshed is not None
    assert refreshed.document_id is None
    assert refreshed.last_response_id == "resp_no_doc"
    await db.close()


async def test_auto_mode_chart_request_without_document_returns_422(monkeypatch, tmp_path):
    db, doc = await _db(tmp_path)
    _stub_doc_and_analysis(monkeypatch, doc)

    called = False

    def fail_if_called(*args, **kwargs):
        nonlocal called
        called = True
        return ChatReply("unexpected")

    monkeypatch.setattr(chat_service, "yandex_configured", lambda: True)
    monkeypatch.setattr(chat_service, "code_interpreter_enabled", lambda: True)
    monkeypatch.setattr(chat_service, "generate_answer", fail_if_called)

    with pytest.raises(HTTPException) as exc:
        await chat_service.ask(db, USER, "Построй график по файлу", document_id=None, mode="auto")

    assert exc.value.status_code == 422
    assert "Контекст документа" in exc.value.detail
    assert called is False
    await db.close()


async def test_delete_document_clears_chat_session_last_response_id(monkeypatch, tmp_path):
    from sqlalchemy import text

    db, doc = await _db(tmp_path)
    # Document.analysis has lazy="selectin"; create an empty analyses table in SQLite.
    await db.execute(
        text(
            "CREATE TABLE analyses ("
            "id INTEGER PRIMARY KEY, document_id INTEGER, balance_sheet TEXT, "
            "income_statement TEXT, cash_flow_statement TEXT, ratios TEXT, "
            "meta TEXT, summary TEXT, created_at DATETIME, updated_at DATETIME)"
        )
    )
    session = ChatSession(
        id="s_attached",
        user_id=USER.id,
        document_id=doc.id,
        title="привязанный чат",
        last_response_id="resp_doc_chain",
    )
    db.add(session)
    await db.commit()

    monkeypatch.setattr(document_service, "yandex_configured", lambda: False)
    deleted = await document_service.delete_document(db, doc.id, USER)
    assert deleted is True

    refreshed = await chat_service.get_session(db, session.id, USER)
    assert refreshed is not None
    assert refreshed.last_response_id is None
    await db.close()


async def test_save_upload_enforces_chunked_size_limit_when_size_missing(monkeypatch, tmp_path):
    from fastapi import UploadFile
    from io import BytesIO

    from app.core.config import settings

    db, _ = await _db(tmp_path)
    monkeypatch.setattr(settings, "UPLOAD_DIR", str(tmp_path / "uploads"))
    monkeypatch.setattr(settings, "MAX_UPLOAD_SIZE_MB", 1)

    # UploadFile with size=None (bypassing header check) and payload > 1 MiB
    oversized = UploadFile(filename="big.xlsx", file=BytesIO(b"x" * (1024 * 1024 + 10)), size=None)
    with pytest.raises(HTTPException) as exc:
        await document_service.save_upload(db, oversized, DocumentTemplate.RSBU, USER)

    assert exc.value.status_code == 413
    uploads_dir = tmp_path / "uploads"
    assert not list(uploads_dir.glob("*"))  # partially written file must be removed
    await db.close()
