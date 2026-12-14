"""Compare native CPU and CUDA miners over the same finite range."""

import argparse
import hashlib
import json
import subprocess
import sys
import time
from pathlib import Path


CPU_PROGRAM = """from Hit7.hit7_cpu import buscar_en_rango
import sys
result = buscar_en_rango(sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4]))
print('NO_ENCONTRADO' if result is None else f'{result[0]}:{result[2]}')
"""


def run_miner(command, text, prefix, limit, timeout):
    started = time.perf_counter()
    process = subprocess.run([*command, text, prefix, "0", str(limit - 1)], capture_output=True,
                             text=True, timeout=timeout, check=True)
    elapsed = time.perf_counter() - started
    output = process.stdout.strip().splitlines()[-1]
    if output == "NO_ENCONTRADO":
        return elapsed, None
    raw_nonce, digest = output.split(":", 1)
    nonce = int(raw_nonce)
    expected = hashlib.md5(f"{text}{nonce}".encode("ascii")).hexdigest()
    if not 0 <= nonce < limit or digest != expected or not digest.startswith(prefix):
        raise RuntimeError("El minero devolvió una prueba inválida")
    return elapsed, nonce


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cuda-binary", type=Path, required=True)
    parser.add_argument("--limit", type=int, default=10_000_000)
    parser.add_argument("--timeout", type=int, default=120)
    args = parser.parse_args()
    if not 1 <= args.limit <= 2**32 or not 1 <= args.timeout:
        parser.error("Verificá el tamaño del rango y el tiempo máximo")
    for length in range(1, 9):
        prefix = "0" * length
        cpu_time, cpu_nonce = run_miner([sys.executable, "-c", CPU_PROGRAM], "abc", prefix, args.limit, args.timeout)
        gpu_time, gpu_nonce = run_miner([str(args.cuda_binary.resolve())], "abc", prefix, args.limit, args.timeout)
        if (cpu_nonce is None) != (gpu_nonce is None):
            raise RuntimeError(f"Los mineros discrepan sobre la existencia de una solución para {prefix}")
        cpu_attempts = args.limit if cpu_nonce is None else cpu_nonce + 1
        print(json.dumps(dict(prefix_length=length, range_size=args.limit, cpu_nonce=cpu_nonce, gpu_nonce=gpu_nonce,
                              cpu_seconds=round(cpu_time, 6), gpu_seconds=round(gpu_time, 6),
                              cpu_hashes_per_second=round(cpu_attempts / cpu_time),
                              gpu_hashes_per_second=round(args.limit / gpu_time) if gpu_nonce is None else None)),
              flush=True)


if __name__ == "__main__":
    main()
