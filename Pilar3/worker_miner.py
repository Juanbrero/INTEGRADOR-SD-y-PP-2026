"""RabbitMQ worker and Hit 7 CUDA adapter."""

import json
import logging
import os
import ssl
import subprocess
import sys
import time
from pathlib import Path

import pika

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from mining_protocol import (
    MAX_NONCE, SOLUTIONS_QUEUE, TASKS_QUEUE, WORKER_HEARTBEAT_INTERVAL,
    WORKER_HEARTBEAT_TTL, canonical_json, proof_hash,
)

logger = logging.getLogger(__name__)


class SolverUnavailable(RuntimeError):
    """Disconnect this worker so RabbitMQ can reassign its outstanding task."""


def solve_task(task, solve):
    candidate_id = task["candidate_id"]
    digest, prefix = task["digest"], task["difficulty_prefix"]
    start, end = task["start_nonce"], task["end_nonce"]
    if not isinstance(digest, str) or len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
        raise ValueError("Digest inválido")
    if prefix not in {"0" * count for count in range(1, 9)} or not 0 <= start <= end <= MAX_NONCE:
        raise ValueError("Rango o prefijo inválido")
    if time.time() >= task["deadline"]:
        return None
    answer = solve(digest, prefix, start, end)
    if answer is None:
        return None
    nonce, block_hash = answer
    if not start <= nonce <= end or block_hash != proof_hash(digest, nonce) or not block_hash.startswith(prefix):
        raise RuntimeError("El minero devolvió una prueba inválida")
    return {"candidate_id": candidate_id, "nonce": nonce, "hash": block_hash}


def broker_parameters(url, *, ca_file=None, tls_server_name=None):
    parameters = pika.URLParameters(url)
    if tls_server_name and not parameters.ssl_options:
        raise ValueError("RABBITMQ_TLS_SERVER_NAME requiere una conexión AMQPS")
    if parameters.ssl_options:
        context = ssl.create_default_context(cafile=ca_file)
        parameters.ssl_options = pika.SSLOptions(context, tls_server_name or parameters.host)
    return parameters


def serve(solve, mode, *, check_ready=None):
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    parameters = broker_parameters(
        os.getenv("RABBITMQ_URL", "amqp://guest:guest@localhost:5672"),
        ca_file=os.getenv("RABBITMQ_CA_FILE"), tls_server_name=os.getenv("RABBITMQ_TLS_SERVER_NAME"),
    )
    ready_path = os.getenv("MINER_READY_FILE")
    ready_file = Path(ready_path) if ready_path else None
    worker_id = os.getenv("MINER_ID") or os.getenv("HOSTNAME") or os.getenv("COMPUTERNAME") or f"worker-{mode}"
    if ready_file:
        ready_file.unlink(missing_ok=True)
    while True:
        connection = None
        try:
            connection = pika.BlockingConnection(parameters)
            channel = connection.channel()
            channel.queue_declare(TASKS_QUEUE, durable=True)
            channel.queue_declare(SOLUTIONS_QUEUE, durable=True)
            channel.basic_qos(prefetch_count=1)
            channel.confirm_delivery()

            def heartbeat():
                if check_ready:
                    check_ready()
                message = dict(kind="worker_heartbeat", worker_type=mode, miner_id=worker_id)
                channel.basic_publish(
                    exchange="", routing_key=SOLUTIONS_QUEUE, body=canonical_json(message),
                    mandatory=True, properties=pika.BasicProperties(expiration=str(WORKER_HEARTBEAT_TTL * 1000)),
                )
                connection.call_later(WORKER_HEARTBEAT_INTERVAL, heartbeat)

            def process(ch, method, properties, body):
                received_at = time.time()
                started_at = time.monotonic()
                try:
                    task = json.loads(body)
                    solution = solve_task(task, solve)
                except (KeyError, ValueError, TypeError, UnicodeError):
                    logger.warning("Se descartó una tarea de minería inválida")
                    ch.basic_reject(method.delivery_tag, requeue=False)
                    return
                except SolverUnavailable:
                    ch.basic_reject(method.delivery_tag, requeue=True)
                    raise
                except (OSError, RuntimeError, subprocess.SubprocessError, IndexError) as exc:
                    logger.error("Falló el minero %s: %s", mode, type(exc).__name__)
                    ch.basic_reject(method.delivery_tag, requeue=False)
                    return

                if solution:
                    solution.update(miner_id=worker_id, worker_type=mode)
                    ch.basic_publish(
                        exchange="", routing_key=SOLUTIONS_QUEUE, body=canonical_json(solution),
                        mandatory=True, properties=pika.BasicProperties(delivery_mode=2),
                    )
                    logger.info("Prueba %s encontrada para %s", mode, solution["candidate_id"])
                queued_at = task.get("queued_at")
                logger.info("mining_task type=%s worker=%s candidate=%s prefix=%s found=%s elapsed_seconds=%.6f delivery_seconds=%s",
                            mode, worker_id, task["candidate_id"], len(task["difficulty_prefix"]), solution is not None,
                            time.monotonic() - started_at,
                            round(max(0, received_at - queued_at), 6) if type(queued_at) in (int, float) else "unknown")
                ch.basic_ack(method.delivery_tag)

            priority = 1 if mode == "gpu" else 0
            heartbeat()
            channel.basic_consume(TASKS_QUEUE, process, arguments={"x-priority": priority})
            if ready_file:
                ready_file.touch()
            logger.info("Worker %s conectado a RabbitMQ", mode)
            channel.start_consuming()
        except KeyboardInterrupt:
            return
        except (pika.exceptions.AMQPError, OSError) as exc:
            logger.warning("RabbitMQ no disponible para el minero %s: %s", mode, type(exc).__name__)
            time.sleep(2)
        finally:
            if ready_file:
                ready_file.unlink(missing_ok=True)
            if connection and connection.is_open:
                connection.close()


if __name__ == "__main__":
    from Pilar3.inferhive_gpu import mine_with_cuda

    serve(mine_with_cuda, "gpu")
