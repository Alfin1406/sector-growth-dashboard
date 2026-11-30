import streamlit as st
from utils.ui import render_page_header


def render() -> None:
    render_page_header(
        "💼 Talent & Trade Activity",
        "Aktivitas rekrutmen (Job Portal & Career Page) serta ekspor-impor & neraca perdagangan (BPS Exim).",
    )
    st.info(
        "Slot kerja Person 2 (Arza): KPI lowongan aktif, distribusi status career page, "
        "tren ekspor-impor, neraca perdagangan, dan top komoditas HS2."
    )