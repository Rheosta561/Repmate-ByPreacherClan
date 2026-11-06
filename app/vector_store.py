from functools import lru_cache
from typing import Any

from pinecone import Pinecone, ServerlessSpec
from pinecone.errors.exceptions import NotFoundError

from app.schemas import ProfileUpsert
from app.settings import settings


@lru_cache(maxsize=1)
def client() -> Pinecone:
    return Pinecone(api_key=settings.pinecone_api_key.get_secret_value())


@lru_cache(maxsize=1)
def index():
    pinecone = client()
    if not pinecone.has_index(settings.pinecone_index):
        if not settings.pinecone_create_index:
            raise RuntimeError(f"Pinecone index '{settings.pinecone_index}' does not exist")
        pinecone.create_index(
            name=settings.pinecone_index,
            dimension=settings.pinecone_dimension,
            metric="cosine",
            spec=ServerlessSpec(cloud=settings.pinecone_cloud, region=settings.pinecone_region),
        )
    return pinecone.Index(settings.pinecone_index)


def profile_text(profile: ProfileUpsert) -> str:
    """Create one concise semantic chunk per user profile."""
    fields = [
        ("About", profile.about),
        ("Fitness goals", ", ".join(profile.fitness_goals)),
        ("Training ambitions", ", ".join(profile.ambition)),
        ("Exercise genres", ", ".join(profile.exercise_genre)),
        ("Preferred training time", profile.timings or ""),
    ]
    return "\n".join(f"{label}: {value.strip()}" for label, value in fields if value and value.strip())


def embed_text(text: str, input_type: str) -> list[float]:
    """Generate vectors through Pinecone integrated inference; no external embedder is used."""
    response = client().inference.embed(
        model=settings.pinecone_embedding_model,
        inputs=text,
        parameters={
            "input_type": input_type,
            "truncate": "END",
            "dimension": settings.pinecone_dimension,
        },
    )
    vector = response[0]["values"]
    if len(vector) != settings.pinecone_dimension:
        raise ValueError(
            f"Pinecone returned {len(vector)} dimensions; configured index dimension is "
            f"{settings.pinecone_dimension}"
        )
    return vector


def upsert_profile(profile: ProfileUpsert) -> None:
    text = profile_text(profile)
    if not text:
        raise ValueError(f"Profile {profile.user_id} has no text fields to embed")

    vector = embed_text(text, input_type="passage")
    metadata: dict[str, object] = {
        "user_id": profile.user_id,
        "fitness_goals": profile.fitness_goals,
        "ambition": profile.ambition,
        "exercise_genre": profile.exercise_genre,
        "timings": profile.timings or "",
        "gym_id": profile.gym_id or "",
        "active": profile.active,
    }
    index().upsert(
        namespace=settings.pinecone_namespace,
        vectors=[{"id": profile.user_id, "values": vector, "metadata": metadata}],
    )


def delete_profile(user_id: str) -> None:
    try:
        index().delete(ids=[user_id], namespace=settings.pinecone_namespace)
    except NotFoundError as exc:
        # Deleting from a namespace before its first profile has been inserted is idempotent.
        if "namespace not found" not in str(exc).lower():
            raise


def _value(item: Any, name: str, default: Any = None) -> Any:
    if isinstance(item, dict):
        return item.get(name, default)
    return getattr(item, name, default)


def query_vector(query_text: str, top_k: int = 10, namespace: str | None = None) -> list[dict[str, Any]]:
    """Embed plain text with Pinecone and run one cosine vector query (also used by the CLI)."""
    if not query_text.strip():
        raise ValueError("query_text must not be empty")
    vector = embed_text(query_text, input_type="query")
    response = index().query(
        namespace=namespace or settings.pinecone_namespace,
        vector=vector,
        top_k=max(1, min(top_k, 1000)),
        include_metadata=True,
    )
    return [
        {
            "user_id": str(_value(match, "id", "")),
            "similarity": float(_value(match, "score", 0.0) or 0.0),
            "metadata": dict(_value(match, "metadata", {}) or {}),
        }
        for match in (response.matches or [])
    ]


def find_neighbors(
    user_id: str,
    query_text: str,
    limit: int,
    exclude_ids: set[str],
) -> list[dict[str, object]]:
    # Overfetch so server-side relationship exclusions still return a full page.
    candidates = query_vector(query_text, top_k=min(limit + len(exclude_ids) + 1, 1000))
    neighbors = []
    for match in candidates:
        candidate_id = match["user_id"]
        if not candidate_id or candidate_id == user_id or candidate_id in exclude_ids:
            continue
        neighbors.append(match)
        if len(neighbors) == limit:
            break
    return neighbors
