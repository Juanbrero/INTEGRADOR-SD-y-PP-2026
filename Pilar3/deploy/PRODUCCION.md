# StickerChain en producción

GKE aloja el frontend, tres NCT con identidades estables, el TRP, Redis, RabbitMQ y el minero CPU. El cálculo CUDA se ejecuta durante una reserva en InferHive. El frontend publica la web y la API en el mismo dominio HTTPS. La PC conecta la cola de RabbitMQ en GKE con el pod de InferHive mediante dos reenvíos de puertos. Usamos AMQPS para comunicarnos con la cola. Bully prioriza al NCT con mayor ID disponible. Una concesión con vencimiento en Redis limita la confirmación de bloques al líder vigente.

| Quién | Qué aporta |
| --- | --- |
| Administrador de Google Cloud | Proyecto nuevo, cuenta de facturación activa y permisos para crear infraestructura, cuentas de servicio e IAM. |
| Administrador de GitHub | Acceso al repositorio y a sus variables y entornos. |
| Acceso web | Un nombre que apunte a la IP del sitio, como el que ya usamos para HTTPS en GKE. |
| PC del grupo | Cliente Python, acceso aprobado a InferHive y una reserva para pods con GPU. La cuenta de Google de la demo necesita acceso al clúster y permiso para abrir el túnel del pod de RabbitMQ. |

