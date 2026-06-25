#!/usr/bin/env python3
"""
Audio Generation Pipeline for Italian Listening Practice

Generates two-speaker Italian audio with perfectly-synced subtitles.
Uses OpenAI TTS or ElevenLabs for natural voice quality.

Folder Structure:
  lessons/YYYY-MM-DD_topic/
    input/
      script.txt       (required)
      exercises.md     (optional)
      answers.md       (optional)
    output/
      run_HHMMSS/      (timestamped runs)
        audio.mp3, bundle.mp4, captions, etc.
"""

import argparse
import json
import os
import random
import re
import shutil
import subprocess
import tempfile
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv
from elevenlabs import VoiceSettings
from elevenlabs.client import ElevenLabs
from openai import OpenAI

try:
    from lesson_sync import (
        probe_audio_duration_ms,
        report_to_metadata,
        validate_lesson_artifact,
    )
except ImportError:  # pragma: no cover - used when imported as scripts.make_listening_bundle
    from scripts.lesson_sync import (
        probe_audio_duration_ms,
        report_to_metadata,
        validate_lesson_artifact,
    )

# Load environment variables from .env file
load_dotenv()

# OpenAI TTS voice mapping: voice ID -> Italian display name
# Separated by gender for balanced selection
OPENAI_FEMALE_VOICES = {
    "alloy": "Giulia",      # Female, calm, professional
    "nova": "Sofia",        # Female, bright, energetic
    "shimmer": "Francesca"  # Female, soft, elegant
}

OPENAI_MALE_VOICES = {
    "onyx": "Marco",        # Male, deep, authoritative (most masculine)
    "fable": "Luca",        # Male, warm, friendly storyteller
    "echo": "Alessandro"    # Male, warm, natural
}

# ElevenLabs voice IDs (Native Italian voices from voice library)
# User-selected Italian voices - assuming first 3 are female, last 3 are male
# Verify gender at: https://elevenlabs.io/app/voice-library
ELEVENLABS_FEMALE_VOICES = {
    "HuK8QKF35exsCh2e7fLT": "Giulia",
    "kAzI34nYjizE0zON6rXv": "Sofia",
    "13Cuh3NuYvWOVQtLbRN8": "Francesca"
}

ELEVENLABS_MALE_VOICES = {
    "QITiGyM4owEZrBEf0QV8": "Marco",
    "CiwzbDpaN3pQXjTgx3ML": "Luca",
    "fQmr8dTaOQq116mo2X7F": "Alessandro"
}

PAUSE_MS = 300  # Pause between lines in milliseconds
FFMPEG_TIMEOUT_SECONDS = 300
FFPROBE_TIMEOUT_SECONDS = 30

# Initialize clients
openai_client = None
elevenlabs_client = None
current_provider = None


def parse_script(script_path):
    """Parse script.txt into list of (speaker, text) tuples."""
    lines = []
    pattern = re.compile(r'^([^:]+):\s*(.+)$')

    with open(script_path, 'r', encoding='utf-8') as f:
        for line_num, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue

            match = pattern.match(line)
            if not match:
                raise ValueError(
                    f"Line {line_num} doesn't match 'Name: text' format: {line}"
                )

            speaker, text = match.groups()
            lines.append((speaker.strip(), text.strip()))

    return lines


def pick_voices(provider):
    """Randomly select 1 male and 1 female voice for natural dialogue."""
    if provider == "openai":
        female = random.choice(list(OPENAI_FEMALE_VOICES.keys()))
        male = random.choice(list(OPENAI_MALE_VOICES.keys()))
    else:  # elevenlabs
        female = random.choice(list(ELEVENLABS_FEMALE_VOICES.keys()))
        male = random.choice(list(ELEVENLABS_MALE_VOICES.keys()))
    return female, male


def get_voice_alias(voice_id, provider):
    """Get Italian display name for a voice ID."""
    if provider == "openai":
        return {**OPENAI_FEMALE_VOICES, **OPENAI_MALE_VOICES}.get(voice_id, voice_id)
    else:  # elevenlabs
        return {**ELEVENLABS_FEMALE_VOICES, **ELEVENLABS_MALE_VOICES}.get(voice_id, voice_id)


def map_speakers_to_voices(lines, voice1, voice2):
    """Map speaker names to voices consistently."""
    speakers = []
    for speaker, _ in lines:
        if speaker not in speakers:
            speakers.append(speaker)

    # Map first speaker to voice1, second to voice2
    # If more than 2 speakers, cycle through the two voices
    voice_map = {}
    for i, speaker in enumerate(speakers):
        voice_map[speaker] = voice1 if i % 2 == 0 else voice2

    return voice_map


