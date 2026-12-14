"""Run on the operator's PC. Only the digest, difficulty and interval leave it."""
import argparse
import json
import os
import socket

from mining_protocol import proof_hash
from Pilar3.worker_miner import SolverUnavailable, serve


def request(payload, port=18787):
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=3) as conn:
            conn.settimeout(3 if payload == "ping" else 23)
            conn.sendall(json.dumps(payload).encode("ascii") + b"\n")
            with conn.makefile("rb") as stream:
                line = stream.readline(256)
            if not line.endswith(b"\n"):
                raise ValueError
            return json.loads(line)
    except (OSError, ValueError) as exc:
        raise SolverUnavailable("Se perdió la conexión con el pod de InferHive.") from exc


def ready():
    if request("ping") != "ready":
        raise SolverUnavailable("El pod de InferHive no está listo.")


def solve(digest, prefix, start, end):
    answer = request([digest, prefix, start, end])
    if answer is None:
        return None
    if not (isinstance(answer, list) and len(answer) == 2 and type(answer[0]) is int
            and start <= answer[0] <= end and isinstance(answer[1], str)
            and answer[1].startswith(prefix) and answer[1] == proof_hash(digest, answer[0])):
        raise SolverUnavailable("La respuesta de InferHive no corresponde al rango o al bloque.")
    return tuple(answer)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Probar CUDA sin conectarse a RabbitMQ")
    args = parser.parse_args()
    try:
        ready()
        if solve("a" * 64, "00", 478, 478) is None:
            raise SolverUnavailable("Falló el caso de prueba de CUDA.")
        print("InferHive OK. Nonce 478 verificado.", flush=True)
        if not args.check:
            if not os.getenv("RABBITMQ_URL"):
                parser.error("Falta configurar el acceso local a RabbitMQ.")
            os.environ["MINER_ID"] = "stickerchain-inferhive"
            serve(solve, "gpu", check_ready=ready)
    except SolverUnavailable as exc:
        raise SystemExit(str(exc))
