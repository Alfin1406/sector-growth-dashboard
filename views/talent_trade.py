import streamlit as st
import hashlib
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go

from utils.ui import apply_plotly_theme, is_light_mode, render_page_header
from utils.db import fetch_cached_dataframe


# =========================================================
# KONFIGURASI
# =========================================================

COLORS = {
    "blue": "#4285C5",
    "cyan": "#12B8E8",
    "green": "#16B887",
    "purple": "#8B7CF6",
    "gray": "#718096",
}

# Tinggi seragam untuk semua tabel (header + 5 baris) agar ketiga kolom sejajar.
TABLE_HEIGHT = 213

# Coba-coba: True = kartu KPI diberi strip warna tipis di sisi kiri
# (biru = Job Portals, cyan = Career Pages, ungu = Perdagangan).
KPI_ACCENT = False


def get_theme():
    """Palet warna halaman ini, mengikuti Dark / Warm Light Mode dari utils.ui."""
    if is_light_mode():
        return {
            # Kartu KPI netral
            "card_bg": "linear-gradient(145deg,#e4ddd2 0%,#efeae1 100%)",
            "card_border": "#a89c8a",
            "card_shadow": "0 1px 4px rgba(52,47,42,.08)",
            "label": "#595248",
            "value": "#342f2a",
            "note": "#595248",
            # Kartu KPI surplus (hijau) / defisit (merah)
            # Light mode: kartu neraca dibuat netral seperti kartu lain
            # (tanda +/- dan keterangan Surplus/Defisit sudah cukup jelas).
            "pos_bg": "linear-gradient(145deg,#e4ddd2 0%,#efeae1 100%)",
            "pos_border": "#a89c8a",
            "pos_shadow": "0 1px 4px rgba(52,47,42,.08)",
            "pos_value": "#342f2a",
            "neg_bg": "linear-gradient(145deg,#e4ddd2 0%,#efeae1 100%)",
            "neg_border": "#a89c8a",
            "neg_shadow": "0 1px 4px rgba(52,47,42,.08)",
            "neg_value": "#342f2a",
            # Header sub-tab netral (tanpa warna aksen)
            "sub_bg": "linear-gradient(145deg,#e4ddd2 0%,#efeae1 100%)",
            "sub_border": "#a89c8a",
            "sub_text": "#342f2a",
            "sub_shadow": "0 1px 4px rgba(52,47,42,.08)",
            # Ikon panah dropdown
            "dropdown_icon": "#1f1b17",
            # Teks & tabel
            "caption": "#595248",
            "panel_title": "#342f2a",
            "table_border": "#a89c8a",
            "chart_border": "rgba(168,156,138,.55)",
            "chart_grid": "rgba(52,47,42,.22)",
            "chart_template": "plotly_white",
        }
    return {
        "card_bg": "linear-gradient(145deg,#17243a 0%,#101a2b 100%)",
        "card_border": "rgba(125,155,195,.30)",
        "card_shadow": "0 3px 12px rgba(0,0,0,.18)",
        "label": "#aab8cc",
        "value": "#f4f7fb",
        "note": "#aab8cc",
        # Kartu neraca netral, seragam dengan Light mode.
        "pos_bg": "linear-gradient(145deg,#17243a 0%,#101a2b 100%)",
        "pos_border": "rgba(125,155,195,.30)",
        "pos_shadow": "0 3px 12px rgba(0,0,0,.18)",
        "pos_value": "#f4f7fb",
        "neg_bg": "linear-gradient(145deg,#17243a 0%,#101a2b 100%)",
        "neg_border": "rgba(125,155,195,.30)",
        "neg_shadow": "0 3px 12px rgba(0,0,0,.18)",
        "neg_value": "#f4f7fb",
        "sub_bg": "linear-gradient(135deg,#302b5f 0%,#25234d 100%)",
        "sub_border": "rgba(139,124,246,.42)",
        "sub_text": "#f7f6ff",
        "sub_shadow": "0 3px 10px rgba(0,0,0,.18)",
        "caption": "#9aa9bd",
        "panel_title": "#ecf7ff",
        "table_border": "rgba(130,150,180,.18)",
        "chart_border": "rgba(125,155,195,.22)",
        "chart_grid": "rgba(157,168,191,.30)",
        "chart_template": "plotly_dark",
        "dropdown_icon": "#ecf7ff",
    }


