"""End-to-end integration test against the running server."""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import httpx

BASE = os.getenv("E2E_BASE_URL", "http://127.0.0.1:8000")
EMAIL = os.getenv("E2E_EMAIL", "test@finauditor.com")
PASSWORD = os.getenv("E2E_PASSWORD", "secret123")
FIXTURE_PATH = Path(__file__).resolve().parent / "tests/fixtures/sample_rsbu.xlsx"
POLL_TIMEOUT_SECONDS = float(os.getenv("E2E_POLL_TIMEOUT_SECONDS", "30"))


def _authenticate(client: httpx.Client) -> tuple[dict[str, str], str]:
    """Login as the test user, or register first if running against a clean DB."""
    r = client.post("/api/auth/login", json={"email": EMAIL, "password": PASSWORD})
    if r.status_code != 200:
        r = client.post(
            "/api/auth/register",
            json={
                "name": "E2E Tester",
                "email": EMAIL,
                "password": PASSWORD,
                "confirmPassword": PASSWORD,
            },
        )
        assert r.status_code == 201, f"register failed: {r.status_code} {r.text}"
        print(f"[OK] register -> user={r.json()['user']['email']}")
    else:
        print(f"[OK] login -> user={r.json()['user']['email']}")

    body = r.json()
    return {"Authorization": f"Bearer {body['accessToken']}"}, body["user"]["email"]


def _wait_for_analysis(client: httpx.Client, auth: dict[str, str], doc_id: int) -> dict:
    """Poll document status until processing finishes and return its analysis."""
    deadline = time.monotonic() + POLL_TIMEOUT_SECONDS
    doc_status = "uploaded"
    while time.monotonic() < deadline:
        r = client.get(f"/api/documents/{doc_id}", headers=auth)
        assert r.status_code == 200, f"document status failed: {r.status_code} {r.text}"
        doc_status = r.json()["status"]
        if doc_status in ("completed", "failed"):
            break
        time.sleep(0.5)
    assert doc_status == "completed", f"document did not complete in time: status={doc_status}"

    r = client.get(f"/api/analysis/by-document/{doc_id}", headers=auth)
    assert r.status_code == 200, f"analysis fetch failed: {r.status_code} {r.text}"
    return r.json()


def main() -> int:
    assert FIXTURE_PATH.exists(), f"fixture not found: {FIXTURE_PATH}"
    doc_id: int | None = None

    with httpx.Client(base_url=BASE, timeout=60) as client:
        auth, _ = _authenticate(client)

        try:
            # Upload
            with FIXTURE_PATH.open("rb") as fh:
                r = client.post(
                    "/api/documents/upload",
                    headers=auth,
                    files={"file": (FIXTURE_PATH.name, fh)},
                    data={"template": "RSBU"},
                )
            assert r.status_code in (200, 201), f"upload failed: {r.status_code} {r.text}"
            doc = r.json()["document"]
            doc_id = doc["id"]
            print(
                f"[OK] upload -> docId={doc_id} status={doc['status']} "
                f"analysisId={doc.get('analysisId')}"
            )

            # Poll & fetch analysis
            analysis = _wait_for_analysis(client, auth, doc_id)
            balance = analysis["balanceSheet"]
            ratios = analysis["ratios"]
            income = analysis["incomeStatement"]
            meta = analysis["meta"]
            assert "quickRatio" in ratios, f"quickRatio missing from ratios: {ratios}"
            assert "isIncomplete" in meta, f"meta malformed: {meta}"
            print(
                f"[OK] analysis -> assets={balance['totalAssets']} "
                f"currentAssets={balance['currentAssets']} equity={balance['equity']}"
            )
            print(f"     income   -> revenue={income['revenue']} netProfit={income['netProfit']}")
            print(
                f"     ratios   -> currentRatio={ratios['currentRatio']} "
                f"quickRatio={ratios['quickRatio']} debtToEquity={ratios['debtToEquity']} "
                f"roa={ratios['roa']}% roe={ratios['roe']}%"
            )
            print(
                f"     meta     -> period={meta.get('period')} "
                f"isIncomplete={meta.get('isIncomplete')} "
                f"missing={len(meta.get('missingFields') or [])}"
            )
            print(f"     risks    -> {len(analysis['risks'])} found:")
            for risk in analysis["risks"]:
                print(f"        [{risk['level']}] {risk['title']}")

            # PDF report
            r = client.get(f"/api/analysis/{analysis['id']}/report", headers=auth)
            assert r.status_code == 200, f"PDF failed: {r.status_code} {r.text}"
            assert r.content.startswith(b"%PDF"), "PDF report does not start with %PDF header"
            print(f"[OK] PDF report -> {len(r.content)} bytes, type={r.headers.get('content-type')}")

            # Chat capabilities
            r = client.get("/api/chat/capabilities", headers=auth)
            assert r.status_code == 200, f"chat capabilities failed: {r.status_code} {r.text}"
            caps = r.json()
            assert "codeInterpreter" in caps, f"unexpected capabilities payload: {caps}"
            print(f"[OK] chat capabilities -> codeInterpreter={caps['codeInterpreter']}")

            # Chat with context (503 is expected when Yandex credentials are not configured)
            r = client.post(
                "/api/chat",
                json={"message": "Как изменилась выручка?", "documentId": doc_id},
                headers=auth,
            )
            if r.status_code == 503:
                print(f"[SKIP] chat -> AI не настроен (503): {r.json().get('detail')}")
            else:
                assert r.status_code == 200, f"chat failed: {r.status_code} {r.text}"
                chat = r.json()
                print(f"[OK] chat ({chat.get('mode')}) -> answer='{chat['answer'][:100]}...'")

            # Summary (dashboard)
            r = client.get("/api/analysis/summary", headers=auth)
            assert r.status_code == 200, f"summary failed: {r.status_code} {r.text}"
            summary = r.json()
            print(
                f"[OK] dashboard summary -> docs={summary['totalDocuments']} "
                f"risks={summary['totalRisks']} critical={summary['criticalRisks']}"
            )

            # Documents list
            r = client.get("/api/documents", headers=auth)
            assert r.status_code == 200, f"documents list failed: {r.status_code} {r.text}"
            print(f"[OK] documents list -> {len(r.json())} document(s)")
        finally:
            if doc_id is not None:
                cleanup = client.delete(f"/api/documents/{doc_id}", headers=auth)
                assert cleanup.status_code in (204, 404), (
                    f"cleanup failed: {cleanup.status_code} {cleanup.text}"
                )
                print(f"[OK] cleanup -> deleted docId={doc_id}")

    print("\n=== ALL END-TO-END TESTS PASSED ===")
    return 0


if __name__ == "__main__":
    sys.exit(main())
