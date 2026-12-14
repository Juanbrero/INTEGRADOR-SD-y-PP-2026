# Pilar 1 — Minería en CPU y GPU

En esta etapa implementamos el cálculo de la prueba de trabajo. El minero recibe un texto base, un prefijo y un rango de números. Prueba distintos números, que llamamos *nonces*, hasta encontrar uno que produzca un hash MD5 con el prefijo pedido. Al indicar un rango podemos repartir la búsqueda entre varios mineros.

```mermaid
flowchart LR
    T[Texto, prefijo y rango] --> C[Minero CPU en Python]
    T --> G[Minero GPU en CUDA]
    C --> R[Nonce y hash o rango sin solución]
    G --> R
```

## Ejecución desde la terminal

El minero CPU se puede ejecutar desde la raíz del repositorio con Python 3.

```bash
python Hit7/hit7_cpu.py abc 0000 0 100000
```

En este ejemplo el nonce `34211` genera el hash `00002f1daee5ee909f41a692ca31423f`. Si se limita el rango a `0–1000`, la búsqueda termina sin encontrar una solución.

Para compilar el minero GPU en una máquina Linux con GPU NVIDIA usamos CUDA Toolkit 12.4.1, un compilador compatible y el submódulo `crypto-c`. El binario se puede compilar y ejecutar sin abrir un IDE. `-arch=native` selecciona la arquitectura de la GPU de esa máquina.

```bash
git submodule update --init
mkdir -p bin
nvcc -rdc=true -arch=native -Iinclude/crypto-c/src -Iinclude/crypto-c -Iinclude \
  Hit7/hit7_cuda.cu include/crypto-c/src/md5.cu -o bin/hit7_cuda
./bin/hit7_cuda abc 0000 0 100000
```

## Decisiones de diseño

- Usamos MD5 para el ejercicio de minado. Las firmas de las billeteras y el resumen que representa cada bloque usan SHA-256.
- Usamos `hashlib` en CPU y `crypto-c` en GPU. En CUDA repartimos los intentos entre muchos hilos. En los primeros ejercicios también usamos Thrust para trabajar con datos en la GPU.
- La [imagen GPU](../Pilar3/apps/Dockerfile.worker) compila con CUDA 12.4.1 para varias arquitecturas NVIDIA. Para correrla hace falta un driver compatible en el nodo que presta la placa. [Compatibilidad de CUDA](https://docs.nvidia.com/deploy/cuda-compatibility/)

Los [resultados de la etapa inicial](../CierreEtapaInicial/informe_cierre_etapa_inicial.md) y las [pruebas por longitud de prefijo](../Hit6/informe_hit6_cpu_gpu.md) corresponden a los mineros aislados. La integración con la cola y el coordinador se explica en el [Pilar 2](../Pilar2/README.md).
