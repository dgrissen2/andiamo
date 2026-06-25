import * as SecureStore from "expo-secure-store";
import { getConjugationProduce } from "../../services/productionService";

describe("getConjugationProduce", () => {
  beforeEach(() => {
    jest.clearAllMocks();
    SecureStore.getItemAsync.mockImplementation(async (key) => {
      if (key === "lesson_api_key") return "server-pass";
      if (key === "production_user_id") return "u1";
      return null;
    });
    global.fetch = jest.fn(async () => ({
      ok: true,
      status: 200,
      json: async () => ({ verbs: [] }),
    }));
  });

  afterEach(() => {
    delete global.fetch;
  });

  test("requests deterministic backend frames", async () => {
    await getConjugationProduce({
      tenses: ["presente"],
      verbCount: 3,
      b1Priorities: ["B1_CORE"],
    });

    const [, options] = global.fetch.mock.calls[0];
    expect(options.headers).toMatchObject({
      "Content-Type": "application/json",
      "X-API-Key": "server-pass",
      "X-User-Id": "u1",
    });
    expect(JSON.parse(options.body)).toEqual({
      tenses: ["presente"],
      verb_count: 3,
      b1_priorities: ["B1_CORE"],
      frame_mode: "deterministic",
    });
  });
});
