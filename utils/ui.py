from __future__ import annotations

import html
from typing import Any

import streamlit as st

THEME_STATE_KEY = "theme_mode"
THEME_TOGGLE_KEY = "sidebar_light_mode_toggle"


def get_theme_mode() -> str:
    """Kembalikan mode tema aktif ('dark' atau 'light')."""
    if THEME_STATE_KEY not in st.session_state:
        st.session_state[THEME_STATE_KEY] = "dark"
    return str(st.session_state[THEME_STATE_KEY])


def is_light_mode() -> bool:
    return get_theme_mode() == "light"


def _sync_theme_from_toggle() -> None:
    st.session_state[THEME_STATE_KEY] = (
        "light" if st.session_state.get(THEME_TOGGLE_KEY, False) else "dark"
    )


def render_theme_toggle() -> None:
    """Render switch tema bergaya sliding toggle di sidebar."""
    light = is_light_mode()
    if THEME_TOGGLE_KEY not in st.session_state:
        st.session_state[THEME_TOGGLE_KEY] = light
    label = "☀️ Light Mode" if light else "🌙 Dark Mode"
    st.toggle(
        label,
        key=THEME_TOGGLE_KEY,
        on_change=_sync_theme_from_toggle,
        help="Klik untuk beralih antara Dark Mode dan Warm Light Mode.",
    )


