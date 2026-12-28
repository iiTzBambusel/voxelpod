import { Fragment, type ReactNode } from "react";

export type RichTextTagMap = Record<string, (content: string) => ReactNode>;

const RICH_TAG_RE = /<([a-zA-Z0-9_]+)>(.*?)<\/\1>/g;

/**
 * Safely render simple declarative tag tokens (e.g. ``<bold>text</bold>``) into React nodes
 * without any HTML parsing or ``dangerouslySetInnerHTML``.
 */
export function renderRichText(text: string, tags: RichTextTagMap): ReactNode[] {
  const nodes: ReactNode[] = [];
  let lastIndex = 0;
  let matchIndex = 0;

  for (const match of text.matchAll(RICH_TAG_RE)) {
    const fullMatch = match[0];
    const tagName = match[1];
    const innerText = match[2];
    const start = match.index ?? 0;

    if (start > lastIndex) {
      nodes.push(text.slice(lastIndex, start));
    }

    const renderer = Object.hasOwn(tags, tagName) ? tags[tagName] : undefined;
    if (renderer) {
      nodes.push(<Fragment key={`rt-${matchIndex}`}>{renderer(innerText)}</Fragment>);
    } else {
      nodes.push(fullMatch);
    }

    lastIndex = start + fullMatch.length;
    matchIndex += 1;
  }

  if (lastIndex < text.length) {
    nodes.push(text.slice(lastIndex));
  }
  return nodes;
}
