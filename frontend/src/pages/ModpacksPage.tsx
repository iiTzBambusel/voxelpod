import { useCallback, useEffect, useState } from "react";
import { ApiError } from "../api/client";
import { searchModpacks } from "../api/modpacks";
import { DeployModpackModal } from "../components/DeployModpackModal";
import type {
  ModpackPlatform,
  ModpackSearchResponse,
  ModpackSort,
  ModpackSummary,
} from "../types/modpack";
import type { Server } from "../types/server";
import { formatDownloads } from "../utils/format";

interface ModpacksPageProps {
  onOpenSettings: () => void;
  onDeployedServer: (server: Server) => void;
}

const PLATFORMS: Array<{ key: ModpackPlatform; label: string }> = [
  { key: "modrinth", label: "Modrinth" },
  { key: "curseforge", label: "CurseForge" },
  { key: "ftb", label: "FTB" },
];

export function ModpacksPage({ onOpenSettings, onDeployedServer }: ModpacksPageProps) {
  const [platform, setPlatform] = useState<ModpackPlatform>("modrinth");
  const [queryInput, setQueryInput] = useState("");
  const [debouncedQuery, setDebouncedQuery] = useState("");
  const [mcVersion, setMcVersion] = useState("");
  const [loader, setLoader] = useState("");
  const [sort, setSort] = useState<ModpackSort>("downloads");
  const [page, setPage] = useState(1);

  const [data, setData] = useState<ModpackSearchResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [selectedPack, setSelectedPack] = useState<ModpackSummary | null>(null);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      setDebouncedQuery(queryInput);
      setPage(1);
    }, 300);
    return () => window.clearTimeout(timer);
  }, [queryInput]);

  const loadModpacks = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await searchModpacks({
        platform,
        query: debouncedQuery,
        mc_version: mcVersion,
        loader,
        sort,
        page,
        page_size: 12,
      });
      setData(res);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load modpacks.");
      setData(null);
    } finally {
      setLoading(false);
    }
  }, [platform, debouncedQuery, mcVersion, loader, sort, page]);

  useEffect(() => {
    void loadModpacks();
  }, [loadModpacks]);

  function handlePlatformChange(nextPlatform: ModpackPlatform) {
    setPlatform(nextPlatform);
    setPage(1);
    setError(null);
  }

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-xl font-semibold text-white">Modpack Hub</h1>
          <p className="text-sm text-slate-400">
            Browse and deploy modpacks from Modrinth, CurseForge, and FTB as isolated containers.
          </p>
        </div>

        <div className="inline-flex rounded-xl border border-slate-800 bg-slate-900/70 p-1">
          {PLATFORMS.map((tab) => {
            const active = platform === tab.key;
            return (
              <button
                key={tab.key}
                type="button"
                onClick={() => handlePlatformChange(tab.key)}
                className={`rounded-lg px-3.5 py-1.5 text-sm font-medium transition ${
                  active
                    ? "bg-emerald-600 text-white shadow"
                    : "text-slate-300 hover:text-white"
                }`}
              >
                {tab.label}
              </button>
            );
          })}
        </div>
      </div>

      {/* Filters */}
      <div className="grid gap-3 rounded-2xl border border-slate-800 bg-slate-900/60 p-4 sm:grid-cols-2 lg:grid-cols-5">
        <input
          type="search"
          aria-label="Search modpacks"
          value={queryInput}
          onChange={(e) => setQueryInput(e.target.value)}
          placeholder={`Search ${PLATFORMS.find((p) => p.key === platform)?.label ?? ""} modpacks...`}
          className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white placeholder-slate-500 focus:border-emerald-500 focus:outline-none lg:col-span-2"
        />

        <input
          type="text"
          aria-label="Filter by Minecraft version"
          value={mcVersion}
          onChange={(e) => {
            setMcVersion(e.target.value);
            setPage(1);
          }}
          placeholder="MC version (e.g. 1.21.1)"
          className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white placeholder-slate-500 focus:border-emerald-500 focus:outline-none"
        />

        <select
          aria-label="Filter by mod loader"
          value={loader}
          onChange={(e) => {
            setLoader(e.target.value);
            setPage(1);
          }}
          className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white focus:border-emerald-500 focus:outline-none"
        >
          <option value="">All loaders</option>
          <option value="forge">Forge</option>
          <option value="neoforge">NeoForge</option>
          <option value="fabric">Fabric</option>
          <option value="quilt">Quilt</option>
        </select>

        <select
          aria-label="Sort modpacks"
          value={sort}
          disabled={platform === "ftb"}
          onChange={(e) => {
            setSort(e.target.value as ModpackSort);
            setPage(1);
          }}
          className="rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white focus:border-emerald-500 focus:outline-none disabled:opacity-50"
        >
          <option value="downloads">Most popular</option>
          <option value="updated">Recently updated</option>
          <option value="relevance">Relevance</option>
        </select>
      </div>

      {error && (
        <div
          role="alert"
          className="rounded-xl border border-rose-500/30 bg-rose-500/10 p-3.5 text-sm text-rose-200"
        >
          {error}
        </div>
      )}

      {platform === "curseforge" && data && !data.curseforge_configured ? (
        <div className="rounded-2xl border border-slate-800 bg-slate-900/60 p-8 text-center">
          <h2 className="text-base font-semibold text-white">CurseForge API Key Required</h2>
          <p className="mx-auto mt-2 max-w-md text-sm text-slate-400">
            To search and browse CurseForge modpacks, add your free CurseForge API key in
            Settings. Your key is stored encrypted with AES-256-GCM.
          </p>
          <button
            type="button"
            onClick={onOpenSettings}
            className="mt-4 rounded-lg bg-emerald-600 px-4 py-2 text-sm font-semibold text-white hover:bg-emerald-500"
          >
            Open Settings
          </button>
        </div>
      ) : loading ? (
        <div className="rounded-2xl border border-slate-800 bg-slate-900/60 p-8 text-center text-sm text-slate-400">
          Loading modpacks...
        </div>
      ) : !data || data.items.length === 0 ? (
        <div className="rounded-2xl border border-slate-800 bg-slate-900/60 p-8 text-center text-sm text-slate-400">
          No modpacks found matching your search.
        </div>
      ) : (
        <>
          <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-3">
            {data.items.map((pack) => (
              <ModpackCard
                key={`${pack.platform}:${pack.project_id}`}
                pack={pack}
                onInstall={() => setSelectedPack(pack)}
              />
            ))}
          </div>

          {data.total_pages > 1 && (
            <div className="flex items-center justify-between border-t border-slate-800 pt-4 text-sm text-slate-400">
              <span>
                Page {data.page} of {data.total_pages} ({data.total} total)
              </span>
              <div className="flex gap-2">
                <button
                  type="button"
                  disabled={data.page <= 1}
                  onClick={() => setPage((p) => Math.max(1, p - 1))}
                  className="rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-700 disabled:opacity-40"
                >
                  Previous
                </button>
                <button
                  type="button"
                  disabled={data.page >= data.total_pages}
                  onClick={() => setPage((p) => p + 1)}
                  className="rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-700 disabled:opacity-40"
                >
                  Next
                </button>
              </div>
            </div>
          )}
        </>
      )}

      <DeployModpackModal
        open={selectedPack !== null}
        modpack={selectedPack}
        onClose={() => setSelectedPack(null)}
        onDeployed={onDeployedServer}
      />
    </div>
  );
}

