"""Unit tests for Yandex AI Studio chatbot routing and error classification."""
import pytest

from app.ai import chatbot_model
from app.ai.chatbot_model import (
    CI_DISABLED_MESSAGE,
    INCOMPLETE_EMPTY_MESSAGE,
    INCOMPLETE_TRUNCATED_NOTE,
    NOT_CONFIGURED_MESSAGE,
    AIAuthError,
    AIModelError,
    AIPermissionError,
    AIRateLimitError,
    AIServiceError,
    AITimeoutError,
    FileUnavailableError,
    generate_answer,
)
from app.ai.prompts import build_code_interpreter_prompt, build_system_prompt
from app.ai.yandex_client import Artifact, YandexReply


class _FakeClient:
    def __init__(self, reply=None, error=None):
        self._reply = reply
        self._error = error
        self.calls = []

    def respond(self, question, instructions, previous_response_id=None, **kwargs):
        self.calls.append(("respond", question, instructions, previous_response_id))
        if self._error:
            raise self._error
        return self._reply

    def respond_with_code_interpreter(
        self, question, instructions, previous_response_id=None, *, file_ids, **kwargs
    ):
        self.calls.append(("ci", question, instructions, previous_response_id, tuple(file_ids)))
        if self._error:
            raise self._error
        return self._reply


def _use(monkeypatch, client, configured=True, ci=True):
    monkeypatch.setattr(chatbot_model, "yandex_configured", lambda: configured)
    monkeypatch.setattr(chatbot_model, "code_interpreter_enabled", lambda: ci)
    monkeypatch.setattr(chatbot_model, "get_yandex_client", lambda: client)


def test_not_configured_raises_503(monkeypatch):
    _use(monkeypatch, _FakeClient(), configured=False)
    with pytest.raises(AIServiceError) as exc:
        generate_answer("Какие риски?", {})
    assert exc.value.status_code == 503
    assert exc.value.detail == NOT_CONFIGURED_MESSAGE
    assert "Yandex AI Studio" in exc.value.detail
    assert "YandexGPT" not in exc.value.detail


def test_answer_response_id_and_previous_id_passed(monkeypatch):
    fake = _FakeClient(YandexReply("Ликвидность в пределах нормы.", "resp_2"))
    _use(monkeypatch, fake)

    reply = generate_answer(
        "Оцени ликвидность", {"ratios": {"currentRatio": 1.6}}, previous_response_id="resp_1"
    )

    assert reply.answer == "Ликвидность в пределах нормы."
    assert reply.response_id == "resp_2" and reply.context_reset is False
    kind, question, instructions, prev = fake.calls[0]
    assert kind == "respond" and question == "Оцени ликвидность" and prev == "resp_1"
    assert "1.6" in instructions  # document context reached the system prompt


def test_auth_error_maps_to_502_not_401(monkeypatch):
    openai = pytest.importorskip("openai")
    httpx = pytest.importorskip("httpx")
    err = openai.AuthenticationError(
        "invalid key",
        response=httpx.Response(401, request=httpx.Request("POST", "https://example")),
        body=None,
    )
    _use(monkeypatch, _FakeClient(error=err))
    with pytest.raises(AIAuthError) as exc:
        generate_answer("Вопрос", {})
    assert exc.value.status_code == 502
    assert "AI_YC_API_KEY" in exc.value.detail


def test_permission_denied_maps_to_403(monkeypatch):
    openai = pytest.importorskip("openai")
    httpx = pytest.importorskip("httpx")
    err = openai.PermissionDeniedError(
        "forbidden",
        response=httpx.Response(403, request=httpx.Request("POST", "https://example")),
        body=None,
    )
    _use(monkeypatch, _FakeClient(error=err))
    with pytest.raises(AIPermissionError) as exc:
        generate_answer("Вопрос", {})
    assert exc.value.status_code == 403
    assert "AI_YC_FOLDER_ID" in exc.value.detail


def test_timeout_errors_map_to_504(monkeypatch):
    openai = pytest.importorskip("openai")
    httpx = pytest.importorskip("httpx")
    req = httpx.Request("POST", "https://example")

    for err in (
        openai.APITimeoutError(request=req),
        httpx.ReadTimeout("slow", request=req),
        TimeoutError("timed out"),
    ):
        _use(monkeypatch, _FakeClient(error=err))
        with pytest.raises(AITimeoutError) as exc:
            generate_answer("Вопрос", {})
        assert exc.value.status_code == 504


def test_rate_limit_maps_to_503(monkeypatch):
    openai = pytest.importorskip("openai")
    httpx = pytest.importorskip("httpx")
    err = openai.RateLimitError(
        "too many requests",
        response=httpx.Response(429, request=httpx.Request("POST", "https://example")),
        body=None,
    )
    _use(monkeypatch, _FakeClient(error=err))
    with pytest.raises(AIRateLimitError) as exc:
        generate_answer("Вопрос", {})
    assert exc.value.status_code == 503


