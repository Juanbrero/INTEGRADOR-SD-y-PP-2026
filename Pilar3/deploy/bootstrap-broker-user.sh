#!/usr/bin/env bash
set -euo pipefail
umask 077

: "${GKE_CONTEXT:?Indicá el contexto de GKE}"
: "${BROKER_DOMAIN:?Indicá el nombre DNS del broker}"
: "${STICKERCHAIN_SECRETS_DIR:?Usá la carpeta que creaste con bootstrap-gke.sh}"
[[ "$BROKER_DOMAIN" =~ ^[a-z0-9]+[a-z0-9.-]*\.[a-z0-9]+$ ]]
secrets_dir=$(cd -- "$STICKERCHAIN_SECRETS_DIR" && pwd -P)
test -s "$secrets_dir/broker-ca.crt"

broker=(kubectl --context "$GKE_CONTEXT" -n stickerchain exec rabbitmq-0 --)
users=$("${broker[@]}" rabbitmqctl -q list_users)
if [[ ! -s "$secrets_dir/rabbit-gpu-password" ]]; then
  if grep -q '^stickerchain-gpu[[:space:]]' <<< "$users"; then
    echo "El usuario GPU ya existe. Recuperá su contraseña o rotala con el administrador del broker." >&2
    exit 1
  fi
  openssl rand -hex 32 | tr -d '\n' > "$secrets_dir/rabbit-gpu-password"
fi

{
  cat "$secrets_dir/rabbit-gpu-password"
  printf '\n'
} | kubectl --context "$GKE_CONTEXT" -n stickerchain exec -i rabbitmq-0 -- sh -ec '
  read -r password
  users=$(rabbitmqctl -q list_users)
  if printf "%s\n" "$users" | grep -q "^stickerchain-gpu[[:space:]]"; then
    rabbitmqctl -q authenticate_user stickerchain-gpu "$password"
  else
    rabbitmqctl -q add_user stickerchain-gpu "$password"
  fi
  rabbitmqctl -q set_permissions -p / stickerchain-gpu "^(tareas_mineria|solved_blocks)$" "^amq\.default$" "^tareas_mineria$"
'

printf 'amqps://stickerchain-gpu:%s@%s:5671/%%2F?heartbeat=60' \
  "$(cat "$secrets_dir/rabbit-gpu-password")" "$BROKER_DOMAIN" > "$secrets_dir/gpu-broker-url"
printf 'Archivos para el minero GPU: broker-ca.crt y gpu-broker-url en %s\n' "$secrets_dir"
