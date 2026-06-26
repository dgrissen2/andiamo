# API

The backend is a Flask app (served via ASGI) exposing a JSON REST API plus a few
static UI shells. This page documents every route. The machine-readable shape
also lives in `translation_helper/openapi.yaml`.

Base URL is your backend: `https://<your-app>.fly.dev` after deploy, or
`http://localhost:8080` for local development.

## Authentication

- **Scheme:** shared passcode in the `X-API-Key` request header, compared
  against `ANDIAMO_SERVER_PASSCODE` (legacy fallback `LESSON_API_KEY`) with a
  constant-time comparison.
- **Enforcement:** a global `before_request` gate; the production blueprint adds
  its own equivalent gate.
- **Public (no key):** `GET /`, `/capture`, `/capture/config.js`, `/console`,
  `/conjugation`, and their `*/assets/*` static paths.
- **Errors:** missing/blank server passcode → `500` (server not configured);
  wrong/absent header on a private route → `401`.
- **User scope:** several production routes also require an `X-User-Id` header
  (and enforce it matches the path where applicable).

Unless noted, request and response bodies are JSON.

## Health

| Method | Path | Auth | Description |
| --- | --- | --- | --- |
| `GET` | `/health` | key | Health check; includes precompute queue status. → `{status:"ok", precompute:{…}}` |

## UI shells (public)

| Method | Path | Description |
| --- | --- | --- |
| `GET` | `/` | Redirects to `/capture`. |
| `GET` | `/capture` | Keyboard-first vocab capture page (HTML). |
| `GET` | `/capture/config.js` | Capture boot config (`ANDIAMO_CAPTURE_CONFIG`: `allowLocalCapture`, `remoteApiBase`). |
| `GET` | `/capture/assets/<path>` | Capture UI assets. |
| `GET` | `/console` | Words console (HTML). |
| `GET` | `/console/assets/<path>` | Console UI assets. |
| `GET` | `/conjugation` | Rapid conjugation drill page (HTML). |
| `GET` | `/conjugation/assets/<path>` | Conjugation drill assets. |

## Capture and analysis

| Method | Path | Request | Response |
| --- | --- | --- | --- |
| `POST` | `/analyze` | `{text}` | Enriched analysis: `{translation, example_sentence, example_translation, verb_analysis, priority, b1_metadata, collection_text, selected_text?}`. Calls an LLM. |
| `POST` | `/save` | `{original_text, translation?, example_sentence?, example_translation?, verb_analysis?, user_note?, tags?, sync_mode?, srs_snapshot?}` | `{status:"saved"\|"skipped", count, srs?}`. Writes to SRS + legacy store; supports `missing_only` sync. |
| `GET` | `/recent` | query: `limit` (≤100, default 10), `days` | `{count, total_saved, words[]}` with SRS + B1 metadata. |
| `GET` | `/words` | — | `{count, words[]}` — all legacy vocabulary entries. |
| `POST` | `/words/delete` | `{timestamps[]}` | `{status:"deleted", deleted_count}`. |

## Recognition review (SRS)

| Method | Path | Request | Response |
| --- | --- | --- | --- |
| `GET` | `/review/due` | query: `limit` (1–100, default 20), `min_new`, `force_new_tags` (csv), `b1_priorities` (csv) | `{count, words[]}` due for recognition review. |
| `POST` | `/review/record` | `{canonical_key, grade}` — grade ∈ `wrong\|hard\|good\|easy` | `{status:"recorded", entry}`. Advances SM-2 interval/ease. |
| `GET` | `/review/card/<canonical_key>` | query: `active_tenses` (csv) | Enriched review card: `{canonical_key, translation, is_verb, verb_analysis, lookup_count, notes[], sample_sentence, sample_translation, tense_used, irregular_past_participle, article}`. |
| `POST` | `/review/hint` | `{canonical_key, tenses?}` | `{sentence, tense}` — one contextual hint sentence. |
| `PATCH` | `/vocab/<canonical_key>` | `{translation?, new_canonical_key?, user_note?}` | `{status:"updated", entry, legacy_updates}` (`409` on key conflict). |
| `GET` | `/srs/stats` | query: `b1_priorities` (csv) | SRS statistics (new/due counts, intervals, ease). |
| `GET` | `/srs/tags` | — | `{count, tags[]}` for typeahead. |
| `GET` | `/srs/words` | query: `category` (`new\|due\|all`), `b1_priorities` (csv) | `{words[], count}`. |

