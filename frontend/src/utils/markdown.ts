export type MarkdownInline =
  | { type: "text"; text: string }
  | { type: "strong"; children: MarkdownInline[] }
  | { type: "em"; children: MarkdownInline[] }
  | { type: "code"; text: string }
  | { type: "link"; label: string; href: string }
  | { type: "internal_link"; label: string; slug: string; hash?: string };

export type CalloutVariant = "note" | "tip" | "important" | "warning" | "caution";
export type TableAlignment = "left" | "center" | "right" | null;

export type MarkdownBlock =
  | { type: "heading"; level: 1 | 2 | 3 | 4; id: string; children: MarkdownInline[] }
  | { type: "paragraph"; children: MarkdownInline[] }
  | { type: "unordered_list"; items: MarkdownInline[][] }
  | { type: "ordered_list"; items: MarkdownInline[][] }
  | { type: "blockquote"; children: MarkdownInline[] }
  | { type: "callout"; variant: CalloutVariant; paragraphs: MarkdownInline[][] }
  | {
      type: "table";
      headers: MarkdownInline[][];
      alignments: TableAlignment[];
      rows: MarkdownInline[][][];
    }
  | { type: "image"; alt: string; src: string }
  | { type: "code_block"; language: string; code: string }
  | { type: "hr" };

export interface ParseMarkdownOptions {
  resolveImage?: (rawSrc: string) => string | null;
  resolveInternalLink?: (rawHref: string) => { slug: string; hash?: string } | null;
}

const HEADING_RE = /^(#{1,4})\s+(.+?)\s*#*\s*$/;
const HR_RE = /^(?:-{3,}|\*{3,}|_{3,})\s*$/;
const UL_RE = /^[-*+]\s+(.+)$/;
const OL_RE = /^\d+\.\s+(.+)$/;
const QUOTE_RE = /^>\s?(.*)$/;
const CALLOUT_TAG_RE = /^\[!(NOTE|TIP|IMPORTANT|WARNING|CAUTION)\]\s*(.*)$/i;
const FENCE_RE = /^```([A-Za-z0-9_+-]*)\s*$/;
const IMAGE_BLOCK_RE = /^!\[([^\]]*)\]\(([^)]+)\)\s*$/;

export function sanitizeHttpsHref(raw: string): string | null {
  const cleaned = raw.trim();
  if (!cleaned || cleaned.length > 2048) {
    return null;
  }
  for (let i = 0; i < cleaned.length; i += 1) {
    const code = cleaned.charCodeAt(i);
    if (code <= 31 || code === 127 || /\s/.test(cleaned[i])) {
      return null;
    }
  }
  try {
    const parsed = new URL(cleaned);
    if (parsed.protocol !== "https:" || !parsed.hostname) {
      return null;
    }
    return parsed.toString();
  } catch {
    return null;
  }
}

export function extractPlainText(nodes: ReadonlyArray<MarkdownInline>): string {
  return nodes
    .map((node) => {
      switch (node.type) {
        case "text":
        case "code":
          return node.text;
        case "link":
        case "internal_link":
          return node.label;
        case "strong":
        case "em":
          return extractPlainText(node.children);
      }
    })
    .join("");
}

/**
 * GitHub-compatible heading slugifier.
 */
export function slugifyHeading(text: string): string {
  const normalized = text
    .trim()
    .toLowerCase()
    .replace(/[`*_~]/g, "")
    .replace(/[^\p{L}\p{N}\s-]/gu, "")
    .replace(/\s+/g, "-")
    .replace(/^-+|-+$/g, "");
  return normalized || "section";
}

function findClosingDelimiter(text: string, delimiter: string, startIndex: number): number {
  let idx = startIndex;
  while (idx < text.length) {
    if (text[idx] === "\\") {
      idx += 2;
      continue;
    }
    if (text.startsWith(delimiter, idx)) {
      return idx;
    }
    idx += 1;
  }
  return -1;
}

