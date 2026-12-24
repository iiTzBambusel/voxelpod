"""Safe server type and version upgrade validation rules (BL-026)."""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.schemas.modpack import ModpackDetailResponse
from app.services.world_layout import WorldLayoutTarget

ALLOWED_TYPE_TRANSITIONS: dict[str, frozenset[str]] = {
    "VANILLA": frozenset({"VANILLA", "PAPER", "FABRIC", "NEOFORGE", "FORGE"}),
    "PAPER": frozenset({"PAPER", "VANILLA"}),
    "FABRIC": frozenset({"FABRIC"}),
    "NEOFORGE": frozenset({"NEOFORGE"}),
    "FORGE": frozenset({"FORGE"}),
}

_SEMVER_RE = re.compile(
    r"^(\d+)\.(\d+)(?:\.(\d+))?(?:[-._](pre|rc|alpha|beta|snapshot)[._-]?(\d*))?$",
    re.IGNORECASE,
)
_SNAPSHOT_RE = re.compile(r"^(\d{2})w(\d{2})([a-z])$", re.IGNORECASE)


class ServerUpgradeValidationError(ValueError):
    """Raised when a requested server type or version change is unsafe or disallowed."""


@dataclass(frozen=True, slots=True)
class UpgradePlan:
    """Validated transition details for an existing server update."""

    type_changed: bool
    version_changed: bool
    requires_backup: bool
    target_world_layout: WorldLayoutTarget | None


def parse_mc_version_key(version: str) -> tuple[int, ...] | None:
    """Parse a Minecraft version into a comparable tuple (handles 1.x, 26.x, pre/rc, snapshots)."""
    cleaned = version.strip()
    if not cleaned or cleaned.upper() == "LATEST":
        return None

    snap = _SNAPSHOT_RE.fullmatch(cleaned)
    if snap:
        year = int(snap.group(1))
        week = int(snap.group(2))
        letter = ord(snap.group(3).lower()) - ord("a")
        # Map 25w14a -> (1, 25, week, 0, letter) or 26w01a -> (26, 0, week, 0, letter)
        if year >= 26:
            return (year, 0, week, 0, letter)
        return (1, year, week, 0, letter)

    match = _SEMVER_RE.fullmatch(cleaned)
    if not match:
        return None

    major = int(match.group(1))
    minor = int(match.group(2))
    patch = int(match.group(3) or 0)
    raw_tag = (match.group(4) or "").lower()
    raw_tag_num = int(match.group(5) or 0)

    stage_map = {
        "snapshot": 0,
        "alpha": 1,
        "beta": 2,
        "pre": 3,
        "rc": 4,
        "": 5,
    }
    stage = stage_map.get(raw_tag, 0)
    return (major, minor, patch, stage, raw_tag_num)


def compare_mc_versions(a: str, b: str) -> int | None:
    """Return -1 if a < b, 0 if a == b, 1 if a > b, or None if uncomparable."""
    key_a = parse_mc_version_key(a)
    key_b = parse_mc_version_key(b)
    if key_a is None or key_b is None:
        return None
    if key_a < key_b:
        return -1
    if key_a > key_b:
        return 1
    return 0


def _compare_versions_with_catalog(
    target: str,
    baseline: str,
    catalog_versions: list[str] | None = None,
) -> int | None:
    cmp = compare_mc_versions(target, baseline)
    if cmp is not None:
        return cmp
    if catalog_versions:
        try:
            # Catalog lists newest versions first.
            idx_target = catalog_versions.index(target)
            idx_baseline = catalog_versions.index(baseline)
            if idx_target < idx_baseline:
                return 1
            if idx_target > idx_baseline:
                return -1
            return 0
        except ValueError:
            return None
    return None