def synthesize_chunk(voice, text, output_path, provider, hd=False, speed=1.0):
    """Synthesize audio chunk using selected TTS provider.

    Args:
        hd: For OpenAI, use HD model. For ElevenLabs, this is ignored (use speed instead).
        speed: For ElevenLabs only, speech speed (0.7-1.2).
    """
    if provider == "openai":
        model = "tts-1-hd" if hd else "tts-1"
        response = openai_client.audio.speech.create(
            model=model,
            voice=voice,
            input=text,
            response_format="mp3"
        )
        response.stream_to_file(output_path)

    else:  # elevenlabs
        # Use Multilingual v2 model for best Italian quality
        # Clamp speed to valid ElevenLabs range (0.7-1.2)
        clamped_speed = max(0.7, min(1.2, speed))

        audio = elevenlabs_client.text_to_speech.convert(
            voice_id=voice,
            text=text,
            model_id="eleven_multilingual_v2",
            voice_settings=VoiceSettings(
                stability=0.5,
                similarity_boost=0.75,
                style=0.0,
                use_speaker_boost=True,
                speed=clamped_speed
            ),
            output_format="mp3_44100_128"
        )

        # Write audio bytes to file
        with open(output_path, 'wb') as f:
            for chunk in audio:
                f.write(chunk)


def get_duration(audio_path):
    """Get duration of audio file in seconds using ffprobe."""
    return probe_audio_duration_ms(audio_path) / 1000.0


def get_audio_stream_params(audio_path):
    """Get codec parameters needed for concat-compatible silence chunks."""
    cmd = [
        'ffprobe',
        '-v', 'error',
        '-select_streams', 'a:0',
        '-show_entries', 'stream=sample_rate,channels,channel_layout',
        '-of', 'json',
        str(audio_path)
    ]

    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=FFPROBE_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"ffprobe timed out for {audio_path}") from exc
    if result.returncode != 0:
        raise RuntimeError(f"ffprobe failed: {result.stderr}")

    data = json.loads(result.stdout)
    streams = data.get("streams") or []
    if not streams:
        raise RuntimeError(f"ffprobe found no audio stream in {audio_path}")
    stream = streams[0]
    sample_rate = int(stream.get("sample_rate") or 44100)
    channels = int(stream.get("channels") or 1)
    channel_layout = stream.get("channel_layout") or ("mono" if channels == 1 else "stereo")
    return sample_rate, channels, channel_layout


def format_timestamp(seconds):
    """Format seconds as VTT/SRT timestamp (HH:MM:SS.mmm)."""
    hours = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    secs = seconds % 60
    return f"{hours:02d}:{minutes:02d}:{secs:06.3f}"


def write_vtt(lines, timings, output_path):
    """Write WebVTT subtitle file."""
    with open(output_path, 'w', encoding='utf-8') as f:
        f.write("WEBVTT\n\n")

        for i, ((speaker, text), (start, end)) in enumerate(zip(lines, timings), 1):
            f.write(f"{format_timestamp(start)} --> {format_timestamp(end)}\n")
            f.write(f"{speaker}: {text}\n\n")


def write_srt(lines, timings, output_path):
    """Write SRT subtitle file."""
    with open(output_path, 'w', encoding='utf-8') as f:
        for i, ((speaker, text), (start, end)) in enumerate(zip(lines, timings), 1):
            f.write(f"{i}\n")
            # SRT uses comma instead of period for milliseconds
            start_str = format_timestamp(start).replace('.', ',')
            end_str = format_timestamp(end).replace('.', ',')
            f.write(f"{start_str} --> {end_str}\n")
            f.write(f"{speaker}: {text}\n\n")


def create_silence_chunk(output_path, duration_ms, sample_rate, channels, channel_layout):
    """Create a silent MP3 chunk for explicit inter-line pauses."""
    duration_seconds = duration_ms / 1000.0
    cmd = [
        'ffmpeg', '-y',
        '-f', 'lavfi',
        '-i', f'anullsrc=r={sample_rate}:cl={channel_layout}',
        '-t', str(duration_seconds),
        '-q:a', '9',
        '-acodec', 'libmp3lame',
        '-ar', str(sample_rate),
        '-ac', str(channels),
        str(output_path)
    ]

    result = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        timeout=FFMPEG_TIMEOUT_SECONDS,
    )
    if result.returncode != 0:
        raise RuntimeError(f"ffmpeg silence generation failed: {result.stderr}")


