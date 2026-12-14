# Diagrama de StickerChain

La web y los servicios centrales se ubican en GKE. Un cliente en la PC conecta RabbitMQ con la GPU que reservamos en InferHive.

```mermaid
flowchart LR
    Usuario[Navegador y billetera] -->|HTTPS| Entrada

    subgraph GKE[Google Kubernetes Engine]
        Entrada[Ingress y certificado] --> Web[React en Nginx]
        Web -->|API| NCT[NCT líder y dos réplicas]
        NCT -->|Redis y permiso de liderazgo| Estado[(Bloques y operaciones)]
        NCT -->|Candidato| TRP[TRP]
        TRP -->|Rangos de nonces| Cola[(RabbitMQ)]
        Cola -->|Tareas| CPU[Mineros CPU]
        CPU -->|Prueba y presencia| Cola
        Cola -->|Prueba y presencia| NCT
    end

    subgraph PC[PC del grupo]
        Cliente[Cliente de minería]
    end

    subgraph InferHive[InferHive]
        GPU[Job temporal con CUDA]
    end
    Cola <-.->|AMQPS por túnel de Kubernetes| Cliente
    Cliente <-.->|Resumen, rango, prefijo y resultado| GPU
```

La web muestra el resultado de una operación después de que el NCT confirma su bloque. Redis y RabbitMQ guardan datos en volúmenes persistentes. Los mineros CPU y GPU reciben tareas por la misma cola, así que el coordinador puede seguir confirmando operaciones usando CPU mientras la parte GPU está fuera de servicio.
