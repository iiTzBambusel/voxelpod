import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  compareMcVersions,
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
});
