"""CPU adapter for the shared StickerChain mining worker."""

from worker_miner import serve
from Hit7.hit7_cpu import buscar_en_rango


def mine_with_cpu(digest, prefix, start, end):
    answer = buscar_en_rango(digest, prefix, start, end)
    if answer is None:
        return None
    nonce, _, block_hash = answer
    return nonce, block_hash


if __name__ == "__main__":
    serve(mine_with_cpu, "cpu")
