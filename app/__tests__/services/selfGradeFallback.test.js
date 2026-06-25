import * as FileSystem from "expo-file-system";
import * as productionService from "../../services/productionService";
import * as offlineQueue from "../../services/offlineQueue";
import {
  FALLBACK_REASON_BUDGET,
  FALLBACK_REASON_NETWORK,
  FALLBACK_REASON_EVAL_ERROR,
  getFallbackNotice,
} from "../../services/llmCostNotice";

beforeEach(async () => {
  FileSystem.__reset();
  await offlineQueue.clear();
  global.fetch = jest.fn();
});

afterEach(() => {
  delete global.fetch;
});

function _payload(overrides = {}) {
  return {
    key: "parlare",
    promptId: "p-1",
    attemptNumber: 1,
    attemptId: "a-1",
    evaluationId: "e-1",
    inputMode: "text",
    userAnswer: "Vado al mercato.",
    targetIt: "Vado al mercato.",
    activeTenses: ["presente"],
    taggedWords: [],
    ...overrides,
  };
}

describe("evaluate - happy path", () => {
  test("returns LLM result on 200", async () => {
    global.fetch.mockResolvedValueOnce({
      ok: true,
      status: 200,
      json: async () => ({
        ok: true,
        grade: "correct",
        evaluation_source: "llm",
      }),
    });
    const result = await productionService.evaluate(_payload());
    expect(result.grade).toBe("correct");
    expect(result.evaluation_source).toBe("llm");
  });
});

describe("getReadyCard", () => {
  test("passes active tenses to card generation", async () => {
    global.fetch.mockResolvedValueOnce({
      ok: true,
      status: 202,
      json: async () => ({ key: "parlare", ready: false, generation_status: "pending" }),
    });

    await productionService.getReadyCard("parlare", {
      maxAttempts: 1,
      delayMs: 0,
      activeTenses: ["passato prossimo", "imperfetto"],
    });

    expect(global.fetch.mock.calls[0][0]).toContain(
      "active_tenses=passato%20prossimo%2Cimperfetto"
    );
  });

  test("returns ready card immediately when required production assets exist", async () => {
    global.fetch.mockResolvedValueOnce({
      ok: true,
      status: 200,
      json: async () => ({
        key: "abbastanza",
        translation: "enough",
        anchor_sentence: "Ho abbastanza tempo per studiare.",
        anchor_sentence_en: "I have enough time to study.",
        production_prompts: [
          {
            type: "variation",
            prompt_en: "Say that you have enough time to study.",
            target_it: "Ho abbastanza tempo per studiare.",
          },
        ],
        ready: true,
      }),
    });

    const card = await productionService.getReadyCard("abbastanza", {
      maxAttempts: 1,
      delayMs: 0,
    });

    expect(card.ready).toBe(true);
    expect(card.anchor_sentence).toMatch(/abbastanza/);
  });

  test("polls pending card and returns the ready retry", async () => {
    global.fetch
      .mockResolvedValueOnce({
        ok: true,
        status: 202,
        json: async () => ({
          key: "abbastanza",
          translation: "enough",
          generation_status: "pending",
          ready: false,
        }),
      })
      .mockResolvedValueOnce({
        ok: true,
        status: 200,
        json: async () => ({
          key: "abbastanza",
          translation: "enough",
          anchor_sentence: "Ho abbastanza tempo per studiare.",
          anchor_sentence_en: "I have enough time to study.",
          production_prompts: [
            {
              prompt_en: "Say that you have enough time to study.",
              target_it: "Ho abbastanza tempo per studiare.",
            },
          ],
          generation_status: "complete",
          ready: true,
        }),
      });

    const card = await productionService.getReadyCard("abbastanza", {
      maxAttempts: 2,
      delayMs: 0,
    });

    expect(global.fetch).toHaveBeenCalledTimes(2);
    expect(card.ready).toBe(true);
  });

  test("does not treat a 202 card with no Italian answer as practiceable", async () => {
    global.fetch.mockResolvedValue({
      ok: true,
      status: 202,
      json: async () => ({
        key: "abbastanza",
        translation: "enough",
        generation_status: "pending",
        production_prompts: [],
        ready: false,
      }),
    });

    const card = await productionService.getReadyCard("abbastanza", {
      maxAttempts: 2,
      delayMs: 0,
    });

    expect(card.ready).toBe(false);
    expect(card.anchor_sentence).toBeUndefined();
  });
});

describe("scenario cluster readiness", () => {
  test("accepts a scenario prompt with cue, Italian answer, and scenario context", () => {
    const cluster = {
      scenario: "At the comune office",
      prompts: [
        {
          type: "scenario_production",
          prompt_en: "Explain that you need to renew your document.",
          target_it: "Devo rinnovare il documento.",
        },
      ],
    };

    expect(productionService.isReadyScenarioCluster(cluster)).toBe(true);
    expect(productionService.pickScenarioPrompt(cluster).target_it).toMatch(
      /documento/
    );
  });

  test("rejects partial scenario payloads before they reach the UI", () => {
    const cluster = {
      prompts: [
        {
          type: "scenario_production",
          prompt_en: "Explain what you need.",
        },
      ],
    };

    expect(productionService.isReadyScenarioCluster(cluster)).toBe(false);
    expect(productionService.pickScenarioPrompt(cluster)).toBeNull();
  });
});

