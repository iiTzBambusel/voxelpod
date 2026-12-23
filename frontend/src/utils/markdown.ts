export type MarkdownInline =
  | { type: "text"; text: string }
  | { type: "strong"; children: MarkdownInline[] }
  | { type: "em"; children: MarkdownInline[] }
  | { type: "code"; text: string }
  | { type: "link"; label: string; href: string };

export type MarkdownBlock =
  | { type: "heading"; level: 1 | 2 | 3 | 4; children: MarkdownInline[] }
  | { type: "paragraph"; children: MarkdownInline[] }
  | { type: "unordered_list"; items: MarkdownInline[][] }
  | { type: "ordered_list"; items: MarkdownInline[][] }
  | { type: "blockquote"; children: MarkdownInline[] }
  | { type: "code_block"; language: string; code: string }
  | { type: "hr" };

const HEADING_RE = /^(#{1,4})\s+(.+?)\s*#*\s*$/;
const HR_RE = /^(?:-{3,}|\*{3,}|_{3,})\s*$/;
const UL_RE = /^[-*+]\s+(.+)$/;
const OL_RE = /^\d+\.\s+(.+)$/;
const QUOTE_RE = /^>\s?(.*)$/;
const FENCE_RE = /^```([A-Za-z0-9_+-]*)\s*$/;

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

export function parseInlineMarkdown(text: string): MarkdownInline[] {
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
          children: parseInlineMarkdown(text.slice(idx + 2, end)),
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
          children: parseInlineMarkdown(text.slice(idx + 1, end)),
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

export function parseSafeMarkdown(source: string): MarkdownBlock[] {
  const lines = source.replace(/\r\n?/g, "\n").split("\n");
  const blocks: MarkdownBlock[] = [];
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
      blocks.push({ type: "heading", level, children: parseInlineMarkdown(headingMatch[2]) });
      i += 1;
      continue;
    }

    // Horizontal rule
    if (HR_RE.test(trimmed)) {
      blocks.push({ type: "hr" });
      i += 1;
      continue;
    }

    // Blockquote
    if (QUOTE_RE.test(trimmed)) {
      const quoteLines: string[] = [];
      while (i < lines.length && QUOTE_RE.test(lines[i].trim())) {
        const m = QUOTE_RE.exec(lines[i].trim());
        quoteLines.push(m?.[1] ?? "");
        i += 1;
      }
      blocks.push({
        type: "blockquote",
        children: parseInlineMarkdown(quoteLines.join(" ")),
      });
      continue;
    }

    // Unordered list
    if (UL_RE.test(trimmed)) {
      const items: MarkdownInline[][] = [];
      while (i < lines.length) {
        const m = UL_RE.exec(lines[i].trim());
        if (!m) break;
        items.push(parseInlineMarkdown(m[1]));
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
        items.push(parseInlineMarkdown(m[1]));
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
        QUOTE_RE.test(cur) ||
        UL_RE.test(cur) ||
        OL_RE.test(cur)
      ) {
        break;
      }
      paraLines.push(cur);
      i += 1;
    }
    blocks.push({ type: "paragraph", children: parseInlineMarkdown(paraLines.join(" ")) });
  }

  return blocks;
}
