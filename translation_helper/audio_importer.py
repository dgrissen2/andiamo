"""Import third-party Italian audio as Andiamo lessons."""

from __future__ import annotations

import datetime
import html
import ipaddress
import json
import math
import os
import re
import socket
import subprocess
import tempfile
import uuid
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urljoin, urlparse
from xml.etree import ElementTree

import lesson_quiz_generator
import requests
from lesson_audio_sync import (
    MAX_DIALOGUE_LINES,
    CaptionCue,
    build_srt_from_cues,
    probe_audio_duration_ms,
)
from lesson_publisher import finalize_lesson
from openai import OpenAI

PUBLIC_IMPORT_ERROR = "Audio import failed. Please try again."
DIARIZATION_UNAVAILABLE_ERROR = (
    "Speaker separation is not configured yet. Import as one voice for now."
)
MAX_IMPORT_AUDIO_BYTES = 25 * 1024 * 1024
MAX_IMPORT_DURATION_MS = 30 * 60 * 1000
MAX_REMOTE_DESCRIPTOR_BYTES = 2 * 1024 * 1024
MAX_REMOTE_REDIRECTS = 5
SUPPORTED_EXTENSIONS = {".mp3", ".m4a", ".mp4", ".wav", ".aac"}
SUPPORTED_MIME_PREFIXES = ("audio/",)
SUPPORTED_MIME_TYPES = {"video/mp4", "application/octet-stream"}
REMOTE_DESCRIPTOR_MIME_TYPES = {
    "application/rss+xml",
    "application/xml",
    "text/xml",
    "text/html",
}
TRANSCRIPTION_MODEL = os.environ.get("AUDIO_IMPORT_TRANSCRIPTION_MODEL", "whisper-1")


class AudioImportError(ValueError):
    """Safe import error suitable for job status payloads."""


def normalize_import_metadata(raw_metadata: str | None) -> dict[str, Any]:
    if not raw_metadata:
        raise AudioImportError("metadata field is required")
    try:
        metadata = json.loads(raw_metadata)
    except json.JSONDecodeError as exc:
        raise AudioImportError("metadata must be valid JSON") from exc
    if not isinstance(metadata, dict):
        raise AudioImportError("metadata must be an object")

    title = _clean_string(metadata.get("title"), max_chars=120)
    if not title:
        raise AudioImportError("title is required")
    source_label = _clean_string(metadata.get("source_label"), max_chars=120)
    source_url = _clean_string(metadata.get("source_url"), max_chars=2000)
    level_instructions = _clean_string(metadata.get("level_instructions"), max_chars=1000)
    speaker_count = _normalize_speaker_count(metadata.get("speaker_count", 1))
    quiz_tenses = _normalize_string_list(metadata.get("quiz_tenses"), max_items=12)
    publish_mode = metadata.get("publish_mode") or "original_audio"
    if publish_mode != "original_audio":
        raise AudioImportError("publish_mode must be original_audio")

    return {
        "title": title,
        "source_label": source_label,
        "source_url": source_url,
        "level_instructions": level_instructions,
        "speaker_count": speaker_count,
        "quiz_tenses": quiz_tenses,
        "publish_mode": publish_mode,
        "diarization_required": bool(
            metadata.get("diarization_required", speaker_count != 1)
        ),
    }


