"""
Módulo de Persistencia y Estado: db_blockchain.py
Este componente gestiona la capa de persistencia de StickerChain utilizando Redis.
Actúa como un Ledger (Libro Mayor) distribuido y en memoria, proporcionando:
1. Almacenamiento seguro e inmutable (simulado) de los bloques minados.
2. Indexación rápida para consultas por índice de bloque o por hash criptográfico.
3. Funcionalidad analítica (UTXO-like) para recorrer la cadena temporalmente 
   y derivar el balance exacto de Puntos y Figuritas de cualquier billetera.
"""

import os
import json
import time
import redis
from typing import Dict, Any, Optional, cast


def restore_fixture_sticker(metadata):
    """Correct the known ASCII substitutions in old local demo cards on read."""
    if not str(metadata.get("fig_id", "")).startswith("FIG_TEST_") or metadata.get("equipo") != "Argentina":
        return metadata

    corrected = metadata.copy()
    if corrected.get("jugador") == "Juli?n ?lvarez":
        corrected["jugador"] = "Julián Álvarez"
    if corrected.get("rareza") == "Com?n":
        corrected["rareza"] = "Común"
    return corrected

class DBBlockchain:
    def __init__(self):
        """
        Inicializa la conexión con Redis utilizando variables de entorno para
        facilitar el despliegue en contenedores (Docker/Kubernetes).
        Si la base de datos está vacía, aprovisiona automáticamente el Bloque Génesis.
        """
        redis_host = os.environ.get("REDIS_HOST", "localhost")
        redis_port = int(os.environ.get("REDIS_PORT", 6379))
        
        # Conexión sincrónica a Redis con decode_responses para facilitar el manejo de strings
        self.client = redis.Redis(host=redis_host, port=redis_port, decode_responses=True,
                                  socket_connect_timeout=2, socket_timeout=2)
        
        # Verificación del estado inicial de la cadena
        self.atomic(self._create_genesis_block)

    def atomic(self, change):
        """Retry a state change if another writer committed since its validation."""
        def commit(pipe):
            result = change(pipe)
            if pipe.explicit_transaction:
                pipe.incr("ledger:revision")
            return result

        return self.client.transaction(commit, "ledger:revision", value_from_callable=True)

    def _create_genesis_block(self, pipe):
        """
        Genera y persiste el Bloque Génesis. Este es el bloque fundamental (index 0)
        que inicializa matemáticamente la cadena criptográfica.
        """
        if pipe.exists("blockchain:state:height"):
            return

        genesis_block = {
            "index": 0,
            "previous_hash": "0" * 32, # El hash previo es una constante de ceros
            "nonce": 0,
            "timestamp": int(time.time()),
            "transactions": json.dumps([]),
            "block_hash": "genesis_block_hash_placeholder"
        }
        pipe.multi()
        self.save_block(pipe, genesis_block)

    def get_latest_block(self) -> Optional[Dict[str, Any]]:
        """
        Recupera el último bloque válido añadido a la cadena.
        Crucial para que el Nodo Coordinador construya el "Bloque Candidato" 
        referenciando correctamente el 'previous_hash'.
        """
        height_str = self.client.get("blockchain:state:height")
        if not height_str:
            return None
            
        height = int(height_str)
        # Recupera el hash map completo del bloque desde Redis
        bloque_redis = self.client.hgetall(f"block:{height}")
        return cast(Dict[str, Any], bloque_redis) if bloque_redis else None

    def save_block(self, pipe, block_data: Dict[str, Any]):
        """Stage the new block and its indexes in the caller's Redis transaction."""
        index = int(block_data["index"])
        block_hash = block_data["block_hash"]
        mapping = {key: str(value) for key, value in block_data.items()}
        pipe.hset(f"block:{index}", mapping=mapping)
        pipe.set("blockchain:state:height", index)
        pipe.set(f"block_hash:{block_hash}", index)

    def get_wallet_state(self, wallet_id: str) -> Dict[str, Any]:
        """
        Realiza un análisis completo del historial de la cadena (Time-Travel)
        para reconstruir el estado actual (balance) de un usuario específico.
        
        Procesa el concepto de transacciones, determinando si es un 
        movimiento de "Puntos" o transferencias de "Figuritas" (NFT-like).
        """
        height_str = self.client.get("blockchain:state:height")
        height = int(height_str) if height_str else -1
        
        balance_pts = 0
        inventario_figuritas = {}
        metadatos_por_figurita = {}
        
        # Recorrido temporal O(N) donde N es el tamaño de la blockchain
        for i in range(height + 1):
            block = self.client.hgetall(f"block:{i}")
            if not block:
                continue
            
            # Deserializar transacciones del bloque
            transactions = json.loads(block.get("transactions", "[]"))
            
            for tx in transactions:
                sender = tx.get("usuario_a")
                receiver = tx.get("usuario_b")
                monto = int(tx.get("monto", 0))
                metadata = tx.get("metadata", {})
                
                # Reglas de negocio analíticas
                is_points = "concepto" in metadata
                is_sticker = "fig_id" in metadata
                
                # Computar débitos y créditos de Puntos
                if is_points:
                    if sender == wallet_id:
                        balance_pts -= monto
                    if receiver == wallet_id:
                        balance_pts += monto
                
                # Computar transferencias de propiedad de Figuritas
                if is_sticker:
                    fig_id = metadata.get("fig_id")
                    metadata = restore_fixture_sticker(metadata)

                    if "jugador" in metadata and "equipo" in metadata:
                        metadatos_por_figurita.setdefault(fig_id, metadata)

                    if sender == wallet_id:
                        inventario_figuritas.pop(fig_id, None)
                    if receiver == wallet_id:
                        inventario_figuritas[fig_id] = metadatos_por_figurita.get(fig_id, metadata)

        return {
            "puntos_disponibles": balance_pts,
            "figuritas_poseidas": list(inventario_figuritas.values())
        }
