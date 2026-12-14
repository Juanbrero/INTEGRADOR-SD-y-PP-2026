"""
Microservicio: Nodo Coordinador de Tareas (NCT) - Backend y Oráculo
Este componente es el corazón de la red StickerChain. Implementa una API REST asíncrona
con FastAPI. Cumple el rol de 'Join' dentro de la topología distribuida.

Responsabilidades Arquitectónicas:
1. Recepción y Validación: Actúa como Oráculo verificando las reglas de los 4 Smart Contracts
   antes de autorizar una transacción.
2. Empaquetado (Block Proposal): Agrupa transacciones autorizadas en un "Bloque Candidato" y
   las delega al Pool de Transacciones (TrP) para su fragmentación y minado.
3. Consenso y Persistencia (Join): Escucha eventos asíncronos desde RabbitMQ. Cuando un Worker
   encuentra el hash matemático correcto, este nodo valida criptográficamente la Prueba de Trabajo (PoW)
   y, de ser válida, adjunta formalmente el bloque al estado distribuido en Redis.
"""

import hashlib
import hmac
import json
import os
import random
import threading
import time
from uuid import uuid4

import requests
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from fastapi import FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel
from redis.exceptions import RedisError
from contextlib import asynccontextmanager

from db_blockchain import DBBlockchain, restore_fixture_sticker
from mining import LEADER_KEY, Mining, RESERVED_POINTS, RESERVED_STICKERS, enqueue, operation_key
from mining_protocol import canonical_json

TRP_URL = os.environ.get("TRP_URL", os.environ.get("TRP_SERVICE_URL", "http://127.0.0.1:8001"))
RABBITMQ_URL = os.environ.get("RABBITMQ_URL", "amqp://guest:guest@localhost:5672")
db = DBBlockchain()


@asynccontextmanager
async def lifespan(app: FastAPI):
    stop = threading.Event()
    if not PEERS:
        start_election()
    threads = [
        threading.Thread(target=bully_monitor, args=(stop,), daemon=True),
        threading.Thread(target=mining.dispatch_loop, args=(stop, is_leader), daemon=True),
        threading.Thread(target=mining.join_loop, args=(stop, is_leader), daemon=True),
    ]
    for thread in threads:
        thread.start()
    try:
        yield
    finally:
        stop.set()
        release_leadership()


app = FastAPI(
    title="NCT - StickerChain",
    description="Nodo Coordinador y Oráculo de Contratos Inteligentes",
    lifespan=lifespan,
)

# ==============================================================================
# ESTADO DEL ALGORITMO DE BULLY
# ==============================================================================
HOSTNAME = os.environ.get("HOSTNAME", "nct-0")
try:
    NODE_ID = int(HOSTNAME.split("-")[-1])
except ValueError:
    NODE_ID = 0

PEERS_ENV = os.environ.get("PEERS", "nct-0.nct-svc:8000,nct-1.nct-svc:8000,nct-2.nct-svc:8000")
PEERS = {}
for peer in (item.strip() for item in PEERS_ENV.split(",")):
    suffix = peer.split(".")[0].split(":")[0].rsplit("-", 1)[-1]
    if suffix.isascii() and suffix.isdecimal():
        PEERS[int(suffix)] = peer
LEASE_SECONDS = 15
LEADER_TOKEN = f"{NODE_ID}:{uuid4().hex}"
ELECTION_LOCK = threading.Lock()
mining = Mining(db, TRP_URL, RABBITMQ_URL, leader_token=LEADER_TOKEN)

# A higher-ranked Bully node can preempt a lower-ranked lease. A running owner
# renews only its own token, so a restarted or partitioned process cannot fence it out.
CLAIM_LEASE = """
local current = redis.call('GET', KEYS[1])
if current and current ~= ARGV[1] then
    local owner = tonumber(string.match(current, '^([0-9]+):'))
    if owner and owner >= tonumber(ARGV[2]) then return 0 end
end
redis.call('SET', KEYS[1], ARGV[1], 'EX', ARGV[3])
return 1
"""
RENEW_LEASE = """
if redis.call('GET', KEYS[1]) == ARGV[1] then
    return redis.call('EXPIRE', KEYS[1], ARGV[2])
end
return 0
"""
RELEASE_LEASE = """
if redis.call('GET', KEYS[1]) == ARGV[1] then
    return redis.call('DEL', KEYS[1])
end
return 0
"""


