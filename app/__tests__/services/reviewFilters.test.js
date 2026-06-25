import AsyncStorage from "@react-native-async-storage/async-storage";
import {
  B1_PRIORITY_STORAGE_KEY,
  b1PriorityQuery,
  filterWordsByB1Priorities,
  loadActiveB1Priorities,
  saveActiveB1Priorities,
} from "../../services/reviewFilters";

describe("reviewFilters", () => {
  beforeEach(async () => {
    jest.clearAllMocks();
    await AsyncStorage.clear();
  });

  test("defaults to B1 core and plus with B1_NA off", async () => {
    await expect(loadActiveB1Priorities()).resolves.toEqual(["B1_CORE", "B1_PLUS"]);
  });

  test("persists selected B1 priorities", async () => {
    await saveActiveB1Priorities(["B1_CORE", "B1_NA"]);

    await expect(loadActiveB1Priorities()).resolves.toEqual(["B1_CORE", "B1_NA"]);
    expect(AsyncStorage.setItem).toHaveBeenCalledWith(
      B1_PRIORITY_STORAGE_KEY,
      JSON.stringify(["B1_CORE", "B1_NA"])
    );
  });

  test("builds the B1 priority query parameter", () => {
    expect(b1PriorityQuery(["B1_CORE", "B1_PLUS"])).toBe(
      "b1_priorities=B1_CORE%2CB1_PLUS"
    );
  });

  test("filters words by top-level or metadata B1 priority", () => {
    const words = [
      { canonical_key: "ciao", priority: "B1_CORE" },
      { canonical_key: "riviste", b1_metadata: { priority: "B1_PLUS" } },
      { canonical_key: "modulo", b1_metadata: { b1_difficulty_tag: "B1_core" } },
      {
        canonical_key: "consegna",
        priority: "medium-low",
        b1_metadata: { priority: "B1_CORE" },
      },
      { canonical_key: "acronimo", priority: "B1_NA" },
      { canonical_key: "facile", b1_difficulty_tag: "easy" },
      { canonical_key: "mystery" },
    ];

    expect(filterWordsByB1Priorities(words, ["B1_CORE", "B1_PLUS"])).toEqual([
      words[0],
      words[1],
      words[2],
      words[3],
    ]);
  });
});
