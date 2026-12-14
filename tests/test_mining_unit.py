import json
import ssl
import time
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from Pilar2.mining import Mining
from Pilar3 import pool_transacciones as pool
from Pilar3.worker_miner import broker_parameters, solve_task
from mining_protocol import candidate_digest, proof_hash


class MiningUnitTest(unittest.TestCase):
    def setUp(self):
        self.block = {"id": "a" * 32, "difficulty_prefix": "0", "transactions": [{"monto": 1}]}
        self.digest = candidate_digest(self.block)
        self.nonce = next(n for n in range(1000) if proof_hash(self.digest, n).startswith("0"))

    def test_tunnel_keeps_tls_hostname_verification(self):
        parameters = broker_parameters("amqps://127.0.0.1:15671/%2F",
                                       tls_server_name="broker.stickerchain.internal")
        self.assertEqual((parameters.host, parameters.port, parameters.virtual_host), ("127.0.0.1", 15671, "/"))
        self.assertEqual(parameters.ssl_options.server_hostname, "broker.stickerchain.internal")
        self.assertTrue(parameters.ssl_options.context.check_hostname)
        self.assertEqual(parameters.ssl_options.context.verify_mode, ssl.CERT_REQUIRED)
        with self.assertRaises(ValueError):
            broker_parameters("amqp://127.0.0.1:15671/", tls_server_name="broker.stickerchain.internal")

    def test_candidate_digest_covers_transactions_and_is_canonical(self):
        self.assertEqual(self.digest, candidate_digest(dict(reversed(list(self.block.items())))))
        self.assertNotEqual(self.digest, candidate_digest(dict(self.block, transactions=[{"monto": 2}])))

    def test_split_covers_a_range_without_overlaps(self):
        candidate = pool.Candidate(candidate_id=self.block["id"], digest=self.digest,
                                   difficulty_prefix="00000000", deadline=time.time() + 10)
        with patch.multiple(pool, SEARCH_WINDOW=21, FRAGMENT_SIZE=7):
            tasks = list(pool.tasks_for(candidate))
        self.assertEqual([(task["start_nonce"], task["end_nonce"]) for task in tasks], [(0, 6), (7, 13), (14, 20)])
        self.assertTrue(all(task["difficulty_prefix"] == "00000000" for task in tasks))
        with patch.multiple(pool, SEARCH_WINDOW=21, FRAGMENT_SIZE=5):
            self.assertEqual(list(pool.tasks_for(candidate))[-1]["end_nonce"], 20)

    def test_worker_rejects_a_wrong_hash_and_skips_an_expired_task(self):
        task = dict(candidate_id=self.block["id"], digest=self.digest, difficulty_prefix="0",
                    start_nonce=0, end_nonce=1000, deadline=time.time() + 10)
        valid_hash = proof_hash(self.digest, self.nonce)
        self.assertEqual(solve_task(task, Mock(return_value=(self.nonce, valid_hash)))["hash"], valid_hash)
        with self.assertRaises(RuntimeError):
            solve_task(task, Mock(return_value=(self.nonce, "0" * 32)))
        solver = Mock()
        self.assertIsNone(solve_task(dict(task, deadline=0), solver))
        solver.assert_not_called()

    def test_coordinator_rejects_a_valid_proof_after_the_deadline(self):
        pipe = Mock()
        pipe.get.return_value = json.dumps({"block": self.block, "deadline": time.time() - 1})
        db = SimpleNamespace(atomic=lambda action: action(pipe), get_latest_block=Mock())
        mining = Mining(db, "", "")
        proof = dict(candidate_id=self.block["id"], nonce=self.nonce, hash=proof_hash(self.digest, self.nonce))
        self.assertFalse(mining.confirm(proof))
        db.get_latest_block.assert_not_called()
        pipe.multi.assert_not_called()
