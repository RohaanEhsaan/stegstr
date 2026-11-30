import asyncio
import json
import time
import hashlib
import os
import websockets

# =====================================================================
# Pure Python secp256k1 & BIP-340 Schnorr Signatures (NIP-01 Compliant)
# =====================================================================

P = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEFFFFFC2F
N = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEBAAEDCE6AF48A03BBFD25E8CD0364141
G_X = 0x79BE667EF9DCBBAC55A06295CE870B07029BFCDB2DCE28D959F2815B16F81798
G_Y = 0x483ADA7726A3C4655DA4FBFC0E1108A8FD17B448A68554199C47D08FFB10D4B8


def _tagged_hash(tag: str, msg: bytes) -> bytes:
    tag_hash = hashlib.sha256(tag.encode("utf-8")).digest()
    return hashlib.sha256(tag_hash + tag_hash + msg).digest()


def _point_add(p1, p2):
    if p1 is None:
        return p2
    if p2 is None:
        return p1
    x1, y1 = p1
    x2, y2 = p2
    if x1 == x2 and y1 != y2:
        return None
    if x1 == x2:
        m = (3 * x1 * x1) * pow(2 * y1, P - 2, P) % P
    else:
        m = (y2 - y1) * pow(x2 - x1, P - 2, P) % P
    x3 = (m * m - x1 - x2) % P
    y3 = (m * (x1 - x3) - y1) % P
    return (x3, y3)


def _point_mul(p, n):
    r = None
    curr = p
    while n > 0:
        if n & 1:
            r = _point_add(r, curr)
        curr = _point_add(curr, curr)
        n >>= 1
    return r


