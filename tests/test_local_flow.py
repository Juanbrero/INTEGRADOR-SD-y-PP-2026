"""Run against the local Compose stack with `docker compose exec -T nct python -`."""

import argparse
import hashlib
import json
import os
import sys
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4

import requests
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

sys.path.insert(0, str(Path.cwd() / "Pilar2"))
from db_blockchain import DBBlockchain
from generar_qr_valido import generar_qr_fisico
from mining import Mining, enqueue
from mining_protocol import canonical_json, candidate_digest, proof_hash

BASE = "http://127.0.0.1:8000"


class Wallet:
    def __init__(self, alias):
        self.alias = alias
        self.signer = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.pem = self.signer.public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo,
        ).decode().rstrip()
        self.address = "0x" + hashlib.sha256(self.pem.encode()).hexdigest()[:40]

    def post(self, route, payload):
        signature = self.signer.sign(
            canonical_json(payload).encode("utf-8"), padding.PKCS1v15(), hashes.SHA256(),
        )
        return requests.post(BASE + route, json={
            "public_key": self.pem, "payload": payload, "signature": signature.hex(),
        }, timeout=10)


def get(path, **params):
    response = requests.get(BASE + path, params=params, timeout=5)
    response.raise_for_status()
    return response.json()


def legacy_sticker(card):
    return dict(card, **{key: card[key].encode("ascii", "replace").decode("ascii")
                         for key in ("jugador", "rareza")})


def seed_trade(db, alice, bob, label, *, legacy=False, copies=2):
    """Queue deterministic inventory for the two wallets of an isolated local test."""
    cards_a, cards_b = ([dict(fig_id=f"FIG_TEST_{label}_{group}{copy}", tipo="NFT_Sticker",
                             jugador=player, equipo="Argentina", rareza="Com\u00fan") for copy in range(copies)]
                        for group, player in (("A", "Lionel Messi"), ("B", "Juli\u00e1n \u00c1lvarez")))
    movements = [dict(usuario_a="Fixture_Local", usuario_b=wallet, monto=1,
                      metadata=legacy_sticker(card) if legacy else card)
                 for wallet, cards in ((alice, cards_a), (bob, cards_b)) for card in cards]

    def seed(pipe):
        pipe.multi()
        return enqueue(pipe, movements)

    return db.atomic(seed), cards_a, cards_b


def wait_for_confirmation(operation_id):
    mining_timeout = max(10, float(os.getenv("MINING_TIMEOUT_SECONDS", "25")))
    deadline = time.monotonic() + 2 * mining_timeout + 5
    while time.monotonic() < deadline:
        try:
            operation = get(f"/operations/{operation_id}")
            if operation["status"] == "confirmed":
                return operation
        except requests.Timeout:
            pass
        time.sleep(0.25)
    raise TimeoutError(f"La operaci\u00f3n {operation_id} no fue confirmada")