def leader_token():
    try:
        return db.client.get(LEADER_KEY)
    except RedisError:
        return None


def lease_owner(token):
    return int(token.split(":", 1)[0]) if token else None


def release_leadership():
    try:
        db.client.eval(RELEASE_LEASE, 1, LEADER_KEY, LEADER_TOKEN)
    except RedisError:
        pass


def start_election():
    if not ELECTION_LOCK.acquire(blocking=False):
        return
    try:
        if is_leader():
            return
        for peer_id, peer in PEERS.items():
            if peer_id <= NODE_ID:
                continue
            try:
                response = requests.post(f"http://{peer}/bully/election",
                                         json={"node_id": NODE_ID, "hostname": HOSTNAME}, timeout=2)
                if response.ok and response.json().get("status") == "ok":
                    return
            except (requests.RequestException, ValueError):
                continue
        if db.client.eval(CLAIM_LEASE, 1, LEADER_KEY, LEADER_TOKEN, NODE_ID, LEASE_SECONDS):
            print(f"NCT {NODE_ID}: líder de minado", flush=True)
    except RedisError:
        pass
    finally:
        ELECTION_LOCK.release()


def is_leader():
    return leader_token() == LEADER_TOKEN


def bully_monitor(stop):
    while not stop.is_set():
        token = leader_token()
        if token == LEADER_TOKEN:
            try:
                db.client.eval(RENEW_LEASE, 1, LEADER_KEY, LEADER_TOKEN, LEASE_SECONDS)
            except RedisError:
                pass
        elif token is None or lease_owner(token) < NODE_ID:
            start_election()
        stop.wait(3)


@app.middleware("http")
async def bully_leadership_middleware(request: Request, call_next):
    should_forward = request.method == "POST" and request.url.path.startswith("/smart_contracts/")
    if should_forward:
        token = await run_in_threadpool(leader_token)
        if token == LEADER_TOKEN:
            return await call_next(request)
        leader = PEERS.get(lease_owner(token))
        if leader == PEERS.get(NODE_ID):
            leader = None
        if not leader:
            return JSONResponse({"detail": "Elección de líder en progreso."}, status_code=503)
        try:
            upstream = await run_in_threadpool(
                requests.post, f"http://{leader}{request.url.path}",
                params=dict(request.query_params), data=await request.body(),
                headers={"Content-Type": request.headers.get("Content-Type", "application/json")},
                timeout=5,
            )
        except requests.RequestException:
            return JSONResponse({"detail": "El nodo líder no responde."}, status_code=503)
        return Response(upstream.content, status_code=upstream.status_code, media_type="application/json")
    return await call_next(request)


class BullyMessage(BaseModel):
    node_id: int
    hostname: str

@app.post("/bully/election")
def bully_election(msg: BullyMessage):
    if msg.node_id < NODE_ID:
        threading.Thread(target=start_election, daemon=True).start()
        return {"status": "ok", "message": "I will take over"}
    return {"status": "ignored"}


@app.get("/bully/heartbeat")
def bully_heartbeat():
    return {"status": "alive", "node_id": NODE_ID, "is_leader": is_leader()}

# ==============================================================================
# Pool de Figuritas y RNG (Gacha System - Mundial 2026)
# ==============================================================================

EQUIPOS_MUNDIAL = {}
JUGADORES_DORADOS = []

