"""Durable mining queue and serial confirmation of complete operations."""

import json
import logging
import os
import sys
import time
from pathlib import Path
from uuid import uuid4

import pika
import requests
from redis.exceptions import RedisError

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from mining_protocol import MAX_NONCE, SOLUTIONS_QUEUE, WORKER_HEARTBEAT_TTL, candidate_digest, proof_hash

logger = logging.getLogger("uvicorn.error").getChild("mining")
QUEUE = "ledger:pending"
ACTIVE = "ledger:candidate"
LEADER_KEY = "ledger:leader"
DIFFICULTY = "ledger:difficulty"
WORKER_TYPES = ("cpu", "gpu")
RESERVED_POINTS = "ledger:reserved_points"
RESERVED_STICKERS = "ledger:reserved_stickers"


def operation_key(operation_id):
    return f"operation:{operation_id}"


def enqueue(pipe, transactions, *, points=None, stickers=(), offer_id=None):
    """Stage all legs and reservations in the caller's transaction."""
    operation_id = uuid4().hex
    operation = dict(id=operation_id, transactions=transactions, points=points,
                     stickers=stickers, offer_id=offer_id)
    if points:
        wallet, amount = points
        pipe.hincrby(RESERVED_POINTS, wallet, amount)
    if stickers:
        pipe.hset(RESERVED_STICKERS, mapping=dict.fromkeys(stickers, operation_id))
    pipe.rpush(QUEUE, json.dumps(operation))
    pipe.set(operation_key(operation_id), json.dumps({"status": "pending"}))
    return operation_id


