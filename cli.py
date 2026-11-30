import argparse
import asyncio
import json
import sys
from engine import StegEngine, StegError, calculate_invisibility_metrics
from nostr_sync import NostrRelayClient


def main() -> None:
    parser = argparse.ArgumentParser(description="Stegstr CLI & AI Agent Interface")
    parser.add_argument("--mode", choices=["encode", "decode", "sync", "agent-schema"], required=True)
    parser.add_argument("--cover", help="Path to input cover or stego image")
    parser.add_argument("--output", help="Path to save output stego image")
    parser.add_argument("--message", help="Secret message to hide")
    parser.add_argument("--key", help="Block-selection key (required for encode/decode)")
    parser.add_argument(
        "--preset",
        choices=["standard", "robust"],
        default="standard",
        help="Quantization step preset: standard (delta=40) or robust (delta=60)",
    )
    parser.add_argument("--delta", type=float, default=None, help="Override quantization step delta")
    parser.add_argument("--json", action="store_true", help="Output machine-readable JSON")

    args = parser.parse_args()

    if args.mode in ("encode", "decode"):
        if not args.key or not args.key.strip():
            sys.exit("Error: --key is required and cannot be empty.")
        engine = StegEngine(key=args.key, delta=args.delta, preset=args.preset)

    if args.mode == "encode":
        if not args.cover or not args.output or not args.message:
            sys.exit("Error: --cover, --output, and --message are required for encoding.")

        try:
            engine.embed(args.cover, args.output, args.message.encode("utf-8"))
            metrics = calculate_invisibility_metrics(args.cover, args.output)
        except Exception as exc:
            err = {"status": "error", "error_type": type(exc).__name__, "message": str(exc)}
            print(json.dumps(err) if args.json else f"Encoding Failed: {exc}", file=sys.stderr)
            sys.exit(1)

        res = {
            "status": "success",
            "action": "encoded",
            "file": args.output,
            "delta": engine.delta,
            "metrics": metrics,
        }
        if args.json:
            print(json.dumps(res))
        else:
            print(f"Successfully encoded to {args.output} (delta={engine.delta})")
            print(
                f"PSNR vs 1080x1080 cover: {metrics['psnr_db']} dB "
                f"(Q95 control: {metrics['q95_control_psnr_db']} dB)"
            )

    elif args.mode == "decode":
        if not args.cover:
            sys.exit("Error: --cover is required for decoding.")
        try:
            raw_bytes = engine.extract(args.cover)
            msg = raw_bytes.decode("utf-8")
            res = {"status": "success", "recovered_message": msg}
            print(json.dumps(res) if args.json else f"Recovered Message: {msg}")
        except (StegError, UnicodeDecodeError, Exception) as exc:
            res = {"status": "error", "error_type": type(exc).__name__, "message": str(exc)}
            print(json.dumps(res) if args.json else f"Decoding Failed ({type(exc).__name__}): {exc}", file=sys.stderr)
            sys.exit(1)

    elif args.mode == "sync":
        client = NostrRelayClient()
        result = asyncio.run(client.discover_carriers())
        res = {
            "status": "success",
            "events_found": len(result["events"]),
            "events": result["events"],
            "relay_errors": result["errors"],
        }
        print(json.dumps(res, indent=2))

    elif args.mode == "agent-schema":
        schema = {
            "name": "stegstr",
            "description": "QIM-DCT image steganography and NIP-01 Nostr carrier discovery",
            "actions": ["encode", "decode", "sync"],
        }
        print(json.dumps(schema, indent=2))


if __name__ == "__main__":
    main()