def inject_page_css():
    """CSS khusus halaman. Dipanggil di render() agar ikut berganti saat tema diubah
    (CSS di level modul hanya ter-render sekali saat modul pertama kali di-import)."""
    t = get_theme()
    dropdown_css = ""
    if is_light_mode():
        # Panah hitam buatan sendiri (ikon bawaan pudar di Light mode).
        chevron = (
            # Tanda < dan > di-encode agar tidak dibaca sebagai tag HTML oleh Markdown.
            "url(\"data:image/svg+xml;utf8,%3Csvg xmlns='http://www.w3.org/2000/svg' "
            "viewBox='0 0 24 24' fill='none' stroke='%231f1b17' stroke-width='2.6' "
            "stroke-linecap='round' stroke-linejoin='round'%3E"
            "%3Cpolyline points='6 9 12 15 18 9'/%3E%3C/svg%3E\")"
        )
        # Ditempel di wadah stSelectbox (pasti ada di semua versi Streamlit).
        # Kotak kecil berwarna sama dengan dropdown menutupi panah bawaan
        # yang pudar, lalu panah hitam digambar di atasnya.
        dropdown_css = f"""
        [data-testid="stSelectbox"] {{
            position: relative;
        }}
        [data-testid="stSelectbox"]::after {{
            content: "";
            position: absolute;
            right: 7px;
            bottom: 7px;
            width: 26px;
            height: 26px;
            border-radius: 6px;
            background-color: #f4f0e8;
            background-image: {chevron};
            background-repeat: no-repeat;
            background-position: center;
            background-size: 16px 16px;
            pointer-events: none;
            z-index: 5;
        }}
        """
    st.markdown(
        f"""
        <style>
        .block-container {{
            max-width: 100%;
            padding-top: 3rem;
            padding-bottom: 2rem;
        }}
        .panel-title {{
            color: {t["panel_title"]};
            font-size: 15px;
            font-weight: 700;
            margin: 12px 0 7px 0;
            min-height: 23px;
        }}
        .module-caption {{
            color: {t["caption"]};
            font-size: 12px;
            min-height: 38px;
            margin-bottom: 10px;
        }}
        div[data-testid="stHorizontalBlock"] {{
            align-items: stretch;
        }}
        div[data-testid="stDataFrame"] {{
            border: 1px solid {t["table_border"]};
            border-radius: 8px;
            overflow: hidden;
            width: 100% !important;
            box-sizing: border-box;
        }}
        /* Gridline: menimpa warna grid global dari ui.py yang terlalu pudar */
        .stApp [data-testid="stPlotlyChart"] .gridlayer path {{
            stroke: {t["chart_grid"]} !important;
        }}
        /* Garis pembatas samar di sekeliling setiap grafik */
        [data-testid="stPlotlyChart"] {{
            border: 1px solid {t["chart_border"]};
            border-radius: 10px;
            overflow: hidden;
            box-sizing: border-box;
        }}
        {dropdown_css}
        </style>
        """.replace("\n\n", "\n"),
        unsafe_allow_html=True,
    )


# =========================================================
# FUNGSI BANTU
# =========================================================

def load_data(query):
    try:
        df = fetch_cached_dataframe(query)
        return df if isinstance(df, pd.DataFrame) else pd.DataFrame()
    except Exception as exc:
        st.error(f"Gagal mengambil data database: {exc}")
        return pd.DataFrame()


def get_options(df, column):
    if df.empty or column not in df.columns:
        return []
    values = (
        df[column]
        .dropna()
        .astype(str)
        .str.strip()
    )
    return sorted(values[values.ne("")].unique().tolist())


def format_int(value):
    return f"{int(value):,}".replace(",", ".")


def format_usd_billion(value):
    if pd.isna(value):
        return "-"
    return f"{value / 1_000_000_000:,.2f}".replace(",", "_").replace(".", ",").replace("_", ".")


