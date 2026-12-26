import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  parseInlineMarkdown,
  parseSafeMarkdown,
  sanitizeHttpsHref,
  slugifyHeading,
} from "../src/utils/markdown.ts";
import {
  extractSafeImageFilename,
  parseInternalDocHref,
} from "../src/utils/userGuideMeta.ts";

describe("sanitizeHttpsHref", () => {
  it("allows valid https URLs and rejects unsafe schemes", () => {
    assert.equal(
      sanitizeHttpsHref("https://github.com/iiTzBambusel/voxelpod/releases/tag/v0.2.5"),
      "https://github.com/iiTzBambusel/voxelpod/releases/tag/v0.2.5",
    );
    assert.equal(sanitizeHttpsHref("http://example.com"), null);
    assert.equal(sanitizeHttpsHref("javascript:alert(1)"), null);
    assert.equal(sanitizeHttpsHref("data:text/html,<script>alert(1)</script>"), null);
    assert.equal(sanitizeHttpsHref("vbscript:msgbox(1)"), null);
    assert.equal(sanitizeHttpsHref("https://example.com/a\nb"), null);
  });
});

describe("slugifyHeading", () => {
  it("produces GitHub-compatible heading anchors", () => {
    assert.equal(slugifyHeading("One-Click Rollback"), "one-click-rollback");
    assert.equal(slugifyHeading("Backup & `RCON` Flush"), "backup-rcon-flush");
    assert.equal(slugifyHeading("2. Creating a Server"), "2-creating-a-server");
  });
});

describe("parseSafeMarkdown", () => {
  it("parses headings, lists, blockquotes, code blocks, and inline formatting", () => {
    const md = [
      "## What's Changed",
      "",
      "- Added **slider** and *safe* `markdown` support.",
      "- See [Release](https://github.com/iiTzBambusel/voxelpod) or https://example.com/docs.",
      "",
      "1. First step",
      "2. Second step",
      "",
      "> Upgrade note",
      "",
      "```bash",
      "docker compose pull voxelpod",
      "```",
    ].join("\n");

    const blocks = parseSafeMarkdown(md);
    assert.equal(blocks[0]?.type, "heading");
    if (blocks[0]?.type === "heading") {
      assert.equal(blocks[0].id, "whats-changed");
    }
    assert.equal(blocks[1]?.type, "unordered_list");
    assert.equal(blocks[2]?.type, "ordered_list");
    assert.equal(blocks[3]?.type, "blockquote");
    assert.equal(blocks[4]?.type, "code_block");

    if (blocks[1]?.type === "unordered_list") {
      const secondItem = blocks[1].items[1];
      const links = secondItem.filter((n) => n.type === "link");
      assert.equal(links.length, 2);
    }
  });

  it("deduplicates duplicate heading IDs", () => {
    const blocks = parseSafeMarkdown("## Overview\n\n## Overview\n\n## Overview");
    const ids = blocks
      .filter((b) => b.type === "heading")
      .map((b) => (b.type === "heading" ? b.id : ""));
    assert.deepEqual(ids, ["overview", "overview-1", "overview-2"]);
  });

  it("parses GFM pipe tables and GitHub callouts", () => {
    const md = [
      "| Setting | Default | Notes |",
      "| :--- | :---: | ---: |",
      "| `PORT` | `25565` | Auto |",
      "",
      "> [!WARNING]",
      "> Always stop the server before editing files.",
    ].join("\n");

    const blocks = parseSafeMarkdown(md);
    assert.equal(blocks[0]?.type, "table");
    if (blocks[0]?.type === "table") {
      assert.deepEqual(blocks[0].alignments, ["left", "center", "right"]);
      assert.equal(blocks[0].headers.length, 3);
      assert.equal(blocks[0].rows.length, 1);
    }
    assert.equal(blocks[1]?.type, "callout");
    if (blocks[1]?.type === "callout") {
      assert.equal(blocks[1].variant, "warning");
      assert.equal(blocks[1].paragraphs.length, 1);
    }
  });

  it("blocks images in default mode and enforces allowlist in docs mode", () => {
    const md = [
      "![Local shot](./images/01-dashboard-overview.webp)",
      "",
      "![Remote tracker](https://evil.test/pixel.png)",
      "",
      "![Svg payload](data:image/svg+xml,<svg/>)",
      "",
      "![Traversal](../secrets/master.key)",
    ].join("\n");

    const defaultBlocks = parseSafeMarkdown(md);
    assert.equal(defaultBlocks.filter((b) => b.type === "image").length, 0);

    const allowlisted = new Map([["01-dashboard-overview.webp", "/assets/01-dashboard.webp"]]);
    const docsBlocks = parseSafeMarkdown(md, {
      resolveImage: (raw) => {
        const name = extractSafeImageFilename(raw);
        return name ? (allowlisted.get(name) ?? null) : null;
      },
    });
    const images = docsBlocks.filter((b) => b.type === "image");
    assert.equal(images.length, 1);
    if (images[0]?.type === "image") {
      assert.equal(images[0].src, "/assets/01-dashboard.webp");
    }
  });

  it("resolves safe internal doc links only when enabled and rejects unsafe targets", () => {
    const md = [
      "[Backups](./backups-and-schedules.md#one-click-rollback)",
      "[Same page](#overview)",
      "[Traversal](../etc/passwd)",
      "[Js](javascript:alert(1))",
    ].join(" ");

    const defaultNodes = parseInlineMarkdown(md);
    assert.equal(defaultNodes.filter((n) => n.type === "internal_link").length, 0);

    const docsNodes = parseInlineMarkdown(md, {
      resolveInternalLink: (href) => parseInternalDocHref(href, "getting-started"),
    });
    const internalLinks = docsNodes.filter((n) => n.type === "internal_link");
    assert.deepEqual(internalLinks, [
      {
        type: "internal_link",
        label: "Backups",
        slug: "backups-and-schedules",
        hash: "one-click-rollback",
      },
      {
        type: "internal_link",
        label: "Same page",
        slug: "getting-started",
        hash: "overview",
      },
    ]);
  });

  it("neutralizes XSS payloads and unsafe link schemes", () => {
    const blocks = parseSafeMarkdown(
      '<script>alert(1)</script> <img src=x onerror=alert(1)> [click](javascript:alert(1)) [data](data:text/html,<script>) [http](http://insecure.example)',
    );
    assert.equal(blocks.length, 1);
    const para = blocks[0];
    assert.equal(para?.type, "paragraph");
    if (para?.type === "paragraph") {
      const links = para.children.filter((n) => n.type === "link");
      assert.equal(links.length, 0);
      const fullText = para.children
        .map((n) => ("text" in n ? n.text : ""))
        .join("");
      assert.ok(fullText.includes("<script>alert(1)</script>"));
      assert.ok(fullText.includes("click"));
      assert.ok(fullText.includes("data"));
      assert.ok(fullText.includes("http"));
    }

    const inline = parseInlineMarkdown("[ok](https://example.com/test)");
    assert.deepEqual(inline, [
      { type: "link", label: "ok", href: "https://example.com/test" },
    ]);
  });
});