function ModpackCard({ pack, onInstall }: { pack: ModpackSummary; onInstall: () => void }) {
  const [imgFailed, setImgFailed] = useState(false);

  return (
    <article className="flex flex-col justify-between rounded-2xl border border-slate-800 bg-slate-900/60 p-4 transition hover:border-slate-700">
      <div className="space-y-3">
        <div className="flex items-start gap-3">
          {pack.icon_url && !imgFailed ? (
            <img
              src={pack.icon_url}
              alt={`${pack.name} icon`}
              onError={() => setImgFailed(true)}
              className="h-12 w-12 shrink-0 rounded-xl border border-slate-800 bg-slate-950 object-cover"
            />
          ) : (
            <div className="flex h-12 w-12 shrink-0 items-center justify-center rounded-xl border border-slate-800 bg-slate-950 text-sm font-semibold text-emerald-300">
              {pack.name.slice(0, 2).toUpperCase()}
            </div>
          )}
          <div className="min-w-0 flex-1">
            <h2 className="truncate text-base font-semibold text-white">{pack.name}</h2>
            <p className="truncate text-xs text-slate-400">
              {pack.author ? `by ${pack.author} · ` : ""}
              {formatDownloads(pack.downloads)} downloads
            </p>
          </div>
        </div>

        <p className="line-clamp-3 text-xs leading-relaxed text-slate-300">
          {pack.summary || "No description provided."}
        </p>

        <div className="flex flex-wrap gap-1.5">
          {pack.loaders.slice(0, 3).map((ld) => (
            <span
              key={ld}
              className="rounded-md bg-slate-800 px-2 py-0.5 text-[11px] font-medium capitalize text-slate-300"
            >
              {ld}
            </span>
          ))}
          {pack.mc_versions.slice(-2).map((ver) => (
            <span
              key={ver}
              className="rounded-md bg-emerald-500/10 px-2 py-0.5 text-[11px] font-medium text-emerald-300 ring-1 ring-emerald-500/20"
            >
              {ver}
            </span>
          ))}
        </div>
      </div>

      <div className="mt-4 flex items-center justify-between gap-2 border-t border-slate-800/80 pt-3">
        {pack.website_url ? (
          <a
            href={pack.website_url}
            target="_blank"
            rel="noopener noreferrer"
            className="text-xs text-slate-400 hover:text-slate-200 hover:underline"
          >
            View page
          </a>
        ) : (
          <span />
        )}
        <button
          type="button"
          onClick={onInstall}
          className="rounded-lg bg-emerald-600 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-emerald-500"
        >
          Install
        </button>
      </div>
    </article>
  );
}
