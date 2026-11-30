import streamlit as st
from utils.ui import render_page_header


def render() -> None:
    render_page_header(
        "🛡️ Regulatory & Risk Radar",
        "Radar peluang akuisisi, sanksi/cabut izin, rancangan regulasi OJK, dan sinyal aksi korporasi IDX.",
    )
    st.info(
        "Slot kerja Person 3 (Alfin): 4 filter, 4 KPI radar, Feed Pengumuman OJK, "
        "grafik 29 Rancangan Regulasi + AI Ringkasan Dampak, dan Radar Aksi Korporasi IDX."
    )