import { Fragment, type MouseEvent, type ReactNode, useEffect, useRef, useState } from "react";
import { useI18n } from "../i18n/I18nContext";
import {
  type CalloutVariant,
  type MarkdownInline,
  type TableAlignment,
  parseSafeMarkdown,
} from "../utils/markdown";

interface SafeMarkdownProps {
  content: string;
  variant?: "compact" | "docs";
  resolveImage?: (rawSrc: string) => string | null;
  resolveInternalLink?: (rawHref: string) => { slug: string; hash?: string } | null;
  onNavigateInternal?: (target: { slug: string; hash?: string }) => void;
}

const CALLOUT_STYLES: Record<
  CalloutVariant,
  { label: string; container: string; title: string }
> = {
  note: {
    label: "Note",
    container: "border-sky-500/35 bg-sky-500/10 text-vp-text-secondary",
    title: "text-sky-700 dark:text-sky-300",
  },
  tip: {
    label: "Tip",
    container: "border-emerald-500/35 bg-emerald-500/10 text-vp-text-secondary",
    title: "text-emerald-700 dark:text-emerald-300",
  },
  important: {
    label: "Important",
    container: "border-vp-accent/40 bg-vp-accent-soft text-vp-text-secondary",
    title: "text-vp-accent",
  },
  warning: {
    label: "Warning",
    container: "border-amber-500/40 bg-amber-500/10 text-vp-text-secondary",
    title: "text-amber-700 dark:text-amber-300",
  },
  caution: {
    label: "Caution",
    container: "border-rose-500/40 bg-rose-500/10 text-vp-text-secondary",
    title: "text-rose-700 dark:text-rose-300",
  },
};

function getAlignmentClass(alignment: TableAlignment): string {
  switch (alignment) {
    case "center":
      return "text-center";
    case "right":
      return "text-right";
    default:
      return "text-left";
  }
}

