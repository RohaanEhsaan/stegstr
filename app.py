import os
import tempfile
import cv2
import streamlit as st
from audio_engine import AudioStegEngine
from engine import StegEngine, calculate_invisibility_metrics
from test_survival import PLATFORM_PROFILES, apply_platform_profile

st.set_page_config(page_title="Stegstr - Nostr Steganography", page_icon="🔒", layout="wide")

st.title("🔒 Stegstr: Block-DCT QIM & Audio Steganography")
st.markdown(
    "Open-source steganography toolkit for embedding payloads across simulated lossy image "
    "re-compression channels and 16-bit PCM audio."
)

st.sidebar.header("Key Settings")
engine_key = st.sidebar.text_input(
    "Block-Selection Key (Required)",
    value="",
    type="password",
    help="Seeds pseudo-random block/chip selection only. Does not encrypt payload bytes.",
)
st.sidebar.caption(
    "Note: This key controls spatial block selection only and does not encrypt data. "
    "Encrypt sensitive payloads before embedding."
)

has_valid_key = bool(engine_key and engine_key.strip())
if not has_valid_key:
    st.sidebar.warning("Enter a non-empty block-selection key in the sidebar to enable embedding and extraction.")

tab1, tab2, tab3, tab4 = st.tabs([
    "🖼️ Image Encode",
    "🔍 Image Decode",
    "🎙️ Audio Steganography",
    "⚡ Channel Emulation Test",
])

# ---------------------------------------------------------
# Tab 1: Image Encode
# ---------------------------------------------------------
with tab1:
    st.header("1. Encode Hidden Message (Image)")
    col1, col2 = st.columns(2)
    with col1:
        uploaded_cover = st.file_uploader("Upload Carrier Image (JPG/PNG)", type=["jpg", "jpeg", "png"], key="enc_up")
        secret_payload = st.text_area("Secret Message / Payload", height=120, key="img_payload")

    with col2:
        if uploaded_cover and secret_payload:
            if st.button("Encode into Carrier Image", disabled=not has_valid_key):
                engine = StegEngine(key=engine_key)
                with tempfile.TemporaryDirectory(prefix="stegstr_enc_") as tmp_dir:
                    in_ext = os.path.splitext(uploaded_cover.name)[1] or ".png"
                    tmp_in_path = os.path.join(tmp_dir, f"cover{in_ext}")
                    tmp_out_path = os.path.join(tmp_dir, "stego.jpg")
                    with open(tmp_in_path, "wb") as f:
                        f.write(uploaded_cover.read())

                    try:
                        engine.embed(tmp_in_path, tmp_out_path, secret_payload.encode("utf-8"))
                        metrics = calculate_invisibility_metrics(tmp_in_path, tmp_out_path)
                        with open(tmp_out_path, "rb") as f:
                            stego_bytes = f.read()

                        st.success("Message successfully embedded!")
                        m1, m2 = st.columns(2)
                        m1.metric("PSNR vs 1080×1080 Cover", f"{metrics['psnr_db']} dB")
                        m2.metric("JPEG Q95 Control PSNR", f"{metrics['q95_control_psnr_db']} dB")

                        st.image(stego_bytes, caption=f"Encoded Carrier ({metrics['psnr_db']} dB)", use_container_width=True)
                        st.download_button(
                            "Download Stego Image",
                            stego_bytes,
                            file_name="stegstr_carrier.jpg",
                            mime="image/jpeg",
                        )
                    except Exception as exc:
                        st.error(f"Encoding error: {exc}")

# ---------------------------------------------------------
# Tab 2: Image Decode
# ---------------------------------------------------------
with tab2:
    st.header("2. Decode & Recover Payload (Image)")
    uploaded_stego = st.file_uploader("Upload Image to Extract Secret From", type=["jpg", "jpeg", "png"], key="dec_up")
    if uploaded_stego:
        if st.button("Extract Hidden Message from Image", disabled=not has_valid_key):
            engine = StegEngine(key=engine_key)
            with tempfile.TemporaryDirectory(prefix="stegstr_dec_") as tmp_dir:
                in_ext = os.path.splitext(uploaded_stego.name)[1] or ".jpg"
                tmp_dec_path = os.path.join(tmp_dir, f"stego{in_ext}")
                with open(tmp_dec_path, "wb") as f:
                    f.write(uploaded_stego.read())

                try:
                    extracted_bytes = engine.extract(tmp_dec_path)
                    st.success(f"Extraction Successful ({len(extracted_bytes)} bytes)!")
                    try:
                        decoded_text = extracted_bytes.decode("utf-8")
                        st.code(decoded_text, language="text")
                    except UnicodeDecodeError:
                        st.info("Recovered payload contains non-UTF-8 binary bytes; displaying hex representation:")
                        st.code(extracted_bytes.hex(), language="text")
                except Exception as exc:
                    st.error(f"Extraction failed ({type(exc).__name__}): {exc}")