def _lift_x(x: int):
    if x >= P:
        return None
    y_sq = (pow(x, 3, P) + 7) % P
    y = pow(y_sq, (P + 1) // 4, P)
    if pow(y, 2, P) != y_sq:
        return None
    return (x, y if y % 2 == 0 else P - y)


def _pubkey_from_privkey(d: int):
    p = _point_mul((G_X, G_Y), d)
    return p[0], (p[1] % 2 == 0)


def schnorr_sign(msg: bytes, privkey_bytes: bytes, aux_rand: bytes = None) -> bytes:
    """Computes a BIP-340 64-byte Schnorr signature over a 32-byte message."""
    if len(msg) != 32:
        raise ValueError("BIP-340 message must be 32 bytes")
    d0 = int.from_bytes(privkey_bytes, byteorder="big")
    if not (1 <= d0 <= N - 1):
        raise ValueError("Private key out of valid range")

    px, py_is_even = _pubkey_from_privkey(d0)
    d = d0 if py_is_even else N - d0

    if aux_rand is None:
        aux_rand = os.urandom(32)

    t = d.to_bytes(32, "big")
    t_xor_aux = bytes(a ^ b for a, b in zip(t, _tagged_hash("BIP0340/aux", aux_rand)))
    k0 = int.from_bytes(
        _tagged_hash("BIP0340/nonce", t_xor_aux + px.to_bytes(32, "big") + msg), "big"
    ) % N
    if k0 == 0:
        raise ValueError("Nonce generation produced zero")

    rx, ry_is_even = _pubkey_from_privkey(k0)
    k = k0 if ry_is_even else N - k0

    e = int.from_bytes(
        _tagged_hash("BIP0340/challenge", rx.to_bytes(32, "big") + px.to_bytes(32, "big") + msg),
        "big",
    ) % N
    return rx.to_bytes(32, "big") + ((k + e * d) % N).to_bytes(32, "big")


def schnorr_verify(msg: bytes, pubkey_bytes: bytes, sig_bytes: bytes) -> bool:
    """Verifies a BIP-340 64-byte Schnorr signature against a 32-byte x-only pubkey."""
    if len(msg) != 32 or len(pubkey_bytes) != 32 or len(sig_bytes) != 64:
        return False
    px = int.from_bytes(pubkey_bytes, "big")
    P_pt = _lift_x(px)
    if P_pt is None:
        return False

    r = int.from_bytes(sig_bytes[:32], "big")
    s = int.from_bytes(sig_bytes[32:], "big")
    if r >= P or s >= N:
        return False

    e = int.from_bytes(
        _tagged_hash("BIP0340/challenge", sig_bytes[:32] + pubkey_bytes + msg), "big"
    ) % N

    sG = _point_mul((G_X, G_Y), s)
    minus_eP = _point_mul(P_pt, N - e)
    R_pt = _point_add(sG, minus_eP)
    if R_pt is None or R_pt[1] % 2 != 0 or R_pt[0] != r:
        return False
    return True


def verify_event(event: dict) -> bool:
    """Validates NIP-01 event ID hash and BIP-340 Schnorr signature."""
    required = ("id", "pubkey", "created_at", "kind", "tags", "content", "sig")
    if not isinstance(event, dict) or not all(k in event for k in required):
        return False
    try:
        serialized = json.dumps(
            [0, event["pubkey"], event["created_at"], event["kind"], event["tags"], event["content"]],
            separators=(",", ":"),
            ensure_ascii=False,
        )
        expected_id = hashlib.sha256(serialized.encode("utf-8")).digest()
        if expected_id.hex() != event["id"]:
            return False
        return schnorr_verify(
            expected_id,
            bytes.fromhex(event["pubkey"]),
            bytes.fromhex(event["sig"]),
        )
    except Exception:
        return False


class NostrRelayClient:
    """
    NIP-01 compliant Nostr Relay Client.
    Produces valid BIP-340 signatures, verifies relay OK frames, and validates incoming events.
    """

    DEFAULT_RELAYS = [
        "wss://relay.damus.io",
        "wss://nos.lol",
        "wss://relay.nostr.band",
    ]

    def __init__(self, private_key_hex: str = None, relays: list = None):
        self.relays = relays or list(self.DEFAULT_RELAYS)
        if private_key_hex:
            self.privkey_bytes = bytes.fromhex(private_key_hex)
        else:
            self.privkey_bytes = os.urandom(32)

        d0 = int.from_bytes(self.privkey_bytes, byteorder="big") % N
        if d0 == 0:
            d0 = 1
            self.privkey_bytes = d0.to_bytes(32, "big")

        px, _ = _pubkey_from_privkey(d0)
        self.pubkey_hex = px.to_bytes(32, byteorder="big").hex()

    def _create_and_sign_event(self, kind: int, content: str, tags: list) -> dict:
        created_at = int(time.time())
        serialized = json.dumps(
            [0, self.pubkey_hex, created_at, kind, tags, content],
            separators=(",", ":"),
            ensure_ascii=False,
        )
        event_id = hashlib.sha256(serialized.encode("utf-8")).digest()
        sig_bytes = schnorr_sign(event_id, self.privkey_bytes)

        return {
            "id": event_id.hex(),
            "pubkey": self.pubkey_hex,
            "created_at": created_at,
            "kind": kind,
            "tags": tags,
            "content": content,
            "sig": sig_bytes.hex(),
        }

    async def publish_event(self, event: dict, timeout: float = 5.0) -> dict:
        """Broadcasts a signed NIP-01 event and inspects per-relay OK/NOTICE/AUTH frames."""
        if not verify_event(event):
            raise ValueError("Refusing to publish event with invalid ID or signature")

        relay_results = {}
        accepted_relays = []

        for relay in self.relays:
            notices = []
            try:
                async with websockets.connect(relay, open_timeout=timeout, close_timeout=timeout) as ws:
                    await ws.send(json.dumps(["EVENT", event]))
                    deadline = time.monotonic() + timeout
                    while True:
                        remaining = deadline - time.monotonic()
                        if remaining <= 0:
                            relay_results[relay] = {
                                "ok": False,
                                "reason": "Timed out waiting for OK frame",
                                "notices": notices,
                            }
                            break

                        raw = await asyncio.wait_for(ws.recv(), timeout=remaining)
                        msg = json.loads(raw)
                        if not isinstance(msg, list) or len(msg) < 2:
                            continue

                        frame_type = msg[0]
                        if frame_type == "OK" and len(msg) >= 3 and msg[1] == event["id"]:
                            accepted = bool(msg[2])
                            reason = str(msg[3]) if len(msg) >= 4 else ""
                            relay_results[relay] = {
                                "ok": accepted,
                                "reason": reason,
                                "notices": notices,
                            }
                            if accepted:
                                accepted_relays.append(relay)
                            break
                        elif frame_type == "NOTICE":
                            notices.append(str(msg[1]))
                        elif frame_type == "AUTH":
                            relay_results[relay] = {
                                "ok": False,
                                "reason": f"Relay requested NIP-42 AUTH: {msg[1]}",
                                "notices": notices,
                            }
                            break
                        elif frame_type == "CLOSED":
                            relay_results[relay] = {
                                "ok": False,
                                "reason": f"Relay closed connection: {msg[1]}",
                                "notices": notices,
                            }
                            break
            except Exception as exc:
                relay_results[relay] = {
                    "ok": False,
                    "reason": f"{type(exc).__name__}: {exc}",
                    "notices": notices,
                }

        if not accepted_relays:
            return {
                "status": "error",
                "event_id": event["id"],
                "message": "Event rejected or all relays unreachable (0 stored)",
                "accepted_relays": 0,
                "relay_results": relay_results,
            }

        return {
            "status": "success",
            "event_id": event["id"],
            "accepted_relays": len(accepted_relays),
            "relays": accepted_relays,
            "relay_results": relay_results,
        }

    async def publish_carrier_metadata(
        self, carrier_url: str, file_hash: str, mime: str = "image/jpeg"
    ) -> dict:
        """Publishes a NIP-94 (kind 1063) event using single-letter '#t' tags."""
        tags = [
            ["url", carrier_url],
            ["m", mime],
            ["x", file_hash],
            ["t", "stegstr"],
            ["t", "qim-dct-v1"],
        ]
        event = self._create_and_sign_event(
            kind=1063, content="Stegstr carrier payload", tags=tags
        )
        return await self.publish_event(event)

    async def discover_carriers(self, limit: int = 20, timeout: float = 5.0) -> dict:
        """Queries '#t': ['stegstr'] and cryptographically verifies every returned event."""
        subscription_id = f"sub_{os.urandom(4).hex()}"
        query_filter = {
            "kinds": [1063],
            "#t": ["stegstr"],
            "limit": limit,
        }

        seen_ids = set()
        verified_events = []
        relay_errors = {}

        for relay in self.relays:
            try:
                async with websockets.connect(relay, open_timeout=timeout, close_timeout=timeout) as ws:
                    await ws.send(json.dumps(["REQ", subscription_id, query_filter]))
                    deadline = time.monotonic() + timeout
                    while True:
                        remaining = deadline - time.monotonic()
                        if remaining <= 0:
                            relay_errors[relay] = "Timed out before EOSE"
                            break

                        raw = await asyncio.wait_for(ws.recv(), timeout=remaining)
                        msg = json.loads(raw)
                        if not isinstance(msg, list) or len(msg) < 2:
                            continue

                        frame_type = msg[0]
                        if frame_type == "EVENT" and len(msg) >= 3 and msg[1] == subscription_id:
                            ev = msg[2]
                            if verify_event(ev) and ev["id"] not in seen_ids:
                                seen_ids.add(ev["id"])
                                verified_events.append(ev)
                        elif frame_type == "EOSE" and msg[1] == subscription_id:
                            await ws.send(json.dumps(["CLOSE", subscription_id]))
                            break
                        elif frame_type == "NOTICE":
                            relay_errors[relay] = f"NOTICE: {msg[1]}"
                        elif frame_type == "CLOSED" and msg[1] == subscription_id:
                            relay_errors[relay] = f"CLOSED: {msg[2] if len(msg) >= 3 else ''}"
                            break
            except Exception as exc:
                relay_errors[relay] = f"{type(exc).__name__}: {exc}"

        return {
            "events": verified_events,
            "errors": relay_errors,
        }