# Mobile

The Andiamo app is a React Native / Expo app that uses **native modules**, so it
runs as an **Expo dev client** — not Expo Go. You do not assemble the build by
hand: the repo ships `app/deploy.sh`, and the [guided installer](quickstart.md)
drives it for you (menu item **4) Deploy iPhone app only**, or as part of a full
deploy). This page explains what that script does and how to drive it directly.

## Prerequisites

- **macOS with Xcode** (iOS deployment target 17.0) and the iOS Simulator.
- **Node.js** and the npm dependencies (`cd app && npm ci`).
- A backend to talk to. After you run the backend deploy, that is your remote
  Fly URL; for app-only work you can point at a local backend instead.

## One command

```bash
app/deploy.sh
```

That is the whole happy path. The script:

1. **Loads your environment**, in priority order: explicit shell variables, then
   `EXPO_PUBLIC_*` values, then the private `ANDIAMO_*` fallbacks, then built-in
   defaults. It reads the root `.env`, then `app/.env`, then `app/.env.local`.
2. **Resolves the backend wiring** the app will be built with:
   - `EXPO_PUBLIC_ANDIAMO_SERVER_URL` from `ANDIAMO_SERVER_URL`
     (default `http://localhost:8080`).
   - `EXPO_PUBLIC_ANDIAMO_SERVER_PASSCODE` from `ANDIAMO_SERVER_PASSCODE`
     (or legacy `LESSON_API_KEY`).
3. **Prints a summary** of the server URL, whether a passcode is set, the target
   device, and the configuration — so you can confirm before it builds.
4. **Builds and runs** the iOS dev client: `npx expo run:ios`, passing
   `--device` and `--configuration` when provided.

Because the URL and passcode are baked in at build time, the app you install is
already pointed at the right backend with the right key.

## Flags

| Flag | Env equivalent | Effect |
| --- | --- | --- |
| `--device VALUE` | `ANDIAMO_IOS_DEVICE` | Device name or UDID passed to `npx expo run:ios --device`. Omit to let Expo/Xcode choose (typically the Simulator). |
| `--configuration VALUE` | `ANDIAMO_IOS_CONFIGURATION` | Xcode configuration, e.g. `Debug` or `Release`. |
| `--clean-prebuild` | — | Runs `CI=1 npx expo prebuild --clean` first — regenerates the native projects. Use after changing native config or dependencies. |
| `--help` / `-h` | — | Usage. |

```bash
# Build onto a specific physical device in Release, regenerating native projects
app/deploy.sh --device "iPhone 15" --configuration Release --clean-prebuild
```

## Connecting to the remote backend

After the backend deploy, your backend is **remote on Fly.io**
(`https://<your-app>.fly.dev`), not localhost. The installer writes
`ANDIAMO_SERVER_URL` and `ANDIAMO_SERVER_PASSCODE` into the root `.env` and
`app/deploy.sh` picks them up automatically, so a normal install already targets
the deployed server. To point a build at a **local** backend during development,
set `ANDIAMO_SERVER_URL=http://localhost:8080` (and matching passcode) in your
environment or `app/.env.local` before running the script.

## Iterating after the first build

The native dev client only needs to be (re)built when native code or
configuration changes. For day-to-day JavaScript work, build once and then run
the Metro bundler:

```bash
npx expo start --dev-client
```

For a clean rebuild after dependency or native changes, re-run with
`--clean-prebuild`. Android follows the same pattern via `npx expo run:android`.

## Troubleshooting

If Xcode 26 fails while compiling `Pods/fmt` with `format-inl.h` errors like
`call to consteval function is not a constant expression`, regenerate the native
project so the Podfile patch from `app/plugins/withFmtXcode26Fix.js` is applied:

```bash
app/deploy.sh --clean-prebuild
```

## App configuration notes

- Bundle identifier: `dev.andiamo.mobile`; local state is stored in
  `AsyncStorage`; deep links use `andiamo://`.
- Firebase services and bundled crash reporting are intentionally **not** part of
  the public default. Add analytics or crash reporting only as an explicit,
  documented integration with its own config and privacy review.

## Screenshots

Capture from a Simulator with a demo learner profile. Keep notification banners,
personal device names, account avatars, and real URLs out of any image.
