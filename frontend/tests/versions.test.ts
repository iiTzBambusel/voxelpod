import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  compareMcVersions,
  detectVersionSeries,
  filterAndSortMcVersions,
  getAllowedTargetTypes,
  isBaseVersionUpgradeAllowed,
} from "../src/utils/versions.ts";

describe("versions helpers", () => {
  it("enforces allowed type transitions", () => {
    assert.deepEqual(getAllowedTargetTypes("VANILLA"), [
      "VANILLA",
      "PAPER",
      "FABRIC",
      "NEOFORGE",
      "FORGE",
    ]);
    assert.deepEqual(getAllowedTargetTypes("PAPER"), ["PAPER", "VANILLA"]);
    assert.deepEqual(getAllowedTargetTypes("FABRIC"), ["FABRIC"]);
    assert.deepEqual(getAllowedTargetTypes("NEOFORGE"), ["NEOFORGE"]);
    assert.deepEqual(getAllowedTargetTypes("FORGE"), ["FORGE"]);
  });

  it("compares classic 1.x, year-based 26.x, and pre-release versions", () => {
    assert.equal(compareMcVersions("1.20.4", "1.21.4"), -1);
    assert.equal(compareMcVersions("1.21.11", "26.1"), -1);
    assert.equal(compareMcVersions("1.21.5-rc1", "1.21.5"), -1);
    assert.equal(compareMcVersions("1.21.5-pre2", "1.21.5-rc1"), -1);
    assert.equal(compareMcVersions("1.21.4", "1.21.4"), 0);
  });

  it("handles LATEST pinning and downgrade blocking", () => {
    assert.equal(isBaseVersionUpgradeAllowed("1.20.4", "1.20.4", "LATEST"), true);
    assert.equal(isBaseVersionUpgradeAllowed("1.20.4", "1.20.4", "1.21.4"), true);
    assert.equal(isBaseVersionUpgradeAllowed("1.21.4", "1.21.4", "1.20.4"), false);
    assert.equal(isBaseVersionUpgradeAllowed("LATEST", null, "1.21.4"), false);
    assert.equal(isBaseVersionUpgradeAllowed("LATEST", "1.21.4", "1.21.4"), true);
    assert.equal(isBaseVersionUpgradeAllowed("LATEST", "1.21.4", "1.21.1"), false);
  });

  it("sorts prefix matches before substring matches while preserving order", () => {
    const sample = ["26.1.2", "1.21.4", "1.20.4", "26.1", "1.12.2", "21.1"];
    assert.deepEqual(filterAndSortMcVersions(sample, "21"), ["21.1", "1.21.4"]);
    assert.deepEqual(filterAndSortMcVersions(sample, "26.1"), ["26.1.2", "26.1"]);
    assert.deepEqual(filterAndSortMcVersions(sample, ""), sample);
  });

  it("detects version series prefixes like 26, 26.1, or 1.21.*", () => {
    const catalog = ["26.4.1", "26.4", "26.1.2", "26.1.1", "26.1", "1.21.4", "1.21"];
    const s26 = detectVersionSeries(catalog, "26");
    assert.ok(s26);
    assert.equal(s26.seriesValue, "26.*");
    assert.equal(s26.prefix, "26");
    assert.deepEqual(s26.matches, ["26.4.1", "26.4", "26.1.2", "26.1.1", "26.1"]);

    const s261 = detectVersionSeries(catalog, "26.1.*");
    assert.ok(s261);
    assert.equal(s261.seriesValue, "26.1.*");
    assert.deepEqual(s261.matches, ["26.1.2", "26.1.1", "26.1"]);

    assert.equal(detectVersionSeries(catalog, "26.1.2"), null);
    assert.equal(detectVersionSeries(catalog, ""), null);
  });
});
