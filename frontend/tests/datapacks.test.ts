import assert from "node:assert/strict";
import { describe, it } from "node:test";
import type { DatapackUpdateCandidate, InstalledDatapack } from "../src/types/datapacks.ts";
import {
  countAvailableDatapackUpdates,
  filterInstalledDatapacks,
  formatDatapackPlatformLabel,
} from "../src/utils/datapacks.ts";

describe("datapacks utils", () => {
  it("formats platform labels cleanly", () => {
    assert.equal(formatDatapackPlatformLabel("modrinth"), "Modrinth");
    assert.equal(formatDatapackPlatformLabel("curseforge"), "CurseForge");
    assert.equal(formatDatapackPlatformLabel(null), "");
  });

  it("filters managed, unmanaged, folder, disabled, and updateable datapacks", () => {
    const datapacks: InstalledDatapack[] = [
      {
        kind: "managed",
        entry_type: "archive",
        can_toggle: true,
        id: "dpk_111111111111",
        filename: "Terralith_v2.5.8.zip",
        disk_filename: "Terralith_v2.5.8.zip",
        enabled: true,
        file_size_bytes: 2048,
        modified_at: null,
        platform: "modrinth",
        project_id: "8oi3bsk5",
        slug: "terralith",
        name: "Terralith",
        author: "StardustLabs",
        icon_url: null,
        website_url: null,
        version_id: "v1",
        version_name: "2.5.8",
        mc_version: "1.21.4",
        installed_as_dependency: false,
        installed_at: null,
        updated_at: null,
        dependents: [],
      },
      {
        kind: "unmanaged",
        entry_type: "archive",
        can_toggle: true,
        id: null,
        filename: "custom.zip",
        disk_filename: "custom.zip.disabled",
        enabled: false,
        file_size_bytes: 512,
        modified_at: null,
        platform: null,
        project_id: null,
        slug: null,
        name: "custom.zip",
        author: null,
        icon_url: null,
        website_url: null,
        version_id: null,
        version_name: null,
        mc_version: null,
        installed_as_dependency: false,
        installed_at: null,
        updated_at: null,
        dependents: [],
      },
      {
        kind: "unmanaged",
        entry_type: "directory",
        can_toggle: false,
        id: null,
        filename: "unpacked_pack",
        disk_filename: "unpacked_pack",
        enabled: true,
        file_size_bytes: 1024,
        modified_at: null,
        platform: null,
        project_id: null,
        slug: null,
        name: "unpacked_pack",
        author: null,
        icon_url: null,
        website_url: null,
        version_id: null,
        version_name: null,
        mc_version: null,
        installed_as_dependency: false,
        installed_at: null,
        updated_at: null,
        dependents: [],
      },
    ];

    const updates = new Map<string, DatapackUpdateCandidate>([
      [
        "dpk_111111111111",
        {
          datapack_id: "dpk_111111111111",
          name: "Terralith",
          platform: "modrinth",
          project_id: "8oi3bsk5",
          current_version_id: "v1",
          current_version_name: "2.5.8",
          latest_version_id: "v2",
          latest_version_name: "2.5.9",
          latest_filename: "Terralith_v2.5.9.zip",
          latest_file_size_bytes: 4096,
          published_at: null,
          download_allowed: true,
          manual_download_url: null,
        },
      ],
    ]);

    assert.equal(countAvailableDatapackUpdates(datapacks, updates), 1);
    assert.equal(
      filterInstalledDatapacks(datapacks, { query: "", filter: "all", updatesById: updates }).length,
      3,
    );
    assert.equal(
      filterInstalledDatapacks(datapacks, { query: "", filter: "managed", updatesById: updates })
        .length,
      1,
    );
    assert.equal(
      filterInstalledDatapacks(datapacks, { query: "", filter: "unmanaged", updatesById: updates })
        .length,
      2,
    );
    assert.equal(
      filterInstalledDatapacks(datapacks, { query: "", filter: "disabled", updatesById: updates })
        .length,
      1,
    );
    assert.equal(
      filterInstalledDatapacks(datapacks, { query: "", filter: "updates", updatesById: updates })
        .length,
      1,
    );
    assert.equal(
      filterInstalledDatapacks(datapacks, { query: "unpacked", filter: "all", updatesById: updates })
        .length,
      1,
    );
  });
});
