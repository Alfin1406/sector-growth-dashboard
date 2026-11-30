import streamlit as st
from utils.ui import render_page_header


def render() -> None:
    render_page_header(
        "🏠 Overview — Executive Market Intelligence",
        "Ringkasan KPI lintas sektor gabungan (BPS/BKPM, BI SEKI, IDX, OJK, Tenaga Kerja, Perdagangan & Berita AI).",
    )
    st.info("Halaman Overview gabungan akan dirangkum setelah seluruh modul masing-masing anggota selesai.")