def validate_base_upgrade(
    *,
    current_type: str,
    current_version: str,
    current_detected_version: str | None,
    target_type: str,
    target_version: str,
    catalog_versions: list[str] | None = None,
) -> UpgradePlan:
    """Validate base server type/version transition against BL-026 safety rules."""
    cur_t = current_type.strip().upper()
    tgt_t = target_type.strip().upper()
    cur_v = current_version.strip()
    tgt_v = target_version.strip()
    if tgt_v.upper() == "LATEST":
        tgt_v = "LATEST"

    allowed_targets = ALLOWED_TYPE_TRANSITIONS.get(cur_t, frozenset({cur_t}))
    if tgt_t not in allowed_targets:
        raise ServerUpgradeValidationError(
            f"Changing server type from {cur_t} to {tgt_t} is not supported. "
            "Only Vanilla -> Paper/Fabric/NeoForge/Forge and Paper -> Vanilla are allowed."
        )

    type_changed = tgt_t != cur_t
    version_changed = tgt_v != cur_v

    if version_changed and tgt_v != "LATEST":
        if cur_v.upper() == "LATEST":
            if not current_detected_version:
                raise ServerUpgradeValidationError(
                    "Cannot pin a server on Latest to a specific version before its running "
                    "Minecraft version has been detected. Start the server once or keep Latest."
                )
            cmp = _compare_versions_with_catalog(tgt_v, current_detected_version, catalog_versions)
            if cmp is None:
                raise ServerUpgradeValidationError(
                    f"Cannot verify whether target version '{tgt_v}' is at least "
                    f"'{current_detected_version}'."
                )
            if cmp < 0:
                raise ServerUpgradeValidationError(
                    f"Downgrading from detected version {current_detected_version} to {tgt_v} "
                    "is blocked. Use a backup rollback to return to an older version."
                )
        else:
            cmp = _compare_versions_with_catalog(tgt_v, cur_v, catalog_versions)
            if cmp is None:
                raise ServerUpgradeValidationError(
                    f"Cannot verify whether target version '{tgt_v}' is an upgrade from '{cur_v}'."
                )
            if cmp < 0:
                raise ServerUpgradeValidationError(
                    f"Downgrading from {cur_v} to {tgt_v} is blocked. "
                    "Use a backup rollback to return to an older version."
                )
            if current_detected_version:
                det_cmp = _compare_versions_with_catalog(
                    tgt_v, current_detected_version, catalog_versions
                )
                if det_cmp is not None and det_cmp < 0:
                    raise ServerUpgradeValidationError(
                        f"Downgrading below detected version {current_detected_version} "
                        "is blocked. Use a backup rollback instead."
                    )

    target_layout: WorldLayoutTarget | None = None
    if cur_t == "PAPER" and tgt_t == "VANILLA":
        target_layout = "vanilla_integrated"

    return UpgradePlan(
        type_changed=type_changed,
        version_changed=version_changed,
        requires_backup=type_changed or version_changed,
        target_world_layout=target_layout,
    )


def validate_modpack_upgrade(
    *,
    current_version_id: str | None,
    target_version_id: str | None,
    detail: ModpackDetailResponse | None,
) -> bool:
    """Validate modpack version upgrade (newest-first catalog or published_at order)."""
    if target_version_id == current_version_id:
        return False
    if target_version_id is None:
        return True
    if detail is None or not detail.versions:
        raise ServerUpgradeValidationError(
            "Cannot verify modpack version order while the modpack catalog is unavailable."
        )

    versions = detail.versions
    by_id = {ver.version_id: idx for idx, ver in enumerate(versions)}
    if target_version_id not in by_id:
        raise ServerUpgradeValidationError(
            f"Target modpack version '{target_version_id}' was not found in the catalog."
        )

    if current_version_id is None:
        # Pinning from Latest is allowed only to the latest known version.
        if detail.latest_version and target_version_id == detail.latest_version.version_id:
            return True
        raise ServerUpgradeValidationError(
            "Downgrading a modpack from Latest to an older version is blocked. "
            "Use a backup rollback instead."
        )

    if current_version_id not in by_id:
        raise ServerUpgradeValidationError(
            "Current modpack version is no longer in the recent catalog; "
            "switch to Latest or use a backup rollback."
        )

    # versions list is newest-first: smaller index means newer version.
    idx_target = by_id[target_version_id]
    idx_current = by_id[current_version_id]
    if idx_target > idx_current:
        target_pub = versions[idx_target].published_at
        current_pub = versions[idx_current].published_at
        if target_pub and current_pub and target_pub >= current_pub:
            return True
        raise ServerUpgradeValidationError(
            "Downgrading a modpack to an older version is blocked. "
            "Use a backup rollback to return to an older version."
        )
    return True
