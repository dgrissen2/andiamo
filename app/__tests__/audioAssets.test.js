const audioAssets = require('../audioAssets').default;
const lessons = require('../assets/lessons/lessons.json');

describe('audioAssets', () => {
  test('matches bundled lesson manifest ids', () => {
    const manifestIds = lessons.map((lesson) => lesson.id).sort();
    const assetIds = Object.keys(audioAssets).sort();

    expect(assetIds).toEqual(manifestIds);
  });
});