def metric_card(label, value, note, value_color=None, status=None, accent=None):
    """Kartu KPI adaptif Dark / Light; status surplus/defisit mendapat aksen hijau/merah."""
    t = get_theme()
    if status == "positive":
        accent_bg, border_color, glow = t["pos_bg"], t["pos_border"], t["pos_shadow"]
        default_value_color = t["pos_value"]
    elif status == "negative":
        accent_bg, border_color, glow = t["neg_bg"], t["neg_border"], t["neg_shadow"]
        default_value_color = t["neg_value"]
    else:
        accent_bg, border_color, glow = t["card_bg"], t["card_border"], t["card_shadow"]
        default_value_color = t["value"]
    value_color = value_color or default_value_color
    left_border = (
        f"border-left:4px solid {accent};" if (KPI_ACCENT and accent) else ""
    )

    # HTML dirakit tanpa baris kosong/indentasi agar Markdown tidak
    # menganggapnya sebagai blok kode.
    card_html = (
        f'<div style="width:100%;min-height:112px;height:112px;box-sizing:border-box;'
        f'display:flex;flex-direction:column;justify-content:flex-start;'
        f'padding:12px 11px 10px;margin:0 0 8px 0;overflow:hidden;'
        f'background:{accent_bg};border:1px solid {border_color};border-radius:10px;'
        f'{left_border}box-shadow:{glow};">'
        f'<div style="color:{t["label"]};font-size:9px;font-weight:800;letter-spacing:.35px;'
        f'line-height:1.25;min-height:24px;text-transform:uppercase;">{label}</div>'
        f'<div style="color:{value_color};font-size:clamp(27px,2.2vw,36px);font-weight:800;'
        f'line-height:1.05;white-space:nowrap;text-overflow:ellipsis;overflow:hidden;">{value}</div>'
        f'<div style="color:{t["note"]};font-size:10px;line-height:1.25;margin-top:6px;'
        f'white-space:normal;overflow-wrap:anywhere;">{note}</div>'
        f'</div>'
    )
    st.markdown(card_html, unsafe_allow_html=True)


def subtab_header(label):
    """Penanda sub-tab di atas tiap kolom (ungu gelap di Dark, teal lembut di Light)."""
    t = get_theme()
    st.markdown(
        f"""
        <div style="
            width:100%; box-sizing:border-box; min-height:44px;
            display:flex; align-items:center; justify-content:center;
            padding:10px 8px; margin:0 0 13px 0;
            color:{t["sub_text"]}; font-size:13px; font-weight:800; text-align:center;
            background:{t["sub_bg"]};
            border:1px solid {t["sub_border"]}; border-radius:9px;
            box-shadow:{t["sub_shadow"]};
        ">{label}</div>
        """,
        unsafe_allow_html=True,
    )


def style_chart(fig, height=250):
    t = get_theme()
    fig.update_layout(
        template=t["chart_template"],
        height=height,
        margin=dict(l=8, r=18, t=25, b=8),
        font=dict(size=10),
        legend=dict(
            orientation="h",
            yanchor="bottom",
            y=1.02,
            xanchor="center",
            x=0.5,
            font=dict(size=10),
            bgcolor="rgba(0,0,0,0)",
        ),
    )
    # Warna font, grid, hover & background disamakan dengan halaman lain.
    apply_plotly_theme(fig, transparent_plot=True)
    # Garis bantu putus-putus yang samar di kedua sumbu.
    grid = dict(showgrid=True, gridcolor=t["chart_grid"], gridwidth=1, griddash="dot", zeroline=False)
    fig.update_xaxes(**grid)
    fig.update_yaxes(**grid)
    return fig


def show_table(df, height=TABLE_HEIGHT, column_config=None):
    st.dataframe(
        df,
        hide_index=True,
        column_config=column_config,
        width="stretch",
        height=height,
    )


# =========================================================
# QUERY SILVER VIEW
# =========================================================

@st.cache_data(ttl=300, show_spinner=False)
def get_job_data():
    return load_data("""
        SELECT source, job_title, company, sector, location,
               employment_type, published_date, closing_date
        FROM public.silver_arza_job_portals
        WHERE company IS NOT NULL AND TRIM(company) <> ''
    """)


@st.cache_data(ttl=300, show_spinner=False)
def get_career_data():
    return load_data("""
        SELECT source, job_title, company, sector, location,
               status_clean, deadline, date_posted
        FROM public.silver_arza_career_pages
    """)


@st.cache_data(ttl=300, show_spinner=False)
def get_monthly_data():
    return load_data("""
        SELECT periode_date, tahun, bulan, nilai_ekspor_usd,
               nilai_impor_usd, total_perdagangan_usd,
               neraca_perdagangan_usd
        FROM public.silver_arza_bps_exim_monthly
        ORDER BY periode_date
    """)


@st.cache_data(ttl=300, show_spinner=False)
def get_hs2_data():
    return load_data("""
        SELECT periode_date, tahun, bulan, kode_hs, deskripsi_hs,
               nilai_ekspor_usd, nilai_impor_usd, total_perdagangan_usd
        FROM public.silver_arza_bps_exim_hs2
    """)



# =========================================================
# AI INSIGHT - SESSION CACHE (TANPA MENGUBAH utils/ai.py)
# =========================================================