def cargar_base_datos_mundial():
    global EQUIPOS_MUNDIAL, JUGADORES_DORADOS
    # Ruta al archivo .txt ubicado en la raíz del proyecto
    archivo = os.path.join(os.path.dirname(os.path.dirname(__file__)), "mundial_2026_album_figuritas.txt")
    if not os.path.exists(archivo):
        print("ADVERTENCIA: No se encontró el archivo del Mundial 2026.")
        return
        
    with open(archivo, "r", encoding="utf-8") as f:
        lineas = f.readlines()
        
    equipo_actual = None
    modo = None
    
    for linea in lineas:
        linea = linea.strip()
        if linea.startswith("EQUIPO:"):
            equipo_actual = linea.split("EQUIPO:")[1].strip()
            EQUIPOS_MUNDIAL[equipo_actual] = []
        elif linea.startswith("JUGADORES DESTACADOS"):
            modo = "destacados"
        elif linea.startswith("PLANTILLA COMPLETA"):
            modo = "plantilla"
        elif linea.startswith("*") and modo == "destacados":
            jugador = linea.replace("*", "").strip()
            if jugador not in JUGADORES_DORADOS:
                JUGADORES_DORADOS.append(jugador)
        elif modo == "plantilla" and linea and linea[0].isdigit():
            partes = linea.split(".", 1)
            if len(partes) == 2:
                num = int(partes[0].strip())
                jugador = partes[1].strip()
                if num <= 20:
                    if jugador == "[Jugador por confirmar]":
                        jugador = f"Jugador {num} (Por confirmar)"
                    EQUIPOS_MUNDIAL[equipo_actual].append(jugador)

cargar_base_datos_mundial()

RAREZAS = [
    {"nivel": "Común", "probabilidad": 0.70},
    {"nivel": "Épica", "probabilidad": 0.25},
    {"nivel": "Legendaria", "probabilidad": 0.05}
]

def generar_figurita_rng():
    """
    Algoritmo de Probabilidad para generar figuritas.
    Garantiza la escasez matemática de las rarezas mayores.
    """
    rand_rareza = random.random()
    acumulado = 0.0
    rareza_elegida = "Común"
    for r in RAREZAS:
        acumulado += float(r["probabilidad"])
        if rand_rareza <= acumulado:
            rareza_elegida = r["nivel"]
            break
            
    equipo = random.choice([equipo for equipo, jugadores in EQUIPOS_MUNDIAL.items() if jugadores])
    jugador = random.choice(EQUIPOS_MUNDIAL[equipo])
    
    # Generar ID único usando criptografía simple para rastrear la figurita
    fig_id = f"FIG_{uuid4().hex}"
    
    return {
        "fig_id": fig_id,
        "tipo": "NFT_Sticker",
        "jugador": jugador,
        "equipo": equipo,
        "rareza": rareza_elegida
    }

QR_SECRET_KEY = os.environ.get("QR_SECRET_KEY", "")


class SignedTransaction(BaseModel):
    public_key: str
    payload: dict
    signature: str


def signed_wallet(req):
    try:
        public_key = serialization.load_pem_public_key(req.public_key.encode("utf-8"))
        if not isinstance(public_key, rsa.RSAPublicKey):
            raise ValueError("Se requiere clave RSA")
        public_key.verify(
            bytes.fromhex(req.signature),
            canonical_json(req.payload).encode("utf-8"),
            padding.PKCS1v15(),
            hashes.SHA256(),
        )
    except InvalidSignature:
        raise HTTPException(403, "La firma digital es inválida.")
    except (ValueError, TypeError):
        raise HTTPException(400, "La clave pública o la firma tienen un formato inválido.")
    # Use one canonical PEM for a given key, including the original Web Crypto format.
    pem = public_key.public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
    return "0x" + hashlib.sha256(pem.rstrip()).hexdigest()[:40]


def text_field(payload, key, max_length=128):
    value = payload.get(key)
    if not isinstance(value, str) or not 0 < len(value.strip()) <= max_length:
        raise HTTPException(400, f"Campo inválido: {key}.")
    return value.strip()


def require_action(req, action):
    if req.payload.get("action") != action:
        raise HTTPException(400, f"La firma debe corresponder a {action}.")


def transfer(sender, receiver, amount, metadata):
    return dict(usuario_a=sender, usuario_b=receiver, monto=amount, metadata=metadata)


def pending(operation_id, **extra):
    return dict(status="pending", operation_id=operation_id, **extra)


@app.get("/health")
def health():
    db.client.ping()
    return {"status": "ok", "leader": is_leader(), "node_id": NODE_ID}


