import { useCallback, useEffect, useRef, useState } from "react";
import { getServerFileTree } from "../api/backups";
import { useI18n } from "../i18n/I18nContext";
import { translateApiError } from "../i18n/apiErrors";
import { renderRichText } from "../i18n/richText";
import type { FileTreeNode } from "../types/backup";

interface BackupExcludeTreeProps {
  serverId: string;
  selectedPaths: string[];
  onChange: (paths: string[]) => void;
}

function TreeCheckbox({
  checked,
  indeterminate,
  disabled,
  label,
  onToggle,
}: {
  checked: boolean;
  indeterminate: boolean;
  disabled: boolean;
  label: string;
  onToggle: () => void;
}) {
  const { t } = useI18n();
  const ref = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (ref.current) {
      ref.current.indeterminate = indeterminate;
    }
  }, [indeterminate]);

  return (
    <input
      ref={ref}
      type="checkbox"
      aria-label={t("backups.exclude_tree.exclude_aria", { label })}
      checked={checked}
      disabled={disabled}
      onChange={onToggle}
      className="h-4 w-4 shrink-0 rounded accent-vp-accent disabled:opacity-60"
    />
  );
}

function mergeChildrenIntoTree(
  nodes: FileTreeNode[],
  targetPath: string,
  children: FileTreeNode[],
): FileTreeNode[] {
  return nodes.map((node) => {
    if (node.path === targetPath) {
      return { ...node, children };
    }
    if (node.children) {
      return {
        ...node,
        children: mergeChildrenIntoTree(node.children, targetPath, children),
      };
    }
    return node;
  });
}

function isAncestorSelected(path: string, selectedSet: Set<string>): boolean {
  const parts = path.split("/");
  for (let i = 1; i < parts.length; i += 1) {
    if (selectedSet.has(parts.slice(0, i).join("/"))) {
      return true;
    }
  }
  return false;
}

function hasSelectedDescendant(path: string, selectedPaths: string[]): boolean {
  const prefix = `${path}/`;
  return selectedPaths.some((p) => p.startsWith(prefix));
}

