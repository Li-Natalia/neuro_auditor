"""Document-related background tasks (async file processing).

Runs synchronously inside the Celery worker (separate process), so it uses a
sync DB session and the sync database URL.
"""
from __future__ import annotations

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.document import Document, DocumentStatus
from app.services.analysis_service import analyze_workbook, store_analysis
from app.tasks.celery_app import celery_app

_sync_engine = create_engine(settings.DATABASE_URL_SYNC, pool_pre_ping=True, future=True)


def _sync_session() -> Session:
    return Session(_sync_engine)


@celery_app.task(name="process_document", bind=True)
def process_document_task(self, document_id: int):
    """Parse an uploaded document and store the analysis + risks."""
    with _sync_session() as db:
        doc = db.get(Document, document_id)
        if not doc:
            return {"status": "not_found"}

        doc.status = DocumentStatus.processing
        doc.processing_progress = 10.0
        db.commit()

        try:
            result = analyze_workbook(doc.file_path)
            doc.processing_progress = 75.0
            db.commit()

            analysis = store_analysis(db, doc, result)
            db.commit()
            return {"status": "completed", "analysis_id": analysis.id}
        except Exception as exc:  # noqa: BLE001
            # The failure may have left the transaction in a broken state; roll
            # back before touching the session, then re-load the row to mark it
            # failed (otherwise db.commit() would raise PendingRollbackError and
            # the document would stay stuck in "processing").
            db.rollback()
            doc = db.get(Document, document_id)
            if doc:
                doc.status = DocumentStatus.failed
                doc.error_message = str(exc)
                doc.processing_progress = 0.0
                db.commit()
            return {"status": "failed", "error": str(exc)}
