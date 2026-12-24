import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { computeDefaultModpackMemoryMb } from "../src/utils/memory.ts";

describe("computeDefaultModpackMemoryMb", () => {
  it("defaults to 6144 MB when no platform recommendation or host limit is given", () => {
    const res = computeDefaultModpackMemoryMb(null, null);
    assert.deepEqual(res, { memoryMb: 6144, wasCapped: false });
  });

  it("keeps 6144 MB uncapped on 16 GB host (80% cap = 12800 MB)", () => {
    const res = computeDefaultModpackMemoryMb(6144, 16384);
    assert.deepEqual(res, { memoryMb: 6144, wasCapped: false });
  });

  it("gently caps 6144 MB to 6144/80% on 8 GB host (cap = 6144 MB)", () => {
    const res = computeDefaultModpackMemoryMb(6144, 8192);
    assert.deepEqual(res, { memoryMb: 6144, wasCapped: false });
  });

  it("gently caps 6144 MB to 3072 MB on 4 GB host (80% = 3276 -> 3072 MB)", () => {
    const res = computeDefaultModpackMemoryMb(6144, 4096);
    assert.deepEqual(res, { memoryMb: 3072, wasCapped: true });
  });

  it("caps platform FTB recommendation of 8192 MB on 8 GB host", () => {
    const res = computeDefaultModpackMemoryMb(8192, 8192);
    assert.deepEqual(res, { memoryMb: 6144, wasCapped: true });
  });
});
