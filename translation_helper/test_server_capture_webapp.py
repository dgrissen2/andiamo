"""Web capture/console route tests for B1 classification plumbing."""

from __future__ import annotations

from collections.abc import Iterator
from types import SimpleNamespace

import pytest
import server
from server import app

EXPECTED_NAV_ORDER = [b">Capture</a>", b">Words</a>", b">Conjugation</a>"]
AUTH_HEADERS = {"X-API-Key": "test-key"}
AUTH_ERROR_BODY = {"error": "Invalid server passcode", "code": "invalid_server_passcode"}
EXPECTED_PUBLIC_EXACT_PATHS = frozenset(
    {
        "/",
        "/capture",
        "/capture/config.js",
        "/console",
        "/conjugation",
    }
)
EXPECTED_PUBLIC_PATH_PREFIXES = (
    "/capture/assets/",
    "/console/assets/",
    "/conjugation/assets/",
)


def _sample_route_path(rule: str) -> str:
    samples = {
        "asset_path": "probe.js",
        "canonical_key": "ciao",
        "job_id": "job-1",
        "key": "ciao",
        "lesson_id": "lesson-1",
        "user_id": "default_user",
        "filename": "probe.js",
    }

    def replace(match):
        raw = match.group(1)
        name = raw.split(":", 1)[-1]
        return samples.get(name, "probe")

    return server.re.sub(r"<([^>]+)>", replace, rule)


@pytest.fixture
def capture_files(tmp_path, monkeypatch) -> Iterator[None]:
    monkeypatch.setattr(server, "SAVED_VOCAB_FILE", str(tmp_path / "saved_vocab.json"))
    monkeypatch.setattr(server, "SRS_VOCAB_FILE", str(tmp_path / "srs_vocab.json"))
    monkeypatch.setattr(server, "VOCAB_LOCK_FILE", str(tmp_path / ".vocab.lock"))
    monkeypatch.setattr(server, "LESSON_API_KEY", "test-key")
    monkeypatch.setitem(server.app.config, "ANDIAMO_SERVER_PASSCODE", "test-key")
    monkeypatch.setitem(server.app.config, "LESSON_API_KEY", "test-key")
    jobs_dir = tmp_path / "jobs"
    jobs_dir.mkdir()
    monkeypatch.setattr(server, "JOBS_DIR", str(jobs_dir))
    server._b1_second_pass_inflight.clear()
    monkeypatch.setattr(server, "_start_b1_second_pass_async", lambda _key: None)
    yield
    server._b1_second_pass_inflight.clear()


def test_root_redirects_to_capture_webapp():
    response = app.test_client().get("/")

    assert response.status_code == 302
    assert response.headers["Location"] == "/capture"


def assert_nav_order(page: bytes) -> None:
    positions = [page.index(label) for label in EXPECTED_NAV_ORDER]
    assert positions == sorted(positions)


@pytest.mark.parametrize("path", ["/capture", "/console", "/conjugation"])
def test_capture_webapp_nav_order_is_stable(path):
    response = app.test_client().get(path)

    assert response.status_code == 200
    assert_nav_order(response.data)


@pytest.mark.parametrize(
    ("path", "forbidden"),
    [
        ("/capture", [b"server-passcode-input", b"save-passcode-button"]),
        ("/console", [b"api-key-input", b"save-api-key-button", b"Unlock maintenance"]),
        ("/conjugation", [b"server-passcode-input", b"auth-error-page"]),
    ],
)
def test_web_pages_use_clean_auth_gate_without_manual_passcode_controls(path, forbidden):
    response = app.test_client().get(path)

    assert response.status_code == 200
    assert b'id="auth-gate"' in response.data
    assert b'id="app-shell"' in response.data
    assert b"Checking server access" in response.data
    for marker in forbidden:
        assert marker not in response.data


def test_conjugation_drill_page_is_served():
    client = app.test_client()

    response = client.get("/conjugation")

    assert response.status_code == 200
    assert b"Conjugation drill" in response.data
    assert b"id=\"auth-gate\"" in response.data
    assert b"id=\"back-button\"" in response.data
    assert b"check / recheck" in response.data
    assert b"server-passcode-input" not in response.data


def test_conjugation_drill_assets_are_served():
    client = app.test_client()

    response = client.get("/conjugation/assets/conjugation.js")

    assert response.status_code == 200
    assert b"passato prossimo" in response.data
    assert b"futuro semplice" in response.data
    assert b"/review/production/conjugation" in response.data
    assert b'frame_mode: "deterministic"' in response.data
    assert b"ArrowRight" in response.data
    assert b"previousChallenge" in response.data
    assert b"lastSubmitted" in response.data
    assert b"web pending" not in response.data


@pytest.mark.parametrize(
    ("path", "auth_src", "page_src"),
    [
        ("/capture", b'/capture/assets/auth.js', b'/capture/assets/capture.js'),
        ("/console", b'/console/assets/auth.js', b'/console/assets/words.js'),
        ("/conjugation", b'/conjugation/assets/auth.js', b'/conjugation/assets/conjugation.js'),
    ],
)
def test_web_pages_load_shared_auth_helper_before_page_script(path, auth_src, page_src):
    response = app.test_client().get(path)

    assert response.status_code == 200
    assert auth_src in response.data
    assert page_src in response.data
    assert response.data.index(auth_src) < response.data.index(page_src)


