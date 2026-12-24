import { useEffect, useId, useRef, useState } from "react";
import { fetchServerVersions } from "../api/servers";
import type { ServerType, VersionCatalogResponse } from "../types/server";
import { formatConfiguredVersion } from "../utils/format";
import { compareMcVersions } from "../utils/versions";

interface VersionComboboxProps {
  id: string;
  mcType: ServerType;
  value: string;
  onChange: (nextValue: string) => void;
  minVersion?: string | null;
}

export function VersionCombobox({
  id,
  mcType,
  value,
  onChange,
  minVersion = null,
}: VersionComboboxProps) {
  const listboxId = useId();
  const containerRef = useRef<HTMLDivElement>(null);

  const [catalog, setCatalog] = useState<VersionCatalogResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");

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
        setOpen(false);
        setQuery("");
      }
    }
    document.addEventListener("mousedown", handleOutsideClick);
    return () => document.removeEventListener("mousedown", handleOutsideClick);
  }, []);

  const displayValue = open ? query : formatConfiguredVersion(value);
  const needle = query.trim().toLowerCase();

  const latestLabel = catalog?.latest ? `Latest (${catalog.latest})` : "Latest";
  const allVersions = (catalog?.versions ?? []).filter((ver) => {
    if (!minVersion) return true;
    const cmp = compareMcVersions(ver, minVersion);
    return cmp !== null && cmp >= 0;
  });
  const filteredVersions = needle
    ? allVersions.filter((ver) => ver.toLowerCase().includes(needle))
    : allVersions.slice(0, 60);

  const showLatestOption = !needle || "latest".includes(needle) || latestLabel.toLowerCase().includes(needle);

  function selectOption(next: string) {
    onChange(next);
    setOpen(false);
    setQuery("");
  }

  return (
    <div ref={containerRef} className="relative mt-1.5">
      <div className="flex">
        <input
          id={id}
          type="text"
          role="combobox"
          aria-expanded={open}
          aria-controls={listboxId}
          aria-autocomplete="list"
          required
          maxLength={32}
          value={displayValue}
          placeholder="Latest or e.g. 1.21.4"
          onFocus={() => {
            setQuery(value.toUpperCase() === "LATEST" ? "" : value);
            setOpen(true);
          }}
          onChange={(e) => {
            const raw = e.target.value;
            setQuery(raw);
            setOpen(true);
            if (raw.trim()) {
              onChange(raw.trim().toUpperCase() === "LATEST" ? "LATEST" : raw.trim());
            }
          }}
          onKeyDown={(e) => {
            if (e.key === "Escape" && open) {
              e.stopPropagation();
              setOpen(false);
              setQuery("");
            }
          }}
          className="block w-full rounded-lg border border-vp-border-strong bg-vp-input px-3 py-2 pr-8 text-sm text-vp-text placeholder-vp-subtle focus:border-vp-accent focus:outline-none focus:ring-1 focus:ring-vp-accent"
        />
        <button
          type="button"
          tabIndex={-1}
          aria-label="Toggle version list"
          onClick={() => {
            if (open) {
              setOpen(false);
              setQuery("");
            } else {
              setQuery("");
              setOpen(true);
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
          className="absolute z-20 mt-1 max-h-56 w-full overflow-y-auto rounded-xl border border-vp-border-strong bg-vp-surface p-1 text-sm shadow-xl"
        >
          {showLatestOption && (
            <li role="option" aria-selected={value.toUpperCase() === "LATEST"}>
              <button
                type="button"
                onMouseDown={(e) => e.preventDefault()}
                onClick={() => selectOption("LATEST")}
                className={`flex w-full items-center justify-between rounded-lg px-3 py-1.5 text-left hover:bg-vp-elevated ${
                  value.toUpperCase() === "LATEST"
                    ? "bg-vp-accent-soft text-vp-accent"
                    : "text-vp-text"
                }`}
              >
                <span>{latestLabel}</span>
                <span className="text-xs text-vp-muted">Auto</span>
              </button>
            </li>
          )}

          {loading && allVersions.length === 0 && (
            <li className="px-3 py-2 text-xs text-vp-muted">Loading versions...</li>
          )}

          {filteredVersions.map((ver) => (
            <li key={ver} role="option" aria-selected={value === ver}>
              <button
                type="button"
                onMouseDown={(e) => e.preventDefault()}
                onClick={() => selectOption(ver)}
                className={`block w-full rounded-lg px-3 py-1.5 text-left hover:bg-vp-elevated ${
                  value === ver ? "bg-vp-accent-soft text-vp-accent" : "text-vp-text-secondary"
                }`}
              >
                {ver}
              </button>
            </li>
          ))}

          {!loading && filteredVersions.length === 0 && !showLatestOption && (
            <li className="px-3 py-2 text-xs text-vp-muted">
              No matching version in catalog — custom input &ldquo;{query.trim()}&rdquo; will be used.
            </li>
          )}
        </ul>
      )}
    </div>
  );
}
