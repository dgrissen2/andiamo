import AsyncStorage from "@react-native-async-storage/async-storage";
import {
  getDueReviews,
  getReviewExercises,
  markB1Priority,
} from "../../services/reviewService";

describe("reviewService exercise requests", () => {
  beforeEach(async () => {
    await AsyncStorage.clear();
    global.fetch = jest.fn(async () => ({
      ok: true,
      json: async () => ({ exercises: [], skipped: [] }),
    }));
  });

  test("sends enabled tenses and B1 priorities to review exercises", async () => {
    const result = await getReviewExercises(["ciao"], ["presente"], ["B1_CORE"]);

    const [, options] = global.fetch.mock.calls[0];
    const body = JSON.parse(options.body);
    expect(body).toMatchObject({
      canonical_keys: ["ciao"],
      tenses: ["presente"],
      b1_priorities: ["B1_CORE"],
      debug: true,
      client_trace_id: expect.any(String),
    });
    expect(options.headers).toMatchObject({
      'Content-Type': 'application/json',
      'X-Review-Debug': '1',
      'X-Review-Client-Trace': expect.any(String),
    });
    expect(result.client_trace_id).toBe(body.client_trace_id);
  });

  test("loads B1 priorities from saved app settings when not passed", async () => {
    await AsyncStorage.setItem("@review_b1_priorities", JSON.stringify(["B1_NA"]));

    await getReviewExercises(["oscuro"], ["imperfetto"]);

    const [, options] = global.fetch.mock.calls[0];
    expect(JSON.parse(options.body)).toMatchObject({
      canonical_keys: ["oscuro"],
      tenses: ["imperfetto"],
      b1_priorities: ["B1_NA"],
    });
  });

  test("sends review batch size, tags, priorities, and new-word floor", async () => {
    await getDueReviews(40, ["graded-reader"], ["B1_CORE"], { minNew: 10 });

    const [url] = global.fetch.mock.calls[0];
    expect(url).toContain("/review/due?limit=40");
    expect(url).toContain("force_new_tags=graded-reader");
    expect(url).toContain("min_new=10");
    expect(url).toContain("b1_priorities=B1_CORE");
  });

  test("persists manual B1 priority marks", async () => {
    await markB1Priority("ciao", "B1_PLUS");

    const [url, options] = global.fetch.mock.calls[0];
    expect(url).toContain("/srs/b1/mark");
    expect(options.method).toBe("POST");
    expect(JSON.parse(options.body)).toEqual({
      canonical_key: "ciao",
      priority: "B1_PLUS",
    });
  });
});
