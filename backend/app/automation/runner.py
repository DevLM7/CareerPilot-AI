import asyncio
import hashlib
import json
import logging
import os
from datetime import timedelta
from uuid import uuid4

import httpx
from fastapi import HTTPException
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError

from ..db import SessionLocal
from .browser import BrowserUnavailable
from .models import (
    AutomationControl,
    AutomationLog,
    AutomationRun,
    AutomationSchedule,
    utcnow,
)
from .templates import TEMPLATES
from .timing import next_wall_time

logger = logging.getLogger(__name__)
WAITING = {"queued", "retry_scheduled"}
TERMINAL = {"succeeded", "failed", "cancelled"}
LEASE = timedelta(seconds=45)
ATTEMPT_TIMEOUT = 180


class WorkflowCancelled(RuntimeError):
    pass


class RunContext:
    def __init__(self, run_id: int, lease: str):
        self.run_id = run_id
        self.lease = lease

    def log(self, step: str, message: str, level: str = "info") -> None:
        with SessionLocal() as db:
            db.add(AutomationLog(run_id=self.run_id, step=step, level=level, message=message))
            db.commit()

    def save_results(self, results: dict) -> None:
        with SessionLocal() as db:
            stored = db.execute(update(AutomationRun).where(
                AutomationRun.id == self.run_id, AutomationRun.lease_token == self.lease,
                AutomationRun.cancel_requested.is_(False),
            ).values(result=results)).rowcount
            if not stored:
                raise WorkflowCancelled
            db.commit()

    async def checkpoint(self) -> None:
        while True:
            with SessionLocal() as db:
                run = db.get(AutomationRun, self.run_id)
                control = db.get(AutomationControl, 1)
                if not run or run.cancel_requested or run.lease_token != self.lease or (control and control.emergency_stopped):
                    raise WorkflowCancelled
                if not control or not control.paused:
                    return
            await asyncio.sleep(0.5)


def initialize_control() -> None:
    with SessionLocal() as db:
        if db.get(AutomationControl, 1) is None:
            db.add(AutomationControl(id=1))
            try:
                db.commit()
            except IntegrityError:
                db.rollback()


def enqueue(db, template_id: str, inputs: dict, retry_limit: int = 2, schedule_id: int | None = None):
    key = hashlib.sha256(json.dumps([template_id, inputs], sort_keys=True).encode()).hexdigest()
    existing = db.scalar(select(AutomationRun).where(AutomationRun.active_key == key))
    if existing:
        return existing
    try:
        with db.begin_nested():
            new_run = AutomationRun(
                template_id=template_id, inputs=inputs, active_key=key, retry_limit=retry_limit, schedule_id=schedule_id,
            )
            db.add(new_run)
            db.flush()
            return new_run
    except IntegrityError:
        existing = db.scalar(select(AutomationRun).where(AutomationRun.active_key == key))
        if existing:
            return existing
        raise