def concat_audio(chunk_paths, output_path, pause_ms=0):
    """Concatenate audio chunks into single MP3 file, inserting real pauses if requested."""
    # Create concat file list
    silence_path = None
    if pause_ms > 0 and len(chunk_paths) > 1:
        silence_path = Path(chunk_paths[0]).parent / "silence_between_lines.mp3"
        sample_rate, channels, channel_layout = get_audio_stream_params(chunk_paths[0])
        create_silence_chunk(silence_path, pause_ms, sample_rate, channels, channel_layout)

    with tempfile.NamedTemporaryFile(mode='w', suffix='.txt', delete=False) as f:
        concat_file = f.name
        for index, chunk in enumerate(chunk_paths):
            f.write(f"file '{chunk}'\n")
            if silence_path is not None and index < len(chunk_paths) - 1:
                f.write(f"file '{silence_path}'\n")

    try:
        cmd = [
            'ffmpeg', '-y',
            '-f', 'concat',
            '-safe', '0',
            '-i', concat_file,
            '-c:a', 'libmp3lame',
            '-q:a', '2',
            str(output_path)
        ]

        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=FFMPEG_TIMEOUT_SECONDS,
        )
        if result.returncode != 0:
            raise RuntimeError(f"ffmpeg concat failed: {result.stderr}")
    finally:
        Path(concat_file).unlink()


def build_mp4(audio_path, srt_path, output_path):
    """Build MP4 with black video, audio, and embedded subtitles."""
    # Get audio duration for video length
    duration = get_duration(audio_path)

    cmd = [
        'ffmpeg', '-y',
        # Black video
        '-f', 'lavfi',
        '-i', f'color=c=black:s=1280x720:d={duration}',
        # Audio
        '-i', str(audio_path),
        # Subtitles
        '-i', str(srt_path),
        # Map streams
        '-map', '0:v',
        '-map', '1:a',
        '-map', '2:s',
        # Codec settings
        '-c:v', 'libx264',
        '-c:a', 'aac',
        '-c:s', 'mov_text',
        # Metadata
        '-metadata:s:s:0', 'language=ita',
        '-metadata:s:s:0', 'title=Italian',
        str(output_path)
    ]

    result = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        timeout=FFMPEG_TIMEOUT_SECONDS,
    )
    if result.returncode != 0:
        raise RuntimeError(f"ffmpeg MP4 build failed: {result.stderr}")


