# StickerChain en producción

GKE aloja el frontend, tres NCT con identidades estables, el TRP, Redis, RabbitMQ y el minero CPU. El clúster de Ale aloja el minero CUDA. El frontend publica la web y la API en el mismo dominio HTTPS. El minero GPU consume tareas y devuelve pruebas por AMQPS. Bully prioriza al NCT con mayor ID disponible. Una concesión con vencimiento en Redis limita la confirmación de bloques al líder vigente.

| Quién | Qué aporta |
| --- | --- |
| Administrador de Google Cloud | Proyecto nuevo, cuenta de facturación activa y permisos para crear infraestructura, cuentas de servicio e IAM. |
| Administrador de GitHub | Acceso al repositorio y a sus variables, entornos y runners. |
| Administrador del dominio | Acceso para crear el registro A del sitio y, con GPU externa, el registro A del broker. |
| Ale | Contexto y namespace autorizados, IP pública fija de salida de los nodos GPU y compatibilidad de los nodos con CUDA 12.4. Para el despliegue automático también necesita autorizar el runner del repositorio. |

La infraestructura crea nodos, discos, Cloud NAT y balanceadores con facturación. Revisá el plan antes de aplicarlo y usá un proyecto y un bucket de estado nuevos si no podés recuperar los anteriores. Una instalación nueva arranca con Redis vacío. Las credenciales y la cadena que quedaron en otro entorno requieren su propio respaldo para migrarse. [Precios de GKE](https://cloud.google.com/kubernetes-engine/pricing)

Los grupos `applications` e `infrastructure` usan discos de arranque `pd-balanced` de 30 GB por nodo. Los tres nodos iniciales consumen 90 GB de la cuota regional `SSD_TOTAL_GB`. El máximo configurado de seis nodos consume 180 GB en discos de arranque. Redis y RabbitMQ piden volúmenes persistentes propios. [Cuotas de discos de Compute Engine](https://docs.cloud.google.com/compute/resource-usage#disk_quotas)

## 1. Subir los cambios a la rama correcta

La rama de trabajo local se llama `main` y sigue a `origin/dev`. GitHub Actions toma el código de **`dev`**. Subí los cambios revisados a esa rama con el despliegue todavía desactivado. La primera configuración puede hacerse en Google Cloud Shell, con `gcloud`, `kubectl`, `jq`, `openssl`, OpenTofu **1.10.7** y, si preferís configurar GitHub por terminal, `gh`. [Instalación de OpenTofu](https://opentofu.org/docs/intro/install/) · [Instalación de GitHub CLI](https://cli.github.com/)

```powershell
git status -sb
git push origin HEAD:dev
```

El push publica los commits ya hechos. Revisá y registrá los cambios en Git antes de ejecutarlo. La variable de repositorio `RELEASE_ENABLED` activa el release solamente cuando vale `true`. Las validaciones de infraestructura no requieren autenticación de Google.

## 2. Crear GKE, el registro de imágenes y las identidades de GitHub

Creá un proyecto nuevo en la consola de Google Cloud, vinculalo a facturación y abrí Cloud Shell con la cuenta administradora. Si vas a usar `gh` en los ejemplos, iniciá sesión allí con `gh auth login`. Para clonar un repositorio privado por HTTPS con esa sesión, ejecutá también `gh auth setup-git`. Elegí un nombre de bucket globalmente único. Editá las variables del ejemplo y mantené la misma región para el estado, el registro y la zona de GKE.

```bash
export GCP_PROJECT_ID='tu-project-id'
export REGION='us-central1'
export ZONE='us-central1-a'
export STATE_BUCKET='tu-bucket-unico-para-stickerchain'
export GH_REPO='Juanbrero/INTEGRADOR-SD-y-PP-2026'
export ENABLE_EXTERNAL_GPU='false'

git clone --branch dev "https://github.com/$GH_REPO.git"
cd INTEGRADOR-SD-y-PP-2026
gcloud config set project "$GCP_PROJECT_ID"
gcloud services enable serviceusage.googleapis.com storage.googleapis.com \
  cloudresourcemanager.googleapis.com --project="$GCP_PROJECT_ID"
gcloud auth application-default print-access-token >/dev/null || gcloud auth application-default login
gcloud storage buckets create "gs://$STATE_BUCKET" --project="$GCP_PROJECT_ID" \
  --location="$REGION" --uniform-bucket-level-access
gcloud storage buckets update "gs://$STATE_BUCKET" --versioning --public-access-prevention

# Este comando usa la sesión de GitHub CLI. También podés copiar el ID numérico
# de la respuesta de https://api.github.com/repos/OWNER/REPO.
export REPOSITORY_ID=$(gh api "repos/$GH_REPO" --jq .id)
test -n "$REPOSITORY_ID"

tofu -chdir=Pilar3/infra init -backend-config="bucket=$STATE_BUCKET"
tofu -chdir=Pilar3/infra plan -out=stickerchain.tfplan \
  -var="project_id=$GCP_PROJECT_ID" -var="github_repository_id=$REPOSITORY_ID" \
  -var="region=$REGION" -var="zone=$ZONE" -var="enable_external_gpu=$ENABLE_EXTERNAL_GPU"
tofu -chdir=Pilar3/infra show stickerchain.tfplan
tofu -chdir=Pilar3/infra apply stickerchain.tfplan
```

El proveedor de Google necesita Cloud Resource Manager para consultar el proyecto y habilitar las demás APIs. Si `apply` informa `SERVICE_DISABLED` para `cloudresourcemanager.googleapis.com`, ejecutá el comando `gcloud services enable` de arriba, esperá a que se propague la activación y generá un plan nuevo usando el mismo bucket. [Activar APIs de Google Cloud](https://docs.cloud.google.com/sdk/gcloud/reference/services/enable)

Si ya creaste los grupos con discos de 100 GB y falta un nodo por `QUOTA_EXCEEDED` en `SSD_TOTAL_GB`, actualizá el checkout y generá un plan nuevo sobre el mismo estado. Revisá que los cambios de discos afecten solo a `applications` e `infrastructure`. Aplicá ese plan con `tofu -chdir=Pilar3/infra apply -parallelism=1 stickerchain.tfplan` para actualizar un grupo por vez. GKE recrea las máquinas al cambiar los discos de arranque. Verificá los tres nodos `Ready` antes de habilitar el release. [Cambiar el disco de arranque de un grupo](https://docs.cloud.google.com/kubernetes-engine/docs/how-to/node-pools#change_machine_attributes)

Elegí `true` en `ENABLE_EXTERNAL_GPU` si ya vas a reservar la IP regional de AMQPS. También podés habilitarla después con otro plan y el mismo backend. Los nodos de GKE son privados y su plano de control usa el endpoint DNS con IAM. OpenTofu crea cuentas distintas para compilar, desplegar y leer las imágenes. GitHub intercambia su identidad OIDC por credenciales temporarias y el permiso de despliegue está ligado al entorno `production` de la rama `dev`. [Acceso DNS a GKE](https://docs.cloud.google.com/kubernetes-engine/docs/how-to/latest/network-isolation) · [Federación para pipelines](https://docs.cloud.google.com/iam/docs/workload-identity-federation-with-deployment-pipelines)

## 3. Crear secretos dentro de GKE y publicar el DNS

Reemplazá los dominios y reservá una carpeta privada fuera del repositorio. Conservá copias seguras de la CA y las claves. GitHub recibe nombres y direcciones de infraestructura como **Variables**, no el contenido de esos archivos.

```bash
export WEB_DOMAIN='stickerchain.tu-dominio.example'
export BROKER_DOMAIN='broker.tu-dominio.example'
export STICKERCHAIN_SECRETS_DIR="$HOME/.stickerchain-production"

tofu -chdir=Pilar3/infra output -json github_variables
export GKE_CLUSTER_NAME=$(tofu -chdir=Pilar3/infra output -json github_variables | jq -r .GKE_CLUSTER_NAME)
export GKE_LOCATION=$(tofu -chdir=Pilar3/infra output -json github_variables | jq -r .GKE_LOCATION)
export GCP_DEPLOY_SERVICE_ACCOUNT=$(tofu -chdir=Pilar3/infra output -json github_variables | jq -r .GCP_DEPLOY_SERVICE_ACCOUNT)
gcloud container clusters get-credentials "$GKE_CLUSTER_NAME" --location="$GKE_LOCATION" \
  --project="$GCP_PROJECT_ID" --dns-endpoint
export GKE_CONTEXT=$(kubectl config current-context)
kubectl --context "$GKE_CONTEXT" get nodes
bash Pilar3/deploy/bootstrap-gke.sh
tofu -chdir=Pilar3/infra output -raw web_ip
```

El script crea el namespace `stickerchain`, la clave del emisor QR, las credenciales internas de RabbitMQ, un certificado AMQPS para `BROKER_DOMAIN` y el rol de despliegue. El alcance del rol es ese namespace. En tu proveedor DNS, creá un registro **A** directo para `WEB_DOMAIN` con la IP de `web_ip`. El certificado web lo emite GKE cuando el Ingress y el DNS coinciden. Si usás un proveedor con proxy, el nombre debe resolver directamente al balanceador de GKE durante la emisión. [Certificados administrados para Ingress](https://docs.cloud.google.com/kubernetes-engine/docs/how-to/managed-certs)

## 4. Activar el primer despliegue

En GitHub, creá el entorno **`production`** y limitá los despliegues a la rama **`dev`**. En **Settings → Secrets and variables → Actions → Variables**, cargá las salidas de `github_variables` y `WEB_DOMAIN`. Para arrancar solo con CPU, dejá vacías `GKE_AMQPS_IP` y `ALE_EGRESS_CIDRS`. Los dos valores se cargan juntos cuando se habilita Ale. Podés pegar los valores desde la consola o usar estos comandos:

```bash
tofu -chdir=Pilar3/infra output -json github_variables |
  jq -r 'to_entries[] | select(.key != "GKE_AMQPS_IP" and .value != "") | [.key,.value] | @tsv' |
  while IFS=$'\t' read -r key value; do
    gh variable set "$key" --repo "$GH_REPO" --body "$value"
  done
gh variable set WEB_DOMAIN --repo "$GH_REPO" --body "$WEB_DOMAIN"
gh variable set RELEASE_ENABLED --repo "$GH_REPO" --body true
```

Cualquier push posterior a `dev` compila las cinco imágenes, las etiqueta con el SHA y la ejecución de Actions, y aplica una sola versión coherente a GKE. Desde tu checkout, si ya subiste todos los cambios, podés disparar la primera ejecución mediante un commit vacío. Si el workflow también existe en la rama por defecto de GitHub, podés usar **Run workflow** y elegir `dev`.

```powershell
git commit --allow-empty -m "Inicia el despliegue de StickerChain"
git push origin HEAD:dev
```

El rollout de los pods puede terminar antes que el alta del certificado. Consultá desde Cloud Shell:

```bash
kubectl --context "$GKE_CONTEXT" -n stickerchain get pods,pvc,hpa,ingress,managedcertificate
kubectl --context "$GKE_CONTEXT" -n stickerchain describe managedcertificate stickerchain-web
curl --fail "https://$WEB_DOMAIN/healthz"
curl --fail "https://$WEB_DOMAIN/proxy-api/album_template" | jq '.equipos | length'
curl --fail "https://$WEB_DOMAIN/proxy-api/live_market/listings"
```

El acceso público queda limitado al frontend y a las rutas de aplicación incluidas en el proxy. La coordinación Bully, el TRP, Redis, AMQP interno y la consola de RabbitMQ quedan en redes internas.

## 5. Conectar el clúster GPU de Ale

1. Pedile a Ale el namespace autorizado, la IP pública fija de salida de los nodos y la configuración del runtime NVIDIA. La persona que administra ese clúster comprueba que Kubernetes anuncia `nvidia.com/gpu` y que el driver y el hardware pueden ejecutar la imagen CUDA 12.4. El manifiesto usa una GPU y reemplaza el pod anterior antes de iniciar el nuevo para funcionar con una sola placa. [NVIDIA Device Plugin](https://github.com/NVIDIA/k8s-device-plugin) · [Compatibilidad de CUDA](https://docs.nvidia.com/deploy/cuda-compatibility/)
2. Usá `enable_external_gpu=true` en el plan de OpenTofu si todavía no reservaste la IP regional. En el DNS, apuntá `BROKER_DOMAIN` a la IP que devuelve `tofu -chdir=Pilar3/infra output -json github_variables | jq -r .GKE_AMQPS_IP`. En GitHub, cargá `GKE_AMQPS_IP` y `ALE_EGRESS_CIDRS`, por ejemplo `198.51.100.20/32` como formato. Usá únicamente las IPv4 de salida confirmadas por Ale. Otro push aplica el balanceador para el puerto **5671**.
3. En GKE, ejecutá `bash Pilar3/deploy/bootstrap-broker-user.sh`. Crea un usuario de RabbitMQ para el minero con acceso a las colas de tareas y soluciones. El script guarda `gpu-broker-url` y `broker-ca.crt` en tu carpeta privada. Compartí esos dos archivos con Ale por el medio seguro que acuerden. La clave privada de la CA queda bajo custodia de quien administra GKE. [RabbitMQ TLS](https://www.rabbitmq.com/docs/ssl)
4. En el contexto y namespace autorizados por Ale, instalá el secreto del broker. Si Ale ya tiene un mecanismo de extracción del registro, configurá `stickerchain-registry` mediante ese mecanismo. Para la opción con clave JSON, el administrador de Google Cloud usa **solo** la cuenta que devuelve `tofu output -raw gpu_pull_service_account`. Esa cuenta es lectora únicamente del repositorio de imágenes. Usá una clave solo si la política del proyecto lo permite y rotala desde IAM. [Autenticación de Artifact Registry](https://docs.cloud.google.com/artifact-registry/docs/docker/authentication)

```bash
# En una máquina con ambos archivos y acceso autorizado al namespace de Ale.
export ALE_KUBE_CONTEXT='contexto-entregado-por-ale'
export ALE_NAMESPACE='namespace-entregado-por-ale'
export GPU_FILES_DIR='ruta-privada-con-url-y-ca'
kubectl --context "$ALE_KUBE_CONTEXT" -n "$ALE_NAMESPACE" create secret generic stickerchain-gpu-broker \
  --from-file="url=$GPU_FILES_DIR/gpu-broker-url" \
  --from-file="ca.crt=$GPU_FILES_DIR/broker-ca.crt" \
  --dry-run=client -o yaml | kubectl --context "$ALE_KUBE_CONTEXT" -n "$ALE_NAMESPACE" apply -f -
```

```bash
# Solo para la opción de clave JSON. Ejecutar con una cuenta autorizada a emitirla.
export ARTIFACT_REGISTRY_HOST="$REGION-docker.pkg.dev"
export GPU_PULL_ACCOUNT=$(tofu -chdir=Pilar3/infra output -raw gpu_pull_service_account)
registry_config=$(mktemp -d)
chmod 700 "$registry_config"
gcloud iam service-accounts keys create "$registry_config/pull-key.json" \
  --iam-account="$GPU_PULL_ACCOUNT" --project="$GCP_PROJECT_ID"
jq -n --arg registry "$ARTIFACT_REGISTRY_HOST" --rawfile password "$registry_config/pull-key.json" \
  '{auths: {($registry): {auth: ("_json_key:" + $password | @base64)}}}' \
  > "$registry_config/config.json"
kubectl --context "$ALE_KUBE_CONTEXT" -n "$ALE_NAMESPACE" create secret generic stickerchain-registry \
  --type=kubernetes.io/dockerconfigjson --from-file=".dockerconfigjson=$registry_config/config.json" \
  --dry-run=client -o yaml | kubectl --context "$ALE_KUBE_CONTEXT" -n "$ALE_NAMESPACE" apply -f -
rm -f "$registry_config/pull-key.json" "$registry_config/config.json"
rmdir "$registry_config"
```

5. Para automatizar Ale, registrá un runner Linux x64 dedicado con la etiqueta **`stickerchain-ale`** en **Settings → Actions → Runners**. El proceso del runner necesita Python 3, `kubectl` y un contexto autorizado en ese namespace para aplicar y monitorear el Deployment. Creá el entorno **`ale-production`**, habilitá solo `dev` y configurá `ALE_KUBE_CONTEXT`, `ALE_NAMESPACE` y `ALE_DEPLOY_ENABLED=true` como variables del repositorio. Si Ale requiere una RuntimeClass, cargá su nombre en `ALE_RUNTIME_CLASS`. Restringí el runner al repositorio y al flujo autorizado en la configuración de GitHub. [Runners administrados por el equipo](https://docs.github.com/en/actions/hosting-your-own-runners/managing-self-hosted-runners/adding-self-hosted-runners)

Comprobá el acceso desde la red de Ale y luego generá una operación válida desde el frontend:

```bash
openssl s_client -connect "$BROKER_DOMAIN:5671" -servername "$BROKER_DOMAIN" \
  -verify_hostname "$BROKER_DOMAIN" -verify_return_error -CAfile "$GPU_FILES_DIR/broker-ca.crt" </dev/null
kubectl --context "$ALE_KUBE_CONTEXT" -n "$ALE_NAMESPACE" logs deployment/worker-gpu-deployment --tail=50
kubectl --context "$GKE_CONTEXT" -n stickerchain logs -l app=nct --prefix --tail=60
```

Los logs del minero muestran que se conectó y qué candidatos resolvió. Buscá el mismo ID en el NCT para confirmar que esa prueba cerró un bloque. RabbitMQ les da prioridad de consumo a los workers GPU y el CPU toma trabajo disponible, incluso mientras una GPU está ocupada.

## 6. Prueba de aceptación y operación

- Generá un QR de producción con `kubectl --context "$GKE_CONTEXT" -n stickerchain exec nct-statefulset-0 -- python Pilar2/generar_qr_valido.py`. Canjealo desde la web y comprobá que el bloque confirma el saldo. Generá dos QR si querés probar dos sobres en una sola compra. El código QR emitido es de un solo uso.
- Probá el mercado directo y Live Market con dos billeteras de prueba. Verificá la propiedad final de los ejemplares en el álbum.
- Para la demo de failover, identificá primero el NCT líder con `kubectl exec` sobre cada pod y una consulta a `http://127.0.0.1:8000/bully/heartbeat`. Desafiá la caída solo en un entorno autorizado y verificá que otro NCT continúe confirmando operaciones.
- Conservá respaldos verificables de los discos persistentes y guardá las claves en un almacén administrado. Redis y RabbitMQ usan un PVC y una réplica cada uno. La tolerancia a la caída de un NCT no sustituye el respaldo ni la recuperación de esos datos.
- Para volver a una versión, usá un tag anterior confirmado en ambos clústeres y `python3 Pilar3/deploy/render.py gke --tag "$TAG_ANTERIOR"` o el mismo comando con `ale`, aplicando cada resultado con su contexto. Verificá compatibilidad de la versión anterior con los datos ya escritos. Antes de rotar la contraseña interna de RabbitMQ existente, actualizá el usuario en el broker y coordiná la actualización del Secret y de los pods consumidores. Renovar el certificado AMQPS requiere actualizar el Secret y reiniciar RabbitMQ. Conservá la CA usada por Ale.
