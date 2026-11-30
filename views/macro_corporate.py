import streamlit as st
from utils.ui import render_page_header
from views import macro_bi_idx, macro_bps_bkpm


def render() -> None:
    render_page_header(
        "🏦 Macro & Corporate Financial Health",
        "Analisis indikator makroekonomi, realisasi investasi, kredit sektoral, dan kesehatan keuangan emiten.",
    )
    tab_bps, tab_bi_idx = st.tabs(
        [
            "Sub-tab 1: Makro & Investasi (BPS/BKPM)",
            "Sub-tab 2: Kredit BI & Emiten IDX",
        ]
    )
    with tab_bps:
        macro_bps_bkpm.render()
    with tab_bi_idx:
        macro_bi_idx.render()