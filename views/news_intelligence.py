import streamlit as st
from utils.ui import render_page_header


def render() -> None:
    render_page_header(
        "📰 News Intelligence",
        "Modul eksisting: Growth Trends, Sector Analysis, Data Explorer, dan Ringkasan Berita AI.",
    )
    st.info(
        "Modul eksisting dari folder pages/ (Overview Berita AI, Growth Trends, Sector Analysis, Data Explorer) "
        "akan diintegrasikan sebagai sub-tab di halaman ini."
    )