@pytest.mark.parametrize(
    "path",
    [
        "/capture/assets/auth.js",
        "/console/assets/auth.js",
        "/conjugation/assets/auth.js",
    ],
)
def test_shared_static_auth_helper_is_served_for_each_web_surface(path):
    response = app.test_client().get(path)

    assert response.status_code == 200
    assert b"global.AndiamoAuth" in response.data
    assert b"readServerAuthDetail" in response.data
    assert b"resolveApiBaseOverride" in response.data
    assert b"allowedOrigins.has(candidate.origin)" in response.data
    assert b"authHeaders" in response.data
    assert b"X-API-Key" in response.data


@pytest.mark.parametrize(
    "path",
    [
        "/capture/assets/capture.js",
        "/console/assets/words.js",
        "/conjugation/assets/conjugation.js",
    ],
)
def test_page_scripts_delegate_auth_bootstrap_to_shared_helper(path):
    response = app.test_client().get(path)

    assert response.status_code == 200
    assert b"readAndiamoAuthDetail" not in response.data
    assert b"X-API-Key" not in response.data
    assert b"andiamo_server_passcode" not in response.data
    assert b"words_console_api_key" not in response.data
    assert b"AUTH_BOOTSTRAP_TIMEOUT_MS" not in response.data


@pytest.mark.parametrize(
    "path",
    [
        "/capture/assets/capture.js",
        "/console/assets/words.js",
        "/conjugation/assets/conjugation.js",
    ],
)
def test_page_scripts_validate_api_base_overrides_before_auth_headers(path):
    response = app.test_client().get(path)

    assert response.status_code == 200
    assert b"AUTH.resolveApiBaseOverride" in response.data
    assert b"Ignoring unsafe Andiamo API override" in response.data
    assert b"return queryOverride;" not in response.data


def test_public_shell_route_whitelist_is_explicit():
    assert server.PUBLIC_EXACT_PATHS == EXPECTED_PUBLIC_EXACT_PATHS
    assert server.PUBLIC_PATH_PREFIXES == EXPECTED_PUBLIC_PATH_PREFIXES

    for path in EXPECTED_PUBLIC_EXACT_PATHS:
        assert server._is_public_shell_path(path)
    for prefix in EXPECTED_PUBLIC_PATH_PREFIXES:
        assert server._is_public_shell_path(f"{prefix}probe.js")

    private_examples = [
        "/health",
        "/lessons",
        "/lessons/generate/job-1",
        "/review/production/due",
        "/srs/stats",
    ]
    for path in private_examples:
        assert not server._is_public_shell_path(path)


def test_all_non_shell_routes_require_server_passcode(capture_files):
    client = app.test_client()
    methods_by_priority = ("GET", "POST", "PATCH", "DELETE", "PUT")

    for rule in app.url_map.iter_rules():
        path = _sample_route_path(rule.rule)
        if server._is_public_shell_path(path):
            continue
        method = next(
            candidate
            for candidate in methods_by_priority
            if candidate in rule.methods
        )
        kwargs = {"json": {}} if method in {"POST", "PATCH", "PUT"} else {}

        response = client.open(path, method=method, **kwargs)

        assert response.status_code == 401, f"{method} {path} is not passcode-gated"
        assert response.get_json() == AUTH_ERROR_BODY


def test_private_route_options_do_not_expose_response_bodies(capture_files):
    client = app.test_client()

    for rule in app.url_map.iter_rules():
        path = _sample_route_path(rule.rule)
        if server._is_public_shell_path(path):
            continue
        if "OPTIONS" not in rule.methods:
            continue

        response = client.open(path, method="OPTIONS")

        assert response.status_code in {200, 204}, f"OPTIONS {path} failed unexpectedly"
        assert response.get_data() == b"", f"OPTIONS {path} exposed a response body"


def test_all_private_routes_accept_valid_server_passcode_at_auth_gate(capture_files):
    methods_by_priority = ("GET", "POST", "PATCH", "DELETE", "PUT")

    for rule in app.url_map.iter_rules():
        path = _sample_route_path(rule.rule)
        if server._is_public_shell_path(path):
            continue
        method = next(
            candidate
            for candidate in methods_by_priority
            if candidate in rule.methods
        )
        with app.test_request_context(path, method=method, headers=AUTH_HEADERS, json={}):
            response = app.preprocess_request()

        assert response is None, f"{method} {path} rejected a valid passcode before route dispatch"


@pytest.mark.parametrize(
    ("method", "path", "kwargs"),
    [
        ("GET", "/health", {}),
        ("POST", "/save", {"json": {"original_text": "ciao", "translation": "hello"}}),
        ("PATCH", "/vocab/ciao", {"json": {"translation": "hello"}}),
        ("DELETE", "/lessons/missing-lesson", {}),
    ],
)
def test_representative_private_routes_accept_server_passcode(
    capture_files, method, path, kwargs
):
    response = app.test_client().open(path, method=method, headers=AUTH_HEADERS, **kwargs)

    assert response.status_code != 401


def test_save_returns_b1_classification_for_capture_ui(capture_files):
    client = app.test_client()

    response = client.post(
        "/save",
        json={
            "original_text": "parlare",
            "translation": "to speak",
            "example_sentence": "Parlo italiano ogni giorno.",
        },
        headers=AUTH_HEADERS,
    )

    assert response.status_code == 200
    payload = response.get_json()
    assert payload["status"] == "saved"
    assert payload["srs"]["canonical_key"] == "parlare"
    assert payload["srs"]["priority"] == "B1_CORE"
    assert payload["srs"]["b1_metadata"]["b1_category"] == "daily_routine"
    assert payload["srs"]["b1_metadata"]["b1_second_pass_status"] is None


