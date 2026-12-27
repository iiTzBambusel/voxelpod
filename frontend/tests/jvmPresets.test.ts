import assert from "node:assert/strict";
import test from "node:test";
import {
  calculateContainerHeadroomMb,
  calculateContainerLimitMb,
  getJvmPresetWarnings,
  getRecommendedJvmPreset,
  isArm64Arch,
  isJvmPresetCompatibleWithImage,
  isPreAllocatedJvmPreset,
  parseImageJavaMajor,
} from "../src/utils/jvmPresets.ts";

test("container headroom scales at 25% clamped between 512 MB and 4096 MB", () => {
  assert.equal(calculateContainerHeadroomMb(1024), 512);
  assert.equal(calculateContainerHeadroomMb(2048), 512);
  assert.equal(calculateContainerHeadroomMb(4096), 1024);
  assert.equal(calculateContainerHeadroomMb(8192), 2048);
  assert.equal(calculateContainerHeadroomMb(12288), 3072);
  assert.equal(calculateContainerHeadroomMb(16384), 4096);
  assert.equal(calculateContainerHeadroomMb(32768), 4096);
  assert.equal(calculateContainerLimitMb(16384), 20480);
});

test("parseImageJavaMajor and Java compatibility validation", () => {
  assert.equal(parseImageJavaMajor("itzg/minecraft-server:latest"), 25);
  assert.equal(parseImageJavaMajor("itzg/minecraft-server:java21"), 21);
  assert.equal(parseImageJavaMajor("itzg/minecraft-server:java17"), 17);
  assert.equal(parseImageJavaMajor("itzg/minecraft-server:java8"), 8);

  assert.equal(isJvmPresetCompatibleWithImage("meowice", "itzg/minecraft-server:java8").compatible, false);
  assert.equal(isJvmPresetCompatibleWithImage("meowice", "itzg/minecraft-server:java17").compatible, true);
  assert.equal(
    isJvmPresetCompatibleWithImage("meowice_zgc", "itzg/minecraft-server:java17").compatible,
    false,
  );
  assert.equal(
    isJvmPresetCompatibleWithImage("meowice_zgc", "itzg/minecraft-server:java21").compatible,
    true,
  );
  assert.equal(isPreAllocatedJvmPreset("none"), false);
  assert.equal(isPreAllocatedJvmPreset("meowice"), true);
});

test("recommendations and hard vs soft warnings", () => {
  assert.equal(
    getRecommendedJvmPreset({
      memoryMb: 2048,
      image: "itzg/minecraft-server:latest",
      hostCpuCores: 8,
    }),
    "none",
  );
  assert.equal(
    getRecommendedJvmPreset({
      memoryMb: 8192,
      image: "itzg/minecraft-server:latest",
      hostCpuCores: 8,
    }),
    "meowice",
  );
  assert.equal(
    getRecommendedJvmPreset({
      memoryMb: 8192,
      image: "itzg/minecraft-server:java8",
      hostCpuCores: 8,
    }),
    "aikar",
  );
  assert.equal(
    getRecommendedJvmPreset({
      memoryMb: 32768,
      image: "itzg/minecraft-server:latest",
      hostCpuCores: 12,
    }),
    "meowice_zgc",
  );

  const zgcLow = getJvmPresetWarnings({
    preset: "meowice_zgc",
    memoryMb: 8192,
    image: "itzg/minecraft-server:latest",
    hostCpuCores: 4,
    hostArch: "aarch64",
  });
  assert.equal(zgcLow.hardError, null);
  assert.equal(zgcLow.softWarnings.length, 4);
  assert.equal(isArm64Arch("aarch64"), true);

  const javaMismatch = getJvmPresetWarnings({
    preset: "meowice_zgc",
    memoryMb: 32768,
    image: "itzg/minecraft-server:java17",
    hostCpuCores: 12,
  });
  assert.ok(javaMismatch.hardError);
});