@app.get("/status")
def status():
    services = dict(nct="ok", redis="unavailable", trp="unavailable", rabbitmq="unknown",
                    worker_cpu="unknown", worker_gpu="unknown")
    workers = None
    try:
        workers = mining.worker_counts()
        services["redis"] = "ok"
        for mode, count in workers.items():
            services[f"worker_{mode}"] = "ok" if count else "offline"
    except RedisError:
        pass
    try:
        response = requests.get(f"{TRP_URL}/status", timeout=2)
        response.raise_for_status()
        services["trp"] = "ok"
        services["rabbitmq"] = response.json()["rabbitmq"]
    except (requests.RequestException, ValueError, KeyError, TypeError):
        pass
    healthy = all(services[name] == "ok" for name in ("redis", "trp", "rabbitmq")) and any((workers or {}).values())
    return JSONResponse(dict(status="ok" if healthy else "degraded", services=services, workers=workers),
                        status_code=200 if healthy else 503)


@app.post("/wallet/register_alias")
def register_alias(req: SignedTransaction):
    wallet = signed_wallet(req)
    alias = text_field(req.payload, "alias", 40)
    if len(alias) < 3:
        raise HTTPException(400, "El alias debe tener al menos 3 caracteres.")
    alias_key = f"alias:{alias.casefold()}"

    def register(pipe):
        owner = pipe.get(alias_key)
        if owner and owner != wallet:
            raise HTTPException(409, "El alias ya está en uso.")
        pipe.multi()
        pipe.set(alias_key, wallet)
        pipe.set(f"wallet_alias:{wallet}", alias)
        return {"status": "success", "wallet_id": wallet}

    return db.atomic(register)


@app.get("/wallet/resolve_alias")
def resolve_alias(alias: str):
    wallet = db.client.get(f"alias:{alias.strip().casefold()}")
    if not wallet:
        raise HTTPException(404, "Alias no encontrado.")
    return {"wallet_id": wallet}


@app.get("/album_template")
def get_album_template():
    return {"equipos": EQUIPOS_MUNDIAL, "jugadores_dorados": JUGADORES_DORADOS}


@app.get("/wallet/balance")
def get_wallet_balance(address: str):
    return {"status": "success", "address": address, "estado": db.get_wallet_state(address)}


@app.get("/operations/{operation_id}")
def get_operation(operation_id: str):
    raw = db.client.get(operation_key(operation_id))
    if not raw:
        raise HTTPException(404, "Operación no encontrada.")
    return json.loads(raw)


@app.post("/smart_contracts/mint_points", status_code=202)
def mint_points_contract(req: SignedTransaction):
    wallet = signed_wallet(req)
    nonce = text_field(req.payload, "nonce")
    signature = text_field(req.payload, "firma_hmac", 64)
    if not QR_SECRET_KEY:
        raise HTTPException(503, "El NCT todavía no tiene configurada la clave del emisor QR.")
    expected = hmac.new(QR_SECRET_KEY.encode(), nonce.encode(), hashlib.sha256).hexdigest()
    if not signature.isascii() or not hmac.compare_digest(signature, expected):
        raise HTTPException(403, "La firma del QR es inválida.")

    def redeem(pipe):
        key = f"qr_usado:{nonce}"
        if pipe.exists(key):
            raise HTTPException(409, "Este QR ya fue canjeado.")
        pipe.multi()
        operation_id = enqueue(pipe, [
            transfer("Sistema_Sponsor", wallet, 500, {"concepto": f"Canje QR {nonce}"}),
        ])
        pipe.set(key, operation_id)
        return pending(operation_id, message="Canje de 500 PTS enviado a minar.")

    return db.atomic(redeem)


PACK_PRICE = 500
STICKERS_PER_PACK = 5


