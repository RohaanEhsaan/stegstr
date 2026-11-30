import json
import sys
from engine import StegEngine
from nostr_engine import SharedSecretCipher

TOOLS_MANIFEST = {
    "tools": [
        {
            "name": "stegstr_encode",
            "description": (
                "Encrypts a message with ChaCha20-Poly1305 (SHA-256 derived key) "
                "and embeds the ciphertext inside a cover image using QIM-DCT."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "cover_path": {"type": "string", "description": "Local path to cover image"},
                    "output_path": {"type": "string", "description": "Output path for stego JPEG"},
                    "message": {"type": "string", "description": "Plaintext message to seal and hide"},
                    "passphrase": {
                        "type": "string",
                        "description": "Secret passphrase used for symmetric encryption and block selection (required)",
                    },
                },
                "required": ["cover_path", "output_path", "message", "passphrase"],
            },
        },
        {
            "name": "stegstr_decode",
            "description": "Extracts ciphertext from a stego image and decrypts it with ChaCha20-Poly1305.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "image_path": {"type": "string", "description": "Path to stego image"},
                    "passphrase": {
                        "type": "string",
                        "description": "Secret passphrase used during encoding (required)",
                    },
                },
                "required": ["image_path", "passphrase"],
            },
        },
    ]
}


def _derive_cipher_key(passphrase: str) -> bytes:
    if not isinstance(passphrase, str) or not passphrase.strip():
        raise ValueError("A non-empty 'passphrase' is required.")
    return SharedSecretCipher.derive_key(passphrase, "stegstr-agent-v1")


def handle_agent_call(tool_name: str, args: dict) -> dict:
    try:
        passphrase = args.get("passphrase")
        cipher_key = _derive_cipher_key(passphrase)
        engine = StegEngine(key=passphrase)

        if tool_name == "stegstr_encode":
            sealed_bytes = SharedSecretCipher.seal(args["message"], cipher_key)
            engine.embed(args["cover_path"], args["output_path"], sealed_bytes)
            return {"status": "success", "output_file": args["output_path"]}

        elif tool_name == "stegstr_decode":
            raw_bytes = engine.extract(args["image_path"])
            plaintext = SharedSecretCipher.unseal(raw_bytes, cipher_key)
            return {"status": "success", "message": plaintext}

        return {"status": "error", "message": f"Unknown tool: {tool_name}"}
    except Exception as exc:
        return {"status": "error", "message": f"{type(exc).__name__}: {exc}"}


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--manifest":
        print(json.dumps(TOOLS_MANIFEST, indent=2))
    else:
        for line in sys.stdin:
            if not line.strip():
                continue
            try:
                req = json.loads(line)
                result = handle_agent_call(req.get("tool"), req.get("arguments") or {})
            except Exception as exc:
                result = {"status": "error", "message": f"{type(exc).__name__}: {exc}"}
            print(json.dumps(result))
            sys.stdout.flush()