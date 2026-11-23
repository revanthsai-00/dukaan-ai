from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    database_url: str = "postgresql+psycopg://dukaan:dukaan_dev_password@localhost:5432/dukaan"
    groq_api_key: str = ""
    groq_model: str = "qwen/qwen3.8-27b"
    frontend_origin: str = "http://localhost:5173"
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

settings = Settings()