@app.post("/smart_contracts/buy_pack", status_code=202)
def buy_pack_contract(req: SignedTransaction):
    wallet = signed_wallet(req)
    require_action(req, "buy_pack")
    if not req.payload.get("request_id") and type(req.payload.get("timestamp")) is not int:
        raise HTTPException(400, "Falta el identificador de la compra.")
    quantity = req.payload.get("cantidad", 1)
    if type(quantity) is not int or quantity < 1:
        raise HTTPException(400, "Elegí una cantidad entera de sobres mayor que cero.")
    total = PACK_PRICE * quantity
    request_digest = hashlib.sha256(canonical_json(req.payload).encode()).hexdigest()
    receipt_key = f"pack_request:{wallet}:{request_digest}"

    def buy(pipe):
        receipt = pipe.get(receipt_key)
        if receipt:
            return json.loads(receipt)
        balance = db.get_wallet_state(wallet)["puntos_disponibles"]
        reserved = int(pipe.hget(RESERVED_POINTS, wallet) or 0)
        if balance - reserved < total:
            raise HTTPException(409, "El saldo disponible no alcanza para esa cantidad de sobres.")
        if not any(EQUIPOS_MUNDIAL.values()):
            raise HTTPException(503, "El catálogo del álbum no está disponible.")
        treasury = "Direccion_Nula_Tesoreria"
        cards = [generar_figurita_rng() for _ in range(quantity * STICKERS_PER_PACK)]
        movements = [transfer(wallet, treasury, total, {"concepto": "Apertura de sobre"})]
        movements.extend(transfer(treasury, wallet, 1, card) for card in cards)
        pipe.multi()
        operation_id = enqueue(pipe, movements, points=(wallet, total))
        receipt = pending(operation_id, cartas=cards, cantidad=quantity, costo=total)
        pipe.set(receipt_key, json.dumps(receipt))
        return receipt

    return db.atomic(buy)


LIVE_LISTINGS = "live_market:active"
LIVE_LISTED_STICKERS = "live_market:listed_stickers"


def eligible_stickers(wallet, client, *, selected_ids=frozenset(), listing_id=None):
    cards = [card for card in db.get_wallet_state(wallet)["figuritas_poseidas"]
             if card.get("equipo") and card.get("jugador")]
    if not cards:
        return {}
    ids = [card["fig_id"] for card in cards]
    reservations = client.hmget(RESERVED_STICKERS, ids)
    listings = client.hmget(LIVE_LISTED_STICKERS, ids)
    available = [card for card, reserved, listed in zip(cards, reservations, listings)
                 if not reserved and (not listed or listed == listing_id)]
    album_copies = {}
    for card in available:
        identity = (card["equipo"], card["jugador"])
        current = album_copies.get(identity)
        # An existing offer can use its selected copies if another one stays in the album.
        if current is None or (card["fig_id"] not in selected_ids and
                               (current in selected_ids or card.get("rareza") == "Legendaria")):
            album_copies[identity] = card["fig_id"]
    album_ids = set(album_copies.values())
    return {card["fig_id"]: card for card in available if card["fig_id"] not in album_ids}


@app.get("/wallet/tradable")
def tradable_stickers(address: str):
    return {"figuritas": list(eligible_stickers(address, db.client).values())}


def swap_ids(payload, field):
    ids = payload.get(field)
    if not isinstance(ids, list):
        return [text_field(payload, field)]
    if not ids or any(not isinstance(item, str) or not 0 < len(item.strip()) <= 128 for item in ids):
        raise HTTPException(400, "Elegí al menos un ejemplar válido de cada billetera.")
    return [item.strip() for item in ids]


def swap_cards(wallet, ids, client, *, existing_offer=False, listing_id=None):
    requested = set(ids)
    eligible = eligible_stickers(wallet, client, selected_ids=requested if existing_offer else frozenset(),
                                 listing_id=listing_id)
    if not requested.issubset(eligible):
        raise HTTPException(409, "Todas las figuritas de la oferta deben estar disponibles como repetidas.")
    return [eligible[fig_id] for fig_id in ids]


def normalize_swap_offer(offer):
    for plural, singular in (("figuritas_ofrecidas", "fig_ofrecida"), ("figuritas_solicitadas", "fig_solicitada")):
        cards = offer[plural] if plural in offer else [offer[singular]]
        offer[plural] = [restore_fixture_sticker(card) for card in cards]
    if len(offer["figuritas_ofrecidas"]) == len(offer["figuritas_solicitadas"]) == 1:
        offer["fig_ofrecida"] = offer["figuritas_ofrecidas"][0]
        offer["fig_solicitada"] = offer["figuritas_solicitadas"][0]
    return offer


