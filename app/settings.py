from enum import StrEnum

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class QueueType(StrEnum):
    RABBITMQ = "RABBITMQ"
    GCP = "GCP"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_env: str = "local"
    port: int = 8000
    service_secret: SecretStr

    pinecone_api_key: SecretStr
    pinecone_index: str = "repmate-profile-vectors"
    pinecone_namespace: str = "profiles-v1"
    pinecone_embedding_model: str = "llama-text-embed-v2"
    pinecone_dimension: int = 768
    pinecone_cloud: str = "aws"
    pinecone_region: str = "us-east-1"
    pinecone_create_index: bool = True

    queue_type: QueueType = QueueType.RABBITMQ
    rabbitmq_url: SecretStr | None = None
    rabbitmq_queue: str = "repmate-profile-ingestion"

    gcp_project_id: str | None = None
    gcp_location: str = "us-central1"
    gcp_queue: str = "repmate-profile-ingestion"
    gcp_task_handler_url: str | None = None
    gcp_task_service_account: str | None = None

    @field_validator("queue_type", mode="before")
    @classmethod
    def normalize_queue_type(cls, value: object) -> object:
        return value.upper() if isinstance(value, str) else value

settings = Settings()