def test_normal_save_increments_lookup_count_for_existing_word(capture_files):
    client = app.test_client()
    seed = client.post(
        "/save",
        json={"original_text": "ciao", "translation": "hello"},
        headers=AUTH_HEADERS,
    )
    assert seed.status_code == 200

    response = client.post(
        "/save",
        json={"original_text": "ciao", "translation": "hello"},
        headers=AUTH_HEADERS,
    )

    assert response.status_code == 200
    payload = response.get_json()
    assert payload["status"] == "saved"
    assert payload["srs"]["lookup_count"] == 2


def test_save_missing_only_requires_api_key(capture_files):
    response = app.test_client().post(
        "/save",
        json={
            "sync_mode": "missing_only",
            "original_text": "solo locale",
            "translation": "local only",
        },
    )

    assert response.status_code == 401


def test_save_missing_only_skips_existing_without_lookup_increment(capture_files):
    client = app.test_client()
    seed = client.post(
        "/save",
        json={"original_text": "ciao", "translation": "hello"},
        headers=AUTH_HEADERS,
    )
    assert seed.status_code == 200

    response = client.post(
        "/save",
        json={
            "sync_mode": "missing_only",
            "original_text": "ciao",
            "translation": "hello again",
            "srs_snapshot": {"lookup_count": 7},
        },
        headers=AUTH_HEADERS,
    )

    assert response.status_code == 200
    payload = response.get_json()
    assert payload["status"] == "skipped"
    assert payload["reason"] == "already_exists"
    assert payload["srs"]["lookup_count"] == 1

    words = client.get("/srs/words", headers=AUTH_HEADERS).get_json()["words"]
    assert words[0]["lookup_count"] == 1
    assert words[0]["translation"] == "hello"


def test_save_missing_only_creates_and_preserves_srs_snapshot(capture_files):
    client = app.test_client()
    response = client.post(
        "/save",
        json={
            "sync_mode": "missing_only",
            "original_text": "il bagaglio",
            "translation": "the luggage",
            "tags": ["travel"],
            "srs_snapshot": {
                "canonical_key": "il bagaglio",
                "original_texts": ["il bagaglio"],
                "translation": "the luggage",
                "tags": ["travel", "airport"],
                "notes": [{"text": "local note", "added_at": "2026-05-01T00:00:00+00:00"}],
                "lookup_count": 6,
                "review_count": 3,
                "interval_days": 8.0,
                "ease_factor": 2.8,
                "next_review_at": "2026-05-20T00:00:00+00:00",
                "consecutive_correct": 2,
                "production_srs": {
                    "status": "good",
                    "interval_days": 5.0,
                    "ease_factor": 2.7,
                    "next_due_at": "2026-05-21T00:00:00+00:00",
                    "consecutive_correct": 2,
                    "review_count": 2,
                },
                "b1_metadata": {
                    "priority": "B1_CORE",
                    "b1_category": "travel_logistics",
                    "b1_priority_reason": "Local reviewed travel word.",
                    "b1_priority_confidence": 1.0,
                    "b1_priority_source": "local_snapshot",
                },
            },
        },
        headers=AUTH_HEADERS,
    )

    assert response.status_code == 200
    payload = response.get_json()
    assert payload["status"] == "saved"
    assert payload["srs"]["lookup_count"] == 6
    assert payload["srs"]["priority"] == "B1_CORE"

    word = client.get(
        "/srs/words",
        headers=AUTH_HEADERS,
    ).get_json()["words"][0]
    assert word["lookup_count"] == 6
    assert word["review_count"] == 3
    assert word["interval_days"] == 8.0
    assert word["next_review_at"] == "2026-05-20T00:00:00+00:00"
    assert word["tags"] == ["travel", "airport"]
    assert word["b1_metadata"]["b1_category"] == "travel_logistics"


def test_normal_save_rejects_srs_snapshot_without_sync_mode(capture_files):
    response = app.test_client().post(
        "/save",
        json={
            "original_text": "ciao",
            "translation": "hello",
            "srs_snapshot": {"lookup_count": 10},
        },
        headers=AUTH_HEADERS,
    )

    assert response.status_code == 400
    assert "srs_snapshot requires" in response.get_json()["error"]


def test_save_applies_manual_b1_metadata_for_existing_word(capture_files):
    client = app.test_client()
    seed = client.post(
        "/save",
        json={"original_text": "parlare", "translation": "to speak"},
        headers=AUTH_HEADERS,
    )
    assert seed.status_code == 200
    assert seed.get_json()["srs"]["priority"] == "B1_CORE"

    response = client.post(
        "/save",
        json={
            "original_text": "parlare",
            "translation": "to speak",
            "b1_metadata": {
                "priority": "B1_NA",
                "b1_category": "uncategorized",
                "b1_priority_reason": "Manual Chrome extension override before save.",
                "b1_priority_confidence": 1.0,
                "b1_priority_source": "capture_webapp:manual_override",
            },
        },
        headers=AUTH_HEADERS,
    )

    assert response.status_code == 200
    payload = response.get_json()
    assert payload["srs"]["lookup_count"] == 2
    assert payload["srs"]["priority"] == "B1_NA"
    assert payload["srs"]["b1_metadata"]["b1_priority_source"] == "capture_webapp:manual_override"


