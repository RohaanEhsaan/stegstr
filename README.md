# Stegstr — Block-DCT QIM Steganography & Nostr Carrier Tools

A Python implementation of luminance-channel Discrete Cosine Transform Quantization Index Modulation (QIM-DCT) image steganography, Direct-Sequence Spread Spectrum (DSSS) 16-bit PCM audio steganography, and NIP-01 Nostr carrier indexing.

Developed for the Stegstr Contest (Entry #101, finalist record pinned at git tag `judged` / commit `1f4ed55`).

## Key Capabilities
- **Luminance QIM-DCT Image Codec (`engine.py`):** Resizes covers to `1080×1080` (`INTER_AREA`), modulates five mid-frequency AC DCT coefficients `(2,1), (1,2), (2,2), (3,1), (1,3)` in the `Y` channel (a±∆/4` lattice), and uses 3-of-5 majority voting with `RSCodec(16)` forward error correction. Stream format `v2` wraps both the length header and payload inside Reed-Solomon protection while keeping a `v1` fallback reader.
- **Key Semantics:** The user-supplied key seeds a local `np.random.default_rng` permutation (full SHA-256 digest) to select block order. **It does not encrypt the payload.** For confidentiality, encrypt payloads first (e.g., via `SharedSecretCipher` in `nostr_engine.py`).
- **DSSS Audio Codec (`audio_engine.py`):** Spread-spectrum embedding for 16-bit signed PCM WAV files with Reed-Solomon protected headers.
- **NIP-01 Nostr Relay Client (`nostr_sync.py`):** Pure-Python `secp256k1` / BIP-340 Schnorr signing and verification, per-relay `["OK", event_id, true/false]` confirmation handling, and single-letter `#t: ["stegstr"]` tag discovery.
- **CLI, Streamlit UI & MCP Server (`cli.py`, `app.py`, `mcp_server.py`, `mcp_agent.py`):** Command-line interface, interactive Streamlit dashboard, and JSON-RPC 2.0 stdio MCP server.

## Benchmark Context (60-Cover DIV2K Evaluation)
- **Contest Gauntlet (Tag `judged`, 1 cover, 43-byte payload, 5 profiles):** Achieved 100% recovery in the contest gauntlet and `50.1 dB` PSNR on that test cover (`stegstr.com/contest.html`).
- **60-Cover DIV2K Benchmark (`₆=40`, 43-byte payload):**
  - **Mean PSNR vs. 1080×1080 Cover:** `39.23 dB` (`SSIM 0.9902`), compared against `39.42 dB` (`SSIM 0.9919`) for a JPEG Q95 re-save with no embedded message.
  - **Emulated Channel Recovery:** `92.9%` mean recovery across four single-scale JPEG profiles (`Q80`, `Q70`, `Q65`, and `1080px Q75`), rising to `97.1%` when header corruptions are eliminated.
  - **Known Limitations:** Survival drops under non-integer spatial resizing (`28/60` at 90% resize + Q80; `2/60` at 75% resize + Q80 at `∆=40`), on covers with >2% saturated pixels, and against informed frequency-domain steganalysis for payloads `≥ 256` bytes.

## Quick Start
1. **Install dependencies:**
   ```bash
   pip install -r requirements.txt
   ```
2. **Run automated unit and survival tests:**
   ```bash
   python -m unittest discover -s tests
   python test_survival.py
   ```
3. **Encode and decode via CLI (requires `--key`):**
   ```bash
   python cli.py --mode encode --cover input.jpg --output stego.jpg --message "Hello Nostr" --key "your-secret-key"
   python cli.py --mode decode --cover stego.jpg --key "your-secret-key"
   ```
4. **Launch the Streamlit UI:**
   ```bash
   streamlit run app.py
   ```

## License
Distributed under the MIT License. See `LICENSE` for details.
