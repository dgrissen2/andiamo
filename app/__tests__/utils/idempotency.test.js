import AsyncStorage from "@react-native-async-storage/async-storage";
import {
  getSessionId,
  rotateSessionId,
  freshAttemptId,
  _resetForTest,
} from "../../utils/idempotency";

beforeEach(() => {
  _resetForTest();
  AsyncStorage.clear();
});

describe("idempotency", () => {
  test("getSessionId returns a UUID string", async () => {
    const id = await getSessionId();
    expect(id).toMatch(
      /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/
    );
  });

  test("getSessionId returns same id on repeated calls", async () => {
    const id1 = await getSessionId();
    const id2 = await getSessionId();
    expect(id1).toBe(id2);
  });

  test("rotateSessionId returns a new id", async () => {
    const id1 = await getSessionId();
    const id2 = await rotateSessionId();
    expect(id2).not.toBe(id1);
    const id3 = await getSessionId();
    expect(id3).toBe(id2);
  });

  test("freshAttemptId returns unique ids", () => {
    const ids = new Set(Array.from({ length: 100 }, () => freshAttemptId()));
    expect(ids.size).toBe(100);
  });
});