class Mining:
    def __init__(self, db, trp_url, rabbit_url, *, leader_token=None):
        self.db = db
        self.trp_url = trp_url
        self.rabbit_url = rabbit_url
        self.leader_token = leader_token
        self.minimum = int(os.getenv("MIN_DIFFICULTY_LEN", "1"))
        self.maximum = int(os.getenv("MAX_DIFFICULTY_LEN", "8"))
        if not 1 <= self.minimum <= self.maximum <= 8:
            raise ValueError("La dificultad debe estar entre 1 y 8")
        self.initial = self.clamp(int(os.getenv("INITIAL_DIFFICULTY_LEN", "4")))
        self.cpu_maximum = self.clamp(int(os.getenv("CPU_MAX_DIFFICULTY_LEN", "3")))
        self.timeout = max(10, float(os.getenv("MINING_TIMEOUT_SECONDS", "25")))
        self.fast = float(os.getenv("POW_TOO_FAST_SECONDS", "3"))
        self.slow = float(os.getenv("POW_TOO_SLOW_SECONDS", "20"))

    def clamp(self, difficulty):
        return max(self.minimum, min(self.maximum, difficulty))

    def record_heartbeat(self, message):
        worker_type = message.get("worker_type")
        worker_id = message.get("miner_id")
        if worker_type not in WORKER_TYPES or not isinstance(worker_id, str) or not 1 <= len(worker_id) <= 80:
            return
        key = f"mining:workers:{worker_type}"
        now = time.time()
        with self.db.client.pipeline() as pipe:
            pipe.zremrangebyscore(key, "-inf", now - WORKER_HEARTBEAT_TTL)
            pipe.zadd(key, {worker_id: now})
            pipe.expire(key, WORKER_HEARTBEAT_TTL)
            pipe.execute()

    def worker_counts(self):
        since = time.time() - WORKER_HEARTBEAT_TTL
        with self.db.client.pipeline(transaction=False) as pipe:
            for mode in WORKER_TYPES:
                pipe.zcount(f"mining:workers:{mode}", since, "+inf")
            return dict(zip(WORKER_TYPES, pipe.execute()))

    def has_lease(self, pipe):
        if self.leader_token is None:
            return True
        pipe.watch(LEADER_KEY)
        return pipe.get(LEADER_KEY) == self.leader_token

    def next_candidate(self):
        def prepare(pipe):
            if not self.has_lease(pipe):
                return None
            raw = pipe.get(ACTIVE)
            active = json.loads(raw) if raw else None
            now = time.time()
            if active and active["deadline"] > now:
                return None if active["published"] else active

            operations = [json.loads(item) for item in pipe.lrange(QUEUE, 0, 4)]
            if not operations:
                return None
            latest = self.db.get_latest_block()
            difficulty = self.clamp(int(pipe.get(DIFFICULTY) or self.initial))
            if active and active["published"]:
                difficulty = self.clamp(difficulty - 1)
                logger.info("Se reintenta el bloque %s con dificultad %s", latest["index"], difficulty)
            if not pipe.zcount("mining:workers:gpu", now - WORKER_HEARTBEAT_TTL, "+inf"):
                difficulty = min(difficulty, self.cpu_maximum)

            block = {
                "id": uuid4().hex,
                "index": int(latest["index"]) + 1,
                "previous_hash": latest["block_hash"],
                "timestamp": int(now),
                "transactions": [tx for item in operations for tx in item["transactions"]],
                "difficulty_prefix": "0" * difficulty,
            }
            active = {
                "block": block, "operations": operations, "started_at": now,
                "deadline": now + self.timeout, "published": False,
            }
            pipe.multi()
            pipe.set(ACTIVE, json.dumps(active))
            pipe.set(DIFFICULTY, difficulty)
            return active

        return self.db.atomic(prepare)

    def dispatch(self):
        active = self.next_candidate()
        if active is None:
            return
        block = active["block"]
        response = requests.post(f"{self.trp_url}/mine", json={
            "candidate_id": block["id"], "digest": candidate_digest(block),
            "difficulty_prefix": block["difficulty_prefix"], "deadline": active["deadline"],
        }, timeout=5)
        response.raise_for_status()

        def mark_published(pipe):
            if not self.has_lease(pipe):
                return
            raw = pipe.get(ACTIVE)
            if raw and json.loads(raw)["block"]["id"] == block["id"]:
                active["published"] = True
                pipe.multi()
                pipe.set(ACTIVE, json.dumps(active))

        self.db.atomic(mark_published)

    def confirm(self, solution):
        started = time.monotonic()
        nonce = solution.get("nonce")
        if type(nonce) is not int or not 0 <= nonce <= MAX_NONCE:
            return False

        def commit(pipe):
            if not self.has_lease(pipe):
                return False
            raw = pipe.get(ACTIVE)
            if not raw:
                return False
            active = json.loads(raw)
            block = active["block"]
            if solution.get("candidate_id") != block["id"] or time.time() >= active["deadline"]:
                return False

            digest = candidate_digest(block)
            block_hash = proof_hash(digest, nonce)
            if block_hash != solution.get("hash") or not block_hash.startswith(block["difficulty_prefix"]):
                return False
            latest = self.db.get_latest_block()
            if block["index"] != int(latest["index"]) + 1 or block["previous_hash"] != latest["block_hash"]:
                return False

            operations = active["operations"]
            offers = {
                item["offer_id"]: json.loads(pipe.get(f"swap_offer:{item['offer_id']}"))
                for item in operations if item["offer_id"]
            }
            difficulty = len(block["difficulty_prefix"])
            duration = time.time() - active["started_at"]
            difficulty += (duration < self.fast) - (duration > self.slow)
            pipe.multi()
            self.db.save_block(pipe, dict(
                block, nonce=nonce, block_hash=block_hash, digest=digest,
                transactions=json.dumps(block["transactions"]),
            ))
            for item in operations:
                if item["points"]:
                    wallet, amount = item["points"]
                    pipe.hincrby(RESERVED_POINTS, wallet, -amount)
                if item["stickers"]:
                    pipe.hdel(RESERVED_STICKERS, *item["stickers"])
                if item["offer_id"]:
                    offer = offers[item["offer_id"]]
                    offer.update(estado="CONFIRMADA", block_index=block["index"])
                    pipe.set(f"swap_offer:{item['offer_id']}", json.dumps(offer))
                pipe.set(operation_key(item["id"]), json.dumps({
                    "status": "confirmed", "block_index": block["index"], "block_hash": block_hash,
                }))
            pipe.ltrim(QUEUE, len(operations), -1)
            pipe.delete(ACTIVE)
            pipe.set(DIFFICULTY, self.clamp(difficulty))
            return True

        confirmed = self.db.atomic(commit)
        if confirmed:
            worker_type = solution.get("worker_type")
            logger.info("Candidato %s confirmado con nonce %s por %r type=%s validation_seconds=%.6f",
                        solution["candidate_id"], nonce, str(solution.get("miner_id", ""))[:80],
                        worker_type if worker_type in WORKER_TYPES else "unknown", time.monotonic() - started)
        return confirmed

    def dispatch_loop(self, stop, is_leader):
        while not stop.wait(0.5):
            if is_leader():
                try:
                    self.dispatch()
                except (requests.RequestException, RedisError, OSError) as exc:
                    logger.warning("El bloque queda pendiente de envío al TRP: %s", type(exc).__name__)

    def join_loop(self, stop, is_leader):
        while not stop.is_set():
            if not is_leader():
                stop.wait(1)
                continue
            connection = None
            try:
                connection = pika.BlockingConnection(pika.URLParameters(self.rabbit_url))
                channel = connection.channel()
                channel.queue_declare(queue=SOLUTIONS_QUEUE, durable=True)
                channel.basic_qos(prefetch_count=1)

                def receive(ch, method, properties, body):
                    if not is_leader():
                        ch.basic_nack(method.delivery_tag, requeue=True)
                        return
                    try:
                        solution = json.loads(body)
                        if isinstance(solution, dict):
                            if solution.get("kind") == "worker_heartbeat":
                                self.record_heartbeat(solution)
                            else:
                                self.confirm(solution)
                    except (ValueError, UnicodeError):
                        pass
                    if is_leader():
                        ch.basic_ack(method.delivery_tag)
                    else:
                        ch.basic_nack(method.delivery_tag, requeue=True)

                channel.basic_consume(SOLUTIONS_QUEUE, receive)
                while is_leader() and not stop.is_set():
                    connection.process_data_events(time_limit=1)
            except (pika.exceptions.AMQPError, RedisError, OSError) as exc:
                logger.warning("Conexión del NCT a RabbitMQ o Redis interrumpida: %s", type(exc).__name__)
                stop.wait(2)
            finally:
                if connection and connection.is_open:
                    connection.close()
