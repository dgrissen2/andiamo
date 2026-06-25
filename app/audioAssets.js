// Audio asset map - maps lesson IDs to their audio files
// This is required because React Native doesn't support dynamic require()

const audioAssets = {
    '2025-12-17_daily-life-and-routines-10': require('./assets/lessons/2025-12-17_daily-life-and-routines-10/audio.mp3'),
    '2025-12-17_food-and-restaurants-08': require('./assets/lessons/2025-12-17_food-and-restaurants-08/audio.mp3'),
    '2025-12-17_green-energy-and-environment-04': require('./assets/lessons/2025-12-17_green-energy-and-environment-04/audio.mp3'),
    '2025-12-17_health-and-wellness-02': require('./assets/lessons/2025-12-17_health-and-wellness-02/audio.mp3'),
    '2025-12-17_italian-culture-and-history-01': require('./assets/lessons/2025-12-17_italian-culture-and-history-01/audio.mp3'),
    '2025-12-17_politics-and-voting-03': require('./assets/lessons/2025-12-17_politics-and-voting-03/audio.mp3'),
    '2025-12-17_shopping-and-markets-06': require('./assets/lessons/2025-12-17_shopping-and-markets-06/audio.mp3'),
    '2025-12-17_technology-and-social-media-09': require('./assets/lessons/2025-12-17_technology-and-social-media-09/audio.mp3'),
    '2025-12-17_travel-and-tourism-05': require('./assets/lessons/2025-12-17_travel-and-tourism-05/audio.mp3'),
    '2025-12-17_treno': require('./assets/lessons/2025-12-17_treno/audio.mp3'),
    '2025-12-17_work-and-careers-07': require('./assets/lessons/2025-12-17_work-and-careers-07/audio.mp3'),
};

export function getAudioAsset(lessonId) {
    return audioAssets[lessonId];
}

export default audioAssets;
