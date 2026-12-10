"""Render one release for GKE or for Ale. This command never talks to a cluster."""

import argparse
import ipaddress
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


def broker_service():
    address = os.getenv("GKE_AMQPS_IP", "")
    allowlist = os.getenv("ALE_EGRESS_CIDRS", "")
    if not address and not allowlist:
        return None
    if not address or not allowlist:
        raise ValueError("Configurá GKE_AMQPS_IP y ALE_EGRESS_CIDRS juntos.")
    ip = str(ipaddress.IPv4Address(address))
    networks = [ipaddress.IPv4Network(value.strip()) for value in allowlist.split(",")]
    if any(network.prefixlen != 32 for network in networks):
        raise ValueError("ALE_EGRESS_CIDRS debe contener las IPv4 de salida de Ale en formato /32.")
    return {
        "apiVersion": "v1",
        "kind": "Service",
        "metadata": {"name": "rabbitmq-amqps", "annotations": {"cloud.google.com/l4-rbs": "enabled"}},
        "spec": {
            "type": "LoadBalancer",
            "loadBalancerIP": ip,
            "loadBalancerSourceRanges": [str(network) for network in networks],
            "externalTrafficPolicy": "Local",
            "selector": {"app": "rabbitmq"},
            "ports": [{"name": "amqps", "port": 5671, "targetPort": 5671, "protocol": "TCP"}],
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", choices=("gke", "ale"))
    parser.add_argument("--tag", required=True)
    args = parser.parse_args()
    try:
        registry = require("ARTIFACT_REGISTRY", r"[a-z0-9-]+-docker\.pkg\.dev/[a-z0-9-]+/[a-z0-9_-]+")
        if not re.fullmatch(r"[0-9a-f]{40}-[0-9]+", args.tag):
            raise ValueError("El tag debe corresponder a una release de GitHub Actions (SHA-run).")
        gke = args.target == "gke"
        namespace = GKE_NAMESPACE if gke else require("ALE_NAMESPACE", LABEL)
        images = GKE_IMAGES if gke else ("sticker-hit7",)
        overlay = {
            "apiVersion": "kustomize.config.k8s.io/v1beta1",
            "kind": "Kustomization",
            "namespace": namespace,
            "resources": ["base"],
            "images": [
                {"name": image, "newName": f"{registry}/{image}", "newTag": args.tag}
                for image in images
            ],
        }
        with tempfile.TemporaryDirectory(dir=os.getenv("STICKERCHAIN_RENDER_TMPDIR")) as temporary:
            work = Path(temporary)
            shutil.copytree(ROOT if gke else ROOT / "ale", work / "base")
            if gke:
                domain = require("WEB_DOMAIN", DOMAIN)
                ip_name = require("GKE_WEB_IP_NAME", LABEL)
                overlay["patches"] = [
                    patch("Ingress", "stickerchain-ingress", [
                        ("replace", "/spec/rules/0/host", domain),
                        ("replace", "/metadata/annotations/kubernetes.io~1ingress.global-static-ip-name", ip_name),
                    ]),
                    patch("ManagedCertificate", "stickerchain-web", [("replace", "/spec/domains/0", domain)]),
                ]
                amqps = broker_service()
                if amqps:
                    (work / "amqps.json").write_text(json.dumps(amqps), encoding="utf-8")
                    overlay["resources"].append("amqps.json")
            elif os.getenv("ALE_RUNTIME_CLASS"):
                overlay["patches"] = [patch("Deployment", "worker-gpu-deployment", [
                    ("add", "/spec/template/spec/runtimeClassName", require("ALE_RUNTIME_CLASS", LABEL)),
                ])]
            (work / "kustomization.yaml").write_text(json.dumps(overlay), encoding="utf-8")
            subprocess.run(["kubectl", "kustomize", str(work)], check=True)
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        parser.exit(2, f"{exc}\n")


if __name__ == "__main__":
    main()
