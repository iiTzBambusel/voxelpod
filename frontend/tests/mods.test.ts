import assert from "node:assert/strict";
import { describe, it } from "node:test";
import type { InstalledMod, ModUpdateCandidate } from "../src/types/mods.ts";
import {
  countAvailableUpdates,
  filterInstalledMods,
  formatModLoaderLabel,
  formatModPlatformLabel,
  isServerEligibleForMods,
} from "../src/utils/mods.ts";

describe("mods utils", () => {
  it("detects eligible modloader servers and excludes vanilla, paper, and modpacks", () => {
    assert.equal(isServerEligibleForMods({ mc_type: "FABRIC", modpack_platform: null }), true);
    assert.equal(isServerEligibleForMods({ mc_type: "NEOFORGE", modpack_platform: null }), true);
    assert.equal(isServerEligibleForMods({ mc_type: "FORGE", modpack_platform: null }), true);
    assert.equal(isServerEligibleForMods({ mc_type: "VANILLA", modpack_platform: null }), false);
    assert.equal(isServerEligibleForMods({ mc_type: "PAPER", modpack_platform: null }), false);
    assert.equal(isServerEligibleForMods({ mc_type: "FABRIC", modpack_platform: "modrinth" }), false);
  });

  it("formats loader and platform labels cleanly", () => {
    assert.equal(formatModLoaderLabel("neoforge"), "NeoForge");
    assert.equal(formatModLoaderLabel("fabric"), "Fabric");
    assert.equal(formatModLoaderLabel("forge"), "Forge");
    assert.equal(formatModPlatformLabel("modrinth"), "Modrinth");
    assert.equal(formatModPlatformLabel("curseforge"), "CurseForge");
  });

  it("filters managed, unmanaged, disabled, and updateable mods", () => {
    const mods: InstalledMod[] = [
      {
        kind: "managed",
        id: "mod_111111111111",
        filename: "sodium-1.0.jar",
        disk_filename: "sodium-1.0.jar",
        enabled: true,
        file_size_bytes: 1024,
        modified_at: null,
        platform: "modrinth",
        project_id: "AANobbMI",
        slug: "sodium",
        name: "Sodium",
        author: "jellysquid3",
        icon_url: null,
        website_url: null,
        version_id: "v1",
        version_name: "1.0.0",
        mc_version: "1.21.1",
        loader: "fabric",
        installed_as_dependency: false,
        installed_at: null,
        updated_at: null,
        dependents: [],
      },
      {
        kind: "unmanaged",
        id: null,
        filename: "custom.jar",
        disk_filename: "custom.jar.disabled",
        enabled: false,
        file_size_bytes: 512,
        modified_at: null,
        platform: null,
        project_id: null,
        slug: null,
        name: "custom.jar",
        author: null,
        icon_url: null,
        website_url: null,
        version_id: null,
        version_name: null,
        mc_version: null,
        loader: null,
        installed_as_dependency: false,
        installed_at: null,
        updated_at: null,
        dependents: [],
      },
    ];

    const updates = new Map<string, ModUpdateCandidate>([
      [
        "mod_111111111111",
        {
          mod_id: "mod_111111111111",
          name: "Sodium",
          platform: "modrinth",
          project_id: "AANobbMI",
          current_version_id: "v1",
          current_version_name: "1.0.0",
          latest_version_id: "v2",
          latest_version_name: "2.0.0",
          latest_filename: "sodium-2.0.jar",
          latest_file_size_bytes: 2048,
          published_at: null,
          download_allowed: true,
          manual_download_url: null,
        },
      ],
    ]);

    assert.equal(countAvailableUpdates(mods, updates), 1);
    assert.equal(filterInstalledMods(mods, { query: "", filter: "all", updatesByModId: updates }).length, 2);
    assert.equal(filterInstalledMods(mods, { query: "", filter: "managed", updatesByModId: updates }).length, 1);
    assert.equal(filterInstalledMods(mods, { query: "", filter: "unmanaged", updatesByModId: updates }).length, 1);
    assert.equal(filterInstalledMods(mods, { query: "", filter: "disabled", updatesByModId: updates }).length, 1);
    assert.equal(filterInstalledMods(mods, { query: "", filter: "updates", updatesByModId: updates }).length, 1);
    assert.equal(filterInstalledMods(mods, { query: "sod", filter: "all", updatesByModId: updates }).length, 1);
  });
});
