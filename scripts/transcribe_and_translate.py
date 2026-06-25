#!/usr/bin/env python3
"""
Transcribe audio file using OpenAI Whisper and translate using Ollama LLM.

This script:
1. Transcribes audio to text using OpenAI Whisper (local, free)
2. Translates the transcribed text using Ollama's LLM model
3. Outputs both transcription and translation

Usage:
    python transcribe_and_translate.py <audio_file> [--llm-model MODEL] [--target-lang LANG] [--debug]
"""

import os
import sys
import argparse
import logging
from pathlib import Path
from typing import Optional
from dotenv import load_dotenv
import requests
import json
import re
from datetime import datetime

try:
    import whisper
except ImportError:
    whisper = None

# Load environment variables
load_dotenv()

# Configuration
OLLAMA_BASE_URL = os.getenv('OLLAMA_BASE_URL', 'http://localhost:11434')
DEFAULT_LLM_MODEL = os.getenv('OLLAMA_LLM_MODEL', 'llama3.2')
DEFAULT_TARGET_LANG = os.getenv('TRANSLATION_TARGET_LANG', 'English')
DEFAULT_WHISPER_MODEL = os.getenv('WHISPER_MODEL', 'base')

# Setup logging
logging.basicConfig(
    level=logging.DEBUG,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

def _slugify_filename(value: str) -> str:
    """Convert an arbitrary string into a safe filename fragment.

    Args:
        value: Raw string to convert.

    Returns:
        A filesystem-safe string (ASCII-ish) suitable for filenames.
    """
    value = value.strip()
    value = re.sub(r"\s+", "_", value)
    value = re.sub(r"[^A-Za-z0-9._-]+", "", value)
    return value or "output"


def _write_text_file(path: Path, content: str) -> None:
    """Write UTF-8 text to a file, creating parent directories as needed.

    Args:
        path: Destination file path.
        content: Text content to write.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def check_ollama_connection(base_url: str) -> bool:
    """
    Check if Ollama server is running and accessible.
    
    Args:
        base_url: Base URL for Ollama API
        
    Returns:
        True if connection successful, False otherwise
    """
    try:
        response = requests.get(f"{base_url}/api/tags", timeout=5)
        response.raise_for_status()
        return True
    except requests.exceptions.RequestException as e:
        logger.error(f"Failed to connect to Ollama at {base_url}: {e}")
        return False


def transcribe_audio(
    audio_path: Path,
    model: str = DEFAULT_WHISPER_MODEL,
    debug: bool = False
) -> Optional[str]:
    """
    Transcribe audio file using OpenAI Whisper.
    
    Args:
        audio_path: Path to audio file
        model: Whisper model size to use (tiny, base, small, medium, large)
        debug: Enable debug output
        
    Returns:
        Transcribed text or None if error
    """
    if whisper is None:
        logger.error("OpenAI Whisper not installed. Install with: pip install openai-whisper")
        return None
    
    if not audio_path.exists():
        logger.error(f"Audio file not found: {audio_path}")
        return None
    
    if debug:
        logger.debug(f"Loading Whisper model: {model}")
    
    try:
        # Load Whisper model
        logger.info(f"Loading Whisper model '{model}' (this may take a moment on first run)...")
        whisper_model = whisper.load_model(model)
        
        if debug:
            logger.debug(f"Transcribing {audio_path}...")
        
        # Transcribe audio
        logger.info("Transcribing audio (this may take a while)...")
        result = whisper_model.transcribe(str(audio_path), language="it")
        
        transcription = result.get('text', '').strip()
        
        if not transcription:
            logger.warning("Empty transcription received")
            return None
        
        if debug:
            logger.debug(f"Transcription segments: {len(result.get('segments', []))}")
        
        return transcription
        
    except Exception as e:
        logger.error(f"Error during transcription: {e}")
        if debug:
            logger.exception("Full error traceback:")
        return None


def translate_text(
    text: str,
    base_url: str,
    model: str = DEFAULT_LLM_MODEL,
    target_lang: str = DEFAULT_TARGET_LANG,
    debug: bool = False
) -> Optional[str]:
    """
    Translate text using Ollama LLM model.
    
    Args:
        text: Text to translate
        base_url: Base URL for Ollama API
        model: LLM model name to use
        target_lang: Target language for translation
        debug: Enable debug output
        
    Returns:
        Translated text or None if error
    """
    if not text:
        logger.warning("Empty text provided for translation")
        return None
    
    if debug:
        logger.debug(f"Translating text using model: {model}, target language: {target_lang}")
    
    prompt = f"""Translate the following Italian text to {target_lang}. 
Provide only the translation, no explanations or additional text.

Italian text:
{text}

Translation:"""
    
    try:
        payload = {
            'model': model,
            'prompt': prompt,
            'stream': False
        }
        
        response = requests.post(
            f"{base_url}/api/generate",
            json=payload,
            timeout=300
        )
        response.raise_for_status()
        
        result = response.json()
        
        if debug:
            logger.debug(f"Translation response: {json.dumps(result, indent=2)}")
        
        translation = result.get('response', '').strip()
        
        if not translation:
            logger.warning("Empty translation received")
            return None
        
        return translation
        
    except requests.exceptions.RequestException as e:
        logger.error(f"Error during translation: {e}")
        if debug:
            logger.exception("Full error traceback:")
        return None
    except Exception as e:
        logger.error(f"Unexpected error during translation: {e}")
        if debug:
            logger.exception("Full error traceback:")
        return None


def main():
    """Main entry point for the script."""
    parser = argparse.ArgumentParser(
        description='Transcribe audio and translate using Ollama',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python transcribe_and_translate.py audio.mp3
  python transcribe_and_translate.py audio.mp3 --whisper-model base --llm-model llama3.2
  python transcribe_and_translate.py audio.mp3 --target-lang English --debug
        """
    )
    
    parser.add_argument(
        'audio_file',
        type=str,
        help='Path to audio file (MP3, WAV, etc.)'
    )
    
    parser.add_argument(
        '--whisper-model',
        type=str,
        default=DEFAULT_WHISPER_MODEL,
        help=f'Whisper model size: tiny, base, small, medium, large (default: {DEFAULT_WHISPER_MODEL})'
    )
    
    parser.add_argument(
        '--llm-model',
        type=str,
        default=DEFAULT_LLM_MODEL,
        help=f'LLM model name for translation (default: {DEFAULT_LLM_MODEL})'
    )
    
    parser.add_argument(
        '--target-lang',
        type=str,
        default=DEFAULT_TARGET_LANG,
        help=f'Target language for translation (default: {DEFAULT_TARGET_LANG})'
    )

    parser.add_argument(
        '--out-dir',
        type=str,
        default='outputs',
        help='Directory to save output files (default: outputs)'
    )

    parser.add_argument(
        '--no-print',
        action='store_true',
        help='Do not print full transcription/translation to stdout (recommended for long audio)'
    )
    
    parser.add_argument(
        '--debug',
        action='store_true',
        help='Enable debug output'
    )
    
    args = parser.parse_args()
    
    # Set logging level
    if args.debug:
        logger.setLevel(logging.DEBUG)
    else:
        logger.setLevel(logging.INFO)
    
    # Check Ollama connection
    logger.info(f"Checking Ollama connection at {OLLAMA_BASE_URL}...")
    if not check_ollama_connection(OLLAMA_BASE_URL):
        logger.error("Cannot connect to Ollama. Make sure Ollama is running.")
        logger.info(f"Start Ollama with: ollama serve")
        sys.exit(1)
    
    logger.info("✓ Ollama connection successful")
    
    # Get audio file path
    audio_path = Path(args.audio_file).expanduser().resolve()
    
    if not audio_path.exists():
        logger.error(f"Audio file not found: {audio_path}")
        sys.exit(1)
    
    logger.info(f"Processing audio file: {audio_path}")
    logger.info(f"Whisper model: {args.whisper_model}")
    logger.info(f"LLM model: {args.llm_model}")
    logger.info(f"Target language: {args.target_lang}")
    logger.info(f"Output dir: {Path(args.out_dir).expanduser().resolve()}")
    
    # Step 1: Transcribe audio
    logger.info("\n" + "="*60)
    logger.info("STEP 1: Transcribing audio...")
    logger.info("="*60)
    
    transcription = transcribe_audio(
        audio_path,
        args.whisper_model,
        args.debug
    )
    
    if not transcription:
        logger.error("Failed to transcribe audio")
        sys.exit(1)
    
    logger.info("\n✓ Transcription successful!")
    if not args.no_print:
        logger.info("\n" + "-"*60)
        logger.info("TRANSCRIPTION (Italian):")
        logger.info("-"*60)
        print(transcription)
        logger.info("-"*60)
    
    # Step 2: Translate text
    logger.info("\n" + "="*60)
    logger.info("STEP 2: Translating text...")
    logger.info("="*60)
    
    translation = translate_text(
        transcription,
        OLLAMA_BASE_URL,
        args.llm_model,
        args.target_lang,
        args.debug
    )
    
    if not translation:
        logger.error("Failed to translate text")
        sys.exit(1)
    
    logger.info("\n✓ Translation successful!")
    if not args.no_print:
        logger.info("\n" + "-"*60)
        logger.info(f"TRANSLATION ({args.target_lang}):")
        logger.info("-"*60)
        print(translation)
        logger.info("-"*60)

    # Save outputs
    out_dir = Path(args.out_dir).expanduser().resolve()
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    stem = _slugify_filename(audio_path.stem)
    lang_slug = _slugify_filename(args.target_lang.lower())

    transcription_path = out_dir / f"{stem}_{timestamp}_transcription_it.txt"
    translation_path = out_dir / f"{stem}_{timestamp}_translation_{lang_slug}.txt"
    combined_path = out_dir / f"{stem}_{timestamp}_combined_it_{lang_slug}.txt"

    _write_text_file(transcription_path, transcription + "\n")
    _write_text_file(translation_path, translation + "\n")
    _write_text_file(
        combined_path,
        f"=== TRANSCRIPTION (Italian) ===\n{transcription}\n\n=== TRANSLATION ({args.target_lang}) ===\n{translation}\n",
    )

    logger.info("\nSaved outputs:")
    logger.info(f"- Transcription: {transcription_path}")
    logger.info(f"- Translation:   {translation_path}")
    logger.info(f"- Combined:      {combined_path}")
    
    # Summary
    logger.info("\n" + "="*60)
    logger.info("SUMMARY")
    logger.info("="*60)
    logger.info(f"Original (Italian): {len(transcription)} characters")
    logger.info(f"Translation ({args.target_lang}): {len(translation)} characters")
    logger.info("="*60)


if __name__ == '__main__':
    main()

