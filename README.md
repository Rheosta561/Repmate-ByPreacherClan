# RepMate Matcher

FastAPI microservice for low-latency gym-buddy retrieval. Express remains the frontend's only API surface and the source of truth for accounts, profiles, requests, and accepted RepMates.

## How matching works

The browser calls only the existing Express API, `GET /repmate/:userId?page=&limit=`. Express remains authoritative for accounts, profile data, gyms, relationships, and pending requests. It:

1. Loads the requesting user's profile and collects exclusions: the user, accepted RepMates, and both ends of pending requests.
2. Sends the user's semantic profile text and exclusions to `POST /internal/profiles/{user_id}/neighbors`, authenticated with `X-Service-Secret`.
3. The matcher embeds the query text with Pinecone Integrated Inference (`input_type=query`) and asks the dedicated cosine index for nearby profile vectors.
4. The matcher filters excluded IDs and returns ranked user IDs and similarity scores. Express hydrates those IDs from MongoDB, checks exclusions again, applies the existing interaction reranking, and fills any shortfall through the existing Atlas/geo/non-geo fallback.
5. Express returns the existing `{ page, limit, count, profiles }` response. The frontend API and response shape do not depend on the microservice.

Profile create/update/delete writes in Express publish ingestion events to the matcher. The selected queue worker embeds and upserts the profile, or deletes its vector. MongoDB stays the source of truth; Pinecone stores retrieval vectors and compact metadata only.

## Pinecone integrated inference

The service follows Pinecone's integrated-inference workflow: call `Pinecone.inference.embed` on profile text, then upsert the returned vector and compact metadata with the Pinecone SDK. The query path uses the same hosted model with `input_type="query"`, then sends that vector to the index's cosine query API. This avoids sending precomputed embeddings through Express or storing profile text in Pinecone metadata. See Pinecone's [integrated inference example](https://www.pinecone.io/blog/simplifying-vector-embeddings-with-pinecone-integrated-inference/).

- **Index:** `PINECONE_INDEX` (default `repmate-profile-vectors`), a dedicated serverless cosine vector index.
- **Namespace:** `PINECONE_NAMESPACE` (default `profiles-v1`).
- **Model:** `PINECONE_EMBEDDING_MODEL` (default `llama-text-embed-v2`).
- **Dimension:** `PINECONE_DIMENSION` must match the model output (default `768`).
- **Vector ID:** stable Mongo user ID, so a new upsert replaces that user's prior profile vector.
- **Metadata:** user ID, goals, ambitions, exercise genre, preferred time, gym ID, and active state. The semantic text itself is not stored.

Each gym profile becomes one concise semantic text passage and one vector. Pinecone's inference API embeds the supplied passage; it does not automatically split this profile payload into multiple application records. The service intentionally uses one passage per user, so a user's fields are searched together. No vector is sent by Express or stored in MongoDB. The source profile text is not stored in Pinecone metadata.

## API

All routes except `/health` require `X-Service-Secret`, checked in constant time. Do not expose the matcher URL or secret to the browser.

- `GET /health` reports service and queue mode.
- `POST /internal/profiles/ingest` queues `profile.upsert` or `profile.delete` events and returns `202` when accepted.
- `POST /internal/profiles/{user_id}/neighbors` accepts `{ "query_text": "...", "exclude_ids": ["..."], "limit": 20 }` and returns candidate user IDs with cosine scores.

Example upsert event:

```json
{
  "event_id": "profile-<user-id>-<unique-event-id>",
  "event_type": "profile.upsert",
  "profile": {
    "user_id": "<mongo-user-id>",
    "about": "Looking for a consistent strength training partner",
    "fitness_goals": ["strength"],
    "ambition": ["build muscle"],
    "exercise_genre": ["Weight Training"],
    "timings": "Evening",
    "gym_id": "<gym-id>",
    "active": true
  }
}
```

Delete events use `event_type: "profile.delete"` and `user_id`. Express supplies its self/partner/pending-request exclusions, then must recheck them after retrieval because vector data may be stale.

## Test one vector query

After the index exists and has profile vectors, run this from the project directory:

```sh
uv run python -m app.query_vectors "strength training partner who trains in the evening" --top-k 5
```

This uses the same integrated inference model and `query_vector()` function used by the recommendations API. An empty `[]` means the request succeeded but the namespace has no matching profile vectors yet; backfill profiles first.

## Queue configuration and delivery

Set `QUEUE_TYPE` to `RABBITMQ` or `GCP`. Express publishes the same event payload in either mode.

- **RabbitMQ:** durable queue; the consumer acknowledges after vector work succeeds. On errors, messages are requeued. Configure bounded retries and a dead-letter queue in the hosted broker to prevent poison-message loops.
- **GCP Cloud Tasks:** tasks call `/internal/tasks/ingest`. Configure queue retry/backoff and a dedicated task service account/OIDC identity. The shared secret is an additional request check.

The public-to-browser API is always Express. Only the backend and queue delivery call the matcher. `/health` is unauthenticated for health checks; every other route, including the GCP task handler, requires the shared secret. RabbitMQ publishing confirms broker acceptance, and GCP publishing confirms task creation; neither means the Pinecone write has completed. Express currently logs publish failures and continues profile CRUD, so use monitoring and reruns of the idempotent backfill to reconcile missed events until a durable outbox is added.

## Local setup

```sh
cp .env.example .env
# Set SERVICE_SECRET and PINECONE_API_KEY in .env.
docker compose up --build
```

For GCP mode, set the GCP project, queue and handler settings, and provide Application Default Credentials. Prefer workload identity in deployment. The service creates the dedicated vector index at startup when `PINECONE_CREATE_INDEX=true`; provision it separately and set this to `false` if required.

## Backfill and rollout

1. Set the same `REPMATE_MATCHER_SECRET` in Express and `SERVICE_SECRET` here. Set the private matcher URL in `REPMATE_MATCHER_URL` (for local Express use `http://localhost:8000`; inside Docker use the matcher service hostname on the shared network).
2. Start the matcher with the chosen queue and Pinecone credentials.
3. Preview and run `node Scripts/seedRepmateMatcher.js` from the Backend directory. The script queues profile text; Pinecone inference creates each vector.
4. Confirm vectors exist in `profiles-v1` by running the vector query command above.
5. Monitor queue age, Pinecone inference/upsert/query errors, and matcher fallback usage. Keep the Atlas/geo fallback until the namespace is populated.

Backend profile CRUD currently queues text events after writes and logs delivery failures; a durable Mongo outbox should replace this best-effort publish for guaranteed delivery. Pinecone upserts are repeatable by stable user ID, so the backfill can be rerun.
