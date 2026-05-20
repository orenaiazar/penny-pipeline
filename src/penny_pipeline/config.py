from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    database_url: str = "postgresql://localhost:5432/penny_pipeline"
    edgar_user_agent: str = "PennyPipeline research@example.com"
    edgar_base_url: str = "https://efts.sec.gov/LATEST"
    edgar_rss_url: str = "https://www.sec.gov/cgi-bin/browse-edgar"
    edgar_rate_limit_seconds: float = 0.11

    polygon_api_key: str = ""
    polygon_base_url: str = "https://api.polygon.io"

    ib_host: str = "127.0.0.1"
    ib_port: int = 7497
    ib_client_id: int = 1
    ib_timeout: float = 10.0
    ib_readonly: bool = True

    scoring_weight_fundamental: float = 0.30
    scoring_weight_technical: float = 0.25
    scoring_weight_catalyst: float = 0.25
    scoring_weight_risk: float = 0.20

    slack_webhook_url: str = ""
    discord_webhook_url: str = ""

    pipeline_start_hour_et: int = 6
    pipeline_end_hour_et: int = 18
    pipeline_interval_minutes: int = 60

    max_retry_attempts: int = 3
    retry_delay_seconds: int = 30

    model_config = {"env_prefix": "PENNY_"}