def live_listing_key(listing_id):
    return f"live_market:listing:{listing_id}"


def live_proposals_key(listing_id):
    return f"live_market:proposals:{listing_id}"


def get_live_listing(client, listing_id):
    raw = client.get(live_listing_key(listing_id))
    if not raw:
        raise HTTPException(404, "No se encontró la publicación.")
    return json.loads(raw)


def active_live_listing(client, listing_id):
    listing = get_live_listing(client, listing_id)
    if listing["estado"] != "ACTIVA":
        raise HTTPException(409, "La publicación ya no está disponible.")
    return listing


def competing_live_offers(client, listing_id, winner=None):
    keys = [f"swap_offer:{offer_id}" for offer_id in client.smembers(live_proposals_key(listing_id))
            if offer_id != winner]
    offers = [json.loads(raw) for raw in client.mget(keys) if raw] if keys else []
    return [offer for offer in offers if offer["estado"] == "PENDIENTE" and offer["expires_at"] > time.time()]


def close_live_listing(pipe, listing, competitors, *, winner=None):
    listing_id = listing["listing_id"]
    listing["estado"] = "ADJUDICADA" if winner else "RETIRADA"
    reason = "PUBLICACION_ADJUDICADA" if winner else "PUBLICACION_RETIRADA"
    if winner:
        listing["oferta_aceptada"] = winner

    pipe.set(live_listing_key(listing_id), json.dumps(listing))
    pipe.zrem(LIVE_LISTINGS, listing_id)
    pipe.hdel(LIVE_LISTED_STICKERS, listing["figurita"]["fig_id"])
    pipe.delete(live_proposals_key(listing_id))
    for offer in competitors:
        offer.update(estado="CANCELADA", motivo_cancelacion=reason)
        pipe.set(f"swap_offer:{offer['offer_id']}", json.dumps(offer))


@app.get("/live_market/listings")
def list_live_market():
    keys = [live_listing_key(listing_id) for listing_id in db.client.zrevrange(LIVE_LISTINGS, 0, -1)]
    listings = [json.loads(raw) for raw in db.client.mget(keys) if raw] if keys else []
    return {"publicaciones": [listing for listing in listings if listing["estado"] == "ACTIVA"]}


@app.post("/live_market/publish", status_code=201)
def publish_live_listing(req: SignedTransaction):
    owner = signed_wallet(req)
    require_action(req, "publish_listing")
    fig_id = text_field(req.payload, "fig_id")
    request_id = text_field(req.payload, "request_id")
    request_key = f"live_market:request:{owner}:{request_id}"

    def publish(pipe):
        saved = pipe.get(request_key)
        if saved:
            return get_live_listing(pipe, saved)
        alias = pipe.get(f"wallet_alias:{owner}")
        if not alias:
            raise HTTPException(409, "Registrá el alias de tu billetera antes de publicar.")
        card = swap_cards(owner, [fig_id], pipe)[0]
        listing_id = uuid4().hex
        listing = dict(listing_id=listing_id, titular_wallet=owner, titular_alias=alias,
                       figurita=card, estado="ACTIVA", timestamp=time.time())
        pipe.multi()
        pipe.set(live_listing_key(listing_id), json.dumps(listing))
        pipe.set(request_key, listing_id)
        pipe.hset(LIVE_LISTED_STICKERS, fig_id, listing_id)
        pipe.zadd(LIVE_LISTINGS, {listing_id: listing["timestamp"]})
        return listing

    return db.atomic(publish)


@app.post("/live_market/withdraw")
def withdraw_live_listing(req: SignedTransaction):
    owner = signed_wallet(req)
    require_action(req, "withdraw_listing")
    listing_id = text_field(req.payload, "listing_id")

    def withdraw(pipe):
        listing = get_live_listing(pipe, listing_id)
        if listing["titular_wallet"] != owner:
            raise HTTPException(403, "Solo puede retirar la publicación su titular.")
        if listing["estado"] == "RETIRADA":
            return listing
        if listing["estado"] != "ACTIVA":
            raise HTTPException(409, "La publicación ya tiene una oferta aceptada.")
        competitors = competing_live_offers(pipe, listing_id)
        pipe.multi()
        close_live_listing(pipe, listing, competitors)
        return listing

    return db.atomic(withdraw)


