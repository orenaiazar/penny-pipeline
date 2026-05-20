"""Tests for pipeline orchestration — alerts, flows, and schedules."""

from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import pytest

from penny_pipeline.config import Settings
from penny_pipeline.orchestration.alerts import (
    AlertDispatcher,
    AlertPayload,
    AlertType,
    alert_pipeline_failure,
    alert_pipeline_health,
    alert_stop_loss,
    alert_tier_change,
)
from penny_pipeline.orchestration.schedules import (
    eod_cron,
    market_hours_cron,
    pre_market_cron,
)


# ---------------------------------------------------------------------------
# AlertDispatcher
# ---------------------------------------------------------------------------


class TestAlertDispatcher:
    def test_dispatch_no_destinations(self):
        settings = Settings(slack_webhook_url="", discord_webhook_url="")
        dispatcher = AlertDispatcher(settings)
        payload = AlertPayload(
            alert_type=AlertType.PIPELINE_HEALTH,
            title="Test",
            message="hello",
        )
        result = dispatcher.dispatch(payload)
        assert result == []
        dispatcher.close()

    @patch("penny_pipeline.orchestration.alerts.AlertDispatcher._post_webhook")
    def test_dispatch_slack_only(self, mock_post):
        mock_post.return_value = True
        settings = Settings(slack_webhook_url="https://hooks.slack.example/x", discord_webhook_url="")
        dispatcher = AlertDispatcher(settings)
        payload = AlertPayload(
            alert_type=AlertType.TIER_CHANGE,
            title="Tier up",
            message="Ticker went up",
            ticker="ACME",
        )
        result = dispatcher.dispatch(payload)
        assert result == ["slack"]
        mock_post.assert_called_once()
        dispatcher.close()

    @patch("penny_pipeline.orchestration.alerts.AlertDispatcher._post_webhook")
    def test_dispatch_both(self, mock_post):
        mock_post.return_value = True
        settings = Settings(
            slack_webhook_url="https://hooks.slack.example/x",
            discord_webhook_url="https://discord.example/webhook",
        )
        dispatcher = AlertDispatcher(settings)
        payload = AlertPayload(
            alert_type=AlertType.STOP_LOSS,
            title="Stop loss",
            message="hit threshold",
            ticker="XYZ",
            severity="CRITICAL",
            details={"Loss": "15%"},
        )
        result = dispatcher.dispatch(payload)
        assert set(result) == {"slack", "discord"}
        assert mock_post.call_count == 2
        dispatcher.close()

    @patch("penny_pipeline.orchestration.alerts.AlertDispatcher._post_webhook")
    def test_dispatch_webhook_failure(self, mock_post):
        mock_post.return_value = False
        settings = Settings(slack_webhook_url="https://hooks.slack.example/x", discord_webhook_url="")
        dispatcher = AlertDispatcher(settings)
        payload = AlertPayload(alert_type=AlertType.PIPELINE_FAILURE, title="Fail", message="boom")
        result = dispatcher.dispatch(payload)
        assert result == []
        dispatcher.close()


# ---------------------------------------------------------------------------
# Alert helper functions
# ---------------------------------------------------------------------------


class TestAlertHelpers:
    @patch("penny_pipeline.orchestration.alerts.AlertDispatcher._post_webhook", return_value=True)
    def test_alert_tier_change(self, _mock):
        settings = Settings(slack_webhook_url="https://hooks.slack.example/x")
        dispatcher = AlertDispatcher(settings)
        destinations = alert_tier_change(dispatcher, "ACME", "C", "A", 82.5)
        assert "slack" in destinations
        dispatcher.close()

    @patch("penny_pipeline.orchestration.alerts.AlertDispatcher._post_webhook", return_value=True)
    def test_alert_stop_loss(self, _mock):
        settings = Settings(slack_webhook_url="https://hooks.slack.example/x")
        dispatcher = AlertDispatcher(settings)
        destinations = alert_stop_loss(dispatcher, "XYZ", 1.50, 1.20, 20.0)
        assert "slack" in destinations
        dispatcher.close()

    @patch("penny_pipeline.orchestration.alerts.AlertDispatcher._post_webhook", return_value=True)
    def test_alert_pipeline_failure(self, _mock):
        settings = Settings(slack_webhook_url="https://hooks.slack.example/x")
        dispatcher = AlertDispatcher(settings)
        destinations = alert_pipeline_failure(dispatcher, "score-universe", "timeout", 3, 3)
        assert "slack" in destinations
        dispatcher.close()

    @patch("penny_pipeline.orchestration.alerts.AlertDispatcher._post_webhook", return_value=True)
    def test_alert_pipeline_health(self, _mock):
        settings = Settings(discord_webhook_url="https://discord.example/webhook")
        dispatcher = AlertDispatcher(settings)
        destinations = alert_pipeline_health(dispatcher, 50, 2, 1, 45.3)
        assert "discord" in destinations
        dispatcher.close()


# ---------------------------------------------------------------------------
# Schedules
# ---------------------------------------------------------------------------


class TestSchedules:
    def test_market_hours_cron_default(self):
        schedule = market_hours_cron()
        assert schedule.cron == "0 6-17 * * 1-5"
        assert schedule.timezone == "America/New_York"

    def test_market_hours_cron_custom(self):
        settings = Settings(pipeline_start_hour_et=8, pipeline_end_hour_et=16)
        schedule = market_hours_cron(settings)
        assert schedule.cron == "0 8-15 * * 1-5"

    def test_pre_market_cron(self):
        schedule = pre_market_cron()
        assert schedule.cron == "30 5 * * 1-5"
        assert schedule.timezone == "America/New_York"

    def test_eod_cron(self):
        schedule = eod_cron()
        assert schedule.cron == "30 18 * * 1-5"
        assert schedule.timezone == "America/New_York"


# ---------------------------------------------------------------------------
# AlertPayload
# ---------------------------------------------------------------------------


class TestAlertPayload:
    def test_defaults(self):
        payload = AlertPayload(
            alert_type=AlertType.PIPELINE_HEALTH,
            title="Test",
            message="msg",
        )
        assert payload.severity == "INFO"
        assert payload.ticker is None
        assert payload.details == {}
        assert isinstance(payload.timestamp, datetime)
        assert payload.timestamp.tzinfo == timezone.utc

    def test_with_details(self):
        payload = AlertPayload(
            alert_type=AlertType.TIER_CHANGE,
            title="Tier up",
            message="msg",
            ticker="ACME",
            severity="WARNING",
            details={"Score": 85.0, "Tier": "A"},
        )
        assert payload.details["Score"] == 85.0
        assert payload.ticker == "ACME"
