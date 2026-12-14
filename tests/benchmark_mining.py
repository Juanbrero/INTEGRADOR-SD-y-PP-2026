"""Measure synthetic transactions from the local queue to block confirmation."""

import argparse
import json
import math
import os
import statistics
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import requests

sys.path.insert(0, str(Path.cwd() / "Pilar2"))
from db_blockchain import DBBlockchain
from mining import Mining, enqueue, operation_key


def submit(db, count, group_size, wallet):
    operation_ids = []
    transaction = dict(usuario_a="Benchmark_Local", usuario_b=wallet, monto=1, metadata={"concepto": "Carga local"})
    transactions_left = count
    while transactions_left:
        operations = []
        while transactions_left and len(operations) < 100:
            size = min(group_size, transactions_left)
            operations.append([transaction] * size)
            transactions_left -= size

        def stage(pipe):
            pipe.multi()
            return [enqueue(pipe, transactions) for transactions in operations]

        operation_ids.extend(db.atomic(stage))
    return operation_ids


def confirmed_operations(db, operation_ids, started, timeout):
    pending = set(operation_ids)
    latencies = []
    blocks = set()
    while pending and time.monotonic() - started < timeout:
        pending_ids = list(pending)
        for offset in range(0, len(pending_ids), 1000):
            batch = pending_ids[offset:offset + 1000]
            results = db.client.mget([operation_key(operation_id) for operation_id in batch])
            for operation_id, raw in zip(batch, results):
                info = json.loads(raw) if raw else None
                if info and info["status"] == "confirmed":
                    pending.remove(operation_id)
                    blocks.add(info["block_index"])
                    latencies.append(time.monotonic() - started)
        if pending:
            time.sleep(0.1)
    return latencies, blocks


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--transactions", type=int, required=True)
    parser.add_argument("--per-operation", type=int, default=1)
    parser.add_argument("--workers", type=int, required=True)
    parser.add_argument("--timeout", type=int, default=120)
    args = parser.parse_args()
    if not 1 <= args.transactions <= 100_000 or not 1 <= args.per_operation <= 500:
        parser.error("Usá entre 1 y 100.000 transacciones y entre 1 y 500 transacciones por operación")
    if not 1 <= args.workers or not 1 <= args.timeout:
        parser.error("Workers y timeout deben ser positivos")

    trp_url = os.getenv("TRP_URL")
    if trp_url != "http://trp:8001" or os.environ.get("REDIS_HOST") != "redis" or os.environ.get("PEERS") != "":
        parser.error("La carga solo se admite en el entorno aislado de Docker Compose")
    db = DBBlockchain()
    mining = Mining(db, trp_url, os.environ["RABBITMQ_URL"])
    deadline = time.monotonic() + 20
    workers = mining.worker_counts()
    while workers != {"cpu": args.workers, "gpu": 0} and time.monotonic() < deadline:
        time.sleep(0.2)
        workers = mining.worker_counts()
    if workers != {"cpu": args.workers, "gpu": 0}:
        parser.error(f"Cantidad de workers esperada {args.workers}. Estado actual: {workers}")
    response = requests.get(f"{trp_url}/status", timeout=5)
    response.raise_for_status()
    trp = response.json()
    if trp["rabbitmq"] != "ok":
        parser.error("RabbitMQ debe estar disponible")

    started = time.monotonic()
    operation_ids = submit(db, args.transactions, args.per_operation, f"benchmark-{uuid4().hex}")
    submitted_seconds = time.monotonic() - started
    latencies, blocks = confirmed_operations(db, operation_ids, started, args.timeout)
    elapsed_seconds = time.monotonic() - started
    latencies.sort()
    result = dict(
        date=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        cpu_workers=args.workers,
        transactions=args.transactions,
        operations_submitted=len(operation_ids),
        transactions_per_operation=args.per_operation,
        operations_confirmed=len(latencies),
        blocks_confirmed=len(blocks),
        prefix_length=mining.initial,
        fragment_percent=trp["fragment_percent"],
        fragments=trp["chunks"],
        submitted_seconds=round(submitted_seconds, 3),
        total_seconds=round(elapsed_seconds, 3),
        median_seconds=round(statistics.median(latencies), 3) if latencies else None,
        p95_seconds=round(latencies[math.ceil(len(latencies) * 0.95) - 1], 3) if latencies else None,
    )
    print(json.dumps(result), flush=True)
    return 0 if len(latencies) == len(operation_ids) else 1


if __name__ == "__main__":
    sys.exit(main())
