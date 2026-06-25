#!/usr/bin/env python3
"""
Generate PLIDA-style listening practice audio locally (two speakers).

This script is fully local:
- Dialogue generation: Ollama (local LLM)
- Speech synthesis: macOS `say` (two different system voices)
- Stitching/encoding: ffmpeg (local)

Outputs a folder with:
- `script.json`: machine-readable dialogue structure
- `script.txt`: human-readable script
- `audio.mp3`: combined listening audio (two speakers + small pauses)

Notes:
- Install `ffmpeg` via Homebrew if you want MP3 output.
- Install/download additional Italian voices in macOS (System Settings → Accessibility → Spoken Content).

Usage:
  python generate_plida_listening_audio.py --help
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

import requests
from dotenv import load_dotenv


load_dotenv()

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Turn:
    """A single speaking turn in a dialogue."""

    speaker: str  # "A" or "B"
    text: str


@dataclass(frozen=True)
class Dialogue:
    """A short dialogue and its question."""

    title: str
    turns: List[Turn]
    question: str


def _slugify_filename(value: str) -> str:
    """Convert an arbitrary string into a safe filename fragment."""
    value = value.strip()
    value = re.sub(r"\s+", "_", value)
    value = re.sub(r"[^A-Za-z0-9._-]+", "", value)
    return value or "output"


def _require_binary(name: str) -> str:
    """Return full path to a required binary, raising with a clear message if missing."""
    path = shutil.which(name)
    if not path:
        raise RuntimeError(
            f"Required program '{name}' not found on PATH. "
            f"Install it and try again. (On macOS: `brew install {name}` for many tools.)"
        )
    return path


def _extract_json_object(text: str) -> Dict[str, Any]:
    """Extract the first JSON object from an LLM response.

    Args:
        text: Raw LLM response.

    Returns:
        Parsed JSON object.

    Raises:
        ValueError: If no JSON can be extracted/parsed.
    """
    match = re.search(r"\{[\s\S]*\}", text)
    if not match:
        raise ValueError("No JSON object found in model output.")
    raw = match.group(0)
    return json.loads(raw)


def _ollama_generate(base_url: str, model: str, prompt: str, timeout_s: int, debug: bool) -> str:
    """Call Ollama /api/generate and return the response text."""
    payload = {
        "model": model,
        "prompt": prompt,
        "stream": False,
    }
    if debug:
        logger.debug("Ollama request payload: %s", json.dumps(payload, indent=2))
    resp = requests.post(f"{base_url}/api/generate", json=payload, timeout=timeout_s)
    resp.raise_for_status()
    data = resp.json()
    out = (data.get("response") or "").strip()
    if not out:
        raise RuntimeError("Ollama returned an empty response.")
    return out


def _parse_dialogues(obj: Dict[str, Any]) -> List[Dialogue]:
    """Parse validated dialogue JSON into Dialogue objects."""
    dialogues_raw = obj.get("dialogues")
    if not isinstance(dialogues_raw, list) or not dialogues_raw:
        raise ValueError("JSON must contain a non-empty 'dialogues' list.")

    dialogues: List[Dialogue] = []
    for i, d in enumerate(dialogues_raw, start=1):
        if not isinstance(d, dict):
            raise ValueError(f"Dialogue #{i} must be an object.")
        title = str(d.get("title") or f"Dialogo {i}").strip()
        question = str(d.get("question") or "").strip()
        turns_raw = d.get("turns")
        if not question:
            raise ValueError(f"Dialogue '{title}' is missing 'question'.")
        if not isinstance(turns_raw, list) or not turns_raw:
            raise ValueError(f"Dialogue '{title}' must have a non-empty 'turns' list.")

        turns: List[Turn] = []
        for t in turns_raw:
            if not isinstance(t, dict):
                raise ValueError(f"Dialogue '{title}' turn must be an object.")
            speaker = str(t.get("speaker") or "").strip().upper()
            text = str(t.get("text") or "").strip()
            if speaker not in {"A", "B"}:
                raise ValueError(f"Dialogue '{title}' has invalid speaker '{speaker}'. Use 'A' or 'B'.")
            if not text:
                raise ValueError(f"Dialogue '{title}' has an empty turn text.")
            turns.append(Turn(speaker=speaker, text=text))

        dialogues.append(Dialogue(title=title, turns=turns, question=question))
    return dialogues


def _render_script_txt(dialogues: List[Dialogue]) -> str:
    """Render a human-readable script."""
    lines: List[str] = []
    for idx, d in enumerate(dialogues, start=1):
        lines.append(f"DIALOGO {idx}: {d.title}")
        for turn in d.turns:
            lines.append(f"{turn.speaker}: {turn.text}")
        lines.append(f"DOMANDA: {d.question}")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def _say_to_aiff(voice: str, text: str, out_file: Path) -> None:
    """Synthesize speech using macOS `say` into an AIFF file."""
    out_file.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["say", "-v", voice, "-o", str(out_file), text],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def _make_silence(ffmpeg_path: str, duration_s: float, out_file: Path) -> None:
    """Create a silence AIFF file of a given duration."""
    out_file.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            ffmpeg_path,
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"anullsrc=channel_layout=mono:sample_rate=44100",
            "-t",
            f"{duration_s:.3f}",
            str(out_file),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def _concat_to_mp3(ffmpeg_path: str, parts: List[Path], out_mp3: Path) -> None:
    """Concatenate audio parts and encode to MP3 using ffmpeg concat demuxer."""
    out_mp3.parent.mkdir(parents=True, exist_ok=True)
    list_file = out_mp3.parent / "concat_list.txt"
    # ffmpeg concat demuxer expects: file '...'
    content = "\n".join([f"file '{p.as_posix()}'" for p in parts]) + "\n"
    list_file.write_text(content, encoding="utf-8")

    subprocess.run(
        [
            ffmpeg_path,
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(list_file),
            "-ac",
            "1",
            "-ar",
            "44100",
            "-codec:a",
            "libmp3lame",
            "-q:a",
            "3",
            str(out_mp3),
        ],
        check=True,
    )


def build_prompt(num_dialogues: int, level: str, topics: List[str]) -> str:
    """Build an LLM prompt that forces clean JSON output."""
    topics_str = ", ".join(topics) if topics else "quotidiano (trasporti, negozi, casa, scuola, lavoro, tempo libero)"
    return f"""