def test_recent_merges_b1_classification_for_capture_sidebar(capture_files):
    client = app.test_client()
    client.post(
        "/save",
        json={
            "original_text": "menubrio",
            "translation": "handlebar typo",
            "example_sentence": "Il menubrio e rotto.",
        },
        headers=AUTH_HEADERS,
    )

    response = client.get("/recent?limit=1", headers=AUTH_HEADERS)

    assert response.status_code == 200
    word = response.get_json()["words"][0]
    assert word["canonical_key"] == "menubrio"
    assert word["priority"] == "B1_NA"
    assert word["b1_metadata"]["b1_category"] == "uncategorized"


def test_srs_tags_requires_auth_and_includes_legacy_capture_tags(capture_files):
    client = app.test_client()
    client.post(
        "/save",
        json={"original_text": "ciao", "translation": "hello", "tags": ["current"]},
        headers=AUTH_HEADERS,
    )
    client.post(
        "/save",
        json={"original_text": "grazie", "translation": "thanks", "tags": ["legacy"]},
        headers=AUTH_HEADERS,
    )

    response = client.get("/srs/tags", headers=AUTH_HEADERS)

    assert response.status_code == 200
    payload = response.get_json()
    assert payload["count"] == 2
    assert payload["tags"] == ["current", "legacy"]


def test_analyze_falls_back_to_openai_when_groq_fails(capture_files, monkeypatch):
    monkeypatch.setattr(
        server,
        "_analyze_text_with_groq",
        lambda _text: (_ for _ in ()).throw(RuntimeError("Groq 403")),
    )
    monkeypatch.setattr(
        server,
        "_analyze_text_with_openai",
        lambda text: {
            "translation": "every two",
            "example_sentence": f"{text} giorni",
            "verb_analysis": None,
        },
    )
    monkeypatch.setattr(
        server,
        "classify_b1_with_llm",
        lambda _entry: (_ for _ in ()).throw(RuntimeError("B1 preview unavailable")),
    )

    response = app.test_client().post(
        "/analyze",
        json={"text": "ogni due"},
        headers=AUTH_HEADERS,
    )

    assert response.status_code == 200
    payload = response.get_json()
    assert payload["translation"] == "every two"
    assert payload["example_sentence"] == "ogni due giorni"
    assert payload["priority"] == "B1_NA"
    assert payload["b1_metadata"]["priority"] == "B1_NA"


def test_analyze_includes_b1_priority_preview(capture_files, monkeypatch):
    monkeypatch.setattr(
        server,
        "_analyze_text_with_llm",
        lambda _text: {
            "translation": "to speak",
            "example_sentence": "Parlo italiano ogni giorno.",
            "example_translation": "I speak Italian every day.",
            "verb_analysis": {
                "is_verb": True,
                "infinitive": "parlare",
                "tense_description": "present",
            },
        },
    )
    monkeypatch.setattr(
        server,
        "classify_b1_with_llm",
        lambda _entry: {
            "priority": "B1_CORE",
            "b1_exam_priority": True,
            "b1_category": "daily_routine",
            "b1_priority_reason": "parlare is likely B1 speaking vocabulary.",
            "b1_priority_confidence": 0.94,
            "b1_priority_source": "b1_second_pass:scenario-llm",
        },
    )

    response = app.test_client().post(
        "/analyze",
        json={"text": "parlo"},
        headers=AUTH_HEADERS,
    )

    assert response.status_code == 200
    payload = response.get_json()
    assert payload["priority"] == "B1_CORE"
    assert payload["b1_metadata"]["b1_category"] == "daily_routine"


def test_analyze_uses_bulk_llm_alignment_for_b1_preview(capture_files, monkeypatch):
    captured = []
    monkeypatch.setattr(
        server,
        "_analyze_text_with_llm",
        lambda _text: {
            "translation": "antipasto",
            "cloze_word": "antipasto",
            "example_sentence": "L'antipasto era delizioso.",
            "example_translation": "The appetizer was delicious.",
            "verb_analysis": None,
        },
    )

    def fake_classifier(entry):
        captured.append(entry)
        return {
            "priority": "B1_CORE",
            "b1_exam_priority": True,
            "b1_category": "food_and_restaurants",
            "b1_priority_reason": "antipasto is likely B1 food vocabulary.",
            "b1_priority_confidence": 0.92,
            "b1_priority_source": "b1_second_pass:scenario-llm",
        }

    monkeypatch.setattr(server, "classify_b1_with_llm", fake_classifier)

    response = app.test_client().post(
        "/analyze",
        json={"text": "appetizer"},
        headers=AUTH_HEADERS,
    )

    assert response.status_code == 200
    payload = response.get_json()
    assert captured[0]["canonical_key"] == "antipasto"
    assert captured[0]["original_text"] == "antipasto"
    assert captured[0]["translation"] == "antipasto"
    assert payload["collection_text"] == "antipasto"
    assert payload["selected_text"] == "appetizer"
    assert payload["priority"] == "B1_CORE"
    assert payload["b1_metadata"]["b1_category"] == "food_and_restaurants"