# ---------------------------------------------------------
# Tab 3: Audio Steganography (16-bit PCM WAV)
# ---------------------------------------------------------
with tab3:
    st.header("3. Audio Steganography (DSSS Spread-Spectrum)")
    st.caption("Embeds and extracts data using Direct-Sequence Spread Spectrum (DSSS) in 16-bit PCM WAV files.")

    audio_mode = st.radio("Select Action", ["Encode into Audio", "Decode from Audio"], horizontal=True)

    if audio_mode == "Encode into Audio":
        col_a1, col_a2 = st.columns(2)
        with col_a1:
            uploaded_wav = st.file_uploader("Upload Carrier Audio (16-bit PCM WAV)", type=["wav"], key="wav_enc_up")
            audio_secret = st.text_area("Secret Audio Payload", height=100, key="audio_payload_input")

        with col_a2:
            if uploaded_wav and audio_secret:
                if st.button("Embed Message into Audio", disabled=not has_valid_key):
                    audio_engine = AudioStegEngine(key=engine_key)
                    with tempfile.TemporaryDirectory(prefix="stegstr_wav_enc_") as tmp_dir:
                        tmp_wav_in = os.path.join(tmp_dir, "cover.wav")
                        tmp_wav_out = os.path.join(tmp_dir, "stego.wav")
                        with open(tmp_wav_in, "wb") as f:
                            f.write(uploaded_wav.read())

                        try:
                            audio_engine.embed(tmp_wav_in, tmp_wav_out, audio_secret.encode("utf-8"))
                            with open(tmp_wav_out, "rb") as f:
                                stego_wav_bytes = f.read()
                            st.success("Payload successfully embedded in audio track!")
                            st.audio(stego_wav_bytes, format="audio/wav")
                            st.download_button(
                                "Download Stego WAV",
                                stego_wav_bytes,
                                file_name="stegstr_audio.wav",
                                mime="audio/wav",
                            )
                        except Exception as exc:
                            st.error(f"Audio encoding error: {exc}")
    else:
        uploaded_stego_wav = st.file_uploader("Upload Stego Audio to Decode (WAV)", type=["wav"], key="wav_dec_up")
        if uploaded_stego_wav:
            if st.button("Extract Hidden Message from Audio", disabled=not has_valid_key):
                audio_engine = AudioStegEngine(key=engine_key)
                with tempfile.TemporaryDirectory(prefix="stegstr_wav_dec_") as tmp_dir:
                    tmp_wav_dec = os.path.join(tmp_dir, "stego.wav")
                    with open(tmp_wav_dec, "wb") as f:
                        f.write(uploaded_stego_wav.read())

                    try:
                        recovered_audio_bytes = audio_engine.extract(tmp_wav_dec)
                        st.success(f"Audio Extraction Successful ({len(recovered_audio_bytes)} bytes)!")
                        try:
                            st.code(recovered_audio_bytes.decode("utf-8"), language="text")
                        except UnicodeDecodeError:
                            st.info("Recovered binary payload (non-UTF-8); displaying hex:")
                            st.code(recovered_audio_bytes.hex(), language="text")
                    except Exception as exc:
                        st.error(f"Audio decoding failed ({type(exc).__name__}): {exc}")

# ---------------------------------------------------------
# Tab 4: Channel Emulation Test
# ---------------------------------------------------------
with tab4:
    st.header("4. Channel Emulation Simulator")
    st.info(
        "Simulates offline lossy JPEG re-compression profiles (not live proprietary app servers)."
    )
    test_img = st.file_uploader("Upload Image for Channel Emulation Test", type=["jpg", "jpeg", "png"], key="stress_up")
    stress_msg = st.text_input("Test Payload", value="Testing survivability across emulated JPEG channels")

    if test_img and st.button("Run Emulation Suite", disabled=not has_valid_key):
        engine = StegEngine(key=engine_key)
        with tempfile.TemporaryDirectory(prefix="stegstr_sim_") as tmp_dir:
            in_ext = os.path.splitext(test_img.name)[1] or ".png"
            tmp_cov_path = os.path.join(tmp_dir, f"cover{in_ext}")
            tmp_enc_path = os.path.join(tmp_dir, "stego.jpg")
            with open(tmp_cov_path, "wb") as f:
                f.write(test_img.read())

            try:
                engine.embed(tmp_cov_path, tmp_enc_path, stress_msg.encode("utf-8"))
                img_mat = cv2.imread(tmp_enc_path)

                cols = st.columns(len(PLATFORM_PROFILES))
                for idx, (pname, profile) in enumerate(PLATFORM_PROFILES.items()):
                    with cols[idx]:
                        st.subheader(pname)
                        p_path = os.path.join(tmp_dir, f"sim_{idx}.jpg")
                        apply_platform_profile(img_mat, profile, p_path)
                        with open(p_path, "rb") as f:
                            sim_bytes = f.read()

                        try:
                            rec = engine.extract(p_path).decode("utf-8")
                            if rec == stress_msg:
                                st.success("✅ Recovered")
                            else:
                                st.warning("⚠️ Payload mismatch")
                        except Exception as err:
                            st.error(f"❌ Failed: {err}")

                        st.image(sim_bytes, use_container_width=True)
            except Exception as exc:
                st.error(f"Simulation failed: {exc}")