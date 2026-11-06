from contextlib import asynccontextmanager
import asyncio
import hmac

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

from app.queueing import RabbitMQAdapter, make_queue
from app.schemas import EnqueueResponse, IngestionEvent, NeighborRequest, NeighborResponse
from app.settings import QueueType, settings
from app.vector_store import find_neighbors, profile_text
from app.work import process_event


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.queue = make_queue()
    if isinstance(app.state.queue, RabbitMQAdapter):
        await app.state.queue.connect()
    yield
    await app.state.queue.close()


app = FastAPI(title="RepMate Matcher", version="0.1.0", lifespan=lifespan)


@app.middleware("http")
async def verify_service_secret(request: Request, call_next):
    if request.url.path != "/health":
        supplied = request.headers.get("x-service-secret", "")
        expected = settings.service_secret.get_secret_value()
        if not supplied or not hmac.compare_digest(supplied, expected):
            return JSONResponse(status_code=401, content={"detail": "Unauthorized service request"})
    return await call_next(request)


@app.get("/health")
async def health():
    return {"status": "ok", "queue_type": settings.queue_type.value}


@app.post("/internal/profiles/ingest", response_model=EnqueueResponse, status_code=202)
async def enqueue_ingestion(event: IngestionEvent, request: Request):
    if event.event_type == "profile.upsert" and event.profile is None:
        raise HTTPException(status_code=422, detail="profile is required for profile.upsert")
    if event.profile and event.event_type == "profile.upsert" and not profile_text(event.profile):
        raise HTTPException(status_code=422, detail="profile needs semantic text for Pinecone embedding")
    if event.event_type == "profile.delete" and not event.user_id:
        raise HTTPException(status_code=422, detail="user_id is required for profile.delete")
    await request.app.state.queue.publish(event)
    return EnqueueResponse(event_id=event.event_id)


@app.post("/internal/tasks/ingest", status_code=204)
async def run_gcp_task(event: IngestionEvent):
    if settings.queue_type != QueueType.GCP:
        raise HTTPException(status_code=404, detail="GCP task handler is disabled")
    try:
        await process_event(event)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return None


@app.post("/internal/profiles/{user_id}/neighbors", response_model=NeighborResponse)
async def get_neighbors(
    user_id: str,
    request: NeighborRequest,
):
    if not request.query_text.strip():
        raise HTTPException(status_code=422, detail="query_text must contain profile text")
    neighbors = await asyncio.to_thread(
        find_neighbors,
        user_id,
        request.query_text,
        request.limit,
        set(request.exclude_ids),
    )
    return NeighborResponse(user_id=user_id, neighbors=neighbors)