@app.post("/smart_contracts/create_swap_offer", status_code=201)
def create_swap_offer(req: SignedTransaction):
    sender = signed_wallet(req)
    require_action(req, "create_swap_offer")
    listing_id = text_field(req.payload, "listing_id") if "listing_id" in req.payload else None
    alias = text_field(req.payload, "usuario_b", 40) if listing_id is None else None
    offered_ids = swap_ids(req.payload, "fig_x")
    wanted_ids = swap_ids(req.payload, "fig_y") if listing_id is None else []
    if len(set(offered_ids + wanted_ids)) != len(offered_ids) + len(wanted_ids):
        raise HTTPException(400, "Un ejemplar solo puede aparecer una vez en la oferta.")
    request_id = text_field(req.payload, "request_id")
    request_key = f"swap_request:{sender}:{request_id}"

    def create(pipe):
        saved = pipe.get(request_key)
        if saved:
            return normalize_swap_offer(json.loads(pipe.get(f"swap_offer:{saved}")))
        listing = active_live_listing(pipe, listing_id) if listing_id else None
        receiver = listing["titular_wallet"] if listing else pipe.get(f"alias:{alias.casefold()}")
        if not receiver:
            raise HTTPException(404, "Alias no encontrado.")
        if sender == receiver:
            raise HTTPException(400, "Elegí otra billetera para intercambiar.")
        sender_alias = pipe.get(f"wallet_alias:{sender}")
        if not sender_alias:
            raise HTTPException(409, "Registrá el alias de tu billetera antes de crear una oferta.")
        offered = swap_cards(sender, offered_ids, pipe)
        wanted = [listing["figurita"]] if listing else swap_cards(receiver, wanted_ids, pipe)
        offer_id = uuid4().hex
        now = int(time.time())
        offer = normalize_swap_offer(dict(
            offer_id=offer_id, emisor_wallet=sender, emisor_alias=sender_alias,
            receptor_wallet=receiver, receptor_alias=listing["titular_alias"] if listing else alias,
            figuritas_ofrecidas=offered, figuritas_solicitadas=wanted,
            timestamp=now, expires_at=now + 86400, estado="PENDIENTE",
        ))
        if listing_id:
            offer["listing_id"] = listing_id
        pipe.multi()
        pipe.set(f"swap_offer:{offer_id}", json.dumps(offer))
        pipe.set(request_key, offer_id)
        for wallet in (sender, receiver):
            pipe.lpush(f"swap_inbox:{wallet}", offer_id)
        if listing_id:
            pipe.sadd(live_proposals_key(listing_id), offer_id)
        return offer

    return db.atomic(create)


@app.post("/smart_contracts/list_swap_offers")
def list_swap_offers(req: SignedTransaction):
    wallet = signed_wallet(req)
    require_action(req, "list_swap_offers")
    ids = db.client.lrange(f"swap_inbox:{wallet}", 0, -1)
    offers = []
    if ids:
        for raw in db.client.mget([f"swap_offer:{offer_id}" for offer_id in ids]):
            if raw:
                offer = normalize_swap_offer(json.loads(raw))
                if offer["estado"] == "PENDIENTE" and offer["expires_at"] <= time.time():
                    offer["estado"] = "VENCIDA"
                offers.append(offer)
    return {"ofertas": offers}


