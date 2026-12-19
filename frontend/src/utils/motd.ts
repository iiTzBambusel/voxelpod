export interface MotdSegment {
  text: string;
  colorClass: string;
  bold: boolean;
  italic: boolean;
  underline: boolean;
  strikethrough: boolean;
}

const DEFAULT_COLOR_CLASS = "text-vp-text";

// Accessible color mapping across both Light and Dark themes.
const MC_MOTD_COLOR_MAP: Record<string, string> = {
  "0": "text-slate-900 dark:text-slate-400",
  "1": "text-blue-800 dark:text-blue-400",
  "2": "text-emerald-700 dark:text-emerald-500",
  "3": "text-cyan-700 dark:text-cyan-400",
  "4": "text-rose-800 dark:text-rose-500",
  "5": "text-purple-700 dark:text-purple-400",
  "6": "text-amber-700 dark:text-amber-400",
  "7": "text-slate-600 dark:text-slate-300",
  "8": "text-slate-500 dark:text-slate-500",
  "9": "text-indigo-600 dark:text-indigo-400",
  a: "text-emerald-600 dark:text-emerald-300",
  b: "text-cyan-600 dark:text-cyan-300",
  c: "text-rose-600 dark:text-rose-300",
  d: "text-fuchsia-600 dark:text-fuchsia-300",
  e: "text-amber-600 dark:text-yellow-300",
  f: "text-slate-800 dark:text-white",
};

/**
 * Decode Java .properties escape sequences (\uXXXX incl. UTF-16 surrogate pairs
 * for emojis, \n, \r, \t, \:, \=, \!, \#, \\) into a plain JS string.
 */
export function decodeJavaPropertiesString(raw: string): string {
  let result = "";
  let i = 0;
  while (i < raw.length) {
    const ch = raw[i];
    if (ch !== "\\" || i + 1 >= raw.length) {
      result += ch;
      i += 1;
      continue;
    }
    const next = raw[i + 1];
    if (next === "u" && i + 5 < raw.length) {
      const hex = raw.slice(i + 2, i + 6);
      if (/^[0-9a-fA-F]{4}$/.test(hex)) {
        result += String.fromCharCode(Number.parseInt(hex, 16));
        i += 6;
        continue;
      }
    }
    if (next === "n") {
      result += "\n";
    } else if (next === "r") {
      result += "\r";
    } else if (next === "t") {
      result += "\t";
    } else if (next === "\\") {
      result += "\\";
    } else if (next === ":" || next === "=" || next === "!" || next === "#") {
      result += next;
    } else {
      result += next;
    }
    i += 2;
  }
  return result;
}

const SECTION_CODE_RE = /§([0-9a-fklmnor])/gi;

/**
 * Parse a Minecraft MOTD string into lines of plain React-renderable styled
 * segments. Never produces HTML.
 */
export function parseMinecraftMotd(raw: string | null | undefined): MotdSegment[][] {
  const source = raw && raw.length > 0 ? decodeJavaPropertiesString(raw) : "A Minecraft Server";
  const normalized = source.replace(/\r\n/g, "\n").replace(/\r/g, "\n");
  const lines = normalized.split("\n");

  let colorClass = DEFAULT_COLOR_CLASS;
  let bold = false;
  let italic = false;
  let underline = false;
  let strikethrough = false;

  return lines.map((line) => {
    const segments: MotdSegment[] = [];
    let lastIndex = 0;
    SECTION_CODE_RE.lastIndex = 0;

    let match: RegExpExecArray | null = SECTION_CODE_RE.exec(line);
    while (match !== null) {
      if (match.index > lastIndex) {
        segments.push({
          text: line.slice(lastIndex, match.index),
          colorClass,
          bold,
          italic,
          underline,
          strikethrough,
        });
      }

      const code = match[1].toLowerCase();
      if (code === "r") {
        colorClass = DEFAULT_COLOR_CLASS;
        bold = false;
        italic = false;
        underline = false;
        strikethrough = false;
      } else if (code === "l") {
        bold = true;
      } else if (code === "o") {
        italic = true;
      } else if (code === "n") {
        underline = true;
      } else if (code === "m") {
        strikethrough = true;
      } else if (code === "k") {
        // Obfuscated formatting is intentionally omitted (no flickering animation).
      } else if (MC_MOTD_COLOR_MAP[code]) {
        // Authentic Minecraft behavior: color codes reset formatting flags.
        colorClass = MC_MOTD_COLOR_MAP[code];
        bold = false;
        italic = false;
        underline = false;
        strikethrough = false;
      }

      lastIndex = SECTION_CODE_RE.lastIndex;
      match = SECTION_CODE_RE.exec(line);
    }

    if (lastIndex < line.length) {
      segments.push({
        text: line.slice(lastIndex),
        colorClass,
        bold,
        italic,
        underline,
        strikethrough,
      });
    }

    return segments;
  });
}
