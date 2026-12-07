"""Optional APScheduler job: run all agents for every company periodically.

Enabled only when AGENT_SCHEDULE_MINUTES > 0 and the `apscheduler` package is installed.
"""
import logging

from ...config import settings
from ...db import connect
from . import orchestrator

log = logging.getLogger("procurehub.scheduler")
_scheduler = None


def _run_all() -> None:
    conn = connect()
    try:
        for (cid,) in conn.execute("SELECT id FROM companies").fetchall():
            report = orchestrator.run(conn, cid)
            log.info("agents ran for company %s: %s", cid, report)
    finally:
        conn.close()


def start() -> None:
    global _scheduler
    if settings.AGENT_SCHEDULE_MINUTES <= 0:
        return
    try:
        from apscheduler.schedulers.background import BackgroundScheduler
    except ImportError:
        log.warning("AGENT_SCHEDULE_MINUTES is set but apscheduler is not installed; scheduler disabled")
        return
    _scheduler = BackgroundScheduler()
    _scheduler.add_job(_run_all, "interval", minutes=settings.AGENT_SCHEDULE_MINUTES, id="agents")
    _scheduler.start()


def stop() -> None:
    if _scheduler:
        _scheduler.shutdown(wait=False)
