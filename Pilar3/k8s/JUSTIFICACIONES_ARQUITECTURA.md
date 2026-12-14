# Decisiones de Kubernetes en StickerChain

| Manifiesto | Decisión |
| --- | --- |
| `nct/deployment.yaml` | El NCT usa un `StatefulSet` de tres réplicas. Cada una conserva un nombre conocido para participar en la elección de líder. El estado del álbum se guarda en Redis. |
| `redis/statefulset.yaml` y `rabbit/statefulset.yaml` | Redis y RabbitMQ tienen su propio `StatefulSet` y disco persistente. Cada servicio mantiene una sola réplica. El disco conserva los datos ante el reemplazo de un pod. |
| `redis/network-policy.yaml` | Redis admite tráfico desde los coordinadores del namespace. Su puerto no se publica en Internet. |
| `rabbit/configmap.yaml` | Contiene la configuración de RabbitMQ. Las credenciales y el certificado se montan desde Secrets creados por el [procedimiento de alta](../deploy/PRODUCCION.md). |
| `trp/deployment.yaml` y `frontend/deployment.yaml` | Usamos dos réplicas para distribuir solicitudes y facilitar las actualizaciones. Los dos servicios pueden reemplazarse sin mover el estado del álbum. |
| `worker/deployment-cpu.yaml` y `worker/hpa-cpu.yaml` | Siempre hay al menos un minero CPU. El HPA puede subir a cuatro réplicas con un objetivo del 80 % sobre la CPU solicitada. |
| [Job de InferHive](../deploy/inferhive_job.py) | Se crea dentro de la reserva y del namespace personal. Tiene un límite de tiempo, pide una GPU y se elimina después de finalizar. La PC le envía una tarea por vez mediante un túnel de Kubernetes. [Conexión y cierre](../deploy/INFERHIVE.md). |
| `ingress.yaml` | Publica la web y su API por HTTPS con la IP estática del proyecto y un certificado administrado de GKE. |

La infraestructura usa grupos de nodos separados para Redis y RabbitMQ, por un lado, y para la aplicación y la minería CPU por el otro. Los manifiestos indican el grupo mediante `nodeSelector`. El acceso de despliegue se limita al namespace `stickerchain`. La guía de [producción](../deploy/PRODUCCION.md) incluye los comandos, los Secrets iniciales y la comprobación del despliegue.
