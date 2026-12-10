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
from mining_protocol import MAX_NONCE, SOLUTIONS_QUEUE, TASKS_QUEUE, canonical_json, proof_hash

logger = logging.getLogger(__name__)


def mine_with_cuda(digest, prefix, start, end):
    default = ROOT / "bin" / ("hit7_cuda.exe" if os.name == "nt" else "hit7_cuda")
    binary = os.getenv("CUDA_BINARY", str(default))
    result = subprocess.run(
        [binary, digest, prefix, str(start), str(end)],
        capture_output=True, text=True, check=True, timeout=20,
    )
    answer = result.stdout.strip().splitlines()[-1]
    if answer == "NO_ENCONTRADO":
        return None
    nonce, block_hash = answer.split(":", 1)
    return int(nonce), block_hash.lower()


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


def serve(solve, mode):
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    url = os.getenv("RABBITMQ_URL", "amqp://guest:guest@localhost:5672")
    parameters = pika.URLParameters(url)
    if parameters.ssl_options:
        context = ssl.create_default_context(cafile=os.getenv("RABBITMQ_CA_FILE"))
        parameters.ssl_options = pika.SSLOptions(context, parameters.host)
    ready_path = os.getenv("MINER_READY_FILE")
    ready_file = Path(ready_path) if ready_path else None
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

            def process(ch, method, properties, body):
                try:
                    task = json.loads(body)
                    solution = solve_task(task, solve)
                except (KeyError, ValueError, TypeError, UnicodeError):
                    logger.warning("Se descartó una tarea de minería inválida")
                    ch.basic_reject(method.delivery_tag, requeue=False)
                    return
                except (OSError, RuntimeError, subprocess.SubprocessError, IndexError) as exc:
                    logger.error("Falló el minero %s: %s", mode, type(exc).__name__)
                    ch.basic_reject(method.delivery_tag, requeue=False)
                    return

                if solution:
                    solution["miner_id"] = os.getenv("HOSTNAME", f"worker-{mode}")
                    ch.basic_publish(
                        exchange="", routing_key=SOLUTIONS_QUEUE, body=canonical_json(solution),
                        mandatory=True, properties=pika.BasicProperties(delivery_mode=2),
                    )
                    logger.info("Prueba %s encontrada para %s", mode, solution["candidate_id"])
                ch.basic_ack(method.delivery_tag)

            priority = 1 if mode == "gpu" else 0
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
    serve(mine_with_cuda, "gpu")
