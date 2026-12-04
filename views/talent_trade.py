import streamlit as st
import hashlib
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go

from utils.ui import render_page_header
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

st.markdown(
    """
    <style>
    .block-container {
        max-width: 100%;
        padding-top: 1.2rem;
        padding-bottom: 2rem;
    }
    .metric-card {
        background: linear-gradient(145deg, #111b2d 0%, #0c1525 100%);
        border: 1px solid rgba(125, 145, 175, .24);
        border-radius: 10px;
        padding: 12px 11px 11px 11px;
        min-height: 108px;
        height: 100%;
        margin: 0 0 8px 0;
        box-shadow: 0 3px 12px rgba(0, 0, 0, .12);
        box-sizing: border-box;
    }
    .metric-label {
        color: #9eacc2;
        font-size: 10px;
        font-weight: 750;
        letter-spacing: .35px;
        text-transform: uppercase;
        min-height: 25px;
        line-height: 1.25;
        margin-bottom: 5px;
    }
    .metric-value {
        color: #f4f7fb;
        font-size: clamp(27px, 2.15vw, 36px);
        font-weight: 800;
        line-height: 1.08;
        overflow-wrap: anywhere;
    }
    .metric-help {
        color: #a8b4c7;
        font-size: 10px;
        line-height: 1.25;
        margin-top: 6px;
    }
    .subtab-header {
        background: linear-gradient(135deg, #302b5f 0%, #25234d 100%);
        border: 1px solid rgba(139, 124, 246, .35);
        border-radius: 9px;
        color: #f5f3ff;
        font-size: 14px;
        font-weight: 750;
        text-align: center;
        padding: 11px 8px;
        min-height: 43px;
        margin: 0 0 13px 0;
        box-shadow: 0 3px 10px rgba(0, 0, 0, .16);
    }
    .panel-title {
        font-size: 15px;
        font-weight: 700;
        margin: 12px 0 7px 0;
        min-height: 23px;
    }
    .module-caption {
        color: #9aa9bd;
        font-size: 12px;
        min-height: 38px;
        margin-bottom: 10px;
    }
    div[data-testid="stHorizontalBlock"] {
        align-items: stretch;
    }
    div[data-testid="stDataFrame"] {
        border: 1px solid rgba(130, 150, 180, .18);
        border-radius: 8px;
        overflow: hidden;
    }
    </style>
    """,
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


def metric_card(label, value, note, value_color="#f4f7fb", status=None):
    """Kartu KPI gelap; status surplus/defisit mendapat aksen seperti Risk Radar."""
    if status == "positive":
        border_color = "rgba(22,184,135,.62)"
        glow = "0 0 0 1px rgba(22,184,135,.12), 0 0 18px rgba(22,184,135,.16)"
        accent_bg = "linear-gradient(145deg,rgba(22,184,135,.13) 0%,rgba(16,26,43,.98) 72%)"
    elif status == "negative":
        border_color = "rgba(239,91,102,.68)"
        glow = "0 0 0 1px rgba(239,91,102,.12), 0 0 18px rgba(239,91,102,.16)"
        accent_bg = "linear-gradient(145deg,rgba(239,91,102,.14) 0%,rgba(16,26,43,.98) 72%)"
    else:
        border_color = "rgba(125,155,195,.30)"
        glow = "0 3px 12px rgba(0,0,0,.18)"
        accent_bg = "linear-gradient(145deg,#17243a 0%,#101a2b 100%)"

    st.markdown(
        f"""
        <div style="
            width:100%; min-height:112px; height:112px; box-sizing:border-box;
            display:flex; flex-direction:column; justify-content:flex-start;
            padding:12px 11px 10px; margin:0 0 8px 0; overflow:hidden;
            background:{accent_bg};
            border:1px solid {border_color}; border-radius:10px;
            box-shadow:{glow};
        ">
            <div style="color:#aab8cc;font-size:9px;font-weight:800;letter-spacing:.35px;
                        line-height:1.25;min-height:24px;text-transform:uppercase;">
                {label}
            </div>
            <div style="color:{value_color};font-size:clamp(27px,2.2vw,36px);font-weight:800;
                        line-height:1.05;white-space:nowrap;text-overflow:ellipsis;overflow:hidden;">
                {value}
            </div>
            <div style="color:#aab8cc;font-size:10px;line-height:1.25;margin-top:6px;
                        white-space:normal;overflow-wrap:anywhere;">
                {note}
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def subtab_header(label):
    """Penanda sub-tab berwarna ungu gelap, selalu tampil di atas tiap kolom."""
    st.markdown(
        f"""
        <div style="
            width:100%; box-sizing:border-box; min-height:44px;
            display:flex; align-items:center; justify-content:center;
            padding:10px 8px; margin:0 0 13px 0;
            color:#f7f6ff; font-size:13px; font-weight:800; text-align:center;
            background:linear-gradient(135deg,#302b5f 0%,#25234d 100%);
            border:1px solid rgba(139,124,246,.42); border-radius:9px;
            box-shadow:0 3px 10px rgba(0,0,0,.18);
        ">{label}</div>
        """,
        unsafe_allow_html=True,
    )


def style_chart(fig, height=250):
    fig.update_layout(
        template="plotly_dark",
        height=height,
        margin=dict(l=8, r=18, t=25, b=8),
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(color="#DCE8F7", size=10),
        legend=dict(
            orientation="h",
            yanchor="bottom",
            y=1.02,
            xanchor="center",
            x=0.5,
            font=dict(size=10),
        ),
    )
    fig.update_xaxes(gridcolor="rgba(150,160,180,.15)", zeroline=False)
    fig.update_yaxes(gridcolor="rgba(150,160,180,.10)", zeroline=False)
    return fig


def show_table(df, height=190):
    st.dataframe(
        df,
        hide_index=True,
        use_container_width=True,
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
        use_container_width=True,
        key=f"download_talent_trade_{cache_key[:16]}",
    )


# =========================================================
# HALAMAN UTAMA
# =========================================================

def render():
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

    st.divider()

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
            metric_card("Total Lowongan", format_int(total_jobs), "Data Job Portals")
        with m2:
            metric_card("Perusahaan Perekrut", format_int(total_companies), "Perusahaan unik")
        with m3:
            metric_card("Sektor Teratas", format_int(top_sector_count), top_sector or "Belum tersedia")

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
            st.plotly_chart(style_chart(fig_sector, 255), use_container_width=True)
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
            show_table(top_companies, 205)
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
            metric_card("Lowongan OPEN", format_int(open_count), "Lowongan aktif")
        with m2:
            metric_card("Perusahaan Aktif", format_int(active_companies), "Memiliki lowongan OPEN")
        with m3:
            metric_card("Total Data", format_int(total_career), "Semua status")

        st.caption("Status UNKNOWN tidak dihitung sebagai lowongan aktif.")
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
            st.plotly_chart(style_chart(fig_status, 255), use_container_width=True)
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
            show_table(
                status_table,
                min(205, 48 + len(status_table) * 38)
            )
        else:
            st.info(
                f"Tidak ada lowongan berstatus {status_label} "
                "untuk pilihan perusahaan ini."
            )

        st.caption(
            f"Tabel menampilkan perusahaan dengan lowongan berstatus {status_label}. "
            "Grafik distribusi tetap membandingkan OPEN, CLOSED, dan UNKNOWN."
        )

    # 3. TRADE ACTIVITY
    with col_trade:
        st.markdown(
            '<div class="module-caption">Perkembangan ekspor-impor dan komoditas berdasarkan HS2.</div>',
            unsafe_allow_html=True,
        )

        balance_label = "Surplus" if trade_balance > 0 else (
            "Defisit" if trade_balance < 0 else "Seimbang"
        )
        balance_color = "#16b887" if trade_balance > 0 else (
            "#ef5b66" if trade_balance < 0 else "#f4f7fb"
        )
        m1, m2, m3 = st.columns(3, gap="small")
        with m1:
            metric_card("Total Perdagangan", format_usd_billion(total_trade), "USD Miliar")
        with m2:
            metric_card("Ekspor", format_usd_billion(export_value), "USD Miliar")
        with m3:
            metric_card(
                "Neraca Perdagangan",
                ("+" if trade_balance > 0 else "") + format_usd_billion(trade_balance),
                balance_label,
                value_color=balance_color,
                status=(
                    "positive" if trade_balance > 0
                    else ("negative" if trade_balance < 0 else None)
                ),
            )

        st.caption("KPI mengikuti periode perdagangan yang dipilih.")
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
                st.plotly_chart(style_chart(fig_trade, 255), use_container_width=True)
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
            hs_table["Ekspor (USD Miliar)"] = (
                hs_table.pop("nilai_ekspor_usd") / 1_000_000_000
            ).round(2)
            hs_table["Impor (USD Miliar)"] = (
                hs_table.pop("nilai_impor_usd") / 1_000_000_000
            ).round(2)
            hs_table = hs_table.rename(columns={
                "kode_hs": "HS2",
                "deskripsi_hs": "Komoditas",
            })
            hs_table = hs_table[
                ["HS2", "Komoditas", "Ekspor (USD Miliar)", "Impor (USD Miliar)"]
            ]
            show_table(hs_table, 190)
        else:
            st.info("Data komoditas HS2 tidak tersedia untuk filter ini.")

        st.caption("Tabel menampilkan 5 komoditas teratas berdasarkan nilai ekspor.")

    # -----------------------------------------------------
    # AI INSIGHT — PROMPT RINGKAS + CACHE BERDASARKAN DATA
    # -----------------------------------------------------

    st.divider()
    st.subheader("✨ AI Insight")
    st.caption(
        "Analisis bisnis singkat dari data yang sedang difilter. "
        "Jika data dan filter tidak berubah, hasil sebelumnya digunakan kembali."
    )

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
        use_container_width=True,
        key="talent_trade_generate_ai",
    ):
        show_talent_trade_ai(current_ai_key, ai_prompt)

    # Hasil dengan prompt yang sama bisa dibuka kembali tanpa memanggil Gemini.
    if current_session_key in st.session_state:
        st.success("AI Insight untuk data dan filter ini sudah tersedia.")
        if st.button(
            "Lihat AI Insight tersimpan",
            use_container_width=True,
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
