import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  parseInlineMarkdown,
  parseSafeMarkdown,
  sanitizeHttpsHref,
} from "../src/utils/markdown.ts";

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