@st.dialog("✨ AI Insight — Talent & Trade Activity", width="large")
def show_talent_trade_ai(cache_key: str, prompt: str):
    """
    Generate hanya jika hasil untuk prompt ini belum tersimpan.
    Jika tombol ditekan lagi dengan data/filter yang sama,
    hasil dari session_state langsung ditampilkan tanpa memanggil Gemini.
    """
    session_key = f"talent_trade_ai_{cache_key}"
    cached_text = st.session_state.get(session_key)

    if cached_text is None:
        try:
            from utils.ai import generate_ai_summary

            with st.spinner("✨ Menyusun AI Insight..."):
                cached_text = generate_ai_summary(prompt)

            if not cached_text or not str(cached_text).strip():
                st.error("AI tidak menghasilkan analisis. Silakan coba kembali.")
                return

            cached_text = str(cached_text).strip()
            st.session_state[session_key] = cached_text

        except Exception as exc:
            st.error(f"Gagal membuat AI Insight: {exc}")
            st.info("Silakan coba generate kembali.")
            return

    st.markdown(cached_text)
    st.divider()
    st.caption(
        "Hasil disimpan selama sesi dashboard. "
        "Jika data dan filter tidak berubah, hasil ini digunakan kembali."
    )

    st.download_button(
        label="📥 Unduh AI Insight (.md)",
        data=cached_text,
        file_name="ai_insight_talent_trade.md",
        mime="text/markdown",
        width="stretch",
        key=f"download_talent_trade_{cache_key[:16]}",
    )


# =========================================================
# HALAMAN UTAMA
# =========================================================

