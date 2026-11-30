import hashlib
import cv2
import numpy as np
from reedsolo import RSCodec, ReedSolomonError

MID_COORDS = [(2, 1), (1, 2), (2, 2), (3, 1), (1, 3)]
FORMAT_V2_MAGIC = 0x02


class StegError(Exception):
    """Base exception for Stegstr codec errors."""


class HeaderCorruptedError(StegError):
    """Raised when the stream header fails validation or bounds checks."""


class FECDecodeError(StegError):
    """Raised when Reed-Solomon error correction cannot recover the payload."""


class StegEngine:
    """
    Block-DCT QIM steganography engine over the luminance (Y) channel.
    Note: The key seeds block-selection permutation only; it does not encrypt data.
    """

    def __init__(
        self,
        key: str,
        delta: float = None,
        preset: str = "standard",
        target_dim: int = 1080,
    ):
        if not isinstance(key, str) or not key.strip():
            raise ValueError("A non-empty block-selection 'key' is required.")
        self.key = key
        if delta is not None:
            self.delta = float(delta)
        elif preset == "robust":
            self.delta = 60.0
        elif preset == "standard":
            self.delta = 40.0
        else:
            raise ValueError(f"Unknown preset '{preset}'. Expected 'standard' or 'robust'.")

        self.target_dim = target_dim
        self.rsc = RSCodec(16)  # Corrects up to 8 byte errors per 255-byte codeword

        # Full 256-bit seed for v2 local generator
        digest = hashlib.sha256(key.encode("utf-8")).digest()
        self._v2_seed_words = np.frombuffer(digest, dtype=np.uint64)
        # Legacy 32-bit seed retained strictly for v1 backward-compatible decoding
        self._v1_seed = int(digest.hex()[:8], 16)

    def _v2_permutation(self, total_blocks: int) -> np.ndarray:
        rng = np.random.default_rng(self._v2_seed_words)
        return rng.permutation(total_blocks)

    def _v1_permutation(self, total_blocks: int) -> np.ndarray:
        rng = np.random.RandomState(self._v1_seed)
        return rng.permutation(total_blocks)

    def _prepare_payload_v2(self, data: bytes) -> np.ndarray:
        """
        v2 stream layout: RSCodec(16) wraps [1B version | 4B raw_len | payload]
        so the length header receives the same 8-byte FEC protection as the body.
        """
        header = bytes([FORMAT_V2_MAGIC]) + len(data).to_bytes(4, byteorder="big")
        fec_frame = self.rsc.encode(header + data)
        return np.unpackbits(np.frombuffer(fec_frame, dtype=np.uint8))

    def embed(self, cover_path: str, output_path: str, payload: bytes) -> None:
        img = cv2.imread(cover_path)
        if img is None:
            raise FileNotFoundError(f"Could not load cover image: {cover_path}")

        img = cv2.resize(img, (self.target_dim, self.target_dim), interpolation=cv2.INTER_AREA)

        ycrcb = cv2.cvtColor(img, cv2.COLOR_BGR2YCrCb)
        y, cr, cb = cv2.split(ycrcb)
        y = y.astype(np.float32)

        blocks = self.target_dim // 8
        total_blocks = blocks * blocks
        bits = self._prepare_payload_v2(payload)

        if len(bits) > total_blocks:
            raise ValueError(
                f"Payload too large: {len(bits)} bits required vs {total_blocks} available blocks"
            )

        shuffled_blocks = self._v2_permutation(total_blocks)[: len(bits)]

        for bit_idx, block_id in enumerate(shuffled_blocks):
            by = (int(block_id) // blocks) * 8
            bx = (int(block_id) % blocks) * 8

            dct_blk = cv2.dct(y[by : by + 8, bx : bx + 8])
            bit = bits[bit_idx]

            for u, v in MID_COORDS:
                val = dct_blk[u, v]
                if bit == 1:
                    dct_blk[u, v] = (
                        np.round((val - self.delta / 4) / self.delta) * self.delta + self.delta / 4
                    )
                else:
                    dct_blk[u, v] = (
                        np.round((val + self.delta / 4) / self.delta) * self.delta - self.delta / 4
                    )

            y[by : by + 8, bx : bx + 8] = cv2.idct(dct_blk)

        # Round to nearest integer before uint8 cast to avoid systematic -0.5 darkening bias
        y = np.rint(np.clip(y, 0, 255)).astype(np.uint8)
        stego_bgr = cv2.cvtColor(cv2.merge([y, cr, cb]), cv2.COLOR_YCrCb2BGR)
        cv2.imwrite(output_path, stego_bgr, [cv2.IMWRITE_JPEG_QUALITY, 95])

    def _read_bits(self, y: np.ndarray, block_order: np.ndarray, count: int) -> np.ndarray:
        blocks = self.target_dim // 8
        extracted = np.empty(count, dtype=np.uint8)
        half_delta = self.delta / 2.0

        for idx in range(count):
            block_id = int(block_order[idx])
            by = (block_id // blocks) * 8
            bx = (block_id % blocks) * 8
            dct_blk = cv2.dct(y[by : by + 8, bx : bx + 8])

            votes = sum(1 for u, v in MID_COORDS if (dct_blk[u, v] % self.delta) < half_delta)
            extracted[idx] = 1 if votes >= 3 else 0

        return extracted

    def _extract_v2(self, y: np.ndarray) -> bytes:
        blocks = self.target_dim // 8
        total_blocks = blocks * blocks
        max_bytes = total_blocks // 8
        order = self._v2_permutation(total_blocks)

        # Decode first 255 bytes (one full RS codeword) to recover protected header
        first_chunk_bytes = min(255, max_bytes)
        first_bits = self._read_bits(y, order, first_chunk_bytes * 8)
        first_raw = np.packbits(first_bits).tobytes()

        try:
            decoded_first = self.rsc.decode(first_raw)
            first_plain = bytes(decoded_first[0] if isinstance(decoded_first, tuple) else decoded_first)
        except ReedSolomonError:
            # Payload may be shorter than 255 bytes; scan valid FEC lengths from 17..254 bytes
            first_plain = None
            for cand_len in range(17, first_chunk_bytes):
                try:
                    dec = self.rsc.decode(first_raw[:cand_len])
                    plain = bytes(dec[0] if isinstance(dec, tuple) else dec)
                    if len(plain) >= 5 and plain[0] == FORMAT_V2_MAGIC:
                        raw_len = int.from_bytes(plain[1:5], byteorder="big")
                        if raw_len == len(plain) - 5:
                            return plain[5:]
                except ReedSolomonError:
                    continue
            raise HeaderCorruptedError("Unable to recover v2 protected header.")

        if len(first_plain) < 5 or first_plain[0] != FORMAT_V2_MAGIC:
            raise HeaderCorruptedError("Invalid v2 format magic byte.")

        payload_len = int.from_bytes(first_plain[1:5], byteorder="big")
        total_plain_len = 5 + payload_len
        num_codewords = (total_plain_len + 238) // 239
        total_fec_len = total_plain_len + 16 * num_codewords

        if payload_len <= 0 or total_fec_len > max_bytes:
            raise HeaderCorruptedError(f"Invalid v2 payload length: {payload_len}")

        if total_fec_len <= first_chunk_bytes:
            full_raw = first_raw[:total_fec_len]
        else:
            all_bits = self._read_bits(y, order, total_fec_len * 8)
            full_raw = np.packbits(all_bits).tobytes()

        try:
            decoded = self.rsc.decode(full_raw)
            plain = bytes(decoded[0] if isinstance(decoded, tuple) else decoded)
        except ReedSolomonError as exc:
            raise FECDecodeError(f"Reed-Solomon decoding failed: {exc}") from exc

        return plain[5 : 5 + payload_len]

    def _extract_v1_legacy(self, y: np.ndarray) -> bytes:
        """Backward-compatible decoder for v1 (judged commit) stego images."""
        blocks = self.target_dim // 8
        total_blocks = blocks * blocks
        order = self._v1_permutation(total_blocks)

        all_bits = self._read_bits(y, order, total_blocks)
        raw = np.packbits(all_bits).tobytes()
        fec_len = int.from_bytes(raw[:4], byteorder="big")

        if fec_len <= 16 or fec_len > len(raw) - 4:
            raise HeaderCorruptedError("Corrupted v1 length header or wrong key.")

        fec_payload = raw[4 : 4 + fec_len]
        try:
            decoded = self.rsc.decode(fec_payload)
            decoded_bytes = decoded[0] if isinstance(decoded, tuple) else decoded
            return bytes(decoded_bytes)
        except ReedSolomonError as exc:
            raise FECDecodeError(f"v1 Reed-Solomon decoding failed: {exc}") from exc

    def extract(self, stego_path: str) -> bytes:
        img = cv2.imread(stego_path)
        if img is None:
            raise FileNotFoundError(f"Could not load stego image: {stego_path}")

        if img.shape[0] != self.target_dim or img.shape[1] != self.target_dim:
            img = cv2.resize(img, (self.target_dim, self.target_dim), interpolation=cv2.INTER_CUBIC)

        ycrcb = cv2.cvtColor(img, cv2.COLOR_BGR2YCrCb)
        y, _, _ = cv2.split(ycrcb)
        y = y.astype(np.float32)

        try:
            return self._extract_v2(y)
        except StegError:
            return self._extract_v1_legacy(y)


def _psnr(img_a: np.ndarray, img_b: np.ndarray) -> float:
    mse = float(np.mean((img_a.astype(np.float64) - img_b.astype(np.float64)) ** 2))
    if mse == 0.0:
        return 100.0
    return float(20.0 * np.log10(255.0 / np.sqrt(mse)))


def calculate_invisibility_metrics(
    original_path: str, stego_path: str, target_dim: int = 1080
) -> dict:
    """
    Compares the stego image against the 1080x1080 area-resized cover,
    and reports the JPEG Q95 re-save control PSNR for reference.
    """
    cover = cv2.imread(original_path)
    stego = cv2.imread(stego_path)

    if cover is None or stego is None:
        raise FileNotFoundError("Could not load one or both images for metric comparison.")

    cover_1080 = cv2.resize(cover, (target_dim, target_dim), interpolation=cv2.INTER_AREA)
    if stego.shape[0] != target_dim or stego.shape[1] != target_dim:
        stego_1080 = cv2.resize(stego, (target_dim, target_dim), interpolation=cv2.INTER_CUBIC)
    else:
        stego_1080 = stego

    ok, buf = cv2.imencode(".jpg", cover_1080, [cv2.IMWRITE_JPEG_QUALITY, 95])
    if not ok:
        raise RuntimeError("Failed to encode JPEG Q95 control image.")
    q95_control = cv2.imdecode(buf, cv2.IMREAD_COLOR)

    stego_psnr = _psnr(cover_1080, stego_1080)
    control_psnr = _psnr(cover_1080, q95_control)

    return {
        "psnr_db": round(stego_psnr, 2),
        "q95_control_psnr_db": round(control_psnr, 2),
        "embedding_psnr_drop_db": round(control_psnr - stego_psnr, 2),
    }