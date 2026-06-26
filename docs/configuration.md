# Configuration

All configuration is environment variables, loaded from the root `.env` file
(copy `.env.example` to `.env` to start). There is no package-specific
`.env.example` — the backend, the mobile app, and the extension all read from
the shell environment or from the root `.env` when the helper scripts load it.

The important thing to understand: **most of these you do not set by hand.** The
[guided installer](quickstart.md) generates the server URL and passcode and
writes them back into `.env`, then cascades them into the app and extension. You
realistically only fill in three provider keys yourself; everything else is
either installer-managed or an optional override.

## What you set vs. what the installer sets

| Variable | Default | Set by | Purpose |
| --- | --- | --- | --- |
| `OPENAI_API_KEY` | empty | **You** | OpenAI key for lesson generation, Whisper, and fallback analysis. Required for those live features. |
| `GROQ_API_KEY` | empty | **You** | Groq key for word triage / B1 classification and production drills. Required for those live features. |
| `ELEVENLABS_API_KEY` | empty | **You** | ElevenLabs key for TTS audio generation. Required for audio. |
| `ANDIAMO_SERVER_URL` | `http://localhost:8080` | **Installer** | Backend URL used by local tools and the extension. The backend deploy overwrites this with `https://<your-app>.fly.dev`. |
| `ANDIAMO_SERVER_PASSCODE` | empty | **Installer** | Shared backend passcode (the server key) sent as the `X-API-Key` header. Generated and rotated by the deploy script; uploaded to Fly as a secret. |
| `EXPO_PUBLIC_ANDIAMO_SERVER_URL` | `http://localhost:8080` | **Installer** (derived) | Backend URL baked into the Expo app. `app/deploy.sh` derives it from `ANDIAMO_SERVER_URL` at build time. |
| `EXPO_PUBLIC_ANDIAMO_SERVER_PASSCODE` | empty | **Installer** (derived) | Passcode baked into the Expo app, derived from `ANDIAMO_SERVER_PASSCODE` at build time. |
| `DATA_DIR` | `./data` | Installer (on Fly) | Backend data directory. Locally this is `./data`; the generated `fly.toml` sets it to the mounted volume at `/data`. |

## Optional installer inputs

These are **inputs to** the installer, not outputs. Set them in `.env` when you
want the guided installer to run non-interactively with known defaults;
otherwise the deploy script prompts you for the Fly values and Expo/Xcode picks
its own for the iOS build.

| Variable | Default | Purpose |
| --- | --- | --- |
| `ANDIAMO_FLY_APP_NAME` | empty | Fly app name for `translation_helper/deploy.sh`. If unset and no `fly.toml` exists, the deploy prompts for it. |
| `ANDIAMO_FLY_REGION` | `iad` | Fly primary region for the generated backend config. |
| `ANDIAMO_FLY_VOLUME_NAME` | `andiamo_data` | Fly persistent volume name (mounted at `/data`). |
| `ANDIAMO_FLY_VOLUME_SIZE` | `1` | Fly volume size in GB. |
| `ANDIAMO_IOS_DEVICE` | empty | Device name or UDID passed to `app/deploy.sh` (`npx expo run:ios --device`). |
| `ANDIAMO_IOS_CONFIGURATION` | empty | Xcode configuration such as `Debug` or `Release` for the iOS build. |

## Models and cost

Andiamo deliberately routes each task to the cheapest model that still preserves
the nuance of the language. High-volume, low-value work goes to Groq; only the
genuinely hard generation touches GPT-4o; conjugation never calls an LLM at all.
Every model below is overridable via the listed environment variable.

Approximate provider list prices are shown per **1M tokens** (input / output) and
are current as of mid-2026 — always confirm against the provider's pricing page,
since these change.

### Groq — fast, cheap inference

