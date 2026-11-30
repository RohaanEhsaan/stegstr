import sys
import json
from engine import StegEngine, calculate_invisibility_metrics

SERVER_INFO = {
    "name": "stegstr-mcp",
    "version": "1.1.0",
}

TOOLS = [
    {
        "name": "stegstr_hide",
        "description": (
            "Embeds a text payload into a cover image using QIM-DCT steganography. "
            "Note: The key seeds block selection only and does not encrypt the payload."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "cover_image": {"type": "string", "description": "Path to input cover image"},
                "output_image": {"type": "string", "description": "Path to save output JPEG"},
                "secret": {"type": "string", "description": "Text payload to embed"},
                "key": {"type": "string", "description": "Block-selection key (required)"},
            },
            "required": ["cover_image", "output_image", "secret", "key"],
        },
    },
    {
        "name": "stegstr_reveal",
        "description": "Extracts an embedded payload from a stego image using the block-selection key.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "image_path": {"type": "string", "description": "Path to stego image"},
                "key": {"type": "string", "description": "Block-selection key (required)"},
            },
            "required": ["image_path", "key"],
        },
    },
]


def _send(payload: dict) -> None:
    sys.stdout.write(json.dumps(payload) + "\n")
    sys.stdout.flush()


def _reply_result(req_id, result: dict) -> None:
    _send({"jsonrpc": "2.0", "id": req_id, "result": result})


def _reply_error(req_id, code: int, message: str) -> None:
    _send({"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}})


def _require_key(args: dict) -> str:
    key = args.get("key")
    if not isinstance(key, str) or not key.strip():
        raise ValueError("A non-empty 'key' parameter is required.")
    return key


def run_server() -> None:
    for line in sys.stdin:
        if not line.strip():
            continue

        try:
            req = json.loads(line)
        except json.JSONDecodeError as exc:
            _reply_error(None, -32700, f"Parse error: {exc}")
            continue

        if not isinstance(req, dict):
            _reply_error(None, -32600, "Invalid Request: expected JSON object")
            continue

        # JSON-RPC 2.0 notifications omit 'id' and must not receive a response
        if "id" not in req or req["id"] is None:
            continue

        req_id = req["id"]
        method = req.get("method")

        try:
            if method == "initialize":
                _reply_result(
                    req_id,
                    {
                        "protocolVersion": "2024-11-05",
                        "serverInfo": SERVER_INFO,
                        "capabilities": {"tools": {}},
                    },
                )
            elif method == "ping":
                _reply_result(req_id, {})
            elif method == "tools/list":
                _reply_result(req_id, {"tools": TOOLS})
            elif method == "tools/call":
                params = req.get("params") or {}
                name = params.get("name")
                args = params.get("arguments") or {}

                try:
                    key = _require_key(args)
                    engine = StegEngine(key=key)

                    if name == "stegstr_hide":
                        engine.embed(
                            args["cover_image"],
                            args["output_image"],
                            args["secret"].encode("utf-8"),
                        )
                        metrics = calculate_invisibility_metrics(
                            args["cover_image"], args["output_image"]
                        )
                        _reply_result(
                            req_id,
                            {
                                "content": [
                                    {
                                        "type": "text",
                                        "text": f"Embedded successfully (PSNR vs resized cover: {metrics['psnr_db']} dB)",
                                    }
                                ]
                            },
                        )
                    elif name == "stegstr_reveal":
                        msg = engine.extract(args["image_path"]).decode("utf-8", errors="replace")
                        _reply_result(
                            req_id,
                            {"content": [{"type": "text", "text": msg}]},
                        )
                    else:
                        _reply_error(req_id, -32601, f"Unknown tool: {name}")
                except Exception as tool_exc:
                    _reply_result(
                        req_id,
                        {
                            "isError": True,
                            "content": [
                                {"type": "text", "text": f"{type(tool_exc).__name__}: {tool_exc}"}
                            ],
                        },
                    )
            else:
                _reply_error(req_id, -32601, f"Method not found: {method}")
        except Exception as exc:
            _reply_error(req_id, -32603, f"Internal error: {exc}")


if __name__ == "__main__":
    run_server()