def test_analyze_classifies_collected_italian_candidate_for_english_selection(
    capture_files, monkeypatch
):
    captured = []
    monkeypatch.setattr(
        server,
        "_analyze_text_with_llm",
        lambda _text: {
            "translation": "cameriere",
            "cloze_word": "cameriere",
            "example_sentence": "Le cameriere servono ai tavoli.",
            "example_translation": "The waitresses serve at the tables.",
            "verb_analysis": None,
        },
    )

    def fake_classifier(entry):
        captured.append(entry)
        return {
            "priority": "B1_CORE",
            "b1_exam_priority": True,
            "b1_category": "food_and_restaurants",
            "b1_priority_reason": "cameriere is likely B1 restaurant vocabulary.",
            "b1_priority_confidence": 0.94,
            "b1_priority_source": "b1_second_pass:scenario-llm",
        }

    monkeypatch.setattr(server, "classify_b1_with_llm", fake_classifier)

    response = app.test_client().post(
        "/analyze",
        json={"text": "waitresses"},
        headers=AUTH_HEADERS,
    )

    assert response.status_code == 200
    payload = response.get_json()
    assert captured[0]["canonical_key"] == "cameriere"
    assert captured[0]["original_text"] == "cameriere"
    assert captured[0]["original_texts"] == ["cameriere"]
    assert captured[0]["selected_text"] == "waitresses"
    assert payload["collection_text"] == "cameriere"
    assert payload["selected_text"] == "waitresses"
    assert payload["priority"] == "B1_CORE"


def test_analyze_keeps_selected_italian_when_translation_is_english(
    capture_files, monkeypatch
):
    captured = []
    monkeypatch.setattr(
        server,
        "_analyze_text_with_llm",
        lambda _text: {
            "translation": "to speak",
            "cloze_word": "Parlo",
            "example_sentence": "Parlo italiano ogni giorno.",
            "example_translation": "I speak Italian every day.",
            "verb_analysis": {
                "is_verb": True,
                "infinitive": "parlare",
                "tense_description": "present",
            },
        },
    )
    monkeypatch.setattr(
        server,
        "classify_b1_with_llm",
        lambda entry: captured.append(entry)
        or {
            "priority": "B1_CORE",
            "b1_exam_priority": True,
            "b1_category": "daily_routine",
            "b1_priority_reason": "parlare is likely B1 speaking vocabulary.",
            "b1_priority_confidence": 0.94,
            "b1_priority_source": "b1_second_pass:scenario-llm",
        },
    )

    response = app.test_client().post(
        "/analyze",
        json={"text": "parlo"},
        headers=AUTH_HEADERS,
    )

    assert response.status_code == 200
    payload = response.get_json()
    assert captured[0]["canonical_key"] == "parlare"
    assert captured[0]["original_text"] == "parlo"
    assert payload["collection_text"] == "parlo"
    assert "selected_text" not in payload


def test_analyze_internal_errors_are_redacted(capture_files, monkeypatch):
    monkeypatch.setattr(
        server,
        "_analyze_text_with_llm",
        lambda _text: (_ for _ in ()).throw(RuntimeError("/home/example/llm.log failed")),
    )

    response = app.test_client().post(
        "/analyze",
        json={"text": "ciao"},
        headers=AUTH_HEADERS,
    )

    assert response.status_code == 500
    payload = response.get_json()
    assert payload["error"] == server.GENERIC_SERVER_ERROR
    assert "/home/example/llm.log failed" not in payload["error"]


def test_save_internal_errors_are_redacted(capture_files, monkeypatch):
    monkeypatch.setattr(
        server.vocab_store,
        "upsert_word",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            RuntimeError("Traceback: /tmp/srs_vocab.json failed")
        ),
    )

    response = app.test_client().post(
        "/save",
        json={"original_text": "ciao", "translation": "hello"},
        headers=AUTH_HEADERS,
    )

    assert response.status_code == 500
    payload = response.get_json()
    assert payload["error"] == server.GENERIC_SERVER_ERROR
    assert "Traceback: /tmp/srs_vocab.json failed" not in payload["error"]


def test_vocab_patch_internal_errors_are_redacted(capture_files, monkeypatch):
    client = app.test_client()
    seed = client.post(
        "/save",
        json={"original_text": "ciao", "translation": "hello"},
        headers=AUTH_HEADERS,
    )
    assert seed.status_code == 200
    monkeypatch.setattr(
        server.vocab_store,
        "patch_vocab",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            RuntimeError("/home/example/patch-vocab.log failed")
        ),
    )

    response = client.patch(
        "/vocab/ciao",
        json={"translation": "hi"},
        headers=AUTH_HEADERS,
    )

    assert response.status_code == 500
    payload = response.get_json()
    assert payload["error"] == server.GENERIC_SERVER_ERROR
    assert "/home/example/patch-vocab.log failed" not in payload["error"]


def test_vocab_patch_conflict_error_redacts_new_key(capture_files, monkeypatch):
    monkeypatch.setattr(
        server.vocab_store,
        "patch_vocab",
        lambda *args, **kwargs: (None, "conflict"),
    )

    response = app.test_client().patch(
        "/vocab/ciao",
        json={"new_canonical_key": "/home/example/private/key"},
        headers=AUTH_HEADERS,
    )

    assert response.status_code == 409
    payload = response.get_json()
    assert payload["error"] == server.VOCAB_CONFLICT_ERROR
    assert "/home/example/private/key" not in payload["error"]