def render():
    inject_page_css()
    render_page_header(
        "Talent & Trade Activity",
        "Pantau kebutuhan tenaga kerja, aktivitas rekrutmen perusahaan, "
        "serta perkembangan ekspor-impor dan komoditas perdagangan Indonesia.",
    )

    jobs = get_job_data()
    careers = get_career_data()
    monthly = get_monthly_data()
    hs2 = get_hs2_data()

    if jobs.empty and careers.empty and monthly.empty and hs2.empty:
        st.warning(
            "Data Talent & Trade Activity belum tersedia. "
            "Periksa koneksi database dan Silver Layer."
        )
        return

    # -----------------------------------------------------
    # WIREFRAME: HEADER SUB-TAB PALING ATAS, FILTER DI BAWAHNYA
    # Tiga modul tetap berdampingan seperti rancangan PPT.
    # -----------------------------------------------------

    col_job, col_career, col_trade = st.columns([1, 1, 1], gap="large")

    with col_job:
        subtab_header("Sub-tab 1: Job Portals")
        filter_job_1, filter_job_2 = st.columns(2, gap="small")
        with filter_job_1:
            sector_options = ["Semua"] + get_options(jobs, "sector")
            selected_sector = st.selectbox(
                "Sektor", sector_options, key="talent_job_sector"
            )
        with filter_job_2:
            source_options = ["Semua"] + get_options(jobs, "source")
            selected_source = st.selectbox(
                "Sumber Data", source_options, key="talent_job_source"
            )

    with col_career:
        subtab_header("Sub-tab 2: Career Pages")
        filter_career_1, filter_career_2 = st.columns(2, gap="small")
        with filter_career_1:
            company_options = ["Semua"] + get_options(careers, "company")
            selected_company = st.selectbox(
                "Perusahaan", company_options, key="talent_career_company"
            )
        with filter_career_2:
            selected_status = st.selectbox(
                "Status", ["OPEN", "CLOSED", "UNKNOWN"],
                index=0, key="talent_career_status"
            )

    with col_trade:
        subtab_header("Sub-tab 3: Bea Cukai (BPS Impor–Ekspor)")
        filter_trade_1, filter_trade_2 = st.columns(2, gap="small")
        with filter_trade_1:
            if not monthly.empty and "periode_date" in monthly.columns:
                monthly["periode_date"] = pd.to_datetime(
                    monthly["periode_date"], errors="coerce"
                )
                period_options = (
                    monthly["periode_date"].dropna().sort_values()
                    .dt.strftime("%Y-%m-%d").unique().tolist()
                )
            else:
                period_options = []
            selected_period = st.selectbox(
                "Periode", ["Semua"] + period_options,
                index=len(period_options) if period_options else 0,
                key="talent_trade_period"
            )
        with filter_trade_2:
            hs_options = ["Semua"] + get_options(hs2, "kode_hs")
            selected_hs = st.selectbox(
                "Kode HS2", hs_options, key="talent_trade_hs"
            )

    # -----------------------------------------------------
    # TERAPKAN FILTER
    # -----------------------------------------------------

    filtered_jobs = jobs.copy()
    if not filtered_jobs.empty:
        if selected_sector != "Semua":
            filtered_jobs = filtered_jobs[
                filtered_jobs["sector"].fillna("").astype(str).str.strip() == selected_sector
            ]
        if selected_source != "Semua":
            filtered_jobs = filtered_jobs[
                filtered_jobs["source"].fillna("").astype(str).str.strip() == selected_source
            ]

    filtered_monthly = monthly.copy()
    if not filtered_monthly.empty and selected_period != "Semua":
        filtered_monthly = filtered_monthly[
            filtered_monthly["periode_date"].dt.strftime("%Y-%m-%d") == selected_period
        ]

    filtered_hs2 = hs2.copy()
    if not filtered_hs2.empty:
        if selected_period != "Semua":
            filtered_hs2 = filtered_hs2[
                pd.to_datetime(filtered_hs2["periode_date"], errors="coerce").dt.strftime("%Y-%m-%d")
                == selected_period
            ]
        if selected_hs != "Semua":
            filtered_hs2 = filtered_hs2[
                filtered_hs2["kode_hs"].astype(str) == selected_hs
            ]

    # -----------------------------------------------------
    # KPI
    # -----------------------------------------------------

    total_jobs = len(filtered_jobs)
    total_companies = (
        filtered_jobs["company"].dropna().astype(str).str.strip().replace("", pd.NA).nunique()
        if not filtered_jobs.empty else 0
    )

    # Satukan seluruh label sektor kosong/tidak valid agar tidak dianggap
    # sebagai sektor teratas. Jumlahnya tetap tampil di grafik sebagai
    # "Tidak dicantumkan", sesuai profiling Bronze pada wireframe.
    if not filtered_jobs.empty:
        sector_clean = filtered_jobs["sector"].fillna("").astype(str).str.strip()
        sector_lower = sector_clean.str.lower()
        # Nilai placeholder dari berbagai sumber tidak boleh dianggap sebagai sektor.
        missing_sector_pattern = (
            r"^(?:|nan|none|null|n/?a|unknown|other|tidak diketahui|"
            r"tidak dicantumkan.*|tidak ditampilkan.*|belum diisi.*|"
            r"belum tersedia.*|lowongan perusahaan.*|sektor tidak.*|"
            r"not specified.*|not available.*|-)$/"
        ).rstrip("/")
        is_missing_sector = sector_lower.str.match(missing_sector_pattern, na=False)
        # Antisipasi teks penjelasan yang mengandung frasa placeholder di tengah nilai.
        is_missing_sector |= sector_lower.str.contains(
            r"tidak dicantumkan|tidak ditampilkan|lowongan perusahaan|"
            r"sektor tidak tersedia|not specified|not available",
            regex=True, na=False,
        )
        sector_clean = sector_clean.mask(is_missing_sector, "Tidak dicantumkan")
        sector_counts = sector_clean.value_counts()
    else:
        sector_counts = pd.Series(dtype=int)

    populated_sector_counts = sector_counts.drop(
        labels=["Tidak dicantumkan"], errors="ignore"
    )
    top_sector = str(populated_sector_counts.index[0]) if not populated_sector_counts.empty else "-"
    top_sector_count = int(populated_sector_counts.iloc[0]) if not populated_sector_counts.empty else 0
    if len(top_sector) > 22:
        top_sector = top_sector[:19] + "..."

    # Career Pages: KPI mengikuti pilihan perusahaan, tetapi total data dan
    # distribusi status tetap menghitung seluruh status (OPEN/CLOSED/UNKNOWN).
    # Filter Status dipakai untuk tabel agar KPI "Lowongan OPEN" tetap berarti
    # jumlah lowongan aktif, bukan berubah menjadi hitungan CLOSED/UNKNOWN.
    career_all = careers.copy()
    if not career_all.empty:
        career_all["status_clean"] = (
            career_all["status_clean"]
            .fillna("UNKNOWN").astype(str).str.strip().str.upper()
        )
        # Pastikan hanya ada tiga kategori status yang digunakan dashboard.
        career_all.loc[
            ~career_all["status_clean"].isin(["OPEN", "CLOSED", "UNKNOWN"]),
            "status_clean"
        ] = "UNKNOWN"
        career_all["company"] = (
            career_all["company"].fillna("").astype(str).str.strip()
        )
        career_all.loc[
            career_all["status_clean"].isin(["", "NAN", "NONE", "NULL"]),
            "status_clean"
        ] = "UNKNOWN"

    career_scope = career_all.copy()
    if not career_scope.empty and selected_company != "Semua":
        career_scope = career_scope[
            career_scope["company"] == selected_company
        ]

    open_count = (
        int((career_scope["status_clean"] == "OPEN").sum())
        if not career_scope.empty else 0
    )
    active_companies = (
        career_scope.loc[
            (career_scope["status_clean"] == "OPEN")
            & career_scope["company"].ne(""),
            "company"
        ].nunique()
        if not career_scope.empty else 0
    )
    total_career = len(career_scope)

    export_value = (
        pd.to_numeric(filtered_monthly["nilai_ekspor_usd"], errors="coerce").fillna(0).sum()
        if not filtered_monthly.empty else 0
    )
    import_value = (
        pd.to_numeric(filtered_monthly["nilai_impor_usd"], errors="coerce").fillna(0).sum()
        if not filtered_monthly.empty else 0
    )
    trade_balance = export_value - import_value
    total_trade = export_value + import_value

    # -----------------------------------------------------
    # KONTEN: KPI, GRAFIK, DAN TABEL DI BAWAH FILTER
    # -----------------------------------------------------

    # 1. JOB PORTALS
    with col_job:
        st.markdown(
            '<div class="module-caption">Gambaran kebutuhan tenaga kerja dan perusahaan yang merekrut.</div>',
            unsafe_allow_html=True,
        )

        m1, m2, m3 = st.columns(3, gap="small")
        with m1:
            metric_card("Total Lowongan", format_int(total_jobs), "Data Job Portals", accent=COLORS["blue"])
        with m2:
            metric_card("Perusahaan Perekrut", format_int(total_companies), "Perusahaan unik", accent=COLORS["blue"])
        with m3:
            metric_card("Sektor Teratas", format_int(top_sector_count), top_sector or "Belum tersedia", accent=COLORS["blue"])

        st.markdown('<div class="panel-title">Distribusi Lowongan per Sektor</div>', unsafe_allow_html=True)
        if not sector_counts.empty:
            sector_df = (
                sector_counts.rename_axis("Sektor")
                .reset_index(name="Jumlah")
                .sort_values("Jumlah", ascending=True)
                .tail(8)
            )
            fig_sector = px.bar(
                sector_df, x="Jumlah", y="Sektor", orientation="h",
                text="Jumlah", color_discrete_sequence=[COLORS["blue"]],
            )
            fig_sector.update_traces(texttemplate="%{x:,.0f}", textposition="outside", cliponaxis=False)
            fig_sector.update_layout(showlegend=False, xaxis_title="", yaxis_title="")
            st.plotly_chart(style_chart(fig_sector, 255), width="stretch")
        else:
            st.info("Belum ada data distribusi sektor.")

        st.markdown('<div class="panel-title">Top 5 Perusahaan Perekrut</div>', unsafe_allow_html=True)
        if not filtered_jobs.empty:
            top_companies = (
                filtered_jobs.groupby("company").size()
                .reset_index(name="Jumlah Lowongan")
                .sort_values("Jumlah Lowongan", ascending=False)
                .head(5)
                .rename(columns={"company": "Perusahaan"})
            )
            show_table(top_companies)
        else:
            st.info("Tidak ada data perusahaan.")

    # 2. CAREER PAGES
    with col_career:
        st.markdown(
            '<div class="module-caption">Status lowongan resmi dari halaman karier perusahaan.</div>',
            unsafe_allow_html=True,
        )

        m1, m2, m3 = st.columns(3, gap="small")
        with m1:
            metric_card("Lowongan OPEN", format_int(open_count), "Aktif, tanpa UNKNOWN", accent=COLORS["cyan"])
        with m2:
            metric_card("Perusahaan Aktif", format_int(active_companies), "Memiliki lowongan OPEN", accent=COLORS["cyan"])
        with m3:
            metric_card("Total Data", format_int(total_career), "Semua status", accent=COLORS["cyan"])

        st.markdown('<div class="panel-title">Distribusi Status Lowongan</div>', unsafe_allow_html=True)

        if not career_all.empty:
            status_counts = (
                career_scope["status_clean"].value_counts()
                .reindex(["OPEN", "CLOSED", "UNKNOWN"], fill_value=0)
                .rename_axis("Status").reset_index(name="Jumlah")
            )
            fig_status = px.bar(
                status_counts, x="Jumlah", y="Status", orientation="h",
                text="Jumlah", color="Status",
                color_discrete_map={
                    "OPEN": COLORS["green"],
                    "CLOSED": COLORS["gray"],
                    "UNKNOWN": COLORS["cyan"],
                },
            )
            fig_status.update_traces(textposition="outside", cliponaxis=False)
            fig_status.update_layout(
                showlegend=False, xaxis_title="", yaxis_title="",
                yaxis=dict(categoryorder="array", categoryarray=["UNKNOWN", "CLOSED", "OPEN"]),
            )
            st.plotly_chart(style_chart(fig_status, 255), width="stretch")
        else:
            st.info("Belum ada data Career Pages.")

        # Dropdown Status memfilter tabel, bukan KPI dan grafik distribusi.
        status_label = selected_status
        st.markdown(
            f'<div class="panel-title">Perusahaan dengan Lowongan {status_label}</div>',
            unsafe_allow_html=True
        )

        selected_status_df = (
            career_scope[career_scope["status_clean"] == selected_status].copy()
            if not career_scope.empty else pd.DataFrame()
        )

        if not selected_status_df.empty:
            status_table = (
                selected_status_df.groupby("company").size()
                .reset_index(name=f"Lowongan {status_label}")
                .sort_values(f"Lowongan {status_label}", ascending=False)
                .rename(columns={"company": "Perusahaan"})
            )
            show_table(status_table)
        else:
            st.info(f"Tidak ada lowongan {status_label}.")

    # 3. TRADE ACTIVITY
    with col_trade:
        st.markdown(
            '<div class="module-caption">Perkembangan ekspor-impor dan komoditas berdasarkan HS2.</div>',
            unsafe_allow_html=True,
        )

        balance_label = "Surplus" if trade_balance > 0 else (
            "Defisit" if trade_balance < 0 else "Seimbang"
        )
        m1, m2, m3 = st.columns(3, gap="small")
        with m1:
            metric_card("Total Perdagangan", format_usd_billion(total_trade), "USD Miliar", accent=COLORS["purple"])
        with m2:
            metric_card("Ekspor", format_usd_billion(export_value), "USD Miliar", accent=COLORS["purple"])
        with m3:
            metric_card(
                "Neraca Perdagangan",
                ("+" if trade_balance > 0 else "") + format_usd_billion(trade_balance),
                balance_label,
                status=(
                    "positive" if trade_balance > 0
                    else ("negative" if trade_balance < 0 else None)
                ),
                accent=COLORS["purple"],
            )

        if not monthly.empty:
            trend_dates = pd.to_datetime(monthly["periode_date"], errors="coerce").dropna()
            if not trend_dates.empty:
                trend_label = f"{trend_dates.min():%b %Y}–{trend_dates.max():%b %Y}"
            else:
                trend_label = "Periode tersedia"
        else:
            trend_label = "Periode tersedia"
        st.markdown(
            f'<div class="panel-title">Tren Ekspor vs Impor ({trend_label})</div>',
            unsafe_allow_html=True,
        )

        if not monthly.empty:
            trend = monthly.copy()
            trend["periode_date"] = pd.to_datetime(trend["periode_date"], errors="coerce")
            trend = trend.dropna(subset=["periode_date"]).sort_values("periode_date")
            if not trend.empty:
                trend["Periode"] = trend["periode_date"].dt.strftime("%b")
                trend["Ekspor"] = trend["nilai_ekspor_usd"] / 1_000_000_000
                trend["Impor"] = trend["nilai_impor_usd"] / 1_000_000_000
                fig_trade = go.Figure()
                fig_trade.add_trace(go.Scatter(
                    x=trend["Periode"], y=trend["Ekspor"], name="Ekspor",
                    mode="lines+markers", line=dict(color=COLORS["purple"], width=2.5),
                    marker=dict(size=6),
                ))
                fig_trade.add_trace(go.Scatter(
                    x=trend["Periode"], y=trend["Impor"], name="Impor",
                    mode="lines+markers", line=dict(color=COLORS["green"], width=2.5),
                    marker=dict(size=6),
                ))
                fig_trade.update_layout(xaxis_title="Periode", yaxis_title="USD Miliar", hovermode="x unified")
                st.plotly_chart(style_chart(fig_trade, 255), width="stretch")
            else:
                st.info("Data tren perdagangan tidak tersedia.")
        else:
            st.info("Data ekspor-impor bulanan belum tersedia.")

        st.markdown('<div class="panel-title">Komoditas HS2 (Top 5)</div>', unsafe_allow_html=True)
        if not filtered_hs2.empty:
            hs_table = (
                filtered_hs2.sort_values("nilai_ekspor_usd", ascending=False)
                .head(5)[[
                    "kode_hs", "deskripsi_hs",
                    "nilai_ekspor_usd", "nilai_impor_usd"
                ]].copy()
            )
            # Satuan juta agar komoditas bernilai kecil tidak tampil sebagai 0.
            hs_table["Ekspor (USD Juta)"] = (
                pd.to_numeric(hs_table.pop("nilai_ekspor_usd"), errors="coerce") / 1_000_000
            ).round(2)
            hs_table["Impor (USD Juta)"] = (
                pd.to_numeric(hs_table.pop("nilai_impor_usd"), errors="coerce") / 1_000_000
            ).round(2)
            hs_table = hs_table.rename(columns={
                "kode_hs": "HS2",
                "deskripsi_hs": "Komoditas",
            })
            hs_table = hs_table[
                ["HS2", "Komoditas", "Ekspor (USD Juta)", "Impor (USD Juta)"]
            ]
            show_table(
                hs_table,
                column_config={
                    "Ekspor (USD Juta)": st.column_config.NumberColumn(format="localized"),
                    "Impor (USD Juta)": st.column_config.NumberColumn(format="localized"),
                },
            )
        else:
            st.info("Data komoditas HS2 tidak tersedia untuk filter ini.")

    # -----------------------------------------------------
    # AI INSIGHT — PROMPT RINGKAS + CACHE BERDASARKAN DATA
    # -----------------------------------------------------

    st.markdown('<div style="height:28px;"></div>', unsafe_allow_html=True)
    st.subheader("✨ AI Insight")
    st.caption("Analisis singkat dari data yang sedang difilter.")

    # Kirim hanya angka ringkasan, bukan seluruh isi dataframe.
    # Prompt yang lebih pendek membantu mengurangi waktu dan token generasi.
    ai_prompt = f"""
Bertindak sebagai analis bisnis. Buat AI Insight ringkas dalam bahasa Indonesia
berdasarkan DATA AKTUAL berikut. Jangan menambah atau mengarang angka.

JOB PORTALS:
Total lowongan: {total_jobs}
Perusahaan perekrut: {total_companies}
Sektor teratas: {top_sector} ({top_sector_count} lowongan)

CAREER PAGES:
Lowongan OPEN: {open_count}
Perusahaan aktif: {active_companies}
Total data: {total_career}

PERDAGANGAN:
Ekspor: USD {export_value:,.0f}
Impor: USD {import_value:,.0f}
Total perdagangan: USD {total_trade:,.0f}
Neraca: USD {trade_balance:,.0f} ({balance_label})

Susun maksimal 3 bagian:
1. Kondisi pasar tenaga kerja dan rekrutmen (2-3 poin).
2. Kondisi ekspor-impor (2-3 poin).
3. Tiga insight/peluang bisnis yang spesifik dan relevan.

Maksimal 250 kata. Gunakan heading dan bullet singkat.
Jika data tidak cukup untuk kesimpulan tertentu, nyatakan keterbatasannya.
"""

    # Prompt berisi angka ringkasan dan filter aktif. Hash prompt cukup
    # untuk membedakan hasil AI antar kombinasi data/filter.
    current_ai_key = hashlib.sha256(
        ai_prompt.encode("utf-8")
    ).hexdigest()

    current_session_key = f"talent_trade_ai_{current_ai_key}"

    if st.button(
        "✨ Generate AI Insight",
        type="primary",
        width="stretch",
        key="talent_trade_generate_ai",
    ):
        show_talent_trade_ai(current_ai_key, ai_prompt)

    # Hasil dengan prompt yang sama bisa dibuka kembali tanpa memanggil Gemini.
    if current_session_key in st.session_state:
        st.success("AI Insight untuk data dan filter ini sudah tersedia.")
        if st.button(
            "Lihat AI Insight tersimpan",
            width="stretch",
            key="talent_trade_view_cached_ai",
        ):
            show_talent_trade_ai(current_ai_key, ai_prompt)

    previous_key = st.session_state.get("talent_trade_ai_last_key")
    if previous_key and previous_key != current_ai_key:
        st.caption(
            "Data atau filter berubah. Generate akan membuat analisis "
            "baru untuk kombinasi tersebut."
        )

    st.session_state["talent_trade_ai_last_key"] = current_ai_key   