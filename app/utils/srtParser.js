import { sha256Hex } from "./sha256";

const TIMESTAMP_RE =
  /^(\d{2}):([0-5]\d):([0-5]\d),(\d{3})\s*-->\s*(\d{2}):([0-5]\d):([0-5]\d),(\d{3})$/;
const HASH_RE = /^[a-f0-9]{64}$/i;
const VALID_CAPTION_SCHEMA_VERSIONS = new Set(["srt_sync_v1", "server_srt_sync_v1"]);
const SYNC_TOLERANCE_MS = 500;
const MAX_SRT_CHARS = 500000;
const MAX_SRT_CUES = 1000;

export class SRTParseError extends Error {
  constructor(message, diagnostics = []) {
    super(message);
    this.name = "SRTParseError";
    this.diagnostics = diagnostics;
  }
}

export function parseSRT(srtContent, options = {}) {
  const { allowEmpty = false } = options;

  if (typeof srtContent !== "string") {
    throw new SRTParseError("SRT content must be a string", ["non_string_input"]);
  }
  if (srtContent.length > MAX_SRT_CHARS) {
    throw new SRTParseError("SRT content is too large", ["srt_too_large"]);
  }

  const normalized = srtContent.replace(/\r\n/g, "\n").replace(/\r/g, "\n").trim();
  if (!normalized) {
    if (allowEmpty) return [];
    throw new SRTParseError("SRT content is empty", ["empty_srt"]);
  }

  const subtitles = [];
  const blocks = normalized.split(/\n{2,}/).filter((block) => block.trim());
  if (blocks.length > MAX_SRT_CUES) {
    throw new SRTParseError("SRT content has too many cues", ["too_many_cues"]);
  }
  let previousEndMs = 0;

  blocks.forEach((block, blockIndex) => {
    const cueNumber = blockIndex + 1;
    const lines = block.split("\n");
    if (lines.length < 3) {
      failCue(cueNumber, "cue must include an index, timestamps, and text", "short_block");
    }

    const parsedIndex = Number(lines[0].trim());
    if (!Number.isInteger(parsedIndex) || parsedIndex !== cueNumber) {
      failCue(cueNumber, "cue index must be a contiguous positive integer", "bad_index");
    }

    const timestampMatch = lines[1].trim().match(TIMESTAMP_RE);
    if (!timestampMatch) {
      failCue(cueNumber, "cue timestamp is invalid", "bad_timestamp");
    }

    const startMs = timeToMs(
      timestampMatch[1],
      timestampMatch[2],
      timestampMatch[3],
      timestampMatch[4]
    );
    const endMs = timeToMs(
      timestampMatch[5],
      timestampMatch[6],
      timestampMatch[7],
      timestampMatch[8]
    );

    if (endMs <= startMs) {
      failCue(cueNumber, "cue end must be after cue start", "non_positive_duration");
    }
    if (subtitles.length > 0 && startMs < previousEndMs) {
      failCue(cueNumber, "cue starts before the previous cue ends", "overlapping_cue");
    }

    const text = lines.slice(2).join("\n").trim();
    if (!text) {
      failCue(cueNumber, "cue text is empty", "empty_text");
    }

    subtitles.push({
      index: parsedIndex,
      start: startMs,
      end: endMs,
      text,
    });
    previousEndMs = endMs;
  });

  return subtitles;
}

/**
 * @returns {never}
 */
function failCue(cueNumber, message, code) {
  throw new SRTParseError(`SRT cue ${cueNumber}: ${message}`, [code]);
}

function timeToMs(hours, minutes, seconds, milliseconds) {
  return (
    Number(hours) * 3600000 +
    Number(minutes) * 60000 +
    Number(seconds) * 1000 +
    Number(milliseconds)
  );
}

export function getCurrentSubtitle(subtitles, positionMs) {
  if (!Array.isArray(subtitles) || !Number.isFinite(positionMs)) return null;
  return subtitles.find((sub) => positionMs >= sub.start && positionMs < sub.end) || null;
}

export function normalizeLessonSyncMetadata(lesson) {
  return {
    audioSha256: firstDefined(lesson, "audioSha256", "audio_sha256"),
    captionsSha256: firstDefined(lesson, "captionsSha256", "captions_sha256"),
    audioDurationMs: firstDefined(lesson, "audioDurationMs", "audio_duration_ms"),
    lastCaptionEndMs: firstDefined(lesson, "lastCaptionEndMs", "last_caption_end_ms"),
    captionCueCount: firstDefined(lesson, "captionCueCount", "caption_cue_count"),
    captionSchemaVersion: firstDefined(
      lesson,
      "captionSchemaVersion",
      "caption_schema_version"
    ),
  };
}