def tick_schedules() -> None:
    now = utcnow()
    with SessionLocal() as db:
        control = db.get(AutomationControl, 1)
        if control and (control.paused or control.emergency_stopped):
            return
        has_trigger = select(AutomationRun.id).where(
            AutomationRun.template_id == AutomationSchedule.trigger_on, AutomationRun.status == "succeeded",
            AutomationRun.id > func.coalesce(AutomationSchedule.last_trigger_id, 0),
        ).correlate(AutomationSchedule).exists()
        schedules = db.scalars(select(AutomationSchedule).where(
            AutomationSchedule.enabled.is_(True), AutomationSchedule.next_run_at <= now,
            (AutomationSchedule.trigger_on.is_(None) | has_trigger),
        ).order_by(AutomationSchedule.next_run_at).limit(50)).all()
        for schedule in schedules:
            period = timedelta(minutes=schedule.interval_minutes)
            due = schedule.next_run_at
            fields = {"next_run_at": due + ((now - due) // period + 1) * period}
            if schedule.wall_time:
                fields["next_run_at"] = next_wall_time(now, schedule.wall_time, schedule.timezone, schedule.interval_minutes, due)
            if schedule.trigger_on:
                trigger = db.scalar(select(AutomationRun.id).where(
                    AutomationRun.template_id == schedule.trigger_on, AutomationRun.status == "succeeded",
                    AutomationRun.id > (schedule.last_trigger_id or 0),
                ).order_by(AutomationRun.id.desc()).limit(1))
                if not trigger:
                    continue
                fields.update(next_run_at=now + period, last_trigger_id=trigger)
            acquired = db.execute(update(AutomationSchedule).where(
                AutomationSchedule.id == schedule.id, AutomationSchedule.next_run_at == due,
                AutomationSchedule.enabled.is_(True),
            ).values(**fields)).rowcount
            if acquired:
                enqueue(db, schedule.template_id, schedule.inputs, retry_limit=schedule.retry_limit, schedule_id=schedule.id)
        db.commit()


def claim() -> tuple[int, str] | None:
    with SessionLocal() as db:
        control = db.get(AutomationControl, 1)
        if control and (control.paused or control.emergency_stopped):
            return None
        now = utcnow()
        queued = db.scalars(select(AutomationRun).where(
            AutomationRun.status.in_(WAITING), AutomationRun.cancel_requested.is_(False), AutomationRun.not_before <= now,
        ).order_by(AutomationRun.not_before, AutomationRun.id).limit(10)).all()
        for run in queued:
            lease = str(uuid4())
            acquired = db.execute(update(AutomationRun).where(
                AutomationRun.id == run.id, AutomationRun.status.in_(WAITING), AutomationRun.cancel_requested.is_(False),
            ).values(status="running", attempt=AutomationRun.attempt + 1, started_at=now,
                     lease_token=lease, lease_expires=now + LEASE)).rowcount
            if acquired:
                db.commit()
                return run.id, lease
        return None


def recover() -> None:
    now = utcnow()
    with SessionLocal() as db:
        stranded = db.scalars(select(AutomationRun).where(
            AutomationRun.status == "running", AutomationRun.lease_expires < now,
        ).limit(50)).all()
        for run in stranded:
            if run.cancel_requested:
                status = "cancelled"
            elif run.attempt <= run.retry_limit:
                status = "retry_scheduled"
            else:
                status = "failed"
            terminal = status in TERMINAL
            error = "The previous worker stopped before reporting a result"
            recovered = db.execute(update(AutomationRun).where(
                AutomationRun.id == run.id, AutomationRun.lease_token == run.lease_token,
                AutomationRun.lease_expires < now,
            ).values(status=status, lease_token=None, lease_expires=None, not_before=now,
                     active_key=None if terminal else run.active_key, error=error,
                     finished_at=now if terminal else None)).rowcount
            if recovered:
                db.add(AutomationLog(run_id=run.id, step="recovery", level="warning", message=error))
        db.commit()


async def maintain_lease(context: RunContext, task: asyncio.Task) -> None:
    while True:
        await asyncio.sleep(2)
        with SessionLocal() as db:
            run = db.get(AutomationRun, context.run_id)
            if not run or run.lease_token != context.lease or run.cancel_requested:
                task.cancel()
                return
            db.execute(update(AutomationRun).where(
                AutomationRun.id == context.run_id, AutomationRun.lease_token == context.lease,
            ).values(lease_expires=utcnow() + LEASE))
            db.commit()


def completion_status(run: AutomationRun, requested: str, retry: bool) -> str:
    if run.cancel_requested:
        return "cancelled"
    if retry and run.attempt <= run.retry_limit:
        return "retry_scheduled"
    return requested


def conclude(context: RunContext, status: str, result=None, error=None, retry=False) -> None:
    with SessionLocal() as db:
        run = db.get(AutomationRun, context.run_id)
        if not run or run.lease_token != context.lease:
            return
        status = completion_status(run, status, retry)
        terminal = status in TERMINAL
        now = utcnow()
        fields = {
            "status": status, "result": run.result if result is None else result, "error": error,
            "lease_token": None, "lease_expires": None,
            "active_key": None if terminal else run.active_key, "finished_at": now if terminal else None,
            "not_before": now + timedelta(seconds=min(240, 10 * 2 ** (run.attempt - 1))) if not terminal else now,
        }
        completed = db.execute(update(AutomationRun).where(
            AutomationRun.id == context.run_id, AutomationRun.lease_token == context.lease,
        ).values(**fields)).rowcount
        if completed:
            descriptions = {"succeeded": "Workflow completed", "retry_scheduled": "Retry scheduled", "cancelled": "Workflow cancelled", "failed": "Workflow failed"}
            db.add(AutomationLog(run_id=context.run_id, step="workflow", level="info" if status == "succeeded" else "warning",
                                 message=descriptions[status]))
        db.commit()


async def run_graph(context: RunContext, template_id: str, inputs: dict, previous: dict) -> dict:
    template = TEMPLATES[template_id]
    results = {step.id: previous[step.id] for step in template.steps if step.id in previous}
    pending = {step.id: step for step in template.steps if step.id not in results}

    async def run_step(step):
        await context.checkpoint()
        context.log(step.id, f"Started {step.title.lower()}")
        result = await step.action(context, inputs, results)
        context.log(step.id, f"Completed {step.title.lower()}")
        return result

    while pending:
        ready = [step for step in pending.values() if all(required in results for required in step.depends_on)]
        if not ready:
            raise RuntimeError("Workflow template contains an invalid dependency")
        outcomes = await asyncio.gather(*(run_step(step) for step in ready), return_exceptions=True)
        failure: BaseException | None = None
        for step, outcome in zip(ready, outcomes, strict=True):
            if isinstance(outcome, BaseException):
                context.log(step.id, "Step interrupted", "warning")
                failure = failure or outcome
            else:
                results[step.id] = outcome
                del pending[step.id]
        context.save_results(results)
        if failure:
            raise failure
    return results


async def run_workflow(run_id: int, lease: str) -> None:
    context = RunContext(run_id, lease)
    current = asyncio.current_task()
    assert current is not None
    heartbeat = asyncio.create_task(maintain_lease(context, current))
    try:
        with SessionLocal() as db:
            run = db.get(AutomationRun, run_id)
            if not run or run.lease_token != lease:
                return
            template_id, inputs, previous = run.template_id, run.inputs, run.result or {}
        context.log("workflow", "Worker started the workflow")
        result = await asyncio.wait_for(run_graph(context, template_id, inputs, previous), ATTEMPT_TIMEOUT)
    except WorkflowCancelled:
        conclude(context, "cancelled")
    except asyncio.CancelledError:
        conclude(context, "failed", error="The worker shut down or received a cancellation", retry=True)
        raise
    except (TimeoutError, httpx.TimeoutException, httpx.NetworkError):
        conclude(context, "failed", error="The workflow encountered a temporary connection failure or timeout", retry=True)
    except HTTPException as exc:
        # Connector failures may include remote body text containing private information.
        if exc.status_code >= 500 or exc.status_code == 429:
            conclude(context, "failed", error="The service reported a temporary failure", retry=True)
        else:
            conclude(context, "failed", error=f"The action could not proceed (HTTP {exc.status_code})")
    except BrowserUnavailable as exc:
        conclude(context, "failed", error=str(exc))
    except Exception as exc:  # noqa: BLE001 - worker isolation with redacted diagnostics
        logger.error("Workflow %s encountered %s", run_id, type(exc).__name__)
        conclude(context, "failed", error="The workflow encountered an unexpected error")
    else:
        conclude(context, "succeeded", result=result)
    finally:
        heartbeat.cancel()
        await asyncio.gather(heartbeat, return_exceptions=True)


class Worker:
    def __init__(self) -> None:
        self.loop: asyncio.Task | None = None
        self.active: set[asyncio.Task] = set()

    async def start(self) -> None:
        if self.loop and not self.loop.done():
            return
        initialize_control()
        self.loop = asyncio.create_task(self.serve())

    async def serve(self) -> None:
        try:
            concurrency = max(1, min(8, int(os.getenv("CAREERPILOT_WORKFLOW_CONCURRENCY", "2"))))
        except ValueError:
            concurrency = 2
        while True:
            try:
                recover()
                tick_schedules()
                while len(self.active) < concurrency:
                    work = claim()
                    if not work:
                        break
                    task = asyncio.create_task(run_workflow(*work))
                    self.active.add(task)
                    task.add_done_callback(self.finished)
            except Exception as exc:  # noqa: BLE001 - worker isolation with redacted diagnostics
                logger.error("Workflow scheduler encountered %s", type(exc).__name__)
            await asyncio.sleep(0.75)

    def finished(self, task: asyncio.Task) -> None:
        self.active.discard(task)
        if not task.cancelled() and task.exception():
            logger.error("Workflow worker encountered %s", type(task.exception()).__name__)

    async def stop(self) -> None:
        tasks = [*self.active, self.loop] if self.loop else list(self.active)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self.loop = None


worker = Worker()
start = worker.start
stop = worker.stop