describe("evaluate - 402 budget exceeded", () => {
  test("returns self_grade fallback with budget reason", async () => {
    global.fetch.mockResolvedValueOnce({
      ok: false,
      status: 402,
      json: async () => ({
        error: "LLM_BUDGET_EXCEEDED",
        message: "Cap reached",
      }),
    });
    const result = await productionService.evaluate(_payload());
    expect(result.fallback).toBe("self_grade");
    expect(result.reason).toBe("budget_exceeded");
    expect(result.message).toBe("Cap reached");
  });

  test("does NOT enqueue 402 (poison pill prevention)", async () => {
    global.fetch.mockResolvedValueOnce({
      ok: false,
      status: 402,
      json: async () => ({ error: "LLM_BUDGET_EXCEEDED" }),
    });
    await productionService.evaluate(_payload());
    const queued = await offlineQueue.readAll();
    expect(queued).toHaveLength(0);
  });
});

describe("evaluate - 502 evaluator error", () => {
  test("returns self_grade fallback with evaluator_error reason", async () => {
    global.fetch.mockResolvedValueOnce({
      ok: false,
      status: 502,
      json: async () => ({ error: "evaluator_invalid_response" }),
    });
    const result = await productionService.evaluate(_payload());
    expect(result.fallback).toBe("self_grade");
    expect(result.reason).toBe("evaluator_error");
  });

  test("does NOT enqueue 502", async () => {
    global.fetch.mockResolvedValueOnce({
      ok: false,
      status: 502,
      json: async () => ({}),
    });
    await productionService.evaluate(_payload());
    const queued = await offlineQueue.readAll();
    expect(queued).toHaveLength(0);
  });
});

describe("evaluate - network failure", () => {
  test("does not enqueue evaluate replay work", async () => {
    global.fetch.mockRejectedValueOnce(new TypeError("Network request failed"));
    const result = await productionService.evaluate(_payload());
    expect(result.fallback).toBe("self_grade");
    expect(result.reason).toBe("network");
    expect(result.queued).toBe(false);
    const queued = await offlineQueue.readAll();
    expect(queued).toHaveLength(0);
  });
});

describe("evaluate - 5xx transient", () => {
  test("503 falls back without enqueueing evaluate", async () => {
    global.fetch.mockResolvedValueOnce({
      ok: false,
      status: 503,
      json: async () => ({}),
    });
    const result = await productionService.evaluate(_payload());
    expect(result.queued).toBe(false);
    const queued = await offlineQueue.readAll();
    expect(queued).toHaveLength(0);
  });

  test("429 falls back without enqueueing evaluate", async () => {
    global.fetch.mockResolvedValueOnce({
      ok: false,
      status: 429,
      json: async () => ({}),
    });
    const result = await productionService.evaluate(_payload());
    expect(result.queued).toBe(false);
  });
});

describe("evaluate - 400 permanent error", () => {
  test("400 throws (does not enqueue)", async () => {
    global.fetch.mockResolvedValueOnce({
      ok: false,
      status: 400,
      json: async () => ({ error: "validation_failed" }),
    });
    await expect(productionService.evaluate(_payload())).rejects.toThrow();
    const queued = await offlineQueue.readAll();
    expect(queued).toHaveLength(0);
  });
});

describe("replayOfflineQueue", () => {
  test("503 during replay stops and keeps the entry", async () => {
    await offlineQueue.enqueue({
      endpoint: "/review/production/record",
      attempt_id: "a-1",
      ts: "2026-05-01T10:00:00Z",
      key: "k",
      grade: "good",
    });
    global.fetch.mockResolvedValueOnce({
      ok: false,
      status: 503,
      json: async () => ({}),
    });

    const results = await productionService.replayOfflineQueue();
    expect(results[0].status).toBe("failed");
    const remaining = await offlineQueue.readAll();
    expect(remaining).toHaveLength(1);
  });
});

describe("getFallbackNotice", () => {
  test("returns budget notice", () => {
    const n = getFallbackNotice(FALLBACK_REASON_BUDGET);
    expect(n.title).toMatch(/limit/i);
  });

  test("returns network notice", () => {
    const n = getFallbackNotice(FALLBACK_REASON_NETWORK);
    expect(n.title).toMatch(/connection/i);
  });

  test("returns evaluator error notice", () => {
    const n = getFallbackNotice(FALLBACK_REASON_EVAL_ERROR);
    expect(n.title).toMatch(/evaluator/i);
  });

  test("returns default for unknown reason", () => {
    const n = getFallbackNotice("mystery");
    expect(n.title).toMatch(/self.grade/i);
  });
});
