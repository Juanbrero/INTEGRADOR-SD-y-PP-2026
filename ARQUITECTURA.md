# Arquitectura y decisiones de StickerChain

Construimos un álbum digital para coleccionar figuritas, abrir sobres e intercambiar ejemplares repetidos. La aplicación registra los movimientos de puntos y figuritas en bloques y reconstruye el estado de cada billetera a partir de esos movimientos.

## Componentes

| Componente | Qué hace |
| --- | --- |
| Web en React y Nginx | Muestra el álbum, el saldo, los sobres, el intercambio directo y Live Market. La billetera firma las solicitudes de cambio de estado. |
| Nodo Coordinador de Tareas (NCT) | Verifica las firmas y las reglas del álbum, reúne operaciones pendientes y valida las pruebas de minería antes de guardar un bloque. |
| Pool de Transacciones (TRP) | Divide la búsqueda del nonce en rangos consecutivos que se pueden entregar por separado. |
| RabbitMQ | Distribuye los rangos y recibe tanto las pruebas encontradas como las señales de presencia de los mineros. |
| Mineros CPU y GPU | La CPU busca con Python. El proceso GPU llama al binario CUDA del Hit 7. Los dos implementan las mismas reglas de prueba. |
| Redis | Conserva los bloques, las operaciones pendientes y los datos necesarios para coordinar a los NCT. Tiene persistencia en disco. |

## Cómo se confirma una operación

El coordinador recibe una solicitud firmada, valida que pueda realizarse y la registra como pendiente. Por ejemplo, al aceptar un intercambio se reservan los ejemplares y se cierran las propuestas de Live Market que compiten por la misma publicación. La posesión cambia cuando el bloque queda confirmado.

El líder arma un candidato a partir de la cola y envía un resumen al TRP. Los mineros comparten la búsqueda sin repetir rangos en el envío normal. El NCT recalcula el hash, verifica el prefijo, el identificador del candidato y el bloque anterior. Solo el líder con permiso vigente puede guardar el bloque. Cuando el candidato vence, las operaciones siguen pendientes y el coordinador vuelve a intentar la búsqueda. La dificultad se ajusta según la demora y tiene un tope menor cuando no hay una GPU que haya reportado actividad reciente.

## Disponibilidad y alcance

En GKE la web y el TRP tienen dos réplicas y el NCT tiene tres. Bully ayuda a elegir al coordinador activo. Un permiso de corta duración en Redis evita que dos coordinadores confirmen al mismo tiempo. Redis y RabbitMQ tienen un volumen persistente cada uno y siguen siendo puntos de falla si se pierde el servicio completo. Los mineros CPU pueden crecer de uno a cuatro según su uso.

El servicio web usa HTTPS. La GPU externa se reserva en [InferHive](Pilar3/deploy/INFERHIVE.md). La PC se conecta por AMQPS a RabbitMQ en GKE y por un segundo túnel al pod de cálculo. Las claves del sistema se mantienen fuera del nodo compartido. La comunicación interna actual se apoya en el namespace, RBAC y la política de red de Redis. El estado y las comprobaciones pendientes se detallan en el [informe de entrega](ENTREGA.md).

El [diagrama](DIAGRAMA_ARQUITECTURA.md) muestra la ubicación de los servicios y la [guía de producción](Pilar3/deploy/PRODUCCION.md) documenta cómo desplegarlos.
