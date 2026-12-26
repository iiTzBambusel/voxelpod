import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  buildSearchIndex,
  searchDocs,
  splitHighlightSegments,
} from "../src/utils/docsSearch.ts";

describe("docsSearch", () => {
  const sampleChapters = [
    {
      slug: "backups-and-schedules",
      title: "Backups, Rollback & Schedules",
      markdown: [
        "# Backups, Rollback & Schedules",
        "",
        "## Backup Profiles",
        "Create live or cold .tar.zst snapshots with configurable retention.",
        "",
        "## One-Click Rollback",
        "Restore any backup and automatically roll back server metadata.",
      ].join("\n"),
    },
    {
      slug: "webhooks-and-notifications",
      title: "Discord Webhooks",
      markdown: [
        "# Discord Webhooks",
        "",
        "## Thread Support",
        "Append ?thread_id=123456789012345678 to target a Discord forum thread.",
      ].join("\n"),
    },
  ];

  it("indexes sections and matches multi-term queries with title priority", () => {
    const index = buildSearchIndex(sampleChapters);
    assert.equal(index.length, 3);

    const results = searchDocs(index, "backup rollback");
    assert.ok(results.length >= 1);
    assert.equal(results[0]?.chapterSlug, "backups-and-schedules");
    assert.equal(results[0]?.sectionId, "one-click-rollback");
    assert.ok(results[0]?.snippet.toLowerCase().includes("restore"));
  });

  it("returns empty results for empty or non-matching queries", () => {
    const index = buildSearchIndex(sampleChapters);
    assert.deepEqual(searchDocs(index, "   "), []);
    assert.deepEqual(searchDocs(index, "nonexistenttermxyz"), []);
  });

  it("splits text into safe highlight segments", () => {
    const segments = splitHighlightSegments("Enable One-Click Rollback safely.", ["rollback"]);
    assert.deepEqual(segments, [
      { text: "Enable One-Click ", match: false },
      { text: "Rollback", match: true },
      { text: " safely.", match: false },
    ]);
  });
});
