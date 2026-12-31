import { useEffect, useId, useRef, useState, type KeyboardEvent } from "react";
import { fetchServerVersions } from "../api/servers";
import { useI18n } from "../i18n/I18nContext";
import type { ServerType, VersionCatalogResponse } from "../types/server";
import { formatConfiguredVersion } from "../utils/format";
import {
  compareMcVersions,
  detectVersionSeries,
  filterAndSortMcVersions,
} from "../utils/versions";

interface VersionComboboxProps {
  id: string;
  mcType: ServerType;
  value: string;
  onChange: (nextValue: string) => void;
  minVersion?: string | null;
  mode?: "server" | "filter";
  placeholder?: string;
  ariaLabel?: string;
  className?: string;
}

export function VersionCombobox({
  id,
  mcType,
  value,
  onChange,
  minVersion = null,
  mode = "server",
  placeholder,
  ariaLabel,
  className = "",
}: VersionComboboxProps) {
  const { t } = useI18n();
  const listboxId = useId();
  const containerRef = useRef<HTMLDivElement>(null);

  const [catalog, setCatalog] = useState<VersionCatalogResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const [activeIndex, setActiveIndex] = useState(-1);

  const isFilterMode = mode === "filter";
  const openRef = useRef(open);
  const queryRef = useRef(query);
  const valueRef = useRef(value);
  openRef.current = open;
  queryRef.current = query;
  valueRef.current = value;

  useEffect(() => {
    let active = true;
    setLoading(true);
    fetchServerVersions(mcType)
      .then((res) => {
        if (active) {
          setCatalog(res);
        }
      })
      .catch(() => {
        if (active) {
          setCatalog({ mc_type: mcType, latest: null, versions: [], source: "fallback" });
        }
      })
      .finally(() => {
        if (active) {
          setLoading(false);
        }
      });
    return () => {
      active = false;
    };
  }, [mcType]);

  useEffect(() => {
    function handleOutsideClick(event: MouseEvent) {
      if (containerRef.current && !containerRef.current.contains(event.target as Node)) {
        if (
          isFilterMode &&
          openRef.current &&
          queryRef.current.trim() === "" &&
          valueRef.current !== ""
        ) {
          onChange("");
        }
        setOpen(false);
        setQuery("");
        setActiveIndex(-1);
      }
    }
    document.addEventListener("mousedown", handleOutsideClick);
    return () => document.removeEventListener("mousedown", handleOutsideClick);
  }, [isFilterMode, onChange]);

  const displayValue = open
    ? query
    : isFilterMode
      ? value
      : formatConfiguredVersion(value, t);
  const needle = query.trim();
  const needleLower = needle.toLowerCase();

  const latestLabel = catalog?.latest
    ? t("server.versions.latest_with_ver", { version: catalog.latest })
    : t("common.format.latest");
  const allVersions = (catalog?.versions ?? []).filter((ver) => {
    if (!minVersion) return true;
    const cmp = compareMcVersions(ver, minVersion);
    return cmp !== null && cmp >= 0;
  });
  const sortedMatches = filterAndSortMcVersions(allVersions, needle);
  const filteredVersions = needle ? sortedMatches.slice(0, 80) : sortedMatches.slice(0, 60);

  const allVersionsLabel = t("server.versions.all_versions");
  const seriesMatch = isFilterMode ? detectVersionSeries(allVersions, needle) : null;
  const showLatestOption =
    !isFilterMode &&
    (!needleLower || "latest".includes(needleLower) || latestLabel.toLowerCase().includes(needleLower));
  const showAllVersionsOption =
    isFilterMode &&
    (!needleLower ||
      "all versions".includes(needleLower) ||
      allVersionsLabel.toLowerCase().includes(needleLower));
  const hasExactCatalogMatch =
    Boolean(needle) && allVersions.some((ver) => ver.toLowerCase() === needleLower);
  const showCustomFilterOption =
    isFilterMode && Boolean(needle) && !hasExactCatalogMatch && !seriesMatch;

  const selectableItems: Array<{
    value: string;
    label: string;
    kind: "all" | "latest" | "series" | "ver" | "custom";
  }> = [];
  if (showAllVersionsOption) {
    selectableItems.push({ value: "", label: allVersionsLabel, kind: "all" });
  }
  if (showLatestOption) {
    selectableItems.push({ value: "LATEST", label: latestLabel, kind: "latest" });
  }
  if (seriesMatch) {
    selectableItems.push({
      value: seriesMatch.seriesValue,
      label: t("server.versions.series_option", {
        prefix: seriesMatch.prefix,
        count: seriesMatch.matches.length,
      }),
      kind: "series",
    });
  }
  for (const ver of filteredVersions) {
    selectableItems.push({ value: ver, label: ver, kind: "ver" });
  }
  if (showCustomFilterOption) {
    selectableItems.push({
      value: needle,
      label: t("server.versions.use_custom", { query: needle }),
      kind: "custom",
    });
  }

  function selectOption(next: string) {
    onChange(next);
    setOpen(false);
    setQuery("");
    setActiveIndex(-1);
  }

  function commitBlur() {
    if (isFilterMode) {
      if (openRef.current && queryRef.current.trim() === "" && valueRef.current !== "") {
        onChange("");
      }
      setOpen(false);
      setQuery("");
      setActiveIndex(-1);
    }
  }

  function handleKeyDown(e: KeyboardEvent<HTMLInputElement>) {
    if (e.key === "Escape" && open) {
      e.stopPropagation();
      setOpen(false);
      setQuery("");
      setActiveIndex(-1);
      return;
    }
    if (e.key === "ArrowDown") {
      e.preventDefault();
      if (!open) {
        setOpen(true);
        setActiveIndex(0);
      } else if (selectableItems.length > 0) {
        setActiveIndex((prev) => (prev + 1) % selectableItems.length);
      }
      return;
    }
    if (e.key === "ArrowUp") {
      e.preventDefault();
      if (open && selectableItems.length > 0) {
        setActiveIndex((prev) => (prev <= 0 ? selectableItems.length - 1 : prev - 1));
      }
      return;
    }
    if (e.key === "Enter" && isFilterMode && open) {
      e.preventDefault();
      if (activeIndex >= 0 && activeIndex < selectableItems.length) {
        selectOption(selectableItems[activeIndex].value);
      } else if (seriesMatch) {
        selectOption(seriesMatch.seriesValue);
      } else if (filteredVersions.length === 1) {
        selectOption(filteredVersions[0]);
      } else if (needle) {
        selectOption(needle);
      } else {
        selectOption("");
      }
    }
  }

  return (
    <div ref={containerRef} className={`relative ${isFilterMode ? "" : "mt-1.5"} ${className}`}>
      <div className="flex">
        <input
          id={id}
          type="text"
          role="combobox"
          autoComplete="off"
          autoCorrect="off"
          autoCapitalize="none"
          spellCheck={false}
          aria-label={ariaLabel}
          aria-expanded={open}
          aria-controls={listboxId}
          aria-autocomplete="list"
          required={!isFilterMode}
          maxLength={32}
          value={displayValue}
          placeholder={
            placeholder ??
            (isFilterMode
              ? t("server.versions.placeholder_filter")
              : t("server.versions.placeholder_server"))
          }
          onFocus={() => {
            setQuery(isFilterMode ? value : value.toUpperCase() === "LATEST" ? "" : value);
            setOpen(true);
            setActiveIndex(-1);
          }}
          onBlur={() => {
            // Delay slightly so mousedown on an option runs before blur cleanup.
            window.setTimeout(() => {
              if (
                containerRef.current &&
                !containerRef.current.contains(document.activeElement)
              ) {
                commitBlur();
              }
            }, 0);
          }}
          onChange={(e) => {
            const raw = e.target.value;
            setQuery(raw);
            setOpen(true);
            setActiveIndex(-1);
            if (!isFilterMode && raw.trim()) {
              onChange(raw.trim().toUpperCase() === "LATEST" ? "LATEST" : raw.trim());
            }
          }}
          onKeyDown={handleKeyDown}
          className={`block w-full rounded-lg border border-vp-border-strong bg-vp-input px-3 py-2 text-sm text-vp-text placeholder-vp-subtle focus:border-vp-accent focus:outline-none focus:ring-1 focus:ring-vp-accent ${
            isFilterMode && value ? "pr-14" : "pr-8"
          }`}
        />

        {isFilterMode && value && (
          <button
            type="button"
            tabIndex={-1}
            aria-label={t("server.versions.clear_filter_aria")}
            onMouseDown={(e) => e.preventDefault()}
            onClick={() => selectOption("")}
            className="absolute inset-y-0 right-7 flex items-center px-1.5 text-sm text-vp-muted hover:text-vp-text"
          >
            &times;
          </button>
        )}

        <button
          type="button"
          tabIndex={-1}
          aria-label={t("server.versions.toggle_aria")}
          onMouseDown={(e) => e.preventDefault()}
          onClick={() => {
            if (open) {
              setOpen(false);
              setQuery("");
              setActiveIndex(-1);
            } else {
              setQuery(isFilterMode ? value : "");
              setOpen(true);
              setActiveIndex(-1);
            }
          }}
          className="absolute inset-y-0 right-0 flex items-center px-2.5 text-vp-muted hover:text-vp-text"
        >
          <span aria-hidden="true" className="text-xs">
            ▾
          </span>
        </button>
      </div>

      {open && (
        <ul
          id={listboxId}
          role="listbox"
          className="absolute z-30 mt-1 max-h-56 w-full overflow-y-auto rounded-xl border border-vp-border-strong bg-vp-surface p-1 text-sm shadow-xl"
        >
          {loading && allVersions.length === 0 && (
            <li className="px-3 py-2 text-xs text-vp-muted">{t("server.versions.loading")}</li>
          )}

          {selectableItems.map((item, idx) => {
            const isSelected =
              (item.kind === "all" && value === "") ||
              (item.kind === "latest" && value.toUpperCase() === "LATEST") ||
              ((item.kind === "ver" || item.kind === "series") && value === item.value);
            const isHighlighted = idx === activeIndex;
            return (
              <li
                key={`${item.kind}:${item.value}`}
                role="option"
                aria-selected={isSelected}
              >
                <button
                  type="button"
                  onMouseDown={(e) => e.preventDefault()}
                  onClick={() => selectOption(item.value)}
                  className={`flex w-full items-center justify-between rounded-lg px-3 py-1.5 text-left hover:bg-vp-elevated ${
                    isSelected
                      ? "bg-vp-accent-soft text-vp-accent"
                      : isHighlighted
                        ? "bg-vp-elevated text-vp-text"
                        : "text-vp-text-secondary"
                  }`}
                >
                  <span>{item.label}</span>
                  {item.kind === "latest" && (
                    <span className="text-xs text-vp-muted">{t("server.versions.auto_badge")}</span>
                  )}
                  {item.kind === "all" && (
                    <span className="text-xs text-vp-muted">{t("server.versions.reset_badge")}</span>
                  )}
                  {item.kind === "series" && (
                    <span className="text-xs text-vp-muted">{t("server.versions.series_badge")}</span>
                  )}
                </button>
              </li>
            );
          })}

          {!loading && filteredVersions.length === 0 && !showLatestOption && !showAllVersionsOption && !showCustomFilterOption && (
            <li className="px-3 py-2 text-xs text-vp-muted">
              {t("server.versions.no_match", { query: needle })}
            </li>
          )}
        </ul>
      )}
    </div>
  );
}
