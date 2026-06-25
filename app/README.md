# Italian Lesson Player - iOS App

A simple React Native Expo app for learning Italian with audio lessons, synchronized subtitles, and interactive exercises.

## Features

- 📚 **10 Bundled Lessons** - All lesson content included in the app
- 🎵 **Audio Playback** - Play/pause with progress tracking
- ⚡ **Speed Control** - Adjust playback speed (0.5x, 0.75x, 1x, 1.25x, 1.5x)
- 📝 **Synchronized Subtitles** - Italian subtitles sync with audio
- ✏️ **Interactive Exercises** - Multiple choice and fill-in-the-blank questions
- ✅ **Answer Validation** - Instant feedback on correct/incorrect answers

## Setup & Installation

### Prerequisites

- Node.js (v14 or higher)
- npm or yarn
- iOS Simulator (Xcode) or Expo Go app on iPhone

### Install Dependencies

```bash
cd app
npm install
```

## Running the App

### Option 1: iOS Simulator (Requires macOS + Xcode)

```bash
npm run ios
```

This will:
1. Start the Expo development server
2. Launch iOS Simulator
3. Install and run the app

### Option 2: Expo Go on iPhone (Easiest!)

1. Install **Expo Go** from the App Store on your iPhone
2. Start the development server:
   ```bash
   npx expo start
   ```
3. Scan the QR code with your iPhone camera
4. The app will open in Expo Go

## Building for Production

### Create Standalone iOS App

1. Install EAS CLI:
   ```bash
   npm install -g eas-cli
   ```

2. Configure EAS:
   ```bash
   eas build:configure
   ```

3. Build for iOS:
   ```bash
   eas build --platform ios
   ```

4. Follow the prompts to create an Apple Developer account and provisioning profile

5. Once built, you can:
   - Download the `.ipa` file and install via TestFlight
   - Submit to App Store for distribution

## Project Structure

```
app/
├── App.js                      # Main app component with lesson list
├── components/
│   └── LessonPlayer.js        # Audio player, subtitles, exercises
├── utils/
│   ├── srtParser.js           # Parse SRT subtitle format
│   └── exerciseParser.js      # Parse exercises and validate answers
├── assets/
│   └── lessons/
│       ├── lessons.json       # Lesson manifest
│       └── [lesson-id]/
│           └── audio.mp3      # Audio files for each lesson
└── package.json
```

## Adding New Lessons

To add new lessons to the app:

1. Generate lessons using the existing Python scripts
2. Run the bundler script from the parent directory:
   ```bash
   cd ..
   python3 scripts/bundle_lessons.py
   ```
3. Rebuild the app

## Troubleshooting

### Audio Not Playing
- Ensure audio files are in the correct format (MP3)
- Check that `expo-av` is installed: `npm install expo-av`

### Subtitles Not Syncing
- Verify SRT file format is correct
- Check timestamp parsing in `utils/srtParser.js`

### App Won't Start
- Clear cache: `npx expo start -c`
- Reinstall dependencies: `rm -rf node_modules && npm install`

## Technologies Used

- **React Native** - Cross-platform mobile framework
- **Expo** - Development platform and build tools
- **expo-av** - Audio/video playback library

## License

MIT
