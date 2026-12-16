import { useEffect, useId, useRef } from "react";

interface StartOvercommitModalProps {
  open: boolean;
  serverName: string;
  projectedMb: number;
  hostTotalMb: number;
  projectedPercent: number;
  busy?: boolean;
  onCancel: () => void;
  onConfirm: () => void;
}

export function StartOvercommitModal({
  open,
  serverName,
  projectedMb,
  hostTotalMb,
  projectedPercent,
  busy = false,
  onCancel,
  onConfirm,
}: StartOvercommitModalProps) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const titleId = useId();

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) {
      return;
    }
    if (open && !dialog.open) {
      dialog.showModal();
    } else if (!open && dialog.open) {
      dialog.close();
    }
  }, [open]);

  return (
    <dialog
      ref={dialogRef}
      aria-labelledby={titleId}
      onClose={onCancel}
      className="m-auto max-h-[90vh] w-full max-w-[95vw] overflow-y-auto rounded-2xl border border-slate-800 bg-slate-900 p-4 text-slate-100 shadow-2xl open:flex open:flex-col sm:w-[90vw] sm:max-w-2xl sm:p-6"
    >
      <div className="flex items-center justify-between gap-4 border-b border-slate-800 pb-3">
        <h2 id={titleId} className="text-lg font-semibold text-amber-200">
          Confirm Server Start (High RAM Usage)
        </h2>
        <button
          type="button"
          onClick={onCancel}
          className="rounded-lg px-2.5 py-1 text-sm text-slate-400 hover:bg-slate-800 hover:text-white"
        >
          Close
        </button>
      </div>

      <div className="mt-4 space-y-3 text-sm text-slate-300">
        <p>
          Starting <strong className="text-white">{serverName}</strong> will bring total running
          Minecraft RAM allocation to{" "}
          <span className="font-mono font-semibold text-rose-300">
            {projectedMb} MB / {hostTotalMb} MB ({projectedPercent}%)
          </span>
          .
        </p>
        <div className="rounded-xl border border-rose-500/30 bg-rose-500/10 p-3 text-xs text-rose-200">
          Remember that the operating system and other host applications also need memory.
          Overcommitting host RAM can trigger Linux OOM kills.
        </div>
      </div>

      <div className="mt-5 flex flex-col-reverse gap-2 border-t border-slate-800 pt-4 sm:flex-row sm:justify-end">
        <button
          type="button"
          onClick={onCancel}
          className="rounded-lg border border-slate-700 bg-slate-800 px-4 py-2 text-sm font-medium text-slate-200 hover:bg-slate-700"
        >
          Cancel
        </button>
        <button
          type="button"
          disabled={busy}
          onClick={onConfirm}
          className="rounded-lg bg-amber-600 px-4 py-2 text-sm font-semibold text-white hover:bg-amber-500 disabled:opacity-50"
        >
          {busy ? "Starting..." : "Start Anyway"}
        </button>
      </div>
    </dialog>
  );
}
