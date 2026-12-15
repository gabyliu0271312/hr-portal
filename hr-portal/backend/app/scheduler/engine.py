"""APScheduler 引擎封装

职责：
1. 启动 / 停止 AsyncIOScheduler（在 FastAPI lifespan 调用）
2. 维护 jobs 表 → APScheduler 的同步（启动时加载所有 enabled jobs + 业务变更时 reload）
3. run_job_now：手动 + cron 共用入口，统一管理事务、历史落库、异常处理、回写 scheduled_jobs.last_*

cron 触发时也走 run_job_now，handler 不区分触发源。
"""
from __future__ import annotations

import asyncio
import logging
from contextvars import Context
from copy import deepcopy
from datetime import datetime, UTC

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import settings
from app.scheduler.handlers import get_handler
from app.scheduler.models import JobRun, ScheduledJob
from app.scheduler.schedule_parser import ScheduleParseError, parse_schedule


logger = logging.getLogger("scheduler.engine")


class _RequestIsolatedScheduler(AsyncIOScheduler):
    def wakeup(self):
        Context().run(super().wakeup)


class SchedulerEngine:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]):
        self._scheduler: AsyncIOScheduler | None = None
        self._session_factory = session_factory
        self._project_start_slots = asyncio.Semaphore(2)

    # ===== 生命周期 =====

    async def start(self) -> None:
        if self._scheduler is not None:
            return
        self._scheduler = _RequestIsolatedScheduler(timezone="Asia/Shanghai")
        self._scheduler.start()
        await self._ensure_internal_jobs()
        await self.reload_all_jobs()
        await self.recover_project_starts()
        logger.info("[scheduler] started")

    async def shutdown(self) -> None:
        if self._scheduler is None:
            return
        self._scheduler.shutdown(wait=False)
        self._scheduler = None
        logger.info("[scheduler] shutdown")

    # ===== Job 注册 =====

    def _job_key(self, job_id: int) -> str:
        return f"job-{job_id}"

    async def _ensure_internal_jobs(self) -> None:
        """确保系统级轮询任务有持久化定义。"""
        async with self._session_factory() as db:
            for kind, payload in (
                ("quality_queue", {}),
                ("cost_center_notification_queue", {"batch_size": 20}),
                ("performance_result_opening", {}),
                ("performance_reconsideration", {}),
                ("performance_lifecycle_notices", {"batch_size": 50}),
                ("performance_comparison", {"batch_size": 20}),
                ("performance_cycle_lifecycle", {}),
                ("performance_start_recovery", {}),
                ("performance_employment_sync", {}),
                ("people_avatar_refresh", {}),
                ("performance_okr_metadata", {}),
                ("performance_feishu_directory", {}),
            ):
                if kind == "performance_okr_metadata" and settings.PERFORMANCE_OKR_PROVIDER.strip().lower() != "feishu":
                    continue
                if kind == "performance_feishu_directory" and not settings.PERFORMANCE_FEISHU_ENABLED:
                    continue
                cron = {
                    "performance_feishu_directory": "17 */6 * * *",
                    "people_avatar_refresh": "*/2 * * * *",
                    "performance_cycle_lifecycle": "*/5 * * * *",
                    "performance_employment_sync": "0 9 * * *",
                }.get(kind, "* * * * *")
                statement = pg_insert(ScheduledJob).values(
                    kind=kind, business_id=0, cron=cron,
                    payload=payload, enabled=True,
                ).on_conflict_do_nothing(index_elements=["kind", "business_id"])
                await db.execute(statement)
            await db.commit()
    async def reload_all_jobs(self) -> int:
        """从 DB 重新加载所有 enabled jobs 到 APScheduler。

        - 已存在的 job 会被 remove 后重新 add，cron 变更生效
        - disabled / 解析失败的 job 不注册（但保留 DB 行）
        - 返回成功注册的 job 数量
        """
        if self._scheduler is None:
            return 0

        async with self._session_factory() as db:
            jobs = (await db.execute(select(ScheduledJob))).scalars().all()

        # 先清空所有任务
        for j in self._scheduler.get_jobs():
            j.remove()

        registered = 0
        for job in jobs:
            if await self._register_one(job):
                registered += 1
        logger.info("[scheduler] reloaded %d jobs", registered)
        return registered

    async def reload_job(self, job_id: int) -> bool:
        """单 job 热加载（业务 CRUD 后调用）。"""
        if self._scheduler is None:
            return False
        async with self._session_factory() as db:
            job = await db.get(ScheduledJob, job_id)
        if job is None:
            return False
        # 清掉旧的
        existing = self._scheduler.get_job(self._job_key(job_id))
        if existing:
            existing.remove()
        return await self._register_one(job)

    async def _register_one(self, job: ScheduledJob) -> bool:
        if not job.enabled:
            return False
        try:
            trigger = parse_schedule(job.cron)
        except ScheduleParseError as e:
            logger.warning("[scheduler] job %d cron 解析失败: %s", job.id, e)
            return False
        if trigger is None:
            # 手动触发，不注册到 cron
            return False

        self._scheduler.add_job(
            self._cron_trigger_callback,
            trigger=trigger,
            id=self._job_key(job.id),
            args=[job.id],
            replace_existing=True,
            misfire_grace_time=600,
            coalesce=True,
        )
        logger.info("[scheduler] job %d (%s) registered: %s", job.id, job.kind, job.cron)
        return True

    async def _cron_trigger_callback(self, job_id: int) -> None:
        """APScheduler 的回调入口；走通用 run_job_now"""
        try:
            await self.run_job_now(job_id, triggered_by="cron")
        except Exception:
            # run_job_now 内部已记录到 job_runs；这里防止异常冒泡到 APScheduler 杀线程
            logger.exception("[scheduler] cron run failed for job %d", job_id)

    # ===== 统一执行入口（手动 + cron 共用）=====

    async def recover_project_starts(self) -> int:
        from app.performance.models import PerformanceProject, PROJECT_STATUS_STARTING
        terminal = select(JobRun.id).where(JobRun.job_id == ScheduledJob.id, JobRun.status.in_(["failed", "success"])).exists()
        async with self._session_factory() as db:
            ids = list((await db.execute(select(ScheduledJob.id).join(
                PerformanceProject, PerformanceProject.id == ScheduledJob.business_id,
            ).where(ScheduledJob.kind == "performance_project_start", ScheduledJob.enabled.is_(True),
                    PerformanceProject.status == PROJECT_STATUS_STARTING,
                    (ScheduledJob.last_status.is_(None) | (ScheduledJob.last_status == "running")), ~terminal))).scalars())
        for job_id in ids:
            self.trigger_job_soon(job_id)
        return len(ids)

    async def _run_project_start(self, job_id: int, triggered_by: str) -> JobRun | None:
        async with self._project_start_slots:
            return await self._run_project_start_locked(job_id, triggered_by)

    async def _run_project_start_locked(self, job_id: int, triggered_by: str) -> JobRun | None:
        import hashlib
        from app.performance.models import PerformanceProject, PROJECT_STATUS_STARTING
        lock_key = int.from_bytes(hashlib.blake2b(f"performance_project_start:{job_id}".encode(), digest_size=8).digest(), "big", signed=True)
        async with self._session_factory() as lock_db:
            if not await lock_db.scalar(select(func.pg_try_advisory_xact_lock(lock_key))):
                return None
            try:
                job = await lock_db.get(ScheduledJob, job_id)
                if job is None or not job.enabled or job.last_status in {"failed", "success"}:
                    return None
                terminal = await lock_db.scalar(select(JobRun.id).where(JobRun.job_id == job_id, JobRun.status.in_(["failed", "success"])).limit(1))
                project = await lock_db.get(PerformanceProject, job.business_id)
                if terminal or project is None or project.status != PROJECT_STATUS_STARTING:
                    return None
                run = await self._execute_job(job_id, triggered_by)
                switch = (job.payload or {}).get("identity_switch")
                if switch and run is not None and run.status == "success":
                    from app.identity_switch.service import SwitchCall
                    from app.identity_switch.notifications import finalize_operation
                    try:
                        await finalize_operation(SwitchCall(**switch), session_factory=self._session_factory)
                    except Exception:
                        logger.exception("[scheduler] project startup notification finalization failed: job=%s", job_id)
                return run
            finally:
                await lock_db.rollback()

    def trigger_job_soon(self, job_id: int, *, require_running: bool = False) -> None:
        if self._scheduler is None:
            if require_running:
                raise RuntimeError("SchedulerEngine is not running")
            return
        self._scheduler.add_job(self._cron_trigger_callback, trigger="date", args=[job_id],
            id=f"immediate-{job_id}", replace_existing=True, misfire_grace_time=600)

    async def _run_reminder_batch(self, job_id: int, triggered_by: str) -> JobRun | None:
        from app.performance.batch_reminders import KIND, LOCK_KEY, prepare_next
        # Hold a dedicated transaction lock across the separate dispatch commits.
        async with self._session_factory() as lock_db:
            connection = await lock_db.connection()
            claimed = await connection.scalar(select(func.pg_try_advisory_xact_lock(LOCK_KEY)))
            if not claimed:
                return None
            try:
                for _ in range(10):
                    async with self._session_factory() as db:
                        job = await db.scalar(select(ScheduledJob).where(ScheduledJob.id == job_id).with_for_update())
                        if job is None or not job.enabled or job.kind != KIND:
                            return None
                        run = JobRun(job_id=job.id, kind=KIND, business_id=job.business_id,
                            status="running", triggered_by=triggered_by, payload_snapshot=deepcopy(job.payload))
                        db.add(run)
                        await db.flush()
                        run_id = run.id
                        try:
                            ready = await prepare_next(job, db, run_id)
                            await db.commit()
                            await db.refresh(job)
                            await db.refresh(run)
                            rows, message = await get_handler(KIND)(job, db, triggered_by) if ready else (0, job.payload.get("state", "queued"))
                            run.status, run.rows, run.message = "success", rows, message
                            run.finished_at = datetime.now(UTC)
                            job.last_run_at, job.last_status, job.last_message = run.finished_at, run.status, message
                            enabled = job.enabled
                            await db.commit()
                        except Exception as exc:
                            await db.rollback()
                            job = await db.get(ScheduledJob, job_id)
                            run = await db.get(JobRun, run_id)
                            if job is not None:
                                state = deepcopy(job.payload)
                                for item in state.pop("dispatch", []):
                                    state.setdefault("outcomes", []).append({**item, "status": "unknown"})
                                state["state"] = "queued"
                                job.payload = state
                                job.last_status, job.last_message = "failed", str(exc)[:1000]
                            if run is None:
                                run = JobRun(job_id=job_id, kind=KIND, status="failed", triggered_by=triggered_by)
                                db.add(run)
                            run.status, run.message, run.finished_at = "failed", str(exc)[:1000], datetime.now(UTC)
                            await db.commit()
                            return run
                        if not enabled:
                            return run
                return run
            finally:
                await lock_db.rollback()

    async def run_job_now(self, job_id: int, triggered_by: str) -> JobRun | None:
        """同步执行一次 job：
        - 拿到 job 定义
        - 创建 job_runs 行（status=running）
        - 调 handler；成功记 success/rows/message，失败记 failed/message
        - 回写 scheduled_jobs.last_run_at / last_status / last_message
        - 返回最终的 JobRun（已持久化）
        """
        async with self._session_factory() as probe_db:
            kind = await probe_db.scalar(select(ScheduledJob.kind).where(ScheduledJob.id == job_id))
        if kind == "performance_reminder_batch":
            return await self._run_reminder_batch(job_id, triggered_by)
        if kind == "performance_project_start":
            return await self._run_project_start(job_id, triggered_by)
        return await self._execute_job(job_id, triggered_by)

    async def _execute_job(self, job_id: int, triggered_by: str) -> JobRun | None:
        async with self._session_factory() as db:
            job = await db.get(ScheduledJob, job_id)
            if job is None:
                raise RuntimeError(f"ScheduledJob {job_id} 不存在")

            run = JobRun(
                job_id=job.id,
                kind=job.kind,
                business_id=job.business_id,
                status="running",
                triggered_by=triggered_by,
                payload_snapshot=deepcopy(job.payload) if job.payload else None,
            )
            db.add(run)
            await db.flush()
            started_run_id = run.id

            try:
                handler = get_handler(job.kind)
                if job.kind == "performance_comparison":
                    from app.performance.comparison_notification_service import CLAIM_INFO_KEY, claim_notifications

                    run_id = run.id
                    claimed_ids = await claim_notifications(db, run_id, batch_size=int((job.payload or {}).get("batch_size", 20)))
                    await db.commit()
                    await db.refresh(job)
                    await db.refresh(run)
                    db.info[CLAIM_INFO_KEY] = {"job_id": job.id, "run_id": run_id, "ids": claimed_ids}
                if job.kind == "performance_lifecycle_notices":
                    from app.performance.lifecycle_notifications import CLAIM_INFO_KEY, claim_notifications
                    from app.performance.notification_schedule import collect_due_notifications
                    from app.performance.notification_people import collect_daily_member_changes, collect_key_work_notices, collect_late_feedback_notices, collect_leaver_notices
                    from app.performance.notification_results import collect_calibration_notices

                    if not job.enabled or job.business_id != 0:
                        await db.rollback()
                        return None
                    now, run_id = datetime.now(UTC), run.id
                    await collect_due_notifications(db, now, enabled_since=job.created_at)
                    await collect_daily_member_changes(db, now, enabled_since=job.created_at)
                    await collect_key_work_notices(db, now, enabled_since=job.created_at)
                    await collect_leaver_notices(db, now, enabled_since=job.created_at)
                    await collect_calibration_notices(db, now)
                    await collect_late_feedback_notices(db, now)
                    claimed_ids = await claim_notifications(db, run_id, now, batch_size=int((job.payload or {}).get("batch_size", 50)))
                    await db.commit()
                    await db.refresh(job)
                    await db.refresh(run)
                    db.info[CLAIM_INFO_KEY] = {"job_id": job.id, "run_id": run_id, "ids": claimed_ids}
                rows, message = await handler(job, db, triggered_by)
                run.finished_at = datetime.now(UTC)
                run.status = "success"
                run.rows = rows
                run.message = message
                job.last_run_at = run.finished_at
                job.last_status = "success"
                job.last_message = message
                await db.commit()
                logger.info(
                    "[scheduler] job %d (%s) success: %d rows",
                    job.id, job.kind, rows,
                )
                # 发布标准调度事件（success），供自动化规则引擎消费
                if job.kind != "data_compare":
                    await self._publish_job_events(job_id, job.kind, run.id, "success", rows, message, db)
            except Exception as e:
                await db.rollback()
                # 重新建一个 session 写失败历史（前一个事务已 rollback）
                async with self._session_factory() as db2:
                    job2 = await db2.get(ScheduledJob, job_id)
                    run2 = await db2.get(JobRun, started_run_id) if job2 and job2.kind in {"performance_comparison", "performance_lifecycle_notices"} else None
                    if run2 is None:
                        run2 = JobRun(
                            job_id=job_id,
                            kind=job2.kind if job2 else "unknown",
                            business_id=job2.business_id if job2 else None,
                            triggered_by=triggered_by,
                            payload_snapshot=deepcopy(job2.payload) if job2 and job2.payload else None,
                        )
                        db2.add(run2)
                    run2.status = "failed"
                    run2.finished_at = datetime.now(UTC)
                    run2.message = str(e)[:1000]
                    if job2:
                        job2.last_run_at = run2.finished_at
                        job2.last_status = "failed"
                        job2.last_message = str(e)[:1000]
                        if job2.kind == "performance_project_start":
                            job2.enabled = False
                        if job2.kind == "datasource_sync":
                            from app.datasources.models import DataSource

                            datasource = await db2.get(DataSource, job2.business_id)
                            if datasource:
                                datasource.last_sync_at = run2.finished_at
                                datasource.last_status = "failed"
                                datasource.last_rows = 0
                                datasource.last_message = str(e)[:1000]
                    await db2.commit()
                    logger.exception("[scheduler] job %d (%s) failed", job_id, run2.kind)
                    # 发布标准调度事件（failed）
                    if run2.kind != "data_compare":
                        await self._publish_job_events(job_id, run2.kind, run2.id, "failed", 0, str(e)[:500], db2)
                    return run2

            await db.refresh(run)
            return run


    async def _publish_job_events(
        self,
        job_id: int,
        kind: str,
        run_id: int,
        status: str,
        rows: int,
        message: str,
        db,
    ) -> None:
        """发布标准调度事件到自动化规则引擎。

        Scheduler 自身不直接发飞书消息；通过事件让自动化引擎决定动作。
        """
        if kind in {"people_avatar_refresh", "performance_feishu_directory", "performance_okr_metadata"}:
            return
        try:
            from app.automation.events import AutomationEvent, publish_event

            # 通用 scheduled_job_* 事件
            finished_trigger = f"scheduled_job_{status}"
            async with self._session_factory() as new_db:
                await publish_event(
                    AutomationEvent(
                        trigger_type=finished_trigger,
                        biz_type="scheduler",
                        biz_id=str(job_id),
                        payload={
                            "job_id": job_id,
                            "kind": kind,
                            "run_id": run_id,
                            "status": status,
                            "rows": rows,
                            "message": message,
                        },
                    ),
                    new_db,
                )
                # 也发布 scheduled_job_finished（无论成功失败）
                await publish_event(
                    AutomationEvent(
                        trigger_type="scheduled_job_finished",
                        biz_type="scheduler",
                        biz_id=str(job_id),
                        payload={
                            "job_id": job_id,
                            "kind": kind,
                            "run_id": run_id,
                            "status": status,
                            "rows": rows,
                            "message": message,
                        },
                    ),
                    new_db,
                )
        except Exception:
            logger.exception("[scheduler] 发布事件失败 job_id=%d", job_id)


# ===== 单例 =====

_engine: SchedulerEngine | None = None


def get_engine() -> SchedulerEngine:
    if _engine is None:
        raise RuntimeError("SchedulerEngine 未初始化（应在 FastAPI lifespan 中调用 init_engine）")
    return _engine


def init_engine(session_factory: async_sessionmaker[AsyncSession]) -> SchedulerEngine:
    global _engine
    if _engine is None:
        _engine = SchedulerEngine(session_factory)
    return _engine
