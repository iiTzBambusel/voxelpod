import { Fragment, useEffect, useMemo, useRef, useState } from "react";
import { SafeMarkdown } from "../components/SafeMarkdown";
import {
  USER_GUIDE_CHAPTERS,
  USER_GUIDE_SEARCH_INDEX,
  getUserGuideChapter,
  resolveUserGuideImage,
} from "../data/userGuide";
import { useI18n } from "../i18n/I18nContext";
import { renderRichText } from "../i18n/richText";
import { searchDocs, splitHighlightSegments } from "../utils/docsSearch";
import { parseInternalDocHref } from "../utils/userGuideMeta";

interface DocsPageProps {
  slug?: string;
  hash?: string;
  onNavigate: (path: string) => void;
  backLabel?: string;
  onBack?: () => void;
}

export function DocsPage({
  slug,
  hash,
  onNavigate,
  backLabel,
  onBack,
}: DocsPageProps) {
  const { locale, t, formatNumber } = useI18n();
  const resolvedBackLabel = backLabel ?? t("docs.back_default");
  const chapter = useMemo(() => getUserGuideChapter(slug), [slug]);
  const chapterIndex = useMemo(
    () => USER_GUIDE_CHAPTERS.findIndex((item) => item.slug === chapter.slug),
    [chapter.slug],
  );
  const previousChapter = chapterIndex > 0 ? USER_GUIDE_CHAPTERS[chapterIndex - 1] : null;
  const nextChapter =
    chapterIndex >= 0 && chapterIndex < USER_GUIDE_CHAPTERS.length - 1
      ? USER_GUIDE_CHAPTERS[chapterIndex + 1]
      : null;

  const h2Headings = useMemo(
    () => chapter.headings.filter((h) => h.level === 2),
    [chapter.headings],
  );

  const [query, setQuery] = useState("");
  const [activeSectionId, setActiveSectionId] = useState<string>("");
  const scrollLockUntilRef = useRef(0);

  const trimmedQuery = query.trim();
  const searchResults = useMemo(
    () => (trimmedQuery ? searchDocs(USER_GUIDE_SEARCH_INDEX, trimmedQuery, 14) : []),
    [trimmedQuery],
  );

  // Scroll to target #anchor or top of chapter when route changes
  useEffect(() => {
    if (hash) {
      const rafId = requestAnimationFrame(() => {
        const el = document.getElementById(hash);
        if (el) {
          scrollLockUntilRef.current = Date.now() + 700;
          el.scrollIntoView({ behavior: "smooth", block: "start" });
          setActiveSectionId(hash);
        }
      });
      return () => cancelAnimationFrame(rafId);
    }
    setActiveSectionId(h2Headings[0]?.id ?? "");
    window.scrollTo({ top: 0, behavior: "auto" });
  }, [chapter.slug, hash, h2Headings]);

  // Scroll-Spy for h2 sections inside the active chapter (mirrors SettingsPage)
  useEffect(() => {
    if (h2Headings.length === 0) {
      setActiveSectionId("");
      return;
    }

    const elements = h2Headings
      .map((h) => document.getElementById(h.id))
      .filter((el): el is HTMLElement => el !== null);

    if (elements.length === 0) {
      return;
    }

    const visibleSet = new Set<string>();

    const updateFromScroll = () => {
      if (Date.now() < scrollLockUntilRef.current) {
        return;
      }
      if (window.scrollY <= 40) {
        setActiveSectionId(h2Headings[0].id);
        return;
      }
      const docHeight = document.documentElement.scrollHeight;
      if (window.scrollY + window.innerHeight >= docHeight - 24) {
        setActiveSectionId(h2Headings[h2Headings.length - 1].id);
        return;
      }
      if (visibleSet.size === 0) {
        return;
      }
      for (const h of h2Headings) {
        if (visibleSet.has(h.id)) {
          setActiveSectionId(h.id);
          return;
        }
      }
    };

    const observer = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          const secId = entry.target.getAttribute("data-doc-section");
          if (!secId) continue;
          if (entry.isIntersecting) {
            visibleSet.add(secId);
          } else {
            visibleSet.delete(secId);
          }
        }
        updateFromScroll();
      },
      {
        rootMargin: "-15% 0px -55% 0px",
        threshold: [0, 0.25, 0.5, 1],
      },
    );

    for (const el of elements) {
      observer.observe(el);
    }
    window.addEventListener("scroll", updateFromScroll, { passive: true });
    return () => {
      observer.disconnect();
      window.removeEventListener("scroll", updateFromScroll);
    };
  }, [chapter.slug, h2Headings]);

  function openTarget(targetSlug: string, targetHash?: string) {
    setQuery("");
    const nextPath = targetHash ? `/docs/${targetSlug}#${targetHash}` : `/docs/${targetSlug}`;
    onNavigate(nextPath);
  }

  function scrollToSection(sectionId: string) {
    scrollLockUntilRef.current = Date.now() + 700;
    setActiveSectionId(sectionId);
    const el = document.getElementById(sectionId);
    if (el) {
      el.scrollIntoView({ behavior: "smooth", block: "start" });
      window.history.replaceState({}, "", `/docs/${chapter.slug}#${sectionId}`);
    }
  }

  return (
    <div className="space-y-6">
      {/* Header + prominent full-text search */}
      <div className="space-y-4">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div>
            <h1 className="text-xl font-semibold text-vp-text sm:text-2xl">{t("docs.title")}</h1>
            <p className="mt-0.5 text-sm text-vp-muted">{t("docs.subtitle")}</p>
          </div>
          {onBack && (
            <button
              type="button"
              onClick={onBack}
              className="rounded-lg border border-vp-border-strong bg-vp-surface-muted px-3 py-1.5 text-sm font-medium text-vp-text-secondary transition hover:bg-vp-elevated hover:text-vp-text"
            >
              &larr; {resolvedBackLabel}
            </button>
          )}
        </div>

        <div role="search" className="relative">
          <label htmlFor="docs-search-input" className="sr-only">
            {t("docs.search_label")}
          </label>
          <span
            aria-hidden="true"
            className="pointer-events-none absolute inset-y-0 left-3 flex items-center text-vp-muted"
          >
            <svg viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.75" className="h-4 w-4">
              <path
                strokeLinecap="round"
                strokeLinejoin="round"
                d="m15.5 15.5-3.5-3.5m1.5-3.25a4.75 4.75 0 1 1-9.5 0 4.75 4.75 0 0 1 9.5 0Z"
              />
            </svg>
          </span>
          <input
            id="docs-search-input"
            type="search"
            autoComplete="off"
            autoCorrect="off"
            autoCapitalize="none"
            spellCheck={false}
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Escape" && query) {
                event.preventDefault();
                setQuery("");
              }
            }}
            placeholder={t("docs.search_placeholder")}
            className="w-full rounded-xl border border-vp-border-strong bg-vp-surface py-2.5 pl-9 pr-20 text-sm text-vp-text placeholder:text-vp-subtle focus:border-vp-accent focus:outline-none focus:ring-2 focus:ring-vp-accent/25"
          />
          {query && (
            <button
              type="button"
              onClick={() => setQuery("")}
              className="absolute inset-y-1.5 right-2 rounded-lg px-2.5 text-xs font-medium text-vp-muted hover:bg-vp-elevated hover:text-vp-text"
            >
              {t("docs.clear")}
            </button>
          )}
        </div>
      </div>

      {/* Live local search results */}
      {trimmedQuery && (
        <section
          aria-label={t("docs.search_results_aria")}
          className="rounded-xl border border-vp-border-strong bg-vp-surface p-4 shadow-sm sm:p-5"
        >
          <div className="mb-3 flex items-center justify-between gap-2">
            <h2 className="text-sm font-semibold text-vp-text">
              {searchResults.length > 0
                ? t(
                    searchResults.length === 1
                      ? "docs.search_matches_one"
                      : "docs.search_matches_other",
                    { count: formatNumber(searchResults.length) },
                  )
                : t("docs.search_no_matches")}
            </h2>
            <button
              type="button"
              onClick={() => setQuery("")}
              className="text-xs font-medium text-vp-accent hover:text-vp-accent-hover"
            >
              {t("docs.clear_search")}
            </button>
          </div>

          {searchResults.length === 0 ? (
            <p className="text-sm text-vp-muted">
              {renderRichText(t("docs.search_hint"), {
                k1: (children) => <code className="font-mono text-xs">{children}</code>,
                k2: (children) => <code className="font-mono text-xs">{children}</code>,
                k3: (children) => <code className="font-mono text-xs">{children}</code>,
                k4: (children) => <code className="font-mono text-xs">{children}</code>,
              })}
            </p>
          ) : (
            <ul className="divide-y divide-vp-border">
              {searchResults.map((result, idx) => (
                <li key={`${result.chapterSlug}-${result.sectionId || "top"}-${idx}`}>
                  <button
                    type="button"
                    onClick={() => openTarget(result.chapterSlug, result.sectionId || undefined)}
                    className="block w-full rounded-lg px-2.5 py-2.5 text-left transition hover:bg-vp-surface-muted"
                  >
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="rounded bg-vp-accent-soft px-2 py-0.5 text-[11px] font-medium text-vp-accent">
                        {result.chapterTitle}
                      </span>
                      <span className="text-sm font-semibold text-vp-text">
                        {result.sectionTitle}
                      </span>
                    </div>
                    {result.snippet && (
                      <p className="mt-1 text-xs leading-relaxed text-vp-muted">
                        {splitHighlightSegments(result.snippet, result.matchedTerms).map(
                          (seg, segIdx) =>
                            seg.match ? (
                              <mark
                                key={segIdx}
                                className="rounded bg-vp-accent-soft px-0.5 font-medium text-vp-text"
                              >
                                {seg.text}
                              </mark>
                            ) : (
                              <Fragment key={segIdx}>{seg.text}</Fragment>
                            ),
                        )}
                      </p>
                    )}
                  </button>
                </li>
              ))}
            </ul>
          )}
        </section>
      )}

      {/* Mobile sticky horizontal chapter bar */}
      <nav
        aria-label={t("docs.chapters_aria")}
        className="sticky top-0 z-10 -mx-4 border-b border-vp-border bg-vp-bg/95 px-4 py-2.5 backdrop-blur-sm sm:-mx-6 sm:px-6 lg:hidden"
      >
        <div className="flex gap-1.5 overflow-x-auto">
          {USER_GUIDE_CHAPTERS.map((item) => {
            const active = item.slug === chapter.slug;
            return (
              <button
                key={item.slug}
                type="button"
                aria-current={active ? "page" : undefined}
                onClick={() => openTarget(item.slug)}
                className={`shrink-0 rounded-lg px-3 py-1.5 text-xs font-medium transition ${
                  active
                    ? "bg-vp-accent text-white"
                    : "border border-vp-border bg-vp-surface text-vp-text-secondary hover:bg-vp-elevated"
                }`}
              >
                {item.shortTitle}
              </button>
            );
          })}
        </div>
      </nav>

      {/* Desktop 2-column layout with sticky scroll-spy sidebar (mirrors SettingsPage) */}
      <div className="lg:grid lg:grid-cols-[240px_minmax(0,1fr)] lg:items-start lg:gap-8">
        <nav
          aria-label={t("docs.chapters_aria")}
          className="hidden lg:sticky lg:top-6 lg:block lg:max-h-[calc(100vh-3rem)] lg:overflow-y-auto"
        >
          <ul className="space-y-1">
            {USER_GUIDE_CHAPTERS.map((item) => {
              const active = item.slug === chapter.slug;
              return (
                <li key={item.slug}>
                  <button
                    type="button"
                    aria-current={active ? "page" : undefined}
                    onClick={() => openTarget(item.slug)}
                    className={`w-full rounded-lg border-l-2 px-3 py-2 text-left text-sm font-medium transition ${
                      active
                        ? "border-vp-accent bg-vp-accent-soft text-vp-accent"
                        : "border-transparent text-vp-muted hover:bg-vp-elevated hover:text-vp-text"
                    }`}
                  >
                    {item.shortTitle}
                  </button>

                  {active && h2Headings.length > 0 && (
                    <ul className="mt-1 space-y-0.5 border-l border-vp-border pl-3 ml-3">
                      {h2Headings.map((sec) => {
                        const secActive = activeSectionId === sec.id;
                        return (
                          <li key={sec.id}>
                            <button
                              type="button"
                              aria-current={secActive ? "true" : undefined}
                              onClick={() => scrollToSection(sec.id)}
                              className={`w-full rounded-md px-2 py-1 text-left text-xs transition ${
                                secActive
                                  ? "font-medium text-vp-accent"
                                  : "text-vp-muted hover:text-vp-text"
                              }`}
                            >
                              {sec.text}
                            </button>
                          </li>
                        );
                      })}
                    </ul>
                  )}
                </li>
              );
            })}
          </ul>
        </nav>

        <div className="min-w-0 space-y-6">
          {locale === "de" && (
            <p className="rounded-xl border border-vp-border bg-vp-surface-muted px-4 py-2.5 text-xs text-vp-muted">
              {t("docs.english_articles_notice")}
            </p>
          )}
          <article className="rounded-xl border border-vp-border bg-vp-surface p-5 shadow-sm sm:p-8">
            <SafeMarkdown
              content={chapter.markdown}
              variant="docs"
              resolveImage={resolveUserGuideImage}
              resolveInternalLink={(rawHref) => parseInternalDocHref(rawHref, chapter.slug)}
              onNavigateInternal={(target) => openTarget(target.slug, target.hash)}
            />
          </article>

          <nav
            aria-label={t("docs.pagination_aria")}
            className="flex flex-wrap items-center justify-between gap-3"
          >
            {previousChapter ? (
              <button
                type="button"
                onClick={() => openTarget(previousChapter.slug)}
                className="rounded-lg border border-vp-border-strong bg-vp-surface px-3.5 py-2 text-left text-xs font-medium text-vp-text-secondary transition hover:bg-vp-elevated hover:text-vp-text"
              >
                &larr; {previousChapter.shortTitle}
              </button>
            ) : (
              <span />
            )}

            {nextChapter && (
              <button
                type="button"
                onClick={() => openTarget(nextChapter.slug)}
                className="rounded-lg border border-vp-border-strong bg-vp-surface px-3.5 py-2 text-right text-xs font-medium text-vp-text-secondary transition hover:bg-vp-elevated hover:text-vp-text"
              >
                {nextChapter.shortTitle} &rarr;
              </button>
            )}
          </nav>
        </div>
      </div>
    </div>
  );
}
