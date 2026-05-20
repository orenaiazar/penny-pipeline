from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    database_url: str = "postgresql://localhost:5432/penny_pipeline"
    edgar_user_agent: str = "PennyPipeline research@example.com"
    edgar_base_url: str = "https://efts.sec.gov/LATEST"
    edgar_rss_url: str = "https://www.sec.gov/cgi-bin/browse-edgar"
    edgar_rate_limit_seconds: float = 0.11

    polygon_api_key: str = ""
    polygon_base_url: str = "https://api.polygon.io"

    scoring_weight_fundamental: float = 0.30
    scoring_weight_technical: float = 0.25
    scoring_weight_catalyst: float = 0.25
    scoring_weight_risk: float = 0.20

    model_config = {"env_prefix": "PENNY_"}