@app.post("/smart_contracts/respond_swap_offer")
def respond_swap_offer(req: SignedTransaction):
    wallet = signed_wallet(req)
    action = req.payload.get("action")
    if action not in ("accept", "reject", "cancel"):
        raise HTTPException(400, "Respuesta de intercambio inválida.")
    offer_id = text_field(req.payload, "offer_id")

    def respond(pipe):
        key = f"swap_offer:{offer_id}"
        raw = pipe.get(key)
        if raw is None:
            raise HTTPException(404, "Oferta no encontrada.")
        offer = normalize_swap_offer(json.loads(raw))
        sender, receiver = offer["emisor_wallet"], offer["receptor_wallet"]
        if wallet != (sender if action == "cancel" else receiver):
            raise HTTPException(403, "Tu billetera no puede responder a esta oferta.")
        if action == "accept" and offer["estado"] in ("EN_MINADO", "CONFIRMADA"):
            return offer
        if offer["estado"] != "PENDIENTE" or offer["expires_at"] <= time.time():
            raise HTTPException(409, "La oferta ya no está pendiente.")

        listing_id = offer.get("listing_id")
        if action == "accept":
            listing = active_live_listing(pipe, listing_id) if listing_id else None
            competitors = competing_live_offers(pipe, listing_id, offer_id) if listing else []
            offered_ids = [card["fig_id"] for card in offer["figuritas_ofrecidas"]]
            wanted_ids = [card["fig_id"] for card in offer["figuritas_solicitadas"]]
            offered = swap_cards(sender, offered_ids, pipe, existing_offer=True)
            wanted = swap_cards(receiver, wanted_ids, pipe, existing_offer=True, listing_id=listing_id)
            movements = [transfer(source, target, 1, dict(card, operacion="SWAP_P2P"))
                         for source, target, cards in ((sender, receiver, offered), (receiver, sender, wanted))
                         for card in cards]
            pipe.multi()
            operation_id = enqueue(pipe, movements, stickers=offered_ids + wanted_ids, offer_id=offer_id)
            offer.update(estado="EN_MINADO", operation_id=operation_id)
            if listing:
                close_live_listing(pipe, listing, competitors, winner=offer_id)
        else:
            pipe.multi()
            offer["estado"] = "RECHAZADA" if action == "reject" else "CANCELADA"
            if listing_id:
                pipe.srem(live_proposals_key(listing_id), offer_id)
        pipe.set(key, json.dumps(offer))
        return offer

    return db.atomic(respond)


@app.post("/smart_contracts/swap_stickers", include_in_schema=False)
def retired_direct_swap():
    raise HTTPException(410, "El intercambio requiere una oferta y la firma de ambas partes.")


def reward(wallet, challenge):
    cards = db.get_wallet_state(wallet)["figuritas_poseidas"]
    if challenge == "LOGIN_DIARIO":
        return 50, "Login diario"
    if challenge == "COLECCIONISTA_PRINCIPIANTE" and len({card.get("jugador") for card in cards if card.get("jugador")}) >= 5:
        return 500, "Logro de cinco jugadores distintos"
    if challenge == "FIGURITA_DORADA" and any(
        card.get("jugador") in JUGADORES_DORADOS and card.get("rareza") == "Legendaria" for card in cards
    ):
        return 2000, "Logro de figurita dorada"
    if challenge == "HOJA_COMPLETA":
        by_team = {}
        for card in cards:
            if card.get("equipo") and card.get("jugador"):
                by_team.setdefault(card["equipo"], set()).add(card["jugador"])
        if any(len(players) >= 20 for players in by_team.values()):
            return 5000, "Selección completada"
    raise HTTPException(400, "El logro no existe o falta progreso para reclamarlo.")


@app.post("/smart_contracts/claim_reward", status_code=202)
def claim_reward_contract(req: SignedTransaction):
    wallet = signed_wallet(req)
    challenge = text_field(req.payload, "tipo_desafio")
    day = time.strftime("%Y-%m-%d") if challenge == "LOGIN_DIARIO" else "unico"
    key = f"desafio_completado:{wallet}:{challenge}:{day}"

    def claim(pipe):
        if pipe.exists(key):
            raise HTTPException(409, "Este logro ya fue reclamado.")
        amount, label = reward(wallet, challenge)
        pipe.multi()
        operation_id = enqueue(pipe, [
            transfer("Direccion_Nula_Tesoreria", wallet, amount, {"concepto": label}),
        ])
        pipe.set(key, operation_id, ex=86400 if challenge == "LOGIN_DIARIO" else None)
        return pending(operation_id, message=f"Recompensa de {amount} PTS enviada a minar.")

    return db.atomic(claim)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
