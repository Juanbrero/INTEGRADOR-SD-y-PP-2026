# Pilar 2 — Red de StickerChain

En este pilar llevamos el minero a una aplicación distribuida. El Nodo Coordinador de Tareas (NCT) verifica las firmas de las billeteras y aplica las reglas del álbum. Después reúne operaciones pendientes en un bloque candidato. El Pool de Transacciones (TRP) divide la búsqueda del número que resuelve ese bloque y RabbitMQ distribuye las tareas.

```mermaid
flowchart LR
    B[Billetera] -->|Operación firmada| N[NCT líder]
    N -->|Candidato| T[TRP]
    T -->|Rangos de nonces| Q[RabbitMQ]
    Q --> M[Mineros CPU o GPU]
    M -->|Prueba encontrada| Q
    Q --> N
    N -->|Bloque confirmado| R[(Redis)]
```

## Ejecución y pruebas

El [inicio local del repositorio](../README.md#ejecutar-en-local-con-docker-compose) describe cómo arrancar los servicios con Docker, crear billeteras, canjear puntos y hacer intercambios. Desde la raíz se ejecutan las pruebas de integración sobre ese entorno local.

```powershell
Get-Content -Raw -Encoding UTF8 tests/test_local_flow.py |
  docker compose --env-file .env.local exec -T nct python -u -
```

El informe de [entrega y pruebas](../ENTREGA.md) incluye las mediciones de carga y los comandos para repetirlas.

## Decisiones de diseño

- Las billeteras firman con RSA. El NCT verifica la firma y las reglas de negocio, y deja la operación pendiente hasta que haya un bloque confirmado. Una compra o un intercambio se guarda completo en ese bloque.
- Cada minero toma un rango diferente. Así colaboran para cubrir la búsqueda y compiten por encontrar la primera prueba válida. El coordinador confirma una sola prueba aplicable al candidato. Redis conserva las operaciones pendientes y permite repetir la búsqueda si vence el plazo.
- RabbitMQ mantiene en la cola el trabajo pendiente. Si un minero se desconecta antes de confirmar su recepción, RabbitMQ puede entregar otra vez la tarea mientras dure su vigencia. Los mensajes de presencia permiten saber cuántos procesos CPU y GPU reportaron actividad reciente.
- En GKE usamos tres coordinadores con nombres estables. Bully elige un líder y Redis le da un permiso temporal para confirmar bloques. Los tres usan el mismo registro de operaciones en Redis.
