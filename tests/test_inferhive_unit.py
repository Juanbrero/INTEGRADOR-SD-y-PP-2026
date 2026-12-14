import json
import socketserver
import threading
import time
import unittest
from unittest.mock import Mock, patch

from Pilar3 import inferhive_client as client, inferhive_gpu as gpu
from Pilar3.deploy.inferhive_job import job
from Pilar3.worker_miner import SolverUnavailable, serve, solve_task
from mining_protocol import proof_hash


class InferHiveTest(unittest.TestCase):
    def setUp(self):
        self.digest = "a" * 64
        self.task = dict(candidate_id="c" * 32, digest=self.digest, difficulty_prefix="00",
                         start_nonce=478, end_nonce=478, deadline=time.time() + 20)

    def test_single_temporary_job_with_no_external_access_required(self):
        manifest = job("alumno-1")
        self.assertEqual(manifest["metadata"]["namespace"], "alumno-1")
        spec = manifest["spec"]
        self.assertEqual((spec["backoffLimit"], spec["activeDeadlineSeconds"], spec["ttlSecondsAfterFinished"]),
                         (0, 600, 60))
        pod = spec["template"]["spec"]
        self.assertFalse(pod["automountServiceAccountToken"])
        self.assertEqual(pod["securityContext"]["runAsUser"], 1000)
        self.assertFalse({"runtimeClassName", "nodeSelector", "nodeName", "tolerations", "imagePullSecrets"} & pod.keys())
        container, = pod["containers"]
        self.assertEqual(container["resources"]["limits"]["nvidia.com/gpu"], "1")
        self.assertEqual(container["env"], [{"name": "HOME", "value": "/tmp"}])
        sources = json.loads(container["args"][0])
        self.assertEqual(set(sources), {"hit7_cuda.cu", "md5.cu", "md5.cuh", "md5.h", "utildev.h", "inferhive_gpu.py"})
        self.assertLess(len(container["args"][0]), 100000)
        compile(container["command"][-1], "bootstrap", "exec")
        compile(sources["inferhive_gpu.py"], "inferhive_gpu.py", "exec")
        for namespace in ("", "default", "stickerchain", "kube-system", "a/b"):
            with self.assertRaises(ValueError):
                job(namespace)
        for invalid in (0, 61):
            with self.assertRaises(ValueError):
                job("alumno-1", invalid)

    def test_roundtrip_only_shares_the_search_parameters(self):
        result = (478, proof_hash(self.digest, 478))
        with socketserver.TCPServer(("127.0.0.1", 0), gpu.Handler) as server:
            thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
            thread.start()
            try:
                send = client.request
                with patch.object(client, "request", lambda payload: send(payload, server.server_address[1])), \
                        patch.object(gpu, "mine_with_cuda", return_value=result) as cuda:
                    client.ready()
                    answer = solve_task(self.task, client.solve)
                    self.assertEqual((answer["nonce"], answer["hash"]), result)
                    cuda.assert_called_once_with(self.digest, "00", 478, 478)
                    cuda.return_value = None
                    self.assertIsNone(solve_task(self.task, client.solve))
            finally:
                server.shutdown()
                thread.join()

    def test_invalid_requests_never_reach_cuda(self):
        with patch.object(gpu, "mine_with_cuda") as cuda:
            for payload in (["abc", "00", 1, 2], [self.digest, "00", -1, 2],
                            [self.digest, "00", 2, 1], [self.digest, "--", 1, 2]):
                with self.assertRaises(ValueError):
                    gpu.calculate(payload)
            cuda.assert_not_called()

    def test_disconnection_and_invalid_proofs_stop_gpu(self):
        with patch.object(client.socket, "create_connection", side_effect=ConnectionError):
            with self.assertRaises(SolverUnavailable):
                client.ready()
        with patch.object(client, "request", return_value=[478, "0" * 32]):
            with self.assertRaises(SolverUnavailable):
                solve_task(self.task, client.solve)

    @patch("Pilar3.worker_miner.pika.BlockingConnection")
    def test_on_disconnect_requeue_instead_of_losing_the_task(self, connect):
        channel = connect.return_value.channel.return_value
        method = Mock(delivery_tag=42)

        def consume():
            callback = channel.basic_consume.call_args.args[1]
            callback(channel, method, None, json.dumps(self.task))

        channel.start_consuming.side_effect = consume
        with self.assertRaises(SolverUnavailable):
            serve(Mock(side_effect=SolverUnavailable), "gpu", check_ready=Mock())
        channel.basic_reject.assert_called_once_with(42, requeue=True)
        channel.basic_ack.assert_not_called()
        connect.return_value.close.assert_called_once()