def import_audio_lesson(
    *,
    audio_bytes: bytes,
    filename: str,
    mime_type: str,
    metadata: dict[str, Any],
    lessons_dir: str,
    transcribe_fn: Callable[[Path], dict[str, Any]] | None = None,
    quiz_fn: Callable[[str, list[dict[str, Any]], list[str]], dict[str, Any]] | None = None,
    update_status: Callable[[str, str], None] | None = None,
) -> str:
    """Validate, transcribe, quiz, and publish a single imported audio lesson."""
    _update(update_status, "validating", "Validating uploaded audio...")
    _validate_audio_upload(audio_bytes, filename, mime_type)
    _require_supported_speaker_mode(metadata)

    extension = _extension_for_upload(filename, mime_type)
    _update(update_status, "validating", "Normalizing audio for playback...")
    mp3_bytes = normalize_audio_to_mp3(audio_bytes, extension)
    if len(mp3_bytes) > MAX_IMPORT_AUDIO_BYTES:
        raise AudioImportError("audio is too large after normalization")

    audio_duration_ms = probe_audio_duration_ms(mp3_bytes)
    if audio_duration_ms > MAX_IMPORT_DURATION_MS:
        raise AudioImportError("audio is too long for import")

    transcribe_path = _write_temp_audio(mp3_bytes, ".mp3")
    try:
        _update(update_status, "transcribing", "Transcribing Italian audio...")
        transcript = (transcribe_fn or transcribe_with_openai)(transcribe_path)
    finally:
        transcribe_path.unlink(missing_ok=True)
    _update(update_status, "segmenting", "Building lesson captions...")
    dialogue, cues = _dialogue_and_cues_from_transcript(transcript, audio_duration_ms)
    captions = build_srt_from_cues(cues)
    title = metadata["title"]
    _update(update_status, "generating_quiz", "Generating lesson quiz...")
    quiz_payload = (quiz_fn or lesson_quiz_generator.generate_quiz)(
        title,
        dialogue,
        metadata.get("quiz_tenses") or [],
    )
    if not isinstance(quiz_payload, dict) or not quiz_payload.get("schema_version"):
        raise AudioImportError("quiz generation returned an invalid payload")

    lesson_id = _new_lesson_id(title)
    _update(update_status, "publishing", "Publishing imported lesson...")
    finalize_lesson(
        lessons_dir=lessons_dir,
        lesson_id=lesson_id,
        title=title,
        audio_bytes=mp3_bytes,
        captions=captions,
        dialogue=dialogue,
        cues=cues,
        tts_request_manifest={"source": "audio_import", "publish_mode": "original_audio"},
        exercises="",
        answers="",
        extra_metadata={
            "topic": title,
            "source": "audio_import",
            "source_label": metadata.get("source_label", ""),
            "source_url": metadata.get("source_url", ""),
            "speaker_count": 1,
            "requested_speaker_count": metadata.get("speaker_count", 1),
            "publish_mode": "original_audio",
            "created_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        },
        quiz_payload=quiz_payload,
    )
    return lesson_id


def _update(
    update_status: Callable[[str, str], None] | None,
    status: str,
    message: str,
) -> None:
    if update_status:
        update_status(status, message)


def transcribe_with_openai(audio_path: Path) -> dict[str, Any]:
    if not os.environ.get("OPENAI_API_KEY"):
        raise AudioImportError("transcription is not configured")
    if TRANSCRIPTION_MODEL != "whisper-1":
        raise AudioImportError("audio import transcription model must be whisper-1")
    client = OpenAI()
    with open(audio_path, "rb") as audio_file:
        response = client.audio.transcriptions.create(
            model=TRANSCRIPTION_MODEL,
            file=audio_file,
            language="it",
            response_format="verbose_json",
            timestamp_granularities=["segment"],
        )
    if hasattr(response, "model_dump"):
        return response.model_dump()
    if isinstance(response, dict):
        return response
    return {"text": getattr(response, "text", ""), "segments": getattr(response, "segments", [])}


def fetch_audio_from_url(source_url: str, *, depth: int = 0) -> tuple[bytes, str, str]:
    """Fetch a bounded direct audio URL or first podcast RSS audio enclosure."""
    if depth > 1:
        raise AudioImportError("podcast link did not point to audio")
    response = _request_public_url(source_url)
    try:
        content_type = _response_content_type(response)
        filename = _filename_from_url(response.url, content_type)
        if _is_supported_audio_reference(filename, content_type):
            return _read_limited_response(response, MAX_IMPORT_AUDIO_BYTES), filename, content_type
        if content_type in REMOTE_DESCRIPTOR_MIME_TYPES:
            descriptor = _read_limited_response(response, MAX_REMOTE_DESCRIPTOR_BYTES)
            audio_url = _extract_audio_url(descriptor.decode("utf-8", errors="replace"), response.url)
            if audio_url:
                return fetch_audio_from_url(audio_url, depth=depth + 1)
        raise AudioImportError("podcast link did not point to audio")
    finally:
        response.close()


def _request_public_url(source_url: str) -> requests.Response:
    url = _validate_public_url(source_url)
    for _ in range(MAX_REMOTE_REDIRECTS + 1):
        response = requests.get(
            url,
            stream=True,
            timeout=(5, 30),
            allow_redirects=False,
            headers={"User-Agent": "AndiamoAudioImport/1.0"},
        )
        if response.is_redirect or response.is_permanent_redirect:
            location = response.headers.get("Location", "")
            response.close()
            if not location:
                raise AudioImportError("podcast link is not reachable")
            url = _validate_public_url(urljoin(url, location))
            continue
        if response.status_code >= 400:
            response.close()
            raise AudioImportError("podcast link is not reachable")
        _validate_public_url(response.url)
        return response
    raise AudioImportError("podcast link has too many redirects")


def _validate_public_url(source_url: str) -> str:
    parsed = urlparse(source_url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise AudioImportError("podcast link must be an http or https URL")
    hostname = parsed.hostname
    if hostname.lower() in {"localhost", "localhost.localdomain"}:
        raise AudioImportError("podcast link host is not allowed")
    try:
        addresses = socket.getaddrinfo(hostname, None)
    except socket.gaierror as exc:
        raise AudioImportError("podcast link is not reachable") from exc
    for family, _type, _proto, _canonname, sockaddr in addresses:
        if family not in {socket.AF_INET, socket.AF_INET6}:
            continue
        ip = ipaddress.ip_address(sockaddr[0])
        if (
            ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_reserved
            or ip.is_multicast
            or ip.is_unspecified
        ):
            raise AudioImportError("podcast link host is not allowed")
    return source_url


def _read_limited_response(response: requests.Response, max_bytes: int) -> bytes:
    content_length = response.headers.get("Content-Length")
    if content_length and content_length.isdigit() and int(content_length) > max_bytes:
        raise AudioImportError("podcast link is too large")
    chunks: list[bytes] = []
    total = 0
    for chunk in response.iter_content(chunk_size=64 * 1024):
        if not chunk:
            continue
        total += len(chunk)
        if total > max_bytes:
            raise AudioImportError("podcast link is too large")
        chunks.append(chunk)
    return b"".join(chunks)


def _extract_audio_url(document: str, base_url: str) -> str:
    rss_url = _extract_rss_enclosure_url(document)
    if rss_url:
        return urljoin(base_url, rss_url)
    for pattern in (
        r'<meta[^>]+property=["\']og:audio(?::url)?["\'][^>]+content=["\']([^"\']+)["\']',
        r'<audio[^>]+src=["\']([^"\']+)["\']',
        r'<source[^>]+src=["\']([^"\']+)["\'][^>]+type=["\']audio/[^"\']+["\']',
    ):
        match = re.search(pattern, document, flags=re.IGNORECASE)
        if match:
            return urljoin(base_url, html.unescape(match.group(1)))
    anchor_url = _extract_anchor_audio_url(document)
    if anchor_url:
        return urljoin(base_url, anchor_url)
    return ""


def _extract_anchor_audio_url(document: str) -> str:
    anchor_tags = re.findall(r"<a\b[^>]*>", document, flags=re.IGNORECASE)
    audio_candidates: list[tuple[bool, str]] = []
    for tag in anchor_tags:
        href_match = re.search(r'\bhref=["\']([^"\']+)["\']', tag, flags=re.IGNORECASE)
        if not href_match:
            continue
        href = html.unescape(href_match.group(1))
        if _is_supported_audio_reference(href, ""):
            audio_candidates.append(("download" in tag.lower(), href))
    audio_candidates.sort(key=lambda item: item[0], reverse=True)
    return audio_candidates[0][1] if audio_candidates else ""


def _extract_rss_enclosure_url(document: str) -> str:
    try:
        root = ElementTree.fromstring(document)
    except ElementTree.ParseError:
        return ""
    for element in root.iter():
        tag = element.tag.rsplit("}", 1)[-1].lower()
        if tag not in {"enclosure", "content"}:
            continue
        url = element.attrib.get("url", "")
        mime_type = (element.attrib.get("type") or "").lower()
        if url and (mime_type.startswith("audio/") or _is_supported_audio_reference(url, mime_type)):
            return url
    return ""


def _response_content_type(response: requests.Response) -> str:
    return response.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()


def _is_supported_audio_reference(filename: str, mime_type: str) -> bool:
    return (
        mime_type.startswith(SUPPORTED_MIME_PREFIXES)
        or mime_type in SUPPORTED_MIME_TYPES
        or Path(urlparse(filename).path or filename).suffix.lower() in SUPPORTED_EXTENSIONS
    )


def _filename_from_url(url: str, mime_type: str) -> str:
    name = Path(urlparse(url).path).name
    if name:
        return name
    if mime_type in {"audio/mp4", "video/mp4", "audio/x-m4a"}:
        return "podcast.m4a"
    if mime_type in {"audio/wav", "audio/x-wav"}:
        return "podcast.wav"
    return "podcast.mp3"


def normalize_audio_to_mp3(audio_bytes: bytes, extension: str) -> bytes:
    """Transcode any supported uploaded audio to MP3 for mobile playback."""
    input_path = _write_temp_audio(audio_bytes, extension)
    output_fd, output_name = tempfile.mkstemp(suffix=".mp3")
    os.close(output_fd)
    output_path = Path(output_name)
    try:
        cmd = [
            "ffmpeg",
            "-y",
            "-i",
            str(input_path),
            "-vn",
            "-acodec",
            "libmp3lame",
            "-b:a",
            "96k",
            str(output_path),
        ]
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        if result.returncode != 0:
            raise AudioImportError("unsupported or unreadable audio file")
        return output_path.read_bytes()
    except subprocess.TimeoutExpired as exc:
        raise AudioImportError("audio normalization timed out") from exc
    finally:
        input_path.unlink(missing_ok=True)
        output_path.unlink(missing_ok=True)


def _validate_audio_upload(audio_bytes: bytes, filename: str, mime_type: str) -> None:
    if not audio_bytes:
        raise AudioImportError("audio file is required")
    if len(audio_bytes) > MAX_IMPORT_AUDIO_BYTES:
        raise AudioImportError("audio file is too large")
    extension = _extension_for_upload(filename, mime_type)
    if extension not in SUPPORTED_EXTENSIONS:
        raise AudioImportError("unsupported audio file type")
    if mime_type and not (
        mime_type.startswith(SUPPORTED_MIME_PREFIXES) or mime_type in SUPPORTED_MIME_TYPES
    ):
        raise AudioImportError("unsupported audio content type")


def _require_supported_speaker_mode(metadata: dict[str, Any]) -> None:
    speaker_count = metadata.get("speaker_count", 1)
    if speaker_count == 1:
        return
    if os.environ.get("AUDIO_IMPORT_DIARIZATION_PROVIDER"):
        raise AudioImportError("configured diarization provider is not implemented yet")
    raise AudioImportError(DIARIZATION_UNAVAILABLE_ERROR)


def _dialogue_and_cues_from_transcript(
    transcript: dict[str, Any],
    audio_duration_ms: int,
) -> tuple[list[dict[str, Any]], list[CaptionCue]]:
    segments = transcript.get("segments") if isinstance(transcript, dict) else None
    text = _clean_string(transcript.get("text"), max_chars=20_000) if isinstance(transcript, dict) else ""
    if not segments:
        if not text:
            raise AudioImportError("transcription returned no Italian text")
        segments = [{"start": 0, "end": audio_duration_ms / 1000, "text": text}]

    dialogue: list[dict[str, Any]] = []
    cues: list[CaptionCue] = []
    previous_end = 0
    for segment in segments:
        if previous_end >= audio_duration_ms:
            break
        if not isinstance(segment, dict):
            continue
        raw_text = _clean_string(segment.get("text"), max_chars=20_000)
        if not raw_text:
            continue
        start_ms = _segment_seconds_to_ms(segment.get("start"), default=previous_end)
        end_ms = _segment_seconds_to_ms(segment.get("end"), default=start_ms + 1000)
        if start_ms >= audio_duration_ms:
            continue
        start_ms = max(previous_end, min(start_ms, audio_duration_ms - 1))
        end_ms = max(start_ms + 1, min(end_ms, audio_duration_ms))
        chunks = _split_caption_text(raw_text)
        span = max(1, end_ms - start_ms)
        chunk_ms = max(1, span // len(chunks))
        for chunk_index, chunk in enumerate(chunks):
            if previous_end >= audio_duration_ms:
                break
            line_number = len(dialogue) + 1
            if line_number > MAX_DIALOGUE_LINES:
                raise AudioImportError("transcription has too many caption lines")
            chunk_start = previous_end if previous_end > start_ms else start_ms
            chunk_end = min(audio_duration_ms, chunk_start + chunk_ms)
            if chunk_index == len(chunks) - 1:
                chunk_end = end_ms
            if chunk_end <= chunk_start:
                chunk_end = min(audio_duration_ms, chunk_start + 1)
            line_id = f"line_{line_number:03d}"
            dialogue.append(
                {
                    "line_id": line_id,
                    "speaker": "Narrator",
                    "text": chunk,
                    "display_text": chunk,
                    "spoken_text": chunk,
                }
            )
            cues.append(
                CaptionCue(
                    index=line_number,
                    line_id=line_id,
                    dialogue_input_index=line_number - 1,
                    start_ms=chunk_start,
                    end_ms=chunk_end,
                    text=f"Narrator: {chunk}",
                )
            )
            previous_end = chunk_end

    if not dialogue or not cues:
        raise AudioImportError("transcription returned no Italian text")
    if cues[-1].start_ms >= audio_duration_ms:
        raise AudioImportError("transcription timing exceeds audio duration")
    cues[-1] = CaptionCue(
        index=cues[-1].index,
        line_id=cues[-1].line_id,
        dialogue_input_index=cues[-1].dialogue_input_index,
        start_ms=cues[-1].start_ms,
        end_ms=audio_duration_ms,
        text=cues[-1].text,
    )
    return dialogue, cues


def _split_caption_text(text: str, max_chars: int = 420) -> list[str]:
    text = _collapse_spaces(text)
    if len(text) <= max_chars:
        return [text]
    sentences = [part.strip() for part in re.split(r"(?<=[.!?])\s+", text) if part.strip()]
    chunks: list[str] = []
    current = ""
    for sentence in sentences or [text]:
        sentence_parts = _split_long_text(sentence, max_chars)
        for sentence_part in sentence_parts:
            if current and len(current) + 1 + len(sentence_part) > max_chars:
                chunks.append(current)
                current = sentence_part
            else:
                current = f"{current} {sentence_part}".strip()
    if current:
        chunks.append(current)
    return chunks


def _split_long_text(text: str, max_chars: int) -> list[str]:
    parts: list[str] = []
    remaining = text.strip()
    while len(remaining) > max_chars:
        split_at = remaining.rfind(" ", 0, max_chars + 1)
        if split_at <= 0:
            split_at = max_chars
        parts.append(remaining[:split_at].strip())
        remaining = remaining[split_at:].strip()
    if remaining:
        parts.append(remaining)
    return parts


def _segment_seconds_to_ms(value: Any, *, default: int) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return default
    return round(value * 1000)


def _new_lesson_id(title: str) -> str:
    today = datetime.date.today().isoformat()
    slug = re.sub(r"[^a-z0-9\s-]", "", title.lower())
    slug = re.sub(r"[-\s]+", "-", slug).strip("-")[:50] or "audio-import"
    return f"{today}_{slug}-{uuid.uuid4().hex[:6]}"


def _normalize_speaker_count(value: Any) -> int | str:
    if value == "auto":
        return "auto"
    if isinstance(value, bool) or not isinstance(value, int):
        raise AudioImportError("speaker_count must be an integer 1-8 or auto")
    if value < 1 or value > 8:
        raise AudioImportError("speaker_count must be between 1 and 8")
    return value


def _normalize_string_list(value: Any, *, max_items: int) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise AudioImportError("quiz_tenses must be a list")
    return [_clean_string(item, max_chars=80) for item in value[:max_items] if _clean_string(item)]


def _extension_for_upload(filename: str, mime_type: str) -> str:
    extension = Path(filename or "").suffix.lower()
    if extension:
        return extension
    if mime_type in ("audio/mpeg", "audio/mp3"):
        return ".mp3"
    if mime_type in ("audio/mp4", "video/mp4", "audio/x-m4a"):
        return ".m4a"
    if mime_type in ("audio/wav", "audio/x-wav"):
        return ".wav"
    if mime_type == "audio/aac":
        return ".aac"
    return ""


def _write_temp_audio(audio_bytes: bytes, extension: str) -> Path:
    with tempfile.NamedTemporaryFile(suffix=extension, delete=False) as f:
        f.write(audio_bytes)
        return Path(f.name)


def _clean_string(value: Any, max_chars: int | None = None) -> str:
    if not isinstance(value, str):
        return ""
    value = _collapse_spaces(value)
    return value[:max_chars] if max_chars else value


def _collapse_spaces(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip()
