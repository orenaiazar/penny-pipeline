"""Schedule definitions and Prefect deployment helpers for the daily pipeline."""

from __future__ import annotations

from prefect.client.schemas.schedules import CronSchedule, IntervalSchedule

from penny_pipeline.config import Settings


def market_hours_cron(settings: Settings | None = None) -> CronSchedule:
    """Cron schedule: every hour during market hours (6 AM – 6 PM ET), weekdays only."""
    if settings is None:
        settings = Settings()
    start = settings.pipeline_start_hour_et
    end = settings.pipeline_end_hour_et - 1
    return CronSchedule(
        cron=f"0 {start}-{end} * * 1-5",
        timezone="America/New_York",
    )


def interval_schedule(settings: Settings | None = None) -> IntervalSchedule:
    """Simple interval schedule using configured pipeline_interval_minutes."""
    if settings is None:
        settings = Settings()
    return IntervalSchedule(interval=settings.pipeline_interval_minutes * 60)


def pre_market_cron() -> CronSchedule:
    """Pre-market scan: 5:30 AM ET, weekdays."""
    return CronSchedule(cron="30 5 * * 1-5", timezone="America/New_York")


def eod_cron() -> CronSchedule:
    """End-of-day report: 6:30 PM ET, weekdays."""
    return CronSchedule(cron="30 18 * * 1-5", timezone="America/New_York")
