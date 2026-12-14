# StickerChain — Informe de entrega y preparación de la demo

Construimos un álbum digital del Mundial. Desde la web se pueden canjear puntos, abrir sobres, coleccionar figuritas e intercambiar las repetidas. El coordinador confirma cada operación después del minado y conserva el resultado en un registro de bloques. La primera versión de la web se desplegó en GKE. Las pruebas de esta revisión se hicieron en Docker y con la GPU de la PC. Para la presentación preparamos el [Job de InferHive](Pilar3/deploy/INFERHIVE.md). Falta probarlo en una reserva real y conectarlo con GKE. [Primera release en GKE](https://github.com/Juanbrero/INTEGRADOR-SD-y-PP-2026/actions/runs/48990702814)

## Estado del checklist

| Punto | Qué tenemos y qué falta comprobar |
| --- | --- |
| **1. Claves y validación** | Cada billetera tiene un par de claves RSA y firma las operaciones. El NCT comprueba la firma y vuelve a calcular la prueba del minero. Queda pendiente incorporar identidad criptográfica propia para cada nodo de servicio. |
| **1. Pool, CPU y GPU** | Repartimos rangos distintos para colaborar y el NCT acepta la primera prueba válida aplicable al bloque. Confirmamos un bloque con CPU y otro con la GPU local. El cliente en la PC conecta RabbitMQ con un pod temporal de InferHive. La GPU calcula el resultado y el cliente lo verifica antes de publicarlo. |
| **1. Fallas, presencia y respaldo** | RabbitMQ puede volver a entregar una tarea vigente si un minero se desconecta antes de confirmarla. Si vence el candidato, el NCT conserva las operaciones pendientes y genera otro. Los mineros reportan presencia cada 10 segundos y su registro se vence a los 45 segundos. Sin GPU activa se aplica un tope de dificultad para CPU, que además tiene escalado automático en GKE. Comprobamos localmente la salida de la GPU y que el sistema detectó la CPU disponible. |
| **1. Mediciones** | Registramos si cada tarea encontró una prueba, de qué tipo era el minero, cuánto tardó y cuánto pasó desde que se publicó la tarea. El NCT registra el tiempo de verificación y guardado. La comparación con prefijos de 1 a 8 está en los CSV de esta entrega. |
| **2. Kubernetes, secretos y certificados** | Redis y RabbitMQ se desplegaron con sus discos en GKE. Separamos la configuración de RabbitMQ en un `ConfigMap` y las contraseñas y certificados en `Secrets`. La web se verificó por HTTPS. |
| **2. Estado público y observación** | `/healthz` prueba la web y `/proxy-api/status` devuelve el estado del NCT, TRP, Redis, RabbitMQ y los mineros. Validamos el estado desde Nginx local. OpenTofu incluye el colector de registros de GKE, un tablero de CPU, memoria y reinicios, y una alerta de CPU. En la prueba local, los relojes del NCT, el TRP, Redis y RabbitMQ estuvieron dentro de un segundo del reloj de la PC. Falta aplicar y comprobar el monitoreo en GKE y verificar sus relojes junto con el de la PC al repetir la prueba distribuida. |
| **3. Crecimiento, estado y límites** | GKE puede sumar nodos si faltan recursos para ubicar pods. El HPA de CPU busca un uso del 80 % de la CPU solicitada y puede pasar de uno a cuatro mineros. Hay límites de recursos, ejecución sin privilegios de administrador y grupos de nodos distintos para la base de datos y la cola, por un lado, y las aplicaciones y la minería CPU, por el otro. Los discos de Redis y RabbitMQ conservan el estado al reemplazar un pod. Cada servicio de datos mantiene una réplica. |
| **3. Seguridad y registros** | Usamos namespaces, un rol de despliegue acotado y una política de red para Redis. GitHub se autentica ante Google con OIDC y obtiene credenciales temporales. Los nodos de GKE leen sus imágenes mediante su cuenta de servicio. Los servicios escriben registros de contenedor que Kubernetes y Cloud Logging pueden recopilar. La web usa HTTPS. El minero de la PC usa AMQPS dentro del túnel y verifica el certificado de RabbitMQ. Falta cifrado interno entre todos los servicios. |
| **4. Pruebas del sistema** | Pasaron diez pruebas unitarias de minería y del acceso a la GPU. En la revisión anterior pasaron seis pruebas de integración. Probamos 50 y 100 transacciones con uno y dos mineros, hasta 100.000 transacciones sintéticas agrupadas, fragmentación del 1 %, 25 % y 50 %, y prefijos de 1 a 8 en el minero aislado. También probamos la interrupción y recuperación de CPU y el ingreso y retiro de una GPU local. Falta comprobar el escalado automático en GKE y probar el recorrido completo entre GKE, la PC e InferHive. |
| **5. Despliegue** | OpenTofu creó la infraestructura desde Cloud Shell. GitHub valida esos archivos en CI. La release compila las imágenes, aplica primero Redis y RabbitMQ, espera a que estén listos y después aplica las aplicaciones. El alta de Secrets está en la guía de producción. El Job GPU se inicia durante la reserva en InferHive. Si se evalúa por separado el escalado automático de máquinas virtuales externas, queda pendiente. |
| **5 y 6. Escaneo y credenciales** | Gitleaks quedó como control previo a la release, con salida redactada y fallo si encuentra una coincidencia. El escaneo detectó como clave de API un hash de contraseña de una configuración antigua de RabbitMQ. Registramos la excepción solo para esa línea de ese commit en `.gitleaksignore`. El valor histórico sigue en Git. La instalación actual genera una contraseña nueva y el escaneo sigue cubriendo los cambios futuros. Queda por comprobar que ninguna instalación antigua siga usando esa contraseña. |
| **6. Repositorio y ejecución** | El repositorio es público y cada pilar tiene un README con ejecución, diagrama y decisiones. Compilamos la web con Docker y el minero CUDA desde terminal. La [guía del video](#guion-para-el-video) está preparada. La grabación y su publicación quedan pendientes. |
| **7. Informe** | El [diagrama completo](DIAGRAMA_ARQUITECTURA.md), la [arquitectura](ARQUITECTURA.md) y las [mediciones y limitaciones](#resultados-de-las-pruebas) documentan cómo funciona el sistema y cómo respondió en las pruebas locales. |

La [consigna de la materia](https://dpetrocelli.github.io/sd2026/tp-integrador.html) amplía qué se espera de cada pilar. Las instrucciones de ejecución están en los README de [minería](Pilar1/README.md), [red distribuida](Pilar2/README.md) y [despliegue](Pilar3/README.md).

## Resultados de las pruebas

### Carga de trabajo con uno y dos mineros

La aplicación corrió en Docker local, con RabbitMQ, Redis, un NCT, un TRP y uno o dos procesos CPU. Se midió desde el envío al registro de operaciones pendientes hasta observar la última confirmación. Para separar la capacidad de minado del costo de las solicitudes web, la carga sintética entró directamente por la misma función con la que el NCT agrega operaciones a la cola. El flujo completo por HTTP se probó aparte con las pruebas de integración.

| Transacciones | Mineros CPU | Prefijo | Porcentaje por fragmento | Bloques | Tiempo total |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 1 | 1 | 25 % | 1 | 0,20 s |
| 50 | 1 | 1 | 25 % | 10 | 8,45 s |
| 50 | 2 | 1 | 25 % | 10 | 5,43 s |
| 100 | 1 | 1 | 25 % | 20 | 14,04 s |
| 100 | 2 | 1 | 25 % | 20 | 10,86 s |
| 50 | 1 | 1 | 1 % | 10 | 13,82 s |
| 50 | 1 | 1 | 50 % | 10 | 5,13 s |
| 50 | 1 | 4 | 25 % | 10 | 5,33 s |
| 50 | 2 | 4 | 25 % | 10 | 5,12 s |
| 100.000 | 2 | 1 | 25 % | 40 | 25,04 s |

El último caso agrupó las 100.000 transacciones en 200 operaciones de 500 movimientos. Se confirmaron las 200. El coordinador reúne hasta cinco operaciones por bloque, lo cual explica que la carga más grande terminara en 40 bloques. Esa medida sirve para estudiar el procesamiento por lotes. La capacidad para atender 100.000 solicitudes de usuarios por HTTP se tendría que medir por separado. [Datos de carga](evidencia/carga-local.csv)

Con el prefijo de un carácter y fragmentos del 25 %, pasar de uno a dos mineros redujo el tiempo de 50 transacciones de 8,45 a 5,43 segundos. Con 100 transacciones pasó de 14,04 a 10,86 segundos. Agregar mineros redujo parte del tiempo, pero el coordinador sigue preparando y confirmando un bloque a la vez. Con fragmentos del 1 % se generaron 100 mensajes por bloque, frente a 2 con el 50 %. En esta prueba de baja dificultad, el lote de 50 operaciones tardó más con los fragmentos pequeños. Hicimos un ensayo por configuración, así que queda pendiente repetirlo para separar el efecto del reparto de la variación normal del minado.

### CPU y GPU con diferentes prefijos

Usamos la GTX 1650 SUPER de la PC, CUDA 12.6 y el código del Hit 7. Ambos mineros probaron el mismo rango de 10 millones de nonces para el texto `abc`. Los tiempos incluyen iniciar el programa. Los dos encontraron soluciones para siete de los ocho prefijos. Con ocho ceros agotaron el rango sin solución. En el prefijo de cuatro ceros, CPU tardó 0,072 s y GPU 0,181 s. Con seis ceros, CPU tardó 5,868 s y GPU 0,171 s.

Para el caso que recorrió todo el rango, medimos aproximadamente **1,52 millones de hashes por segundo en CPU** y **59,2 millones por segundo en GPU**. Cuando un hilo GPU encuentra una solución, los demás pueden dejar de trabajar, así que el valor del nonce ganador por sí solo no dice cuántos intentos hizo la GPU. [Datos del minado](evidencia/minado-cpu-gpu.csv)

![Comparación de carga, tamaño de los fragmentos y tiempos de CPU y GPU](evidencia/comparativas.png)

### Corte de mineros y recuperación

Detuvimos los dos procesos CPU en un entorno aislado. El estado pasó a `degraded` con cero mineros y una operación quedó en `pending`. El NCT registró el reintento al vencer el candidato. Después de levantar los dos procesos, esa misma operación quedó confirmada.

Con la CPU detenida iniciamos el minero CUDA de Windows contra el RabbitMQ local. El estado registró una GPU. El minero publicó una prueba para el candidato `3596c4e0ff274e84b3a9c657e2689348` y el NCT confirmó ese candidato en el bloque `162`. La validación y el guardado registrados para esa prueba tardaron aproximadamente 1,1 ms. Al retirar el proceso GPU, el contador volvió a cero y el sistema mostró dos mineros CPU disponibles. La prueba usó una GPU real de la PC. Estos resultados corresponden a la prueba anterior al cambio de modalidad.

También probamos el túnel contra un Kubernetes local con RabbitMQ configurado para TLS. Con la GPU como único minero, una billetera hizo un canje firmado y recibió 500 puntos en el bloque `1`. El minero y el NCT informaron el mismo candidato, `0ac9b8fec7a8454391392cc931c62e60`. La conexión usó TLS 1.3 y rechazó el certificado cuando se intentó validar con un nombre distinto. La [guía de producción](Pilar3/deploy/PRODUCCION.md#5-conectar-inferhive-a-gke) describe el acceso a RabbitMQ desde la PC.

Para preparar InferHive probamos el cliente y el servidor de cálculo en la misma PC con la GTX 1650 SUPER. Comprobamos el nonce 478 para un resumen de 64 letras `a` y el prefijo `00`. También simulamos una desconexión durante una tarea y verificamos que el cliente solicita devolverla a la cola. Queda pendiente ejecutar el minero con una GPU reservada en el clúster del curso.

### Primer acceso a InferHive

El 14 de diciembre de 2026 comprobamos que podíamos entrar al espacio del curso desde nuestra PC. Hicimos esta prueba por separado porque disponemos de una sola reserva de GPU por día. Así podemos dedicar el tiempo reservado a probar el minero.

Desde la página de inicio descargamos un archivo que identifica nuestra cuenta y un programa que abre una conexión segura con el clúster. El primer intento agotó el tiempo de espera mientras Chrome mostraba una solicitud de aprobación de Cloudflare. Al repetir la conexión, el clúster respondió.

Consultamos con `kubectl get pods` qué programas estaban funcionando en nuestro espacio. El script hizo la primera consulta y después repetimos la comprobación indicando expresamente nuestro espacio. Recibimos el mismo resultado las dos veces.

```text
No resources found in alumno-juan-brero namespace.
```

La respuesta indica que pudimos entrar y que nuestro espacio estaba vacío. Al terminar cerramos el túnel y comprobamos que el puerto 1234 de la PC quedó libre. No reservamos una GPU ni pusimos en marcha programas en el clúster. La próxima prueba consiste en enviar un cálculo del álbum a la GPU y comprobar que el coordinador acepte el resultado. Los [pasos para repetir el acceso y desconectarnos](Pilar3/deploy/INFERHIVE.md#1-acceso-sin-gastar-una-ventana-de-gpu) quedaron en la guía.

### Repetición de las pruebas desde terminal

Para la integración se usa el [entorno local del README](README.md#ejecutar-en-local-con-docker-compose). Los comandos siguientes ejecutan las unitarias y una prueba de carga aislada. En otra ventana se pueden cambiar `--transactions`, `--per-operation`, `--scale`, `MINING_PREFIX_LENGTH` y `TRP_FRAGMENT_PERCENT` para probar las demás configuraciones. La carga genera movimientos ficticios en los volúmenes de `stickerchain-medicion`.

```powershell
python -m pip install -r requirements.txt
python -m unittest discover -s tests -p 'test_*_unit.py'

$env:NCT_PORT = '18000'
$env:RABBITMQ_UI_PORT = '15673'
$env:MINING_PREFIX_LENGTH = '1'
$env:TRP_FRAGMENT_PERCENT = '25'
docker compose --env-file .env.local -p stickerchain-medicion up --build -d --wait --scale worker-cpu=1 nct worker-cpu
Get-Content -Raw -Encoding UTF8 tests/benchmark_mining.py |
  docker compose --env-file .env.local -p stickerchain-medicion exec -T nct python -u - --transactions 50 --workers 1
```

La limpieza del entorno de medición se realiza con `docker compose --env-file .env.local -p stickerchain-medicion down -v`. Para repetir el minado CPU y GPU aislado se compila Hit 7 según el [Pilar 1](Pilar1/README.md) y se ejecuta `python tests/benchmark_pow.py --cuda-binary RUTA_AL_BINARIO`.

## Límites del diseño

- Usamos una cadena de bloques dentro de un sistema controlado, con Redis como registro compartido. La elección de coordinador ayuda frente a la caída de una réplica. Redis y RabbitMQ siguen siendo servicios de una sola réplica y requieren respaldo y recuperación ante una falla mayor.
- La vista de una billetera reconstruye su saldo a partir de los bloques. Para una aplicación con más uso mantendríamos un índice de saldo e inventario por billetera sin perder el registro histórico.
- El reparto asigna trabajo a los mineros y conserva quién encontró la prueba ganadora. El proyecto no reparte puntos de minería entre mineros. Los puntos pertenecen al sistema de recompensas del álbum.
- La solución sirve como prototipo para coleccionables con un registro verificable de cambios, pensado para un grupo de servicios administrado. Para usarla fuera de ese contexto se necesita reforzar la autenticación interna, cifrar todos los enlaces entre servicios y comprobar la recuperación de los datos frente a una caída completa.

## Guion para el video

1. Mostrar la web y dos billeteras. Canjear puntos, abrir un sobre y confirmar un intercambio. En Live Market, mostrar qué pasa cuando una publicación recibe dos propuestas.
2. Mostrar el diagrama y seguir una operación desde la firma hasta el bloque en Redis. Explicar la división de rangos y qué verifica el coordinador antes de aceptar la prueba.
3. Mostrar la consulta de pods y explicar por qué una lista vacía confirmó el acceso. Cuando tengamos la prueba con GPU, mostrar el mismo identificador en el minero y el coordinador, la confirmación del bloque y el regreso a CPU después de retirar la GPU.
4. Recorrer los gráficos y explicar qué pasó al duplicar mineros y al fragmentar más el trabajo. Mostrar qué significa que 100.000 transacciones se hayan enviado en 200 operaciones agrupadas.
5. Mostrar el workflow y la separación entre infraestructura, datos y aplicación. Explicar cómo se cargan las credenciales sin enseñarlas en pantalla, cómo se retira la prueba temporal y cuáles son los límites que quedan.

## Uso de herramientas de IA

En esta etapa usamos ChatGPT y Codex para revisar el código y la documentación, preparar cambios y pruebas, y organizar la explicación del sistema. Las cifras del informe salen de las ejecuciones locales y los estados del despliegue se contrastaron con el historial de GitHub y la configuración del proyecto.
