import os
import time

import streamlit as st
from google import genai
from google.genai import errors

DEFAULT_GEMINI_MODEL = "gemini-3.8-flash"
FALLBACK_GEMINI_MODELS = (
    "gemini-3.8-flash",
    "gemini-3.7-flash",
    "gemini-3.5-flash",
)
RETRY_DELAYS_SEC = (1.5,)


def _get_config_value(key: str) -> str | None:
    """Ambil nilai konfigurasi dari st.secrets, fallback ke environment variable."""
    try:
        val = st.secrets.get(key)
        if val:
            return str(val).strip()
    except (FileNotFoundError, KeyError):
        pass
    local_val = os.getenv(key, "").strip()
    return local_val or None


def get_gemini_api_key() -> str | None:
    """Ambil GEMINI_API_KEY dari st.secrets, fallback ke .env lokal."""
    return _get_config_value("GEMINI_API_KEY")


def get_default_gemini_model() -> str:
    """Ambil model default dari config jika diset, selain itu gunakan DEFAULT_GEMINI_MODEL."""
    return _get_config_value("GEMINI_MODEL") or DEFAULT_GEMINI_MODEL


def _extract_error_code(exc: errors.APIError) -> int | None:
    """Ambil kode HTTP error secara aman dari objek exception maupun teks pesan."""
    code = getattr(exc, "code", None)
    if isinstance(code, int):
        return code
    msg = str(exc)
    for candidate_code in (503, 429, 404):
        if str(candidate_code) in msg:
            return candidate_code
    return None


def generate_ai_summary(
    prompt: str,
    model: str | None = None,
) -> str:
    """Panggil Gemini secara on-demand dengan fallback model dan retry singkat."""
    api_key = get_gemini_api_key()
    if not api_key:
        raise RuntimeError(
            "GEMINI_API_KEY belum dikonfigurasi di .streamlit/secrets.toml atau .env."
        )

    primary_model = (model or get_default_gemini_model()).strip()
    active_models = list(dict.fromkeys([primary_model, *FALLBACK_GEMINI_MODELS]))

    client = genai.Client(api_key=api_key)
    last_exc: Exception | None = None
    had_transient_error = False

    for round_idx in range(len(RETRY_DELAYS_SEC) + 1):
        saw_transient_this_round = False
        next_round_models: list[str] = []

        for candidate in active_models:
            try:
                response = client.models.generate_content(
                    model=candidate,
                    contents=prompt,
                )
                text = (response.text or "").strip()
                if text:
                    return text
            except errors.APIError as exc:
                last_exc = exc
                code = _extract_error_code(exc)

                if code == 404:
                    # Model tidak tersedia, lewati dan jangan ulangi di putaran berikutnya
                    continue
                if code in (429, 503):
                    saw_transient_this_round = True
                    had_transient_error = True
                    next_round_models.append(candidate)
                    continue
                raise

        if saw_transient_this_round and next_round_models and round_idx < len(RETRY_DELAYS_SEC):
            active_models = next_round_models
            time.sleep(RETRY_DELAYS_SEC[round_idx])
            continue
        break

    if had_transient_error:
        raise RuntimeError(
            "Server AI Gemini sedang mengalami antrean padat sementara. "
            "Tunggu beberapa detik lalu klik tombol Generate lagi."
        ) from last_exc

    if last_exc is not None:
        raise last_exc
    raise RuntimeError("Gemini mengembalikan respons kosong.")