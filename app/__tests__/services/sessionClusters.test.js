import {
  groupByCategory,
  buildClustersFromGroups,
  fallbackClusterId,
  isNewClusterByWords,
} from "../../services/sessionClusters";

describe("groupByCategory", () => {
  test("groups by b1_category", () => {
    const words = [
      { key: "andare", b1_category: "travel" },
      { key: "venire", b1_category: "travel" },
      { key: "mangiare", b1_category: "food" },
      { key: "ciao", b1_category: null },
    ];
    const buckets = groupByCategory(words);
    expect(buckets.get("travel")).toHaveLength(2);
    expect(buckets.get("food")).toHaveLength(1);
    expect(buckets.get("uncategorized")).toHaveLength(1);
  });
});

describe("fallbackClusterId", () => {
  test("is order-independent", () => {
    expect(fallbackClusterId(["a", "b"])).toBe(fallbackClusterId(["b", "a"]));
  });

  test("includes cluster_type", () => {
    expect(fallbackClusterId(["a"], "scenario")).not.toBe(
      fallbackClusterId(["a"], "production")
    );
  });
});

describe("buildClustersFromGroups", () => {
  test("skips groups smaller than minSize", () => {
    const groups = new Map([
      ["food", [{ key: "a" }]],
      ["travel", [{ key: "b" }, { key: "c" }]],
    ]);
    const clusters = buildClustersFromGroups(groups, { minSize: 2 });
    expect(clusters).toHaveLength(1);
    expect(clusters[0].category).toBe("travel");
  });

  test("splits large groups into chunks of maxSize", () => {
    const wordList = Array.from({ length: 10 }, (_, i) => ({ key: `w${i}` }));
    const groups = new Map([["civic", wordList]]);
    const clusters = buildClustersFromGroups(groups, { minSize: 2, maxSize: 4 });
    expect(clusters).toHaveLength(3);
    expect(clusters[0].target_words).toHaveLength(4);
    expect(clusters[2].target_words).toHaveLength(2);
  });

  test("does not leave singleton cluster tails", () => {
    const fourWords = Array.from({ length: 4 }, (_, i) => ({ key: `f${i}` }));
    const sevenWords = Array.from({ length: 7 }, (_, i) => ({ key: `s${i}` }));

    const fourClusters = buildClustersFromGroups(new Map([["food", fourWords]]));
    const sevenClusters = buildClustersFromGroups(new Map([["travel", sevenWords]]));

    expect(fourClusters.map((c) => c.target_words.length)).toEqual([2, 2]);
    expect(sevenClusters.map((c) => c.target_words.length)).toEqual([3, 2, 2]);
  });

  test("each cluster has a stable cluster_id", () => {
    const groups = new Map([
      ["food", [{ key: "a" }, { key: "b" }]],
    ]);
    const c = buildClustersFromGroups(groups);
    expect(c[0].cluster_id).toBe(fallbackClusterId(["a", "b"], "production"));
  });
});

describe("isNewClusterByWords", () => {
  const log = [
    { event: "record", user_id: "u1", key: "andare" },
    { event: "record", user_id: "u2", key: "venire" },
  ];

  test("new when no overlap with user attempts", () => {
    expect(isNewClusterByWords(["mangiare"], log, "u1")).toBe(true);
  });

  test("not new when overlap with user attempts", () => {
    expect(isNewClusterByWords(["andare"], log, "u1")).toBe(false);
  });

  test("other users do not count", () => {
    expect(isNewClusterByWords(["venire"], log, "u1")).toBe(true);
  });

  test("new when log empty", () => {
    expect(isNewClusterByWords(["andare"], [], "u1")).toBe(true);
    expect(isNewClusterByWords(["andare"], null, "u1")).toBe(true);
  });

  test("evaluate events do not count toward seen", () => {
    const evalLog = [{ event: "evaluate", user_id: "u1", key: "andare" }];
    expect(isNewClusterByWords(["andare"], evalLog, "u1")).toBe(true);
  });
});
