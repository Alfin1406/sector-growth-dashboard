import streamlit as st


def inject_global_css() -> None:
    """Injeksi CSS tema gelap konsisten untuk seluruh halaman."""
    st.markdown(
        """
        <style>
          .stApp {
            color: #ecf7ff;
            background: linear-gradient(145deg, #060914 0%, #080d1d 52%, #090817 100%);
          }
          [data-testid="stHeader"] { background: rgba(5, 9, 22, .72); }
          [data-testid="stSidebar"] {
            background: linear-gradient(180deg, rgba(10, 17, 37, .98), rgba(15, 11, 35, .97));
            border-right: 1px solid rgba(55, 243, 255, .24);
          }
          .hero-title {
            font-size: clamp(1.5rem, 2.6vw, 2.2rem);
            font-weight: 800;
            letter-spacing: -0.02em;
            text-shadow: 0 0 22px rgba(55, 243, 255, .16);
            margin-bottom: 0.2rem;
          }
          div[data-testid="stMetric"] {
            background: rgba(16, 25, 52, 0.72);
            border: 1px solid rgba(55, 243, 255, 0.18);
            border-radius: 12px;
            padding: 14px 16px;
          }
        </style>
        """,
        unsafe_allow_html=True,
    )


def render_page_header(title: str, subtitle: str) -> None:
    """Header standar di bagian atas setiap halaman."""
    st.markdown(f'<div class="hero-title">{title}</div>', unsafe_allow_html=True)
    st.caption(subtitle)
    st.divider()


def format_id_number(value: float | None, decimals: int = 2) -> str:
    """Format angka ala Indonesia (titik ribuan, koma desimal)."""
    if value is None:
        return "-"
    formatted = f"{value:,.{decimals}f}"
    return formatted.replace(",", "_").replace(".", ",").replace("_", ".")


def format_rp_triliun(value: float | None, decimals: int = 2) -> str:
    if value is None:
        return "-"
    return f"Rp {format_id_number(value, decimals)} T"


def format_pct(value: float | None, decimals: int = 2, signed: bool = True) -> str:
    if value is None:
        return "-"
    sign = "+" if signed and value > 0 else ""
    return f"{sign}{format_id_number(value, decimals)}%"