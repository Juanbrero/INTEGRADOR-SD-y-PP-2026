"""Hit 7 solver. Only the pod's loopback interface accepts work."""
import json
import os
from pathlib import Path
import re
import socketserver
import subprocess


def mine_with_cuda(digest, prefix, start, end):
    default = Path(__file__).resolve().parents[1] / "bin" / ("hit7_cuda.exe" if os.name == "nt" else "hit7_cuda")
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


def calculate(request):
    if request == "ping":
        return "ready"
    if not isinstance(request, list) or len(request) != 4:
        raise ValueError
    digest, prefix, start, end = request
    if not (isinstance(digest, str) and re.fullmatch("[a-f0-9]{64}", digest)
            and isinstance(prefix, str) and re.fullmatch("0{1,8}", prefix)
            and type(start) is int and type(end) is int and 0 <= start <= end < 2**32):
        raise ValueError
    result = mine_with_cuda(digest, prefix, start, end)
    print(f"CUDA rango={start}-{end} encontrada={result is not None}", flush=True)
    return result


class Handler(socketserver.StreamRequestHandler):
    def handle(self):
        self.connection.settimeout(5)
        try:
            line = self.rfile.readline(512)
            if not line.endswith(b"\n"):
                return
            result = calculate(json.loads(line))
            self.wfile.write(json.dumps(result).encode("ascii") + b"\n")
        except (OSError, ValueError, IndexError, subprocess.SubprocessError) as exc:
            print(f"Error de cálculo o conexión: {type(exc).__name__}", flush=True)


if __name__ == "__main__":
    if mine_with_cuda("a" * 64, "00", 478, 478) != (478, "001044d351a44871652f0a74a2e700ad"):
        raise SystemExit("Falló la prueba inicial de CUDA")
    with socketserver.TCPServer(("127.0.0.1", 8787), Handler) as server:
        print("CUDA OK. Esperando tareas en 127.0.0.1:8787", flush=True)
        server.serve_forever()