def test_b1_preview_counts_core_plus_and_na_for_console(capture_files):
    client = app.test_client()
    client.post(
        "/save",
        json={"original_text": "parlare", "translation": "to speak"},
        headers=AUTH_HEADERS,
    )
    client.post(
        "/save",
        json={"original_text": "menubrio", "translation": "handlebar typo"},
        headers=AUTH_HEADERS,
    )

    response = client.post(
        "/srs/b1/preview",
        json={"canonical_keys": ["parlare", "menubrio"]},
        headers=AUTH_HEADERS,
    )

    assert response.status_code == 200
    payload = response.get_json()
    assert payload["count"] == 2
    assert payload["b1_practice_count"] == 1
    assert payload["b1_na_count"] == 1


def test_b1_preview_internal_errors_are_redacted(capture_files, monkeypatch):
    monkeypatch.setattr(
        server,
        "_filter_b1_words",
        lambda _data: (_ for _ in ()).throw(RuntimeError("/home/example/b1.csv failed")),
    )

    response = app.test_client().post(
        "/srs/b1/preview",
        json={"canonical_keys": ["ciao"]},
        headers=AUTH_HEADERS,
    )

    assert response.status_code == 500
    payload = response.get_json()
    assert payload["error"] == server.GENERIC_SERVER_ERROR
    assert "/home/example/b1.csv failed" not in payload["error"]


def test_b1_preview_can_force_clean_reclassification(capture_files):
    client = app.test_client()
    client.post(
        "/save",
        json={"original_text": "stretta", "translation": "narrow"},
        headers=AUTH_HEADERS,
    )
    client.post(
        "/srs/b1/mark",
        json={"canonical_key": "stretta", "priority": "B1_CORE"},
        headers=AUTH_HEADERS,
    )

    response = client.post(
        "/srs/b1/preview",
        json={"canonical_keys": ["stretta"], "force_reclassify": True},
        headers=AUTH_HEADERS,
    )

    assert response.status_code == 200
    payload = response.get_json()
    assert payload["classifications"][0]["b1_metadata"]["priority"] == "B1_NA"


def test_b1_audit_is_dry_run_and_reports_changed_rows(capture_files):
    client = app.test_client()
    client.post(
        "/save",
        json={"original_text": "stretta", "translation": "narrow"},
        headers=AUTH_HEADERS,
    )
    client.post(
        "/srs/b1/mark",
        json={"canonical_key": "stretta", "priority": "B1_CORE"},
        headers=AUTH_HEADERS,
    )

    response = client.post(
        "/srs/b1/audit",
        json={"canonical_keys": ["stretta"]},
        headers=AUTH_HEADERS,
    )

    assert response.status_code == 200
    payload = response.get_json()
    assert payload["dry_run"] is True
    assert payload["changed_count"] == 1
    assert payload["rows"][0]["current_priority"] == "B1_CORE"
    assert payload["rows"][0]["proposed_priority"] == "B1_NA"
    assert "b1_primer.md" in payload["classification_basis"]


def test_b1_llm_audit_uses_exam_likelihood_question(capture_files, monkeypatch):
    client = app.test_client()
    client.post(
        "/save",
        json={"original_text": "evitare", "translation": "to avoid"},
        headers=AUTH_HEADERS,
    )
    client.post(
        "/save",
        json={"original_text": "il bagaglio", "translation": "the luggage"},
        headers=AUTH_HEADERS,
    )

    def fake_llm_batch(entries):
        rows = []
        for entry in entries:
            rows.append(
                server._build_llm_audit_row(
                    entry,
                    {
                        "priority": "B1_CORE",
                        "b1_category": "travel_logistics"
                        if entry["canonical_key"] == "il bagaglio"
                        else "problems_and_solutions",
                        "b1_priority_reason": (
                            f"{entry['canonical_key']} is likely useful B1 exam vocabulary, "
                            "not too obscure."
                        ),
                        "b1_priority_confidence": 0.94,
                    },
                    "test-groq-model",
                )
            )
        return rows

    monkeypatch.setattr(server, "audit_b1_batch_with_llm", fake_llm_batch)
    monkeypatch.setattr(server, "_b1_classifier_model", lambda: "test-groq-model")

    response = client.post(
        "/srs/b1/audit/llm",
        json={"canonical_keys": ["evitare", "il bagaglio"]},
        headers=AUTH_HEADERS,
    )

    assert response.status_code == 200
    payload = response.get_json()
    assert payload["dry_run"] is True
    assert payload["audit_mode"] == "llm_exam_likelihood"
    assert payload["provider"] == "groq"
    assert payload["model"] == "test-groq-model"
    assert "Is this likely" in payload["question"]
    assert payload["proposed_counts"] == {"B1_CORE": 2}
    assert [row["proposed_priority"] for row in payload["rows"]] == ["B1_CORE", "B1_CORE"]
    assert "likely useful B1 exam vocabulary" in payload["rows"][0]["proposed_justification"]


def test_b1_classifier_default_model_is_cheap(monkeypatch):
    monkeypatch.delenv("B1_CLASSIFIER_MODEL", raising=False)

    assert server._b1_classifier_model() == "llama-3.1-8b-instant"

    monkeypatch.setenv("B1_CLASSIFIER_MODEL", "custom-test-model")

    assert server._b1_classifier_model() == "custom-test-model"


