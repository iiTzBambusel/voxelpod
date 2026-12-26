import { buildSearchIndex } from "../utils/docsSearch";
import { extractPlainText, parseSafeMarkdown } from "../utils/markdown";
import {
  DEFAULT_DOC_SLUG,
  USER_GUIDE_CHAPTERS_META,
  type UserGuideChapterMeta,
  extractSafeImageFilename,
} from "../utils/userGuideMeta";

export interface UserGuideHeading {
  id: string;
  text: string;
  level: 2 | 3;
}

export interface UserGuideChapter extends UserGuideChapterMeta {
  markdown: string;
  headings: UserGuideHeading[];
}

const rawMarkdownModules = import.meta.glob("../../../docs/user-guide/*.md", {
  query: "?raw",
  import: "default",
  eager: true,
}) as Record<string, string>;

const rawImageModules = import.meta.glob("../../../docs/user-guide/images/*.webp", {
  import: "default",
  eager: true,
}) as Record<string, string>;

const MARKDOWN_BY_FILENAME = new Map<string, string>();
for (const [modulePath, content] of Object.entries(rawMarkdownModules)) {
  const filename = modulePath.split("/").pop();
  if (filename && filename !== "README.md") {
    MARKDOWN_BY_FILENAME.set(filename, content);
  }
}

const IMAGE_ASSET_BY_FILENAME = new Map<string, string>();
for (const [modulePath, assetUrl] of Object.entries(rawImageModules)) {
  const filename = modulePath.split("/").pop();
  if (filename) {
    IMAGE_ASSET_BY_FILENAME.set(filename, assetUrl);
  }
}

function extractHeadings(markdown: string): UserGuideHeading[] {
  const blocks = parseSafeMarkdown(markdown);
  const headings: UserGuideHeading[] = [];
  for (const block of blocks) {
    if (block.type === "heading" && (block.level === 2 || block.level === 3)) {
      const text = extractPlainText(block.children).trim();
      if (text) {
        headings.push({
          id: block.id,
          text,
          level: block.level,
        });
      }
    }
  }
  return headings;
}

export const USER_GUIDE_CHAPTERS: ReadonlyArray<UserGuideChapter> =
  USER_GUIDE_CHAPTERS_META.map((meta) => {
    const markdown = MARKDOWN_BY_FILENAME.get(meta.fileName) ?? `# ${meta.title}\n`;
    return {
      ...meta,
      markdown,
      headings: extractHeadings(markdown),
    };
  });

export function getUserGuideChapter(slug?: string): UserGuideChapter {
  const target = slug?.trim().toLowerCase() || DEFAULT_DOC_SLUG;
  return (
    USER_GUIDE_CHAPTERS.find((chapter) => chapter.slug === target) ??
    USER_GUIDE_CHAPTERS[0]
  );
}

export function resolveUserGuideImage(rawSrc: string): string | null {
  const filename = extractSafeImageFilename(rawSrc);
  if (!filename) {
    return null;
  }
  return IMAGE_ASSET_BY_FILENAME.get(filename) ?? null;
}

export const USER_GUIDE_SEARCH_INDEX = buildSearchIndex(USER_GUIDE_CHAPTERS);
