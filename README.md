# INTEGRADOR-SD-y-PP-2026 - PROPUESTA
## StickerChain: Álbum de Figuritas Digital Descentralizado

La documentación de la entrega está organizada en [Pilar 1 — Minería](Pilar1/README.md), [Pilar 2 — Red distribuida](Pilar2/README.md) y [Pilar 3 — Despliegue](Pilar3/README.md). El [informe de entrega](ENTREGA.md) resume las pruebas, resultados y puntos pendientes. La operación en Google Cloud está en la [guía de producción](Pilar3/deploy/PRODUCCION.md). La [guía de InferHive](Pilar3/deploy/INFERHIVE.md) explica cómo probar una GPU reservada con el álbum local o con GKE y cómo liberarla.

### Ejecutar en local con Docker Compose

La demo usa un frontend, un coordinador NCT, el TRP, un minero CPU, Redis y RabbitMQ. Hace falta Docker Desktop en modo de contenedores Linux y PowerShell. Docker descarga y construye las imágenes en el primer arranque.

1. Abrí Docker Desktop y comprobá que `docker version` muestre el servidor. Usá el siguiente bloque desde la raíz del repositorio para generar las credenciales locales una sola vez.

   ```powershell
   if (-not (Test-Path -LiteralPath .env.local)) {
       @(
           "RABBITMQ_PASSWORD=$([guid]::NewGuid().ToString('N'))"
           "QR_SECRET_KEY=$([guid]::NewGuid().ToString('N'))$([guid]::NewGuid().ToString('N'))"
       ) | Set-Content -Encoding ascii -LiteralPath .env.local
   }
   ```

   `.env.local` está ignorado por Git. Conservá sus valores mientras uses los volúmenes locales, porque RabbitMQ inicializa la contraseña al crear su almacenamiento.

2. Construí y arrancá los servicios con estos comandos.

   ```powershell
   docker compose --env-file .env.local up --build -d --wait
   docker compose --env-file .env.local ps
   ```