def test_b1_llm_audit_matches_article_stripped_row_keys(capture_files, monkeypatch):
    captured = {}

    def fake_groq_chat(feature, **kwargs):
        captured["feature"] = feature
        captured.update(kwargs)
        content = server.json.dumps(
            {
                "rows": [
                    {
                        "canonical_key": "appuntamento",
                        "priority": "B1_CORE",
                        "b1_category": "making_plans",
                        "b1_subcategory": "appointments_and_arrangements",
                        "b1_priority_reason": "A common B1 appointment-planning noun.",
                        "b1_priority_confidence": 0.93,
                    }
                ]
            }
        )
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=content))]
        )

    monkeypatch.delenv("B1_CLASSIFIER_MODEL", raising=False)
    monkeypatch.setattr(server, "_groq_chat", fake_groq_chat)

    rows = server.audit_b1_batch_with_llm(
        [
            {
                "canonical_key": "l'appuntamento",
                "original_text": "l'appuntamento",
                "translation": "the appointment",
            }
        ]
    )

    assert captured["feature"] == "b1_audit"
    assert captured["model"] == "llama-3.1-8b-instant"
    assert rows[0]["proposed_priority"] == "B1_CORE"
    assert rows[0]["proposed_category"] == "making_plans"
    assert rows[0]["model"] == "llama-3.1-8b-instant"


def test_b1_llm_audit_accepts_single_object_response(capture_files, monkeypatch):
    captured = {}

    def fake_groq_chat(feature, **kwargs):
        captured["feature"] = feature
        captured.update(kwargs)
        content = server.json.dumps(
            {
                "canonical_key": "acqua",
                "priority": "B1_CORE",
                "b1_category": "food_and_restaurants",
                "b1_subcategory": "ordering_food_restaurants",
                "b1_priority_reason": "Acqua is common B1 food and service vocabulary.",
                "b1_priority_confidence": 0.95,
            }
        )
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=content))]
        )

    monkeypatch.setattr(server, "_groq_chat", fake_groq_chat)

    rows = server.audit_b1_batch_with_llm(
        [
            {
                "canonical_key": "acqua",
                "original_text": "Acqua",
                "translation": "Water",
            }
        ]
    )

    assert captured["feature"] == "b1_audit"
    assert rows[0]["proposed_priority"] == "B1_CORE"
    assert rows[0]["proposed_category"] == "food_and_restaurants"


def test_b1_llm_audit_accepts_uploaded_entries_without_writing(capture_files, monkeypatch):
    captured = []

    def fake_llm_batch(entries):
        captured.extend(entries)
        return [
            server._build_llm_audit_row(
                entries[0],
                {
                    "priority": "B1_CORE",
                    "b1_category": "travel_logistics",
                    "b1_priority_reason": "bagaglio is likely B1 travel vocabulary.",
                    "b1_priority_confidence": 0.96,
                },
                "test-groq-model",
            )
        ]

    monkeypatch.setattr(server, "audit_b1_batch_with_llm", fake_llm_batch)

    response = app.test_client().post(
        "/srs/b1/audit/llm",
        json={
            "entries": [
                {
                    "canonical_key": "il bagaglio",
                    "original_text": "il bagaglio",
                    "translation": "the luggage",
                }
            ]
        },
        headers=AUTH_HEADERS,
    )

    assert response.status_code == 200
    assert captured[0]["canonical_key"] == "il bagaglio"
    assert response.get_json()["rows"][0]["proposed_priority"] == "B1_CORE"
    words_response = app.test_client().get("/srs/words", headers=AUTH_HEADERS)
    assert words_response.get_json()["count"] == 0


def test_second_pass_classifier_uses_bulk_llm_audit_path(capture_files, monkeypatch):
    captured = []

    def fake_llm_batch(entries):
        captured.extend(entries)
        return [
            server._build_llm_audit_row(
                entries[0],
                {
                    "priority": "B1_CORE",
                    "b1_category": "food_and_restaurants",
                    "b1_subcategory": "ordering_food_restaurants",
                    "b1_priority_reason": "antipasto is likely B1 food vocabulary.",
                    "b1_priority_confidence": 0.92,
                },
                "test-groq-model",
            )
        ]

    monkeypatch.setattr(server, "audit_b1_batch_with_llm", fake_llm_batch)

    metadata = server.classify_b1_with_llm(
        {
            "canonical_key": "appetizer",
            "original_text": "appetizer",
            "translation": "antipasto",
        }
    )

    assert captured[0]["translation"] == "antipasto"
    assert metadata["priority"] == "B1_CORE"
    assert metadata["b1_category"] == "food_and_restaurants"
    assert metadata["b1_subcategory"] == "ordering_food_restaurants"
    assert metadata["b1_priority_source"] == "b1_second_pass:scenario-llm"


def test_manual_b1_mark_updates_capture_classification(capture_files):
    client = app.test_client()
    client.post(
        "/save",
        json={"original_text": "dappertutto", "translation": "everywhere"},
        headers=AUTH_HEADERS,
    )

    response = client.post(
        "/srs/b1/mark",
        json={"canonical_key": "dappertutto", "priority": "B1_CORE"},
        headers=AUTH_HEADERS,
    )

    assert response.status_code == 200
    payload = response.get_json()
    assert payload["status"] == "updated"
    assert payload["priority"] == "B1_CORE"
    assert payload["b1_metadata"]["b1_exam_priority"] is True
    assert payload["b1_metadata"]["b1_priority_source"] == "capture_webapp:manual_override"
    assert payload["b1_metadata"]["b1_second_pass_status"] == "manual_override"

    recent = client.get("/recent?limit=1", headers=AUTH_HEADERS).get_json()["words"][0]
    assert recent["canonical_key"] == "dappertutto"
    assert recent["priority"] == "B1_CORE"


