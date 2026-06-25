import {
  createTracker,
  recordFirstAttemptFail,
  clearPrompt,
  detectRecovered,
} from "../../utils/recoveredDetection";

describe("createTracker", () => {
  test("returns empty tracker", () => {
    const t = createTracker();
    expect(t.failedFirstAttempts.size).toBe(0);
  });
});

describe("recordFirstAttemptFail", () => {
  test("adds prompt_id to fails", () => {
    let t = createTracker();
    t = recordFirstAttemptFail(t, "prompt-1");
    expect(t.failedFirstAttempts.has("prompt-1")).toBe(true);
  });

  test("immutably returns new tracker", () => {
    const t1 = createTracker();
    const t2 = recordFirstAttemptFail(t1, "prompt-1");
    expect(t1.failedFirstAttempts.has("prompt-1")).toBe(false);
    expect(t2).not.toBe(t1);
  });

  test("handles empty/null prompt_id gracefully", () => {
    let t = createTracker();
    t = recordFirstAttemptFail(t, "");
    t = recordFirstAttemptFail(t, null);
    t = recordFirstAttemptFail(t, undefined);
    expect(t.failedFirstAttempts.size).toBe(0);
  });
});

describe("clearPrompt", () => {
  test("removes a recorded fail", () => {
    let t = createTracker();
    t = recordFirstAttemptFail(t, "p1");
    t = clearPrompt(t, "p1");
    expect(t.failedFirstAttempts.has("p1")).toBe(false);
  });

  test("no-op when prompt absent", () => {
    let t = createTracker();
    const same = clearPrompt(t, "missing");
    expect(same).toBe(t);
  });
});

describe("detectRecovered", () => {
  test("first fail then second success → recovered", () => {
    let t = createTracker();
    t = recordFirstAttemptFail(t, "p1");
    const result = detectRecovered(t, {
      promptId: "p1",
      grade: "good",
      attemptNumber: 2,
    });
    expect(result.grade).toBe("recovered");
    expect(result.attemptNumber).toBe(2);
    expect(result.promoted).toBe(true);
  });

  test("first fail then second fail → not recovered", () => {
    let t = createTracker();
    t = recordFirstAttemptFail(t, "p1");
    const result = detectRecovered(t, {
      promptId: "p1",
      grade: "again",
      attemptNumber: 2,
    });
    expect(result.grade).toBe("again");
    expect(result.promoted).toBe(false);
  });

  test("no first fail then second success → not recovered", () => {
    const t = createTracker();
    const result = detectRecovered(t, {
      promptId: "p1",
      grade: "good",
      attemptNumber: 2,
    });
    expect(result.grade).toBe("good");
    expect(result.promoted).toBe(false);
  });

  test("first fail then first attempt success on different prompt → not recovered", () => {
    let t = createTracker();
    t = recordFirstAttemptFail(t, "p1");
    const result = detectRecovered(t, {
      promptId: "p2",
      grade: "good",
      attemptNumber: 2,
    });
    expect(result.grade).toBe("good");
    expect(result.promoted).toBe(false);
  });

  test("attempt_number !== 2 → no promotion (third attempt)", () => {
    let t = createTracker();
    t = recordFirstAttemptFail(t, "p1");
    const result = detectRecovered(t, {
      promptId: "p1",
      grade: "good",
      attemptNumber: 3,
    });
    expect(result.grade).toBe("good");
    expect(result.promoted).toBe(false);
  });

  test("attempt_number === 1 → no promotion", () => {
    let t = createTracker();
    t = recordFirstAttemptFail(t, "p1");
    const result = detectRecovered(t, {
      promptId: "p1",
      grade: "good",
      attemptNumber: 1,
    });
    expect(result.grade).toBe("good");
    expect(result.promoted).toBe(false);
  });

  test("missing promptId → no promotion", () => {
    let t = createTracker();
    t = recordFirstAttemptFail(t, "p1");
    const result = detectRecovered(t, {
      promptId: null,
      grade: "good",
      attemptNumber: 2,
    });
    expect(result.promoted).toBe(false);
  });

  test("text input grade correct → recovered", () => {
    let t = createTracker();
    t = recordFirstAttemptFail(t, "p-text");
    const result = detectRecovered(t, {
      promptId: "p-text",
      grade: "correct",
      attemptNumber: 2,
    });
    expect(result.grade).toBe("recovered");
    expect(result.promoted).toBe(true);
  });
});