3. Abrí [StickerChain](http://localhost:8080). La API tiene [Swagger](http://localhost:8000/docs) y el panel de [RabbitMQ](http://localhost:15672) usa el usuario `stickerchain` y la contraseña de `.env.local`. Si un puerto está ocupado, definí `STICKERCHAIN_PORT`, `NCT_PORT` o `RABBITMQ_UI_PORT` en el mismo archivo y usá el número elegido.

4. Creá una billetera y ejecutá el emisor local para generar un código.

   ```powershell
   docker compose --env-file .env.local exec -T nct python Pilar2/generar_qr_valido.py
   ```

   En **Escanear Código**, pegá el JSON y pulsá **Canjear código**. Después de la confirmación, los 500 PTS quedan disponibles en la billetera. En **Abrir Sobres**, elegí cuántos querés abrir según tu saldo. Cada sobre cuesta 500 PTS y trae cinco figuritas. El bloque confirma el débito total y todas las figuritas de la compra.

5. Para el mercado, abrí una segunda billetera en otro perfil de navegador. En la primera, entrá a **Intercambio**, escribí el alias de la segunda y pulsá **Ver sus repetidas**. Seleccioná una o más figuritas de cada lado y pulsá **Enviar oferta**. Las cantidades pueden ser distintas. Volvé a pulsar una figurita para quitarla de la selección. Podés alternar entre **Cuadrícula** y **Lista** sin perder la selección. En la segunda billetera, aceptá la oferta completa desde **Ofertas enviadas y recibidas**. Todas las transferencias quedan confirmadas juntas en un bloque. Desde el historial podés ir al álbum para ver las figuritas recibidas. Cada billetera conserva un ejemplar de cada figurita que entregó. El remitente puede cancelar una oferta pendiente y el destinatario puede rechazarla.

   Si querés probar la interfaz con repetidas enseguida, podés cargar dos ejemplares de prueba para cada billetera local. Reemplazá los alias por los que acabás de crear. El coordinador mina esa carga antes de mostrar las figuritas.

   ```powershell
   Get-Content -Raw -Encoding UTF8 tests/test_local_flow.py | docker compose --env-file .env.local exec -T nct python -u - --seed-trade alias-a alias-b
   ```

   Agregá `--copies 4` al final del comando para cargar cuatro ejemplares en cada billetera y poder ofrecer tres de cada lado en una sola oferta.

6. En **Live Market → Mis publicaciones**, elegí una repetida y publicala. Desde otra billetera, buscala en **Explorar**, seleccioná las repetidas que quieras dar a cambio y enviá la propuesta. Ambas billeteras pueden seguirla en **Propuestas**. El titular puede aceptar una sola propuesta por publicación. Al aceptarla, las demás se cancelan automáticamente y el intercambio ganador se confirma completo en un bloque. Si el titular retira la publicación, el ejemplar vuelve a sus repetidas y se cancelan las propuestas pendientes.

La prueba de integración crea billeteras y figuritas de prueba con identificadores nuevos. Comprueba el canje, la compra, las recompensas y que las transferencias de cada intercambio se confirmen juntas, incluso cuando las cantidades son distintas.

```powershell
Get-Content -Raw -Encoding UTF8 tests/test_local_flow.py | docker compose --env-file .env.local exec -T nct python -u -
```

El primer comando muestra los registros recientes de minado. El segundo apaga la demo y conserva la cadena y las colas.

```powershell
docker compose --env-file .env.local logs --tail 50 nct trp worker-cpu
docker compose --env-file .env.local down
```

#### Desarrollo del frontend

Con el NCT local escuchando en `8000`, ejecutá `npm.cmd ci` y `npm.cmd run dev` desde `frontend`. Vite reenvía `/proxy-api` al NCT local. Si usaste un puerto alternativo como `18000`, configurá `$env:STICKERCHAIN_API_URL = 'http://127.0.0.1:18000'` antes de iniciar Vite. Ejecutá `npm.cmd run build` y `npm.cmd run lint` para comprobar el frontend.

### Descripción de la Propuesta
StickerChain es un álbum digital para coleccionar figuritas del Mundial e intercambiar las repetidas. Usamos un registro de bloques para conservar los movimientos de puntos y figuritas. Las operaciones las confirma un coordinador elegido entre sus réplicas y el estado se guarda en Redis.

Para cumplir estrictamente con la estructura transaccional requerida de (Usuario A; Usuario B; Monto), la red procesa operaciones utilizando dos tipos de activos digitales que interactúan sobre la misma infraestructura de bloques: los Tokens Coleccionables (figuritas) y los Tokens de Recompensa (monedas/puntos).

### Profundización del Ecosistema de Tokens
A nivel de protocolo, la red maneja estrictamente valores numéricos en el campo Monto, acompañando cada transacción con metadatos en formato JSON para otorgar el contexto del juego.

1. Tokens Coleccionables (La Figurita)
Funcionan como un comprobante digital único (tipo NFT) que representa una figurita específica. Su origen en la billetera del usuario puede darse por dos vías distintas:

- *Vía A:* Acuñación por Apertura de Sobre (Minting): El sistema crea la figurita por primera vez.

  - Usuario A (Emisor): Tesorería Central (El Kiosco).

  - Usuario B (Receptor): Billetera del Coleccionista.

  - Monto: 1 FIG

  - Metadata adjunta: { "jugador": "Lionel Messi", "rareza": "Legendaria"}.

- *Vía B:* Mercado P2P (Intercambio): El usuario recibe una figurita que ya existía en la red, transferida por otro jugador.

  - Usuario A (Emisor): Billetera del Coleccionista 1.

  - Usuario B (Receptor): Billetera del Coleccionista 2.

  - Monto: 1 FIG.

  - Metadata adjunta: Conserva la metadata original de creación.

*Gestión de Figuritas Repetidas:*
A nivel técnico, una figurita "repetida" es simplemente un token 1 FIG que el sistema acuña con atributos idénticos en su metadata (ej: otro "De Paul" común) pero con un hash único. El sistema permite acumular repetidas. Estas repetidas son el motor de la economía secundaria: el usuario puede ofrecerlas en el Mercado P2P para realizar intercambios seguros por figuritas que le falten.

2. Tokens de Recompensa (Monedas / Consumible)
Es el saldo virtual (PTS) que los usuarios utilizan para comprar paquetes de figuritas en la tienda oficial del álbum.

*Dinámica Transaccional:*

- Usuario A (Emisor): Billetera del Coleccionista.

- Usuario B (Receptor): Tesorería del Álbum.

- Monto: 500 PTS (El costo de un paquete virtual).

- Metadata adjunta: { "concepto": "Compra de 1 Paquete Estándar" }.

3. Automatización mediante Contratos Inteligentes (Desafíos y QRs)
El Nodo Coordinador de Tareas (NCT) enlaza ambos tokens, digitalizando las reglas del juego.

**Códigos QR Físicos:** Al escanear el QR de un producto sponsor físico, el sistema emite una transacción desde la Tesorería hacia el usuario por 100 PTS, otorgando saldo para sobres.

**Desafíos (Logros):** El Coordinador monitorea el estado. Por ej: Si detecta que un usuario logró juntar los 11 Tokens FIG de una selección (llenó la hoja), el contrato inteligente se activa y encola automáticamente una transacción de premio.

- Usuario A (Emisor): Tesorería de Recompensas.

- Usuario B (Receptor): Billetera del Coleccionista.

- Monto: 2000 PTS (o 1 FIG de una figurita Dorada Especial).

- Metadata adjunta: { "concepto": "Premio por Desafío: Hoja Completada" }.

### Ejemplo Práctico: El Ciclo de Vida del Coleccionista
Para visualizar cómo el Nodo Coordinador de Tareas (NCT) gestiona los flujos, aquí se detalla el ciclo completo de un usuario:

**Escenario 1: Ingreso de Fondos (El Código QR)**
El usuario compra una botella de gaseosa sponsor, escanea el código QR físico y la Tesorería de Recompensas le transfiere 500 PTS de regalo.

**Escenario 2: Compra y Apertura del Sobre**
El usuario elige cuántos sobres quiere abrir. El coordinador reserva 500 PTS por sobre y genera cinco figuritas por cada uno. El bloque confirma el débito y todas las transferencias de figuritas de la compra en una sola operación.

**Escenario 3: Intercambio de Repetidas**
El usuario ofrece un «Dibu Martínez» y un «Rodrigo De Paul» repetidos a cambio de un «Cuti Romero».

Al aceptar la oferta, el coordinador comprueba que los tres ejemplares siguen disponibles y que ambas billeteras conservan una copia de cada figurita que entregan. Después encola las tres transferencias de 1 FIG como una sola operación. El bloque confirma el intercambio completo.

**Escenario 4: El Desafío Completado**
El usuario pega su nuevo "Cuti Romero" y llena la hoja. El Coordinador detecta esto y dispara un contrato inteligente que premia al usuario transfiriendo una figurita exclusiva o 2000 PTS desde la Tesorería hacia su billetera.

### Justificación del Uso de Blockchain
**Resiliencia y Escalabilidad ante Picos de Demanda:** Durante un Mundial, el tráfico masivo colapsa los servidores. Aquí, las peticiones para abrir sobres se encolan asincrónicamente en RabbitMQ. Los nodos workers validan estas operaciones de forma paralela, garantizando que el sistema no se caiga.

**Transparencia de la "Rareza":** Al ser una blockchain, cualquiera puede auditar el registro y verificar matemáticamente cuántas figuritas "Legendarias" fueron emitidas realmente, garantizando un juego justo.

**Objetivo de la Prueba de Trabajo (PoW) en StickerChain**
La minería mediante fuerza bruta (algoritmos de hash en CUDA) protege la economía del álbum:

**1. Prevención de Duplicación (Doble Gasto):** Si un usuario intenta clonar su figurita más rara enviándola a dos amigos simultáneamente, el tiempo criptográfico que exige el PoW le permite al sistema validar el historial y rechazar la segunda transacción, protegiendo el valor de la colección.

**2. Intercambios Seguros sin Confianza Central:** El esfuerzo computacional consolida las transacciones P2P en el mercado. Asegura que nadie pueda alterar el bloque una vez minado para revertir un cambio legítimo luego de haber recibido la figurita del otro jugador.
