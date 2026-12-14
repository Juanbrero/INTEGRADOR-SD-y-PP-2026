"""Split a candidate's proof-of-work search into RabbitMQ tasks."""

import logging
import math
import os
import sys
import time
from pathlib import Path

import pika
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from mining_protocol import MAX_NONCE, TASKS_QUEUE, canonical_json

logger = logging.getLogger(__name__)
app = FastAPI(title="TRP - Gestor Split")

RABBITMQ_URL = os.getenv("RABBITMQ_URL", "amqp://guest:guest@localhost:5672")
NUM_CHUNKS = int(os.getenv("NUM_CHUNKS", "8"))
NONCES_PER_CHUNK = int(os.getenv("NONCES_PER_CHUNK", "131072"))
if not 1 <= NUM_CHUNKS <= 1024 or not 1 <= NONCES_PER_CHUNK <= (MAX_NONCE + 1) // NUM_CHUNKS:
    raise ValueError("Configuración inválida del rango de minería")
SEARCH_WINDOW = NUM_CHUNKS * NONCES_PER_CHUNK
FRAGMENT_PERCENT = int(os.getenv("TRP_FRAGMENT_PERCENT") or "0")
if not 0 <= FRAGMENT_PERCENT <= 50:
    raise ValueError("TRP_FRAGMENT_PERCENT debe estar entre 1 y 50, o quedar vacío")
FRAGMENT_SIZE = math.ceil(SEARCH_WINDOW * FRAGMENT_PERCENT / 100) if FRAGMENT_PERCENT else NONCES_PER_CHUNK


class Candidate(BaseModel):
    candidate_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    digest: str = Field(pattern=r"^[a-f0-9]{64}$")
    difficulty_prefix: str = Field(pattern=r"^0{1,8}$")
    deadline: float = Field(allow_inf_nan=False)


def tasks_for(candidate):
    common = candidate.model_dump()
    for start in range(0, SEARCH_WINDOW, FRAGMENT_SIZE):
        yield dict(common, start_nonce=start, end_nonce=min(start + FRAGMENT_SIZE, SEARCH_WINDOW) - 1)


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/status")
def status():
    result = dict(fragment_percent=FRAGMENT_PERCENT or (100 / NUM_CHUNKS),
                  chunks=math.ceil(SEARCH_WINDOW / FRAGMENT_SIZE), rabbitmq="unavailable")
    try:
        parameters = pika.URLParameters(RABBITMQ_URL)
        parameters.connection_attempts = 1
        parameters.socket_timeout = 0.75
        parameters.stack_timeout = 1.25
        connection = pika.BlockingConnection(parameters)
        connection.close()
        result["rabbitmq"] = "ok"
    except (pika.exceptions.AMQPError, OSError):
        pass
    return result


@app.post("/mine")
def mine(candidate: Candidate):
    if candidate.deadline <= time.time():
        raise HTTPException(409, "El candidato ya venció.")
    connection = None
    try:
        connection = pika.BlockingConnection(pika.URLParameters(RABBITMQ_URL))
        channel = connection.channel()
        channel.queue_declare(TASKS_QUEUE, durable=True)
        channel.confirm_delivery()
        for task in tasks_for(candidate):
            task["queued_at"] = time.time()
            ttl = int((candidate.deadline - task["queued_at"]) * 1000)
            if ttl <= 0:
                raise HTTPException(409, "El candidato venció durante el envío.")
            channel.basic_publish(
                exchange="", routing_key=TASKS_QUEUE, body=canonical_json(task),
                mandatory=True, properties=pika.BasicProperties(
                    delivery_mode=pika.DeliveryMode.Persistent, expiration=str(ttl),
                ),
            )
    except (pika.exceptions.AMQPError, OSError) as exc:
        logger.warning("Error de RabbitMQ al distribuir el candidato: %s", type(exc).__name__)
        raise HTTPException(503, "RabbitMQ no pudo recibir las tareas.") from exc
    finally:
        if connection and connection.is_open:
            connection.close()
    return {"status": "success", "chunks": math.ceil(SEARCH_WINDOW / FRAGMENT_SIZE)}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8001)