function pushText(nodes: MarkdownInline[], value: string): void {
  if (!value) return;
  const last = nodes[nodes.length - 1];
  if (last && last.type === "text") {
    last.text += value;
  } else {
    nodes.push({ type: "text", text: value });
  }
}

export function parseInlineMarkdown(
  text: string,
  options?: Pick<ParseMarkdownOptions, "resolveInternalLink">,
): MarkdownInline[] {
  const nodes: MarkdownInline[] = [];
  let idx = 0;

  while (idx < text.length) {
    const ch = text[idx];

    // Escaped punctuation
    if (ch === "\\" && idx + 1 < text.length) {
      pushText(nodes, text[idx + 1]);
      idx += 2;
      continue;
    }

    // Inline code
    if (ch === "`") {
      const end = text.indexOf("`", idx + 1);
      if (end > idx + 1) {
        nodes.push({ type: "code", text: text.slice(idx + 1, end) });
        idx = end + 1;
        continue;
      }
    }

    // Bold **...**
    if (text.startsWith("**", idx)) {
      const end = findClosingDelimiter(text, "**", idx + 2);
      if (end > idx + 2) {
        nodes.push({
          type: "strong",
          children: parseInlineMarkdown(text.slice(idx + 2, end), options),
        });
        idx = end + 2;
        continue;
      }
    }

    // Italic *...* (avoid matching ** or mid-word)
    if (ch === "*" && !text.startsWith("**", idx)) {
      const end = findClosingDelimiter(text, "*", idx + 1);
      if (end > idx + 1 && !text.startsWith("**", end)) {
        nodes.push({
          type: "em",
          children: parseInlineMarkdown(text.slice(idx + 1, end), options),
        });
        idx = end + 1;
        continue;
      }
    }

    // Markdown link [label](url)
    if (ch === "[") {
      const closeBracket = text.indexOf("]", idx + 1);
      if (closeBracket > idx + 1 && text[closeBracket + 1] === "(") {
        const closeParen = text.indexOf(")", closeBracket + 2);
        if (closeParen > closeBracket + 2) {
          const label = text.slice(idx + 1, closeBracket);
          const rawUrl = text.slice(closeBracket + 2, closeParen);
          const safeHref = sanitizeHttpsHref(rawUrl);
          if (safeHref) {
            nodes.push({ type: "link", label, href: safeHref });
          } else if (options?.resolveInternalLink) {
            const internalTarget = options.resolveInternalLink(rawUrl);
            if (internalTarget) {
              nodes.push({
                type: "internal_link",
                label,
                slug: internalTarget.slug,
                hash: internalTarget.hash,
              });
            } else {
              pushText(nodes, label);
            }
          } else {
            pushText(nodes, label);
          }
          idx = closeParen + 1;
          continue;
        }
      }
    }

    // Bare https:// URL
    if (text.startsWith("https://", idx)) {
      const prevChar = idx > 0 ? text[idx - 1] : "";
      if (!prevChar || /[\s([<]/.test(prevChar)) {
        let end = idx + 8;
        while (end < text.length && !/[\s<>]/.test(text[end])) {
          end += 1;
        }
        let rawUrl = text.slice(idx, end);
        let trailing = "";
        while (rawUrl.length > 8 && /[.,);:!?]$/.test(rawUrl)) {
          trailing = rawUrl[rawUrl.length - 1] + trailing;
          rawUrl = rawUrl.slice(0, -1);
        }
        const safeHref = sanitizeHttpsHref(rawUrl);
        if (safeHref) {
          nodes.push({ type: "link", label: rawUrl, href: safeHref });
          if (trailing) pushText(nodes, trailing);
          idx = end;
          continue;
        }
      }
    }

    pushText(nodes, ch);
    idx += 1;
  }

  return nodes;
}

function splitTableRow(line: string): string[] | null {
  const trimmed = line.trim();
  if (!trimmed.includes("|")) {
    return null;
  }
  let inner = trimmed;
  if (inner.startsWith("|")) {
    inner = inner.slice(1);
  }
  if (inner.endsWith("|") && !inner.endsWith("\\|")) {
    inner = inner.slice(0, -1);
  }
  const cells: string[] = [];
  let current = "";
  for (let i = 0; i < inner.length; i += 1) {
    if (inner[i] === "\\" && inner[i + 1] === "|") {
      current += "|";
      i += 1;
      continue;
    }
    if (inner[i] === "|") {
      cells.push(current.trim());
      current = "";
    } else {
      current += inner[i];
    }
  }
  cells.push(current.trim());
  return cells.length >= 2 ? cells : null;
}

function parseTableSeparator(line: string, expectedCols: number): TableAlignment[] | null {
  const cells = splitTableRow(line);
  if (!cells || cells.length !== expectedCols) {
    return null;
  }
  const alignments: TableAlignment[] = [];
  for (const cell of cells) {
    if (!/^:?-{3,}:?$/.test(cell)) {
      return null;
    }
    const left = cell.startsWith(":");
    const right = cell.endsWith(":");
    if (left && right) {
      alignments.push("center");
    } else if (right) {
      alignments.push("right");
    } else if (left) {
      alignments.push("left");
    } else {
      alignments.push(null);
    }
  }
  return alignments;
}

function isTableStart(lines: ReadonlyArray<string>, index: number): boolean {
  if (index + 1 >= lines.length) {
    return false;
  }
  const headerCells = splitTableRow(lines[index]);
  if (!headerCells) {
    return false;
  }
  return parseTableSeparator(lines[index + 1], headerCells.length) !== null;
}

export function parseSafeMarkdown(
  source: string,
  options?: ParseMarkdownOptions,
): MarkdownBlock[] {
  const lines = source.replace(/\r\n?/g, "\n").split("\n");
  const blocks: MarkdownBlock[] = [];
  const slugCounts = new Map<string, number>();
  let i = 0;

  while (i < lines.length) {
    const line = lines[i];
    const trimmed = line.trim();

    if (!trimmed) {
      i += 1;
      continue;
    }

    // Fenced code block
    const fenceMatch = FENCE_RE.exec(trimmed);
    if (fenceMatch) {
      const language = fenceMatch[1] ?? "";
      const codeLines: string[] = [];
      i += 1;
      while (i < lines.length && !lines[i].trim().startsWith("```")) {
        codeLines.push(lines[i]);
        i += 1;
      }
      if (i < lines.length) {
        i += 1;
      }
      blocks.push({ type: "code_block", language, code: codeLines.join("\n") });
      continue;
    }

    // Heading
    const headingMatch = HEADING_RE.exec(trimmed);
    if (headingMatch) {
      const level = Math.min(4, Math.max(1, headingMatch[1].length)) as 1 | 2 | 3 | 4;
      const children = parseInlineMarkdown(headingMatch[2], options);
      const baseSlug = slugifyHeading(extractPlainText(children));
      const seenCount = slugCounts.get(baseSlug) ?? 0;
      slugCounts.set(baseSlug, seenCount + 1);
      const id = seenCount === 0 ? baseSlug : `${baseSlug}-${seenCount}`;
      blocks.push({ type: "heading", level, id, children });
      i += 1;
      continue;
    }

    // Horizontal rule
    if (HR_RE.test(trimmed)) {
      blocks.push({ type: "hr" });
      i += 1;
      continue;
    }

    // Standalone image block (only rendered if resolveImage allows it)
    const imageMatch = IMAGE_BLOCK_RE.exec(trimmed);
    if (imageMatch) {
      const alt = imageMatch[1].trim();
      const rawSrc = imageMatch[2].trim();
      const resolvedSrc = options?.resolveImage ? options.resolveImage(rawSrc) : null;
      if (resolvedSrc) {
        blocks.push({ type: "image", alt, src: resolvedSrc });
      } else if (alt) {
        blocks.push({ type: "paragraph", children: [{ type: "text", text: alt }] });
      }
      i += 1;
      continue;
    }

    // GFM Pipe Table
    if (isTableStart(lines, i)) {
      const headerCells = splitTableRow(lines[i])!;
      const alignments = parseTableSeparator(lines[i + 1], headerCells.length)!;
      const headers = headerCells.map((cell) => parseInlineMarkdown(cell, options));
      const rows: MarkdownInline[][][] = [];
      i += 2;
      while (i < lines.length) {
        const rowRaw = lines[i].trim();
        if (!rowRaw) {
          break;
        }
        const parsedRow = splitTableRow(rowRaw);
        if (!parsedRow) {
          break;
        }
        const normalizedCells: MarkdownInline[][] = [];
        for (let col = 0; col < headerCells.length; col += 1) {
          normalizedCells.push(parseInlineMarkdown(parsedRow[col] ?? "", options));
        }
        rows.push(normalizedCells);
        i += 1;
      }
      blocks.push({ type: "table", headers, alignments, rows });
      continue;
    }

    // Blockquote or GitHub Callout (> [!NOTE], > [!TIP], > [!IMPORTANT], > [!WARNING], > [!CAUTION])
    if (QUOTE_RE.test(trimmed)) {
      const quoteLines: string[] = [];
      while (i < lines.length && QUOTE_RE.test(lines[i].trim())) {
        const m = QUOTE_RE.exec(lines[i].trim());
        quoteLines.push(m?.[1] ?? "");
        i += 1;
      }
      const firstLine = quoteLines[0]?.trim() ?? "";
      const calloutMatch = CALLOUT_TAG_RE.exec(firstLine);
      if (calloutMatch) {
        const variant = calloutMatch[1].toLowerCase() as CalloutVariant;
        const remainderFirst = calloutMatch[2]?.trim() ?? "";
        const bodyLines = remainderFirst
          ? [remainderFirst, ...quoteLines.slice(1)]
          : quoteLines.slice(1);
        const paragraphs: MarkdownInline[][] = [];
        let currentPara: string[] = [];
        for (const qLine of bodyLines) {
          const clean = qLine.trim();
          if (!clean) {
            if (currentPara.length > 0) {
              paragraphs.push(parseInlineMarkdown(currentPara.join(" "), options));
              currentPara = [];
            }
          } else {
            currentPara.push(clean);
          }
        }
        if (currentPara.length > 0) {
          paragraphs.push(parseInlineMarkdown(currentPara.join(" "), options));
        }
        blocks.push({ type: "callout", variant, paragraphs });
      } else {
        blocks.push({
          type: "blockquote",
          children: parseInlineMarkdown(quoteLines.join(" "), options),
        });
      }
      continue;
    }

    // Unordered list
    if (UL_RE.test(trimmed)) {
      const items: MarkdownInline[][] = [];
      while (i < lines.length) {
        const m = UL_RE.exec(lines[i].trim());
        if (!m) break;
        items.push(parseInlineMarkdown(m[1], options));
        i += 1;
      }
      blocks.push({ type: "unordered_list", items });
      continue;
    }

    // Ordered list
    if (OL_RE.test(trimmed)) {
      const items: MarkdownInline[][] = [];
      while (i < lines.length) {
        const m = OL_RE.exec(lines[i].trim());
        if (!m) break;
        items.push(parseInlineMarkdown(m[1], options));
        i += 1;
      }
      blocks.push({ type: "ordered_list", items });
      continue;
    }

    // Paragraph (coalesce contiguous non-empty, non-block lines)
    const paraLines: string[] = [];
    while (i < lines.length) {
      const cur = lines[i].trim();
      if (
        !cur ||
        FENCE_RE.test(cur) ||
        HEADING_RE.test(cur) ||
        HR_RE.test(cur) ||
        IMAGE_BLOCK_RE.test(cur) ||
        QUOTE_RE.test(cur) ||
        UL_RE.test(cur) ||
        OL_RE.test(cur) ||
        isTableStart(lines, i)
      ) {
        break;
      }
      paraLines.push(cur);
      i += 1;
    }
    blocks.push({
      type: "paragraph",
      children: parseInlineMarkdown(paraLines.join(" "), options),
    });
  }

  return blocks;
}
