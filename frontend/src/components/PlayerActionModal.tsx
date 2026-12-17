import { type FormEvent, useEffect, useId, useRef, useState } from "react";

export type PlayerModalKind = "kick" | "ban" | "whitelist_add" | "op";

interface PlayerActionModalProps {
  open: boolean;
  kind: PlayerModalKind;
  initialUsername?: string;
  busy?: boolean;
  onClose: () => void;
  onSubmit: (username: string, reason?: string) => Promise<void>;
}

const MC_USERNAME_RE = /^[A-Za-z0-9_]{1,16}$/;

function modalCopy(kind: PlayerModalKind): {
  title: string;
  description: string;
  confirmLabel: string;
  confirmTone: "amber" | "rose" | "indigo";
  showReason: boolean;
} {
  switch (kind) {
    case "kick":
      return {
        title: "Kick Player",
        description: "Disconnect this player from the running Minecraft server.",
        confirmLabel: "Kick Player",
        confirmTone: "amber",
        showReason: true,
      };
    case "ban":
      return {
        title: "Ban Player",
        description: "Ban this player from joining the server until unbanned.",
        confirmLabel: "Ban Player",
        confirmTone: "rose",
        showReason: true,
      };
    case "whitelist_add":
      return {
        title: "Add to Whitelist",
        description: "Allow this Minecraft player to join when the whitelist is enabled.",
        confirmLabel: "Add Player",
        confirmTone: "indigo",
        showReason: false,
      };
    case "op":
      return {
        title: "Add Server Operator",
        description: "Grant Minecraft operator permissions to this player.",
        confirmLabel: "Grant Op",
        confirmTone: "indigo",
        showReason: false,
      };
  }
}

export function PlayerActionModal({
  open,
  kind,
  initialUsername = "",
  busy = false,
  onClose,
  onSubmit,
}: PlayerActionModalProps) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  const usernameId = useId();
  const reasonId = useId();

  const [username, setUsername] = useState(initialUsername);
  const [reason, setReason] = useState("");
  const [usernameError, setUsernameError] = useState<string | null>(null);
  const [reasonError, setReasonError] = useState<string | null>(null);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const locked = Boolean(initialUsername);
  const copy = modalCopy(kind);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) {
      return;
    }
    if (open && !dialog.open) {
      setUsername(initialUsername);
      setReason("");
      setUsernameError(null);
      setReasonError(null);
      setSubmitError(null);
      dialog.showModal();
    } else if (!open && dialog.open) {
      dialog.close();
    }
  }, [open, initialUsername]);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const cleanName = username.trim();
    const cleanReason = reason.trim();

    let hasError = false;
    if (!MC_USERNAME_RE.test(cleanName)) {
      setUsernameError(
        "Minecraft username must be 1–16 characters (letters, digits, and '_' only).",
      );
      hasError = true;
    } else {
      setUsernameError(null);
    }

    if (copy.showReason && cleanReason.length > 0) {
      if (cleanReason.length > 256) {
        setReasonError("Reason must be at most 256 characters.");
        hasError = true;
      } else if (
        Array.from(cleanReason).some((ch) => {
          const code = ch.charCodeAt(0);
          return code < 32 || code === 127;
        })
      ) {
        setReasonError("Reason must not contain control characters.");
        hasError = true;
      } else {
        setReasonError(null);
      }
    } else {
      setReasonError(null);
    }

    if (hasError) {
      return;
    }

    setSubmitting(true);
    setSubmitError(null);
    try {
      await onSubmit(cleanName, copy.showReason ? cleanReason || undefined : undefined);
      onClose();
    } catch (err) {
      setSubmitError(err instanceof Error ? err.message : "Player action failed.");
    } finally {
      setSubmitting(false);
    }
  }

  const buttonToneClass =
    copy.confirmTone === "rose"
      ? "bg-rose-600 hover:bg-rose-500"
      : copy.confirmTone === "amber"
        ? "bg-amber-600 hover:bg-amber-500"
        : "bg-indigo-600 hover:bg-indigo-500";

  return (
    <dialog
      ref={dialogRef}
      aria-labelledby={titleId}
      onClose={onClose}
      className="m-auto max-h-[90vh] w-full max-w-[95vw] flex-col overflow-hidden rounded-2xl border border-slate-800 bg-slate-900 p-0 text-slate-100 shadow-2xl open:flex open:flex-col sm:w-[90vw] sm:max-w-2xl"
    >
      <div className="border-b border-slate-800 px-5 py-4">
        <h1 id={titleId} className="text-base font-semibold text-white">
          {copy.title}
        </h1>
        <p className="mt-1 text-xs text-slate-400">{copy.description}</p>
      </div>

      <form
        noValidate
        onSubmit={(e) => void handleSubmit(e)}
        className="space-y-4 overflow-y-auto px-5 py-4"
      >
        {submitError && (
          <div
            role="alert"
            className="rounded-lg border border-rose-500/30 bg-rose-500/10 p-3 text-sm text-rose-200"
          >
            {submitError}
          </div>
        )}

        <div>
          <label htmlFor={usernameId} className="block text-xs font-medium text-slate-300">
            Minecraft Username
          </label>
          <input
            id={usernameId}
            type="text"
            value={username}
            readOnly={locked}
            autoFocus={!locked}
            maxLength={16}
            placeholder="e.g. Steve_01"
            onChange={(e) => {
              setUsername(e.target.value);
              setUsernameError(null);
            }}
            className={`mt-1.5 w-full rounded-lg border px-3 py-2 text-sm text-white placeholder-slate-500 focus:outline-none ${
              locked
                ? "border-slate-800 bg-slate-950/60 text-slate-300"
                : "border-slate-700 bg-slate-950 focus:border-indigo-500"
            }`}
          />
          {usernameError && <p className="mt-1.5 text-xs text-rose-300">{usernameError}</p>}
        </div>

        {copy.showReason && (
          <div>
            <label htmlFor={reasonId} className="block text-xs font-medium text-slate-300">
              Reason <span className="text-slate-500">(Optional)</span>
            </label>
            <input
              id={reasonId}
              type="text"
              value={reason}
              autoFocus={locked}
              maxLength={256}
              placeholder={kind === "kick" ? "e.g. Server restart soon" : "e.g. Griefing spawn"}
              onChange={(e) => {
                setReason(e.target.value);
                setReasonError(null);
              }}
              className="mt-1.5 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white placeholder-slate-500 focus:border-indigo-500 focus:outline-none"
            />
            {reasonError && <p className="mt-1.5 text-xs text-rose-300">{reasonError}</p>}
          </div>
        )}

        <div className="flex flex-wrap justify-end gap-2.5 border-t border-slate-800 pt-4">
          <button
            type="button"
            disabled={submitting || busy}
            onClick={onClose}
            className="rounded-lg border border-slate-700 bg-slate-800 px-4 py-2 text-sm font-medium text-slate-200 hover:bg-slate-700 disabled:opacity-50"
          >
            Cancel
          </button>
          <button
            type="submit"
            disabled={submitting || busy}
            className={`rounded-lg px-4 py-2 text-sm font-semibold text-white disabled:opacity-50 ${buttonToneClass}`}
          >
            {submitting ? "Applying..." : copy.confirmLabel}
          </button>
        </div>
      </form>
    </dialog>
  );
}
