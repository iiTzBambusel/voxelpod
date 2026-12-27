"""VoxelPod administrative CLI (`voxelpod-cli`)."""

from __future__ import annotations

import argparse
import asyncio
import getpass
import os
import sys
from pathlib import Path

from sqlalchemy import select

from app.config import Settings
from app.db.session import create_db_engine, create_session_factory, run_migrations
from app.models.auth import User
from app.security.crypto import (
    MasterKeyError,
    SecretCipher,
    decode_master_key,
    generate_master_key,
    load_master_key,
    load_master_key_from_file,
)
from app.security.paths import ensure_data_directories
from app.services.audit import AuditService, record_audit_event_sync
from app.services.auth import normalize_username, reset_user_password
from app.services.mfa import disable_user_mfa
from app.services.secrets import rotate_database_secrets


def _write_key_file(path: Path, key_value: str, *, force: bool) -> None:
    resolved = path.expanduser().resolve()
    if resolved.exists() and not force:
        raise FileExistsError(f"Refusing to overwrite existing key file: {resolved}")
    resolved.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(resolved, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.chmod(resolved, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(f"{key_value}\n")
    except Exception:
        try:
            os.close(fd)
        except OSError:
            pass
        raise


def _load_key_from_args(
    *,
    key_file: Path | None,
    key_env: str | None,
    db_dir: Path,
    fallback_settings: Settings | None = None,
) -> bytes:
    if key_file is not None:
        return load_master_key_from_file(key_file, db_dir=db_dir)
    if key_env is not None:
        raw = os.environ.get(key_env, "")
        if not raw.strip():
            raise MasterKeyError(f"Environment variable '{key_env}' is empty or unset.")
        return decode_master_key(raw)
    if fallback_settings is not None:
        return load_master_key(fallback_settings)
    raise MasterKeyError("No master key source provided.")


def _cmd_generate_key(args: argparse.Namespace) -> int:
    key = generate_master_key()
    if args.output is None:
        sys.stdout.write(f"{key}\n")
        sys.stderr.write(
            "Store this key in a file with permissions 0600 (VOXELPOD_MASTER_KEY_FILE) "
            "or in VOXELPOD_MASTER_KEY, separate from the SQLite database directory.\n"
        )
        return 0

    try:
        _write_key_file(args.output, key, force=args.force)
    except (FileExistsError, OSError) as exc:
        sys.stderr.write(f"Error: {exc}\n")
        return 1
    sys.stdout.write(f"Master key written to {args.output.expanduser().resolve()} (mode 0600).\n")
    return 0


def _cmd_rotate_key(args: argparse.Namespace) -> int:
    settings = Settings(data_dir=args.data_dir) if args.data_dir else Settings()
    ensure_data_directories(settings.data_dir)
    db_dir = settings.data_dir.resolve() / "app"

    try:
        old_key = _load_key_from_args(
            key_file=args.old_key_file,
            key_env=args.old_key_env,
            db_dir=db_dir,
            fallback_settings=settings,
        )
        new_key = _load_key_from_args(
            key_file=args.new_key_file,
            key_env=args.new_key_env,
            db_dir=db_dir,
            fallback_settings=None,
        )
    except MasterKeyError as exc:
        sys.stderr.write(f"Key error: {exc}\n")
        return 1

    if old_key == new_key:
        sys.stderr.write("Error: New master key must differ from the current master key.\n")
        return 1

    run_migrations(settings.sync_database_url)
    rotated = rotate_database_secrets(
        settings.sync_database_url,
        SecretCipher(old_key),
        SecretCipher(new_key),
    )
    record_audit_event_sync(
        settings.sync_database_url,
        category="security",
        action="cli.rotate_key",
        outcome="success",
        actor_type="cli",
        summary=f"Rotated master encryption key for {rotated} secret(s)",
        details={"rotated_secrets": rotated},
    )
    sys.stdout.write(
        f"Rotated {rotated} encrypted secret(s). Update VOXELPOD_MASTER_KEY_FILE / "
        "VOXELPOD_MASTER_KEY and restart VoxelPod.\n"
    )
    return 0


async def _reset_password_async(settings: Settings, username: str, new_password: str) -> bool:
    ensure_data_directories(settings.data_dir)
    run_migrations(settings.sync_database_url)
    engine = create_db_engine(settings.database_url)
    try:
        session_factory = create_session_factory(engine)
        async with session_factory() as db:
            updated = await reset_user_password(db, username=username, new_password=new_password)
            if updated:
                audit_service = AuditService(session_factory=session_factory, settings=settings)
                await audit_service.record(
                    category="auth",
                    action="cli.reset_password",
                    outcome="success",
                    actor_type="cli",
                    actor_name="voxelpod-cli",
                    target_type="user",
                    target_label=username,
                    summary=f"Reset password and revoked sessions for '{username}' via CLI",
                    db=db,
                )
            await db.commit()
            return updated
    finally:
        await engine.dispose()


def _cmd_reset_password(args: argparse.Namespace) -> int:
    settings = Settings(data_dir=args.data_dir) if args.data_dir else Settings()
    if args.password_stdin:
        new_password = sys.stdin.readline().rstrip("\r\n")
    else:
        first = getpass.getpass("New password (min. 12 characters): ")
        second = getpass.getpass("Confirm new password: ")
        if first != second:
            sys.stderr.write("Error: Passwords do not match.\n")
            return 1
        new_password = first

    try:
        updated = asyncio.run(_reset_password_async(settings, args.username, new_password))
    except ValueError as exc:
        sys.stderr.write(f"Error: {exc}\n")
        return 1

    if not updated:
        sys.stderr.write(f"Error: User '{args.username}' not found.\n")
        return 1

    sys.stdout.write(f"Password updated for '{args.username}' and all active sessions revoked.\n")
    return 0


async def _disable_mfa_async(
    settings: Settings,
    username: str,
) -> tuple[bool, bool, int, str] | None:
    ensure_data_directories(settings.data_dir)
    run_migrations(settings.sync_database_url)
    engine = create_db_engine(settings.database_url)
    try:
        session_factory = create_session_factory(engine)
        async with session_factory() as db:
            normalized = normalize_username(username)
            result = await db.execute(select(User).where(User.username_normalized == normalized))
            user = result.scalar_one_or_none()
            if user is None:
                return None

            was_enabled, revoked = await disable_user_mfa(db, user, revoke_sessions=True)
            if was_enabled:
                audit_service = AuditService(session_factory=session_factory, settings=settings)
                await audit_service.record(
                    category="security",
                    action="cli.disable_mfa",
                    outcome="success",
                    actor_type="cli",
                    actor_name="voxelpod-cli",
                    target_type="user",
                    target_id=user.id,
                    target_label=user.username,
                    summary=(
                        f"Disabled 2FA and revoked {revoked} session(s) "
                        f"for '{user.username}' via CLI"
                    ),
                    details={"revoked_sessions": revoked},
                    db=db,
                )
            await db.commit()
            return True, was_enabled, revoked, user.username
    finally:
        await engine.dispose()


def _cmd_disable_mfa(args: argparse.Namespace) -> int:
    settings = Settings(data_dir=args.data_dir) if args.data_dir else Settings()
    outcome = asyncio.run(_disable_mfa_async(settings, args.username))
    if outcome is None:
        sys.stderr.write(f"Error: User '{args.username}' not found.\n")
        return 1

    _, was_enabled, revoked, resolved_username = outcome
    if not was_enabled:
        sys.stdout.write(f"Two-factor authentication is not enabled for '{resolved_username}'.\n")
        return 0

    sys.stdout.write(
        f"Disabled two-factor authentication for '{resolved_username}' "
        f"and revoked {revoked} active session(s).\n"
    )
    return 0


def build_parser() -> argparse.ArgumentParser:
    """Create the CLI argument parser."""
    parser = argparse.ArgumentParser(
        prog="voxelpod-cli",
        description="VoxelPod administration and key management CLI.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    gen_parser = subparsers.add_parser("generate-key", help="Generate a 256-bit master key.")
    gen_parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Optional output file path (written with 0600 permissions).",
    )
    gen_parser.add_argument(
        "--force",
        action="store_true",
        help="Overwrite --output if it already exists.",
    )
    gen_parser.set_defaults(func=_cmd_generate_key)

    rot_parser = subparsers.add_parser(
        "rotate-key",
        help="Re-encrypt all database secrets from the old master key to a new master key.",
    )
    rot_parser.add_argument(
        "--data-dir",
        type=Path,
        default=None,
        help="Override VOXELPOD_DATA_DIR.",
    )
    old_group = rot_parser.add_mutually_exclusive_group()
    old_group.add_argument("--old-key-file", type=Path, default=None, help="Old key file path.")
    old_group.add_argument(
        "--old-key-env",
        type=str,
        default=None,
        help="Environment variable name holding the old base64 master key.",
    )
    new_group = rot_parser.add_mutually_exclusive_group(required=True)
    new_group.add_argument("--new-key-file", type=Path, default=None, help="New key file path.")
    new_group.add_argument(
        "--new-key-env",
        type=str,
        default=None,
        help="Environment variable name holding the new base64 master key.",
    )
    rot_parser.set_defaults(func=_cmd_rotate_key)

    rst_parser = subparsers.add_parser(
        "reset-password",
        help="Reset a dashboard user's password and revoke all active sessions.",
    )
    rst_parser.add_argument("username", type=str, help="Username to update.")
    rst_parser.add_argument(
        "--data-dir",
        type=Path,
        default=None,
        help="Override VOXELPOD_DATA_DIR.",
    )
    rst_parser.add_argument(
        "--password-stdin",
        action="store_true",
        help="Read the new password from standard input instead of prompting interactively.",
    )
    rst_parser.set_defaults(func=_cmd_reset_password)

    mfa_parser = subparsers.add_parser(
        "disable-mfa",
        help="Emergency recovery: disable TOTP 2FA for a user and revoke active sessions.",
    )
    mfa_parser.add_argument("username", type=str, help="Username whose 2FA should be disabled.")
    mfa_parser.add_argument(
        "--data-dir",
        type=Path,
        default=None,
        help="Override VOXELPOD_DATA_DIR.",
    )
    mfa_parser.set_defaults(func=_cmd_disable_mfa)

    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint."""
    parser = build_parser()
    args = parser.parse_args(argv)
    handler = args.func
    return int(handler(args))


if __name__ == "__main__":
    raise SystemExit(main())
