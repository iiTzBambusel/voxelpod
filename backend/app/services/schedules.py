"""General-purpose server schedule manager backed by APScheduler."""

from __future__ import annotations

import asyncio
import json
import logging
import secrets
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.base import BaseTrigger
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.models.backup import BackupConfig, ServerSchedule
from app.models.server import Server
from app.schemas.backup import (
    ServerScheduleCreateRequest,
    ServerScheduleOut,
    ServerScheduleUpdateRequest,
    _validate_schedule_fields,
)
from app.services.audit import AuditService, sanitize_rcon_command
from app.services.backups import BackupManager
from app.services.resources import HostResourceMonitor
from app.services.server_import import cleanup_expired_imports
from app.services.server_logs import prune_all_servers_mc_logs
from app.services.server_manager import (
    ServerConflictError,
    ServerManager,
    ServerNotFoundError,
)
from app.services.system_logs import SystemLogManager, get_system_log_retention_config
from app.services.updates import UpdateCheckService
from app.services.webhooks import WebhookService

logger = logging.getLogger("voxelpod.schedules")

_WEEKDAY_CRON_NAMES = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


class ScheduleNotFoundError(LookupError):
    """Raised when a requested server schedule does not exist."""


def _decode_days_of_week(schedule: ServerSchedule) -> list[int] | None:
    if schedule.days_of_week_json:
        try:
            raw = json.loads(schedule.days_of_week_json)
            if isinstance(raw, list):
                days = sorted({int(d) for d in raw if 0 <= int(d) <= 6})
                if days:
                    return days
        except (ValueError, TypeError):
            pass
    if schedule.day_of_week is not None and 0 <= schedule.day_of_week <= 6:
        return [int(schedule.day_of_week)]
    return None


def _build_trigger(schedule: ServerSchedule) -> BaseTrigger:
    if schedule.schedule_type == "interval":
        value = int(schedule.interval_value or 1)
        unit = schedule.interval_unit or "hours"
        if unit == "minutes":
            return IntervalTrigger(minutes=value, timezone=UTC)
        if unit == "days":
            return IntervalTrigger(days=value, timezone=UTC)
        return IntervalTrigger(hours=value, timezone=UTC)

    hour_s, minute_s = (schedule.time_of_day or "00:00").split(":", maxsplit=1)
    hour = int(hour_s)
    minute = int(minute_s)

    if schedule.schedule_type == "every_x_days":
        day_step = max(1, int(schedule.interval_value or 1))
        now = datetime.now(UTC)
        candidate = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if candidate <= now:
            candidate += timedelta(days=day_step)
        return IntervalTrigger(days=day_step, start_date=candidate, timezone=UTC)

    if schedule.schedule_type == "weekly":
        days = _decode_days_of_week(schedule) or [0]
        days_expr = ",".join(_WEEKDAY_CRON_NAMES[d] for d in days)
        return CronTrigger(
            day_of_week=days_expr,
            hour=hour,
            minute=minute,
            timezone=UTC,
        )

    return CronTrigger(hour=hour, minute=minute, timezone=UTC)


