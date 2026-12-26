import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { describe, it } from "node:test";
import { fileURLToPath } from "node:url";
import { buildSearchIndex, searchDocs } from "../src/utils/docsSearch.ts";
import { parseSafeMarkdown } from "../src/utils/markdown.ts";
import {
  USER_GUIDE_CHAPTERS_META,
  extractSafeImageFilename,
  parseInternalDocHref,
} from "../src/utils/userGuideMeta.ts";

const TESTS_DIR = path.dirname(fileURLToPath(import.meta.url));
const USER_GUIDE_DIR = path.resolve(TESTS_DIR, "../../docs/user-guide");
const IMAGES_DIR = path.join(USER_GUIDE_DIR, "images");

function collectHeadingIds(markdown: string): Set<string> {
  const ids = new Set<string>();
  for (const block of parseSafeMarkdown(markdown)) {
    if (block.type === "heading") {
      ids.add(block.id);
    }
  }
  return ids;
}

describe("userGuide integrity", () => {
  it("contains all chapters, valid images, valid internal links, and no unsafe HTML", () => {
    const existingImages = new Set(
      fs
        .readdirSync(IMAGES_DIR)
        .filter((name) => name.endsWith(".webp")),
    );
    assert.ok(existingImages.size >= 9, "Expected at least 9 .webp demo screenshots");

    const chaptersBySlug = new Map<string, { title: string; markdown: string; ids: Set<string> }>();

    for (const meta of USER_GUIDE_CHAPTERS_META) {
      const filePath = path.join(USER_GUIDE_DIR, meta.fileName);
      assert.ok(fs.existsSync(filePath), `Missing user guide chapter: ${meta.fileName}`);
      const markdown = fs.readFileSync(filePath, "utf8");
      assert.ok(markdown.trim().length > 100, `Chapter ${meta.fileName} is unexpectedly short`);

      const lower = markdown.toLowerCase();
      assert.ok(!lower.includes("<script"), `Forbidden <script in ${meta.fileName}`);
      assert.ok(!lower.includes("<iframe"), `Forbidden <iframe in ${meta.fileName}`);
      assert.ok(!lower.includes("<img "), `Forbidden raw <img> in ${meta.fileName}`);
      assert.ok(!lower.includes("javascript:"), `Forbidden javascript: in ${meta.fileName}`);
      assert.ok(!lower.includes("file://"), `Forbidden file:// in ${meta.fileName}`);

      const blocks = parseSafeMarkdown(markdown);
      assert.equal(blocks[0]?.type, "heading", `First block in ${meta.fileName} must be H1`);
      if (blocks[0]?.type === "heading") {
        assert.equal(blocks[0].level, 1, `First heading in ${meta.fileName} must be H1`);
      }

      // Verify all markdown image references resolve to existing local .webp assets
      const imgMatches = markdown.matchAll(/!\[([^\]]*)\]\(([^)]+)\)/g);
      for (const match of imgMatches) {
        const rawSrc = match[2]?.trim() ?? "";
        const filename = extractSafeImageFilename(rawSrc);
        assert.ok(filename, `Invalid or external image src "${rawSrc}" in ${meta.fileName}`);
        assert.ok(
          existingImages.has(filename),
          `Referenced screenshot "${filename}" in ${meta.fileName} does not exist`,
        );
      }

      chaptersBySlug.set(meta.slug, {
        title: meta.title,
        markdown,
        ids: collectHeadingIds(markdown),
      });
    }

    // Verify all internal cross-chapter links and #anchors exist
    for (const meta of USER_GUIDE_CHAPTERS_META) {
      const chapter = chaptersBySlug.get(meta.slug)!;
      const linkMatches = chapter.markdown.matchAll(/(?<!!)\[([^\]]+)\]\(([^)]+)\)/g);
      for (const match of linkMatches) {
        const rawHref = match[2]?.trim() ?? "";
        if (rawHref.startsWith("https://")) {
          continue;
        }
        const parsed = parseInternalDocHref(rawHref, meta.slug);
        assert.ok(parsed, `Invalid non-https link "${rawHref}" in ${meta.fileName}`);
        const target = chaptersBySlug.get(parsed.slug);
        assert.ok(target, `Target chapter "${parsed.slug}" missing for "${rawHref}"`);
        if (parsed.hash) {
          assert.ok(
            target.ids.has(parsed.hash),
            `Anchor "#${parsed.hash}" not found in "${parsed.slug}.md" (referenced from ${meta.fileName})`,
          );
        }
      }
    }

    // Verify search index works across real chapters
    const index = buildSearchIndex(
      USER_GUIDE_CHAPTERS_META.map((m) => ({
        slug: m.slug,
        title: m.title,
        markdown: chaptersBySlug.get(m.slug)!.markdown,
      })),
    );
    for (const term of ["rollback", "webhook", "aikar", "voxelpod-cli"]) {
      const hits = searchDocs(index, term);
      assert.ok(hits.length >= 1, `Expected search results for "${term}"`);
    }
  });
});