## Recognition exercises

| Method | Path | Request | Response |
| --- | --- | --- | --- |
| `POST` | `/review/exercises` | `{canonical_keys[], client_trace_id?, debug?}`; headers `X-Review-Client-Trace`, `X-Review-Debug` | `{exercises[], tense_pool, active_b1_priorities}` — sentence-construction exercises. |
| `POST` | `/review/mistakes` | `{word, error_type?, verb_form_hint?, my_answer?, correct_answer?, tense?, subject?}` | `{status:"recorded"}` (`201`). Appends to `mistakes.jsonl`. |
| `POST` | `/review/ripcord` | `{canonical_key}` | `{status:"ripcord", canonical_key, ease_factor}`. Urgent reschedule with ease penalty. |

## B1 exam priority

| Method | Path | Request | Response |
| --- | --- | --- | --- |
| `POST` | `/srs/b1/preview` | `{force_reclassify?}` + word filters | `{batch_id, count, high_priority_count, b1_practice_count, b1_na_count, classifications[]}` (read-only). |
| `POST` | `/srs/b1/audit` | word filters | Dry-run audit ignoring existing labels: `{batch_id, dry_run, classification_basis, count, changed_count, current_counts, proposed_counts, rows[]}`. |
| `POST` | `/srs/b1/audit/llm` | `{batch_size? (1–50, default 25), …}` | Dry-run audit via Groq: `{…, audit_mode:"llm_exam_likelihood", provider:"groq", model, question, rows[]}`. |
| `POST` | `/srs/b1/apply` | `{classifications:[{canonical_key, b1_metadata}]}` | `{applied_count, skipped_count, applied[], skipped[]}`. |
| `POST` | `/srs/b1/mark` | `{canonical_key, priority}` — `B1_CORE\|B1_PLUS\|B1_NA` | `{status:"updated", canonical_key, priority, b1_metadata}`. Manual override. |

## Lessons — delivery

| Method | Path | Request | Response |
| --- | --- | --- | --- |
| `GET` | `/lessons` | — | Manifest array of lesson metadata. |
| `GET` | `/lessons/<lesson_id>/audio` | — | Streams the lesson MP3 (`404` if absent). |
| `POST` | `/lessons` | multipart: `metadata` (JSON), `audio` (MP3) | `{status:"uploaded", id}`. Requires passcode. |
| `DELETE` | `/lessons/<lesson_id>` | — | `{status:"deleted", id}`. Requires passcode. |
| `POST` | `/lessons/<lesson_id>/quiz` | `{tenses?}` | `{status:"ready"\|"pending", …quiz}` (`202` while generating). Lazy, transcript-anchored. |

## Lessons — generation

| Method | Path | Request | Response |
| --- | --- | --- | --- |
| `POST` | `/lessons/generate` | `{topic?, description?, plida_scenario_category_id?, level_instructions?, voices?, vocab_days?, duration_minutes?, custom_content_mode?, custom_content?, include_tags?}` | `{job_id}` (`202`). Requires passcode. |
| `GET` | `/lessons/generate/<job_id>` | — | `{job_id, status, created_at, progress_message, …}`. |
| `GET` | `/lessons/plida-scenario-categories` | — | `{categories:[{id, name, parent_id, description}]}`. |

## Lessons — audio import

| Method | Path | Request | Response |
| --- | --- | --- | --- |
| `POST` | `/lessons/import-audio` | multipart: `metadata` (JSON), `audio` file or `source_url` | `{job_id}` (`202`). Requires passcode. Imports podcast/external audio. |
| `GET` | `/lessons/import-audio/<job_id>` | — | `{job_id, status, created_at, progress_message, …}`. |