class LocalFlow(unittest.TestCase):
    def ok(self, response, status):
        self.assertEqual(response.status_code, status, response.text)
        return response.json()

    def test_status_reports_the_cpu_heartbeat_without_requiring_a_gpu(self):
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            response = requests.get(BASE + "/status", timeout=5)
            if response.status_code == 200:
                break
            time.sleep(0.25)
        status = self.ok(response, 200)
        self.assertEqual(status["services"]["rabbitmq"], "ok")
        self.assertGreaterEqual(status["workers"]["cpu"], 1)
        self.assertEqual(status["workers"]["gpu"], 0)
        self.assertEqual(status["services"]["worker_gpu"], "offline")

    def test_demo_seed_matches_album_and_lists_only_spares(self):
        db = DBBlockchain()
        alice, bob = f"test-{uuid4().hex}", f"test-{uuid4().hex}"
        operation_id, a_cards, b_cards = seed_trade(db, alice, bob, uuid4().hex[:10])
        wait_for_confirmation(operation_id)
        roster = get("/album_template")["equipos"]["Argentina"]
        for wallet, expected in ((alice, a_cards), (bob, b_cards)):
            self.assertEqual(get("/wallet/balance", address=wallet)["estado"]["figuritas_poseidas"], expected)
            self.assertEqual(get("/wallet/tradable", address=wallet)["figuritas"], expected[1:])
            self.assertIn(expected[0]["jugador"], roster)

        golden = dict(a_cards[0], fig_id=f"FIG_TEST_{uuid4().hex}", rareza="Legendaria")

        def mint_golden(pipe):
            pipe.multi()
            return enqueue(pipe, [dict(usuario_a="Fixture_Local", usuario_b=alice, monto=1, metadata=golden)])

        wait_for_confirmation(db.atomic(mint_golden))
        self.assertEqual(get("/wallet/tradable", address=alice)["figuritas"], a_cards)

    def test_buy_multiple_packs_as_one_operation(self):
        wallet = Wallet(f"packs-{uuid4().hex[:10]}")
        contract = "/smart_contracts/"
        db = DBBlockchain()
        credits = [self.ok(wallet.post(contract + "mint_points", generar_qr_fisico()), 202) for _ in range(3)]
        for credit in credits:
            wait_for_confirmation(credit["operation_id"])

        def order(quantity):
            return {"action": "buy_pack", "request_id": uuid4().hex, "cantidad": quantity}

        def buy(payload):
            return wallet.post(contract + "buy_pack", payload)

        for invalid in (0, -1, 1.5, "2", True):
            self.ok(buy(order(invalid)), 400)
        self.ok(buy(order(4)), 409)

        purchases = [order(2), order(2)]
        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(buy, purchases))
        self.assertEqual(sorted(response.status_code for response in responses), [202, 409])
        index = next(i for i, response in enumerate(responses) if response.ok)
        receipt = responses[index].json()
        self.assertEqual((receipt["cantidad"], receipt["costo"]), (2, 1000))
        self.assertEqual(len(receipt["cartas"]), 10)
        self.assertEqual(self.ok(buy(purchases[index]), 202), receipt)

        confirmed = wait_for_confirmation(receipt["operation_id"])
        transactions = json.loads(db.client.hget(f"block:{confirmed['block_index']}", "transactions"))
        debits = [tx["monto"] for tx in transactions if tx["usuario_a"] == wallet.address]
        self.assertEqual(debits, [1000])
        self.assertEqual([tx["metadata"] for tx in transactions if tx["usuario_b"] == wallet.address], receipt["cartas"])
        balance = get("/wallet/balance", address=wallet.address)["estado"]
        self.assertEqual(balance["puntos_disponibles"], 500)
        self.assertEqual(balance["figuritas_poseidas"], receipt["cartas"])

    def test_market_and_mining(self):
        label = uuid4().hex[:10]
        alice, bob, outsider = (Wallet(name + label) for name in ("Alicia-", "Rub\u00e9n-", "Prueba-"))
        contract = "/smart_contracts/"
        db = DBBlockchain()
        self.assertTrue(get("/health")["leader"])
        self.assertGreaterEqual(len(get("/album_template")["equipos"]), 48)
        for wallet in (alice, bob, outsider):
            registered = self.ok(wallet.post("/wallet/register_alias", {"alias": wallet.alias}), 200)
            self.assertEqual(registered["wallet_id"], wallet.address)
        self.ok(outsider.post("/wallet/register_alias", {"alias": bob.alias.upper()}), 409)

        qr = generar_qr_fisico()
        credit = self.ok(alice.post(contract + "mint_points", qr), 202)
        self.ok(bob.post(contract + "mint_points", qr), 409)
        wait_for_confirmation(credit["operation_id"])

        # Only one concurrent purchase fits the confirmed balance.
        purchases = [{"action": "buy_pack", "request_id": uuid4().hex} for _ in range(2)]
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda body: alice.post(contract + "buy_pack", body), purchases))
        self.assertEqual(sorted(response.status_code for response in results), [202, 409])
        index = next(i for i, response in enumerate(results) if response.ok)
        receipt = results[index].json()
        replay = self.ok(alice.post(contract + "buy_pack", purchases[index]), 202)
        self.assertEqual(receipt, replay)
        operation = wait_for_confirmation(receipt["operation_id"])
        block = db.client.hgetall(f"block:{operation['block_index']}")
        self.assertEqual(len(json.loads(block["transactions"])), 6)
        self.assertEqual(proof_hash(block["digest"], int(block["nonce"])), block["block_hash"])
        self.assertEqual(get("/wallet/balance", address=alice.address)["estado"]["puntos_disponibles"], 0)
        self.assertEqual(len(get("/wallet/balance", address=alice.address)["estado"]["figuritas_poseidas"]), 5)

        reward = self.ok(alice.post(contract + "claim_reward", {"tipo_desafio": "LOGIN_DIARIO"}), 202)
        self.ok(alice.post(contract + "claim_reward", {"tipo_desafio": "LOGIN_DIARIO"}), 409)
        wait_for_confirmation(reward["operation_id"])

        # Fixed duplicate cards keep the P2P regression independent of the pack RNG.
        operation_id, a_cards, b_cards = seed_trade(db, alice.address, bob.address, label, legacy=True)
        wait_for_confirmation(operation_id)
        offered, wanted = a_cards[1]["fig_id"], b_cards[1]["fig_id"]
        self.assertIn(a_cards[1], get("/wallet/tradable", address=alice.address)["figuritas"])
        self.assertEqual(get("/wallet/tradable", address=bob.address)["figuritas"], b_cards[1:])

        def make_offer(wanted_id=wanted, expected=201):
            return self.ok(alice.post(contract + "create_swap_offer", {
                "action": "create_swap_offer", "usuario_b": bob.alias,
                "fig_x": offered, "fig_y": wanted_id, "request_id": uuid4().hex,
            }), expected)

        def respond(wallet, action, offer, expected):
            return self.ok(wallet.post(contract + "respond_swap_offer", {
                "action": action, "offer_id": offer["offer_id"],
            }), expected)

        make_offer(b_cards[0]["fig_id"], expected=409)
        self.assertEqual(respond(bob, "reject", make_offer(), 200)["estado"], "RECHAZADA")
        self.assertEqual(respond(alice, "cancel", make_offer(), 200)["estado"], "CANCELADA")
        offer, competing = make_offer(), make_offer()
        # Offers created before the market excluded the album copy can still settle.
        offer["fig_solicitada"] = b_cards[0]
        offer["figuritas_solicitadas"] = [b_cards[0]]
        previously_listed = b_cards[0]["fig_id"]
        old_offer = dict(offer, fig_ofrecida=legacy_sticker(offer["fig_ofrecida"]),
                         fig_solicitada=legacy_sticker(offer["fig_solicitada"]))
        del old_offer["figuritas_ofrecidas"], old_offer["figuritas_solicitadas"]
        db.client.set(f"swap_offer:{offer['offer_id']}", json.dumps(old_offer))
        inbox = self.ok(bob.post(contract + "list_swap_offers", {"action": "list_swap_offers"}), 200)
        self.assertIn(offer, inbox["ofertas"])
        respond(outsider, "accept", offer, 403)
        accepted = respond(bob, "accept", offer, 200)
        respond(bob, "accept", competing, 409)
        replay = respond(bob, "accept", offer, 200)
        self.assertEqual(replay["operation_id"], accepted["operation_id"])
        swap = wait_for_confirmation(accepted["operation_id"])
        stored = json.loads(db.client.get(f"swap_offer:{offer['offer_id']}"))
        self.assertEqual(stored["estado"], "CONFIRMADA")

        block = db.client.hgetall(f"block:{swap['block_index']}")
        transactions = json.loads(block["transactions"])
        self.assertEqual({tx["metadata"]["fig_id"] for tx in transactions}, {offered, previously_listed})
        self.assertEqual(len(transactions), 2)
        latest = db.get_latest_block()
        candidate = {key: block[key] for key in ("id", "previous_hash", "difficulty_prefix")}
        candidate.update(index=int(block["index"]), timestamp=int(block["timestamp"]), transactions=transactions)
        self.assertEqual(candidate_digest(candidate), block["digest"])
        self.assertFalse(Mining(db, "", "").confirm({
            "candidate_id": block["id"], "nonce": int(block["nonce"]), "hash": block["block_hash"],
        }))
        self.assertEqual(db.get_latest_block(), latest)

        for wallet, lost, remaining, received in (
            (alice, offered, a_cards[0], b_cards[0]), (bob, previously_listed, b_cards[1], a_cards[1]),
        ):
            inventory = get("/wallet/balance", address=wallet.address)["estado"]["figuritas_poseidas"]
            by_id = {card["fig_id"]: card for card in inventory}
            self.assertNotIn(lost, by_id)
            self.assertEqual(by_id[remaining["fig_id"]], remaining)
            self.assertEqual(by_id[received["fig_id"]], received)

        self.assertEqual(get("/wallet/tradable", address=bob.address)["figuritas"], [])

    def test_multi_sticker_swaps(self):
        db = DBBlockchain()
        contract = "/smart_contracts/"
        for give, take in ((3, 3), (1, 2), (2, 1)):
            with self.subTest(give=give, take=take):
                label = uuid4().hex[:10]
                alice, bob = Wallet(f"multi-a-{label}"), Wallet(f"multi-b-{label}")
                for wallet in (alice, bob):
                    self.ok(wallet.post("/wallet/register_alias", {"alias": wallet.alias}), 200)
                operation_id, a_cards, b_cards = seed_trade(db, alice.address, bob.address, label, copies=5)
                wait_for_confirmation(operation_id)

                a_ids = [card["fig_id"] for card in a_cards]
                b_ids = [card["fig_id"] for card in b_cards]
                give_ids, take_ids = a_ids[1:give + 1], b_ids[1:take + 1]

                def create(x, y, expected=201, request_id=None):
                    return self.ok(alice.post(contract + "create_swap_offer", {
                        "action": "create_swap_offer", "usuario_b": bob.alias,
                        "fig_x": x, "fig_y": y, "request_id": request_id or uuid4().hex,
                    }), expected)

                def respond(offer, action, expected=200):
                    return self.ok(bob.post(contract + "respond_swap_offer", {
                        "action": action, "offer_id": offer["offer_id"],
                    }), expected)

                create([], take_ids, 400)
                create(give_ids, take_ids + take_ids[:1], 400)
                create(give_ids, b_ids, 409)
                self.assertEqual(respond(create(give_ids, take_ids), "reject")["estado"], "RECHAZADA")

                request_id = uuid4().hex
                offer = create(give_ids, take_ids, request_id=request_id)
                self.assertEqual(offer["figuritas_ofrecidas"], a_cards[1:give + 1])
                self.assertEqual(offer["figuritas_solicitadas"], b_cards[1:take + 1])
                self.assertEqual(create(give_ids, take_ids, request_id=request_id), offer)
                competing = create([give_ids[0], a_ids[-1]], [b_ids[-1]])

                accepted = respond(offer, "accept")
                respond(competing, "accept", 409)
                self.assertEqual(respond(offer, "accept")["operation_id"], accepted["operation_id"])
                block_index = wait_for_confirmation(accepted["operation_id"])["block_index"]
                stored = json.loads(db.client.get(f"swap_offer:{offer['offer_id']}"))
                self.assertEqual((stored["estado"], stored["block_index"]), ("CONFIRMADA", block_index))
                pending = json.loads(db.client.get(f"swap_offer:{competing['offer_id']}"))
                self.assertNotIn("operation_id", pending)

                txs = json.loads(db.client.hget(f"block:{block_index}", "transactions"))
                confirmed = [(tx["usuario_a"], tx["usuario_b"], tx["metadata"]["fig_id"]) for tx in txs]
                expected = [(alice.address, bob.address, card_id) for card_id in give_ids]
                expected += [(bob.address, alice.address, card_id) for card_id in take_ids]
                self.assertCountEqual(confirmed, expected)

                for wallet, original, sent, received in ((alice, a_ids, give_ids, take_ids),
                                                         (bob, b_ids, take_ids, give_ids)):
                    inventory = get("/wallet/balance", address=wallet.address)["estado"]["figuritas_poseidas"]
                    self.assertEqual({card["fig_id"] for card in inventory}, set(original) - set(sent) | set(received))


    def test_live_market_accepts_at_most_one_proposal_and_can_withdraw(self):
        db = DBBlockchain()
        label = uuid4().hex[:10]
        seller, buyer, rival = [Wallet(f"live-{name}-{label}") for name in ("seller", "buyer", "rival")]
        contract = "/smart_contracts/"
        for wallet in (seller, buyer, rival):
            self.ok(wallet.post("/wallet/register_alias", {"alias": wallet.alias}), 200)
        operation, seller_cards, buyer_cards = seed_trade(db, seller.address, buyer.address, label)
        wait_for_confirmation(operation)
        operation, _, rival_cards = seed_trade(db, f"unused-{label}", rival.address, f"rival-{label}")
        wait_for_confirmation(operation)

        def publish(card, expected=201, request_id=None):
            return self.ok(seller.post("/live_market/publish", {
                "action": "publish_listing", "fig_id": card["fig_id"], "request_id": request_id or uuid4().hex,
            }), expected)

        def propose(wallet, card, listing, expected=201):
            return self.ok(wallet.post(contract + "create_swap_offer", {
                "action": "create_swap_offer", "listing_id": listing["listing_id"], "fig_x": [card["fig_id"]],
                "request_id": uuid4().hex,
            }), expected)

        def accept(offer):
            return seller.post(contract + "respond_swap_offer", {"action": "accept", "offer_id": offer["offer_id"]})

        def active_ids():
            return {item["listing_id"] for item in get("/live_market/listings")["publicaciones"]}

        def history(wallet):
            inbox = self.ok(wallet.post(contract + "list_swap_offers", {"action": "list_swap_offers"}), 200)
            return {offer["offer_id"]: offer for offer in inbox["ofertas"]}

        listed_card = seller_cards[1]
        request_id = uuid4().hex
        publish(seller_cards[0], expected=409)
        listing = publish(listed_card, request_id=request_id)
        self.assertEqual(publish(listed_card, request_id=request_id), listing)
        publish(listed_card, expected=409)
        self.assertIn(listing["listing_id"], active_ids())
        self.assertEqual(get("/wallet/tradable", address=seller.address)["figuritas"], [])
        propose(seller, listed_card, listing, expected=400)
        self.ok(buyer.post(contract + "create_swap_offer", {
            "action": "create_swap_offer", "usuario_b": seller.alias, "fig_x": buyer_cards[1]["fig_id"],
            "fig_y": listed_card["fig_id"], "request_id": uuid4().hex,
        }), 409)

        proposals = [propose(buyer, buyer_cards[1], listing), propose(rival, rival_cards[1], listing)]
        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(accept, proposals))
        self.assertEqual(sorted(response.status_code for response in responses), [200, 409])
        winner_index = next(index for index, response in enumerate(responses) if response.ok)
        winner, loser = proposals[winner_index], proposals[1 - winner_index]
        losing_wallet, losing_card = [(rival, rival_cards[1]), (buyer, buyer_cards[1])][winner_index]
        accepted = self.ok(responses[winner_index], 200)
        self.assertNotIn(listing["listing_id"], active_ids())
        propose(losing_wallet, losing_card, listing, expected=409)

        canceled = history(losing_wallet)[loser["offer_id"]]
        self.assertEqual(canceled["estado"], "CANCELADA")
        self.assertEqual(canceled["motivo_cancelacion"], "PUBLICACION_ADJUDICADA")
        self.assertNotIn("operation_id", canceled)
        self.assertEqual(self.ok(accept(winner), 200)["operation_id"], accepted["operation_id"])
        confirmed = wait_for_confirmation(accepted["operation_id"])
        self.assertEqual(history(seller)[winner["offer_id"]]["estado"], "CONFIRMADA")
        movements = json.loads(db.client.hget(f"block:{confirmed['block_index']}", "transactions"))
        self.assertCountEqual(
            [(movement["usuario_a"], movement["usuario_b"], movement["metadata"]["fig_id"]) for movement in movements],
            [(seller.address, winner["emisor_wallet"], listed_card["fig_id"]),
             (winner["emisor_wallet"], seller.address, winner["figuritas_ofrecidas"][0]["fig_id"])],
        )
        self.assertEqual(get("/wallet/tradable", address=losing_wallet.address)["figuritas"], [losing_card])

        operation, new_cards, _ = seed_trade(db, seller.address, f"unused-withdraw-{label}", f"withdraw-{label}")
        wait_for_confirmation(operation)
        withdrawn = publish(new_cards[1])
        pending = propose(losing_wallet, losing_card, withdrawn)
        withdrawal = {"action": "withdraw_listing", "listing_id": withdrawn["listing_id"]}
        self.ok(buyer.post("/live_market/withdraw", withdrawal), 403)
        self.assertEqual(self.ok(seller.post("/live_market/withdraw", withdrawal), 200)["estado"], "RETIRADA")
        self.assertNotIn(withdrawn["listing_id"], active_ids())
        self.assertIn(new_cards[1], get("/wallet/tradable", address=seller.address)["figuritas"])
        self.assertEqual(history(losing_wallet)[pending["offer_id"]]["motivo_cancelacion"], "PUBLICACION_RETIRADA")
        self.ok(accept(pending), 409)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--seed-trade"]:
        parser = argparse.ArgumentParser(prog="python - --seed-trade")
        parser.add_argument("aliases", metavar="ALIAS", nargs=2)
        parser.add_argument("--copies", type=int, default=2)
        args = parser.parse_args(sys.argv[2:])
        if args.copies < 2:
            parser.error("--copies debe ser mayor o igual a 2.")
        db = DBBlockchain()
        wallets = db.client.mget([f"alias:{alias.strip().casefold()}" for alias in args.aliases])
        if not all(wallets) or wallets[0] == wallets[1]:
            raise SystemExit("Registr\u00e1 dos billeteras distintas antes de preparar el intercambio.")
        operation_id, _, _ = seed_trade(db, *wallets, uuid4().hex[:10], copies=args.copies)
        confirmed = wait_for_confirmation(operation_id)
        print(f"Inventario de prueba confirmado en el bloque {confirmed['block_index']}.")
    else:
        unittest.main(verbosity=2)
