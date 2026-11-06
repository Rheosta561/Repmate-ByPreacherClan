from abc import ABC, abstractmethod

from app.schemas import IngestionEvent
from app.settings import QueueType, settings


class QueueAdapter(ABC):
    @abstractmethod
    async def publish(self, event: IngestionEvent) -> None: ...

    async def close(self) -> None: ...


class RabbitMQAdapter(QueueAdapter):
    def __init__(self) -> None:
        self.connection = None
        self.channel = None

    async def connect(self) -> None:
        import aio_pika

        if not settings.rabbitmq_url:
            raise RuntimeError("RABBITMQ_URL is required when QUEUE_TYPE=RABBITMQ")
        self.connection = await aio_pika.connect_robust(
            settings.rabbitmq_url.get_secret_value(), client_properties={"connection_name": "repmate-matcher"}
        )
        self.channel = await self.connection.channel()
        await self.channel.declare_queue(settings.rabbitmq_queue, durable=True)
        queue = await self.channel.get_queue(settings.rabbitmq_queue)
        await queue.consume(self._consume)

    async def publish(self, event: IngestionEvent) -> None:
        import aio_pika

        if self.channel is None:
            raise RuntimeError("RabbitMQ adapter is not connected")
        await self.channel.default_exchange.publish(
            aio_pika.Message(
                body=event.model_dump_json().encode(),
                content_type="application/json",
                delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
                message_id=event.event_id,
            ),
            routing_key=settings.rabbitmq_queue,
        )

    async def _consume(self, message) -> None:
        from app.work import process_event

        async with message.process(requeue=True):
            event = IngestionEvent.model_validate_json(message.body)
            await process_event(event)

    async def close(self) -> None:
        if self.connection:
            await self.connection.close()


class GCPTasksAdapter(QueueAdapter):
    def __init__(self) -> None:
        from google.cloud import tasks_v2

        self.client = tasks_v2.CloudTasksClient()
        if not all((settings.gcp_project_id, settings.gcp_task_handler_url)):
            raise RuntimeError("GCP_PROJECT_ID and GCP_TASK_HANDLER_URL are required when QUEUE_TYPE=GCP")
        self.parent = self.client.queue_path(
            settings.gcp_project_id, settings.gcp_location, settings.gcp_queue
        )

    async def publish(self, event: IngestionEvent) -> None:
        from google.cloud import tasks_v2

        task: dict = {
            "http_request": {
                "http_method": tasks_v2.HttpMethod.POST,
                "url": settings.gcp_task_handler_url,
                "headers": {
                    "Content-Type": "application/json",
                    "X-Service-Secret": settings.service_secret.get_secret_value(),
                },
                "body": event.model_dump_json().encode(),
            }
        }
        if settings.gcp_task_service_account:
            task["http_request"]["oidc_token"] = {
                "service_account_email": settings.gcp_task_service_account
            }
        # Cloud Tasks' Python client is synchronous; dispatch it off the event loop.
        import asyncio

        await asyncio.to_thread(self.client.create_task, request={"parent": self.parent, "task": task})


def make_queue() -> QueueAdapter:
    if settings.queue_type == QueueType.RABBITMQ:
        return RabbitMQAdapter()
    return GCPTasksAdapter()
