"""Generate one temporary, namespace-scoped GPU Job for an active InferHive reservation."""
import argparse
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[2]
DEVEL = ("pytorch/pytorch:2.5.1-cuda12.4-cudnn9-devel"
         "@sha256:14611869895df612b7b07227d5925f30ec3cd6673bad58ce3d84ed107950e014")
SOURCES = [
    ROOT / "Hit7/hit7_cuda.cu", ROOT / "Pilar3/inferhive_gpu.py",
    *(ROOT / "include/crypto-c/src" / name for name in ("md5.cu", "md5.cuh", "md5.h", "utildev.h")),
]

# Include only these public sources in the Job. No pull secret, ConfigMap or PVC required.
BOOTSTRAP = """
import json, os, subprocess, sys, tempfile
from pathlib import Path
os.chdir(tempfile.mkdtemp(dir="/tmp"))
for name, source in json.loads(sys.argv[1]).items():
    Path(name).write_text(source, encoding="utf-8")
print("Compilando Hit 7...", flush=True)
subprocess.run(["nvcc", "-rdc=true", "-arch=sm_75", "-I.", "hit7_cuda.cu", "md5.cu", "-o", "hit7_cuda"], check=True)
os.environ["CUDA_BINARY"] = "./hit7_cuda"
os.execv(sys.executable, [sys.executable, "-u", "inferhive_gpu.py"])
"""


def job(namespace, minutes=10, image=None):
    if (not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", namespace)
            or namespace in {"default", "stickerchain"} or namespace.startswith("kube-")):
        raise ValueError("Se necesita el namespace personal del kubeconfig de InferHive.")
    if not 1 <= minutes <= 60:
        raise ValueError("Duración admitida de 1 a 60 minutos.")
    container = {
        "name": "cuda", "image": image or DEVEL,
        "env": [{"name": "HOME", "value": "/tmp"}],
        "securityContext": {"allowPrivilegeEscalation": False, "capabilities": {"drop": ["ALL"]}},
        "resources": {"requests": {"cpu": "500m", "memory": "1Gi"},
                      "limits": {"cpu": "2", "memory": "2Gi", "nvidia.com/gpu": "1"}},
    }
    if not image:
        sources = {p.name: p.read_text(encoding="utf-8-sig") for p in SOURCES}
        container["command"] = ["python3", "-c", BOOTSTRAP]
        # Escape Kubernetes variable expansion in the argument containing the source.
        container["args"] = [json.dumps(sources).replace("$", "$$")]
    pod = {
        "automountServiceAccountToken": False, "restartPolicy": "Never",
        "securityContext": {"runAsNonRoot": True, "runAsUser": 1000, "runAsGroup": 1000,
                            "seccompProfile": {"type": "RuntimeDefault"}},
        "containers": [container],
    }
    return {
        "apiVersion": "batch/v1", "kind": "Job",
        "metadata": {"name": "stickerchain-gpu", "namespace": namespace},
        "spec": {"backoffLimit": 0, "activeDeadlineSeconds": minutes * 60, "ttlSecondsAfterFinished": 60,
                 "template": {"spec": pod}},
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--namespace", required=True)
    parser.add_argument("--minutes", type=int, default=10)
    parser.add_argument("--image", help="Imagen de StickerChain ya compilada y accesible desde InferHive")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    try:
        manifest = json.dumps(job(args.namespace, args.minutes, args.image), indent=2)
        if args.output:
            args.output.write_text(manifest, encoding="utf-8")
        else:
            print(manifest)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
