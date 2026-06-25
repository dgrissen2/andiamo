import { mergeQueues, unifiedCounts } from "../../services/unifiedQueue";

const rec = (id) => ({ key: `rec_${id}`, kind: "recognition" });
const prod = (id) => ({ key: `prod_${id}`, kind: "production" });

describe("unifiedCounts", () => {
  test("returns counts and total", () => {
    const c = unifiedCounts([rec(1), rec(2)], [prod(1)]);
    expect(c).toEqual({ recognition: 2, production: 1, total: 3 });
  });

  test("zero counts", () => {
    expect(unifiedCounts([], [])).toEqual({ recognition: 0, production: 0, total: 0 });
  });
});

describe("mergeQueues", () => {
  test("empty inputs → empty output", () => {
    expect(mergeQueues([], [])).toEqual([]);
  });

  test("only recognition → all recognition tagged", () => {
    const out = mergeQueues([rec(1), rec(2)], []);
    expect(out).toHaveLength(2);
    expect(out.every((i) => i.source === "recognition")).toBe(true);
  });

  test("only production → all production tagged", () => {
    const out = mergeQueues([], [prod(1), prod(2)]);
    expect(out).toHaveLength(2);
    expect(out.every((i) => i.source === "production")).toBe(true);
  });

  test("equal pools interleave 1:1", () => {
    const out = mergeQueues(
      [rec(1), rec(2), rec(3), rec(4)],
      [prod(1), prod(2), prod(3), prod(4)]
    );
    const recCount = out.filter((i) => i.source === "recognition").length;
    const prodCount = out.filter((i) => i.source === "production").length;
    expect(recCount).toBe(4);
    expect(prodCount).toBe(4);
  });

  test("preserves order within each source", () => {
    const out = mergeQueues(
      [rec("a"), rec("b"), rec("c")],
      [prod("x"), prod("y"), prod("z")]
    );
    const recOrder = out.filter((i) => i.source === "recognition").map((i) => i.payload.key);
    expect(recOrder).toEqual(["rec_a", "rec_b", "rec_c"]);
    const prodOrder = out.filter((i) => i.source === "production").map((i) => i.payload.key);
    expect(prodOrder).toEqual(["prod_x", "prod_y", "prod_z"]);
  });

  test("respects maxItems cap", () => {
    const recList = Array.from({ length: 10 }, (_, i) => rec(i));
    const prodList = Array.from({ length: 10 }, (_, i) => prod(i));
    const out = mergeQueues(recList, prodList, { maxItems: 5 });
    expect(out).toHaveLength(5);
  });

  test("biases toward larger pool by default", () => {
    const out = mergeQueues(
      Array.from({ length: 8 }, (_, i) => rec(i)),
      [prod(1)]
    );
    const recCount = out.filter((i) => i.source === "recognition").length;
    const prodCount = out.filter((i) => i.source === "production").length;
    expect(recCount).toBe(8);
    expect(prodCount).toBe(1);
  });

  test("explicit ratio overrides pool-size bias", () => {
    const out = mergeQueues(
      Array.from({ length: 10 }, (_, i) => rec(i)),
      Array.from({ length: 10 }, (_, i) => prod(i)),
      { ratio: { recognition: 1, production: 3 }, maxItems: 8 }
    );
    const prodCount = out.filter((i) => i.source === "production").length;
    expect(prodCount).toBeGreaterThan(out.filter((i) => i.source === "recognition").length);
  });
});
