import os
import sys
import tempfile
import cv2
import numpy as np
from engine import StegEngine

PLATFORM_PROFILES = {
    "WhatsApp Emulation (max 1600px, Q=70)": {"max_dim": 1600, "square": None, "quality": 70},
    "Instagram Emulation (1080px, Q=75)": {"max_dim": None, "square": 1080, "quality": 75},
    "Telegram Emulation (Q=65)": {"max_dim": None, "square": None, "quality": 65},
}


def apply_platform_profile(img: np.ndarray, profile: dict, out_path: str) -> None:
    """Applies a standardized channel emulation and writes JPEG output."""
    processed = img
    if profile.get("square"):
        dim = int(profile["square"])
        if processed.shape[0] != dim or processed.shape[1] != dim:
            processed = cv2.resize(processed, (dim, dim), interpolation=cv2.INTER_AREA)
    elif profile.get("max_dim"):
        max_dim = int(profile["max_dim"])
        h, w = processed.shape[:2]
        if max(h, w) > max_dim:
            scale = max_dim / max(h, w)
            processed = cv2.resize(
                processed, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA
            )
    cv2.imwrite(out_path, processed, [cv2.IMWRITE_JPEG_QUALITY, int(profile["quality"])])


def _generate_test_covers(tmp_dir: str) -> dict:
    """Builds three distinct synthetic covers (smooth gradient, multi-scale texture, high-detail)."""
    covers = {}
    y_grid, x_grid = np.mgrid[0:1080, 0:1080].astype(np.float32)

    # 1. Smooth gradient cover
    grad = np.zeros((1080, 1080, 3), dtype=np.uint8)
    grad[:, :, 0] = np.clip((x_grid / 1080.0) * 200 + 30, 0, 255).astype(np.uint8)
    grad[:, :, 1] = np.clip((y_grid / 1080.0) * 180 + 40, 0, 255).astype(np.uint8)
    grad[:, :, 2] = 128
    p_grad = os.path.join(tmp_dir, "cover_smooth.png")
    cv2.imwrite(p_grad, grad)
    covers["smooth_gradient"] = p_grad

    # 2. Multi-frequency sinusoidal natural-like texture
    wave = (
        128.0
        + 45.0 * np.sin(2.0 * np.pi * x_grid / 64.0) * np.cos(2.0 * np.pi * y_grid / 64.0)
        + 25.0 * np.sin(2.0 * np.pi * (x_grid + y_grid) / 19.0)
    )
    nat = np.stack(
        [
            np.clip(wave, 20, 235).astype(np.uint8),
            np.clip(wave * 0.9 + 15, 20, 235).astype(np.uint8),
            np.clip(255.0 - wave * 0.7, 20, 235).astype(np.uint8),
        ],
        axis=-1,
    )
    p_nat = os.path.join(tmp_dir, "cover_natural.png")
    cv2.imwrite(p_nat, nat)
    covers["natural_waves"] = p_nat

    # 3. High-detail textured cover
    rng = np.random.RandomState(42)
    tex = rng.randint(60, 200, (1080, 1080, 3), dtype=np.uint8)
    tex = cv2.GaussianBlur(tex, (3, 3), 0.8)
    p_tex = os.path.join(tmp_dir, "cover_textured.png")
    cv2.imwrite(p_tex, tex)
    covers["textured_noise"] = p_tex

    return covers


def run_survival_suite() -> int:
    engine = StegEngine(key="audit-survival-test-key")
    test_msg = b"NOSTR_PAYLOAD:npub180cvv07tjdrrgpa0j7j7tmn022_TEST"
    failures = 0
    total = 0

    with tempfile.TemporaryDirectory(prefix="stegstr_test_") as tmp_dir:
        covers = _generate_test_covers(tmp_dir)

        for cover_name, cover_path in covers.items():
            stego_path = os.path.join(tmp_dir, f"{cover_name}_stego.jpg")
            engine.embed(cover_path, stego_path, test_msg)
            stego_img = cv2.imread(stego_path)

            print(f"\nCover: {cover_name}")
            for label, profile in PLATFORM_PROFILES.items():
                total += 1
                chan_path = os.path.join(tmp_dir, f"{cover_name}_{total}.jpg")
                apply_platform_profile(stego_img, profile, chan_path)
                try:
                    recovered = engine.extract(chan_path)
                    if recovered != test_msg:
                        raise AssertionError("Payload mismatch")
                    print(f"  [PASS] {label}")
                except Exception as exc:
                    failures += 1
                    print(f"  [FAIL] {label}: {exc}", file=sys.stderr)

    print(f"\nSummary: {total - failures}/{total} passed across {len(covers)} covers.")
    return 1 if failures > 0 else 0


if __name__ == "__main__":
    sys.exit(run_survival_suite())