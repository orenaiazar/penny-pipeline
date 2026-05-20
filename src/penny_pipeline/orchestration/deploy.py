"""Register Prefect deployments for all pipeline flows."""

from __future__ import annotations

import logging

from prefect import serve

from penny_pipeline.config import Settings
from penny_pipeline.orchestration.flows import (
    daily_pipeline,
    market_data_only_pipeline,
    scoring_only_pipeline,
)
from penny_pipeline.orchestration.schedules import (
    eod_cron,
    market_hours_cron,
    pre_market_cron,
)

logger = logging.getLogger(__name__)


def create_deployments(settings: Settings | None = None):
    """Create and return Prefect deployment objects."""
    if settings is None:
        settings = Settings()

    hourly_schedule = market_hours_cron(settings)

    daily_dep = daily_pipeline.to_deployment(
        name="daily-pipeline-hourly",
        schedule=hourly_schedule,
        description="Full pipeline: universe refresh → market data → scoring → alerts. "
        "Runs hourly during market hours (6 AM – 6 PM ET), weekdays.",
        tags=["penny-pipeline", "daily"],
    )

    pre_market_dep = market_data_only_pipeline.to_deployment(
        name="pre-market-data-fetch",
        schedule=pre_market_cron(),
        description="Pre-market data collection at 5:30 AM ET.",
        tags=["penny-pipeline", "pre-market"],
    )

    eod_scoring_dep = scoring_only_pipeline.to_deployment(
        name="eod-scoring",
        schedule=eod_cron(),
        description="End-of-day scoring pass at 6:30 PM ET.",
        tags=["penny-pipeline", "eod"],
    )

    return [daily_dep, pre_market_dep, eod_scoring_dep]


def run_server(settings: Settings | None = None):
    """Start the Prefect serve process with all deployments."""
    deployments = create_deployments(settings)
    logger.info("Starting Prefect serve with %d deployments", len(deployments))
    serve(*deployments)


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(name)s %(levelname)s %(message)s",
    )
    run_server()