export function BackupExcludeTree({
  serverId,
  selectedPaths,
  onChange,
}: BackupExcludeTreeProps) {
  const { t } = useI18n();
  const [treeExists, setTreeExists] = useState(true);
  const [nodes, setNodes] = useState<FileTreeNode[]>([]);
  const [truncated, setTruncated] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [expanded, setExpanded] = useState<Set<string>>(() => new Set());
  const [loadingDirs, setLoadingDirs] = useState<Set<string>>(() => new Set());
  const [customPattern, setCustomPattern] = useState("");
  const [customError, setCustomError] = useState<string | null>(null);

  const loadRoot = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const resp = await getServerFileTree(serverId, "", 2);
      setTreeExists(resp.exists);
      setNodes(resp.entries);
      setTruncated(resp.truncated);
    } catch (err) {
      setError(translateApiError(err, t, "backups.exclude_tree.err_load"));
    } finally {
      setLoading(false);
    }
  }, [serverId, t]);

  useEffect(() => {
    void loadRoot();
  }, [loadRoot]);

  const selectedSet = new Set(selectedPaths);

  function togglePath(path: string, isDir: boolean) {
    if (selectedSet.has(path)) {
      onChange(selectedPaths.filter((p) => p !== path));
      return;
    }
    const next = isDir
      ? selectedPaths.filter((p) => !p.startsWith(`${path}/`))
      : [...selectedPaths];
    onChange([...next, path]);
  }

  async function toggleExpand(node: FileTreeNode) {
    if (!node.is_dir) {
      return;
    }
    const next = new Set(expanded);
    if (next.has(node.path)) {
      next.delete(node.path);
      setExpanded(next);
      return;
    }
    next.add(node.path);
    setExpanded(next);

    if (node.has_children && node.children === null) {
      setLoadingDirs((prev) => new Set(prev).add(node.path));
      try {
        const resp = await getServerFileTree(serverId, node.path, 2);
        setNodes((prev) => mergeChildrenIntoTree(prev, node.path, resp.entries));
      } catch {
        // Keep current tree if lazy load fails.
      } finally {
        setLoadingDirs((prev) => {
          const copy = new Set(prev);
          copy.delete(node.path);
          return copy;
        });
      }
    }
  }

  function handleAddCustomPattern() {
    const cleaned = customPattern.trim().replace(/^\/+|\/+$/g, "");
    if (!cleaned) {
      return;
    }
    if (
      cleaned.includes("..") ||
      cleaned.includes("\\") ||
      cleaned.includes(":") ||
      cleaned.startsWith("/")
    ) {
      setCustomError(t("backups.exclude_tree.err_pattern"));
      return;
    }
    setCustomError(null);
    if (!selectedSet.has(cleaned)) {
      onChange([...selectedPaths, cleaned]);
    }
    setCustomPattern("");
  }

  function renderNodes(items: FileTreeNode[], depth = 0) {
    return items.map((node) => {
      const ancestorChecked = isAncestorSelected(node.path, selectedSet);
      const selfChecked = selectedSet.has(node.path);
      const checked = selfChecked || ancestorChecked;
      const indeterminate = !checked && node.is_dir && hasSelectedDescendant(node.path, selectedPaths);
      const isOpen = expanded.has(node.path);
      const isLoading = loadingDirs.has(node.path);

      return (
        <div key={node.path}>
          <div
            className="flex items-center gap-2 rounded-lg px-2 py-1 text-xs hover:bg-vp-elevated"
            style={{ paddingLeft: `${depth * 16 + 8}px` }}
          >
            {node.is_dir ? (
              <button
                type="button"
                aria-label={
                  isOpen
                    ? t("backups.exclude_tree.collapse_aria", { name: node.name })
                    : t("backups.exclude_tree.expand_aria", { name: node.name })
                }
                onClick={() => void toggleExpand(node)}
                className="flex h-4 w-4 shrink-0 items-center justify-center rounded text-vp-muted hover:bg-vp-surface-muted hover:text-vp-text"
              >
                {node.has_children ? (isOpen ? "▾" : "▸") : "·"}
              </button>
            ) : (
              <span className="inline-block w-4 shrink-0" />
            )}

            <TreeCheckbox
              checked={checked}
              indeterminate={indeterminate}
              disabled={ancestorChecked}
              label={node.path}
              onToggle={() => togglePath(node.path, node.is_dir)}
            />

            <span
              className={`truncate font-mono ${
                node.is_dir ? "font-medium text-vp-text" : "text-vp-text-secondary"
              }`}
            >
              {node.name}
              {node.is_dir ? "/" : ""}
            </span>
            {isLoading && (
              <span className="text-[11px] text-vp-subtle">
                {t("backups.exclude_tree.loading_dir")}
              </span>
            )}
          </div>
          {node.is_dir && isOpen && node.children && node.children.length > 0 && (
            <div>{renderNodes(node.children, depth + 1)}</div>
          )}
        </div>
      );
    });
  }

  return (
    <div className="space-y-2.5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="text-xs font-medium text-vp-text-secondary">
          {t("backups.exclude_tree.title")}
        </span>
        <button
          type="button"
          onClick={() => void loadRoot()}
          className="text-[11px] text-vp-muted hover:text-vp-text"
        >
          {t("backups.exclude_tree.refresh")}
        </button>
      </div>

      {selectedPaths.length > 0 && (
        <div className="flex flex-wrap gap-1.5">
          {selectedPaths.map((path) => (
            <span
              key={path}
              className="inline-flex items-center gap-1.5 rounded-md border border-vp-accent/35 bg-vp-accent-soft px-2 py-0.5 font-mono text-[11px] text-vp-accent"
            >
              {path}
              <button
                type="button"
                aria-label={t("backups.exclude_tree.remove_aria", { path })}
                onClick={() => onChange(selectedPaths.filter((p) => p !== path))}
                className="text-vp-accent hover:text-vp-text"
              >
                &times;
              </button>
            </span>
          ))}
        </div>
      )}

      <div className="max-h-52 overflow-y-auto rounded-xl border border-vp-border bg-vp-input p-2">
        {loading ? (
          <p className="p-2 text-xs text-vp-muted">{t("backups.exclude_tree.loading_tree")}</p>
        ) : error ? (
          <p className="p-2 text-xs text-rose-600 dark:text-rose-300">{error}</p>
        ) : !treeExists || nodes.length === 0 ? (
          <p className="p-2 text-xs text-vp-muted">{t("backups.exclude_tree.empty_tree")}</p>
        ) : (
          <div className="space-y-0.5">
            {renderNodes(nodes)}
            {truncated && (
              <p className="px-2 pt-1 text-[11px] text-amber-700 dark:text-amber-300">
                {t("backups.exclude_tree.truncated")}
              </p>
            )}
          </div>
        )}
      </div>

      <details className="rounded-lg border border-vp-border bg-vp-surface-muted p-2.5">
        <summary className="cursor-pointer text-xs text-vp-muted hover:text-vp-text">
          {t("backups.exclude_tree.custom_summary")}
        </summary>
        <div className="mt-2 flex gap-2">
          <input
            type="text"
            autoComplete="off"
            autoCorrect="off"
            autoCapitalize="none"
            spellCheck={false}
            value={customPattern}
            onChange={(e) => {
              setCustomPattern(e.target.value);
              setCustomError(null);
            }}
            onKeyDown={(e) => {
              if (e.key === "Enter") {
                e.preventDefault();
                handleAddCustomPattern();
              }
            }}
            placeholder={t("backups.exclude_tree.custom_placeholder")}
            className="min-w-0 flex-1 rounded-lg border border-vp-border-strong bg-vp-input px-2.5 py-1.5 font-mono text-xs text-vp-text placeholder-vp-subtle focus:border-vp-accent focus:outline-none"
          />
          <button
            type="button"
            onClick={handleAddCustomPattern}
            className="rounded-lg border border-vp-border-strong bg-vp-surface px-3 py-1.5 text-xs font-medium text-vp-text-secondary hover:bg-vp-elevated"
          >
            {t("backups.exclude_tree.add_btn")}
          </button>
        </div>
        {customError && (
          <p className="mt-1 text-xs text-rose-600 dark:text-rose-400">{customError}</p>
        )}
      </details>

      <p className="text-[11px] text-vp-muted">
        {renderRichText(t("backups.exclude_tree.auto_exclude_note"), {
          lock: (children) => <span className="font-mono">{children}</span>,
        })}
      </p>
    </div>
  );
}
