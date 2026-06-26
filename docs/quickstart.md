# Quickstart

Andiamo is not a single binary — it is a small backend plus a mobile app, a
Chrome extension, and a few web consoles. To avoid wiring those together by
hand, the repository ships a **guided interactive installer**:

```bash
scripts/deploy_andiamo_interactive.sh
```

This is the supported way to set Andiamo up. It provisions a server passcode,
deploys the backend to Fly.io, cascades the generated URL and passcode into the
mobile app and the Chrome extension, builds the iOS dev client, and smoke-tests
the result. The rest of this page walks through what it does and what you need
first.

> Want to poke at the code without deploying anything? Jump to
> [Local-only smoke check](#local-only-smoke-check-no-keys) at the bottom — it
> runs the test suites with no accounts and no keys.

## 1. Accounts and API keys you will need

Live analysis, lesson generation, and audio **require** paid provider keys.
This is not optional: without them the backend boots, the UIs load, and the
no-key smoke tests pass, but anything that calls a model fails closed with a
configuration error. Plan on signing up for all four services below. Each is
pay-as-you-go and inexpensive at personal-use volume.

| Service | What Andiamo uses it for | Sign up | Cost shape |
| --- | --- | --- | --- |
| **OpenAI** | Lesson dialogue + exercise generation, Whisper transcription, complex fallbacks (GPT-4o) | <https://platform.openai.com/signup> | Pay-as-you-go per token; only used for the heavy generation steps |
| **Groq** | Fast, cheap word triage and B1 exam-likelihood classification (Llama models) | <https://console.groq.com/> | Pay-as-you-go; pennies — chosen specifically for low cost and low latency |
| **ElevenLabs** | Italian text-to-speech voices for audio lessons | <https://elevenlabs.io/> | Lowest paid tier; the one service with a modest monthly plan rather than pure usage billing |
| **Fly.io** | Hosting the backend (Docker container + a small persistent volume) | <https://fly.io/app/sign-up> | Free-tier friendly; the installer scales the machine to zero when idle |

### Keeping the cost down

Cost control is a first-class design goal, and the defaults lean cheap:

- **The right model for the job.** Groq Llama models do the high-volume,
  low-value work (classifying whether a word is even worth keeping). GPT-4o is
  reserved for the genuinely hard generation. Conjugation never touches an LLM
  at all — it uses the local `verbecc` library.
- **A hard daily spend cap.** The generated `fly.toml` sets
  `GLOBAL_DAILY_CAP_USD = '1.00'`, and the backend enforces a per-user daily cap
  on top of that. Generation fails closed when a cap is hit rather than running
  up a bill.
- **Scale to zero.** The Fly machine is configured with
  `auto_stop_machines = 'stop'` and `min_machines_running = 0`, so you only pay
  for compute while you are actually using it.

## 2. Get the code and the environment file

```bash
git clone https://github.com/dgrissen2/andiamo.git
cd andiamo
cp .env.example .env
```

Open `.env` and paste in the three provider keys you created above:

```bash
OPENAI_API_KEY=sk-...
GROQ_API_KEY=gsk_...
ELEVENLABS_API_KEY=...
```

Leave the `ANDIAMO_SERVER_URL` and `ANDIAMO_SERVER_PASSCODE` lines blank for
now — **the installer generates and writes those for you.** See
[Configuration](configuration.md) for the full variable reference, including
the optional Fly and iOS knobs (`ANDIAMO_FLY_APP_NAME`, `ANDIAMO_FLY_REGION`,
`ANDIAMO_IOS_DEVICE`, …) you can set to make the installer fully
non-interactive.

You will also need the two CLIs the installer drives:

- The **Fly CLI** (`flyctl`) — install from <https://fly.io/docs/flyctl/install/>,
  then `fly auth login`.
- The **Expo / React Native** toolchain for the iOS build — Node.js plus Xcode
  on macOS. See [Mobile](mobile.md) for details.

## 3. Run the guided installer

```bash
scripts/deploy_andiamo_interactive.sh
```

Run with no arguments to get the menu:

```
1) Full deploy WITH key rotation
2) Redeploy server WITHOUT key rotation
3) Configure/reload Chrome extension only
4) Deploy iPhone app only
5) Run server smoke tests only
6) Open capture/console/conjugation
7) Copy current server passcode to clipboard
q) Quit
```

For a first-time setup, choose **`1) Full deploy WITH key rotation`**. That runs
the whole chain end to end:

1. **Server key (passcode) setup.** This is where setup really begins. The
   installer calls the backend deploy with passcode rotation, which generates a
   strong random passcode (`secrets.token_urlsafe(36)`), writes it to your root
   `.env` as `ANDIAMO_SERVER_PASSCODE`, and uploads it to Fly as a secret. This
   passcode is the shared key every client sends in the `X-API-Key` header to
   reach private routes. Treat it like a password.
2. **Backend deploy to Fly.io.** If you have no `fly.toml` yet, the deploy
   prompts you for an app name, region, and volume name, then writes a
   `fly.toml`, creates the Fly app and a persistent volume (mounted at `/data`),
   uploads your provider keys as Fly secrets, and runs `fly deploy`. Your
   backend URL becomes `https://<your-app>.fly.dev`, which the installer writes
   back into `.env` as `ANDIAMO_SERVER_URL`.
3. **Extension config cascade.** The installer regenerates the Chrome
   extension's `local-config.json` from `.env`, so the extension points at your
   remote backend with the right passcode.
4. **iOS app build.** It then offers to build and run the iOS dev client via
   `app/deploy.sh`, baking the same remote URL and passcode into the app
   (`EXPO_PUBLIC_ANDIAMO_SERVER_URL` / `EXPO_PUBLIC_ANDIAMO_SERVER_PASSCODE`).
5. **Smoke test.** Finally it offers to hit the live server: public UI routes
   should return `200`, private routes should return `401` without the passcode
   and `200` with it.

Each step is a yes/no prompt with a sensible default, so you can accept the full
run or pick only the pieces you need. The individual menu items (3–5) and the
direct modes (`scripts/deploy_andiamo_interactive.sh app`,
`… extension`, `… smoke`, `… passcode`) let you re-run any single stage later —
for example, `redeploy` ships new backend code **without** rotating the key, so
existing clients keep working.

### After this step, your backend is remote

Once the Fly deploy succeeds, **the backend lives at `https://<your-app>.fly.dev`,
not on `localhost`.** The mobile app and the Chrome extension are configured to
talk to that remote URL. You only run a local backend if you are doing backend
development (see below).

## 4. Use it

- **Mobile app:** launches in the iOS Simulator (or on a device if you set
  `ANDIAMO_IOS_DEVICE`). See [Mobile](mobile.md).
- **Chrome extension:** after the config cascade, open `chrome://extensions`,
  enable developer mode, and load `translation_helper/extension` as an unpacked
  extension. Select Italian text on any page and capture it into the funnel.
  (Menu item `3` reopens this page for you.)
- **Web consoles:** the backend serves `/capture`, `/console`, and
  `/conjugation` for keyboard-first capture, batch cleanup, and conjugation
  drills. Menu item `6` opens them.

## Local-only smoke check (no keys)

If you just want to verify the repo builds and the tests pass without creating
any accounts, you can exercise the no-key path:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r translation_helper/requirements-dev.txt
pytest translation_helper/test_public_quickstart.py -q

cd app
npm ci
npm test -- --runInBand
npm audit --audit-level high
```

To run the backend locally for development, start it on port 8080:

```bash
uvicorn asgi_app:app --host 0.0.0.0 --port 8080
```

Local UI routes and the public smoke tests work without keys. Live analysis,
lesson generation, and audio generation are expected to fail closed with a
configuration error until you add the provider keys from step 1.
