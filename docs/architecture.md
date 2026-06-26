# Architecture

Andiamo is a small, deliberately cheap system organized around a single idea:
every word or phrase you capture flows through one **funnel** —
capture → enrich → triage → review → produce — and every surface reads and
writes the same store. This document explains how the pieces fit and why the
moving parts are where they are.

## Components

| Component | Tech | Role |
| --- | --- | --- |
| **Mobile app** | React Native + Expo (dev client) | The center of gravity: capture, listening lessons, recognition review, production drills, dictionary, focus timer. Local state in `AsyncStorage`; talks to the backend over HTTPS. |
| **Backend** | Python, Flask wrapped in an ASGI app | The brain: enrichment, triage, SRS scheduling, lesson + audio generation, cost tracking, model routing, persistence. |
| **Chrome extension** | Manifest V3 | Capture from the open web — select Italian text on a page or PDF and push it to the funnel. |
| **Web consoles** | Static pages served by the backend | `/capture` (keyboard-first capture), `/console` (batch cleanup/admin), `/conjugation` (rapid drills). |

The backend is the only stateful component; the app and extension are clients of
its API.

```mermaid
flowchart LR
  subgraph Clients
    Mobile["Expo dev-client app"]
    Ext["Chrome extension"]
    Web["Web consoles<br/>/capture /console /conjugation"]
  end
  Mobile & Ext & Web -->|X-API-Key| API["Flask API (ASGI)"]
  API --> Store[("File-based JSON store<br/>srs_vocab.json, lessons/, ledgers")]
  API -->|cheap, high-volume| Groq["Groq · Llama<br/>triage / B1 classification"]
  API -->|hard generation| OpenAI["OpenAI · GPT-4o + Whisper"]
  API -->|TTS| Eleven["ElevenLabs<br/>dialogue + timestamps"]
  API -->|conjugation| Verbecc["verbecc (local)"]
  Store --> Mobile
```

## The funnel

1. **Capture** — A word or phrase enters from the extension, the app, or a web
   console and hits `POST /analyze`.
2. **Enrich** — The backend normalizes it to a **canonical key** (verb
   infinitives, multi-word phrases), then attaches a translation, an example
   sentence, and verb analysis.
3. **Triage** — A rule-based first pass maps the item to B1 scenario categories;
   when confidence is low, a Groq Llama model assigns a priority:
   **B1_CORE** (likely on the exam / in daily life), **B1_PLUS** (useful, not
   urgent), or **B1_NA** (interesting, not immediately useful). This keeps the
   review pile small and exam-relevant.
4. **Store** — `POST /save` writes the entry (plus its SRS state and B1 metadata)
   to the vocabulary store.
5. **Review** — Recognition review (`/review/*`, `/srs/*`) schedules due items
   with SM-2. A separate production track (`/review/production/*`) handles
   speaking/typing drills with its own scheduler.
6. **Produce & listen** — The same prioritized words feed conjugation drills,
   transcript-anchored lesson quizzes, and generated audio lessons.

A small but important detail: re-looking-up a word applies a **decay penalty**,
so words you keep checking mid-review don't masquerade as known.

## Backend internals

- **ASGI front (`asgi_app.py`).** A Starlette app with a lifespan manager routes
  `/mcp/*` to an MCP server and everything else into Flask via WSGI middleware.
  Locally it runs under `uvicorn`; on Fly it runs under `gunicorn` with uvicorn
  workers.
- **Routes.** Organized by concern across `server.py` and `server_*` modules:
  shells, capture/analysis, SRS review core, B1 priority management, lessons
  (delivery + generation + audio import), production review, reading boost, and
  internal precompute/analytics. See [API](api.md) for the full reference.
- **Auth.** A single `before_request` gate checks `X-API-Key` against
  `ANDIAMO_SERVER_PASSCODE` (constant-time compare). The public UI shells (`/`,
  `/capture`, `/console`, `/conjugation`) are exempt; everything else is gated.
  Some production routes additionally scope to an `X-User-Id` header.

## Model routing and cost control

The system uses the cheapest tool that preserves the nuance of the language:

- **Groq (Llama)** does the high-volume, low-value work — triage and B1
  exam-likelihood classification — because it is fast and nearly free.
- **OpenAI GPT-4o** is reserved for the genuinely hard generation: lesson
  dialogue and exercises, production content, and Whisper transcription /
  fallbacks.
- **`verbecc`** conjugates verbs locally. Conjugation is deterministic, so it
  never spends a token and is grammatically guaranteed.

Spend is bounded by a **cost ledger** with a pre-charge / settle / refund
pattern around every paid call, a global daily cap (`GLOBAL_DAILY_CAP_USD`,
default `$1.00` in the generated `fly.toml`), and a per-user daily cap.
**Idempotency** keys (rebuilt at startup from `production_attempts/`) prevent
double-charging on retries. When a cap is hit, generation fails closed.

## Lesson + audio pipeline

1. **Content** — GPT-4o (Responses API, structured tool output) produces a
   dialogue plus exercises and answers from a topic and a bucket of your due
   vocabulary.
2. **Audio** — ElevenLabs' text-to-dialogue endpoint returns audio plus
   character-level alignment, using a library of Italian voices.
3. **Captions** — That alignment is turned into SRT cues, validated against a
   sync tolerance, so subtitles track the audio precisely.
4. **Publish** — Each lesson is written atomically (`audio.mp3`, `meta.json`,
   optional `quiz.json`) under the lessons directory; quizzes are generated
   lazily on first request.

## Persistence

There is **no SQL database** — state is file-based JSON under `DATA_DIR`
(`./data` locally, the mounted Fly volume `/data` in production), guarded by
`fcntl` file locks for concurrent access:

| File / dir | Holds |
| --- | --- |
| `srs_vocab.json` | The vocabulary store: canonical key, translation, example, recognition + production SRS state, B1 metadata, tags, lookup/review counts. |
| `saved_vocab.json` | Legacy capture log, migrated into the SRS store on startup. |
| `lessons/<id>/` | `audio.mp3`, `meta.json`, `quiz.json` per lesson. |
| `cost_ledger.json` | Daily spend tracking and caps. |
| `mistakes.jsonl` | Production-drill mistakes log. |
| `production_attempts/` | Idempotency records for production drills. |

This keeps the system trivially portable and inspectable, which matters for a
single-user, low-cost deployment.

## Deployment

The backend ships as a Docker image (Python slim + ffmpeg; the Italian
conjugation model is pre-trained at build time) to **Fly.io**, fronted by
`force_https` and configured to scale to zero (`auto_stop_machines = 'stop'`,
`min_machines_running = 0`) so idle time is free. The guided installer generates
`fly.toml`, provisions the app and a persistent volume, uploads provider keys as
Fly secrets, and cascades the resulting URL and passcode into the app and
extension. See [Quickstart](quickstart.md) and [Configuration](configuration.md).