export function validateLessonSyncMetadata(lesson) {
  if (!lesson || typeof lesson !== "object") {
    throw new SRTParseError("Lesson metadata is missing", ["missing_lesson"]);
  }

  const metadata = normalizeLessonSyncMetadata(lesson);
  const audioDurationMs = requiredInteger(metadata.audioDurationMs, "audioDurationMs");
  const lastCaptionEndMs = requiredInteger(metadata.lastCaptionEndMs, "lastCaptionEndMs");
  const captionCueCount = requiredInteger(metadata.captionCueCount, "captionCueCount");
  const captionSchemaVersion = requiredString(
    metadata.captionSchemaVersion,
    "captionSchemaVersion"
  );
  const audioSha256 = requiredHash(metadata.audioSha256, "audioSha256");
  const captionsSha256 = requiredHash(metadata.captionsSha256, "captionsSha256");

  if (!VALID_CAPTION_SCHEMA_VERSIONS.has(captionSchemaVersion)) {
    throw new SRTParseError(
      `Unsupported caption schema version: ${captionSchemaVersion}`,
      ["unsupported_caption_schema"]
    );
  }

  if (Math.abs(lastCaptionEndMs - audioDurationMs) > SYNC_TOLERANCE_MS) {
    throw new SRTParseError("Caption metadata does not match audio duration", ["caption_audio_drift"]);
  }

  return {
    audioSha256,
    captionsSha256,
    audioDurationMs,
    lastCaptionEndMs,
    captionCueCount,
    captionSchemaVersion,
  };
}

export function validateLessonPlaybackContract(lesson, subtitles) {
  const metadata = validateLessonSyncMetadata(lesson);
  if (typeof lesson.captions !== "string") {
    throw new SRTParseError("Lesson caption text is missing", ["missing_caption_text"]);
  }
  if (sha256Hex(lesson.captions) !== metadata.captionsSha256) {
    throw new SRTParseError("Caption text hash does not match manifest", ["captions_hash_mismatch"]);
  }

  if (!Array.isArray(subtitles) || subtitles.length === 0) {
    throw new SRTParseError("Lesson captions are missing", ["missing_captions"]);
  }

  if (subtitles.length !== metadata.captionCueCount) {
    throw new SRTParseError("Caption cue count does not match manifest", ["cue_count_mismatch"]);
  }

  const lastCueEnd = subtitles[subtitles.length - 1].end;
  if (Math.abs(lastCueEnd - metadata.lastCaptionEndMs) > SYNC_TOLERANCE_MS) {
    throw new SRTParseError("Last caption end does not match manifest", ["last_caption_mismatch"]);
  }

  if (Math.abs(lastCueEnd - metadata.audioDurationMs) > SYNC_TOLERANCE_MS) {
    throw new SRTParseError("Caption timeline does not match audio duration", ["duration_mismatch"]);
  }

  return metadata;
}

function firstDefined(source, ...keys) {
  for (const key of keys) {
    if (source && source[key] !== undefined && source[key] !== null) return source[key];
  }
  return undefined;
}

function requiredString(value, fieldName) {
  if (typeof value !== "string" || !value.trim()) {
    throw new SRTParseError(`${fieldName} is required`, [`missing_${fieldName}`]);
  }
  return value.trim();
}

function requiredHash(value, fieldName) {
  const hash = requiredString(value, fieldName);
  if (!HASH_RE.test(hash)) {
    throw new SRTParseError(`${fieldName} must be a SHA-256 hex digest`, [`bad_${fieldName}`]);
  }
  return hash.toLowerCase();
}

function requiredInteger(value, fieldName) {
  if (typeof value === "boolean") {
    throw new SRTParseError(`${fieldName} must be an integer`, [`bad_${fieldName}`]);
  }
  const number = typeof value === "string" && value.trim() ? Number(value) : value;
  if (!Number.isInteger(number) || number < 0) {
    throw new SRTParseError(`${fieldName} must be a non-negative integer`, [`bad_${fieldName}`]);
  }
  return number;
}