def main():
    global openai_client, elevenlabs_client, current_provider

    parser = argparse.ArgumentParser(
        description='Generate Italian listening bundle with subtitles',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Folder Structure:
  lessons/YYYY-MM-DD_topic/
    input/
      script.txt       (required: dialogue with 'Name: text' format)
      exercises.md     (optional: practice questions)
      answers.md       (optional: answer key)

  Output will be created in:
    lessons/YYYY-MM-DD_topic/output/run_HHMMSS/
      audio.mp3
      captions.vtt
      captions.srt
      bundle.mp4
      metadata.json
      exercises.md     (copied from input if present)
      answers.md       (copied from input if present)
        """
    )
    parser.add_argument(
        'input_dir',
        type=Path,
        help='Path to lesson input directory (e.g., lessons/2025-12-17_treno/input)',
    )
    parser.add_argument('--provider', choices=['openai', 'elevenlabs'], default='openai',
                       help='TTS provider (default: openai)')
    parser.add_argument('--hd', action='store_true', help='Use HD quality (OpenAI: tts-1-hd)')
    parser.add_argument('--speed', type=float, default=1.0,
                       help='Speech speed for ElevenLabs (0.7-1.2, default: 1.0)')

    args = parser.parse_args()
    current_provider = args.provider

    # Validate input directory
    if not args.input_dir.exists():
        print(f"Error: Input directory not found: {args.input_dir}")
        return 1

    if not args.input_dir.is_dir():
        print(f"Error: Input path is not a directory: {args.input_dir}")
        return 1

    # Find script.txt in input directory
    script_path = args.input_dir / 'script.txt'
    if not script_path.exists():
        print(f"Error: script.txt not found in {args.input_dir}")
        return 1

    # Find optional files
    exercises_path = args.input_dir / 'exercises.md'
    answers_path = args.input_dir / 'answers.md'

    # Determine lesson name from input directory
    # Expected: lessons/YYYY-MM-DD_topic/input → YYYY-MM-DD_topic
    lesson_name = args.input_dir.parent.name

    # Create timestamped output directory within the lesson folder
    timestamp = datetime.now().strftime("%H%M%S")
    output_base = args.input_dir.parent / 'output' / f"run_{timestamp}"
    output_base.mkdir(parents=True, exist_ok=True)

    # Initialize selected provider
    if args.provider == "openai":
        api_key = os.getenv('OPENAI_API_KEY')
        if not api_key:
            print("Error: OPENAI_API_KEY not found in environment")
            print("Please set it in your .env file or export it")
            return 1
        openai_client = OpenAI(api_key=api_key)

    else:  # elevenlabs
        api_key = os.getenv('ELEVENLABS_API_KEY')
        if not api_key:
            print("Error: ELEVENLABS_API_KEY not found in environment")
            print("Please set it in your .env file or export it")
            print("Get your API key from: https://elevenlabs.io/app/settings/api-keys")
            return 1
        elevenlabs_client = ElevenLabs(api_key=api_key)

    print(f"📖 Parsing script: {script_path}")
    lines = parse_script(script_path)
    print(f"   Found {len(lines)} lines")

    # Pick voices
    voice1, voice2 = pick_voices(args.provider)
    alias1 = get_voice_alias(voice1, args.provider)
    alias2 = get_voice_alias(voice2, args.provider)
    provider_name = "OpenAI" if args.provider == "openai" else "ElevenLabs"
    print(f"🎭 Selected voices ({provider_name}): {alias1}, {alias2}")

    # Map speakers to voices
    voice_map = map_speakers_to_voices(lines, voice1, voice2)
    print(f"   Speaker mapping: {voice_map}")

    # Create temp directory for chunks
    with tempfile.TemporaryDirectory() as temp_dir:
        temp_path = Path(temp_dir)
        chunk_paths = []
        timings = []
        current_time = 0.0

        if args.provider == "openai":
            model = "tts-1-hd" if args.hd else "tts-1"
            print(f"🎙️  Synthesizing {len(lines)} audio chunks (OpenAI {model})...")
        else:
            model = "eleven_multilingual_v2"
            speed_info = f" at {args.speed}x speed" if args.speed != 1.0 else ""
            print(
                f"🎙️  Synthesizing {len(lines)} audio chunks "
                f"(ElevenLabs Multilingual v2{speed_info})..."
            )
        for i, (speaker, text) in enumerate(lines, 1):
            chunk_file = temp_path / f"chunk{i:03d}.mp3"
            voice = voice_map[speaker]

            alias = get_voice_alias(voice, args.provider)
            print(f"   [{i}/{len(lines)}] {speaker} ({alias}): {text[:50]}...")
            synthesize_chunk(voice, text, chunk_file, args.provider, args.hd, args.speed)

            # Measure duration
            duration = get_duration(chunk_file)

            # Record timing
            start_time = current_time
            end_time = current_time + duration
            timings.append((start_time, end_time))

            chunk_paths.append(chunk_file)
            if i < len(lines):
                current_time = end_time + (PAUSE_MS / 1000.0)  # Add explicit encoded pause
            else:
                current_time = end_time

        print(f"⏱️  Total duration: {current_time:.2f}s")

        # Generate subtitles
        vtt_path = output_base / 'captions.vtt'
        srt_path = output_base / 'captions.srt'

        print("📝 Writing subtitles...")
        write_vtt(lines, timings, vtt_path)
        write_srt(lines, timings, srt_path)
        print(f"   ✓ {vtt_path}")
        print(f"   ✓ {srt_path}")

        # Concatenate audio
        audio_path = output_base / 'audio.mp3'
        print("🎵 Building audio file...")
        concat_audio(chunk_paths, audio_path, PAUSE_MS)
        print(f"   ✓ {audio_path}")

        sync_report = validate_lesson_artifact(audio_path, srt_path)

        # Build MP4 bundle
        bundle_path = output_base / 'bundle.mp4'
        print("📦 Building MP4 bundle...")
        build_mp4(audio_path, srt_path, bundle_path)
        print(f"   ✓ {bundle_path}")

    # Write metadata
    metadata = {
        'timestamp': datetime.now().isoformat(),
        'tts_provider': args.provider,
        'model': model,
        'speed': args.speed if args.provider == 'elevenlabs' else None,
        'voices': {
            'voice1': {args.provider: voice1, 'alias': alias1},
            'voice2': {args.provider: voice2, 'alias': alias2}
        },
        'speaker_mapping': {k: get_voice_alias(v, args.provider) for k, v in voice_map.items()},
        'pause_ms': PAUSE_MS,
        'total_duration_seconds': sync_report.audio_duration_ms / 1000.0,
        'line_count': len(lines),
        **report_to_metadata(sync_report),
    }

    # Copy optional files if they exist
    if exercises_path.exists():
        shutil.copy(exercises_path, output_base / 'exercises.md')
        print("📄 Copied: exercises.md")

    if answers_path.exists():
        shutil.copy(answers_path, output_base / 'answers.md')
        print("📄 Copied: answers.md")

    metadata_path = output_base / 'metadata.json'
    with open(metadata_path, 'w', encoding='utf-8') as f:
        json.dump(metadata, f, indent=2, ensure_ascii=False)
    print(f"📋 Metadata: {metadata_path}")

    print(f"\n✅ Done! Output in: {output_base}")
    print(f"   Lesson: {lesson_name}")
    print(f"   Run: {timestamp}")
    print("   AirDrop bundle.mp4 to iPhone → Open in VLC")

    return 0


if __name__ == '__main__':
    exit(main())
