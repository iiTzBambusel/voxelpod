#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

usage() {
  cat <<'EOF'
Usage:
  ./scripts/bump-version.sh <X.Y.Z>
  ./scripts/bump-version.sh --dry-run <X.Y.Z>
  ./scripts/bump-version.sh --check
EOF
}

DRY_RUN=0
CHECK_ONLY=0
TARGET_VERSION=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    --dry-run)
      DRY_RUN=1
      shift
      ;;
    --check)
      CHECK_ONLY=1
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      if [[ -n "$TARGET_VERSION" ]]; then
        printf '[bump-version][ERROR] Unexpected argument: %s\n' "$1" >&2
        exit 2
      fi
      TARGET_VERSION="$1"
      shift
      ;;
  esac
done

if [[ "$CHECK_ONLY" -eq 1 && -n "$TARGET_VERSION" ]]; then
  printf '[bump-version][ERROR] --check does not accept a version argument.\n' >&2
  exit 2
fi

if [[ "$CHECK_ONLY" -eq 0 ]]; then
  if [[ -z "$TARGET_VERSION" ]]; then
    usage >&2
    exit 2
  fi
  if [[ ! "$TARGET_VERSION" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
    printf '[bump-version][ERROR] Invalid SemVer version "%s" (expected X.Y.Z).\n' "$TARGET_VERSION" >&2
    exit 2
  fi
fi

python3 - "$REPO_ROOT" "$CHECK_ONLY" "$DRY_RUN" "$TARGET_VERSION" <<'PY'
from __future__ import annotations

import json
import pathlib
import re
import sys

repo_root = pathlib.Path(sys.argv[1])
check_only = sys.argv[2] == "1"
dry_run = sys.argv[3] == "1"
target = sys.argv[4]

rules: list[tuple[pathlib.Path, re.Pattern[str], str]] = [
    (
        repo_root / "backend/app/__init__.py",
        re.compile(r'(__version__\s*=\s*")(\d+\.\d+\.\d+)(")'),
        r"\g<1>{ver}\g<3>",
    ),
    (
        repo_root / "backend/pyproject.toml",
        re.compile(r'(?m)^(version\s*=\s*")(\d+\.\d+\.\d+)(")$'),
        r"\g<1>{ver}\g<3>",
    ),
    (
        repo_root / "README.md",
        re.compile(r"(?m)^(## Features \(v)(\d+\.\d+\.\d+)(\))$"),
        r"\g<1>{ver}\g<3>",
    ),
    (
        repo_root / "docs/deployment-native-linux.md",
        re.compile(r"(sudo git checkout v)(\d+\.\d+\.\d+)"),
        r"\g<1>{ver}",
    ),
]

found_versions: dict[str, str] = {}

for path, pattern, _repl in rules:
    if not path.is_file():
        sys.exit(f"[bump-version][ERROR] Missing file: {path}")
    text = path.read_text(encoding="utf-8")
    matches = list(pattern.finditer(text))
    if len(matches) != 1:
        sys.exit(
            f"[bump-version][ERROR] Expected 1 version match in {path.relative_to(repo_root)}, found {len(matches)}."
        )
    found_versions[str(path.relative_to(repo_root))] = matches[0].group(2)

pkg_path = repo_root / "frontend/package.json"
pkg_lock_path = repo_root / "frontend/package-lock.json"
pkg_data = json.loads(pkg_path.read_text(encoding="utf-8"))
pkg_lock_data = json.loads(pkg_lock_path.read_text(encoding="utf-8"))

pkg_ver = pkg_data.get("version")
lock_ver = pkg_lock_data.get("version")
lock_root_ver = (pkg_lock_data.get("packages") or {}).get("", {}).get("version")

if not isinstance(pkg_ver, str) or not re.fullmatch(r"\d+\.\d+\.\d+", pkg_ver):
    sys.exit("[bump-version][ERROR] Invalid version in frontend/package.json")
if not isinstance(lock_ver, str) or not re.fullmatch(r"\d+\.\d+\.\d+", lock_ver):
    sys.exit("[bump-version][ERROR] Invalid version in frontend/package-lock.json")
if not isinstance(lock_root_ver, str) or not re.fullmatch(r"\d+\.\d+\.\d+", lock_root_ver):
    sys.exit("[bump-version][ERROR] Invalid packages[''].version in frontend/package-lock.json")

found_versions["frontend/package.json"] = pkg_ver
found_versions["frontend/package-lock.json"] = lock_ver
found_versions["frontend/package-lock.json (packages[''])"] = lock_root_ver

unique = set(found_versions.values())
if check_only:
    if len(unique) != 1:
        for rel, ver in found_versions.items():
            print(f"  {rel}: {ver}", file=sys.stderr)
        sys.exit("[bump-version][ERROR] Version mismatch across files!")
    print(f"[bump-version] All {len(found_versions)} version references match: {next(iter(unique))}")
    sys.exit(0)

if dry_run:
    print(f"[bump-version] Dry-run: would update {len(found_versions)} references to {target}")
    sys.exit(0)

for path, pattern, repl_tpl in rules:
    text = path.read_text(encoding="utf-8")
    updated = pattern.sub(repl_tpl.format(ver=target), text, count=1)
    path.write_text(updated, encoding="utf-8")

pkg_text = pkg_path.read_text(encoding="utf-8")
pkg_text_updated = re.sub(
    r'("version"\s*:\s*")\d+\.\d+\.\d+(")',
    rf'\g<1>{target}\g<2>',
    pkg_text,
    count=1,
)
pkg_path.write_text(pkg_text_updated, encoding="utf-8")

lock_text = pkg_lock_path.read_text(encoding="utf-8")
lock_text_updated = re.sub(
    r'("version"\s*:\s*")\d+\.\d+\.\d+(")',
    rf'\g<1>{target}\g<2>',
    lock_text,
    count=2,
)
pkg_lock_path.write_text(lock_text_updated, encoding="utf-8")

print(f"[bump-version] Updated all {len(found_versions)} version references to {target}.")
PY