def test_save_low_confidence_na_queues_second_pass(capture_files, monkeypatch):
    started = []
    monkeypatch.setattr(server, "_start_b1_second_pass_async", lambda key: started.append(key))

    response = app.test_client().post(
        "/save",
        json={"original_text": "dappertutto", "translation": "everywhere"},
        headers=AUTH_HEADERS,
    )

    assert response.status_code == 200
    payload = response.get_json()
    assert payload["srs"]["priority"] == "B1_NA"
    assert payload["srs"]["b1_metadata"]["b1_second_pass_status"] == "pending"
    assert started == ["dappertutto"]


def test_second_pass_can_promote_low_confidence_na(capture_files, monkeypatch):
    client = app.test_client()
    client.post(
        "/save",
        json={"original_text": "dappertutto", "translation": "everywhere"},
        headers=AUTH_HEADERS,
    )

    monkeypatch.setattr(
        server,
        "classify_b1_with_llm",
        lambda _entry: {
            "priority": "B1_CORE",
            "b1_exam_priority": True,
            "b1_category": "daily_routine",
            "b1_priority_reason": "Useful B1 place/frequency adverb.",
            "b1_priority_confidence": 0.86,
            "b1_priority_source": "test",
        },
    )

    server._run_b1_second_pass_for_key("dappertutto")

    recent = client.get("/recent?limit=1", headers=AUTH_HEADERS).get_json()["words"][0]
    assert recent["priority"] == "B1_CORE"
    assert recent["b1_metadata"]["b1_second_pass_status"] == "complete"


def test_manual_b1_mark_rejects_bad_priority(capture_files):
    response = app.test_client().post(
        "/srs/b1/mark",
        json={"canonical_key": "dappertutto", "priority": "B2"},
        headers=AUTH_HEADERS,
    )

    assert response.status_code == 400


def test_patch_vocab_updates_srs_and_recent_typo(capture_files):
    client = app.test_client()
    client.post(
        "/save",
        json={
            "original_text": "riescere",
            "translation": "to manage",
            "verb_analysis": {"is_verb": True, "infinitive": "riescere"},
        },
        headers=AUTH_HEADERS,
    )

    response = client.patch(
        "/vocab/riescere",
        json={"new_canonical_key": "riuscire", "translation": "to succeed"},
        headers=AUTH_HEADERS,
    )

    assert response.status_code == 200
    payload = response.get_json()
    assert payload["entry"]["canonical_key"] == "riuscire"
    assert payload["entry"]["original_texts"] == ["riuscire"]
    assert payload["entry"]["verb_analysis"]["infinitive"] == "riuscire"
    assert payload["legacy_updates"] == 3

    recent = client.get("/recent?limit=1", headers=AUTH_HEADERS).get_json()["words"][0]
    assert recent["canonical_key"] == "riuscire"
    assert recent["italian_text"] == "riuscire"
    assert recent["translation"] == "to succeed"


def test_patch_vocab_updates_recent_note(capture_files):
    client = app.test_client()
    client.post(
        "/save",
        json={
            "original_text": "dappertutto",
            "translation": "everywhere",
            "user_note": "old note",
        },
        headers=AUTH_HEADERS,
    )

    response = client.patch(
        "/vocab/dappertutto",
        json={"user_note": "new note"},
        headers=AUTH_HEADERS,
    )

    assert response.status_code == 200
    payload = response.get_json()
    assert payload["entry"]["notes"][-1]["text"] == "new note"
    assert payload["legacy_updates"] == 1

    recent = client.get("/recent?limit=1", headers=AUTH_HEADERS).get_json()["words"][0]
    assert recent["user_note"] == "new note"


def test_lesson_generation_job_errors_are_redacted(capture_files, monkeypatch):
    monkeypatch.setattr(
        server.lesson_generator,
        "generate_lesson",
        lambda **kwargs: (_ for _ in ()).throw(
            RuntimeError("/home/example/lesson-generation.log failed")
        ),
    )
    job_id = "job-redacted"
    created_at = "2026-05-25T00:00:00+00:00"

    server._run_generation(
        job_id,
        "travel",
        "",
        "B1 level",
        ["alloy", "echo"],
        0,
        created_at,
    )

    response = app.test_client().get(f"/lessons/generate/{job_id}", headers=AUTH_HEADERS)

    assert response.status_code == 200
    payload = response.get_json()
    assert payload["status"] == "error"
    assert payload["error"] == server.LESSON_GENERATION_ERROR
    assert "/home/example/lesson-generation.log failed" not in payload["error"]
    assert payload["diagnostic"]["failed_stage"] == "pending"
    assert payload["diagnostic"]["exception_type"] == "RuntimeError"
    assert payload["diagnostic"]["exception_message"] == "<redacted-path> failed"
    assert "/home/example/lesson-generation.log failed" not in payload["diagnostic"][
        "exception_message"
    ]


def test_lesson_job_read_errors_are_redacted(capture_files):
    job_path = server.os.path.join(server.JOBS_DIR, "bad-job.json")
    with open(job_path, "w", encoding="utf-8") as f:
        f.write("{not-json")

    response = app.test_client().get("/lessons/generate/bad-job", headers=AUTH_HEADERS)

    assert response.status_code == 500
    payload = response.get_json()
    assert payload["error"] == server.GENERIC_SERVER_ERROR
    assert "not-json" not in payload["error"]