You are an expert Italian teacher creating PLIDA-style listening practice.

Generate EXACTLY {num_dialogues} short dialogues for level {level}.
Constraints:
- Italian only.
- Two speakers only: A and B.
- Each dialogue has 2–4 turns total.
- Natural everyday contexts. Use these topic hints: {topics_str}.
- Keep vocabulary and grammar appropriate for {level}.
- After each dialogue include ONE short comprehension question in Italian (A2-level).

Return ONLY valid JSON (no markdown, no commentary), with this schema:
{{
  "dialogues": [
    {{
      "title": "string",
      "turns": [{{"speaker": "A", "text": "..." }}, {{"speaker": "B", "text": "..."}}],
      "question": "string"
    }}
  ]
}}
""".strip()


def main() -> None:
    """CLI entrypoint."""
    parser = argparse.ArgumentParser(description="Generate PLIDA-style listening audio locally (two speakers).")
    parser.add_argument("--num-dialogues", type=int, default=6, help="Number of dialogues to generate (default: 6)")
    parser.add_argument("--level", type=str, default="A2", help="CEFR level label (default: A2)")
    parser.add_argument("--topics", type=str, default="", help="Comma-separated topic hints (optional)")
    parser.add_argument("--ollama-base-url", type=str, default=os.getenv("OLLAMA_BASE_URL", "http://localhost:11434"))
    parser.add_argument("--ollama-model", type=str, default=os.getenv("OLLAMA_LLM_MODEL", "llama3.2"))
    parser.add_argument("--voice-a", type=str, default=os.getenv("TTS_VOICE_A", "Alice"), help="macOS say voice for speaker A")
    parser.add_argument("--voice-b", type=str, default=os.getenv("TTS_VOICE_B", "Luca"), help="macOS say voice for speaker B")
    parser.add_argument("--pause-s", type=float, default=0.35, help="Pause between turns in seconds (default: 0.35)")
    parser.add_argument("--out-dir", type=str, default="outputs", help="Output base directory (default: outputs)")
    parser.add_argument("--debug", action="store_true", help="Enable debug logging")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.DEBUG if args.debug else logging.INFO,
        format="%(asctime)s - %(levelname)s - %(message)s",
    )

    # Validate deps
    _require_binary("say")
    ffmpeg_path = _require_binary("ffmpeg")

    topics = [t.strip() for t in args.topics.split(",") if t.strip()]
    prompt = build_prompt(num_dialogues=args.num_dialogues, level=args.level, topics=topics)

    logger.info("Generating dialogues with Ollama (%s)...", args.ollama_model)
    raw = _ollama_generate(
        base_url=args.ollama_base_url,
        model=args.ollama_model,
        prompt=prompt,
        timeout_s=120,
        debug=args.debug,
    )

    try:
        obj = _extract_json_object(raw)
    except Exception as e:
        raise RuntimeError(
            "Failed to parse JSON from Ollama output. Re-run with --debug to see the raw output."
        ) from e

    dialogues = _parse_dialogues(obj)

    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    session_name = f"plida_{_slugify_filename(args.level.lower())}_{ts}"
    out_dir = Path(args.out_dir).expanduser().resolve() / session_name
    out_dir.mkdir(parents=True, exist_ok=True)

    script_json_path = out_dir / "script.json"
    script_txt_path = out_dir / "script.txt"
    audio_mp3_path = out_dir / "audio.mp3"

    script_json_path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    script_txt_path.write_text(_render_script_txt(dialogues), encoding="utf-8")

    logger.info("Synthesizing audio with macOS say (A=%s, B=%s)...", args.voice_a, args.voice_b)
    parts_dir = out_dir / "parts"
    parts_dir.mkdir(exist_ok=True)

    silence_path = parts_dir / f"silence_{args.pause_s:.3f}s.aiff"
    _make_silence(ffmpeg_path=ffmpeg_path, duration_s=args.pause_s, out_file=silence_path)

    parts: List[Path] = []
    for d_idx, d in enumerate(dialogues, start=1):
        # Optional intro per dialogue
        intro = parts_dir / f"d{d_idx:02d}_intro.aiff"
        _say_to_aiff("Alice", f"Dialogo {d_idx}.", intro)
        parts.extend([intro, silence_path])

        for t_idx, turn in enumerate(d.turns, start=1):
            voice = args.voice_a if turn.speaker == "A" else args.voice_b
            out = parts_dir / f"d{d_idx:02d}_{turn.speaker}_{t_idx:02d}.aiff"
            _say_to_aiff(voice, turn.text, out)
            parts.extend([out, silence_path])

        q_file = parts_dir / f"d{d_idx:02d}_question.aiff"
        _say_to_aiff("Alice", f"Domanda. {d.question}", q_file)
        parts.extend([q_file, silence_path])

    logger.info("Stitching into MP3 with ffmpeg...")
    _concat_to_mp3(ffmpeg_path=ffmpeg_path, parts=parts, out_mp3=audio_mp3_path)

    logger.info("Done.")
    logger.info("Output folder: %s", out_dir)
    logger.info("Script: %s", script_txt_path)
    logger.info("Audio:  %s", audio_mp3_path)


if __name__ == "__main__":
    main()