| Task | Default model | Env override | ~Price (in / out per 1M) | Why this model |
| --- | --- | --- | --- | --- |
| Capture/console text analysis (triage) | `meta-llama/llama-4-scout-17b-16e-instruct` | `ANALYZE_GROQ_MODEL` | $0.11 / $0.34 | Cheap, fast structured analysis on every capture; falls back to OpenAI if Groq fails. |
| B1 exam-likelihood classification | `llama-3.1-8b-instant` | `B1_CLASSIFIER_MODEL` | $0.05 / $0.08 | The cheapest, fastest tier — fine for a near-binary "will this be on the exam?" call run over the whole vocabulary. |
| Review card hints | `llama-3.1-8b-instant` | `REVIEW_HINT_MODEL` | $0.05 / $0.08 | Same: short, frequent, low-stakes generations. |
| Review exercise generation | `llama-3.3-70b-versatile` | `REVIEW_EXERCISE_LLM_MODEL` | $0.59 / $0.79 | A larger model for higher-quality sentence construction, still a fraction of GPT-4o. |
| Production conjugation frames | `llama-3.3-70b-versatile` | `GROQ_MODEL` | $0.59 / $0.79 | Same: quality matters for drill sentences; one batched call per request. |

### OpenAI — reserved for the hard work

| Task | Default model | Env override | ~Price (in / out per 1M) | Why this model |
| --- | --- | --- | --- | --- |
| Lesson content generation | `gpt-4o` | — | $2.50 / $10.00 | Best quality/price for multi-speaker dialogue + exercises + answers; the most demanding generation in the system. |
| Production content assets (clusters, reading boost) | `gpt-4o` | `PRODUCTION_CONTENT_MODEL` | $2.50 / $10.00 | Same quality bar for generated practice scenarios. |
| Analyze fallback | `gpt-4o-mini` | `ANALYZE_OPENAI_MODEL` | $0.15 / $0.60 | Cheap, reliable backstop when the Groq analyze call fails. |
| Audio transcription (podcast/import) | `whisper-1` | `AUDIO_IMPORT_TRANSCRIPTION_MODEL` | usage-billed (~$0.006 / min) | Standard, accurate Italian transcription; the importer pins this model. |

### ElevenLabs — voices

| Task | Model | Why |
| --- | --- | --- |
| Lesson dialogue audio (TTS + word timestamps) | `eleven_v3` | A library of natural Italian voices and character-level timestamps, which drive the synced captions. Billed on an ElevenLabs plan rather than per token. |

### Local — no API cost

| Task | Tool | Why |
| --- | --- | --- |
| Verb conjugation | `verbecc` (Python) | Conjugation is deterministic, so a local ML library is both free and grammatically guaranteed — no LLM hallucination, no per-call cost. |

### Cost controls

Every paid call is written to a per-month usage ledger (`DATA_DIR/llm_usage/`)
with provider, model, tokens, and `cost_usd`. A pre-charge / settle / refund
pattern enforces a **global daily cap** (`GLOBAL_DAILY_CAP_USD`, default `$1.00`
on Fly) and a per-user daily cap; generation returns HTTP `402` when a cap is
exceeded rather than overspending.

## The server passcode (server key)

`ANDIAMO_SERVER_PASSCODE` is the single shared secret that gates the backend.
Every private route checks the `X-API-Key` request header against it using a
constant-time comparison. Public UI shells (`/`, `/capture`, `/console`,
`/conjugation`) are reachable without it; everything else returns `401` when the
header is missing or wrong.

You normally never type this value: the deploy script generates it, persists it
to `.env`, sets it as a Fly secret, and cascades it into the extension's
`local-config.json` and the iOS build. To rotate it, re-run the installer's
**full deploy with key rotation**; to ship code without disturbing existing
clients, use the **redeploy without rotation** path. Menu item `7` copies the
current passcode to your clipboard (masked in the terminal) when you need it for
a manual request.

## Notes

- Provider keys are uploaded to Fly as secrets by the backend deploy only when
  present in your environment — they are never written into `fly.toml` or any
  committed file.
- Firebase services and bundled crash reporting are intentionally absent from
  the public default. If a downstream app wants analytics or crash reporting,
  add it as an explicit, documented integration with its own config and privacy
  review.
