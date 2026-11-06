import asyncio

from app.schemas import IngestionEvent
from app.vector_store import delete_profile, upsert_profile


async def process_event(event: IngestionEvent) -> None:
    if event.event_type == "profile.upsert":
        if event.profile is None:
            raise ValueError("profile is required for profile.upsert")
        await asyncio.to_thread(upsert_profile, event.profile)
    elif event.event_type == "profile.delete":
        if not event.user_id:
            raise ValueError("user_id is required for profile.delete")
        await asyncio.to_thread(delete_profile, event.user_id)
