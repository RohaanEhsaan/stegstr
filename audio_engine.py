import hashlib
import numpy as np
import scipy.io.wavfile as wav
from reedsolo import RSCodec, ReedSolomonError

AUDIO_V2_MAGIC = 0x02


class AudioStegEngine:
    """
    DSSS (Direct-Sequence Spread Spectrum) Audio Steganography Engine for 16-bit PCM WAV files.
    Note: The key seeds the PN spreading sequence only; it does not encrypt data.
    """

    def __init__(self, key: str, chip_length: int = 512, gain: float = 0.05):
        if not isinstance(key, str) or not key.strip():
            raise ValueError("A non-empty block-selection 'key' is required.")
        self.key = key
        self.chip_length = chip_length
        self.gain = gain
        self.rsc = RSCodec(8)  # 8 parity bytes per codeword (corrects up to 4 byte errors)
        self.seed = int(hashlib.sha256(key.encode("utf-8")).hexdigest()[:8], 16)

    def _get_pn_sequence(self, length: int) -> np.ndarray:
        """Generates a Manchester-balanced bipolar sequence (+1/-1 pairs) to reject low-frequency tones."""
        rng = np.random.RandomState(self.seed)
        pairs = length // 2
        signs = rng.choice([-1.0, 1.0], size=pairs).astype(np.float32)
        seq = np.empty(length, dtype=np.float32)
        seq[0 : 2 * pairs : 2] = signs
        seq[1 : 2 * pairs : 2] = -signs
        if length % 2 == 1:
            seq[-1] = 0.0
        return seq

    @staticmethod
    def _validate_pcm16(signal: np.ndarray) -> None:
        if signal.dtype != np.int16:
            raise ValueError(
                f"Unsupported WAV sample dtype '{signal.dtype}'. Expected 16-bit signed PCM (int16)."
            )

    def _prepare_stream_v2(self, payload: bytes) -> np.ndarray:
        header = bytes([AUDIO_V2_MAGIC]) + len(payload).to_bytes(4, byteorder="big")
        fec_frame = self.rsc.encode(header + payload)
        return np.unpackbits(np.frombuffer(fec_frame, dtype=np.uint8))

    def embed(self, cover_wav: str, output_wav: str, payload: bytes) -> None:
        sr, signal = wav.read(cover_wav)
        self._validate_pcm16(signal)

        is_stereo = signal.ndim > 1
        if is_stereo:
            orig_channels = signal.copy()
            carrier = signal[:, 0].astype(np.float32)
        else:
            carrier = signal.astype(np.float32)

        bits = self._prepare_stream_v2(payload)
        total_samples_needed = len(bits) * self.chip_length
        if total_samples_needed > len(carrier):
            raise ValueError(
                f"Audio file too short: need {total_samples_needed / sr:.2f}s, got {len(carrier) / sr:.2f}s."
            )

        pn = self._get_pn_sequence(self.chip_length)
        peak = float(np.max(np.abs(carrier)))
        max_amp = peak if peak > 0 else 32767.0
        scale = max_amp * self.gain

        stego = carrier.copy()
        for i, bit in enumerate(bits):
            start = i * self.chip_length
            end = start + self.chip_length
            bipolar_bit = 1.0 if bit == 1 else -1.0
            stego[start:end] += bipolar_bit * pn * scale

        stego_int16 = np.rint(np.clip(stego, -32768, 32767)).astype(np.int16)
        if is_stereo:
            orig_channels[:, 0] = stego_int16
            final_signal = orig_channels
        else:
            final_signal = stego_int16

        wav.write(output_wav, sr, final_signal)

    def _decode_v2(self, raw: bytes) -> bytes:
        max_bytes = len(raw)
        first_chunk_len = min(255, max_bytes)

        # Case 1: Full codeword >= 255 bytes
        if first_chunk_len == 255:
            try:
                dec = self.rsc.decode(raw[:255])
                first_plain = bytes(dec[0] if isinstance(dec, tuple) else dec)
                if len(first_plain) >= 5 and first_plain[0] == AUDIO_V2_MAGIC:
                    payload_len = int.from_bytes(first_plain[1:5], byteorder="big")
                    total_plain = 5 + payload_len
                    num_cw = (total_plain + 246) // 247
                    total_fec = total_plain + 8 * num_cw
                    if 0 < payload_len and total_fec <= max_bytes:
                        full_dec = self.rsc.decode(raw[:total_fec])
                        full_plain = bytes(full_dec[0] if isinstance(full_dec, tuple) else full_dec)
                        return full_plain[5 : 5 + payload_len]
            except ReedSolomonError:
                pass

        # Case 2: Shortened single codeword (< 255 bytes)
        for cand_len in range(9, first_chunk_len + 1):
            try:
                dec = self.rsc.decode(raw[:cand_len])
                plain = bytes(dec[0] if isinstance(dec, tuple) else dec)
                if len(plain) >= 5 and plain[0] == AUDIO_V2_MAGIC:
                    payload_len = int.from_bytes(plain[1:5], byteorder="big")
                    if payload_len == len(plain) - 5 and payload_len > 0:
                        return plain[5:]
            except ReedSolomonError:
                continue

        raise ValueError("Unable to recover v2 protected audio header.")

    def _decode_v1_legacy(self, raw: bytes) -> bytes:
        payload_len = int.from_bytes(raw[:4], byteorder="big")
        if payload_len <= 8 or payload_len > (len(raw) - 4):
            raise ValueError("Invalid key or damaged audio carrier.")
        fec_payload = raw[4 : 4 + payload_len]
        decoded = self.rsc.decode(fec_payload)
        decoded_bytes = decoded[0] if isinstance(decoded, tuple) else decoded
        return bytes(decoded_bytes)

    def extract(self, stego_wav: str) -> bytes:
        sr, signal = wav.read(stego_wav)
        self._validate_pcm16(signal)

        carrier = signal[:, 0].astype(np.float32) if signal.ndim > 1 else signal.astype(np.float32)
        pn = self._get_pn_sequence(self.chip_length)
        total_chips = len(carrier) // self.chip_length

        if total_chips < 72:  # Minimum 9 bytes (1B magic + 4B len + 8B RS parity)
            raise ValueError("Audio stream too short to contain header.")

        extracted_bits = []
        for i in range(total_chips):
            start = i * self.chip_length
            end = start + self.chip_length
            # Remove segment mean before correlation to suppress low-frequency carrier leakage
            segment = carrier[start:end] - np.mean(carrier[start:end])
            correlation = np.dot(segment, pn)
            extracted_bits.append(1 if correlation > 0 else 0)

        raw = np.packbits(np.array(extracted_bits, dtype=np.uint8)).tobytes()
        try:
            return self._decode_v2(raw)
        except ValueError:
            return self._decode_v1_legacy(raw)