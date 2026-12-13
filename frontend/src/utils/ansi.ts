export interface StyledSegment {
  text: string;
  colorClass: string;
  bold: boolean;
  italic: boolean;
  underline: boolean;
}

const ANSI_COLOR_MAP: Record<number, string> = {
  30: "text-slate-400",
  31: "text-rose-400",
  32: "text-emerald-400",
  33: "text-amber-300",
  34: "text-sky-400",
  35: "text-fuchsia-400",
  36: "text-cyan-300",
  37: "text-slate-200",
  90: "text-slate-500",
  91: "text-rose-300",
  92: "text-emerald-300",
  93: "text-yellow-200",
  94: "text-sky-300",
  95: "text-fuchsia-300",
  96: "text-cyan-200",
  97: "text-white",
};

const MC_COLOR_MAP: Record<string, string> = {
  "0": "text-slate-400",
  "1": "text-blue-400",
  "2": "text-emerald-500",
  "3": "text-cyan-400",
  "4": "text-rose-500",
  "5": "text-purple-400",
  "6": "text-amber-400",
  "7": "text-slate-300",
  "8": "text-slate-500",
  "9": "text-indigo-400",
  a: "text-emerald-300",
  b: "text-cyan-300",
  c: "text-rose-300",
  d: "text-fuchsia-300",
  e: "text-yellow-300",
  f: "text-white",
};

const DEFAULT_COLOR = "text-slate-200";

const ESC = String.fromCharCode(0x1b);
const BEL = String.fromCharCode(0x07);

// Strip non-SGR CSI/OSC escape sequences to keep terminal output clean and safe.
const NON_SGR_ESCAPE_RE = new RegExp(
  `${ESC}\\][^${BEL}${ESC}]*(?:${BEL}|${ESC}\\\\)|${ESC}\\[[0-9;?]*[A-Za-ln-z]`,
  "g",
);
const TOKEN_RE = new RegExp(`(${ESC}\\[[0-9;]*m|§[0-9a-fklmnor])`, "gi");

/**
 * Parse ANSI SGR escape sequences and Minecraft § formatting codes into
 * plain React-renderable segments (never produces HTML).
 */
export function parseConsoleLine(rawLine: string): StyledSegment[] {
  const cleaned = rawLine.replace(NON_SGR_ESCAPE_RE, "");
  const segments: StyledSegment[] = [];

  let colorClass = DEFAULT_COLOR;
  let bold = false;
  let italic = false;
  let underline = false;

  let lastIndex = 0;
  TOKEN_RE.lastIndex = 0;

  let match: RegExpExecArray | null = TOKEN_RE.exec(cleaned);
  while (match !== null) {
    if (match.index > lastIndex) {
      segments.push({
        text: cleaned.slice(lastIndex, match.index),
        colorClass,
        bold,
        italic,
        underline,
      });
    }

    const token = match[0];
    if (token.startsWith("\x1b[")) {
      const inner = token.slice(2, -1);
      const codes = inner ? inner.split(";").map((part) => Number.parseInt(part, 10)) : [0];
      for (const code of codes) {
        if (code === 0 || Number.isNaN(code)) {
          colorClass = DEFAULT_COLOR;
          bold = false;
          italic = false;
          underline = false;
        } else if (code === 1) {
          bold = true;
        } else if (code === 3) {
          italic = true;
        } else if (code === 4) {
          underline = true;
        } else if (code === 22) {
          bold = false;
        } else if (code === 23) {
          italic = false;
        } else if (code === 24) {
          underline = false;
        } else if (code === 39) {
          colorClass = DEFAULT_COLOR;
        } else if (ANSI_COLOR_MAP[code]) {
          colorClass = ANSI_COLOR_MAP[code];
        }
      }
    } else if (token.startsWith("§") && token.length === 2) {
      const code = token[1].toLowerCase();
      if (code === "r") {
        colorClass = DEFAULT_COLOR;
        bold = false;
        italic = false;
        underline = false;
      } else if (code === "l") {
        bold = true;
      } else if (code === "o") {
        italic = true;
      } else if (code === "n") {
        underline = true;
      } else if (MC_COLOR_MAP[code]) {
        colorClass = MC_COLOR_MAP[code];
      }
    }

    lastIndex = TOKEN_RE.lastIndex;
    match = TOKEN_RE.exec(cleaned);
  }

  if (lastIndex < cleaned.length) {
    segments.push({
      text: cleaned.slice(lastIndex),
      colorClass,
      bold,
      italic,
      underline,
    });
  }

  return segments.length > 0
    ? segments
    : [{ text: "", colorClass: DEFAULT_COLOR, bold: false, italic: false, underline: false }];
}
