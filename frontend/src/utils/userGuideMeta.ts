export interface UserGuideChapterMeta {
  slug: string;
  title: string;
  shortTitle: string;
  description: string;
  fileName: string;
}

export const DEFAULT_DOC_SLUG = "getting-started";

export const USER_GUIDE_CHAPTERS_META: ReadonlyArray<UserGuideChapterMeta> = [
  {
    slug: "getting-started",
    title: "Getting Started & Navigation",
    shortTitle: "Getting Started",
    description: "Dashboard layout, primary navigation, account menu, footer, and themes.",
    fileName: "getting-started.md",
  },
  {
    slug: "dashboard-and-servers",
    title: "Dashboard & Creating Servers",
    shortTitle: "Dashboard & Servers",
    description: "Host resource bar, custom server ordering, overcommit warnings, and server creation.",
    fileName: "dashboard-and-servers.md",
  },
  {
    slug: "modpacks-and-upgrades",
    title: "Modpacks & Safe Upgrades",
    shortTitle: "Modpacks & Upgrades",
    description: "Modrinth, CurseForge, FTB deployment, and safe server type or version upgrades.",
    fileName: "modpacks-and-upgrades.md",
  },
  {
    slug: "mods-and-datapacks",
    title: "Mods & Datapacks",
    shortTitle: "Mods & Datapacks",
    description: "One-click mod and datapack browsing, dependency resolution, updates, and world-scoped management.",
    fileName: "mods-and-datapacks.md",
  },
  {
    slug: "server-import",
    title: "Importing Servers & Worlds",
    shortTitle: "Server Import",
    description: "Archive formats, auto-detection, Paper/Vanilla conversion, and import limits.",
    fileName: "server-import.md",
  },
  {
    slug: "console-and-players",
    title: "Live Console & Players",
    shortTitle: "Console & Players",
    description: "WebSocket console, RCON commands, online players, and offline player management.",
    fileName: "console-and-players.md",
  },
  {
    slug: "files-and-config",
    title: "File Explorer & Config Editor",
    shortTitle: "Files & Config",
    description: "Drag-and-drop uploads, ZIP64 downloads, inline editor, and server.properties.",
    fileName: "files-and-config.md",
  },
  {
    slug: "backups-and-schedules",
    title: "Backups, Rollback & Schedules",
    shortTitle: "Backups & Schedules",
    description: "Live/cold snapshots, exclusion trees, one-click rollback, and automated tasks.",
    fileName: "backups-and-schedules.md",
  },
  {
    slug: "webhooks-and-notifications",
    title: "Discord Webhooks",
    shortTitle: "Discord Webhooks",
    description: "Server and system webhook scopes, events, thread IDs, cooldowns, and security.",
    fileName: "webhooks-and-notifications.md",
  },
  {
    slug: "settings-audit-and-config",
    title: "Settings, Audit Log & CLI",
    shortTitle: "Settings, Audit & CLI",
    description: "Two-factor authentication, global settings, audit log export, VOXELPOD_* variables, and CLI recovery.",
    fileName: "settings-audit-and-config.md",
  },
];

export const USER_GUIDE_CHAPTER_SLUGS: ReadonlySet<string> = new Set(
  USER_GUIDE_CHAPTERS_META.map((ch) => ch.slug),
);

const SAFE_IMAGE_FILENAME_RE = /^[a-z0-9][a-z0-9-]*\.webp$/;

/**
 * Accepts only `./images/<name>.webp` or `images/<name>.webp` with a strict filename pattern.
 */
export function extractSafeImageFilename(rawSrc: string): string | null {
  const cleaned = rawSrc.trim();
  if (!cleaned || cleaned.length > 256) {
    return null;
  }
  for (let i = 0; i < cleaned.length; i += 1) {
    const code = cleaned.charCodeAt(i);
    if (code <= 31 || code === 127 || /\s/.test(cleaned[i])) {
      return null;
    }
  }
  if (cleaned.includes("..") || cleaned.includes("\\") || cleaned.includes(":")) {
    return null;
  }
  let withoutPrefix = cleaned;
  if (withoutPrefix.startsWith("./")) {
    withoutPrefix = withoutPrefix.slice(2);
  }
  if (!withoutPrefix.startsWith("images/")) {
    return null;
  }
  const filename = withoutPrefix.slice("images/".length);
  if (!SAFE_IMAGE_FILENAME_RE.test(filename)) {
    return null;
  }
  return filename;
}

/**
 * Resolves relative user-guide links (`#anchor`, `./slug.md`, `./slug.md#anchor`, `slug.md#anchor`)
 * against the known chapter allowlist. Rejects traversal, backslashes, schemes, and unknown slugs.
 */
export function parseInternalDocHref(
  rawHref: string,
  currentSlug: string,
): { slug: string; hash?: string } | null {
  const cleaned = rawHref.trim();
  if (!cleaned || cleaned.length > 512) {
    return null;
  }
  for (let i = 0; i < cleaned.length; i += 1) {
    const code = cleaned.charCodeAt(i);
    if (code <= 31 || code === 127 || /\s/.test(cleaned[i])) {
      return null;
    }
  }
  if (cleaned.includes("..") || cleaned.includes("\\") || cleaned.includes(":")) {
    return null;
  }

  if (cleaned.startsWith("#")) {
    if (!USER_GUIDE_CHAPTER_SLUGS.has(currentSlug)) {
      return null;
    }
    const anchor = cleaned.slice(1).toLowerCase();
    if (!anchor || !/^[a-z0-9][a-z0-9-]*$/.test(anchor)) {
      return null;
    }
    return { slug: currentSlug, hash: anchor };
  }

  let pathPart = cleaned;
  let hashPart: string | undefined;
  const hashIdx = cleaned.indexOf("#");
  if (hashIdx !== -1) {
    pathPart = cleaned.slice(0, hashIdx);
    const rawAnchor = cleaned.slice(hashIdx + 1).toLowerCase();
    if (rawAnchor) {
      if (!/^[a-z0-9][a-z0-9-]*$/.test(rawAnchor)) {
        return null;
      }
      hashPart = rawAnchor;
    }
  }

  if (pathPart.startsWith("./")) {
    pathPart = pathPart.slice(2);
  }
  if (pathPart.includes("/")) {
    return null;
  }
  if (!pathPart.endsWith(".md")) {
    return null;
  }
  const targetSlug = pathPart.slice(0, -3);
  if (!USER_GUIDE_CHAPTER_SLUGS.has(targetSlug)) {
    return null;
  }
  return hashPart ? { slug: targetSlug, hash: hashPart } : { slug: targetSlug };
}
