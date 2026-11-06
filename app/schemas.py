from typing import Literal

from pydantic import BaseModel, Field


class ProfileUpsert(BaseModel):
    user_id: str = Field(min_length=1, max_length=128)
    about: str = ""
    fitness_goals: list[str] = Field(default_factory=list)
    ambition: list[str] = Field(default_factory=list)
    exercise_genre: list[str] = Field(default_factory=list)
    timings: str | None = None
    gym_id: str | None = None
    active: bool = True


class ProfileDelete(BaseModel):
    user_id: str = Field(min_length=1, max_length=128)


class IngestionEvent(BaseModel):
    event_id: str = Field(min_length=1, max_length=128)
    event_type: Literal["profile.upsert", "profile.delete"]
    profile: ProfileUpsert | None = None
    user_id: str | None = None


class EnqueueResponse(BaseModel):
    accepted: bool = True
    event_id: str


class Neighbor(BaseModel):
    user_id: str
    similarity: float
    metadata: dict[str, object] = Field(default_factory=dict)


class NeighborResponse(BaseModel):
    user_id: str
    neighbors: list[Neighbor]


class NeighborRequest(BaseModel):
    query_text: str = Field(min_length=1, max_length=10000)
    exclude_ids: list[str] = Field(default_factory=list)
    limit: int = Field(default=20, ge=1, le=100)
