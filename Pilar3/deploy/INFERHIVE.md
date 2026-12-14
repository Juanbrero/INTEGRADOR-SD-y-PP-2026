# GPU de InferHive para StickerChain

**El 14 de diciembre de 2026 comprobamos el acceso al clúster del curso.** Consultamos dos veces nuestro espacio y cerramos la conexión. No creamos pods ni reservamos una GPU. El [registro de la prueba](../../ENTREGA.md#primer-acceso-a-inferhive) incluye el resultado para la presentación.

Para repetir solamente la conexión hacemos el paso 1 y cerramos el túnel. Los pasos 2 a 5 describen la próxima prueba con el álbum. La opción **Reserve GPU** permite elegir un horario para ejecutar nuestro propio programa. **Rent now** inicia una instancia desde el portal y ocupa la ventana de GPU.

La PC recibe las tareas de RabbitMQ y le pasa al pod únicamente el resumen del bloque, el prefijo y el rango de números a probar. La GPU ejecuta el código CUDA del Hit 7. La PC comprueba el resultado y lo devuelve a RabbitMQ. El coordinador vuelve a verificar la prueba antes de confirmar el bloque. Durante la demo la PC queda encendida y conectada a Internet.

El pod escucha en su propia dirección local. Llegamos a él con [kubectl port-forward](https://kubernetes.io/docs/reference/kubectl/generated/kubectl_port-forward/). El cálculo no requiere que el pod salga por el proxy de InferHive ni que RabbitMQ esté publicado en Internet. Mantenemos los datos de las billeteras, la clave de los QR, el kubeconfig y las credenciales de Google y RabbitMQ fuera del nodo compartido. En un nodo comunitario el propietario puede ver lo que corre en él.

## 1. Acceso sin gastar una ventana de GPU

Desde **Home → Advanced: kubectl and GPU reservations** descargamos dos archivos. Los guardamos en Descargas, fuera del repositorio.

| Archivo | Para qué lo usamos |
| --- | --- |
| `juan-brero.kubeconfig` | Identifica nuestra cuenta y el espacio asignado para el trabajo. Contiene una credencial privada. Nunca lo mostramos en pantalla ni lo subimos a GitHub. |
| `connect.ps1` | Abre el camino entre la PC y el clúster y consulta los programas que tenemos en ejecución. |

El portal indicaba que el archivo de acceso vence el **20 de diciembre de 2026**. También mostraba esa fecha como fin del curso. Si cambia la fecha de la presentación, verificamos con la cátedra hasta cuándo tendremos acceso.

**Ventana 1.** Abrimos PowerShell en la raíz del proyecto. `kubectl` permite hablar con el clúster y `cloudflared` crea la conexión segura. En nuestra PC guardamos una copia de [Cloudflare](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/downloads/) en `bin`. El cambio de ruta solo dura en esta ventana.

```powershell
$env:Path = "$(Resolve-Path .\bin);$env:Path"
kubectl version --client
cloudflared --version
$carpeta = 'D:\Users\Juaan\Downloads'
$cfg = Join-Path $carpeta 'juan-brero.kubeconfig'
Test-Path -LiteralPath $cfg
Test-Path -LiteralPath (Join-Path $carpeta 'connect.ps1')
```

Comprobamos que aparecen las versiones de los dos programas y dos resultados `True`. Antes de conectar, verificamos que el puerto 1234 esté libre. Guardamos el proceso iniciado por el script para poder cerrar solo ese túnel al terminar.

```powershell
if ([Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpListeners().Port -contains 1234) {
    throw 'El puerto 1234 ya estaba ocupado. Revisar la conexión anterior.'
}
$inicio = Get-Date
powershell -NoProfile -ExecutionPolicy Bypass -File "$carpeta\connect.ps1" -Kubeconfig "$cfg" -TunnelHost k8s-inferhive.impulsate.lat
$puerto = Get-NetTCPConnection -LocalAddress 127.0.0.1 -LocalPort 1234 -State Listen
$tunel = Get-Process -Id $puerto.OwningProcess
```

Si Chrome abre **Approve? · Cloudflare Access**, revisamos que la solicitud sea para `k8s-inferhive.impulsate.lat` y aprobamos el acceso. El script consulta los pods de nuestro espacio. Un pod es la unidad donde Kubernetes ejecuta un programa. Cuando todavía no iniciamos ninguno, el resultado esperado es el que obtuvimos en la prueba.

```text
No resources found in alumno-juan-brero namespace.
Done, the cluster is responding.
```

Si aparece `TLS handshake timeout`, la consulta venció antes de completar la conexión. Primero revisamos la aprobación en el navegador y repetimos la consulta de la ventana 2. Si aparece `Forbidden`, revisamos la cuenta, la vigencia del archivo y el espacio asignado.

**Ventana 2.** Abrimos otra consola de PowerShell en el proyecto. Como el script se ejecuta con `-File`, su configuración termina al salir. Por eso le indicamos a cada comando qué archivo y qué espacio usar. Esto también evita enviar una consulta al clúster equivocado cuando trabajamos con GKE.

```powershell
$cfg = 'D:\Users\Juaan\Downloads\juan-brero.kubeconfig'
$ctx = kubectl --kubeconfig "$cfg" config current-context
$ns = kubectl --kubeconfig "$cfg" config view --minify -o 'jsonpath={.contexts[0].context.namespace}'
if ($ctx -ne 'inferhive-juan-brero' -or $ns -ne 'alumno-juan-brero') { throw 'Revisar el acceso de InferHive.' }
$ih = @('--kubeconfig', $cfg, '--context', $ctx, '--namespace', $ns)
kubectl @ih get pods
```

La segunda consulta devolvió la misma respuesta. El nombre `alumno-juan-brero` coincide con el espacio personal que muestra la página de inicio.

### Cerrar la conexión

Si solo comprobamos el acceso, terminamos acá. Si vamos a usar el minero en la misma sesión, dejamos el túnel abierto hasta el paso 5.

El script inicia `cloudflared` en segundo plano. En la **ventana 1** cerramos el proceso que identificamos al conectarnos y verificamos que el puerto haya quedado libre.

```powershell
if ($tunel -and !$tunel.HasExited -and $tunel.StartTime -ge $inicio -and
    $tunel.Path -eq (Resolve-Path .\bin\cloudflared.exe).Path) {
    Stop-Process -InputObject $tunel
    $null = $tunel.WaitForExit(5000)
}
[Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpListeners().Port -contains 1234
```

El resultado esperado es `False`. Esto comprueba el cierre de la conexión local. Si habíamos creado un pod o hecho una reserva, también necesitamos comprobar su cierre en InferHive.

## 2. Preparar la prueba local sin GKE

Seguimos en la ventana 2. Se necesita Docker Desktop en modo Linux, el archivo `.env.local` del [inicio local](../../README.md#ejecutar-en-local-con-docker-compose), Python y el submódulo de Hit 7. Si ya tenemos el entorno virtual y los módulos, reutilizamos esa instalación.

```powershell
git submodule update --init
if (!(Test-Path .\.venv\Scripts\python.exe)) { python -m venv .venv }
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m unittest discover -s tests -p 'test_*_unit.py'
$dc = @('compose','--env-file','.env.local','-f','compose.yaml','-f','compose.inferhive.yaml')
docker @dc up --build -d --wait
docker @dc ps
Invoke-RestMethod http://localhost:8080/proxy-api/status
```

La aplicación debería responder con la CPU disponible. El archivo adicional abre RabbitMQ solo en `127.0.0.1:15673`. Abrimos [el álbum](http://localhost:8080) y dejamos una billetera de prueba lista. Si usamos otro puerto para la web, ajustamos la URL.

Generamos el manifiesto local. Esto todavía no usa el clúster.

```powershell
$job = Join-Path $env:TEMP 'inferhive-job.json'
.\.venv\Scripts\python.exe Pilar3/deploy/inferhive_job.py --namespace "$ns" --minutes 10 --output "$job"
if ($LASTEXITCODE -ne 0) { throw 'No se generó el Job.' }
(Get-Content -Raw $job | ConvertFrom-Json).metadata
```

Comprobamos `stickerchain-gpu` y nuestro namespace. El Job usa la imagen pública de PyTorch con CUDA 12.4 en su variante `devel`, que trae el compilador. La descarga ronda 7,4 GB si el nodo no la tiene en caché. Incluimos en el Job solo el programa que atiende las tareas, el Hit 7 y cuatro archivos de la librería de MD5. Se compila en `/tmp`. No hace falta publicar una imagen propia. Si tenemos una imagen de esta revisión ya compilada con `Pilar3/apps/Dockerfile.worker` y accesible para el clúster, podemos agregar `--image REGISTRO/IMAGEN:ETIQUETA` al comando anterior. El registro privado de Google requiere permisos de lectura y no se supone disponible en InferHive.

## 3. Reservar y crear el pod

En **Reserve GPU** elegimos un horario de Argentina. El portal permite una reserva por día, en intervalos de media hora y con un máximo de cuatro horas. Antes de confirmarla revisamos el tiempo disponible, la tarifa y el saldo de créditos (PC). Elegimos una GPU NVIDIA compatible con CUDA 12.4 y capacidad de cómputo 7.5 o superior. Evitamos pedir almacenamiento persistente. Si solo aparece el alquiler de instancias, verificamos con la cátedra cómo habilitar la reserva para pods propios antes de gastar PC.

Una vez iniciada la ventana, comprobamos en **All your quotas → GPU of the active reservation** que tenemos una GPU disponible. El indicador general de GPU también muestra la capacidad del curso y por sí solo no confirma la reserva. El límite de 10 minutos del Job incluye la descarga y la compilación. Lo ajustamos en el paso anterior si hace falta, siempre dentro del tiempo restante de la reserva.

```powershell
if (!(Test-Path -LiteralPath $job)) { throw 'Falta el manifiesto del Job.' }
kubectl @ih create --dry-run=server -f "$job"
if ($LASTEXITCODE -ne 0) { throw 'La validación falló. Revisar la cuota y la reserva.' }
kubectl @ih create -f "$job"
if ($LASTEXITCODE -ne 0) { throw 'No se creó un nuevo Job.' }
kubectl @ih get pods -l job-name=stickerchain-gpu
kubectl @ih logs -f job/stickerchain-gpu --pod-running-timeout=5m
```

Esperamos `Compilando Hit 7...` y después `CUDA OK. Esperando tareas en 127.0.0.1:8787`. La imagen precompilada omite el primer mensaje. Con **Ctrl+C** cerramos la lectura de logs y dejamos el Job activo. Si tarda, consultamos `kubectl @ih describe job stickerchain-gpu` y `kubectl @ih describe pods -l job-name=stickerchain-gpu`. Ante `exceeded quota` revisamos la ventana y los límites. Ante `ImagePullBackOff` verificamos el registro y la imagen. Si la prueba no puede seguir, pasamos directamente al cierre.

El [Job](https://kubernetes.io/docs/concepts/workloads/controllers/job/) pide una sola GPU, 500 milésimas de CPU y 1 GiB de memoria, con topes de 2 CPU y 2 GiB. Se ejecuta con usuario y grupo 1000, sin privilegios, sin reintentos y con `HOME=/tmp`. InferHive asigna el nodo y el entorno NVIDIA.

## 4. Conectar la GPU al álbum

En la ventana 2 dejamos abierto el segundo túnel.

```powershell
kubectl @ih port-forward --address=127.0.0.1 job/stickerchain-gpu 18787:8787
```

Esperamos `Forwarding from 127.0.0.1:18787 -> 8787`. En una **ventana 3**, desde la raíz, probamos primero un cálculo conocido. Después iniciamos el proceso que conecta la GPU a la cola local.

```powershell
.\.venv\Scripts\python.exe -m Pilar3.inferhive_client --check
if ($LASTEXITCODE -ne 0) { throw 'Revisar el túnel y los logs del pod.' }
.\Pilar3\deploy\run-gpu-worker.ps1 -Local
```

Esperamos `InferHive OK. Nonce 478 verificado.` y `Worker gpu conectado a RabbitMQ`. En otra ventana consultamos el estado y generamos un QR para canjearlo desde el álbum.

```powershell
Invoke-RestMethod http://localhost:8080/proxy-api/status | ConvertTo-Json -Depth 8
docker compose --env-file .env.local exec -T nct python Pilar2/generar_qr_valido.py
docker compose --env-file .env.local logs --tail 100 nct
```

Después del canje volvemos a mirar los logs. Para demostrar que ganó la GPU buscamos el mismo candidato en `Prueba gpu encontrada` y en la confirmación del NCT con el identificador `stickerchain-inferhive`. La CPU también compite y puede confirmar primero.

### Variante con GKE para la presentación

Cuando GKE vuelva a estar desplegado, hacemos los pasos de [preparación de RabbitMQ y acceso por AMQPS](PRODUCCION.md#5-conectar-inferhive-a-gke). En lugar de levantar Compose y ejecutar `-Local`, usamos el túnel a GKE y arrancamos el cliente con este comando en la ventana 3.

```powershell
.\Pilar3\deploy\run-gpu-worker.ps1 -InferHive -SecretsDirectory (Join-Path $HOME '.stickerchain-gpu')
```

## 5. Cerrar y comprobar los recursos

1. Guardamos la evidencia antes de terminar. En la ventana 3 cerramos el cliente con **Ctrl+C**. En la 2 cerramos el reenvío de puertos con **Ctrl+C**. Mantenemos abierta la ventana 1 hasta terminar la limpieza.
2. En la ventana 2 retiramos únicamente el Job que creamos y comprobamos que tampoco queda su pod.

```powershell
kubectl @ih delete job stickerchain-gpu --ignore-not-found --cascade=foreground --wait=true
kubectl @ih get job stickerchain-gpu --ignore-not-found -o name
kubectl @ih get pods -l job-name=stickerchain-gpu
```

3. El segundo comando queda vacío y el tercero debería indicar que no quedan pods. Si perdimos la conexión, recuperamos el túnel y repetimos la verificación. Como respaldo, el Job tiene un plazo máximo y Kubernetes solicita su limpieza un minuto después de que finalice.
4. En el portal liberamos la reserva activa con la opción de finalizar disponible. Si además iniciamos una instancia, usamos **My instances → Stop**. Comprobamos en **My resources** y **My processing coins** el uso de GPU, las ventanas activas y los PC consumidos. Borrar el Job por sí solo no confirma el fin de la reserva.
5. En la ventana 1 seguimos las instrucciones de [cierre de la conexión](#cerrar-la-conexión). En la prueba local podemos consultar el estado de la web después de 45 segundos para comprobar que desapareció la GPU y que la CPU sigue disponible. Finalmente ejecutamos `docker @dc down` en la ventana 2 para detener la demo y conservar los datos locales.