function renderInlines(
  nodes: MarkdownInline[],
  keyPrefix: string,
  onNavigateInternal?: (target: { slug: string; hash?: string }) => void,
): ReactNode[] {
  return nodes.map((node, idx) => {
    const key = `${keyPrefix}-${idx}`;
    switch (node.type) {
      case "text":
        return <Fragment key={key}>{node.text}</Fragment>;
      case "strong":
        return (
          <strong key={key} className="font-semibold text-vp-text">
            {renderInlines(node.children, key, onNavigateInternal)}
          </strong>
        );
      case "em":
        return (
          <em key={key} className="italic">
            {renderInlines(node.children, key, onNavigateInternal)}
          </em>
        );
      case "code":
        return (
          <code
            key={key}
            className="rounded bg-vp-elevated/80 px-1.5 py-0.5 font-mono text-[0.875em] text-vp-text"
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
      case "internal_link": {
        const href = node.hash ? `/docs/${node.slug}#${node.hash}` : `/docs/${node.slug}`;
        return (
          <a
            key={key}
            href={href}
            onClick={(event: MouseEvent<HTMLAnchorElement>) => {
              if (
                onNavigateInternal &&
                !event.metaKey &&
                !event.ctrlKey &&
                !event.shiftKey &&
                !event.altKey &&
                event.button === 0
              ) {
                event.preventDefault();
                onNavigateInternal({ slug: node.slug, hash: node.hash });
              }
            }}
            className="font-medium text-vp-accent underline hover:text-vp-accent-hover"
          >
            {node.label}
          </a>
        );
      }
    }
  });
}

export function SafeMarkdown({
  content,
  variant = "compact",
  resolveImage,
  resolveInternalLink,
  onNavigateInternal,
}: SafeMarkdownProps) {
  const { t } = useI18n();
  const blocks = parseSafeMarkdown(content, {
    resolveImage,
    resolveInternalLink,
  });

  const [lightboxImage, setLightboxImage] = useState<{ src: string; alt: string } | null>(null);
  const dialogRef = useRef<HTMLDialogElement>(null);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;
    if (lightboxImage) {
      if (!dialog.open) {
        dialog.showModal();
      }
    } else if (dialog.open) {
      dialog.close();
    }
  }, [lightboxImage]);

  const isDocs = variant === "docs";
  const containerClass = isDocs
    ? "space-y-4 text-sm leading-relaxed text-vp-text-secondary"
    : "space-y-2.5 text-xs leading-relaxed text-vp-text-secondary";

  return (
    <>
      <div className={containerClass}>
        {blocks.map((block, idx) => {
          const key = `md-${idx}`;
          switch (block.type) {
            case "heading": {
              if (!isDocs) {
                const cls =
                  block.level <= 2
                    ? "pt-1 text-sm font-semibold text-vp-text"
                    : "pt-0.5 text-xs font-semibold text-vp-text";
                return block.level <= 2 ? (
                  <h3 key={key} id={block.id} className={cls}>
                    {renderInlines(block.children, key, onNavigateInternal)}
                  </h3>
                ) : (
                  <h4 key={key} id={block.id} className={cls}>
                    {renderInlines(block.children, key, onNavigateInternal)}
                  </h4>
                );
              }
              switch (block.level) {
                case 1:
                  return (
                    <h1
                      key={key}
                      id={block.id}
                      className="text-xl font-semibold tracking-tight text-vp-text sm:text-2xl"
                    >
                      {renderInlines(block.children, key, onNavigateInternal)}
                    </h1>
                  );
                case 2:
                  return (
                    <h2
                      key={key}
                      id={block.id}
                      data-doc-section={block.id}
                      className="scroll-mt-24 border-b border-vp-border pb-1.5 pt-4 text-lg font-semibold text-vp-text"
                    >
                      {renderInlines(block.children, key, onNavigateInternal)}
                    </h2>
                  );
                case 3:
                  return (
                    <h3
                      key={key}
                      id={block.id}
                      className="scroll-mt-24 pt-2 text-base font-semibold text-vp-text"
                    >
                      {renderInlines(block.children, key, onNavigateInternal)}
                    </h3>
                  );
                case 4:
                  return (
                    <h4
                      key={key}
                      id={block.id}
                      className="scroll-mt-24 pt-1 text-sm font-semibold text-vp-text"
                    >
                      {renderInlines(block.children, key, onNavigateInternal)}
                    </h4>
                  );
              }
              break;
            }
            case "paragraph":
              return <p key={key}>{renderInlines(block.children, key, onNavigateInternal)}</p>;
            case "unordered_list":
              return (
                <ul key={key} className="list-disc space-y-1.5 pl-5">
                  {block.items.map((item, itemIdx) => (
                    <li key={`${key}-li-${itemIdx}`}>
                      {renderInlines(item, `${key}-li-${itemIdx}`, onNavigateInternal)}
                    </li>
                  ))}
                </ul>
              );
            case "ordered_list":
              return (
                <ol key={key} className="list-decimal space-y-1.5 pl-5">
                  {block.items.map((item, itemIdx) => (
                    <li key={`${key}-ol-${itemIdx}`}>
                      {renderInlines(item, `${key}-ol-${itemIdx}`, onNavigateInternal)}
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
                  {renderInlines(block.children, key, onNavigateInternal)}
                </blockquote>
              );
            case "callout": {
              const style = CALLOUT_STYLES[block.variant];
              return (
                <aside
                  key={key}
                  className={`rounded-lg border px-4 py-3 text-sm ${style.container}`}
                >
                  <p className={`mb-1 text-xs font-semibold uppercase tracking-wide ${style.title}`}>
                    {style.label}
                  </p>
                  <div className="space-y-1.5">
                    {block.paragraphs.map((para, pIdx) => (
                      <p key={`${key}-p-${pIdx}`}>
                        {renderInlines(para, `${key}-p-${pIdx}`, onNavigateInternal)}
                      </p>
                    ))}
                  </div>
                </aside>
              );
            }
            case "table":
              return (
                <div
                  key={key}
                  className="overflow-x-auto rounded-lg border border-vp-border bg-vp-surface"
                >
                  <table className="w-full border-collapse text-left text-xs sm:text-sm">
                    <thead className="border-b border-vp-border bg-vp-surface-muted text-vp-text">
                      <tr>
                        {block.headers.map((headerCell, colIdx) => (
                          <th
                            key={`${key}-th-${colIdx}`}
                            className={`px-3 py-2 font-semibold ${getAlignmentClass(block.alignments[colIdx] ?? null)}`}
                          >
                            {renderInlines(
                              headerCell,
                              `${key}-th-${colIdx}`,
                              onNavigateInternal,
                            )}
                          </th>
                        ))}
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-vp-border">
                      {block.rows.map((row, rowIdx) => (
                        <tr key={`${key}-tr-${rowIdx}`} className="hover:bg-vp-surface-muted/50">
                          {row.map((cell, colIdx) => (
                            <td
                              key={`${key}-td-${rowIdx}-${colIdx}`}
                              className={`px-3 py-2 align-top ${getAlignmentClass(block.alignments[colIdx] ?? null)}`}
                            >
                              {renderInlines(
                                cell,
                                `${key}-td-${rowIdx}-${colIdx}`,
                                onNavigateInternal,
                              )}
                            </td>
                          ))}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              );
            case "image":
              return (
                <figure
                  key={key}
                  className="overflow-hidden rounded-xl border border-vp-border-strong bg-vp-surface-muted/40 p-2.5"
                >
                  <button
                    type="button"
                    onClick={() => setLightboxImage({ src: block.src, alt: block.alt })}
                    className="group block w-full overflow-hidden rounded-lg text-left focus:outline-none focus-visible:ring-2 focus-visible:ring-vp-accent"
                    title={t("docs.enlarge_screenshot")}
                  >
                    <img
                      src={block.src}
                      alt={block.alt}
                      loading="lazy"
                      className="h-auto w-full rounded-lg border border-vp-border bg-[#0b0f19] object-contain transition group-hover:opacity-95"
                    />
                  </button>
                  {block.alt && (
                    <figcaption className="mt-2 flex items-center justify-between gap-2 px-1 text-xs text-vp-muted">
                      <span>{block.alt}</span>
                      <span className="shrink-0 text-[11px] text-vp-subtle">
                        {t("docs.click_to_zoom")}
                      </span>
                    </figcaption>
                  )}
                </figure>
              );
            case "code_block":
              return (
                <pre
                  key={key}
                  className="vp-terminal-scroll overflow-x-auto rounded-lg border border-vp-border-strong bg-[#0b0f19] p-3 font-mono text-xs leading-relaxed text-slate-200"
                >
                  <code>{block.code}</code>
                </pre>
              );
            case "hr":
              return <hr key={key} className="border-vp-border" />;
          }
        })}
      </div>

      <dialog
        ref={dialogRef}
        aria-label={lightboxImage?.alt || t("docs.screenshot_preview")}
        onClose={() => setLightboxImage(null)}
        onClick={(event) => {
          if (event.target === dialogRef.current) {
            setLightboxImage(null);
          }
        }}
        className="m-auto w-full max-w-[95vw] max-h-[90vh] rounded-xl border border-vp-border-strong bg-vp-surface p-0 text-vp-text shadow-2xl open:flex open:flex-col sm:w-[90vw] sm:max-w-5xl"
      >
        {lightboxImage && (
          <>
            <div className="flex items-center justify-between gap-3 border-b border-vp-border px-4 py-3">
              <p className="truncate text-sm font-medium text-vp-text">
                {lightboxImage.alt || t("docs.screenshot")}
              </p>
              <button
                type="button"
                onClick={() => setLightboxImage(null)}
                className="rounded-lg border border-vp-border-strong px-2.5 py-1 text-xs font-medium text-vp-text-secondary hover:bg-vp-elevated"
              >
                {t("docs.close")}
              </button>
            </div>
            <div className="overflow-auto bg-[#0b0f19] p-3">
              <img
                src={lightboxImage.src}
                alt={lightboxImage.alt}
                className="mx-auto max-h-[76vh] w-auto rounded-lg object-contain"
              />
            </div>
          </>
        )}
      </dialog>
    </>
  );
}
