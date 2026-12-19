from celery import Celery

from app.core.config import get_settings

settings = get_settings()
celery_app = Celery("oriental_medicine", broker=settings.redis_url, backend=settings.redis_url)
celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    result_expires=3600,
    broker_connection_retry_on_startup=True,
    task_routes={
        "app.workers.tasks.process_document_task": {"queue": "core"},
        "app.workers.tasks.ocr_document_task": {"queue": "ocr"},
        "app.workers.tasks.chunk_document_task": {"queue": "core"},
        "app.workers.tasks.embed_document_task": {"queue": "embedding"},
        "app.workers.tasks.hybrid_query_task": {"queue": "embedding"},
    },
)
celery_app.autodiscover_tasks(["app.workers"])