def test_model_and_generic_error_maps_to_502(monkeypatch):
    openai = pytest.importorskip("openai")
    httpx = pytest.importorskip("httpx")
    bad_req = openai.BadRequestError(
        "bad param",
        response=httpx.Response(400, request=httpx.Request("POST", "https://example")),
        body=None,
    )
    for err in (bad_req, RuntimeError("boom")):
        _use(monkeypatch, _FakeClient(error=err))
        with pytest.raises(AIModelError) as exc:
            generate_answer("Вопрос", {})
        assert exc.value.status_code == 502


def test_empty_text_raises_502(monkeypatch):
    _use(monkeypatch, _FakeClient(YandexReply("", "resp_x")))
    with pytest.raises(AIModelError) as exc:
        generate_answer("Вопрос", {})
    assert exc.value.status_code == 502


def test_context_reset_propagates(monkeypatch):
    _use(monkeypatch, _FakeClient(YandexReply("ок", "resp_new", context_reset=True)))
    reply = generate_answer("Вопрос", {}, previous_response_id="stale")
    assert reply.context_reset is True and reply.response_id == "resp_new"


def test_code_interpreter_mode_passes_file_and_returns_artifacts(monkeypatch):
    artifact = Artifact("file_1", "chart.png")
    fake = _FakeClient(YandexReply("12 строк", "resp_ci", artifacts=(artifact,)))
    _use(monkeypatch, fake)

    reply = generate_answer(
        "Сколько строк?", {}, mode="code_interpreter", file_id="file_0", filename="report.xlsx"
    )

    assert reply.answer == "12 строк" and reply.artifacts == (artifact,)
    kind, _, instructions, _, file_ids = fake.calls[0]
    assert kind == "ci" and file_ids == ("file_0",)
    assert "report.xlsx" in instructions and "code_interpreter" in instructions


def test_code_interpreter_disabled_raises_400(monkeypatch):
    _use(monkeypatch, _FakeClient(), ci=False)
    with pytest.raises(AIServiceError) as exc:
        generate_answer("Вопрос", {}, mode="code_interpreter", file_id="f")
    assert exc.value.status_code == 400
    assert exc.value.detail == CI_DISABLED_MESSAGE


def test_code_interpreter_missing_file_raises_file_unavailable(monkeypatch):
    openai = pytest.importorskip("openai")
    httpx = pytest.importorskip("httpx")
    err = openai.NotFoundError(
        "no such file",
        response=httpx.Response(404, request=httpx.Request("POST", "https://example")),
        body=None,
    )
    _use(monkeypatch, _FakeClient(error=err))
    with pytest.raises(FileUnavailableError):
        generate_answer("Вопрос", {}, mode="code_interpreter", file_id="gone")


def test_prompt_includes_meta_and_null_handling():
    prompt_without_meta = build_system_prompt({"income": {"revenue": None}})
    assert "null" in prompt_without_meta
    assert "meta.isIncomplete" in prompt_without_meta
    assert "Метаданные анализа" not in prompt_without_meta

    prompt_with_meta = build_system_prompt(
        {
            "income": {"revenue": None},
            "meta": {
                "isIncomplete": True,
                "missingFields": ["revenue"],
                "warnings": ["Отсутствует строка 2110"],
                "period": "2024",
            },
        }
    )
    assert "Метаданные анализа" in prompt_with_meta
    assert '"isIncomplete": true' in prompt_with_meta
    assert "missingFields" in prompt_with_meta


def test_incomplete_reply_without_text_raises_model_error(monkeypatch):
    _use(
        monkeypatch,
        _FakeClient(
            YandexReply("", "resp_inc", incomplete=True, incomplete_reason="max_output_tokens")
        ),
    )
    with pytest.raises(AIModelError) as exc:
        generate_answer("Вопрос", {})
    assert exc.value.status_code == 502
    assert exc.value.detail == INCOMPLETE_EMPTY_MESSAGE


def test_incomplete_reply_with_text_appends_truncation_note(monkeypatch):
    _use(
        monkeypatch,
        _FakeClient(
            YandexReply(
                "Частичный анализ показателей.",
                "resp_inc",
                incomplete=True,
                incomplete_reason="max_output_tokens",
            )
        ),
    )
    reply = generate_answer("Вопрос", {})
    assert reply.answer.startswith("Частичный анализ показателей.")
    assert reply.answer.endswith(INCOMPLETE_TRUNCATED_NOTE)


def test_code_interpreter_prompt_enforces_russian_language():
    prompt = build_code_interpreter_prompt({}, "sample.xlsx")
    assert "строго на русском языке" in prompt
    assert "заголовки, оси, легенды графиков" in prompt
