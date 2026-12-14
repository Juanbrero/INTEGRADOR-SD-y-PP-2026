# Pilar 3 — Despliegue y operación

Desplegamos la web y los servicios centrales en Google Kubernetes Engine (GKE). El minero CPU corre junto a ellos. Para la demo preparamos un pod temporal con GPU en InferHive. La PC recibe tareas por AMQPS desde RabbitMQ y le envía al pod los datos mínimos para calcular cada prueba.

```mermaid
flowchart LR
    U[Navegador] -->|HTTPS| F
    subgraph C[GKE]
        F[Web] --> N[Coordinadores]
        N --> R[(Redis)]
        N --> T[TRP]
        T --> Q[(RabbitMQ)]
        Q <--> W[Mineros CPU]
        Q --> N
    end
    subgraph A[PC del grupo]
        G[Cliente de minería]
    end
    Q <-.->|AMQPS por túnel de Kubernetes| G
    G <-.->|Rango y resultado| I[Pod CUDA en InferHive]
```

## Ejecución

La aplicación se puede iniciar desde la terminal con el [entorno local](../README.md#ejecutar-en-local-con-docker-compose). La [guía de producción](deploy/PRODUCCION.md) describe la infraestructura de OpenTofu, la preparación de las credenciales y el despliegue desde `dev`. La [guía de InferHive](deploy/INFERHIVE.md) incluye la prueba con Docker Compose, la conexión a GKE y la liberación de la GPU.

Desde la raíz, el comando siguiente genera el YAML de una versión de GKE en la salida estándar. Requiere las variables de producción documentadas y el tag de una release ya publicada.

```bash
python3 Pilar3/deploy/render.py gke --tag "$RELEASE_TAG"
```

## Decisiones de diseño

- Redis y RabbitMQ tienen discos persistentes. El coordinador tiene tres réplicas con identidad estable. La web y el TRP pueden tener varias réplicas porque no guardan el estado del álbum.
- Separamos los nodos de infraestructura de los nodos que ejecutan la aplicación. Kubernetes puede agregar mineros CPU según su uso y GKE puede sumar máquinas cuando no hay lugar para nuevos pods.
- El despliegue usa credenciales temporales de Google desde GitHub. Las contraseñas y los certificados se cargan como Secrets. La web usa HTTPS y la PC accede al broker con un permiso de Kubernetes y una cuenta de RabbitMQ limitada al trabajo de minería.
- Los procesos escriben sus registros a la salida del contenedor, que Kubernetes permite consultar con `kubectl logs`. La infraestructura incluye la recolección central de GKE, un tablero y una alerta de CPU. Falta validarlos con la próxima versión desplegada.
