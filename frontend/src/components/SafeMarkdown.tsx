import { Fragment, type ReactNode } from "react";
import { type MarkdownInline, parseSafeMarkdown } from "../utils/markdown";

interface SafeMarkdownProps {
  content: string;
}

function renderInlines(nodes: MarkdownInline[], keyPrefix: string): ReactNode[] {
  return nodes.map((node, idx) => {
    const key = `${keyPrefix}-${idx}`;
    switch (node.type) {
      case "text":
        return <Fragment key={key}>{node.text}</Fragment>;
      case "strong":
        return (
          <strong key={key} className="font-semibold text-vp-text">
            {renderInlines(node.children, key)}
          </strong>
        );
      case "em":
        return (
          <em key={key} className="italic">
            {renderInlines(node.children, key)}
          </em>
        );
      case "code":
        return (
          <code
            key={key}
            className="rounded bg-vp-elevated/80 px-1 py-0.5 font-mono text-[11px] text-vp-text"
          >
            {node.text}
          </code>
        );
      case "link":
        return (
          <a
            key={key}
            href={node.href}
            target="_blank"
            rel="noopener noreferrer"
            className="font-medium text-vp-accent underline hover:text-vp-accent-hover"
          >
            {node.label}
          </a>
        );
    }
  });
}

export function SafeMarkdown({ content }: SafeMarkdownProps) {
  const blocks = parseSafeMarkdown(content);

  return (
    <div className="space-y-2.5 text-xs leading-relaxed text-vp-text-secondary">
      {blocks.map((block, idx) => {
        const key = `md-${idx}`;
        switch (block.type) {
          case "heading": {
            const cls =
              block.level <= 2
                ? "pt-1 text-sm font-semibold text-vp-text"
                : "pt-0.5 text-xs font-semibold text-vp-text";
            return block.level <= 2 ? (
              <h3 key={key} className={cls}>
                {renderInlines(block.children, key)}
              </h3>
            ) : (
              <h4 key={key} className={cls}>
                {renderInlines(block.children, key)}
              </h4>
            );
          }
          case "paragraph":
            return <p key={key}>{renderInlines(block.children, key)}</p>;
          case "unordered_list":
            return (
              <ul key={key} className="list-disc space-y-1 pl-4">
                {block.items.map((item, itemIdx) => (
                  <li key={`${key}-li-${itemIdx}`}>
                    {renderInlines(item, `${key}-li-${itemIdx}`)}
                  </li>
                ))}
              </ul>
            );
          case "ordered_list":
            return (
              <ol key={key} className="list-decimal space-y-1 pl-4">
                {block.items.map((item, itemIdx) => (
                  <li key={`${key}-ol-${itemIdx}`}>
                    {renderInlines(item, `${key}-ol-${itemIdx}`)}
                  </li>
                ))}
              </ol>
            );
          case "blockquote":
            return (
              <blockquote
                key={key}
                className="border-l-2 border-vp-accent/60 pl-3 text-vp-muted"
              >
                {renderInlines(block.children, key)}
              </blockquote>
            );
          case "code_block":
            return (
              <pre
                key={key}
                className="vp-terminal-scroll overflow-x-auto rounded-lg border border-vp-border-strong bg-[#0b0f19] p-2.5 font-mono text-[11px] leading-relaxed text-slate-200"
              >
                <code>{block.code}</code>
              </pre>
            );
          case "hr":
            return <hr key={key} className="border-vp-border" />;
        }
      })}
    </div>
  );
}
