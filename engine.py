"""Background job engine - batched, concurrent, crash-proof for 500+ calls."""
import os
import asyncio
import logging
from datetime import datetime, timedelta

from models import (
    get_pending_jobs, update_job, get_job, get_call,
    set_kill_switch, get_kill_switch, get_kill_switches,
    recover_stuck_jobs
)

logger = logging.getLogger(__name__)


def is_kill_active(name):
    try:
        return get_kill_switch(name)
    except Exception:
        return False


kill_switches = {}

# Outbound CPS rate limiter honoring OUTBOUND_CPS env (Twilio-safe)
_outbound_lock = asyncio.Lock()
_last_outbound_ts = 0.0


async def _throttle_outbound():
    global _last_outbound_ts
    try:
        cps = float(os.getenv("OUTBOUND_CPS", "500"))
    except ValueError:
        cps = 500
    if cps <= 0:
        return
    min_interval = 1.0 / cps
    async with _outbound_lock:
        now = asyncio.get_event_loop().time()
        wait = _last_outbound_ts + min_interval - now
        if wait > 0:
            await asyncio.sleep(wait)
        _last_outbound_ts = asyncio.get_event_loop().time()


def should_process(job):
    if job.get("retry_count") is None:
        job["retry_count"] = 0
    if job.get("max_retries") is None:
        job["max_retries"] = 3
    if job["retry_count"] >= job["max_retries"]:
        return False
    if job["scheduled_for"]:
        try:
            scheduled = datetime.fromisoformat(job["scheduled_for"])
            if scheduled > datetime.now():
                return False
        except Exception:
            logger.warning(f"Invalid scheduled_for for job {job['id']}: {job['scheduled_for']}")
            return False
    if not is_business_hours():
        if job["retry_count"] == 0:
            try:
                now = datetime.now()
                start_hour = int(os.getenv("BUSINESS_HOURS_START", "0"))
                next_run = now.replace(hour=start_hour, minute=0, second=0, microsecond=0)
                if next_run <= now:
                    next_run = next_run + timedelta(days=1)
                update_job(job["id"], scheduled_for=next_run.isoformat())
                logger.info(f"Job {job['id']} deferred to business hours {next_run}")
            except Exception as e:
                logger.warning(f"Failed to defer job {job['id']}: {e}")
            return False
    return True


def is_business_hours():
    try:
        hour = datetime.now().hour
        start = int(os.getenv("BUSINESS_HOURS_START", "0"))
        end = int(os.getenv("BUSINESS_HOURS_END", "23"))
        return start <= hour <= end
    except Exception:
        return True


def handle_failure(job_id, error_msg):
    job = get_job(job_id)
    if not job:
        return
    retry_count = job.get("retry_count", 0) + 1
    max_retries = job.get("max_retries", 3)
    if retry_count >= max_retries:
        update_job(job_id, status="failed", retry_count=retry_count)
        logger.error(f"Job {job_id} failed permanently after {retry_count} retries: {error_msg[:200]}")
        try:
            import asyncio as _asyncio
            from phonebot_extensions import _emit_job
            _asyncio.create_task(_emit_job(job, "failed", error_message=error_msg, retry_count=retry_count))
        except Exception:
            pass
        return
    delays = {1: 5 * 60, 2: 15 * 60}
    delay = delays.get(retry_count, 60 * 60)
    import random
    jitter = delay * 0.2
    delay = delay + random.uniform(-jitter, jitter)
    scheduled = datetime.now() + timedelta(seconds=delay)
    update_job(job_id, status="pending", retry_count=retry_count, scheduled_for=scheduled.isoformat())
    logger.info(f"Job {job_id} failed, retry {retry_count} in {delay/60:.0f}min: {error_msg[:100]}")
    try:
        import asyncio as _asyncio
        from phonebot_extensions import _emit_job
        _asyncio.create_task(_emit_job(job, "retry", error_message=error_msg, retry_count=retry_count, scheduled_for=scheduled.isoformat()))
    except Exception:
        pass


