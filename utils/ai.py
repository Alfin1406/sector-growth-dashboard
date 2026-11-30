import os

import streamlit as st
from google import genai


def get_gemini_api_key() -> str | None:
    """Ambil GEMINI_API_KEY dari st.secrets, fallback ke .env lokal."""
    try:
        key = st.secrets.get("GEMINI_API_KEY")
        if key:
            return str(key).strip()
    except (FileNotFoundError, KeyError):
        pass
    local_key = os.getenv("GEMINI_API_KEY", "").strip()
    return local_key or None


def generate_ai_summary(
    prompt: str,
    model: str = "gemini-2.5-flash",
) -> str:
    """Panggil Gemini secara on-demand untuk merangkum angka agregasi Silver Layer."""
    api_key = get_gemini_api_key()
    if not api_key:
        raise RuntimeError(
            "GEMINI_API_KEY belum dikonfigurasi di .streamlit/secrets.toml atau .env."
        )
    client = genai.Client(api_key=api_key)
    response = client.models.generate_content(
        model=model,
        contents=prompt,
    )
    return (response.text or "").strip()