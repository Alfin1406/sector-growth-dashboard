import os

import streamlit as st
from google import genai
from google.genai import errors

DEFAULT_GEMINI_MODEL = "gemini-3.8-flash"
FALLBACK_GEMINI_MODELS = (
    "gemini-3.8-flash",
    "gemini-flash-latest",
    "gemini-3.7-flash",
    "gemini-3.5-flash",
)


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


def generate_ai_summary(
    prompt: str,
    model: str | None = None,
) -> str:
    """Panggil Gemini secara on-demand untuk merangkum angka agregasi Silver Layer."""
    api_key = get_gemini_api_key()
    if not api_key:
        raise RuntimeError(
            "GEMINI_API_KEY belum dikonfigurasi di .streamlit/secrets.toml atau .env."
        )

    primary_model = (model or get_default_gemini_model()).strip()
    candidate_models = list(dict.fromkeys([primary_model, *FALLBACK_GEMINI_MODELS]))

    client = genai.Client(api_key=api_key)
    last_exc: Exception | None = None

    for candidate in candidate_models:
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
            # Coba model fallback berikutnya jika 404 (model tidak tersedia/deprecated) atau 429/503
            if getattr(exc, "code", None) in (404, 429, 503):
                continue
            raise

    if last_exc is not None:
        raise last_exc
    raise RuntimeError("Gemini mengembalikan respons kosong.")