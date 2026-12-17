import { useEffect, useRef, useState } from "react";

interface PlayerAvatarProps {
  name: string;
  avatarUrl: string | null;
  size?: number;
}

const FALLBACK_COLORS = [
  "bg-indigo-600/80 text-indigo-50",
  "bg-emerald-600/80 text-emerald-50",
  "bg-sky-600/80 text-sky-50",
  "bg-amber-600/80 text-amber-50",
  "bg-rose-600/80 text-rose-50",
  "bg-violet-600/80 text-violet-50",
];

function colorForName(name: string): string {
  let hash = 0;
  for (let i = 0; i < name.length; i += 1) {
    hash = (hash * 31 + name.charCodeAt(i)) | 0;
  }
  return FALLBACK_COLORS[Math.abs(hash) % FALLBACK_COLORS.length];
}

export function PlayerAvatar({ name, avatarUrl, size = 32 }: PlayerAvatarProps) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const [rendered, setRendered] = useState(false);

  useEffect(() => {
    setRendered(false);
    if (!avatarUrl) {
      return;
    }

    let cancelled = false;
    const img = new Image();
    img.onload = () => {
      if (cancelled) {
        return;
      }
      const canvas = canvasRef.current;
      if (!canvas || img.width < 64 || img.height < 32) {
        return;
      }
      const ctx = canvas.getContext("2d");
      if (!ctx) {
        return;
      }
      ctx.clearRect(0, 0, size, size);
      ctx.imageSmoothingEnabled = false;
      ctx.drawImage(img, 8, 8, 8, 8, 0, 0, size, size);
      ctx.drawImage(img, 40, 8, 8, 8, 0, 0, size, size);
      setRendered(true);
    };
    img.onerror = () => {
      if (!cancelled) {
        setRendered(false);
      }
    };
    img.src = avatarUrl;

    return () => {
      cancelled = true;
    };
  }, [avatarUrl, size]);

  const initial = (name.trim().charAt(0) || "?").toUpperCase();
  const colorClass = colorForName(name);

  return (
    <div
      style={{ width: size, height: size }}
      className="relative shrink-0 overflow-hidden rounded-md border border-vp-border-strong bg-vp-surface-muted"
    >
      {!rendered && (
        <span
          aria-hidden="true"
          className={`flex h-full w-full items-center justify-center text-xs font-bold ${colorClass}`}
        >
          {initial}
        </span>
      )}
      <canvas
        ref={canvasRef}
        width={size}
        height={size}
        aria-label={`${name} avatar`}
        className={rendered ? "block h-full w-full" : "hidden"}
      />
    </div>
  );
}
