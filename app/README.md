# Andiamo — Mobile App

The iOS app for [Andiamo](../README.md), the vocabulary funnel for the Italian
**B1** certification. It is the center of gravity for the product: capture,
audio lessons with synced captions, recognition review, production drills,
dictionary lookup, and a focus timer — all talking to the Andiamo backend.

It is a React Native / Expo app that uses **native modules**, so it runs as an
**Expo dev client** (not Expo Go).

## Don't set this up standalone

The app is wired to a backend by the repo's **guided installer**, which
provisions the server key, deploys the backend, and bakes the right URL and
passcode into the build. Start there:

```bash
# from the repo root
scripts/deploy_andiamo_interactive.sh      # menu item 4 builds the iOS app
```

See the [Quickstart](../docs/quickstart.md) for the full flow.

## Building directly

Once your root `.env` has a backend URL and passcode (the installer writes
these), build and run the dev client with:

```bash
cd app
npm ci
./deploy.sh                                 # npx expo run:ios under the hood
```

Useful flags (also settable via env): `--device <name|udid>`
(`ANDIAMO_IOS_DEVICE`), `--configuration <Debug|Release>`
(`ANDIAMO_IOS_CONFIGURATION`), and `--clean-prebuild` to regenerate native
projects. Use `--clean-prebuild` after pulling native config changes, including
the Xcode 26 `fmt` build fix. After the first native build, iterate on JS with:

```bash
npx expo start --dev-client
```

The deep build/deploy reference is in [docs/mobile.md](../docs/mobile.md).

## How the server key works

The app does not store a login. Instead, it is built with two public Expo
variables baked in from your environment:

- `EXPO_PUBLIC_ANDIAMO_SERVER_URL` — the backend it talks to. After deploy this
  is your remote `https://<your-app>.fly.dev`; for local development it is
  `http://localhost:8080`.
- `EXPO_PUBLIC_ANDIAMO_SERVER_PASSCODE` — the **server key**. The app sends it as
  the `X-API-Key` header on every request to a private backend route.

`app/deploy.sh` derives both from the root `.env` (`ANDIAMO_SERVER_URL` /
`ANDIAMO_SERVER_PASSCODE`) at build time, so the installed app is already pointed
at the right backend with the right key. To rotate the key, re-run the
installer's full deploy and rebuild the app. See
[Configuration](../docs/configuration.md) for the variable reference.

## Notes

- Bundle identifier `dev.andiamo.mobile`; local state in `AsyncStorage`; deep
  links via `andiamo://`.
- Firebase services and bundled crash reporting are intentionally absent from
  the public default.

## License

MIT. See [LICENSE](../LICENSE).
