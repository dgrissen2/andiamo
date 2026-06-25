import {
  fetchLessonQuiz,
  getLessonQuiz,
  warmLessonQuiz,
} from '../../services/lessonQuizService';

jest.mock('expo-secure-store', () => ({
  getItemAsync: jest.fn(async () => 'test-key'),
}));

function mockFetchSequence(responses) {
  const queue = [...responses];
  return jest.spyOn(global, 'fetch').mockImplementation(async () => {
    const next = queue.shift();
    return {
      status: next.status,
      json: async () => next.body || {},
    };
  });
}

afterEach(() => {
  jest.restoreAllMocks();
});

describe('fetchLessonQuiz', () => {
  test('returns ready payload on 200', async () => {
    mockFetchSequence([{ status: 200, body: { exercises: '# E', answers: '# R' } }]);
    const result = await fetchLessonQuiz('lid', ['passato prossimo']);
    expect(result).toEqual({ ready: true, exercises: '# E', answers: '# R' });
  });

  test('returns not-ready on 202', async () => {
    mockFetchSequence([{ status: 202, body: { status: 'pending' } }]);
    expect(await fetchLessonQuiz('lid')).toEqual({ ready: false });
  });

  test('throws on error status', async () => {
    mockFetchSequence([{ status: 500, body: { error: 'boom' } }]);
    await expect(fetchLessonQuiz('lid')).rejects.toThrow('boom');
  });

  test('posts tenses in the body and sends the API key', async () => {
    const fetchMock = mockFetchSequence([{ status: 202 }]);
    await fetchLessonQuiz('lid', ['imperfetto']);
    const [, opts] = fetchMock.mock.calls[0];
    expect(JSON.parse(opts.body).tenses).toEqual(['imperfetto']);
    expect(opts.headers['X-API-Key']).toBe('test-key');
  });
});

describe('getLessonQuiz polling', () => {
  test('polls through pending until ready', async () => {
    mockFetchSequence([
      { status: 202 },
      { status: 202 },
      { status: 200, body: { exercises: '# E', answers: '# R' } },
    ]);
    const sleep = jest.fn().mockResolvedValue(undefined);
    const quiz = await getLessonQuiz('lid', [], { sleep, pollMs: 10 });
    expect(quiz).toEqual({ exercises: '# E', answers: '# R' });
    expect(sleep).toHaveBeenCalledTimes(2);
  });

  test('throws after maxAttempts of pending', async () => {
    mockFetchSequence(Array(5).fill({ status: 202 }));
    const sleep = jest.fn().mockResolvedValue(undefined);
    await expect(
      getLessonQuiz('lid', [], { sleep, maxAttempts: 5 }),
    ).rejects.toThrow('taking too long');
  });
});

describe('warmLessonQuiz', () => {
  test('swallows errors (fire-and-forget)', async () => {
    mockFetchSequence([{ status: 500, body: { error: 'x' } }]);
    expect(() => warmLessonQuiz('lid')).not.toThrow();
    await Promise.resolve();
  });
});