## Lesson learnings

| Method | Path | Request | Response |
| --- | --- | --- | --- |
| `POST` | `/saveLessonLearnings` | `{title?, summary?, content}` | `{status, count, timestamp}`. |
| `POST` | `/retrieveLessonLearnings` | `{query, start_date?, end_date?}` | `{query, lessons_searched, synthesis}` — LLM-synthesized recall. |

## Production review (conjugation + speaking)

> These endpoints are still served by the backend. The **web conjugation drill**
> (`/conjugation`) uses `/review/production/conjugation`. The broader production
> and reading-boost endpoints originally backed the mobile produce / reading-boost
> screens, which have since been retired from the app — those routes remain
> available but may be dormant.

These additionally require an `X-User-Id` header where noted. The blueprint
enforces the same `X-API-Key` gate.

| Method | Path | Request | Response |
| --- | --- | --- | --- |
| `GET` | `/review/production/due` | query: `b1_priorities` (csv); header `X-User-Id` | `{due[], count}`. |
| `POST` | `/review/production/record` | `{user_id, word_key, grade, …}` (idempotency key optional) | `{status, next_review_at, …}`. Advances production SRS. |
| `GET` | `/review/production/card/<key>` | query: `active_tenses` (csv); header `X-User-Id` | Production card (lazy generation). |
| `POST` | `/review/production/conjugation` | `{canonical_keys?, tenses[], verb_count?, frame_mode?, fast?, seed?, persons?, b1_priorities?, debug?}`; header `X-User-Id` | `{frames[], exercises[], llm_cost_usd, rejected_tenses, requested_verb_count}` (`402` if cap hit). |
| `POST` | `/review/production/ripcord` | `{canonical_key, action}` — `skip\|practice_tomorrow\|downgrade` | `{status, canonical_key, …}`. |
| `GET` | `/review/production/baseline` | query: `input_mode` (`voice\|text`); header `X-User-Id` | `{baseline_ms, percentile, sample_count}` — fatigue baseline. |
| `POST` | `/review/production/evaluate` | `{target_it, user_answer, prompt_text?, active_tenses?, tagged_words?, user_id?}` | `{is_valid_italian, meaning_match, grade, feedback, corrected_target}`. |
| `POST` | `/review/production/cluster` | `{cluster_id?, sync?, …}` | `{cluster_id, status, payload}` (`202` if enqueued, `402` if cap hit). |

## Reading boost

| Method | Path | Request | Response |
| --- | --- | --- | --- |
| `POST` | `/review/reading-boost` | `{scenario_id?, sync?, …}` | `{scenario_id, status, payload}` (`202`/`402`). |
| `POST` | `/review/reading-boost/complete` | `{scenario_cluster_id}` | `{ok:true}`. Instrumentation. |

## Internal (passcode-gated)

| Method | Path | Request | Response |
| --- | --- | --- | --- |
| `POST` | `/internal/precompute/run` | — | `{result, queue_depth}`. Consumes one precompute job. |
| `POST` | `/internal/analytics/incr` | `{counter, delta? (default 1, max 1000)}` | `{counter, value}`. Allow-listed counters only. |

## User state

| Method | Path | Request | Response |
| --- | --- | --- | --- |
| `GET` | `/user/<user_id>/clusters-seen` | header `X-User-Id` (must match path) | `{clusters_seen[]}` (`403` on mismatch). |
| `POST` | `/user/<user_id>/clusters-seen` | `{scenario_cluster_id}`; header `X-User-Id` (must match path) | `{clusters_seen[]}`. |

## Conventions

- **Caps:** routes that call paid models may return `402` when a daily spend cap
  is exceeded.
- **Async jobs:** generation and import return a `job_id` and `202`; poll the
  matching `GET …/<job_id>` until `status` is terminal.
- **Idempotency:** production-record routes accept an idempotency key to make
  retries safe.
