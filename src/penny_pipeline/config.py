from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    database_url: str = "postgresql://localhost:5432/penny_pipeline"
    edgar_user_agent: str = "PennyPipeline research@example.com"
    edgar_base_url: str = "https://efts.sec.gov/LATEST"
    edgar_rss_url: str = "https://www.sec.gov/cgi-bin/browse-edgar"
    edgar_rate_limit_seconds: float = 0.11

    model_config = {"env_prefix": "PENNY_"}
