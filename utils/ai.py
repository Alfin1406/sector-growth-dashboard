import os
import time

import streamlit as st
from dotenv import load_dotenv
from google import genai
from google.genai import errors, types

load_dotenv()

DEFAULT_GEMINI_MODEL = "gemini-3.5-flash"
FALLBACK_GEMINI_MODELS = (
    "gemini-3.5-flash",
    "gemini-3.8-flash",
    "gemini-3.7-flash",
)
REQUEST_TIMEOUT_MS = 25_000  # Maksimal 25 detik per model sebelum pindah fallback

_UNAVAILABLE_MODELS: set[str] = set()
_NO_THINKING_UNSUPPORTED: set[str] = set()
_LAST_WORKING_MODEL: str | None = None


def _get_config_value(key: str) -> str | None:
    """Ambil nilai konfigurasi dari .env / environment variable, fallback ke st.secrets."""
    local_val = os.getenv(key, "").strip()
    if local_val:
        return local_val

    try:
        val = st.secrets.get(key)
        if val:
            return str(val).strip()
    except Exception:
        pass

    return None


def get_gemini_api_key() -> str | None:
    """Ambil GEMINI_API_KEY dari .env lokal, fallback ke st.secrets saat deploy."""
    return _get_config_value("GEMINI_API_KEY")


def get_default_gemini_model() -> str:
    """Ambil model default dari config jika diset, selain itu gunakan DEFAULT_GEMINI_MODEL."""
    return _get_config_value("GEMINI_MODEL") or DEFAULT_GEMINI_MODEL


@st.cache_resource(show_spinner=False)
def _get_genai_client(api_key: str) -> genai.Client:
    """Simpan instance genai.Client dengan timeout ketat & tanpa retry diam-diam."""
    http_kwargs: dict = {"timeout": REQUEST_TIMEOUT_MS}
    if hasattr(types, "HttpRetryOptions"):
        http_kwargs["retry_options"] = types.HttpRetryOptions(attempts=1)
    try:
        return genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(**http_kwargs),
        )
    except Exception:
        return genai.Client(api_key=api_key)


def _extract_error_code(exc: Exception) -> int | None:
    """Ambil kode HTTP error secara aman dari objek exception maupun teks pesan."""
    code = getattr(exc, "code", None)
    if isinstance(code, int):
        return code
    msg = str(exc)
    for candidate_code in (503, 429, 404, 400, 504):
        if str(candidate_code) in msg:
            return candidate_code
    return None


def _build_generation_config(
    disable_thinking: bool,
    max_output_tokens: int = 1200,
    response_mime_type: str | None = None,
) -> types.GenerateContentConfig:
    """Konfigurasi ringkas agar respons cepat tanpa penalaran berlebih."""
    kwargs: dict = {
        "temperature": 0.25,
        "max_output_tokens": max_output_tokens,
    }
    if response_mime_type:
        kwargs["response_mime_type"] = response_mime_type
    if disable_thinking and hasattr(types, "ThinkingConfig"):
        kwargs["thinking_config"] = types.ThinkingConfig(thinking_budget=0)
    return types.GenerateContentConfig(**kwargs)


def _call_model_fast(
    client: genai.Client,
    model_name: str,
    prompt: str,
    max_output_tokens: int = 1200,
    response_mime_type: str | None = None,
) -> str:
    """Panggil model dengan thinking_budget=0; otomatis fallback jika parameter ditolak."""
    use_no_thinking = model_name not in _NO_THINKING_UNSUPPORTED
    try:
        response = client.models.generate_content(
            model=model_name,
            contents=prompt,
            config=_build_generation_config(
                disable_thinking=use_no_thinking,
                max_output_tokens=max_output_tokens,
                response_mime_type=response_mime_type,
            ),
        )
        return (response.text or "").strip()
    except errors.APIError as exc:
        if use_no_thinking and _extract_error_code(exc) == 400:
            _NO_THINKING_UNSUPPORTED.add(model_name)
            response = client.models.generate_content(
                model=model_name,
                contents=prompt,
                config=_build_generation_config(
                    disable_thinking=False,
                    max_output_tokens=max_output_tokens,
                    response_mime_type=response_mime_type,
                ),
            )
            return (response.text or "").strip()
        raise


def generate_ai_summary(
    prompt: str,
    model: str | None = None,
    max_output_tokens: int = 1200,
    response_mime_type: str | None = None,
) -> str:
    """Panggil Gemini secara on-demand dengan timeout ketat dan auto-fallback antar model."""
    global _LAST_WORKING_MODEL

    api_key = get_gemini_api_key()
    if not api_key:
        raise RuntimeError(
            "GEMINI_API_KEY belum dikonfigurasi di .env (lokal) atau Streamlit Secrets (deploy)."
        )

    primary_model = (model or get_default_gemini_model()).strip()
    ordered_candidates: list[str] = []
    if model is None and _LAST_WORKING_MODEL:
        ordered_candidates.append(_LAST_WORKING_MODEL)
    ordered_candidates.extend([primary_model, *FALLBACK_GEMINI_MODELS])

    active_models = [
        m for m in dict.fromkeys(ordered_candidates) if m not in _UNAVAILABLE_MODELS
    ]
    if not active_models:
        _UNAVAILABLE_MODELS.clear()
        active_models = list(dict.fromkeys([primary_model, *FALLBACK_GEMINI_MODELS]))

    client = _get_genai_client(api_key)
    last_exc: Exception | None = None
    had_transient_error = False

    for candidate in active_models:
        t0 = time.perf_counter()
        try:
            text = _call_model_fast(
                client,
                candidate,
                prompt,
                max_output_tokens=max_output_tokens,
                response_mime_type=response_mime_type,
            )
            elapsed = time.perf_counter() - t0
            print(f"[AI OK] {candidate} selesai dalam {elapsed:.1f} detik")
            if text:
                if model is None:
                    _LAST_WORKING_MODEL = candidate
                return text
        except errors.APIError as exc:
            elapsed = time.perf_counter() - t0
            code = _extract_error_code(exc)
            print(f"[AI ERR] {candidate} gagal (HTTP {code}) setelah {elapsed:.1f} detik")
            last_exc = exc

            if code == 404:
                _UNAVAILABLE_MODELS.add(candidate)
                continue
            if code in (429, 503, 504):
                had_transient_error = True
                continue
            raise
        except Exception as exc:
            # Tangkap timeout / gangguan jaringan agar langsung pindah ke model cadangan
            elapsed = time.perf_counter() - t0
            print(f"[AI TIMEOUT/NET] {candidate} gagal setelah {elapsed:.1f} detik: {exc}")
            last_exc = exc
            had_transient_error = True
            continue

    if had_transient_error:
        raise RuntimeError(
            "Server AI Gemini sedang lambat/padat di semua model cadangan. "
            "Tunggu beberapa detik lalu klik tombol Generate lagi."
        ) from last_exc

    if last_exc is not None:
        raise last_exc
    raise RuntimeError("Gemini mengembalikan respons kosong.")