async def process_queue():
    """Batched, concurrent, crash-proof. Handles 500 concurrent calls."""
    logger.info("Job engine started - concurrent 500 calls, batched, crash-proof")

    try:
        batch_size = int(os.getenv("ENGINE_BATCH_SIZE", "500"))
    except ValueError:
        batch_size = 500
    try:
        tick_delay = float(os.getenv("ENGINE_TICK", "1"))
    except ValueError:
        tick_delay = 1.0

    while True:
        try:
            if is_kill_active("main") or is_kill_active("outbound"):
                await asyncio.sleep(tick_delay)
                continue

            try:
                recover_stuck_jobs(stale_minutes=10)
            except Exception as e:
                logger.error(f"recover_stuck_jobs error: {e}", exc_info=True)

            jobs = None
            # Optional Redis fast path: ids pushed on create_job(). If Redis is
            # disabled/down, or the list is empty, fall back to SQLite polling.
            try:
                from services.queue_backend import pop_batch
                ids = pop_batch(batch_size)
                if ids:
                    jobs = []
                    for jid in ids:
                        try:
                            j = get_job(jid)
                        except Exception:
                            j = None
                        if j and j.get("status") == "pending":
                            jobs.append(j)
            except Exception as e:
                logger.warning(f"Redis queue path failed, using SQLite: {e}")

            if not jobs:
                try:
                    jobs = get_pending_jobs(limit=batch_size)
                except Exception as e:
                    logger.error(f"get_pending_jobs error: {e}", exc_info=True)
                    await asyncio.sleep(tick_delay)
                    continue

            if not jobs:
                await asyncio.sleep(tick_delay)
                continue

            async def process_job(job):
                if is_kill_active("main") or is_kill_active("outbound"):
                    return
                # Licence gate (server-side): outbound calls need `outbound` and must not
                # be inbound-only; SMS needs the `sms` checkbox. Invalid licence => skip.
                try:
                    import license as _lic
                    need = "outbound" if job["type"] in ("call", "both") else "sms"
                    if not _lic.has_feature(need) or (need == "outbound" and _lic.inbound_only()):
                        logger.warning(f"Job {job['id']} skipped: '{need}' not licensed")
                        try:
                            update_job(job["id"], status="failed")
                        except Exception:
                            pass
                        return
                except Exception:
                    return
                if not should_process(job):
                    return
                try:
                    from models import claim_job
                    if not claim_job(job["id"]):
                        return
                except Exception as e:
                    logger.error(f"Failed to claim job {job['id']}: {e}")
                    return

                logger.info(f"Processing job {job['id']}: {job['type']} to {job['phone']}")
                try:
                    if job["type"] in ("call", "both"):
                        await _throttle_outbound()
                        call = await asyncio.to_thread(make_outbound_call, job["phone"])
                        try:
                            create_call(call.sid, job["phone"], direction="outbound")
                        except Exception as e:
                            logger.warning(f"create_call failed for {call.sid}: {e}")
                        try:
                            update_job(job["id"], call_sid=call.sid)
                        except Exception as e:
                            logger.warning(f"update_job call_sid failed {job['id']}: {e}")
                        logger.info(f"  Call initiated: {call.sid} for job {job['id']}")

                    if job["type"] in ("sms", "both"):
                        message = job["message"] or "Hello! This is an automated message."
                        sms = await asyncio.to_thread(send_sms, job["phone"], message)
                        try:
                            update_job(job["id"], sms_sid=sms.sid)
                        except Exception as e:
                            logger.warning(f"update_job sms_sid failed {job['id']}: {e}")
                        logger.info(f"  SMS sent: {sms.sid} for job {job['id']}")

                    try:
                        update_job(job["id"], status="completed")
                    except Exception as e:
                        logger.warning(f"Failed to mark job {job['id']} completed: {e}")
                    # outbound X-Event webhook: <channel>.completed (best-effort, no secrets)
                    try:
                        from phonebot_extensions import _emit_job
                        await _emit_job(job, "completed", call_sid=job.get("call_sid"), sms_sid=job.get("sms_sid"))
                    except Exception as e:
                        logger.warning(f"webhook emit completed failed job {job['id']}: {e}")
                    logger.info(f"Job {job['id']} processed")

                except Exception as e:
                    msg = str(e)
                    if "429" in msg or "Too Many Requests" in msg:
                        logger.warning(f"Twilio throttled for job {job['id']}, backing off 2s")
                        await asyncio.sleep(2)
                    logger.error(f"Job {job['id']} processing error: {e}", exc_info=True)
                    handle_failure(job["id"], msg)

            logger.info(f"Processing {len(jobs)} jobs concurrently")
            await asyncio.gather(*[process_job(job) for job in jobs], return_exceptions=True)
            logger.info(f"Batch of {len(jobs)} jobs processed concurrently")

        except asyncio.CancelledError:
            logger.info("Job engine cancelled")
            raise
        except Exception as e:
            logger.error(f"Queue processor error: {e}", exc_info=True)

        await asyncio.sleep(tick_delay)


def make_outbound_call(phone):
    from services.twilio_service import make_outbound_call as twilio_call
    return twilio_call(phone)


def send_sms(phone, message):
    from services.twilio_service import send_sms as twilio_sms
    return twilio_sms(phone, message)


def create_call(call_sid, phone, direction="inbound"):
    from models import create_call as db_create_call
    return db_create_call(call_sid, phone, direction=direction)
