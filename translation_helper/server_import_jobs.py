"""Lesson audio-import job persistence and background runner."""

from __future__ import annotations

import datetime
import json
import os
import re
import uuid
from typing import Any, Callable

import audio_importer


def safe_job_id(job_id: str) -> str:
    return re.sub(r"[^a-zA-Z0-9_-]", "", job_id)


def job_path(jobs_dir: str, job_id: str) -> str:
    return os.path.join(jobs_dir, f"{safe_job_id(job_id)}.json")


def write_job(jobs_dir: str, job_id: str, data: dict) -> None:
    path = job_path(jobs_dir, job_id)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def read_import_status(jobs_dir: str, job_id: str) -> dict | None:
    path = job_path(jobs_dir, job_id)
    if not os.path.isfile(path):
        return None
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def lesson_job_payload(
    *,
    job_id: str,
    status: str,
    created_at: str,
    progress_message: str,
    topic: str,
    lesson_id: str | None = None,
    error: str | None = None,
    plida_scenario_seed: dict | None = None,
    diagnostic: dict | None = None,
) -> dict:
    payload: dict[str, Any] = {
        "job_id": job_id,
        "status": status,
        "created_at": created_at,
        "progress_message": progress_message,
        "topic": topic,
    }
    if lesson_id:
        payload["lesson_id"] = lesson_id
    if error:
        payload["error"] = error
    if plida_scenario_seed:
        payload["plida_scenario_seed"] = plida_scenario_seed
    if diagnostic:
        payload["diagnostic"] = diagnostic
    return payload


def create_import_job(jobs_dir: str, metadata: dict) -> tuple[str, str]:
    job_id = str(uuid.uuid4())
    created_at = datetime.datetime.now(datetime.timezone.utc).isoformat()
    write_job(
        jobs_dir,
        job_id,
        lesson_job_payload(
            job_id=job_id,
            status="pending",
            created_at=created_at,
            progress_message="Audio import queued...",
            topic=metadata["title"],
        ),
    )
    return job_id, created_at


def run_audio_import(
    *,
    job_id: str,
    metadata: dict,
    audio_bytes: bytes | None,
    filename: str,
    mime_type: str,
    created_at: str,
    jobs_dir: str,
    lessons_dir: str,
    generation_diagnostic: Callable[[str, Exception], dict],
    logger: Any,
    audio_importer_module: Any = audio_importer,
) -> None:
    """Background job: fetch/transcribe imported audio and publish a lesson."""
    last_status = "pending"

    def update_status(status: str, message: str, lesson_id: str | None = None) -> None:
        nonlocal last_status
        last_status = status
        write_job(
            jobs_dir,
            job_id,
            lesson_job_payload(
                job_id=job_id,
                status=status,
                created_at=created_at,
                progress_message=message,
                topic=metadata["title"],
                lesson_id=lesson_id,
            ),
        )

    try:
        if audio_bytes is None:
            update_status("fetching", "Fetching podcast audio...")
            audio_bytes, filename, mime_type = audio_importer_module.fetch_audio_from_url(
                metadata.get("source_url", "")
            )
        lesson_id = audio_importer_module.import_audio_lesson(
            audio_bytes=audio_bytes,
            filename=filename,
            mime_type=mime_type,
            metadata=metadata,
            lessons_dir=lessons_dir,
            update_status=update_status,
        )
        update_status("complete", "Imported lesson created.", lesson_id=lesson_id)
    except audio_importer_module.AudioImportError as e:
        logger.warning("Audio import failed for job %s: %s", job_id, e)
        write_job(
            jobs_dir,
            job_id,
            lesson_job_payload(
                job_id=job_id,
                status="error",
                created_at=created_at,
                progress_message="Audio import failed",
                topic=metadata.get("title", "Audio import"),
                error=str(e),
                diagnostic=generation_diagnostic(last_status, e),
            ),
        )
    except Exception as e:
        logger.error("Audio import failed for job %s: %s", job_id, e, exc_info=True)
        write_job(
            jobs_dir,
            job_id,
            lesson_job_payload(
                job_id=job_id,
                status="error",
                created_at=created_at,
                progress_message="Audio import failed",
                topic=metadata.get("title", "Audio import"),
                error=audio_importer_module.PUBLIC_IMPORT_ERROR,
                diagnostic=generation_diagnostic(last_status, e),
            ),
        )