def inject_global_css() -> None:
    """Injeksi CSS tema dinamis (Dark Mode & Warm Dim Light Mode) ke seluruh halaman."""
    if is_light_mode():
        st.markdown(
            """
            <style>
              :root {
                --primary-color: #0e7490;
                --background-color: #e6e0d6;
                --secondary-background-color: #f4f0e8;
                --text-color: #342f2a;
                --sg-text: #342f2a;
                --sg-subtext: #595248;
                --sg-muted: #6e665b;
                --sg-surface: #efeae1;
                --sg-surface-alt: #e4ddd2;
                --sg-border: #a89c8a;
                --sg-divider: rgba(52, 47, 42, 0.22);
                --sg-accent: #0e7490;
                --sg-chip-bg: rgba(14, 116, 144, 0.11);
                --sg-chip-border: rgba(14, 116, 144, 0.36);
                --sg-chip-txt: #155e75;
              }

              .stApp,
              [data-testid="stHeader"],
              [data-testid="stSidebar"],
              [data-testid="stVerticalBlockBorderWrapper"] {
                transition: background 0.32s ease, background-color 0.32s ease,
                  color 0.24s ease, border-color 0.24s ease;
              }

              .stApp {
                color: #342f2a;
                background: linear-gradient(145deg, #dfd9ce 0%, #e6e0d6 52%, #ddd6ca 100%);
              }

              /* Header atas */
              [data-testid="stHeader"] {
                background: rgba(223, 217, 206, 0.94);
                border-bottom: 1px solid #a89c8a;
              }
              [data-testid="stHeader"] button,
              [data-testid="stHeader"] span,
              [data-testid="stHeader"] p,
              [data-testid="stHeader"] svg,
              [data-testid="stExpandSidebarButton"],
              [data-testid="stSidebarCollapseButton"],
              [data-testid="collapsedControl"] {
                color: #342f2a !important;
              }
              [data-testid="stHeader"] svg path:not([fill="none"]),
              [data-testid="stExpandSidebarButton"] svg path:not([fill="none"]),
              [data-testid="stSidebarCollapseButton"] svg path:not([fill="none"]) {
                fill: #342f2a !important;
              }
              [data-testid="stHeader"] svg path[fill="none"],
              [data-testid="stExpandSidebarButton"] svg path[fill="none"],
              [data-testid="stSidebarCollapseButton"] svg path[fill="none"] {
                fill: none !important;
              }

              /* Sidebar & Kotak Switch Tema */
              [data-testid="stSidebar"] {
                background: linear-gradient(180deg, #d5cdc0 0%, #dcd5c9 100%);
                border-right: 1px solid #a89c8a;
              }
              [data-testid="stSidebar"] p,
              [data-testid="stSidebar"] span,
              [data-testid="stSidebar"] label {
                color: #342f2a;
              }
              [data-testid="stSidebarNavLink"]:hover {
                background-color: rgba(14, 116, 144, 0.11) !important;
              }
              [data-testid="stSidebarNavLink"][aria-current="page"] {
                background-color: rgba(14, 116, 144, 0.18) !important;
                border: 1px solid rgba(14, 116, 144, 0.30);
              }
              [data-testid="stSidebarNavLink"][aria-current="page"] span {
                color: #0e7490 !important;
                font-weight: 700 !important;
              }
              [data-testid="stSidebar"] [data-testid="stCheckbox"] {
                background-color: #efeae1;
                border: 1px solid #a89c8a;
                border-radius: 10px;
                padding: 9px 12px;
                box-shadow: 0 1px 3px rgba(52, 47, 42, 0.08);
              }
              [data-testid="stSidebar"] [data-testid="stCheckbox"] label {
                width: 100%;
                justify-content: space-between;
              }
              [data-testid="stSidebar"] [data-testid="stCheckbox"] p {
                font-weight: 700 !important;
                color: #342f2a !important;
              }

              /* Tipografi utama (charcoal hangat, kontras tanpa hitam pekat) */
              h1, h2, h3, h4, h5, h6,
              .stMarkdown p,
              .stMarkdown li,
              .stMarkdown td,
              .stMarkdown th,
              [data-testid="stMarkdownContainer"] p,
              [data-testid="stMarkdownContainer"] li,
              label,
              [data-testid="stWidgetLabel"] p {
                color: #342f2a !important;
              }

              [data-testid="stCaptionContainer"],
              [data-testid="stCaptionContainer"] p {
                color: #595248 !important;
              }

              /* Ikon bantuan (?) di samping label */
              [data-testid="stTooltipIcon"] svg,
              [data-testid="stTooltipHoverTarget"] svg,
              [data-testid="stTooltipIcon"] svg *,
              [data-testid="stTooltipHoverTarget"] svg * {
                color: #595248 !important;
                stroke: #595248 !important;
                fill: none !important;
              }

              /* Popup Tooltip saat ikon (?) di-hover atau diklik */
              div[data-baseweb="popover"]:has([data-testid="stTooltipContent"]),
              div[data-baseweb="popover"]:has([data-testid="stTooltipContent"]) > div,
              div[data-baseweb="popover"]:has([data-testid="stTooltipContent"]) > div > div,
              div[data-baseweb="tooltip"],
              div[data-baseweb="tooltip"] > div,
              [role="tooltip"],
              [role="tooltip"] > div,
              [data-testid="stTooltipContent"] {
                background-color: #f4f0e8 !important;
                color: #342f2a !important;
              }
              div[data-baseweb="popover"]:has([data-testid="stTooltipContent"]) > div,
              div[data-baseweb="tooltip"] > div,
              [role="tooltip"] {
                border: 1px solid #a89c8a !important;
                border-radius: 8px !important;
                box-shadow: 0 4px 14px rgba(52, 47, 42, 0.16) !important;
              }
              [data-testid="stTooltipContent"] *,
              [role="tooltip"] *,
              div[data-baseweb="tooltip"] * {
                color: #342f2a !important;
              }

              /* Loading Spinner & Skeleton */
              [data-testid="stSpinner"],
              [data-testid="stSpinner"] > div,
              [data-testid="stSpinner"] > div > div,
              .stSpinner,
              .stSpinner > div {
                background: transparent !important;
                background-color: transparent !important;
                box-shadow: none !important;
              }
              [data-testid="stSpinner"] p,
              [data-testid="stSpinner"] span,
              [data-testid="stSpinner"] div {
                color: #4f4940 !important;
              }
              [data-testid="stSpinner"] i {
                border-color: rgba(14, 116, 144, 0.24) !important;
                border-top-color: #0e7490 !important;
              }
              [data-testid="stSpinner"] svg {
                color: #0e7490 !important;
                stroke: #0e7490 !important;
              }
              [data-testid="stSkeleton"] {
                background-color: #d9d1c4 !important;
              }

              /* Tangkap teks inline putih/terang bawaan di halaman lain */
              [data-testid="stMarkdownContainer"] [style*="color:#fff"],
              [data-testid="stMarkdownContainer"] [style*="color: #fff"],
              [data-testid="stMarkdownContainer"] [style*="color:#ffffff"],
              [data-testid="stMarkdownContainer"] [style*="color: #ffffff"],
              [data-testid="stMarkdownContainer"] [style*="color:#ecf7ff"],
              [data-testid="stMarkdownContainer"] [style*="color: #ecf7ff"],
              [data-testid="stMarkdownContainer"] [style*="color:#f8fafc"],
              [data-testid="stMarkdownContainer"] [style*="color: #f8fafc"],
              [data-testid="stMarkdownContainer"] [style*="color:#f1f5f9"],
              [data-testid="stMarkdownContainer"] [style*="color: #f1f5f9"],
              [data-testid="stMarkdownContainer"] [style*="color:#e2e8f0"],
              [data-testid="stMarkdownContainer"] [style*="color: #e2e8f0"] {
                color: #342f2a !important;
              }
              [data-testid="stMarkdownContainer"] [style*="color:#cbd5e1"],
              [data-testid="stMarkdownContainer"] [style*="color: #cbd5e1"],
              [data-testid="stMarkdownContainer"] [style*="color:#94a3b8"],
              [data-testid="stMarkdownContainer"] [style*="color: #94a3b8"],
              [data-testid="stMarkdownContainer"] [style*="color:#a9bdd6"],
              [data-testid="stMarkdownContainer"] [style*="color: #a9bdd6"] {
                color: #595248 !important;
              }

              .hero-title {
                font-size: clamp(1.5rem, 2.6vw, 2.15rem);
                font-weight: 800;
                letter-spacing: -0.02em;
                color: #342f2a;
                margin-bottom: 0.25rem;
              }

              /* Container & Border */
              [data-testid="stVerticalBlockBorderWrapper"],
              .stApp [data-testid="stVerticalBlock"],
              .stApp [data-testid="stHorizontalBlock"],
              .stApp [data-testid="stLayoutWrapper"] > div {
                border-color: #a89c8a !important;
              }

              [data-testid="stVerticalBlockBorderWrapper"] {
                background-color: rgba(239, 234, 225, 0.92);
                border: 1px solid #a89c8a !important;
                border-radius: 12px;
              }

              /* Expander (tertutup, terbuka, hover, fokus) */
              [data-testid="stExpander"],
              [data-testid="stExpander"] details,
              [data-testid="stExpanderDetails"] {
                background-color: #efeae1 !important;
                border-color: #a89c8a !important;
                border-radius: 10px !important;
              }
              [data-testid="stExpander"] {
                border: 1px solid #a89c8a !important;
                overflow: hidden;
              }
              [data-testid="stExpander"] summary,
              [data-testid="stExpander"] details[open] > summary,
              [data-testid="stExpander"] summary:hover,
              [data-testid="stExpander"] summary:focus,
              [data-testid="stExpander"] summary:active {
                background-color: #e4ddd2 !important;
                color: #342f2a !important;
              }
              [data-testid="stExpander"] details[open] > summary {
                border-bottom: 1px solid #bfb5a6 !important;
              }
              [data-testid="stExpander"] summary p,
              [data-testid="stExpander"] summary span,
              [data-testid="stExpander"] summary div {
                color: #342f2a !important;
              }
              [data-testid="stExpander"] summary svg,
              [data-testid="stExpander"] summary svg path:not([fill="none"]) {
                fill: #342f2a !important;
                color: #342f2a !important;
              }

              /* Tabel st.dataframe (Canvas Glide Data Grid) */
              [data-testid="stDataFrame"] {
                border: 1px solid #a89c8a !important;
                border-radius: 10px !important;
                overflow: hidden !important;
                background-color: #ebe5da !important;
              }
              [data-testid="stDataFrame"] > div {
                filter: invert(0.90) hue-rotate(180deg) sepia(0.22) brightness(0.96) contrast(0.92);
              }

              /* Tabel Markdown & Code Block */
              .stMarkdown table {
                border-collapse: collapse;
                border: 1px solid #a89c8a !important;
              }
              .stMarkdown th {
                background-color: #e4ddd2 !important;
                border: 1px solid #a89c8a !important;
              }
              .stMarkdown td {
                background-color: #efeae1 !important;
                border: 1px solid #c7beb0 !important;
              }
              .stMarkdown code,
              .stMarkdown pre {
                background-color: #e4ddd2 !important;
                color: #342f2a !important;
                border: 1px solid #bfb5a6;
              }

              /* Global Plotly Charts Warm Light */
              [data-testid="stPlotlyChart"] .svg-container {
                background-color: #efeae1 !important;
                border-radius: 10px !important;
              }
              [data-testid="stPlotlyChart"] .js-plotly-plot .plotly .main-svg {
                background: transparent !important;
              }
              [data-testid="stPlotlyChart"] .bglayer rect.bg {
                fill: #efeae1 !important;
              }
              [data-testid="stPlotlyChart"] .legend rect.bg {
                fill: rgba(239, 234, 225, 0.92) !important;
                stroke: #b5a998 !important;
              }
              [data-testid="stPlotlyChart"] .xtick text,
              [data-testid="stPlotlyChart"] .ytick text,
              [data-testid="stPlotlyChart"] .xtitle,
              [data-testid="stPlotlyChart"] .ytitle,
              [data-testid="stPlotlyChart"] .gtitle,
              [data-testid="stPlotlyChart"] .legendtext,
              [data-testid="stPlotlyChart"] .legendtitletext,
              [data-testid="stPlotlyChart"] .annotation-text,
              [data-testid="stPlotlyChart"] text.bartext-outside {
                fill: #342f2a !important;
              }
              [data-testid="stPlotlyChart"] .gridlayer path {
                stroke: rgba(52, 47, 42, 0.14) !important;
              }
              [data-testid="stPlotlyChart"] .zerolinelayer path {
                stroke: rgba(52, 47, 42, 0.28) !important;
              }
              [data-testid="stPlotlyChart"] .modebar,
              [data-testid="stPlotlyChart"] .modebar-group {
                background: transparent !important;
              }
              [data-testid="stPlotlyChart"] .modebar-btn path {
                fill: #595248 !important;
              }

              /* Fallback st.metric */
              div[data-testid="stMetric"] {
                background: #efeae1;
                border: 1px solid #a89c8a;
                border-radius: 12px;
                padding: 14px 16px;
              }
              div[data-testid="stMetricValue"] {
                color: #342f2a !important;
              }
              div[data-testid="stMetricLabel"] p {
                color: #595248 !important;
              }

              /* Dropdown (Selectbox & Multiselect) */
              [data-testid="stSelectbox"] > div,
              [data-testid="stSelectbox"] > div > div,
              [data-testid="stSelectbox"] > div > div > div,
              [data-testid="stMultiSelect"] > div,
              [data-testid="stMultiSelect"] > div > div,
              [data-testid="stMultiSelect"] > div > div > div {
                background-color: #f4f0e8 !important;
                color: #342f2a !important;
              }
              [data-testid="stSelectbox"] > div > div,
              [data-testid="stMultiSelect"] > div > div {
                border: 1px solid #a89c8a !important;
                border-radius: 8px !important;
              }
              [data-testid="stSelectbox"] input,
              [data-testid="stMultiSelect"] input,
              [data-testid="stSelectbox"] span,
              [data-testid="stMultiSelect"] span {
                color: #342f2a !important;
              }
              [data-testid="stSelectbox"] [data-baseweb="select"] svg,
              [data-testid="stMultiSelect"] [data-baseweb="select"] svg {
                color: #595248 !important;
                fill: #595248 !important;
              }
              [data-testid="stWidgetLabel"],
              [data-testid="stWidgetLabel"] * {
                background-color: transparent !important;
              }
              [data-testid="stMultiSelect"] span[role="button"],
              [data-testid="stMultiSelect"] [data-baseweb="tag"] {
                background-color: #d9d0c3 !important;
                border: 1px solid #a89c8a !important;
                color: #342f2a !important;
              }

              /* Kotak Input Teks, Angka, Tanggal, Textarea */
              [data-testid="stTextInputRootElement"],
              [data-testid="stTextInputRootElement"] > div,
              [data-testid="stTextInput"] > div > div,
              [data-testid="stNumberInput"] > div > div,
              [data-testid="stDateInput"] > div > div,
              [data-testid="stTextArea"] > div > div,
              .stTextInput input,
              .stNumberInput input,
              .stDateInput input,
              .stTextArea textarea {
                background-color: #f4f0e8 !important;
                border-color: #a89c8a !important;
                color: #342f2a !important;
              }
              [data-testid="stTextInputRootElement"] {
                border: 1px solid #a89c8a !important;
                border-radius: 8px !important;
              }
              .stTextInput input::placeholder,
              .stTextArea textarea::placeholder {
                color: #6e665b !important;
              }

              /* Menu Popup Dropdown */
              [data-testid="stSelectboxVirtualDropdown"],
              [data-testid="stSelectboxVirtualDropdown"] ul,
              [data-testid="stSelectboxVirtualDropdown"] li,
              [role="listbox"],
              [role="listbox"] > div,
              [role="listbox"] ul,
              [role="listbox"] li,
              [role="option"],
              [role="menu"],
              [role="menuitem"] {
                background-color: #f4f0e8 !important;
                color: #342f2a !important;
              }
              [data-testid="stSelectboxVirtualDropdown"],
              [role="listbox"],
              [role="menu"] {
                border: 1px solid #a89c8a !important;
                border-radius: 8px !important;
                box-shadow: 0 4px 12px rgba(52, 47, 42, 0.14) !important;
              }
              [role="option"]:hover,
              [role="option"][aria-selected="true"],
              [role="menuitem"]:hover,
              [data-testid="stSelectboxVirtualDropdown"] li:hover {
                background-color: #dfd7ca !important;
                color: #0e7490 !important;
              }

              /* Toggle, Checkbox & Radio Button */
              [data-testid="stCheckbox"] label[data-baseweb="checkbox"] > div:first-of-type {
                background-color: #bfb5a6 !important;
                border: 1px solid #8f8474 !important;
                transition: background-color 0.28s ease, border-color 0.28s ease !important;
              }
              [data-testid="stCheckbox"] label[data-baseweb="checkbox"] > div:first-of-type > div {
                background-color: #fbf9f5 !important;
                box-shadow: 0 1px 3px rgba(52, 47, 42, 0.24) !important;
                transition: transform 0.28s ease !important;
              }
              [data-testid="stCheckbox"] label[data-baseweb="checkbox"]:has(input:checked) > div:first-of-type {
                background-color: #0e7490 !important;
                border-color: #0e7490 !important;
              }
              [data-testid="stRadio"] label[data-baseweb="radio"] > div:first-of-type {
                background-color: #f4f0e8 !important;
                border: 2px solid #8f8474 !important;
              }
              [data-testid="stRadio"] label[data-baseweb="radio"]:has(input:checked) > div:first-of-type {
                background-color: #0e7490 !important;
                border-color: #0e7490 !important;
              }

              /* Alert Box (st.info / st.warning / st.success / st.error) */
              [data-testid="stAlert"] {
                background-color: #e4ddd2 !important;
                border: 1px solid #a89c8a !important;
                color: #342f2a !important;
              }
              [data-testid="stAlert"] p,
              [data-testid="stAlert"] div {
                color: #342f2a !important;
              }

              /* Tabs: transparan tanpa kotak latar */
              [data-testid="stTabs"] [role="tablist"],
              [data-testid="stTabs"] [role="tablist"] > div:not([data-baseweb="tab-highlight"]),
              [data-testid="stTabs"] button[role="tab"],
              [role="tablist"] button[role="tab"] {
                background: transparent !important;
                background-color: transparent !important;
                box-shadow: none !important;
              }
              [data-testid="stTabs"] button[role="tab"],
              [data-testid="stTabs"] button[role="tab"] *,
              [role="tablist"] button[role="tab"],
              [role="tablist"] button[role="tab"] * {
                color: #5c554b !important;
                opacity: 1 !important;
              }
              [data-testid="stTabs"] button[role="tab"]:hover,
              [data-testid="stTabs"] button[role="tab"]:hover *,
              [role="tablist"] button[role="tab"]:hover * {
                color: #2e2a25 !important;
              }
              [data-testid="stTabs"] button[role="tab"][aria-selected="true"],
              [data-testid="stTabs"] button[role="tab"][aria-selected="true"] *,
              [role="tablist"] button[role="tab"][aria-selected="true"] * {
                color: #0e7490 !important;
                font-weight: 700 !important;
              }
              [data-testid="stTabs"] [role="tablist"] {
                border-bottom: 1px solid #a89c8a !important;
              }
              [data-testid="stTabs"] [data-baseweb="tab-border"] {
                background-color: #a89c8a !important;
              }
              [data-testid="stTabs"] [data-baseweb="tab-highlight"] {
                background-color: #0e7490 !important;
              }

              /* Segmented Control (filter chips di halaman detail) */
              [data-testid="stButtonGroup"] button {
                background-color: #f4f0e8 !important;
                border: 1px solid #a89c8a !important;
                color: #342f2a !important;
                transition: background-color 0.2s ease, color 0.2s ease !important;
              }
              [data-testid="stButtonGroup"] button * {
                color: #342f2a !important;
              }
              [data-testid="stButtonGroup"] button[data-testid*="active" i],
              [data-testid="stButtonGroup"] button[kind="segmented_controlActive"],
              [data-testid="stButtonGroup"] button[aria-pressed="true"],
              [data-testid="stButtonGroup"] button[aria-checked="true"],
              [data-testid="stButtonGroup"] button[aria-selected="true"] {
                background-color: #0e7490 !important;
                border-color: #0e7490 !important;
                color: #ffffff !important;
              }
              [data-testid="stButtonGroup"] button[data-testid*="active" i] *,
              [data-testid="stButtonGroup"] button[kind="segmented_controlActive"] *,
              [data-testid="stButtonGroup"] button[aria-pressed="true"] *,
              [data-testid="stButtonGroup"] button[aria-checked="true"] *,
              [data-testid="stButtonGroup"] button[aria-selected="true"] * {
                color: #ffffff !important;
              }

              /* Buttons & Page Links */
              button[data-testid="stBaseButton-primary"],
              button[kind="primary"] {
                background-color: #0e7490 !important;
                border: 1px solid #0e7490 !important;
                color: #ffffff !important;
              }
              button[data-testid="stBaseButton-primary"] *,
              button[kind="primary"] * {
                color: #ffffff !important;
              }

              button[data-testid="stBaseButton-secondary"],
              button[kind="secondary"],
              [data-testid="stPageLink-NavLink"] {
                background-color: #f4f0e8 !important;
                border: 1px solid #a89c8a !important;
                color: #342f2a !important;
              }
              button[data-testid="stBaseButton-secondary"] *,
              button[kind="secondary"] *,
              [data-testid="stPageLink-NavLink"] * {
                color: #342f2a !important;
              }

              /* Tombol Link (contoh: Baca Artikel -> di News Intelligence): soft dark charcoal */
              [data-testid="stLinkButton"] a,
              a[data-testid^="stBaseLinkButton"] {
                background-color: #524d46 !important;
                border: 1px solid #45403a !important;
                color: #f7f4ee !important;
                border-radius: 8px !important;
                transition: background-color 0.2s ease, border-color 0.2s ease !important;
              }
              [data-testid="stLinkButton"] a:hover,
              a[data-testid^="stBaseLinkButton"]:hover {
                background-color: #3f3b35 !important;
                border-color: #342f2a !important;
              }
              [data-testid="stLinkButton"] a *,
              a[data-testid^="stBaseLinkButton"] * {
                color: #f7f4ee !important;
              }

              /* Dialog / Modal Popup AI (menimpa semua lapisan kontainer dalam stDialog) */
              [data-testid="stDialog"] [role="dialog"],
              [data-testid="stDialog"] [role="dialog"] > div,
              [data-testid="stDialog"] [role="dialog"] > div > div,
              [data-baseweb="modal"] [role="dialog"],
              [data-baseweb="modal"] [role="dialog"] > div,
              div[role="dialog"],
              div[role="dialog"] > div {
                background-color: #efeae1 !important;
                color: #342f2a !important;
              }
              [data-testid="stDialog"] [role="dialog"],
              div[role="dialog"] {
                border: 1px solid #a89c8a !important;
                border-radius: 12px !important;
                box-shadow: 0 12px 32px rgba(46, 42, 37, 0.24) !important;
              }
              [data-testid="stDialog"] [role="dialog"] p,
              [data-testid="stDialog"] [role="dialog"] li,
              [data-testid="stDialog"] [role="dialog"] span,
              [data-testid="stDialog"] [role="dialog"] h1,
              [data-testid="stDialog"] [role="dialog"] h2,
              [data-testid="stDialog"] [role="dialog"] h3,
              [data-testid="stDialog"] [role="dialog"] h4,
              [data-testid="stDialog"] [role="dialog"] strong,
              [data-testid="stDialog"] [role="dialog"] em,
              div[role="dialog"] p,
              div[role="dialog"] li,
              div[role="dialog"] h1,
              div[role="dialog"] h2,
              div[role="dialog"] h3,
              div[role="dialog"] h4 {
                color: #342f2a !important;
              }
              [data-testid="stDialog"] button[aria-label="Close"],
              div[role="dialog"] button[aria-label="Close"] {
                background-color: transparent !important;
                border: none !important;
                color: #342f2a !important;
              }
              [data-testid="stDialog"] button[aria-label="Close"] svg path:not([fill="none"]),
              div[role="dialog"] button[aria-label="Close"] svg path:not([fill="none"]) {
                fill: #342f2a !important;
              }
              [data-testid="stDialog"] [data-testid="stAlert"],
              div[role="dialog"] [data-testid="stAlert"] {
                background-color: #e4ddd2 !important;
                border: 1px solid #a89c8a !important;
              }
              [data-testid="stDialog"] button[data-testid="stBaseButton-primary"],
              [data-testid="stDialog"] button[kind="primary"],
              div[role="dialog"] button[kind="primary"] {
                background-color: #0e7490 !important;
                border-color: #0e7490 !important;
                color: #ffffff !important;
              }
              [data-testid="stDialog"] button[data-testid="stBaseButton-primary"] *,
              [data-testid="stDialog"] button[kind="primary"] *,
              div[role="dialog"] button[kind="primary"] * {
                color: #ffffff !important;
              }
              [data-testid="stDialog"] button[data-testid="stBaseButton-secondary"],
              [data-testid="stDialog"] button[kind="secondary"],
              div[role="dialog"] button[kind="secondary"] {
                background-color: #f4f0e8 !important;
                border: 1px solid #a89c8a !important;
                color: #342f2a !important;
              }
              [data-testid="stDialog"] button[data-testid="stBaseButton-secondary"] *,
              [data-testid="stDialog"] button[kind="secondary"] *,
              div[role="dialog"] button[kind="secondary"] * {
                color: #342f2a !important;
              }

              hr {
                border-color: rgba(52, 47, 42, 0.22) !important;
              }
            </style>
            """,
            unsafe_allow_html=True,
        )
    else:
        st.markdown(
            """
            <style>
              :root {
                --sg-text: #ecf7ff;
                --sg-subtext: #cbd5e1;
                --sg-muted: #9eb0c7;
                --sg-surface: rgba(16, 25, 52, 0.88);
                --sg-surface-alt: rgba(16, 25, 52, 0.55);
                --sg-border: rgba(148, 163, 184, 0.24);
                --sg-divider: rgba(148, 163, 184, 0.20);
                --sg-accent: #37f3ff;
                --sg-chip-bg: rgba(55, 243, 255, 0.10);
                --sg-chip-border: rgba(55, 243, 255, 0.28);
                --sg-chip-txt: #8ef7ff;
              }

              .stApp,
              [data-testid="stHeader"],
              [data-testid="stSidebar"] {
                transition: background 0.32s ease, background-color 0.32s ease,
                  color 0.24s ease, border-color 0.24s ease;
              }

              .stApp {
                color: #ecf7ff;
                background: linear-gradient(145deg, #060914 0%, #080d1d 52%, #090817 100%);
              }
              [data-testid="stHeader"] { background: rgba(5, 9, 22, .72); }
              [data-testid="stSidebar"] {
                background: linear-gradient(180deg, rgba(10, 17, 37, .98), rgba(15, 11, 35, .97));
                border-right: 1px solid rgba(55, 243, 255, .24);
              }
              [data-testid="stSidebar"] [data-testid="stCheckbox"] {
                background: rgba(16, 25, 52, 0.72);
                border: 1px solid rgba(55, 243, 255, 0.26);
                border-radius: 10px;
                padding: 9px 12px;
              }
              [data-testid="stSidebar"] [data-testid="stCheckbox"] label {
                width: 100%;
                justify-content: space-between;
              }
              [data-testid="stSidebar"] [data-testid="stCheckbox"] p {
                font-weight: 700 !important;
                color: #ecf7ff !important;
              }
              [data-testid="stSidebar"] [data-testid="stCheckbox"] label[data-baseweb="checkbox"] > div:first-of-type {
                background-color: #223052 !important;
                border: 1px solid rgba(55, 243, 255, 0.38) !important;
                transition: background-color 0.28s ease !important;
              }
              [data-testid="stSidebar"] [data-testid="stCheckbox"] label[data-baseweb="checkbox"] > div:first-of-type > div {
                background-color: #ecf7ff !important;
                transition: transform 0.28s ease !important;
              }
              .hero-title {
                font-size: clamp(1.5rem, 2.6vw, 2.15rem);
                font-weight: 800;
                letter-spacing: -0.02em;
                color: #ffffff;
                text-shadow: 0 0 22px rgba(55, 243, 255, .16);
                margin-bottom: 0.25rem;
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


def render_section_subtitle(description: str, tags: list[str] | None = None) -> None:
    """Subjudul terang dengan pill badge sumber data yang adaptif Dark & Light Mode."""
    chips_html = ""
    if tags:
        chips_html = "".join(
            '<span style="display:inline-block;background:var(--sg-chip-bg);'
            'border:1px solid var(--sg-chip-border);color:var(--sg-chip-txt);'
            'font-size:0.72rem;font-weight:700;padding:2px 9px;border-radius:999px;'
            'margin-right:6px;">'
            f"{html.escape(tag)}</span>"
            for tag in tags
        )
    block_html = (
        '<div style="display:flex;flex-wrap:wrap;align-items:center;gap:8px 10px;'
        'margin:-4px 0 14px 0;">'
        f'<span style="color:var(--sg-subtext);font-size:0.90rem;line-height:1.45;">'
        f"{html.escape(description)}</span>"
        f"{f'<div>{chips_html}</div>' if chips_html else ''}"
        "</div>"
    )
    st.markdown(block_html, unsafe_allow_html=True)


def render_page_header(
    title: str,
    subtitle: str,
    tags: list[str] | None = None,
) -> None:
    """Header standar di bagian atas setiap halaman (adaptif Dark & Light Mode)."""
    st.markdown(
        f'<div class="hero-title">{html.escape(title)}</div>',
        unsafe_allow_html=True,
    )
    render_section_subtitle(subtitle, tags=tags)
    st.markdown(
        '<hr style="border:none;border-top:1px solid var(--sg-divider);margin:0 0 16px 0;">',
        unsafe_allow_html=True,
    )


def render_kpi_card(
    title: str,
    value: str,
    badge: str,
    accent: str = "cyan",
    subnote: str = "",
    horizontal: bool = False,
    tooltip: str = "",
) -> None:
    """Kartu KPI berwarna semantik & bold yang otomatis menyesuaikan Dark / Warm Light Mode."""
    if is_light_mode():
        palettes = {
            "cyan": {
                "border": "rgba(14, 116, 144, 0.50)",
                "bg": "linear-gradient(145deg, rgba(14,116,144,0.12) 0%, #efeae1 78%)",
                "val": "#0e7490",
                "badge_bg": "rgba(14, 116, 144, 0.15)",
                "badge_txt": "#155e75",
            },
            "green": {
                "border": "rgba(4, 120, 87, 0.50)",
                "bg": "linear-gradient(145deg, rgba(16,185,129,0.12) 0%, #efeae1 78%)",
                "val": "#047857",
                "badge_bg": "rgba(4, 120, 87, 0.15)",
                "badge_txt": "#065f46",
            },
            "red": {
                "border": "rgba(185, 28, 28, 0.48)",
                "bg": "linear-gradient(145deg, rgba(220,38,38,0.11) 0%, #efeae1 78%)",
                "val": "#b91c1c",
                "badge_bg": "rgba(185, 28, 28, 0.14)",
                "badge_txt": "#991b1b",
            },
            "amber": {
                "border": "rgba(180, 83, 9, 0.50)",
                "bg": "linear-gradient(145deg, rgba(217,119,6,0.13) 0%, #efeae1 78%)",
                "val": "#b45309",
                "badge_bg": "rgba(180, 83, 9, 0.15)",
                "badge_txt": "#78350f",
            },
            "slate": {
                "border": "#a89c8a",
                "bg": "linear-gradient(145deg, #e4ddd2 0%, #efeae1 78%)",
                "val": "#342f2a",
                "badge_bg": "rgba(89, 82, 72, 0.14)",
                "badge_txt": "#595248",
            },
        }
        title_color = "#595248"
        subnote_color = "#595248"
        shadow = "box-shadow:0 1px 4px rgba(52,47,42,0.08);"
    else:
        palettes = {
            "cyan": {
                "border": "rgba(55, 243, 255, 0.40)",
                "bg": "linear-gradient(145deg, rgba(55,243,255,0.11) 0%, rgba(16,25,52,0.88) 78%)",
                "val": "#67f5ff",
                "badge_bg": "rgba(55, 243, 255, 0.14)",
                "badge_txt": "#8ef7ff",
            },
            "green": {
                "border": "rgba(22, 184, 135, 0.45)",
                "bg": "linear-gradient(145deg, rgba(22,184,135,0.13) 0%, rgba(16,25,52,0.88) 78%)",
                "val": "#34e8b4",
                "badge_bg": "rgba(22, 184, 135, 0.16)",
                "badge_txt": "#6ef3cb",
            },
            "red": {
                "border": "rgba(239, 91, 102, 0.48)",
                "bg": "linear-gradient(145deg, rgba(239,91,102,0.13) 0%, rgba(16,25,52,0.88) 78%)",
                "val": "#ff7b85",
                "badge_bg": "rgba(239, 91, 102, 0.16)",
                "badge_txt": "#ffa3aa",
            },
            "amber": {
                "border": "rgba(238, 216, 21, 0.42)",
                "bg": "linear-gradient(145deg, rgba(238,216,21,0.11) 0%, rgba(16,25,52,0.88) 78%)",
                "val": "#f6e05e",
                "badge_bg": "rgba(238, 216, 21, 0.14)",
                "badge_txt": "#faec94",
            },
            "slate": {
                "border": "rgba(148, 163, 184, 0.32)",
                "bg": "linear-gradient(145deg, rgba(148,163,184,0.08) 0%, rgba(16,25,52,0.88) 78%)",
                "val": "#e2e8f0",
                "badge_bg": "rgba(148, 163, 184, 0.14)",
                "badge_txt": "#cbd5e1",
            },
        }
        title_color = "#a9bdd6"
        subnote_color = "#cbd5e1"
        shadow = ""

    p = palettes.get(accent, palettes["cyan"])
    title_attr = f' title="{html.escape(tooltip)}"' if tooltip else ""

    if horizontal:
        sub_html = (
            f"<div style='color:{subnote_color};font-size:0.82rem;margin-top:6px;'>"
            f"{html.escape(subnote)}</div>"
            if subnote
            else ""
        )
        card_html = (
            f'<div{title_attr} style="background:{p["bg"]};border:1px solid {p["border"]};'
            f'border-radius:12px;padding:16px 20px;margin-bottom:0;display:flex;'
            f'align-items:center;justify-content:space-between;gap:16px;height:116px;'
            f'box-sizing:border-box;{shadow}">'
            f"<div>"
            f'<div style="color:{title_color};font-size:0.75rem;font-weight:700;'
            f'letter-spacing:0.04em;text-transform:uppercase;">{html.escape(title)}</div>'
            f'<div style="color:{p["val"]};font-size:1.80rem;font-weight:800;'
            f'line-height:1.18;margin-top:6px;">{html.escape(value)}</div>'
            f"</div>"
            f'<div style="text-align:right;">'
            f'<span style="display:inline-block;background:{p["badge_bg"]};'
            f'color:{p["badge_txt"]};font-size:0.78rem;font-weight:700;'
            f'padding:4px 10px;border-radius:999px;white-space:nowrap;">'
            f"{html.escape(badge)}</span>"
            f"{sub_html}"
            f"</div>"
            f"</div>"
        )
    else:
        val_size = "1.46rem" if len(value) > 15 else "1.68rem"
        card_html = (
            f'<div{title_attr} style="background:{p["bg"]};border:1px solid {p["border"]};'
            f'border-radius:12px;padding:14px 16px;margin-bottom:0;height:118px;display:flex;'
            f'flex-direction:column;justify-content:space-between;box-sizing:border-box;{shadow}">'
            f'<div style="color:{title_color};font-size:0.74rem;font-weight:700;'
            f'letter-spacing:0.04em;text-transform:uppercase;">{html.escape(title)}</div>'
            f'<div style="color:{p["val"]};font-size:{val_size};font-weight:800;'
            f'line-height:1.18;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">'
            f"{html.escape(value)}</div>"
            f'<div><span style="display:inline-block;background:{p["badge_bg"]};'
            f'color:{p["badge_txt"]};font-size:0.75rem;font-weight:700;'
            f'padding:3px 9px;border-radius:999px;max-width:100%;white-space:nowrap;'
            f'overflow:hidden;text-overflow:ellipsis;">{html.escape(badge)}</span></div>'
            f"</div>"
        )
    st.markdown(card_html, unsafe_allow_html=True)


def apply_plotly_theme(
    fig: Any,
    title: str = "",
    transparent_plot: bool = False,
) -> Any:
    """Sesuaikan warna teks, grid, dan background Plotly terhadap Dark / Warm Light Mode."""
    if is_light_mode():
        font_color = "#342f2a"
        grid_color = "rgba(52, 47, 42, 0.14)"
        plot_bg = "rgba(0,0,0,0)" if transparent_plot else "#efeae1"
        hover_bg = "#f4f0e8"
        hover_border = "#a89c8a"
    else:
        font_color = "#ecf7ff"
        grid_color = "rgba(157, 168, 191, 0.14)"
        plot_bg = "rgba(0,0,0,0)" if transparent_plot else "rgba(16, 25, 52, 0.35)"
        hover_bg = "#0f172a"
        hover_border = "rgba(55, 243, 255, 0.35)"

    layout_kwargs: dict[str, Any] = {
        "paper_bgcolor": "rgba(0,0,0,0)",
        "plot_bgcolor": plot_bg,
        "font": dict(color=font_color),
        "hoverlabel": dict(
            bgcolor=hover_bg,
            bordercolor=hover_border,
            font=dict(color=font_color),
        ),
    }
    if title:
        layout_kwargs["title"] = dict(text=title, font=dict(color=font_color))

    fig.update_layout(**layout_kwargs)
    fig.update_xaxes(gridcolor=grid_color, tickfont=dict(color=font_color), title_font=dict(color=font_color))
    fig.update_yaxes(gridcolor=grid_color, tickfont=dict(color=font_color), title_font=dict(color=font_color))
    return fig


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