#!/usr/bin/env python3
"""
Push lessons to the remote Fly.io server for mobile app delivery.

Reads from the same lessons/202*-*/output/run_*/ structure as bundle_lessons.py
and uploads each lesson via POST /lessons (multipart: metadata JSON + audio file).

Usage:
    python scripts/push_lessons.py                          # Push all lessons
    python scripts/push_lessons.py --lesson 2025-12-17_treno  # Push single lesson
    python scripts/push_lessons.py --server http://localhost:8080  # Custom server
"""

import argparse
import json
import logging
import re
import sys
from pathlib import Path

import requests
from dotenv import load_dotenv
import os

PROJECT_ROOT = Path(__file__).resolve().parent.parent
LESSONS_DIR = PROJECT_ROOT / "lessons"
DEFAULT_SERVER = "http://localhost:8080"


def setup_logging(debug: bool = False):
    """Configure logging for CLI execution."""
    root_logger = logging.getLogger()
    if root_logger.handlers:
        for handler in root_logger.handlers:
            root_logger.removeHandler(handler)

    level = logging.DEBUG if debug else logging.INFO
    root_logger.setLevel(level)

    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(level)
    console_handler.setFormatter(
        logging.Formatter(
            "%(asctime)s - %(name)s - %(levelname)s - %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )
    )
    root_logger.addHandler(console_handler)


def find_lesson_dirs(lesson_filter: str | None = None) -> list[Path]:
    """Find lesson directories matching the filter."""
    if lesson_filter:
        target = LESSONS_DIR / lesson_filter
        if target.is_dir():
            return [target]
        logging.error(f"Lesson directory not found: {target}")
        return []
    return sorted(LESSONS_DIR.glob("202*-*"))


def build_metadata(lesson_dir: Path, run_dir: Path) -> dict | None:
    """Build lesson metadata dict from lesson files."""
    captions_file = run_dir / "captions.srt"
    exercises_file = run_dir / "exercises.md"
    answers_file = run_dir / "answers.md"

    if not all(f.exists() for f in [captions_file, exercises_file, answers_file]):
        logging.warning(f"Skipping {lesson_dir.name} - missing metadata files")
        return None

    lesson_name = (
        re.sub(r"^\d{4}-\d{2}-\d{2}_", "", lesson_dir.name)
        .replace("-", " ")
        .title()
    )

    return {
        "id": lesson_dir.name,
        "title": lesson_name,
        "captions": captions_file.read_text(encoding="utf-8"),
        "exercises": exercises_file.read_text(encoding="utf-8"),
        "answers": answers_file.read_text(encoding="utf-8"),
    }


def push_lesson(server: str, api_key: str, metadata: dict, audio_path: Path) -> bool:
    """Upload a single lesson to the server. Returns True on success."""
    url = f"{server.rstrip('/')}/lessons"
    logging.debug(f"Uploading to {url}")

    with open(audio_path, "rb") as audio_file:
        resp = requests.post(
            url,
            data={"metadata": json.dumps(metadata, ensure_ascii=False)},
            files={"audio": ("audio.mp3", audio_file, "audio/mpeg")},
            headers={"X-API-Key": api_key},
            timeout=120,
        )

    if resp.status_code == 200:
        return True

    logging.error(
        f"Failed to push {metadata['id']}: {resp.status_code} {resp.text}"
    )
    return False


def main():
    parser = argparse.ArgumentParser(
        description="Push lessons to remote server for mobile app delivery"
    )
    parser.add_argument(
        "--lesson",
        help="Push a single lesson by directory name (e.g. 2025-12-17_treno)",
    )
    parser.add_argument(
        "--server",
        default=DEFAULT_SERVER,
        help=f"Server URL (default: {DEFAULT_SERVER})",
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="Enable debug mode with verbose output",
    )
    args = parser.parse_args()

    if args.debug:
        print("Debug mode enabled")
        setup_logging(debug=True)
    else:
        setup_logging(debug=False)

    load_dotenv(PROJECT_ROOT / ".env")
    api_key = os.environ.get("ANDIAMO_SERVER_PASSCODE") or os.environ.get("LESSON_API_KEY", "")
    if not api_key:
        logging.error("ANDIAMO_SERVER_PASSCODE not found in .env")
        sys.exit(1)

    lesson_dirs = find_lesson_dirs(args.lesson)
    if not lesson_dirs:
        logging.error("No lesson directories found")
        sys.exit(1)

    pushed = 0
    skipped = 0

    for lesson_dir in lesson_dirs:
        run_dirs = list((lesson_dir / "output").glob("run_*"))
        if not run_dirs:
            logging.warning(f"Skipping {lesson_dir.name} - no output/run_* directory")
            skipped += 1
            continue

        run_dir = run_dirs[0]
        audio_file = run_dir / "audio.mp3"
        if not audio_file.exists():
            logging.warning(f"Skipping {lesson_dir.name} - no audio.mp3")
            skipped += 1
            continue

        metadata = build_metadata(lesson_dir, run_dir)
        if not metadata:
            skipped += 1
            continue

        logging.info(f"Pushing: {metadata['title']} ({metadata['id']})")
        if push_lesson(args.server, api_key, metadata, audio_file):
            pushed += 1
            logging.info(f"  Pushed: {metadata['title']}")
        else:
            skipped += 1

    print(f"\nPushed {pushed} lessons ({skipped} skipped)")


if __name__ == "__main__":
    main()
