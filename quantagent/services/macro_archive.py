from __future__ import annotations

import asyncio
import logging
import os
from datetime import timedelta

from quantagent.services.macro_research import refresh_macro
from quantagent.services.macro_sources import moment

logger = logging.getLogger(__name__)
_task: asyncio.Task | None = None


def archive_interval():
    raw = os.getenv('QUANTAGENT_MACRO_ARCHIVE_INTERVAL_SECONDS', '900')
    try:
        seconds = int(raw)
    except ValueError:
        logger.warning('Invalid macro archive interval. Using 900 seconds.')
        return 900
    return 0 if seconds == 0 else max(seconds, 60)


async def archive_once():
    today = moment().date()
    return await refresh_macro(today - timedelta(days=2), today + timedelta(days=7))


async def _archive_loop(interval):
    while True:
        try:
            coverage = await archive_once()
            degraded = [source for source, status in coverage.items() if status in {'partial', 'unavailable'}]
            if degraded:
                logger.debug('Macro archive coverage degraded for %s', ', '.join(degraded))
        except Exception as exc:
            logger.warning('Macro archive cycle failed (%s)', type(exc).__name__)
        await asyncio.sleep(interval)


async def start_macro_archive():
    global _task
    if _task is None and (interval := archive_interval()):
        _task = asyncio.create_task(_archive_loop(interval), name='macro-archive')


async def stop_macro_archive():
    global _task
    if _task is not None:
        _task.cancel()
        await asyncio.gather(_task, return_exceptions=True)
        _task = None
