import {
  DEFAULT_LEVEL_INSTRUCTIONS,
  checkJobStatus,
  fetchPlidaScenarioCategories,
  requestAudioImport,
  requestLessonGeneration,
  setServerPasscode,
} from '../../services/lessonGenerator';

describe('lesson generator defaults', () => {
  test('targets a B1 speaker in the default level prompt', () => {
    expect(DEFAULT_LEVEL_INSTRUCTIONS).toContain('B1 speaker');
    expect(DEFAULT_LEVEL_INSTRUCTIONS).not.toContain('A2-to-B1');
  });
});

describe('requestLessonGeneration include_tags', () => {
  afterEach(() => {
    jest.restoreAllMocks();
    setServerPasscode('');
  });

  function mockFetch() {
    return jest.spyOn(global, 'fetch').mockResolvedValue({
      ok: true,
      json: async () => ({ job_id: 'j1' }),
    });
  }

  test('sends include_tags in the request body', async () => {
    setServerPasscode('test-key');
    const fetchMock = mockFetch();
    await requestLessonGeneration({ topic: 'coffee', includeTags: ['b1', 'verb'] });
    const body = JSON.parse(fetchMock.mock.calls[0][1].body);
    expect(body.include_tags).toEqual(['b1', 'verb']);
  });

  test('defaults include_tags to an empty array', async () => {
    setServerPasscode('test-key');
    const fetchMock = mockFetch();
    await requestLessonGeneration({ topic: 'coffee' });
    const body = JSON.parse(fetchMock.mock.calls[0][1].body);
    expect(body.include_tags).toEqual([]);
  });

  test('sends plida_scenario_category_id when provided', async () => {
    setServerPasscode('test-key');
    const fetchMock = mockFetch();
    await requestLessonGeneration({
      topic: '',
      plidaScenarioCategoryId: 'telephone_calls',
    });
    const body = JSON.parse(fetchMock.mock.calls[0][1].body);
    expect(body.plida_scenario_category_id).toBe('telephone_calls');
  });
});

describe('requestAudioImport', () => {
  afterEach(() => {
    jest.restoreAllMocks();
    setServerPasscode('');
  });

  test('uploads audio as multipart with import metadata', async () => {
    setServerPasscode('test-key');
    const fetchMock = jest.spyOn(global, 'fetch').mockResolvedValue({
      ok: true,
      json: async () => ({ job_id: 'j2' }),
    });

    const result = await requestAudioImport({
      audio: { uri: 'file:///track.mp3', name: 'track.mp3', mimeType: 'audio/mpeg' },
      title: 'Radio Locale',
      speakerCount: 1,
      sourceLabel: 'podcast',
      quizTenses: ['passato prossimo'],
    });

    expect(result.job_id).toBe('j2');
    expect(fetchMock.mock.calls[0][0]).toContain('/lessons/import-audio');
    expect(fetchMock.mock.calls[0][1].headers['X-API-Key']).toBe('test-key');
    expect(fetchMock.mock.calls[0][1].headers['Content-Type']).toBeUndefined();
    expect(fetchMock.mock.calls[0][1].body).toBeInstanceOf(FormData);
  });

  test('rejects a missing file and null podcast link with a safe validation error', async () => {
    await expect(requestAudioImport({
      audio: null,
      audioUrl: null,
      title: 'Podcast',
    })).rejects.toThrow('Audio file or podcast link is required');
  });
});

describe('checkJobStatus', () => {
  afterEach(() => {
    jest.restoreAllMocks();
    setServerPasscode('');
  });

  test('uses the audio import status endpoint for import jobs', async () => {
    setServerPasscode('test-key');
    const fetchMock = jest.spyOn(global, 'fetch').mockResolvedValue({
      ok: true,
      json: async () => ({ status: 'pending' }),
    });

    await checkJobStatus('job-1', 'import-audio');

    expect(fetchMock.mock.calls[0][0]).toContain('/lessons/import-audio/job-1');
    expect(fetchMock.mock.calls[0][1].headers['X-API-Key']).toBe('test-key');
  });
});

describe('fetchPlidaScenarioCategories', () => {
  afterEach(() => {
    jest.restoreAllMocks();
    setServerPasscode('');
  });

  test('loads PLIDA category metadata from the server', async () => {
    setServerPasscode('test-key');
    const fetchMock = jest.spyOn(global, 'fetch').mockResolvedValue({
      ok: true,
      json: async () => ({ categories: [{ category_id: 'telephone_calls' }] }),
    });

    const result = await fetchPlidaScenarioCategories();

    expect(fetchMock.mock.calls[0][0]).toContain('/lessons/plida-scenario-categories');
    expect(fetchMock.mock.calls[0][1].headers['X-API-Key']).toBe('test-key');
    expect(result.categories[0].category_id).toBe('telephone_calls');
  });
});
