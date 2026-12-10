#!/usr/bin/env bash
set -euo pipefail
umask 077

: "${GKE_CONTEXT:?Indicá el contexto obtenido de gcloud get-credentials}"
: "${GCP_DEPLOY_SERVICE_ACCOUNT:?Usá el valor de tofu output}"
: "${BROKER_DOMAIN:?Indicá el nombre DNS que usará el broker}"
: "${STICKERCHAIN_SECRETS_DIR:?Indicá una carpeta privada fuera del repositorio}"

[[ "$BROKER_DOMAIN" =~ ^[a-z0-9]+[a-z0-9.-]*\.[a-z0-9]+$ ]]
root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd -P)
mkdir -p -- "$STICKERCHAIN_SECRETS_DIR"
secrets_dir=$(cd -- "$STICKERCHAIN_SECRETS_DIR" && pwd -P)
case "$secrets_dir/" in "$root/"*) echo "La carpeta de secretos debe estar fuera del repositorio." >&2; exit 1;; esac

cluster=(kubectl --context "$GKE_CONTEXT")
kube=("${cluster[@]}" -n stickerchain)
if [[ -z "$("${cluster[@]}" get namespace stickerchain --ignore-not-found -o name)" ]]; then
  "${cluster[@]}" create namespace stickerchain
fi

if [[ -z "$("${kube[@]}" get secret stickerchain-runtime --ignore-not-found -o name)" ]]; then
  test -s "$secrets_dir/qr-key" || openssl rand -hex 32 | tr -d '\n' > "$secrets_dir/qr-key"
  "${kube[@]}" create secret generic stickerchain-runtime --from-file="qr-secret-key=$secrets_dir/qr-key"
fi

if [[ -z "$("${kube[@]}" get secret rabbitmq-secret --ignore-not-found -o name)" ]]; then
  test -s "$secrets_dir/rabbit-app-password" || openssl rand -hex 32 | tr -d '\n' > "$secrets_dir/rabbit-app-password"
  "${kube[@]}" create secret generic rabbitmq-secret --from-literal=username=stickerchain \
    --from-file="password=$secrets_dir/rabbit-app-password"
fi

if [[ -z "$("${kube[@]}" get secret rabbitmq-tls --ignore-not-found -o name)" ]]; then
  if [[ ! -s "$secrets_dir/broker-ca.key" && ! -s "$secrets_dir/broker-ca.crt" ]]; then
    openssl req -x509 -newkey rsa:3072 -nodes -days 1825 -sha256 -subj '/CN=StickerChain RabbitMQ CA' \
      -addext 'basicConstraints=critical,CA:TRUE' -addext 'keyUsage=critical,keyCertSign,cRLSign' \
      -keyout "$secrets_dir/broker-ca.key" -out "$secrets_dir/broker-ca.crt"
  fi
  if [[ ! -s "$secrets_dir/broker.key" && ! -s "$secrets_dir/broker.crt" ]]; then
    openssl req -newkey rsa:3072 -nodes -subj "/CN=$BROKER_DOMAIN" \
      -keyout "$secrets_dir/broker.key" -out "$secrets_dir/broker.csr"
    printf 'subjectAltName=DNS:%s\nbasicConstraints=critical,CA:FALSE\nextendedKeyUsage=serverAuth\n' "$BROKER_DOMAIN" \
      > "$secrets_dir/broker.ext"
    openssl x509 -req -in "$secrets_dir/broker.csr" -days 365 -sha256 \
      -CA "$secrets_dir/broker-ca.crt" -CAkey "$secrets_dir/broker-ca.key" -CAcreateserial \
      -extfile "$secrets_dir/broker.ext" -out "$secrets_dir/broker.crt"
  fi
  openssl verify -verify_hostname "$BROKER_DOMAIN" -CAfile "$secrets_dir/broker-ca.crt" "$secrets_dir/broker.crt"
  "${kube[@]}" create secret tls rabbitmq-tls --cert="$secrets_dir/broker.crt" --key="$secrets_dir/broker.key"
fi

"${cluster[@]}" apply -f "$root/Pilar3/deploy/gke-rbac.yaml"
"${kube[@]}" create rolebinding stickerchain-deployer --role=stickerchain-deployer \
  --user="$GCP_DEPLOY_SERVICE_ACCOUNT" --dry-run=client -o yaml | "${kube[@]}" apply -f -
