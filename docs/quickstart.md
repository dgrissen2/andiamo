# Quickstart

```bash
git clone https://github.com/<owner>/andiamo.git
cd andiamo
cp .env.example .env
python3 -m venv .venv
source .venv/bin/activate
pip install -r translation_helper/requirements-dev.txt
pytest translation_helper -q
cd app
npm ci
npm test -- --runInBand
npx expo run:ios
npx expo start --dev-client
```

The mobile app uses native modules, so the default path is an Expo dev-client
build, not Expo Go.