class ScheduleManager:
    """Manages general ServerSchedule jobs via APScheduler."""

    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        server_manager: ServerManager,
        backup_manager: BackupManager,
        settings: Settings,
        audit_service: AuditService | None = None,
        on_server_logs_pruned: Callable[[str], None] | None = None,
        system_logs: SystemLogManager | None = None,
        webhook_service: WebhookService | None = None,
        host_resources: HostResourceMonitor | None = None,
        update_service: UpdateCheckService | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._server_manager = server_manager
        self._backup_manager = backup_manager
        self._settings = settings
        self._audit_service = audit_service
        self._on_server_logs_pruned = on_server_logs_pruned
        self._system_logs = system_logs
        self._webhook_service = webhook_service
        self._host_resources = host_resources
        self._update_service = update_service
        self._scheduler = AsyncIOScheduler(timezone=UTC)
        self._started = False

    async def start(self) -> None:
        """Start APScheduler and register all enabled ServerSchedule records."""
        if not self._settings.enable_backup_scheduler or self._started:
            return
        self._scheduler.start()
        self._started = True

        if self._audit_service is not None:
            self._scheduler.add_job(
                self._audit_service.prune_old_entries,
                trigger=CronTrigger(hour=3, minute=15, timezone=UTC),
                id="system:audit_prune",
                replace_existing=True,
                coalesce=True,
                max_instances=1,
            )

        self._scheduler.add_job(
            self._prune_expired_imports,
            trigger=CronTrigger(hour=3, minute=30, timezone=UTC),
            id="system:imports_prune",
            replace_existing=True,
            coalesce=True,
            max_instances=1,
        )

        self._scheduler.add_job(
            self._prune_server_mc_logs,
            trigger=CronTrigger(hour=3, minute=45, timezone=UTC),
            id="system:server_logs_prune",
            replace_existing=True,
            coalesce=True,
            max_instances=1,
        )

        if self._webhook_service is not None and self._host_resources is not None:
            self._scheduler.add_job(
                self._check_webhook_resources,
                trigger=IntervalTrigger(
                    seconds=self._settings.webhook_resource_check_interval_seconds,
                    timezone=UTC,
                ),
                id="system:webhook_resources",
                replace_existing=True,
                coalesce=True,
                max_instances=1,
            )

        if self._webhook_service is not None and self._update_service is not None:
            self._scheduler.add_job(
                self._check_webhook_updates,
                trigger=IntervalTrigger(
                    seconds=self._settings.webhook_update_check_interval_seconds,
                    timezone=UTC,
                ),
                id="system:webhook_updates",
                replace_existing=True,
                coalesce=True,
                max_instances=1,
            )

        async with self._session_factory() as db:
            schedules = list(
                (await db.execute(select(ServerSchedule).where(ServerSchedule.enabled.is_(True))))
                .scalars()
                .all()
            )
        for schedule in schedules:
            self._register_job(schedule)

    async def _prune_expired_imports(self) -> None:
        await asyncio.to_thread(
            cleanup_expired_imports,
            self._settings.data_dir,
            self._settings.import_staging_ttl_minutes,
        )

    async def _prune_server_mc_logs(self) -> None:
        await prune_all_servers_mc_logs(
            self._session_factory,
            self._settings.data_dir,
            on_server_pruned=self._on_server_logs_pruned,
        )
        if self._system_logs is not None:
            retention_days, _ = await get_system_log_retention_config(
                self._session_factory,
                self._settings.system_log_retention_days,
            )
            await asyncio.to_thread(self._system_logs.rotate_if_previous_day)
            await asyncio.to_thread(self._system_logs.prune_old_logs, retention_days)

    async def _check_webhook_resources(self) -> None:
        if self._webhook_service is not None and self._host_resources is not None:
            await self._webhook_service.check_and_notify_host_resources(self._host_resources)

    async def _check_webhook_updates(self) -> None:
        if self._webhook_service is not None and self._update_service is not None:
            await self._webhook_service.check_and_notify_update(self._update_service)

    async def shutdown(self) -> None:
        """Shut down APScheduler cleanly without waiting for long jobs."""
        if self._started:
            self._scheduler.shutdown(wait=False)
            self._started = False

    def _job_id(self, schedule_id: str) -> str:
        return f"schedule:{schedule_id}"

    def _register_job(self, schedule: ServerSchedule) -> None:
        if not self._started:
            return
        job_id = self._job_id(schedule.id)
        if not schedule.enabled:
            self._remove_job(schedule.id)
            return
        trigger = _build_trigger(schedule)
        self._scheduler.add_job(
            self.execute_schedule,
            trigger=trigger,
            args=[schedule.id],
            id=job_id,
            replace_existing=True,
            coalesce=True,
            max_instances=1,
            misfire_grace_time=300,
        )

    def _remove_job(self, schedule_id: str) -> None:
        if not self._started:
            return
        job_id = self._job_id(schedule_id)
        if self._scheduler.get_job(job_id) is not None:
            self._scheduler.remove_job(job_id)

    def _get_next_run_at(self, schedule_id: str) -> datetime | None:
        if not self._started:
            return None
        job = self._scheduler.get_job(self._job_id(schedule_id))
        if job is None:
            return None
        next_run = getattr(job, "next_run_time", None)
        return next_run if isinstance(next_run, datetime) else None

    async def remove_server_jobs(self, server_id: str) -> None:
        """Remove all scheduler jobs belonging to a deleted server."""
        if not self._started:
            return
        async with self._session_factory() as db:
            ids = list(
                (
                    await db.execute(
                        select(ServerSchedule.id).where(ServerSchedule.server_id == server_id)
                    )
                )
                .scalars()
                .all()
            )
        for schedule_id in ids:
            self._remove_job(schedule_id)

    async def remove_schedule_jobs(self, schedule_ids: list[str]) -> None:
        """Remove APScheduler jobs for the given schedule IDs."""
        if not self._started:
            return
        for schedule_id in schedule_ids:
            self._remove_job(schedule_id)

    async def _require_server(self, db: AsyncSession, server_id: str) -> Server:
        server = await db.get(Server, server_id)
        if server is None:
            raise ServerNotFoundError(f"Server '{server_id}' not found.")
        return server

    async def _to_out(self, db: AsyncSession, schedule: ServerSchedule) -> ServerScheduleOut:
        config_name: str | None = None
        if schedule.backup_config_id:
            cfg = await db.get(BackupConfig, schedule.backup_config_id)
            if cfg is not None:
                config_name = cfg.name
        out = ServerScheduleOut.model_validate(schedule)
        out.backup_config_name = config_name
        out.days_of_week = _decode_days_of_week(schedule)
        out.next_run_at = self._get_next_run_at(schedule.id)
        return out

    async def list_schedules(self, server_id: str) -> list[ServerScheduleOut]:
        """List all schedules for a server with backup config names and next run times."""
        async with self._session_factory() as db:
            await self._require_server(db, server_id)
            rows = list(
                (
                    await db.execute(
                        select(ServerSchedule)
                        .where(ServerSchedule.server_id == server_id)
                        .order_by(ServerSchedule.created_at.asc())
                    )
                )
                .scalars()
                .all()
            )
            return [await self._to_out(db, row) for row in rows]

    async def create_schedule(
        self,
        server_id: str,
        payload: ServerScheduleCreateRequest,
    ) -> ServerScheduleOut:
        """Create and optionally register a new ServerSchedule."""
        async with self._session_factory() as db:
            await self._require_server(db, server_id)
            if payload.action == "backup_server":
                cfg = await db.get(BackupConfig, payload.backup_config_id or "")
                if cfg is None or cfg.server_id != server_id:
                    raise ServerConflictError(
                        "Selected backup configuration does not belong to this server."
                    )

            schedule = ServerSchedule(
                id=f"sch_{secrets.token_hex(6)}",
                server_id=server_id,
                name=payload.name,
                action=payload.action,
                backup_config_id=(
                    payload.backup_config_id if payload.action == "backup_server" else None
                ),
                custom_command=(
                    payload.custom_command if payload.action == "custom_command" else None
                ),
                schedule_type=payload.schedule_type,
                interval_value=(
                    payload.interval_value
                    if payload.schedule_type in ("interval", "every_x_days")
                    else None
                ),
                interval_unit=(
                    payload.interval_unit if payload.schedule_type == "interval" else None
                ),
                time_of_day=(
                    payload.time_of_day
                    if payload.schedule_type in ("daily", "every_x_days", "weekly")
                    else None
                ),
                day_of_week=(
                    payload.days_of_week[0]
                    if payload.schedule_type == "weekly" and payload.days_of_week
                    else (payload.day_of_week if payload.schedule_type == "weekly" else None)
                ),
                days_of_week_json=(
                    json.dumps(payload.days_of_week)
                    if payload.schedule_type == "weekly" and payload.days_of_week
                    else None
                ),
                enabled=payload.enabled,
                delete_after_execution=payload.delete_after_execution,
            )
            db.add(schedule)
            await db.commit()
            await db.refresh(schedule)
            self._register_job(schedule)
            return await self._to_out(db, schedule)

    async def update_schedule(
        self,
        server_id: str,
        schedule_id: str,
        payload: ServerScheduleUpdateRequest,
    ) -> ServerScheduleOut:
        """Update an existing ServerSchedule and re-sync its APScheduler job."""
        async with self._session_factory() as db:
            await self._require_server(db, server_id)
            schedule = await db.get(ServerSchedule, schedule_id)
            if schedule is None or schedule.server_id != server_id:
                raise ScheduleNotFoundError(f"Schedule '{schedule_id}' not found.")

            new_action = payload.action if payload.action is not None else schedule.action
            new_cfg_id = (
                payload.backup_config_id
                if "backup_config_id" in payload.model_fields_set
                else schedule.backup_config_id
            )
            new_cmd = (
                payload.custom_command
                if "custom_command" in payload.model_fields_set
                else schedule.custom_command
            )
            new_type = (
                payload.schedule_type
                if payload.schedule_type is not None
                else schedule.schedule_type
            )
            new_ival = (
                payload.interval_value
                if "interval_value" in payload.model_fields_set
                else schedule.interval_value
            )
            new_iunit = (
                payload.interval_unit
                if "interval_unit" in payload.model_fields_set
                else schedule.interval_unit
            )
            new_tod = (
                payload.time_of_day
                if "time_of_day" in payload.model_fields_set
                else schedule.time_of_day
            )
            new_dow = (
                payload.day_of_week
                if "day_of_week" in payload.model_fields_set
                else schedule.day_of_week
            )
            new_dows = (
                payload.days_of_week
                if "days_of_week" in payload.model_fields_set
                else _decode_days_of_week(schedule)
            )

            try:
                normalized_days = _validate_schedule_fields(
                    action=new_action,
                    backup_config_id=new_cfg_id,
                    custom_command=new_cmd,
                    schedule_type=new_type,
                    interval_value=new_ival,
                    interval_unit=new_iunit,
                    time_of_day=new_tod,
                    day_of_week=new_dow,
                    days_of_week=new_dows,
                )
            except ValueError as exc:
                raise ServerConflictError(str(exc)) from exc

            if new_action == "backup_server":
                cfg = await db.get(BackupConfig, new_cfg_id or "")
                if cfg is None or cfg.server_id != server_id:
                    raise ServerConflictError(
                        "Selected backup configuration does not belong to this server."
                    )

            if payload.name is not None:
                schedule.name = payload.name
            schedule.action = new_action
            schedule.backup_config_id = new_cfg_id if new_action == "backup_server" else None
            schedule.custom_command = new_cmd if new_action == "custom_command" else None
            schedule.schedule_type = new_type
            schedule.interval_value = new_ival if new_type in ("interval", "every_x_days") else None
            schedule.interval_unit = new_iunit if new_type == "interval" else None
            schedule.time_of_day = (
                new_tod if new_type in ("daily", "every_x_days", "weekly") else None
            )
            if new_type == "weekly" and normalized_days:
                schedule.day_of_week = normalized_days[0]
                schedule.days_of_week_json = json.dumps(normalized_days)
            else:
                schedule.day_of_week = None
                schedule.days_of_week_json = None
            if payload.enabled is not None:
                schedule.enabled = payload.enabled
            if payload.delete_after_execution is not None:
                schedule.delete_after_execution = payload.delete_after_execution

            await db.commit()
            await db.refresh(schedule)
            self._register_job(schedule)
            return await self._to_out(db, schedule)

    async def delete_schedule(self, server_id: str, schedule_id: str) -> None:
        """Delete a ServerSchedule and remove its APScheduler job."""
        async with self._session_factory() as db:
            await self._require_server(db, server_id)
            schedule = await db.get(ServerSchedule, schedule_id)
            if schedule is None or schedule.server_id != server_id:
                raise ScheduleNotFoundError(f"Schedule '{schedule_id}' not found.")
            await db.delete(schedule)
            await db.commit()
        self._remove_job(schedule_id)

    async def execute_schedule(self, schedule_id: str) -> None:
        """Execute a single scheduled server action."""
        async with self._session_factory() as db:
            schedule = await db.get(ServerSchedule, schedule_id)
            if schedule is None or not schedule.enabled:
                return
            server = await db.get(Server, schedule.server_id)
            if server is None:
                self._remove_job(schedule_id)
                return
            action = schedule.action
            schedule_name = schedule.name
            server_id = schedule.server_id
            backup_config_id = schedule.backup_config_id
            custom_command = schedule.custom_command
            delete_after = schedule.delete_after_execution
            runtime_state = server.runtime_state

        status_label = "completed"
        error_msg: str | None = None

        try:
            if action == "start_server":
                if runtime_state in ("running", "starting"):
                    status_label = "skipped"
                    error_msg = "Server is already running."
                else:
                    await self._server_manager.start_server(server_id)
            elif action == "restart_server":
                await self._server_manager.restart_server(server_id)
            elif action == "shutdown_server":
                if runtime_state == "stopped":
                    status_label = "skipped"
                    error_msg = "Server is already stopped."
                else:
                    await self._server_manager.stop_server(server_id)
            elif action == "backup_server":
                if not backup_config_id:
                    status_label = "failed"
                    error_msg = "Backup configuration missing."
                else:
                    result_backup = await self._backup_manager.trigger_backup(
                        server_id,
                        config_id=backup_config_id,
                        trigger="scheduled",
                        wait=True,
                    )
                    if result_backup.status == "failed":
                        status_label = "failed"
                        error_msg = result_backup.error_message or "Scheduled backup failed."
            elif action == "custom_command":
                if not custom_command:
                    status_label = "failed"
                    error_msg = "Custom command is empty."
                else:
                    await self._server_manager.execute_rcon_command(server_id, custom_command)
            else:
                status_label = "failed"
                error_msg = f"Unsupported schedule action '{action}'."
        except ServerConflictError as exc:
            status_label = "skipped"
            error_msg = str(exc)
        except Exception as exc:
            status_label = "failed"
            error_msg = str(exc)
            logger.warning("Scheduled task '%s' failed: %s", schedule_id, exc)

        if self._audit_service is not None:
            details: dict[str, object] = {
                "action": action,
                "status": status_label,
            }
            if custom_command:
                details["command"] = sanitize_rcon_command(custom_command)
            if error_msg:
                details["error"] = error_msg
            await self._audit_service.record(
                category="schedule",
                action="schedule.executed",
                outcome="failure" if status_label == "failed" else "success",
                actor_type="scheduler",
                actor_name="scheduler",
                server_id=server_id,
                target_type="schedule",
                target_id=schedule_id,
                target_label=schedule_name,
                summary=f"Executed schedule '{schedule_name}' ({action}: {status_label})",
                details=details,
            )

        async with self._session_factory() as db:
            schedule = await db.get(ServerSchedule, schedule_id)
            if schedule is None:
                return
            if delete_after:
                await db.delete(schedule)
                await db.commit()
                self._remove_job(schedule_id)
                return
            schedule.last_run_at = datetime.now(UTC)
            schedule.last_status = status_label
            schedule.last_error = error_msg
            await db.commit()
