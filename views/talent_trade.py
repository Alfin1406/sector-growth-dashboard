import streamlit as st
import hashlib
import html
import re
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

# Jumlah baris tabel & tinggi grafik pasangannya agar kiri-kanan sejajar.
TOP_HS = 10
TREND_HEIGHT = 330
TOP_COMPANIES = 15
TOP_SECTORS = 10
ROW_PX = 35


def table_height(rows):
    """Tinggi st.dataframe untuk header + n baris."""
    return ROW_PX * (rows + 1) + 3


MISSING_SECTOR = "Tidak dicantumkan"
UNCLASSIFIED_INDUSTRY = "Tidak Terklasifikasi"

# Normalisasi kolom `sector` Career Pages (sudah berisi sektor industri).
CAREER_SECTOR_ALIASES = {
    "perbankan": "Perbankan & Jasa Keuangan",
    "keuangan": "Perbankan & Jasa Keuangan",
    "manufaktur/kemasan": "Industri Pengolahan",
    "manufaktur": "Industri Pengolahan",
    "manufacturing": "Industri Pengolahan",
    "banking": "Perbankan & Jasa Keuangan",
}

NERACA_INFO = (
    "Neraca perdagangan = nilai ekspor dikurangi nilai impor pada periode terpilih. "
    "Positif (surplus) berarti ekspor lebih besar dari impor; negatif (defisit) "
    "berarti impor lebih besar. Angka besar dalam miliar US$, angka di bawahnya nilai penuh dalam US$ (sumber: BPS)."
)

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
        .block-container,
        [data-testid="stMainBlockContainer"] {{
            max-width: 100%;
            padding-top: 4.5rem !important;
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
    # Error sengaja TIDAK ditangkap di sini. Fungsi ini dipanggil dari fungsi
    # ber-@st.cache_data; jika error ditangkap dan dikembalikan tabel kosong,
    # hasil kosong itu ikut di-cache (5 menit) walau koneksi sudah pulih.
    # Error ditangani di render() lewat load_all_data().
    df = fetch_cached_dataframe(query)
    return df if isinstance(df, pd.DataFrame) else pd.DataFrame()


def load_all_data():
    """Ambil keempat dataset. Kembalikan None jika koneksi database gagal."""
    try:
        return get_job_data(), get_career_data(), get_monthly_data(), get_hs2_data()
    except Exception as exc:
        message = str(exc)
        if "timeout" in message.lower() or "connection" in message.lower():
            st.error(
                "Tidak dapat terhubung ke database (koneksi ke Neon timeout). "
                "Periksa koneksi internet/VPN, lalu klik **Coba lagi**."
            )
        else:
            st.error(f"Gagal mengambil data database: {exc}")
        with st.expander("Detail error"):
            st.code(message)
        if st.button("🔄 Coba lagi", key="talent_trade_retry_db"):
            st.rerun()
        return None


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


def format_usd_full(value, signed=False):
    """Nilai dolar AS lengkap seperti di web BPS, contoh: US$ 27.834.430.953,48."""
    if pd.isna(value):
        return "-"
    sign = ""
    if value < 0:
        sign = "−"
    elif signed and value > 0:
        sign = "+"
    text = f"{abs(value):,.2f}".replace(",", "_").replace(".", ",").replace("_", ".")
    return f"US$ {sign}{text}"


def format_usd_billion(value):
    if pd.isna(value):
        return "-"
    return f"{value / 1_000_000_000:,.2f}".replace(",", "_").replace(".", ",").replace("_", ".")


def metric_card(label, value, note, value_color=None, status=None, accent=None, tooltip=None, note_size=10):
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
    title_attr = f' title="{html.escape(tooltip)}"' if tooltip else ""
    info_icon = (
        '<span style="margin-left:4px;cursor:help;font-size:11px;">&#9432;</span>'
        if tooltip else ""
    )
    card_html = (
        f'<div{title_attr} style="width:100%;min-height:112px;height:112px;box-sizing:border-box;'
        f'display:flex;flex-direction:column;justify-content:flex-start;'
        f'padding:12px 11px 10px;margin:0 0 8px 0;overflow:hidden;'
        f'background:{accent_bg};border:1px solid {border_color};border-radius:10px;'
        f'{left_border}box-shadow:{glow};">'
        f'<div style="color:{t["label"]};font-size:9px;font-weight:800;letter-spacing:.35px;'
        f'line-height:1.25;min-height:24px;text-transform:uppercase;">{label}{info_icon}</div>'
        f'<div style="color:{value_color};font-size:clamp(27px,2.2vw,36px);font-weight:800;'
        f'line-height:1.05;white-space:nowrap;text-overflow:ellipsis;overflow:hidden;">{value}</div>'
        f'<div style="color:{t["note"]};font-size:{note_size}px;font-weight:{600 if note_size > 10 else 400};line-height:1.25;margin-top:6px;'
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
        # Format angka Indonesia di sumbu & hover: koma desimal, titik ribuan.
        separators=",.",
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
        SELECT source, job_title, company, sector, job_category, location,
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
                # Batasi panjang jawaban (prompt meminta maks. 250 kata) agar Gemini
                # selesai sebelum batas waktu 25 detik di utils/ai.py (default 1.200 token).
                cached_text = generate_ai_summary(prompt, max_output_tokens=700)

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
# PENGOLAHAN DATA
# =========================================================

def clean_sector(series):
    """Satukan label sektor kosong/placeholder menjadi 'Tidak dicantumkan'."""
    sector = series.fillna("").astype(str).str.strip()
    lower = sector.str.lower()
    missing_pattern = (
        r"^(?:|nan|none|null|n/?a|unknown|other|tidak diketahui|"
        r"tidak dicantumkan.*|tidak ditampilkan.*|belum diisi.*|"
        r"belum tersedia.*|lowongan perusahaan.*|sektor tidak.*|"
        r"not specified.*|not available.*|other\s*/\s*unclassified|unclassified|-)$"
    )
    is_missing = lower.str.match(missing_pattern, na=False)
    is_missing |= lower.str.contains(
        r"tidak dicantumkan|tidak ditampilkan|lowongan perusahaan|"
        r"sektor tidak tersedia|not specified|not available",
        regex=True, na=False,
    )
    return sector.mask(is_missing, MISSING_SECTOR)


# Aturan kategori pekerjaan — SAMA dengan scraper Jobnesia & Magenta
# (pipelines/jobs/...). Dipakai untuk lowongan Career Pages, karena kolom
# `sector` di Career Pages berisi sektor INDUSTRI perusahaan (Perbankan,
# Manufaktur/Kemasan), bukan kategori pekerjaan.
# Tambahan khusus dashboard (belum ada di scraper): "AI", "business officer",
# "kepala seksi/regu/shift", "slitting", "printing" — umum di Career Pages.
JOB_CATEGORY_RULES = [
    (
        "Human Resources",
        [
            r"human resources?", r"hrd?", r"hrbp", r"recruit\w*",
            r"rekrutmen", r"talent acquisition", r"personalia",
            r"sdm", r"people development", r"corporate culture",
            r"budaya perusahaan",
        ],
    ),
    (
        "Information Technology",
        [
            # "IT" hanya dihitung jika ditulis huruf besar, agar kata
            # bahasa Inggris "it" di deskripsi tidak terbaca sebagai IT.
            r"(?-i:IT)", r"(?-i:AI)", r"it support", r"information technology",
            r"teknologi informasi", r"data (?:analyst|engineer|scientist)",
            r"business intelligence", r"software", r"programmer",
            r"developer", r"web", r"full ?stack", r"front ?end",
            r"back ?end", r"devops", r"system analyst", r"network",
            r"jaringan", r"cyber security", r"database", r"ui ?/? ?ux",
            r"informatika", r"sistem informasi",
        ],
    ),
    (
        "Financial Services",
        [
            r"accounting", r"accountant", r"akuntan\w*", r"finance",
            r"keuangan", r"pajak", r"perpajakan", r"tax", r"auditor",
            r"audit", r"treasury", r"investasi", r"bookkeeper",
            r"kasir", r"cashier",
        ],
    ),
    (
        "Sales & Marketing",
        [
            r"sales", r"marketing", r"pemasaran", r"telesales",
            r"telemarketing", r"business development",
            r"account executive", r"relationship (?:officer|manager)",
            r"business officer",
            r"so[cs]ial media", r"content creator", r"brand",
            r"canvasser", r"spg", r"spb",
        ],
    ),
    (
        "Education",
        [
            r"guru", r"teacher", r"dosen", r"lecturer", r"tutor",
            r"pengajar", r"kepala sekolah",
        ],
    ),
    (
        "Hospitality & Tourism",
        [
            r"hotel", r"resort", r"spa", r"beauty", r"waiter",
            r"waitress", r"housekeeping", r"chef", r"cook", r"barista",
            r"pramusaji", r"front office", r"receptionist", r"f&b",
        ],
    ),
    (
        "Healthcare",
        [
            r"dokter", r"doctor", r"perawat", r"keperawatan", r"nurse",
            r"ners", r"bidan", r"kebidanan", r"apoteker", r"farmasi",
            r"pharmacist", r"medis", r"medical", r"mcu", r"terapis",
            r"therapist",
        ],
    ),
    (
        "Design & Creative",
        [
            r"designer", r"desain\w*", r"illustrator", r"video editor",
            r"photographer", r"fotografer", r"multimedia", r"editor",
        ],
    ),
    (
        "Legal",
        [
            r"legal", r"lawyer", r"hukum", r"compliance", r"paralegal",
            r"notaris",
        ],
    ),
    (
        "Engineering",
        [
            r"engineer\w*", r"teknisi", r"technician", r"maintenance",
            r"mekanik", r"electrical", r"mechanical", r"drafter",
            r"quality (?:control|assurance)", r"qc", r"qa",
            r"teknik \w+", r"perkapalan",
        ],
    ),
    (
        "Logistics & Supply Chain",
        [
            r"logisti\w*", r"warehouse", r"gudang", r"supply chain",
            r"procurement", r"purchasing", r"pengadaan", r"inventory",
            r"driver", r"sopir", r"kurir", r"courier", r"ekspedisi",
        ],
    ),
    (
        "Administration",
        [
            r"admin\w*", r"administrasi", r"data entry", r"secretary",
            r"sekretaris", r"sekretariat", r"office assistant",
            r"document control", r"business support", r"perkantoran",
        ],
    ),
    (
        "Operations",
        [
            r"operator", r"operasional", r"operasi", r"operation\w*",
            r"produksi", r"production", r"supervisor",
            r"project (?:officer|coordinator|manager)", r"staff toko",
            r"crew", r"k3l?", r"hse", r"keselamatan",
            r"kepala (?:seksi|regu|shift)", r"slitting", r"printing",
        ],
    ),
    (
        "Management & Strategy",
        [
            r"perencanaan perusahaan", r"corporate planning",
            r"kinerja perusahaan", r"manajemen risiko", r"risk management",
            r"strategi\w*", r"strategic planning", r"management trainee",
            r"management development", r"management support",
            r"project management",
        ],
    ),
]

_JOB_CATEGORY_PATTERNS = [
    (category, re.compile(r"\b(?:" + "|".join(keywords) + r")\b", re.IGNORECASE))
    for category, keywords in JOB_CATEGORY_RULES
]


def classify_job_category(job_title):
    """Kategori pekerjaan dari judul lowongan; None jika tidak ada yang cocok."""
    text = re.sub(r"\s+", " ", str(job_title or "")).replace("_", " ")
    for category, pattern in _JOB_CATEGORY_PATTERNS:
        if pattern.search(text):
            return category
    return None


def classify_industry(company, source_sector=""):
    """
    Sektor industri mengikuti data dari pipeline:
    - Job Portals: kolom sector hasil scraper Jobnesia/Magenta.
    - Career Pages: kolom sector bawaan (Perbankan, Manufaktur/Kemasan)
      dinormalisasi ke nama sektor yang sama.
    Kosong -> "Tidak Terklasifikasi".
    """
    source_sector = str(source_sector or "").strip()
    if not source_sector or source_sector.lower() in {
        "tidak dicantumkan", "tidak terklasifikasi", "other / unclassified",
    }:
        return UNCLASSIFIED_INDUSTRY
    return CAREER_SECTOR_ALIASES.get(source_sector.lower(), source_sector)


def build_vacancies(jobs, careers):
    """Gabungkan Job Portals dan Career Pages (hanya lowongan OPEN) jadi satu tabel."""
    columns = ["source", "job_title", "company", "sector"]
    frames = []

    if not jobs.empty:
        job_part = jobs.reindex(columns=columns).copy()
        # Silver job portals: sector = sektor industri perusahaan,
        # job_category = kategori pekerjaan (sejak migrasi b3e7c1d94a52).
        job_part["industry_sector"] = jobs["sector"]
        job_part["sector"] = jobs["job_category"] if "job_category" in jobs.columns else None
        job_part["channel"] = "Job Portal"
        frames.append(job_part)

    if not careers.empty:
        status = (
            careers["status_clean"].fillna("UNKNOWN").astype(str).str.strip().str.upper()
            if "status_clean" in careers.columns
            else pd.Series("UNKNOWN", index=careers.index)
        )
        career_part = careers.loc[status == "OPEN"].reindex(columns=columns).copy()
        # Kolom `sector` Career Pages = sektor industri perusahaan. Untuk grafik
        # kategori pekerjaan, kategori diturunkan dari judul lowongan.
        career_part["industry_sector"] = career_part["sector"]
        career_part["sector"] = career_part["job_title"].map(classify_job_category)
        # Career Pages diberi satu label sumber agar mudah difilter.
        career_part["source"] = "Career Page"
        career_part["channel"] = "Career Page"
        frames.append(career_part)

    if not frames:
        return pd.DataFrame(columns=columns + ["channel", "industry_sector", "sector_clean"])

    vacancies = pd.concat(frames, ignore_index=True)
    vacancies["company"] = vacancies["company"].fillna("").astype(str).str.strip()
    vacancies = vacancies[vacancies["company"].ne("")].copy()
    vacancies["source"] = vacancies["source"].fillna("").astype(str).str.strip()
    vacancies["sector_clean"] = clean_sector(vacancies["sector"])
    if "industry_sector" not in vacancies.columns:
        vacancies["industry_sector"] = ""
    vacancies["industry_sector"] = [
        classify_industry(company, source_sector)
        for company, source_sector in zip(
            vacancies["company"], vacancies["industry_sector"].fillna("")
        )
    ]
    return vacancies


def sanitize_choice(key, options):
    """Kembalikan pilihan filter di session_state; reset ke 'Semua' bila tidak valid lagi.

    Dipakai agar AI Insight (yang tampil di atas bagian rekrutmen) bisa membaca
    filter rekrutmen sebelum selectbox-nya digambar.
    """
    value = st.session_state.get(key, "Semua")
    if value != "Semua" and value not in options:
        st.session_state[key] = "Semua"
        return "Semua"
    return value


def recruitment_stats(vacancies, industry, sector, source):
    """Filter lowongan lalu hitung angka ringkasan untuk KPI, grafik, dan AI Insight."""
    filtered = vacancies
    if not filtered.empty:
        if industry != "Semua":
            filtered = filtered[filtered["industry_sector"] == industry]
        if sector != "Semua":
            filtered = filtered[filtered["sector_clean"] == sector]
        if source != "Semua":
            filtered = filtered[filtered["source"] == source]

    industry_counts = (
        filtered["industry_sector"].value_counts() if not filtered.empty else pd.Series(dtype=int)
    )
    sector_counts = (
        filtered["sector_clean"].value_counts() if not filtered.empty else pd.Series(dtype=int)
    )
    populated_industry = industry_counts.drop(labels=[UNCLASSIFIED_INDUSTRY], errors="ignore")
    populated_sector = sector_counts.drop(labels=[MISSING_SECTOR], errors="ignore")
    return {
        "filtered": filtered,
        "total_jobs": len(filtered),
        "total_companies": filtered["company"].nunique() if not filtered.empty else 0,
        "career_open": int((filtered["channel"] == "Career Page").sum()) if not filtered.empty else 0,
        "industry_counts": populated_industry,
        "unclassified_industry": int(industry_counts.get(UNCLASSIFIED_INDUSTRY, 0)),
        "top_industry": str(populated_industry.index[0]) if not populated_industry.empty else "-",
        "top_industry_count": int(populated_industry.iloc[0]) if not populated_industry.empty else 0,
        "sector_counts": populated_sector,
        "missing_sector": int(sector_counts.get(MISSING_SECTOR, 0)),
        "top_sector": str(populated_sector.index[0]) if not populated_sector.empty else "-",
        "top_sector_count": int(populated_sector.iloc[0]) if not populated_sector.empty else 0,
    }


BULAN_ID = [
    "Januari", "Februari", "Maret", "April", "Mei", "Juni", "Juli",
    "Agustus", "September", "Oktober", "November", "Desember",
]


def period_label(value):
    """'2026-10-01' -> 'Oktober 2026'."""
    period_dt = pd.to_datetime(value, errors="coerce")
    if pd.isna(period_dt):
        return str(value)
    return f"{BULAN_ID[period_dt.month - 1]} {period_dt.year}"


def hs_label_map(hs2):
    """Kode HS2 -> label '15 — Lemak dan minyak ...' untuk dropdown."""
    if hs2.empty or "kode_hs" not in hs2.columns:
        return {}
    ref = hs2[["kode_hs", "deskripsi_hs"]].dropna(subset=["kode_hs"]).copy()
    ref["kode_hs"] = ref["kode_hs"].astype(str).str.strip()
    ref["deskripsi_hs"] = ref["deskripsi_hs"].fillna("").astype(str).str.strip()
    ref = ref.drop_duplicates("kode_hs")
    ref = ref.sort_values("kode_hs", key=lambda s: pd.to_numeric(s, errors="coerce"))
    return {
        row.kode_hs: f"{row.kode_hs} — {row.deskripsi_hs}" if row.deskripsi_hs else row.kode_hs
        for row in ref.itertuples()
    }


# =========================================================
# HALAMAN UTAMA
# =========================================================

def render():
    inject_page_css()
    render_page_header(
        "Talent & Trade Activity",
        "Pantau perkembangan ekspor-impor dan komoditas perdagangan Indonesia, "
        "serta kebutuhan tenaga kerja dan aktivitas rekrutmen perusahaan.",
    )

    loaded = load_all_data()
    if loaded is None:
        return
    jobs, careers, monthly, hs2 = loaded

    if jobs.empty and careers.empty and monthly.empty and hs2.empty:
        st.warning(
            "Data Talent & Trade Activity belum tersedia. "
            "Periksa koneksi database dan Silver Layer."
        )
        return

    if not monthly.empty and "periode_date" in monthly.columns:
        monthly = monthly.copy()
        monthly["periode_date"] = pd.to_datetime(monthly["periode_date"], errors="coerce")
    if not hs2.empty and "periode_date" in hs2.columns:
        hs2 = hs2.copy()
        hs2["periode_date"] = pd.to_datetime(hs2["periode_date"], errors="coerce")
        hs2["kode_hs"] = hs2["kode_hs"].astype(str).str.strip()

    # Fokus ke tahun data terbaru: selama data 2027 belum rilis tampil 2026,
    # begitu Januari 2027 tersedia otomatis berpindah ke 2027.
    selected_year = (
        int(monthly["periode_date"].dropna().dt.year.max())
        if not monthly.empty and "periode_date" in monthly.columns
        and monthly["periode_date"].notna().any() else None
    )

    # Data rekrutmen disiapkan lebih awal karena AI Insight (di bawah grafik tren)
    # ikut merangkum lowongan sesuai filter di bagian rekrutmen.
    vacancies = build_vacancies(jobs, careers)
    industry_options = sorted(
        s for s in vacancies["industry_sector"].unique() if s != UNCLASSIFIED_INDUSTRY
    ) if not vacancies.empty else []
    sector_options = sorted(
        s for s in vacancies["sector_clean"].unique() if s != MISSING_SECTOR
    ) if not vacancies.empty else []
    source_options = get_options(vacancies, "source")

    # =====================================================
    # BAGIAN 1 — AKTIVITAS PERDAGANGAN (BPS EKSPOR-IMPOR)
    # =====================================================

    subtab_header("Aktivitas Perdagangan — BPS Ekspor–Impor")

    # Dua filter dibagi rata selebar halaman. Semua angka dihitung dari Januari tahun terbaru.
    f_trade_1, f_trade_2 = st.columns([1, 1], gap="small")
    if selected_year is not None:
        if not monthly.empty:
            monthly = monthly[monthly["periode_date"].dt.year == selected_year]
        if not hs2.empty and "periode_date" in hs2.columns:
            hs2 = hs2[hs2["periode_date"].dt.year == selected_year]

    year_periods = (
        monthly["periode_date"].dropna().drop_duplicates().sort_values().tolist()
        if not monthly.empty else []
    )
    period_options = [p.strftime("%Y-%m-%d") for p in year_periods]
    if year_periods:
        last_month = BULAN_ID[year_periods[-1].month - 1]
        all_period_label = (
            f"Januari – {last_month} {selected_year}" if year_periods[-1].month > 1
            else f"Januari {selected_year}"
        )
        if year_periods[-1].month < 12:
            all_period_label += " (s.d. data terbaru)"
    else:
        all_period_label = "Semua periode"
    hs_labels = hs_label_map(hs2)

    with f_trade_1:
        selected_period = st.selectbox(
            "Bulan (KPI & Top Komoditas)",
            ["Semua"] + period_options,
            index=len(period_options) if period_options else 0,
            format_func=lambda p: all_period_label if p == "Semua" else period_label(p),
            # Key per tahun agar pilihan bulan direset saat data pindah ke tahun baru.
            key=f"talent_trade_period_{selected_year}",
        )
    with f_trade_2:
        selected_hs = st.selectbox(
            "Komoditas HS2 (untuk grafik tren)",
            ["Semua"] + list(hs_labels),
            format_func=lambda k: "Semua komoditas" if k == "Semua" else hs_labels.get(k, k),
            key="talent_trade_hs",
        )

    filtered_monthly = monthly
    if not monthly.empty and selected_period != "Semua":
        filtered_monthly = monthly[
            monthly["periode_date"].dt.strftime("%Y-%m-%d") == selected_period
        ]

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
    balance_label = "Surplus" if trade_balance > 0 else (
        "Defisit" if trade_balance < 0 else "Seimbang"
    )

    k1, k2, k3, k4 = st.columns(4, gap="small")
    with k1:
        metric_card("Total Perdagangan (Miliar US$)", format_usd_billion(total_trade), format_usd_full(total_trade), note_size=12)
    with k2:
        metric_card("Ekspor (Miliar US$)", format_usd_billion(export_value), format_usd_full(export_value), note_size=12)
    with k3:
        metric_card("Impor (Miliar US$)", format_usd_billion(import_value), format_usd_full(import_value), note_size=12)
    with k4:
        metric_card(
            "Neraca Perdagangan (Miliar US$)",
            ("+" if trade_balance > 0 else "") + format_usd_billion(trade_balance),
            f"{balance_label} · {format_usd_full(trade_balance, signed=True)}",
            note_size=12,
            status=(
                "positive" if trade_balance > 0
                else ("negative" if trade_balance < 0 else None)
            ),
            tooltip=NERACA_INFO,
        )

    # --- Tren ekspor vs impor (selebar halaman; total atau per komoditas HS2)
    if selected_hs == "Semua":
        trend = monthly.copy() if not monthly.empty else pd.DataFrame()
        trend_title = "Tren Ekspor vs Impor Bulanan — Semua Komoditas"
    else:
        hs_rows = hs2[hs2["kode_hs"] == selected_hs] if not hs2.empty else pd.DataFrame()
        trend = (
            hs_rows.groupby("periode_date", as_index=False)[
                ["nilai_ekspor_usd", "nilai_impor_usd"]
            ].sum()
            if not hs_rows.empty else pd.DataFrame()
        )
        trend_title = f"Tren Ekspor vs Impor Bulanan — HS {hs_labels.get(selected_hs, selected_hs)}"

    st.markdown(
        f'<div class="panel-title">{html.escape(trend_title)}</div>',
        unsafe_allow_html=True,
    )
    st.caption(f"Periode grafik: {all_period_label}")
    if selected_hs != "Semua" and not trend.empty:
        hs_months = trend["periode_date"].dropna().nunique()
        if year_periods and hs_months < len(year_periods):
            st.caption(
                f"Data komoditas ini baru tersedia {hs_months} dari {len(year_periods)} bulan; "
                "bulan lainnya terisi otomatis setelah pipeline BPS berikutnya berjalan."
            )
    if not trend.empty:
        trend = trend.dropna(subset=["periode_date"]).sort_values("periode_date")
        trend["Periode"] = trend["periode_date"].dt.strftime("%b %Y")
        trend["nilai_ekspor_usd"] = pd.to_numeric(trend["nilai_ekspor_usd"], errors="coerce")
        trend["nilai_impor_usd"] = pd.to_numeric(trend["nilai_impor_usd"], errors="coerce")
        trend["Ekspor"] = trend["nilai_ekspor_usd"] / 1_000_000_000
        trend["Impor"] = trend["nilai_impor_usd"] / 1_000_000_000
        fig_trade = go.Figure()
        fig_trade.add_trace(go.Scatter(
            x=trend["Periode"], y=trend["Ekspor"], name="Ekspor",
            mode="lines+markers", line=dict(color=COLORS["purple"], width=2.5),
            marker=dict(size=7),
            customdata=trend["nilai_ekspor_usd"],
            hovertemplate="US$ %{customdata:,.2f}<extra>Ekspor</extra>",
        ))
        fig_trade.add_trace(go.Scatter(
            x=trend["Periode"], y=trend["Impor"], name="Impor",
            mode="lines+markers", line=dict(color=COLORS["green"], width=2.5),
            marker=dict(size=7),
            customdata=trend["nilai_impor_usd"],
            hovertemplate="US$ %{customdata:,.2f}<extra>Impor</extra>",
        ))
        fig_trade.update_layout(
            xaxis_title="", yaxis_title="Miliar US$", hovermode="x unified",
        )
        st.plotly_chart(style_chart(fig_trade, TREND_HEIGHT), width="stretch")
    else:
        st.info("Data tren perdagangan tidak tersedia untuk pilihan ini.")

    # -----------------------------------------------------
    # AI INSIGHT — PROMPT RINGKAS + CACHE BERDASARKAN DATA
    # -----------------------------------------------------

    st.markdown('<div style="height:12px;"></div>', unsafe_allow_html=True)
    st.subheader("✨ AI Insight")
    st.caption(
        "Analisis singkat dari data perdagangan (filter di atas) dan rekrutmen "
        "(filter di bagian Aktivitas Rekrutmen)."
    )

    ai_industry = sanitize_choice("talent_job_industry", industry_options)
    ai_sector = sanitize_choice("talent_job_sector", sector_options)
    ai_source = sanitize_choice("talent_job_source", source_options)
    ai_stats = recruitment_stats(vacancies, ai_industry, ai_sector, ai_source)
    ai_period_text = all_period_label if selected_period == "Semua" else period_label(selected_period)

    top_industry_text = ", ".join(
        f"{name} ({int(count)})" for name, count in ai_stats["industry_counts"].head(5).items()
    ) or "-"
    top_sector_text = ", ".join(
        f"{name} ({int(count)})" for name, count in ai_stats["sector_counts"].head(5).items()
    ) or "-"
    trend_scope = "semua komoditas" if selected_hs == "Semua" else hs_labels.get(selected_hs, selected_hs)

    # Kirim hanya angka ringkasan, bukan seluruh isi dataframe.
    ai_prompt = f"""
Bertindak sebagai analis bisnis. Buat AI Insight ringkas dalam bahasa Indonesia
berdasarkan DATA AKTUAL berikut. Jangan menambah atau mengarang angka.

PERDAGANGAN (periode: {ai_period_text}):
Ekspor: USD {export_value:,.0f}
Impor: USD {import_value:,.0f}
Total perdagangan: USD {total_trade:,.0f}
Neraca: USD {trade_balance:,.0f} ({balance_label})
Komoditas pada grafik tren: {trend_scope}

REKRUTMEN (Job Portals + Career Pages OPEN; filter sektor industri: {ai_industry}, kategori pekerjaan: {ai_sector}, sumber: {ai_source}):
Total lowongan: {ai_stats['total_jobs']}
Perusahaan perekrut: {ai_stats['total_companies']}
Lowongan dari Career Pages: {ai_stats['career_open']}
Top sektor industri perusahaan yang merekrut: {top_industry_text} ({ai_stats['unclassified_industry']} lowongan sektornya belum terklasifikasi)
Top kategori pekerjaan: {top_sector_text}

Susun maksimal 3 bagian:
1. Kondisi ekspor-impor (2-3 poin).
2. Sektor industri yang paling aktif merekrut dan kategori pekerjaan yang paling dicari (2-3 poin).
3. Tiga peluang bisnis yang spesifik dan relevan.

Maksimal 250 kata. Gunakan heading dan bullet singkat.
Jika data tidak cukup untuk kesimpulan tertentu, nyatakan keterbatasannya.
"""

    # Hash prompt cukup untuk membedakan hasil AI antar kombinasi data/filter.
    current_ai_key = hashlib.sha256(ai_prompt.encode("utf-8")).hexdigest()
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

    # --- Top 10 komoditas ekspor & impor (berdampingan)
    hs_period = hs2
    if not hs2.empty and selected_period != "Semua":
        hs_period = hs2[hs2["periode_date"].dt.strftime("%Y-%m-%d") == selected_period]

    hs_sum = pd.DataFrame()
    if not hs_period.empty:
        hs_sum = (
            hs_period.assign(
                nilai_ekspor_usd=pd.to_numeric(hs_period["nilai_ekspor_usd"], errors="coerce"),
                nilai_impor_usd=pd.to_numeric(hs_period["nilai_impor_usd"], errors="coerce"),
            )
            .groupby(["kode_hs", "deskripsi_hs"], as_index=False)[
                ["nilai_ekspor_usd", "nilai_impor_usd"]
            ].sum()
        )

    period_text = all_period_label if selected_period == "Semua" else period_label(selected_period)

    def render_top_hs(value_col, kind):
        """Tabel Top N komoditas untuk ekspor atau impor, format seperti web BPS."""
        st.markdown(
            f'<div class="panel-title">Top {TOP_HS} Komoditas {kind} — {period_text}</div>',
            unsafe_allow_html=True,
        )
        if hs_sum.empty:
            st.info("Data komoditas HS2 tidak tersedia untuk periode ini.")
            return
        total = hs_sum[value_col].sum()
        top = hs_sum.sort_values(value_col, ascending=False).head(TOP_HS)
        nilai_col = f"Nilai {kind} (US$)"
        table = pd.DataFrame({
            "HS2": top["kode_hs"].values,
            "Komoditas": top["deskripsi_hs"].values,
            nilai_col: top[value_col].values,
            "Pangsa (%)": (top[value_col] / total * 100).values if total else 0.0,
        })
        # Format seperti BPS: titik ribuan, koma desimal, 2 desimal
        # (contoh 2.835.615.764,58). Nilai asli tetap angka untuk sorting.
        styled = table.style.format(
            precision=2, thousands=".", decimal=",", subset=[nilai_col, "Pangsa (%)"],
        )
        show_table(
            styled,
            height=table_height(TOP_HS),
            column_config={
                "HS2": st.column_config.TextColumn(width=48),
                "Komoditas": st.column_config.TextColumn(width=280),
                nilai_col: st.column_config.Column(width=165),
                "Pangsa (%)": st.column_config.Column(
                    "Pangsa (%) ⓘ",
                    width=95,
                    help=(
                        f"Pangsa = persentase sumbangan komoditas ini terhadap total "
                        f"{kind.lower()} Indonesia pada periode yang dipilih (total semua komoditas = 100%). "
                        f"Rumus: nilai {kind.lower()} komoditas ÷ total {kind.lower()} semua komoditas × 100. "
                        f"Contoh: pangsa 16,50% berarti dari setiap US$ 100 {kind.lower()}, "
                        f"US$ 16,50 berasal dari komoditas ini. "
                        f"Jumlah pangsa Top {TOP_HS} tidak 100% karena masih ada komoditas lain."
                    ),
                ),
            },
        )

    col_exp, col_imp = st.columns([1, 1], gap="large")
    with col_exp:
        render_top_hs("nilai_ekspor_usd", "Ekspor")
    with col_imp:
        render_top_hs("nilai_impor_usd", "Impor")

    st.markdown('<div style="height:28px;"></div>', unsafe_allow_html=True)

    # =====================================================
    # BAGIAN 2 — AKTIVITAS REKRUTMEN (JOB PORTALS + CAREER PAGES)
    # =====================================================

    subtab_header("Aktivitas Rekrutmen — Job Portals & Career Pages")

    f_job_1, f_job_2, f_job_3 = st.columns([1, 1, 1], gap="small")
    with f_job_1:
        selected_industry = st.selectbox(
            "Sektor Industri", ["Semua"] + industry_options, key="talent_job_industry"
        )
    with f_job_2:
        selected_sector = st.selectbox(
            "Kategori Pekerjaan", ["Semua"] + sector_options, key="talent_job_sector"
        )
    with f_job_3:
        selected_source = st.selectbox(
            "Sumber Data", ["Semua"] + source_options,
            key="talent_job_source",
        )

    stats = recruitment_stats(vacancies, selected_industry, selected_sector, selected_source)
    filtered_vac = stats["filtered"]
    total_jobs, total_companies, career_open = (
        stats["total_jobs"], stats["total_companies"], stats["career_open"]
    )
    top_industry, top_industry_count = stats["top_industry"], stats["top_industry_count"]
    top_sector, top_sector_count = stats["top_sector"], stats["top_sector_count"]

    def shorten(text, limit=26):
        return text if len(text) <= limit else text[: limit - 3] + "..."

    j1, j2, j3, j4 = st.columns(4, gap="small")
    with j1:
        metric_card(
            "Total Lowongan", format_int(total_jobs),
            f"{format_int(career_open)} dari Career Pages resmi",
        )
    with j2:
        metric_card("Perusahaan Perekrut", format_int(total_companies), "Perusahaan unik")
    with j3:
        metric_card(
            "Sektor Industri Teratas", format_int(top_industry_count),
            shorten(top_industry) if top_industry != "-" else "Belum tersedia",
        )
    with j4:
        metric_card(
            "Kategori Pekerjaan Teratas", format_int(top_sector_count),
            shorten(top_sector) if top_sector != "-" else "Belum tersedia",
        )

    def bar_chart(counts, label, color, height, highlight="Semua"):
        """Bar chart Top N; jika ada pilihan filter, batang terpilih disorot
        dan batang lain diredupkan (pilihan tetap tampil walau di luar Top N)."""
        top = counts.head(TOP_SECTORS)
        if highlight != "Semua" and highlight in counts.index and highlight not in top.index:
            top = pd.concat([top, counts.loc[[highlight]]])
        data = (
            top.rename_axis(label).reset_index(name="Jumlah")
            .sort_values("Jumlah", ascending=True)
        )
        if highlight != "Semua":
            bar_colors = [color if v == highlight else COLORS["gray"] for v in data[label]]
            opacity = [1.0 if v == highlight else 0.45 for v in data[label]]
        else:
            bar_colors, opacity = [color] * len(data), [1.0] * len(data)
        fig = px.bar(data, x="Jumlah", y=label, orientation="h", text="Jumlah")
        # Tebal batang dijaga konstan walau jumlah kategori sedikit.
        fig.update_traces(
            marker_color=bar_colors, marker_opacity=opacity,
            texttemplate="%{x:,.0f}", textposition="outside", cliponaxis=False,
            width=min(0.7, 0.6 * len(data) / TOP_SECTORS),
        )
        fig.update_layout(showlegend=False, xaxis_title="", yaxis_title="")
        st.plotly_chart(style_chart(fig, height), width="stretch")

    # Tiap grafik TIDAK disaring oleh filternya sendiri (cross-filter), agar
    # perbandingan antar batang tetap terlihat; pilihan filter cukup disorot.
    #  - Grafik sektor   : ikut filter Kategori Pekerjaan & Sumber Data.
    #  - Grafik kategori : ikut filter Sektor Industri & Sumber Data.
    industry_view = recruitment_stats(vacancies, "Semua", selected_sector, selected_source)
    sector_view = recruitment_stats(vacancies, selected_industry, "Semua", selected_source)

    chart_height = 390
    col_industry, col_sector = st.columns([1, 1], gap="large")

    # --- Fokus utama: distribusi per sektor industri perusahaan
    with col_industry:
        st.markdown(
            f'<div class="panel-title">Lowongan per Sektor Industri Perusahaan (Top {TOP_SECTORS})</div>',
            unsafe_allow_html=True,
        )
        if not industry_view["industry_counts"].empty:
            bar_chart(
                industry_view["industry_counts"], "Sektor", COLORS["cyan"], chart_height,
                highlight=selected_industry,
            )
        else:
            st.info("Belum ada lowongan dengan sektor industri terklasifikasi.")
        if selected_industry != "Semua":
            st.caption(f"Sektor terpilih ({selected_industry}) disorot; sektor lain tetap ditampilkan sebagai pembanding.")
        if industry_view["unclassified_industry"]:
            st.caption(
                f"{format_int(industry_view['unclassified_industry'])} lowongan dengan sektor industri "
                "belum terklasifikasi tidak ditampilkan."
            )

    # --- Pelengkap: distribusi per kategori pekerjaan (role)
    with col_sector:
        st.markdown(
            f'<div class="panel-title">Lowongan per Kategori Pekerjaan (Top {TOP_SECTORS})</div>',
            unsafe_allow_html=True,
        )
        if not sector_view["sector_counts"].empty:
            bar_chart(
                sector_view["sector_counts"], "Kategori", COLORS["blue"], chart_height,
                highlight=selected_sector,
            )
        else:
            st.info("Belum ada lowongan dengan kategori pekerjaan.")
        if selected_sector != "Semua":
            st.caption(f"Kategori terpilih ({selected_sector}) disorot; kategori lain tetap ditampilkan sebagai pembanding.")
        if sector_view["missing_sector"]:
            st.caption(
                f"{format_int(sector_view['missing_sector'])} lowongan dengan posisi yang belum "
                "terklasifikasi tidak ditampilkan."
            )

    # --- Perusahaan perekrut teratas (gabungan), lengkap dengan sektornya
    st.markdown(
        f'<div class="panel-title">Top {TOP_COMPANIES} Perusahaan Perekrut</div>',
        unsafe_allow_html=True,
    )
    if not filtered_vac.empty:
        top_companies = (
            filtered_vac.groupby("company")
            .agg(
                **{
                    "Sektor Industri": ("industry_sector", "first"),
                    "Jumlah Lowongan": ("company", "size"),
                    "Sumber": ("channel", lambda s: ", ".join(sorted(s.unique()))),
                }
            )
            .reset_index()
            .rename(columns={"company": "Perusahaan"})
            .sort_values(["Jumlah Lowongan", "Perusahaan"], ascending=[False, True])
            .head(TOP_COMPANIES)
            .reset_index(drop=True)
        )
        # Nomor urut dipakai sebagai indeks tabel agar kolomnya ramping.
        top_companies.index = pd.RangeIndex(1, len(top_companies) + 1, name="No")
        max_jobs = int(top_companies["Jumlah Lowongan"].max()) if not top_companies.empty else 1
        st.dataframe(
            top_companies,
            hide_index=False,
            width="stretch",
            height=table_height(len(top_companies)),
            column_config={
                "_index": st.column_config.NumberColumn("No", width="small"),
                "Perusahaan": st.column_config.TextColumn(width="large"),
                "Sektor Industri": st.column_config.TextColumn(width="medium"),
                "Jumlah Lowongan": st.column_config.ProgressColumn(
                    "Jumlah Lowongan", width="medium", format="%d",
                    min_value=0, max_value=max_jobs,
                ),
                "Sumber": st.column_config.TextColumn(width="small"),
            },
        )
    else:
        st.info("Tidak ada data perusahaan untuk filter ini.")