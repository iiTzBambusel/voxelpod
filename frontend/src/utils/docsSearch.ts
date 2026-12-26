import { extractPlainText, parseSafeMarkdown } from "./markdown.ts";

export interface DocsSearchSection {
  chapterSlug: string;
  chapterTitle: string;
  sectionId: string;
  sectionTitle: string;
  body: string;
}

export interface DocsSearchResult {
  chapterSlug: string;
  chapterTitle: string;
  sectionId: string;
  sectionTitle: string;
  snippet: string;
  score: number;
  matchedTerms: string[];
}

export interface HighlightSegment {
  text: string;
  match: boolean;
}

export function buildSearchIndex(
  chapters: ReadonlyArray<{ slug: string; title: string; markdown: string }>,
): DocsSearchSection[] {
  const sections: DocsSearchSection[] = [];

  for (const chapter of chapters) {
    const blocks = parseSafeMarkdown(chapter.markdown);
    let currentId = "";
    let currentTitle = chapter.title;
    let bodyParts: string[] = [];

    const flush = () => {
      const body = bodyParts.join(" ").replace(/\s+/g, " ").trim();
      if (body || currentId) {
        sections.push({
          chapterSlug: chapter.slug,
          chapterTitle: chapter.title,
          sectionId: currentId,
          sectionTitle: currentTitle,
          body,
        });
      }
      bodyParts = [];
    };

    for (const block of blocks) {
      if (block.type === "heading" && block.level <= 3) {
        flush();
        currentId = block.level === 1 ? "" : block.id;
        currentTitle = extractPlainText(block.children).trim() || chapter.title;
        continue;
      }

      switch (block.type) {
        case "heading":
          bodyParts.push(extractPlainText(block.children));
          break;
        case "paragraph":
        case "blockquote":
          bodyParts.push(extractPlainText(block.children));
          break;
        case "unordered_list":
        case "ordered_list":
          for (const item of block.items) {
            bodyParts.push(extractPlainText(item));
          }
          break;
        case "callout":
          for (const para of block.paragraphs) {
            bodyParts.push(extractPlainText(para));
          }
          break;
        case "table":
          for (const h of block.headers) {
            bodyParts.push(extractPlainText(h));
          }
          for (const row of block.rows) {
            for (const cell of row) {
              bodyParts.push(extractPlainText(cell));
            }
          }
          break;
        case "code_block":
          bodyParts.push(block.code);
          break;
        case "image":
          if (block.alt) {
            bodyParts.push(block.alt);
          }
          break;
        case "hr":
          break;
      }
    }
    flush();
  }

  return sections;
}

function buildSnippet(body: string, terms: ReadonlyArray<string>): string {
  if (!body) {
    return "";
  }
  const lowerBody = body.toLowerCase();
  let firstIdx = -1;
  for (const term of terms) {
    const idx = lowerBody.indexOf(term);
    if (idx !== -1 && (firstIdx === -1 || idx < firstIdx)) {
      firstIdx = idx;
    }
  }
  if (firstIdx === -1) {
    return body.length > 140 ? `${body.slice(0, 140).trimEnd()}...` : body;
  }
  const start = Math.max(0, firstIdx - 45);
  const end = Math.min(body.length, start + 145);
  const prefix = start > 0 ? "..." : "";
  const suffix = end < body.length ? "..." : "";
  return `${prefix}${body.slice(start, end).trim()}${suffix}`;
}

export function searchDocs(
  index: ReadonlyArray<DocsSearchSection>,
  rawQuery: string,
  limit = 12,
): DocsSearchResult[] {
  const terms = rawQuery
    .trim()
    .toLowerCase()
    .split(/\s+/)
    .filter((t) => t.length >= 2 || (t.length === 1 && /^[a-z0-9]$/i.test(t)));

  if (terms.length === 0) {
    return [];
  }

  const results: DocsSearchResult[] = [];
  for (const section of index) {
    const chapterLower = section.chapterTitle.toLowerCase();
    const titleLower = section.sectionTitle.toLowerCase();
    const bodyLower = section.body.toLowerCase();

    let allMatch = true;
    let score = 0;

    for (const term of terms) {
      const inChapter = chapterLower.includes(term);
      const inTitle = titleLower.includes(term);
      const inBody = bodyLower.includes(term);
      if (!inChapter && !inTitle && !inBody) {
        allMatch = false;
        break;
      }
      if (inChapter) score += 8;
      if (inTitle) score += 10;
      if (inBody) score += 2;
    }

    if (!allMatch) {
      continue;
    }

    results.push({
      chapterSlug: section.chapterSlug,
      chapterTitle: section.chapterTitle,
      sectionId: section.sectionId,
      sectionTitle: section.sectionTitle,
      snippet: buildSnippet(section.body, terms),
      score,
      matchedTerms: terms,
    });
  }

  results.sort((a, b) => b.score - a.score);
  return results.slice(0, limit);
}

export function splitHighlightSegments(
  text: string,
  terms: ReadonlyArray<string>,
): HighlightSegment[] {
  if (!text || terms.length === 0) {
    return [{ text, match: false }];
  }
  const cleanTerms = Array.from(
    new Set(terms.map((t) => t.trim().toLowerCase()).filter(Boolean)),
  ).sort((a, b) => b.length - a.length);

  if (cleanTerms.length === 0) {
    return [{ text, match: false }];
  }

  const lower = text.toLowerCase();
  const segments: HighlightSegment[] = [];
  let cursor = 0;
  let idx = 0;

  while (idx < text.length) {
    let matchedLen = 0;
    for (const term of cleanTerms) {
      if (lower.startsWith(term, idx)) {
        matchedLen = term.length;
        break;
      }
    }
    if (matchedLen > 0) {
      if (idx > cursor) {
        segments.push({ text: text.slice(cursor, idx), match: false });
      }
      segments.push({ text: text.slice(idx, idx + matchedLen), match: true });
      idx += matchedLen;
      cursor = idx;
    } else {
      idx += 1;
    }
  }

  if (cursor < text.length) {
    segments.push({ text: text.slice(cursor), match: false });
  }
  return segments;
}
