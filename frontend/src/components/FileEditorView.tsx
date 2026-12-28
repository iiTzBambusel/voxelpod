import { type KeyboardEvent, useEffect, useMemo, useRef } from "react";
import { useI18n } from "../i18n/I18nContext";
import { renderRichText } from "../i18n/richText";
import type { FileContentResponse } from "../types/files";
import { formatBytes } from "../utils/format";

interface FileEditorViewProps {
  file: FileContentResponse;
  draft: string;
  saving: boolean;
  error: string | null;
  savedNotice: string | null;
  onChangeDraft: (next: string) => void;
  onSave: () => void;
  onRevert: () => void;
  onBack: () => void;
  onDownload: () => void;
  onOpenConfigEditor: () => void;
}

export function FileEditorView({
  file,
  draft,
  saving,
  error,
  savedNotice,
  onChangeDraft,
  onSave,
  onRevert,
  onBack,
  onDownload,
  onOpenConfigEditor,
}: FileEditorViewProps) {
  const { locale, t } = useI18n();
  const gutterRef = useRef<HTMLDivElement | null>(null);
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);

  const isDirty = draft !== file.content;
  const lineCount = useMemo(() => Math.max(1, draft.split("\n").length), [draft]);

  useEffect(() => {
    function handleWindowKeyDown(event: globalThis.KeyboardEvent) {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "s") {
        if (file.writable && isDirty && !saving) {
          event.preventDefault();
          onSave();
        }
      }
    }
    window.addEventListener("keydown", handleWindowKeyDown);
    return () => window.removeEventListener("keydown", handleWindowKeyDown);
  }, [file.writable, isDirty, saving, onSave]);

  function handleTextareaKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === "Tab" && file.writable) {
      event.preventDefault();
      const target = event.currentTarget;
      const start = target.selectionStart;
      const end = target.selectionEnd;
      const updated = `${draft.slice(0, start)}  ${draft.slice(end)}`;
      onChangeDraft(updated);
      window.requestAnimationFrame(() => {
        if (textareaRef.current) {
          textareaRef.current.selectionStart = start + 2;
          textareaRef.current.selectionEnd = start + 2;
        }
      });
    }
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-vp-border bg-vp-surface p-3.5">
        <div className="flex min-w-0 flex-wrap items-center gap-2.5">
          <button
            type="button"
            onClick={onBack}
            className="rounded-lg border border-vp-border-strong bg-vp-surface-muted px-3 py-1.5 text-sm font-medium text-vp-text-secondary hover:bg-vp-elevated"
          >
            {t("files.editor.back_to_folder")}
          </button>
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <span className="truncate font-mono text-sm font-semibold text-vp-text">
                {file.path}
              </span>
              <span className="rounded bg-vp-surface-muted px-2 py-0.5 text-xs text-vp-muted">
                {formatBytes(file.size_bytes, locale)}
              </span>
              {!file.writable && (
                <span className="rounded bg-amber-500/15 px-2 py-0.5 text-xs font-medium text-amber-800 dark:text-amber-200">
                  {t("files.editor.read_only")}
                </span>
              )}
              {isDirty && file.writable && (
                <span className="rounded bg-vp-accent-soft px-2 py-0.5 text-xs font-medium text-vp-accent">
                  {t("files.editor.unsaved_changes")}
                </span>
              )}
            </div>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={onDownload}
            className="rounded-lg border border-vp-border-strong bg-vp-surface-muted px-3 py-1.5 text-sm font-medium text-vp-text-secondary hover:bg-vp-elevated"
          >
            {t("files.editor.download")}
          </button>
          {file.writable && (
            <>
              <button
                type="button"
                disabled={!isDirty || saving}
                onClick={onRevert}
                className="rounded-lg border border-vp-border-strong bg-vp-surface-muted px-3 py-1.5 text-sm font-medium text-vp-text-secondary hover:bg-vp-elevated disabled:opacity-40"
              >
                {t("files.editor.revert")}
              </button>
              <button
                type="button"
                disabled={!isDirty || saving}
                onClick={onSave}
                className="rounded-lg bg-vp-accent px-3.5 py-1.5 text-sm font-semibold text-white hover:bg-vp-accent-hover disabled:opacity-40"
              >
                {saving ? t("files.editor.saving") : t("files.editor.save")}
              </button>
            </>
          )}
        </div>
      </div>

      {file.managed_hint === "config_editor" && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-vp-accent/35 bg-vp-accent-soft px-4 py-3 text-sm text-vp-text">
          <p className="text-vp-text-secondary">
            {renderRichText(t("files.editor.managed_notice"), {
              prop: (children) => <span className="font-semibold text-vp-text">{children}</span>,
            })}
          </p>
          <button
            type="button"
            onClick={onOpenConfigEditor}
            className="rounded-lg bg-vp-accent px-3.5 py-1.5 text-sm font-semibold text-white hover:bg-vp-accent-hover"
          >
            {t("files.editor.open_config_editor")}
          </button>
        </div>
      )}

      {file.read_only_reason === "server_running" && (
        <div className="rounded-xl border border-amber-500/35 bg-amber-500/12 px-4 py-2.5 text-sm text-amber-800 dark:text-amber-200">
          {t("files.editor.ro_running")}
        </div>
      )}

      {file.read_only_reason === "server_busy" && (
        <div className="rounded-xl border border-amber-500/35 bg-amber-500/12 px-4 py-2.5 text-sm text-amber-800 dark:text-amber-200">
          {t("files.editor.ro_busy")}
        </div>
      )}

      {error && (
        <div
          role="alert"
          className="rounded-xl border border-rose-500/35 bg-rose-500/12 px-4 py-2.5 text-sm text-rose-700 dark:text-rose-200"
        >
          {error}
        </div>
      )}

      {savedNotice && (
        <div className="rounded-xl border border-emerald-500/35 bg-emerald-500/12 px-4 py-2.5 text-sm text-emerald-700 dark:text-emerald-200">
          {savedNotice}
        </div>
      )}

      <div className="flex min-h-[58vh] overflow-hidden rounded-xl border border-vp-border bg-vp-bg font-mono text-xs leading-6">
        <div
          ref={gutterRef}
          aria-hidden="true"
          className="hidden w-12 shrink-0 select-none overflow-hidden border-r border-vp-border bg-vp-surface-muted py-3 pr-2.5 text-right text-vp-muted sm:block"
        >
          {Array.from({ length: lineCount }, (_, idx) => (
            <div key={idx + 1}>{idx + 1}</div>
          ))}
        </div>
        <textarea
          ref={textareaRef}
          aria-label={t("files.editor.textarea_aria", { name: file.name })}
          value={draft}
          readOnly={!file.writable}
          spellCheck={false}
          onChange={(e) => onChangeDraft(e.target.value)}
          onKeyDown={handleTextareaKeyDown}
          onScroll={(e) => {
            if (gutterRef.current) {
              gutterRef.current.scrollTop = e.currentTarget.scrollTop;
            }
          }}
          className="min-h-[58vh] w-full flex-1 resize-y bg-transparent p-3 font-mono text-xs leading-6 text-vp-text focus:outline-none"
        />
      </div>
    </div>
  );
}