La infraestructura crea nodos, discos, Cloud NAT y balanceadores con facturación. Revisá el plan antes de aplicarlo y usá un proyecto y un bucket de estado nuevos si no podés recuperar los anteriores. Una instalación nueva arranca con Redis vacío. Las credenciales y la cadena que quedaron en otro entorno requieren su propio respaldo para migrarse. [Precios de GKE](https://cloud.google.com/kubernetes-engine/pricing)

Los grupos `applications` e `infrastructure` usan discos de arranque `pd-balanced` de 30 GB por nodo. Los tres nodos iniciales consumen 90 GB de la cuota regional `SSD_TOTAL_GB`. El máximo configurado de seis nodos consume 180 GB en discos de arranque. Redis y RabbitMQ piden volúmenes persistentes propios. [Cuotas de discos de Compute Engine](https://docs.cloud.google.com/compute/resource-usage#disk_quotas)

## 1. Subir los cambios a la rama correcta

La rama de trabajo local se llama `main` y sigue a `origin/dev`. GitHub Actions toma el código de **`dev`**. Subí los cambios revisados a esa rama con el despliegue todavía desactivado. La primera configuración puede hacerse en Google Cloud Shell, con `gcloud`, `kubectl`, `jq`, `openssl`, OpenTofu **1.10.7** y, si preferís configurar GitHub por terminal, `gh`. [Instalación de OpenTofu](https://opentofu.org/docs/intro/install/) · [Instalación de GitHub CLI](https://cli.github.com/)

```powershell
git status -sb
git push origin HEAD:dev
```

El push publica los commits ya hechos. Revisá y registrá los cambios en Git antes de ejecutarlo. La variable de repositorio `RELEASE_ENABLED` activa el release solamente cuando vale `true`. Para probar el código sin desplegar, agregamos `[solo ci]` al mensaje del último commit del push. Esto mantiene el escaneo y las pruebas. El inicio manual desde Actions sigue disponible cuando activamos `RELEASE_ENABLED`. Las validaciones de infraestructura no requieren autenticación de Google.

## 2. Crear GKE, el registro de imágenes y las identidades de GitHub

### Recuperar el proyecto existente después de desmontarlo

En `stickerchain26` eliminamos el clúster, la red, la IP, el registro y el bucket que guardaba el estado de OpenTofu. Conservamos las cuentas de servicio y el acceso de GitHub. Antes de recrear el resto, volvemos a registrar esas identidades en el estado. Esto se hace una vez, desde Cloud Shell. Si el estado ya existe, reutilizamos su bucket y omitimos la creación y las importaciones. Para una instalación desde cero usamos el apartado siguiente.

Partimos de una copia nueva de `dev` para no mezclar los archivos de la prueba anterior. El nombre del bucket debe ser único. Usamos el mismo nombre cada vez que volvemos a abrir esta sesión.

```bash
export PATH="$HOME/.local/bin:$PATH"
export GCP_PROJECT_ID=stickerchain26
export GH_REPO=Juanbrero/INTEGRADOR-SD-y-PP-2026
export REGION=us-central1 ZONE=us-central1-a
export STATE_BUCKET=stickerchain26-tofu-demo-962817513130
gcloud config set project "$GCP_PROJECT_ID"
gh auth status
tofu version
git clone --branch dev --recurse-submodules "https://github.com/$GH_REPO.git" "$HOME/stickerchain-demo"
cd "$HOME/stickerchain-demo"
export TF_VAR_project_id="$GCP_PROJECT_ID"
export TF_VAR_github_repository_id=$(gh api "repos/$GH_REPO" --jq .id)
echo "$TF_VAR_github_repository_id"
gcloud storage buckets list --project="$GCP_PROJECT_ID"
gcloud iam service-accounts list --project="$GCP_PROJECT_ID" --format="table(email,disabled)"
gcloud iam workload-identity-pools providers list --location=global --workload-identity-pool=stickerchain-github
```

Verificamos el ID del repositorio `1488934574`, las cuentas `stickerchain-nodes`, `stickerchain-build`, `stickerchain-deploy` y el proveedor `github`. La cuenta antigua `stickerchain-gpu-pull` ya no se utiliza. Si el ID no coincide o alguna identidad figura deshabilitada, revisamos el proyecto antes de seguir.

Si no hay un bucket con el estado de esta instalación, creamos uno privado. Guardar el estado en Google Cloud puede consumir crédito de almacenamiento.

```bash
gcloud storage buckets create "gs://$STATE_BUCKET" --project="$GCP_PROJECT_ID" --location="$REGION" --uniform-bucket-level-access --public-access-prevention
gcloud storage buckets update "gs://$STATE_BUCKET" --versioning
```

Inicializamos OpenTofu y revisamos qué recursos reconoce. En el primer uso, el estado está vacío.

```bash
gcloud auth application-default print-access-token >/dev/null || gcloud auth application-default login
tofu -chdir=Pilar3/infra init -reconfigure -backend-config="bucket=$STATE_BUCKET"
tofu -chdir=Pilar3/infra state list
```

Para cada identidad existente que falte en el estado, ejecutamos su línea de importación. Si falla una importación, revisamos el error antes de aplicar el plan. Las APIs y los permisos individuales del proyecto se vuelven a declarar en el plan sin eliminar otros permisos.

```bash
tofu -chdir=Pilar3/infra import 'google_service_account.identity["nodes"]' "projects/$GCP_PROJECT_ID/serviceAccounts/stickerchain-nodes@$GCP_PROJECT_ID.iam.gserviceaccount.com"
tofu -chdir=Pilar3/infra import 'google_service_account.identity["build"]' "projects/$GCP_PROJECT_ID/serviceAccounts/stickerchain-build@$GCP_PROJECT_ID.iam.gserviceaccount.com"
tofu -chdir=Pilar3/infra import 'google_service_account.identity["deploy"]' "projects/$GCP_PROJECT_ID/serviceAccounts/stickerchain-deploy@$GCP_PROJECT_ID.iam.gserviceaccount.com"
tofu -chdir=Pilar3/infra import google_iam_workload_identity_pool.github "projects/$GCP_PROJECT_ID/locations/global/workloadIdentityPools/stickerchain-github"
tofu -chdir=Pilar3/infra import google_iam_workload_identity_pool_provider.github "projects/$GCP_PROJECT_ID/locations/global/workloadIdentityPools/stickerchain-github/providers/github"
tofu -chdir=Pilar3/infra plan -out=stickerchain.tfplan
```

Revisamos que el plan conserve las identidades importadas, que no proponga destruir recursos y que incluya los dos grupos de nodos. La siguiente orden crea recursos facturables. La ejecutamos al iniciar la práctica, con tiempo suficiente para probar y desmontar el sistema.

```bash
tofu -chdir=Pilar3/infra apply -parallelism=1 stickerchain.tfplan
export WEB_IP=$(tofu -chdir=Pilar3/infra output -raw web_ip)
export WEB_DOMAIN="stickerchain.${WEB_IP//./-}.sslip.io"
echo "$WEB_DOMAIN"
dig +short "$WEB_DOMAIN"
```

Si la dirección resuelta coincide con la IP nueva, seguimos en el paso 3 conservando este `WEB_DOMAIN`. La dirección de la primera prueba ya no nos pertenece. En esta instalación usamos una carpeta de secretos nueva, fuera del repositorio, y conservamos esa misma carpeta para configurar el usuario del minero.

### Instalación en un proyecto nuevo

Creá un proyecto nuevo en la consola de Google Cloud, vinculalo a facturación y abrí Cloud Shell con la cuenta administradora. Si vas a usar `gh` en los ejemplos, iniciá sesión allí con `gh auth login`. Para clonar un repositorio privado por HTTPS con esa sesión, ejecutá también `gh auth setup-git`. Elegí un nombre de bucket globalmente único. Editá las variables del ejemplo y mantené la misma región para el estado, el registro y la zona de GKE.

```bash
export GCP_PROJECT_ID='tu-project-id'
export REGION='us-central1'
export ZONE='us-central1-a'
export STATE_BUCKET='tu-bucket-unico-para-stickerchain'
export GH_REPO='Juanbrero/INTEGRADOR-SD-y-PP-2026'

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
  -var="region=$REGION" -var="zone=$ZONE"
tofu -chdir=Pilar3/infra show stickerchain.tfplan
tofu -chdir=Pilar3/infra apply stickerchain.tfplan
```

El proveedor de Google necesita Cloud Resource Manager para consultar el proyecto y habilitar las demás APIs. Si `apply` informa `SERVICE_DISABLED` para `cloudresourcemanager.googleapis.com`, ejecutá el comando `gcloud services enable` de arriba, esperá a que se propague la activación y generá un plan nuevo usando el mismo bucket. [Activar APIs de Google Cloud](https://docs.cloud.google.com/sdk/gcloud/reference/services/enable)

Si ya creaste los grupos con discos de 100 GB y falta un nodo por `QUOTA_EXCEEDED` en `SSD_TOTAL_GB`, actualizá el checkout y generá un plan nuevo sobre el mismo estado. Revisá que los cambios de discos afecten solo a `applications` e `infrastructure`. Aplicá ese plan con `tofu -chdir=Pilar3/infra apply -parallelism=1 stickerchain.tfplan` para actualizar un grupo por vez. GKE recrea las máquinas al cambiar los discos de arranque. Verificá los tres nodos `Ready` antes de habilitar el release. [Cambiar el disco de arranque de un grupo](https://docs.cloud.google.com/kubernetes-engine/docs/how-to/node-pools#change_machine_attributes)

La comunicación entra por la API autenticada de Kubernetes y RabbitMQ no requiere una IP pública. Los nodos de GKE son privados y su plano de control usa el endpoint DNS con IAM. OpenTofu crea cuentas distintas para compilar, desplegar y leer las imágenes. GitHub intercambia su identidad OIDC por credenciales temporarias y el permiso de despliegue está ligado al entorno `production` de la rama `dev`. [Acceso DNS a GKE](https://docs.cloud.google.com/kubernetes-engine/docs/how-to/latest/network-isolation) · [Federación para pipelines](https://docs.cloud.google.com/iam/docs/workload-identity-federation-with-deployment-pipelines)

## 3. Crear secretos dentro de GKE y publicar el DNS

Reemplazá los dominios y reservá una carpeta privada fuera del repositorio. Conservá copias seguras de la CA y las claves. GitHub recibe nombres y direcciones de infraestructura como **Variables**, no el contenido de esos archivos.

```bash
export WEB_DOMAIN="${WEB_DOMAIN:-stickerchain.tu-dominio.example}"
export BROKER_DOMAIN='broker.stickerchain.internal'
export STICKERCHAIN_SECRETS_DIR="$HOME/.stickerchain-demo-gke"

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

En GitHub, creá el entorno **`production`** y limitá los despliegues a la rama **`dev`**. En **Settings → Secrets and variables → Actions → Variables**, cargá las salidas de `github_variables` y `WEB_DOMAIN`. El acceso a InferHive queda en la PC. El workflow no crea reservas ni inicia pods en el clúster del curso. Podés pegar los valores desde la consola o usar estos comandos:

```bash
tofu -chdir=Pilar3/infra output -json github_variables |
  jq -r 'to_entries[] | select(.value != "") | [.key,.value] | @tsv' |
  while IFS=$'\t' read -r key value; do
    gh variable set "$key" --repo "$GH_REPO" --body "$value"
  done
gh variable set WEB_DOMAIN --repo "$GH_REPO" --body "$WEB_DOMAIN"
gh variable set RELEASE_ENABLED --repo "$GH_REPO" --body true
```

Los cambios en `dev` pasan por Gitleaks y las pruebas automatizadas. Con `RELEASE_ENABLED=true`, la release compila las cinco imágenes, las etiqueta con el SHA y el ID de ejecución y aplica la misma versión a GKE. Primero se actualizan Redis y RabbitMQ y se espera a que estén listas sus réplicas. Después se actualizan el coordinador, el TRP, el minero CPU y la web. El disparo manual se hace desde **Run workflow** sobre `dev`.

```bash
gh workflow run 2_build_images.yml --repo "$GH_REPO" --ref dev
```

El rollout de los pods puede terminar antes que el alta del certificado. Consultá desde Cloud Shell:

```bash
kubectl --context "$GKE_CONTEXT" -n stickerchain get pods,pvc,hpa,ingress,managedcertificate
kubectl --context "$GKE_CONTEXT" -n stickerchain describe managedcertificate stickerchain-web
curl --fail "https://$WEB_DOMAIN/healthz"
curl --fail "https://$WEB_DOMAIN/proxy-api/album_template" | jq '.equipos | length'
curl --fail "https://$WEB_DOMAIN/proxy-api/live_market/listings"
curl --fail "https://$WEB_DOMAIN/proxy-api/status" | jq
```

El acceso público queda limitado al frontend y a las rutas de aplicación incluidas en el proxy. La coordinación Bully, el TRP, Redis, AMQP interno y la consola de RabbitMQ quedan en redes internas.

El estado público responde `200` si están disponibles el coordinador, el TRP, Redis, RabbitMQ y al menos un minero. Responde `503` con el detalle del servicio afectado cuando se degrada. El recolector de GKE reúne los registros de los contenedores en Cloud Logging. Cloud Monitoring incluye el tablero **StickerChain - Operación** y la alerta de uso sostenido de CPU. La siguiente verificación en GKE consiste en comprobar que aparecen series de las réplicas y registros `mining_task` del namespace `stickerchain`. [Registros de GKE](https://cloud.google.com/kubernetes-engine/docs/concepts/about-logs)

## 5. Conectar InferHive a GKE

La [guía de InferHive](INFERHIVE.md) cubre el acceso al clúster del curso, la reserva, el inicio del pod y su cierre. Antes de reservar, preparamos el acceso a RabbitMQ desde la PC. Usamos una terminal para el túnel de GKE y otras para la conexión de InferHive. Cada clúster tiene su propio kubeconfig. Para esta modalidad se necesita Python con las dependencias del proyecto y una instalación local de `gcloud` con `gke-gcloud-auth-plugin` y `kubectl`. CUDA se ejecuta en el pod. [Acceso a GKE desde la terminal](https://docs.cloud.google.com/kubernetes-engine/docs/how-to/cluster-access-for-kubectl)

### Preparar el acceso de RabbitMQ

Se necesita GKE en funcionamiento con el pod `rabbitmq-0` en `Running`. Desde Cloud Shell se usa la carpeta privada creada en el alta. `BROKER_DOMAIN` debe coincidir con el nombre del certificado activo, que puede seguir siendo `broker.stickerchain.internal`. Para el túnel ese nombre se usa al verificar el certificado y no necesita un registro DNS público.

```bash
export GKE_CONTEXT='gke_stickerchain26_us-central1-a_stickerchain-cluster'
export STICKERCHAIN_SECRETS_DIR="$HOME/.stickerchain-demo-gke"
export BROKER_DOMAIN='broker.stickerchain.internal'
kubectl --context "$GKE_CONTEXT" -n stickerchain get pod rabbitmq-0
bash Pilar3/deploy/bootstrap-broker-user.sh
```

Se descargan desde Cloud Shell solo `gpu-broker-url` y `broker-ca.crt` y se guardan juntos en una carpeta privada de Windows, por ejemplo `$HOME\.stickerchain-gpu`. El primero contiene la credencial limitada del minero. El segundo es el certificado público de la CA con el que se comprueba el servidor; la clave privada de la CA se conserva en su ubicación original.

### Conectar el minero y mostrar la prueba

En una primera ventana de PowerShell se autentica la cuenta autorizada del proyecto y se deja abierto el túnel. La instalación de algunos paquetes de Google Cloud ya incluye el plugin de GKE. `gke-gcloud-auth-plugin --version` permite comprobarlo. El túnel apunta directamente a `rabbitmq-0` porque el puerto TLS no figura en el Service interno.

```powershell
$env:KUBECONFIG = Join-Path $HOME ".kube\stickerchain-gke.config"
gcloud auth login
gcloud container clusters get-credentials stickerchain-cluster --project=stickerchain26 --location=us-central1-a --dns-endpoint
kubectl --context=gke_stickerchain26_us-central1-a_stickerchain-cluster -n stickerchain auth can-i create pods --subresource=portforward
kubectl --context=gke_stickerchain26_us-central1-a_stickerchain-cluster -n stickerchain port-forward --address=127.0.0.1 pod/rabbitmq-0 15671:5671
```

La consulta de permisos debería responder `yes`. Cuando aparece `Forwarding from 127.0.0.1:15671 -> 5671`, mantenemos ese túnel abierto y seguimos los pasos de InferHive. Con el pod listo y el puerto 18787 disponible iniciamos el cliente desde la raíz del repositorio.

```powershell
.\Pilar3\deploy\run-gpu-worker.ps1 -InferHive -SecretsDirectory (Join-Path $HOME '.stickerchain-gpu')
```

El mensaje esperado es `Worker gpu conectado a RabbitMQ`. Al generar una operación desde la web, el minero muestra `Prueba gpu encontrada para ...` y el NCT debe registrar **el mismo candidato** como confirmado por `stickerchain-inferhive`. Si ganó un minero CPU, se vuelve a generar una operación de prueba. En la versión con el endpoint de estado, `/proxy-api/status` muestra un minero GPU disponible mientras recibe sus mensajes de presencia.

```bash
kubectl --context "$GKE_CONTEXT" -n stickerchain logs -l app=nct --prefix --tail=100
```

### Retirar el minero

Seguimos el [cierre de InferHive](INFERHIVE.md#5-cerrar-y-comprobar-los-recursos) y cerramos también el túnel a RabbitMQ con **Ctrl+C**. El entorno GKE sigue generando sus propios costos mientras está activo. El minero CPU queda a cargo de las tareas en GKE. El contador GPU puede tardar hasta 45 segundos en actualizarse y el estado de la web debería seguir disponible mediante CPU. Para una demo breve, la PC solo necesita acceso mientras dura la prueba.

## 6. Prueba de aceptación y operación

- Generá un QR de producción con `kubectl --context "$GKE_CONTEXT" -n stickerchain exec nct-statefulset-0 -- python Pilar2/generar_qr_valido.py`. Canjealo desde la web y comprobá que el bloque confirma el saldo. Generá dos QR si querés probar dos sobres en una sola compra. El código QR emitido es de un solo uso.
- Probá el mercado directo y Live Market con dos billeteras de prueba. Verificá la propiedad final de los ejemplares en el álbum.
- Para la demo de failover, identificá primero el NCT líder con `kubectl exec` sobre cada pod y una consulta a `http://127.0.0.1:8000/bully/heartbeat`. Desafiá la caída solo en un entorno autorizado y verificá que otro NCT continúe confirmando operaciones.
- Conservá respaldos verificables de los discos persistentes y guardá las claves en un almacén administrado. Redis y RabbitMQ usan un PVC y una réplica cada uno. La tolerancia a la caída de un NCT no sustituye el respaldo ni la recuperación de esos datos.
- Para recuperar una versión confirmada de GKE se genera el manifiesto con `python3 Pilar3/deploy/render.py gke --tag "$TAG_ANTERIOR"` y se aplica con el contexto de GKE. Verificá compatibilidad de la versión anterior con los datos ya escritos. Antes de rotar la contraseña interna de RabbitMQ existente, actualizá el usuario en el broker y coordiná la actualización del Secret y de los pods consumidores. Renovar el certificado AMQPS requiere actualizar el Secret y reiniciar RabbitMQ. La CA que usa el minero de la PC se conserva para verificar el certificado renovado.
