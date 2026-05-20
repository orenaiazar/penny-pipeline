"""Alert dispatcher — sends notifications to Slack and Discord webhooks."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum

import httpx

from penny_pipeline.config import Settings

logger = logging.getLogger(__name__)


class AlertType(Enum):
    TIER_CHANGE = "tier_change"
    CATALYST_TRIGGER = "catalyst_trigger"
    STOP_LOSS = "stop_loss"
    RED_FLAG = "red_flag"
    PIPELINE_FAILURE = "pipeline_failure"
    PIPELINE_HEALTH = "pipeline_health"


@dataclass
class AlertPayload:
    alert_type: AlertType
    title: str
    message: str
    ticker: str | None = None
    severity: str = "INFO"
    details: dict[str, str | int | float] = field(default_factory=dict)
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


class AlertDispatcher:
    """Sends alert payloads to configured webhook destinations."""

    def __init__(self, settings: Settings | None = None):
        self.settings = settings or Settings()
        self._client = httpx.Client(timeout=10.0)

    def dispatch(self, payload: AlertPayload) -> list[str]:
        """Send alert to all configured destinations. Returns list of destinations reached."""
        destinations: list[str] = []

        if self.settings.slack_webhook_url:
            if self._send_slack(payload):
                destinations.append("slack")

        if self.settings.discord_webhook_url:
            if self._send_discord(payload):
                destinations.append("discord")

        if not destinations:
            logger.warning("No webhook destinations configured; alert not sent: %s", payload.title)

        return destinations

    def _send_slack(self, payload: AlertPayload) -> bool:
        icon = _severity_icon(payload.severity)
        blocks = [
            {
                "type": "header",
                "text": {"type": "plain_text", "text": f"{icon} {payload.title}"},
            },
            {
                "type": "section",
                "text": {"type": "mrkdwn", "text": payload.message},
            },
        ]

        if payload.details:
            detail_lines = "\n".join(f"*{k}:* {v}" for k, v in payload.details.items())
            blocks.append(
                {"type": "section", "text": {"type": "mrkdwn", "text": detail_lines}}
            )

        blocks.append(
            {
                "type": "context",
                "elements": [
                    {
                        "type": "mrkdwn",
                        "text": f"Penny Pipeline | {payload.timestamp.strftime('%Y-%m-%d %H:%M UTC')}",
                    }
                ],
            }
        )

        body = {"blocks": blocks}
        if payload.ticker:
            body["text"] = f"[{payload.ticker}] {payload.title}"
        else:
            body["text"] = payload.title

        return self._post_webhook(self.settings.slack_webhook_url, body, "Slack")

    def _send_discord(self, payload: AlertPayload) -> bool:
        color = _severity_color(payload.severity)
        embed = {
            "title": payload.title,
            "description": payload.message,
            "color": color,
            "timestamp": payload.timestamp.isoformat(),
            "footer": {"text": "Penny Pipeline"},
        }

        if payload.ticker:
            embed["author"] = {"name": payload.ticker}

        if payload.details:
            embed["fields"] = [
                {"name": k, "value": str(v), "inline": True}
                for k, v in payload.details.items()
            ]

        body = {"embeds": [embed]}
        return self._post_webhook(self.settings.discord_webhook_url, body, "Discord")

    def _post_webhook(self, url: str, body: dict, name: str) -> bool:
        try:
            resp = self._client.post(
                url,
                content=json.dumps(body),
                headers={"Content-Type": "application/json"},
            )
            resp.raise_for_status()
            logger.info("Alert sent to %s: %s", name, body.get("text", ""))
            return True
        except httpx.HTTPError as exc:
            logger.error("Failed to send alert to %s: %s", name, exc)
            return False

    def close(self) -> None:
        self._client.close()


def _severity_icon(severity: str) -> str:
    return {
        "CRITICAL": "⚠️",
        "WARNING": "⚠",
        "INFO": "ℹ️",
    }.get(severity.upper(), "ℹ️")


def _severity_color(severity: str) -> int:
    return {
        "CRITICAL": 0xFF0000,
        "WARNING": 0xFFA500,
        "INFO": 0x3498DB,
    }.get(severity.upper(), 0x3498DB)


def alert_tier_change(
    dispatcher: AlertDispatcher,
    ticker: str,
    old_tier: str,
    new_tier: str,
    composite_score: float,
) -> list[str]:
    direction = "upgraded" if new_tier < old_tier else "downgraded"
    payload = AlertPayload(
        alert_type=AlertType.TIER_CHANGE,
        title=f"Tier Change: {ticker} {direction} {old_tier} → {new_tier}",
        message=f"*{ticker}* has been {direction} from Tier {old_tier} to Tier {new_tier}.",
        ticker=ticker,
        severity="WARNING" if direction == "downgraded" else "INFO",
        details={
            "Previous Tier": old_tier,
            "New Tier": new_tier,
            "Composite Score": round(composite_score, 1),
        },
    )
    return dispatcher.dispatch(payload)


def alert_stop_loss(
    dispatcher: AlertDispatcher,
    ticker: str,
    entry_price: float,
    current_price: float,
    loss_pct: float,
) -> list[str]:
    payload = AlertPayload(
        alert_type=AlertType.STOP_LOSS,
        title=f"Stop-Loss Triggered: {ticker}",
        message=f"*{ticker}* hit stop-loss threshold at {loss_pct:.1f}% loss.",
        ticker=ticker,
        severity="CRITICAL",
        details={
            "Entry Price": f"${entry_price:.4f}",
            "Current Price": f"${current_price:.4f}",
            "Loss": f"{loss_pct:.1f}%",
        },
    )
    return dispatcher.dispatch(payload)


def alert_pipeline_failure(
    dispatcher: AlertDispatcher,
    stage: str,
    error: str,
    attempt: int,
    max_attempts: int,
) -> list[str]:
    payload = AlertPayload(
        alert_type=AlertType.PIPELINE_FAILURE,
        title=f"Pipeline Failure: {stage}",
        message=f"Stage *{stage}* failed on attempt {attempt}/{max_attempts}.\n```{error}```",
        severity="CRITICAL" if attempt >= max_attempts else "WARNING",
        details={
            "Stage": stage,
            "Attempt": f"{attempt}/{max_attempts}",
        },
    )
    return dispatcher.dispatch(payload)


def alert_pipeline_health(
    dispatcher: AlertDispatcher,
    stocks_scored: int,
    flags_raised: int,
    tier_changes: int,
    duration_seconds: float,
) -> list[str]:
    payload = AlertPayload(
        alert_type=AlertType.PIPELINE_HEALTH,
        title="Daily Pipeline Complete",
        message="Pipeline run finished successfully.",
        severity="INFO",
        details={
            "Stocks Scored": stocks_scored,
            "Red Flags": flags_raised,
            "Tier Changes": tier_changes,
            "Duration": f"{duration_seconds:.1f}s",
        },
    )
    return dispatcher.dispatch(payload)
