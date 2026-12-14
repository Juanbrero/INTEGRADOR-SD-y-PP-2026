"""Render a release for GKE. Runs offline."""

import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parents[1] / "k8s"
GKE_NAMESPACE = "stickerchain"
GKE_IMAGES = ("sticker-nct", "sticker-trp", "sticker-frontend", "sticker-worker-cpu")
DOMAIN = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+"
LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"


def require(name, pattern):
    value = os.environ.get(name, "")
    if not re.fullmatch(pattern, value):
        raise ValueError(f"Configurá {name} con un valor válido.")
    return value


def patch(kind, name, operations):
    return {
        "target": {"kind": kind, "name": name},
        "patch": json.dumps([{"op": op, "path": path, "value": value} for op, path, value in operations]),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", choices=("gke",))
    parser.add_argument("--tag", required=True)
    args = parser.parse_args()
    try:
        registry = require("ARTIFACT_REGISTRY", r"[a-z0-9-]+-docker\.pkg\.dev/[a-z0-9-]+/[a-z0-9_-]+")
        if not re.fullmatch(r"[0-9a-f]{40}-[0-9]+", args.tag):
            raise ValueError("El tag debe corresponder a una release de GitHub Actions (SHA-run).")
        overlay = {
            "apiVersion": "kustomize.config.k8s.io/v1beta1",
            "kind": "Kustomization",
            "namespace": GKE_NAMESPACE,
            "resources": ["base"],
            "images": [
                {"name": image, "newName": f"{registry}/{image}", "newTag": args.tag}
                for image in GKE_IMAGES
            ],
        }
        with tempfile.TemporaryDirectory(dir=os.getenv("STICKERCHAIN_RENDER_TMPDIR")) as temporary:
            work = Path(temporary)
            shutil.copytree(ROOT, work / "base")
            domain = require("WEB_DOMAIN", DOMAIN)
            ip_name = require("GKE_WEB_IP_NAME", LABEL)
            overlay["patches"] = [
                patch("Ingress", "stickerchain-ingress", [
                    ("replace", "/spec/rules/0/host", domain),
                    ("replace", "/metadata/annotations/kubernetes.io~1ingress.global-static-ip-name", ip_name),
                ]),
                patch("ManagedCertificate", "stickerchain-web", [("replace", "/spec/domains/0", domain)]),
            ]
            (work / "kustomization.yaml").write_text(json.dumps(overlay), encoding="utf-8")
            subprocess.run(["kubectl", "kustomize", str(work)], check=True)
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        parser.exit(2, f"{exc}\n")


if __name__ == "__main__":
    main()
