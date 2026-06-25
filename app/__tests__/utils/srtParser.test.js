import {
  getCurrentSubtitle,
  parseSRT,
  validateLessonPlaybackContract,
  validateLessonSyncMetadata,
} from "../../utils/srtParser";
import { sha256Hex } from "../../utils/sha256";

const HASH_A = "a".repeat(64);

function lesson(overrides = {}) {
  return {
    id: "lesson-1",
    captions: VALID_SRT,
    audioSha256: HASH_A,
    captionsSha256: sha256Hex(VALID_SRT),
    audioDurationMs: 4000,
    lastCaptionEndMs: 4000,
    captionCueCount: 2,
    captionSchemaVersion: "srt_sync_v1",
    ...overrides,
  };
}

const VALID_SRT = [
  "1",
  "00:00:00,000 --> 00:00:02,000",
  "Ciao.",
  "",
  "2",
  "00:00:02,000 --> 00:00:04,000",
  "Come va?",
].join("\n");

describe("parseSRT", () => {
  test("parses valid captions with adjacent boundaries", () => {
    const subtitles = parseSRT(VALID_SRT);

    expect(subtitles).toEqual([
      { index: 1, start: 0, end: 2000, text: "Ciao." },
      { index: 2, start: 2000, end: 4000, text: "Come va?" },
    ]);
    expect(getCurrentSubtitle(subtitles, 1999).text).toBe("Ciao.");
    expect(getCurrentSubtitle(subtitles, 2000).text).toBe("Come va?");
    expect(getCurrentSubtitle(subtitles, 4000)).toBeNull();
  });

  test("handles CRLF and multiline cue text", () => {
    const srt = [
      "1",
      "00:00:00,000 --> 00:00:01,500",
      "Prima riga",
      "Seconda riga",
    ].join("\r\n");

    expect(parseSRT(srt)[0].text).toBe("Prima riga\nSeconda riga");
  });

  test("ignores whitespace-only blocks between cues", () => {
    const srt = VALID_SRT.replace("\n\n2", "\n\n   \n\n2");
    expect(parseSRT(srt)).toHaveLength(2);
  });

  test("fails closed on malformed cue blocks", () => {
    expect(() => parseSRT("1\n00:00:00,000 --> 00:00:01,000")).toThrow(/cue 1/i);
  });

  test("fails closed on invalid timestamps", () => {
    const srt = "1\n00:00:61,000 --> 00:00:62,000\nCiao.";
    expect(() => parseSRT(srt)).toThrow(/timestamp/i);
  });

  test("fails closed on zero-length cues", () => {
    const srt = "1\n00:00:01,000 --> 00:00:01,000\nCiao.";
    expect(() => parseSRT(srt)).toThrow(/after cue start/i);
  });

  test("fails closed on overlapping cues", () => {
    const srt = [
      "1",
      "00:00:00,000 --> 00:00:02,000",
      "Ciao.",
      "",
      "2",
      "00:00:01,999 --> 00:00:03,000",
      "Come va?",
    ].join("\n");

    expect(() => parseSRT(srt)).toThrow(/previous cue ends/i);
  });

  test("fails closed on non-contiguous cue indexes", () => {
    const srt = [
      "1",
      "00:00:00,000 --> 00:00:01,000",
      "Ciao.",
      "",
      "3",
      "00:00:01,000 --> 00:00:02,000",
      "Come va?",
    ].join("\n");

    expect(() => parseSRT(srt)).toThrow(/contiguous/i);
  });
});

describe("validateLessonPlaybackContract", () => {
  test("accepts camelCase lesson metadata", () => {
    const subtitles = parseSRT(VALID_SRT);
    expect(validateLessonPlaybackContract(lesson(), subtitles).audioSha256).toBe(HASH_A);
  });

  test("accepts server snake_case lesson metadata", () => {
    const subtitles = parseSRT(VALID_SRT);
    const metadata = validateLessonPlaybackContract(
      {
        audio_sha256: HASH_A,
        captions: VALID_SRT,
        captions_sha256: sha256Hex(VALID_SRT),
        audio_duration_ms: 4000,
        last_caption_end_ms: 4000,
        caption_cue_count: 2,
        caption_schema_version: "server_srt_sync_v1",
      },
      subtitles
    );

    expect(metadata.captionSchemaVersion).toBe("server_srt_sync_v1");
  });

  test("rejects missing schema metadata", () => {
    expect(() => validateLessonSyncMetadata(lesson({ captionSchemaVersion: undefined })))
      .toThrow(/captionSchemaVersion/i);
  });

  test("rejects bad hashes", () => {
    expect(() => validateLessonSyncMetadata(lesson({ audioSha256: "not-a-hash" })))
      .toThrow(/sha-256/i);
  });

  test("rejects caption text that does not match its manifest hash", () => {
    const subtitles = parseSRT(VALID_SRT);
    expect(() => validateLessonPlaybackContract(
      lesson({ captions: VALID_SRT.replace("Ciao", "Salve") }),
      subtitles
    )).toThrow(/hash/i);
  });

  test("rejects cue count mismatches", () => {
    const subtitles = parseSRT(VALID_SRT);
    expect(() => validateLessonPlaybackContract(lesson({ captionCueCount: 3 }), subtitles))
      .toThrow(/cue count/i);
  });

  test("rejects duration drift", () => {
    const subtitles = parseSRT(VALID_SRT);
    expect(() => validateLessonPlaybackContract(lesson({ audioDurationMs: 5000 }), subtitles))
      .toThrow(/duration/i);
  });

  test("rejects metadata where captions are much shorter than audio", () => {
    expect(() => validateLessonSyncMetadata(lesson({ lastCaptionEndMs: 2000 })))
      .toThrow(/duration/i);
  });
});
