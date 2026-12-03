import { describe, expect, it } from "vitest";

import { afterPollError, type Loadable } from "./api";
import { OUTCOME_RANK, RUN_FILTERS, amount, countBy, matchesQuery, nextSort, sortRows, type RunLike } from "./table";

describe("nextSort: three clicks on a header", () => {
  it("goes ascending, descending, then off", () => {
    const a = nextSort(null, "total");
    expect(a).toEqual({ key: "total", dir: "asc" });
    const b = nextSort(a, "total");
    expect(b).toEqual({ key: "total", dir: "desc" });
    expect(nextSort(b, "total")).toBeNull();
  });
  it("a different column starts ascending", () => {
    expect(nextSort({ key: "total", dir: "desc" }, "vendor")).toEqual({ key: "vendor", dir: "asc" });
  });
});

describe("sortRows", () => {
  const rows = [
    { n: "KE/1219", v: 3 },
    { n: "KE/1210", v: null },
    { n: "ke/1214", v: 1 },
    { n: "KE/1209", v: 3 },
  ];
  const by = { n: (r: (typeof rows)[number]) => r.n, v: (r: (typeof rows)[number]) => r.v };

  it("with no sort keeps the original order and never mutates the input", () => {
    const copy = [...rows];
    expect(sortRows(rows, null, by)).toEqual(rows);
    sortRows(rows, { key: "v", dir: "desc" }, by);
    expect(rows).toEqual(copy);
  });
  it("numbers as numbers, empty values last in both directions, ties stable", () => {
    expect(sortRows(rows, { key: "v", dir: "asc" }, by).map((r) => r.n)).toEqual(["ke/1214", "KE/1219", "KE/1209", "KE/1210"]);
    expect(sortRows(rows, { key: "v", dir: "desc" }, by).map((r) => r.n)).toEqual(["KE/1219", "KE/1209", "ke/1214", "KE/1210"]);
  });
  it("text naturally and case-insensitively", () => {
    expect(sortRows(rows, { key: "n", dir: "asc" }, by).map((r) => r.n)).toEqual(["KE/1209", "KE/1210", "ke/1214", "KE/1219"]);
  });
  it("an unknown column leaves the order alone", () => {
    expect(sortRows(rows, { key: "nope", dir: "asc" }, by)).toEqual(rows);
  });
});

describe("matchesQuery", () => {
  it("every word must appear somewhere, any case, any field", () => {
    expect(matchesQuery("kaveri 1219", "KE/1219", "KAVERI ELECTRICALS")).toBe(true);
    expect(matchesQuery("kaveri 9999", "KE/1219", "KAVERI ELECTRICALS")).toBe(false);
  });
  it("an empty query matches everything, and missing fields are fine", () => {
    expect(matchesQuery("   ", null, undefined)).toBe(true);
    expect(matchesQuery("x", null, undefined)).toBe(false);
  });
});

describe("invoice decision filters (the vanishing-filters bug)", () => {
  const runs: RunLike[] = [
    { outcome: "approve", status: "done" },
    { outcome: "hold", status: "done" },
    { outcome: "hold", status: "done", resolution: { action: "reject" } },
    { outcome: "hold", status: "done", resolution: { action: "second_approval" } },
    { outcome: null, status: "running" },
  ];
  const counts = countBy(runs, Object.fromEntries(RUN_FILTERS.map((f) => [f.key, f.keep])));

  it("counts per chip match what a click shows", () => {
    expect(counts).toEqual({ all: 5, review: 1, approve: 1, reject: 1 });
  });
  it("a filter with no matches gives an empty list, not an error", () => {
    const onlyApproved: RunLike[] = [{ outcome: "approve", status: "done" }];
    const reject = RUN_FILTERS.find((f) => f.key === "reject")!;
    expect(onlyApproved.filter(reject.keep)).toEqual([]);
  });
  it("every filter keeps a subset of All", () => {
    for (const f of RUN_FILTERS) expect(runs.filter(f.keep).length).toBeLessThanOrEqual(runs.length);
  });
  it("decisions sort by how much attention they need", () => {
    expect(OUTCOME_RANK.hold!).toBeLessThan(OUTCOME_RANK.approve!);
  });
});

describe("amount", () => {
  it("reads Indian and plain amounts, and nothing else", () => {
    expect(amount("1,13,280.00")).toBe(113280);
    expect(amount("₹84,960")).toBe(84960);
    expect(amount("")).toBeNull();
    expect(amount(null)).toBeNull();
  });
});

describe("afterPollError (a failed refresh must not blank the page)", () => {
  it("keeps the data on screen, marked stale", () => {
    const ready: Loadable<number[]> = { state: "ready", data: [1, 2] };
    expect(afterPollError(ready, "502")).toEqual({ state: "ready", data: [1, 2], stale: "502" });
  });
  it("before any data, it is an error", () => {
    expect(afterPollError<number[]>({ state: "loading" }, "502")).toEqual({ state: "error", error: "502" });
  });
});
