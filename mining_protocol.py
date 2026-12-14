"""Shared wire format for a mining candidate and its proof."""

import hashlib
import json

TASKS_QUEUE = "tareas_mineria"
SOLUTIONS_QUEUE = "solved_blocks"
MAX_NONCE = 2**32 - 1
WORKER_HEARTBEAT_INTERVAL = 10
WORKER_HEARTBEAT_TTL = 45


def canonical_json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def candidate_digest(candidate):
    # The Hit 7 binary can search over this fixed-size commitment to the full block.
    return hashlib.sha256(canonical_json(candidate).encode("utf-8")).hexdigest()


def proof_hash(digest, nonce):
    return hashlib.md5(f"{digest}{nonce}".encode("ascii")).hexdigest()
