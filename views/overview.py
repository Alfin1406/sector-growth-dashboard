from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import hashlib
import html
import importlib
import json
import re
from typing import Any

import pandas as pd
import plotly.express as px
import streamlit as st
from sqlalchemy import text
from sqlalchemy.engine import Engine

from utils.ai import generate_ai_summary
from utils.db import get_engine
from utils.ui import (
    apply_plotly_theme,
    format_id_number,
    format_pct,
    format_rp_triliun,
    is_light_mode,
    render_kpi_card,
    render_page_header,
)


# ============================================================================
# KONFIGURASI WARNA, LABEL RAMAH BISNIS & PEMETAAN SEKTOR LINTAS SUMBER
# ============================================================================
COLORS = {
    "cyan": "#37f3ff",
    "green": "#16b887",
    "red": "#ef5b66",
    "amber": "#eed815",
    "purple": "#a45cec",
    "blue": "#0ea5e9",
}

MONTH_ID = {
    1: "Jan",
    2: "Feb",
    3: "Mar",
    4: "Apr",
    5: "Mei",
    6: "Jun",
    7: "Jul",
    8: "Ags",
    9: "Sep",
    10: "Okt",
    11: "Nov",
    12: "Des",
}

SATKER_SHORT = {
    "PPDP": "Asuransi & Dana Pensiun",
    "PVML": "Pembiayaan & Pegadaian",
    "Pasar Modal": "Pasar Modal & Investasi",
    "Perbankan": "Perbankan (Bank & BPR)",
    "ITSK": "Fintech & Aset Kripto",
    "EPK": "Pelindungan Konsumen",
}

ALL_SECTORS_LABEL = "Semua Sektor (Nasional)"

MACRO_SECTOR_OPTIONS = [
    ALL_SECTORS_LABEL,
    "Konstruksi, Infrastruktur & Properti",
    "Energi, Listrik & Pertambangan",
    "Industri Pengolahan & Material Dasar",
    "Transportasi, Logistik & Teknologi",
    "Perdagangan, Konsumen & Pariwisata",
    "Pertanian, Perkebunan & Perikanan",
    "Keuangan, Kesehatan & Jasa Lainnya",
]


def _map_bi_to_macro_sector(sektor_kbli: Any) -> str:
    s = str(sektor_kbli or "").strip().lower()
    if any(k in s for k in ("konstruksi", "real estat", "real estate", "pengadaan air")):
        return "Konstruksi, Infrastruktur & Properti"
    if any(k in s for k in ("pertambangan", "penggalian", "listrik", "gas")):
        return "Energi, Listrik & Pertambangan"
    if "industri pengolahan" in s:
        return "Industri Pengolahan & Material Dasar"
    if any(k in s for k in ("transportasi", "pergudangan", "komunikasi", "informasi")):
        return "Transportasi, Logistik & Teknologi"
    if any(k in s for k in ("perdagangan", "akomodasi", "makan minum", "hotel", "restoran")):
        return "Perdagangan, Konsumen & Pariwisata"
    if any(k in s for k in ("pertanian", "perburuan", "kehutanan", "perikanan")):
        return "Pertanian, Perkebunan & Perikanan"
    return "Keuangan, Kesehatan & Jasa Lainnya"


def _map_bkpm_to_macro_sector(nama_sektor: Any) -> str:
    s = str(nama_sektor or "").strip().lower()
    if any(k in s for k in ("konstruksi", "perumahan", "kawasan industri", "perkantoran")):
        return "Konstruksi, Infrastruktur & Properti"
    if any(k in s for k in ("pertambangan", "listrik", "gas")):
        return "Energi, Listrik & Pertambangan"
    if any(k in s for k in ("transportasi", "gudang", "telekomunikasi")):
        return "Transportasi, Logistik & Teknologi"
    if any(k in s for k in ("perdagangan", "reparasi", "hotel", "restoran")):
        return "Perdagangan, Konsumen & Pariwisata"
    if any(k in s for k in ("tanaman pangan", "perkebunan", "peternakan", "kehutanan", "perikanan")):
        return "Pertanian, Perkebunan & Perikanan"
    if "industri" in s:
        return "Industri Pengolahan & Material Dasar"
    return "Keuangan, Kesehatan & Jasa Lainnya"


def _map_idx_to_macro_sector(sektor_nama: Any, subsektor_nama: Any = None) -> str:
    s = str(sektor_nama or "").strip().lower()
    sub = str(subsektor_nama or "").strip().lower()
    if any(k in sub for k in ("agricultural", "plantation", "fishery", "forestry")):
        return "Pertanian, Perkebunan & Perikanan"
    if any(k in s for k in ("infrastructure", "propert", "real estate")):
        return "Konstruksi, Infrastruktur & Properti"
    if "energy" in s:
        return "Energi, Listrik & Pertambangan"
    if any(k in s for k in ("basic material", "industrial")):
        return "Industri Pengolahan & Material Dasar"
    if any(k in s for k in ("transport", "logistic", "technology")):
        return "Transportasi, Logistik & Teknologi"
    if "consumer" in s:
        return "Perdagangan, Konsumen & Pariwisata"
    return "Keuangan, Kesehatan & Jasa Lainnya"


# ============================================================================
# QUERY SILVER VIEWS (READ-ONLY, AGREGASI DI POSTGRESQL)
# ============================================================================
BKPM_RECENT_SECTORS_SQL = """
    WITH latest_period AS (
        SELECT year, quarter, (year * 4 + quarter) AS period_index
        FROM public.silver_bkpm_investments
        WHERE period_status = 'VALID'
          AND year IS NOT NULL
          AND quarter IS NOT NULL
        ORDER BY year DESC, quarter DESC
        LIMIT 1
    )
    SELECT
        b.year,
        b.quarter,
        (b.year * 4 + b.quarter) AS period_index,
        lp.year AS latest_year,
        lp.quarter AS latest_quarter,
        lp.period_index AS latest_period_index,
        b.status_penanaman_modal AS status,
        BTRIM(b.sektor_utama) AS sektor_utama,
        REGEXP_REPLACE(BTRIM(b.nama_sektor), '[[:space:]]+', ' ', 'g') AS subsektor,
        COALESCE(SUM(b.investasi_rp_juta) / 1000000.0, 0) AS investasi_triliun
    FROM public.silver_bkpm_investments b
    CROSS JOIN latest_period lp
    WHERE b.period_status = 'VALID'
      AND (b.year * 4 + b.quarter) IN (lp.period_index, lp.period_index - 1)
      AND NULLIF(BTRIM(b.nama_sektor), '') IS NOT NULL
    GROUP BY
        b.year,
        b.quarter,
        lp.year,
        lp.quarter,
        lp.period_index,
        b.status_penanaman_modal,
        BTRIM(b.sektor_utama),
        REGEXP_REPLACE(BTRIM(b.nama_sektor), '[[:space:]]+', ' ', 'g')
"""

BI_B2B_SQL = """
    SELECT
        periode_date,
        sektor_kbli,
        SUM(nilai_kredit_miliar_rp) AS nilai_kredit_miliar_rp
    FROM public.silver_bi_seki_kredit
    WHERE segmen_kredit = 'Lapangan Usaha (B2B)'
      AND periode_date IS NOT NULL
    GROUP BY periode_date, sektor_kbli
"""

IDX_LATEST_FINANCIALS_SQL = """
    WITH period_counts AS (
        SELECT
            tahun,
            kuartal,
            CASE UPPER(TRIM(COALESCE(kuartal, '')))
                WHEN 'Q1' THEN 1
                WHEN 'Q2' THEN 2
                WHEN 'Q3' THEN 3
                WHEN 'Q4' THEN 4
                WHEN 'FY' THEN 5
                ELSE 0
            END AS q_rank,
            COUNT(DISTINCT kode_emiten) AS emiten_cnt
        FROM public.silver_idx_financials_idr
        WHERE tahun IS NOT NULL AND kuartal IS NOT NULL
        GROUP BY tahun, kuartal
    ),
    target_period AS (
        SELECT tahun, kuartal
        FROM period_counts
        ORDER BY
            (CASE WHEN emiten_cnt >= 100 THEN 1 ELSE 0 END) DESC,
            tahun DESC,
            q_rank DESC
        LIMIT 1
    )
    SELECT DISTINCT ON (s.kode_emiten)
        s.kode_emiten,
        s.nama_perusahaan,
        s.tahun,
        s.kuartal,
        s.sektor_nama,
        s.subsektor_nama,
        s.tanggal_laporan,
        s.mata_uang,
        s.kurs_konversi_idr,
        s.revenue_current_idr,
        s.revenue_prior_idr,
        s.profit_current_idr,
        s.profit_prior_idr,
        s.revenue_growth_pct,
        s.profit_growth_pct,
        s.net_profit_margin_pct,
        s.der_ratio,
        s.financial_health_flag,
        s.link_sumber
    FROM public.silver_idx_financials_idr s
    JOIN target_period tp
      ON s.tahun = tp.tahun
     AND s.kuartal = tp.kuartal
    ORDER BY s.kode_emiten, s.tanggal_laporan DESC NULLS LAST
"""

OJK_PENGUMUMAN_SQL = """
    SELECT
        id,
        tanggal_rilis,
        judul,
        kategori_pengumuman,
        link_halaman,
        link_lampiran
    FROM public.silver_ojk_pengumuman
    ORDER BY tanggal_rilis DESC NULLS LAST, id DESC
"""

OJK_REGULASI_SUMMARY_SQL = """
    SELECT
        TRIM(satker) AS satker,
        target_industri,
        COUNT(*)::int AS jumlah,
        MAX(tanggal_rilis) AS latest_date
    FROM public.silver_ojk_rancangan_regulasi
    GROUP BY TRIM(satker), target_industri
    ORDER BY jumlah DESC, latest_date DESC NULLS LAST
"""

IDX_CORP_ACTIONS_SQL = """
    WITH latest_fin AS (
        SELECT DISTINCT ON (kode_emiten)
            kode_emiten,
            nama_perusahaan,
            sektor_nama,
            subsektor_nama,
            financial_health_flag,
            der_ratio
        FROM public.silver_idx_financials_idr
        ORDER BY kode_emiten, tanggal_laporan DESC NULLS LAST
    )
    SELECT
        ca.id,
        ca.kode_emiten,
        ca.tanggal_pencatatan,
        ca.jenis_tindakan,
        ca.kategori_sinyal,
        lf.nama_perusahaan,
        lf.sektor_nama,
        lf.subsektor_nama,
        lf.financial_health_flag,
        lf.der_ratio
    FROM public.silver_idx_corporate_actions ca
    LEFT JOIN latest_fin lf
      ON UPPER(TRIM(ca.kode_emiten)) = UPPER(TRIM(lf.kode_emiten))
    ORDER BY ca.tanggal_pencatatan DESC NULLS LAST, ca.id DESC
"""

TRADE_LATEST_SQL = """
    SELECT
        periode_date,
        nilai_ekspor_usd,
        nilai_impor_usd,
        total_perdagangan_usd,
        neraca_perdagangan_usd
    FROM public.silver_arza_bps_exim_monthly
    WHERE periode_date IS NOT NULL
    ORDER BY periode_date DESC
    LIMIT 1
"""

TRADE_TOP_HS2_SQL = """
    WITH latest_p AS (
        SELECT MAX(periode_date) AS periode_date
        FROM public.silver_arza_bps_exim_hs2
        WHERE periode_date IS NOT NULL
    )
    SELECT
        h.kode_hs,
        h.deskripsi_hs,
        h.nilai_ekspor_usd
    FROM public.silver_arza_bps_exim_hs2 h
    CROSS JOIN latest_p lp
    WHERE h.periode_date = lp.periode_date
    ORDER BY h.nilai_ekspor_usd DESC NULLS LAST
    LIMIT 1
"""

# Rekrutmen: angka disamakan dengan halaman Talent & Trade Activity
# (Job Portals + Career Pages berstatus OPEN, sektor = sektor industri perusahaan).
TALENT_SUMMARY_SQL = """
    WITH vacancies AS (
        SELECT TRIM(company) AS company, 'Job Portal'::text AS channel
        FROM public.silver_arza_job_portals
        WHERE company IS NOT NULL AND TRIM(company) <> ''
        UNION ALL
        SELECT TRIM(company) AS company, 'Career Page'::text AS channel
        FROM public.silver_arza_career_pages
        WHERE UPPER(TRIM(COALESCE(status_clean, ''))) = 'OPEN'
          AND company IS NOT NULL AND TRIM(company) <> ''
    )
    SELECT
        COUNT(*)::int AS total_lowongan,
        COUNT(DISTINCT company)::int AS total_perusahaan,
        COUNT(*) FILTER (WHERE channel = 'Career Page')::int AS career_open_count
    FROM vacancies
"""

TALENT_TOP_SECTOR_SQL = """
    WITH vacancy_sectors AS (
        SELECT TRIM(sector) AS sector
        FROM public.silver_arza_job_portals
        WHERE company IS NOT NULL AND TRIM(company) <> ''
        UNION ALL
        SELECT
            CASE LOWER(TRIM(sector))
                WHEN 'perbankan' THEN 'Perbankan & Jasa Keuangan'
                WHEN 'keuangan' THEN 'Perbankan & Jasa Keuangan'
                WHEN 'banking' THEN 'Perbankan & Jasa Keuangan'
                WHEN 'manufaktur/kemasan' THEN 'Industri Pengolahan'
                WHEN 'manufaktur' THEN 'Industri Pengolahan'
                WHEN 'manufacturing' THEN 'Industri Pengolahan'
                ELSE TRIM(sector)
            END AS sector
        FROM public.silver_arza_career_pages
        WHERE UPPER(TRIM(COALESCE(status_clean, ''))) = 'OPEN'
          AND company IS NOT NULL AND TRIM(company) <> ''
    )
    SELECT sector, COUNT(*)::int AS total_lowongan
    FROM vacancy_sectors
    WHERE sector IS NOT NULL
      AND sector <> ''
      AND LOWER(sector) NOT IN (
          'tidak terklasifikasi', 'tidak dicantumkan', 'other / unclassified'
      )
    GROUP BY sector
    ORDER BY total_lowongan DESC, sector
    LIMIT 1
"""

# Rincian lowongan per sumber (untuk keterangan sumber di kartu Lowongan Kerja Aktif).
TALENT_SOURCES_SQL = """
    WITH vacancies AS (
        SELECT TRIM(source) AS source, 'Job Portal'::text AS channel
        FROM public.silver_arza_job_portals
        WHERE company IS NOT NULL AND TRIM(company) <> ''
        UNION ALL
        SELECT TRIM(source) AS source, 'Career Page'::text AS channel
        FROM public.silver_arza_career_pages
        WHERE UPPER(TRIM(COALESCE(status_clean, ''))) = 'OPEN'
          AND company IS NOT NULL AND TRIM(company) <> ''
    )
    SELECT channel, source, COUNT(*)::int AS total_lowongan
    FROM vacancies
    WHERE source IS NOT NULL AND source <> ''
    GROUP BY channel, source
    ORDER BY channel DESC, total_lowongan DESC, source
"""

NEWS_SUMMARY_SQL = """
    SELECT
        SUM(total_articles)::bigint AS total_articles,
        SUM(recent_14d)::bigint AS recent_14d,
        MAX(latest_pub)::date AS latest_pub
    FROM (
        SELECT
            COUNT(*)::bigint AS total_articles,
            COUNT(*) FILTER (WHERE published_at >= CURRENT_DATE - INTERVAL '14 days')::bigint AS recent_14d,
            MAX(published_at)::date AS latest_pub
        FROM public.atha_sector3_articles
        UNION ALL
        SELECT
            COUNT(*)::bigint AS total_articles,
            COUNT(*) FILTER (WHERE published_date >= CURRENT_DATE - INTERVAL '14 days')::bigint AS recent_14d,
            MAX(published_date)::date AS latest_pub
        FROM public.arza_data_center_news
        WHERE record_type = 'ARTICLE'
        UNION ALL
        SELECT
            COUNT(*)::bigint AS total_articles,
            COUNT(*) FILTER (WHERE tanggal >= CURRENT_DATE - INTERVAL '14 days')::bigint AS recent_14d,
            MAX(tanggal)::date AS latest_pub
        FROM public.alfin_berita_ai
    ) s
"""

NEWS_LATEST_HEADLINE_SQL = """
    SELECT tema, judul, tanggal
    FROM (
        SELECT
            'IT Enterprise'::text AS tema,
            title AS judul,
            published_at::date AS tanggal
        FROM public.atha_sector3_articles
        WHERE published_at IS NOT NULL AND NULLIF(BTRIM(title), '') IS NOT NULL
        UNION ALL
        SELECT
            'Data Center'::text AS tema,
            title AS judul,
            published_date::date AS tanggal
        FROM public.arza_data_center_news
        WHERE record_type = 'ARTICLE'
          AND published_date IS NOT NULL
          AND NULLIF(BTRIM(title), '') IS NOT NULL
        UNION ALL
        SELECT
            'AI & Data'::text AS tema,
            judul,
            tanggal::date AS tanggal
        FROM public.alfin_berita_ai
        WHERE tanggal IS NOT NULL AND NULLIF(BTRIM(judul), '') IS NOT NULL
    ) latest_all
    ORDER BY tanggal DESC NULLS LAST
    LIMIT 1
"""


# ============================================================================
# DATA LOADER PARALEL BER-CACHE & ISOLASI ERROR PER MODUL
# ============================================================================
def _exec_query(engine: Engine, sql: str) -> pd.DataFrame:
    with engine.connect() as connection:
        return pd.read_sql_query(text(sql), connection)


@st.cache_data(ttl=900, show_spinner="Memuat ringkasan lintas sektor...")
def _load_overview_snapshot() -> dict[str, Any]:
    engine = get_engine()
    queries = {
        "bkpm_recent": BKPM_RECENT_SECTORS_SQL,
        "bi": BI_B2B_SQL,
        "idx_fin": IDX_LATEST_FINANCIALS_SQL,
        "ojk_p": OJK_PENGUMUMAN_SQL,
        "ojk_r": OJK_REGULASI_SUMMARY_SQL,
        "ca": IDX_CORP_ACTIONS_SQL,
        "trade_latest": TRADE_LATEST_SQL,
        "trade_hs2": TRADE_TOP_HS2_SQL,
        "talent_sum": TALENT_SUMMARY_SQL,
        "talent_top": TALENT_TOP_SECTOR_SQL,
        "talent_src": TALENT_SOURCES_SQL,
        "news_sum": NEWS_SUMMARY_SQL,
        "news_latest": NEWS_LATEST_HEADLINE_SQL,
    }

    results: dict[str, pd.DataFrame] = {}
    raw_errors: dict[str, str | None] = {}

    with ThreadPoolExecutor(max_workers=5) as executor:
        futures = {
            name: executor.submit(_exec_query, engine, sql)
            for name, sql in queries.items()
        }
        for name, future in futures.items():
            try:
                df = future.result()
                results[name] = df.copy() if isinstance(df, pd.DataFrame) else pd.DataFrame()
                raw_errors[name] = None
            except Exception as exc:
                results[name] = pd.DataFrame()
                raw_errors[name] = str(exc)

    return {
        **results,
        "errors": {
            "bkpm": raw_errors["bkpm_recent"],
            "bi": raw_errors["bi"],
            "idx": raw_errors["idx_fin"],
            "ojk": raw_errors["ojk_p"],
            "ca": raw_errors["ca"],
            "trade": raw_errors["trade_latest"],
            "talent": raw_errors["talent_sum"],
            "news": raw_errors["news_sum"],
        },
    }


# ============================================================================
# HELPER FORMATTING & KOMPONEN VISUAL
# ============================================================================
def _fmt_date_id(value: Any) -> str:
    if value is None or pd.isna(value):
        return "-"
    dt = pd.to_datetime(value, errors="coerce")
    if pd.isna(dt):
        return "-"
    return f"{dt.day:02d} {MONTH_ID.get(dt.month, dt.strftime('%b'))} {dt.year}"


def _fmt_month_id(value: Any) -> str:
    if value is None or pd.isna(value):
        return "-"
    dt = pd.to_datetime(value, errors="coerce")
    if pd.isna(dt):
        return "-"
    return f"{MONTH_ID.get(dt.month, dt.strftime('%b'))} {dt.year}"


def _pick_url(row: pd.Series) -> str | None:
    for col in ("link_halaman", "link_lampiran"):
        val = row.get(col)
        if pd.notna(val) and str(val).strip().startswith(("http://", "https://")):
            return str(val).strip()
    return None


def _short_text(text_val: Any, max_len: int = 58) -> str:
    s = str(text_val or "").strip()
    if len(s) <= max_len:
        return s
    return s[: max_len - 1].rstrip() + "…"


def _calc_axis_layout(series: pd.Series, high_mult: float = 1.56) -> tuple[list[float], float]:
    """Hitung range sumbu X dan titik tengah visual agar label sumbu pas di tengah tick."""
    import math

    valid = pd.to_numeric(series, errors="coerce").dropna()
    if valid.empty:
        return [0.0, 10.0], 5.0
    mn = float(valid.min())
    mx = float(valid.max())
    x_low = min(0.0, mn * 1.35)
    x_high = mx * high_mult if mx > 0 else max(5.0, abs(mn) * 0.25)

    if mx > 0 and mn >= 0:
        raw_step = x_high / 4.0
        exp = math.floor(math.log10(raw_step))
        base = 10 ** exp
        dtick = base
        for mult in (1, 2, 2.5, 5, 10):
            dtick = mult * base
            if dtick >= raw_step:
                break
        max_tick = math.floor(x_high / dtick) * dtick
        if max_tick <= 0:
            max_tick = mx
        mid_x = max_tick / 2.0
    else:
        mid_x = (x_low + x_high) / 2.0
    return [x_low, x_high], mid_x


def _render_note_box(lines: list[str]) -> None:
    """Render catatan berbentuk poin dengan jarak proporsional dari border luar."""
    items = "".join(
        f'<li style="margin:3px 0;line-height:1.5;">{line}</li>'
        for line in lines
    )
    st.markdown(
        '<div style="background:var(--sg-surface);border:1px solid var(--sg-border);'
        'border-radius:10px;padding:12px 16px;margin:14px 4px 10px 4px;'
        'color:var(--sg-text);font-size:0.84rem;">'
        f'<ul style="margin:0;padding-left:18px;">{items}</ul>'
        '</div>',
        unsafe_allow_html=True,
    )


def _render_purple_kpi_card(title: str, value: str, badge: str, tooltip: str = "") -> None:
    """Kartu KPI ungu (gaya sama dengan render_kpi_card vertikal di utils.ui).

    Dipakai untuk Lowongan Kerja Aktif agar warnanya berbeda dari kartu biru/hijau
    yang ikut tersaring Filter Sektor (BKPM, Kredit BI, Emiten IDX).
    """
    if is_light_mode():
        border = "rgba(109, 40, 217, 0.45)"
        bg = "linear-gradient(145deg, rgba(124,58,237,0.12) 0%, #efeae1 78%)"
        val_color = "#6d28d9"
        badge_bg = "rgba(109, 40, 217, 0.14)"
        badge_txt = "#5b21b6"
        title_color = "#595248"
        shadow = "box-shadow:0 1px 4px rgba(52,47,42,0.08);"
    else:
        border = "rgba(164, 92, 236, 0.48)"
        bg = "linear-gradient(145deg, rgba(164,92,236,0.14) 0%, rgba(16,25,52,0.88) 78%)"
        val_color = "#c49bff"
        badge_bg = "rgba(164, 92, 236, 0.18)"
        badge_txt = "#dcc2ff"
        title_color = "#a9bdd6"
        shadow = ""
    title_attr = f' title="{html.escape(tooltip)}"' if tooltip else ""
    val_size = "1.46rem" if len(value) > 15 else "1.68rem"
    st.markdown(
        f'<div{title_attr} style="background:{bg};border:1px solid {border};'
        f'border-radius:12px;padding:14px 16px;margin-bottom:0;height:118px;display:flex;'
        f'flex-direction:column;justify-content:space-between;box-sizing:border-box;{shadow}">'
        f'<div style="color:{title_color};font-size:0.74rem;font-weight:700;'
        f'letter-spacing:0.04em;text-transform:uppercase;">{html.escape(title)}</div>'
        f'<div style="color:{val_color};font-size:{val_size};font-weight:800;'
        f'line-height:1.18;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">'
        f"{html.escape(value)}</div>"
        f'<div><span style="display:inline-block;background:{badge_bg};'
        f'color:{badge_txt};font-size:0.75rem;font-weight:700;'
        f'padding:3px 9px;border-radius:999px;max-width:100%;white-space:nowrap;'
        f'overflow:hidden;text-overflow:ellipsis;">{html.escape(badge)}</span></div>'
        f"</div>",
        unsafe_allow_html=True,
    )


def _render_card_note(text_val: str) -> None:
    """Keterangan singkat di bawah kartu KPI (kartu vertikal tidak menampilkan subnote)."""
    if not text_val:
        return
    st.markdown(
        f'<div style="color:var(--sg-subtext);font-size:0.78rem;line-height:1.4;'
        f'margin:6px 2px 0 2px;">{html.escape(text_val)}</div>',
        unsafe_allow_html=True,
    )


def _talent_source_texts(df_src: pd.DataFrame) -> tuple[str, str]:
    """Susun teks sumber lowongan dari database.

    Mengembalikan (catatan_singkat, rincian_tooltip), contoh:
    ("Sumber: Jobnesia, BersamaBUMN, Magenta · Career Pages Alkindo, BCA",
     "Job Portals: Jobnesia 339, BersamaBUMN 141, Magenta 25; Career Pages: Alkindo 10, BCA 9").
    """
    if df_src is None or df_src.empty:
        return (
            "Sumber: Job Portals & Career Pages resmi perusahaan",
            "Job Portals & Career Pages resmi perusahaan",
        )

    def _label(source: Any, channel: str) -> str:
        name = str(source or "").strip()
        if channel == "Career Page":
            name = re.sub(r"\s*career\s*(page)?s?$", "", name, flags=re.IGNORECASE).strip() or name
        return name

    names: dict[str, list[str]] = {"Job Portal": [], "Career Page": []}
    details: dict[str, list[str]] = {"Job Portal": [], "Career Page": []}
    for _, row in df_src.iterrows():
        channel = str(row.get("channel") or "")
        if channel not in names:
            continue
        label = _label(row.get("source"), channel)
        names[channel].append(label)
        details[channel].append(f"{label} {format_id_number(int(row['total_lowongan'] or 0), 0)}")

    note_parts, tip_parts = [], []
    if names["Job Portal"]:
        note_parts.append(", ".join(names["Job Portal"]))
        tip_parts.append("Job Portals: " + ", ".join(details["Job Portal"]))
    if names["Career Page"]:
        note_parts.append("Career Pages " + ", ".join(names["Career Page"]))
        tip_parts.append("Career Pages resmi: " + ", ".join(details["Career Page"]))
    return "Sumber: " + " · ".join(note_parts), "; ".join(tip_parts)


def _format_risk_der(flag: str, der_val: Any) -> str:
    if pd.notna(der_val):
        return f"{float(der_val):.2f}x".replace(".", ",")
    if "Defisiensi" in flag or "Modal Minus" in flag:
        return "Ekuitas ≤ 0 (N/A)"
    return "Belum Ada LK IDX"


def _render_risk_grid_4col(cards: list[tuple[str, str, str, str]]) -> None:
    """Render 4 kartu risiko dalam 1 baris penuh (4 kolom sejajar full-width)."""
    light = is_light_mode()
    items_html = []

    for title, value, note, accent in cards:
        if light:
            if accent == "red":
                border = "rgba(185, 28, 28, 0.36)"
                bg = "linear-gradient(145deg, rgba(220,38,38,0.10) 0%, #efeae1 78%)"
                val_color = "#b91c1c"
            else:
                border = "rgba(180, 83, 9, 0.38)"
                bg = "linear-gradient(145deg, rgba(217,119,6,0.12) 0%, #efeae1 78%)"
                val_color = "#b45309"
            title_color = "#524c44"
            note_color = "#524c44"
            shadow = "box-shadow:0 1px 3px rgba(31,29,26,0.07);"
        else:
            if accent == "red":
                border = "rgba(239, 91, 102, 0.50)"
                bg = "linear-gradient(145deg, rgba(239,91,102,0.12) 0%, rgba(16,25,52,0.85) 78%)"
                val_color = "#ff7b85"
            else:
                border = "rgba(238, 216, 21, 0.45)"
                bg = "linear-gradient(145deg, rgba(238,216,21,0.10) 0%, rgba(16,25,52,0.85) 78%)"
                val_color = "#f6e05e"
            title_color = "#9eb0c7"
            note_color = "#b8c6d9"
            shadow = ""

        card_html = (
            f'<div style="background:{bg};border:1px solid {border};border-radius:12px;'
            f'padding:13px 16px;min-height:112px;display:flex;flex-direction:column;'
            f'justify-content:center;box-sizing:border-box;{shadow}">'
            f'<div style="color:{title_color};font-size:0.74rem;font-weight:700;'
            f'letter-spacing:0.03em;text-transform:uppercase;">{html.escape(title)}</div>'
            f'<div style="color:{val_color};font-size:1.48rem;font-weight:800;'
            f'line-height:1.2;margin:4px 0;">{html.escape(value)}</div>'
            f'<div style="color:{note_color};font-size:0.76rem;line-height:1.3;">'
            f"{html.escape(note)}</div>"
            f"</div>"
        )
        items_html.append(card_html)

    grid_html = (
        '<div style="display:grid;grid-template-columns:repeat(4, minmax(0, 1fr));'
        'gap:12px;margin-bottom:14px;">'
        + "".join(items_html)
        + "</div>"
    )
    st.markdown(grid_html, unsafe_allow_html=True)


def _render_module_card_content(
    icon: str,
    title: str,
    tags: list[str],
    finding_html: str,
) -> None:
    chips_html = "".join(
        "<span style='"
        "display:inline-block;"
        "background:var(--sg-chip-bg);"
        "border:1px solid var(--sg-chip-border);"
        "color:var(--sg-chip-txt);"
        "font-size:0.72rem;"
        "font-weight:600;"
        "padding:2px 8px;"
        "border-radius:999px;"
        "margin:0 6px 4px 0;"
        f"'>{html.escape(tag)}</span>"
        for tag in tags
    )
    st.markdown(
        f"""
        <div style="min-height:132px;display:flex;flex-direction:column;justify-content:space-between;padding-bottom:8px;">
            <div>
                <div style="font-size:1.12rem;font-weight:750;color:var(--sg-text);margin-bottom:8px;">
                    {icon} {html.escape(title)}
                </div>
                <div style="margin-bottom:10px;">
                    {chips_html}
                </div>
            </div>
            <div style="font-size:0.86rem;line-height:1.45;color:var(--sg-subtext);">
                📌 <strong style="color:var(--sg-text);">Temuan terbaru:</strong> {finding_html}
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def _render_module_nav_link(
    module_path: str,
    title: str,
    icon: str,
    url_path: str,
) -> None:
    """Render st.page_link aman tanpa circular import, dengan fallback teks sidebar."""
    try:
        target_module = importlib.import_module(module_path)
        render_fn = getattr(target_module, "render")
        page_obj = st.Page(render_fn, title=title, icon=icon, url_path=url_path)
        st.page_link(
            page_obj,
            label=f"Buka {title} →",
            icon=icon,
            width="stretch",
        )
    except Exception:
        st.caption(f"Pilih menu **{icon} {title}** di sidebar kiri.")


# ============================================================================
# COMPUTE AGGREGATES (MENDUKUNG FILTER SEKTOR TERPADU)
# ============================================================================
def _prepare_bkpm_metrics(df_bkpm: pd.DataFrame, selected_macro_sector: str) -> dict[str, Any]:
    empty_res = {
        "period_label": "-",
        "total_t": None,
        "pma_share": 0.0,
        "pmdn_share": 0.0,
        "top5_by_value": pd.DataFrame(),
        "top5_by_qoq": pd.DataFrame(),
    }
    if df_bkpm.empty:
        return empty_res

    df = df_bkpm.copy()
    df["investasi_triliun"] = pd.to_numeric(df["investasi_triliun"], errors="coerce").fillna(0.0)
    df["macro_sector"] = df["subsektor"].apply(_map_bkpm_to_macro_sector)

    latest_year = int(df["latest_year"].iloc[0])
    latest_quarter = int(df["latest_quarter"].iloc[0])
    latest_idx = int(df["latest_period_index"].iloc[0])
    period_label = f"TW{latest_quarter} {latest_year}"

    if selected_macro_sector != ALL_SECTORS_LABEL:
        df = df[df["macro_sector"] == selected_macro_sector].copy()

    if df.empty:
        return {**empty_res, "period_label": period_label}

    cur_df = df[df["period_index"] == latest_idx].copy()
    prev_df = df[df["period_index"] == latest_idx - 1].copy()

    total_t = float(cur_df["investasi_triliun"].sum())
    pma_t = float(cur_df.loc[cur_df["status"] == "PMA", "investasi_triliun"].sum())
    pmdn_t = float(cur_df.loc[cur_df["status"] == "PMDN", "investasi_triliun"].sum())
    pma_share = (pma_t / total_t * 100.0) if total_t > 0 else 0.0
    pmdn_share = (pmdn_t / total_t * 100.0) if total_t > 0 else 0.0

    # Agregasi per subsektor (gabungan PMA + PMDN) agar chart sektor bersih tanpa nama ganda
    cur_sub = (
        cur_df.groupby("subsektor", as_index=False)["investasi_triliun"]
        .sum()
        .rename(columns={"investasi_triliun": "cur_t"})
    )
    prev_sub = (
        prev_df.groupby("subsektor", as_index=False)["investasi_triliun"]
        .sum()
        .rename(columns={"investasi_triliun": "prev_t"})
    )
    merged_sub = cur_sub.merge(prev_sub, on="subsektor", how="left")
    merged_sub["growth_qoq_pct"] = (
        (merged_sub["cur_t"] - merged_sub["prev_t"])
        / merged_sub["prev_t"].replace(0, pd.NA)
        * 100.0
    )

    top5_by_value = (
        merged_sub[merged_sub["cur_t"] > 0]
        .sort_values("cur_t", ascending=False)
        .head(5)
        .reset_index(drop=True)
    )

    qoq_pool = merged_sub[merged_sub["growth_qoq_pct"].notna() & (merged_sub["cur_t"] > 0)].copy()
    qoq_sig = qoq_pool[qoq_pool["prev_t"] >= 0.5]
    qoq_use = qoq_sig if len(qoq_sig) >= 5 else qoq_pool
    top5_by_qoq = (
        qoq_use.sort_values("growth_qoq_pct", ascending=False)
        .head(5)
        .reset_index(drop=True)
    )

    return {
        "period_label": period_label,
        "total_t": total_t,
        "pma_share": pma_share,
        "pmdn_share": pmdn_share,
        "top5_by_value": top5_by_value,
        "top5_by_qoq": top5_by_qoq,
    }


def _prepare_bi_metrics(df_bi: pd.DataFrame, selected_macro_sector: str) -> dict[str, Any]:
    empty_res = {
        "periode_label": "-",
        "total_t": None,
        "yoy_pct": None,
        "top5_kbli": pd.DataFrame(),
    }
    if df_bi.empty:
        return empty_res

    df = df_bi.copy()
    df["periode_date"] = pd.to_datetime(df["periode_date"], errors="coerce")
    df["nilai_kredit_miliar_rp"] = pd.to_numeric(df["nilai_kredit_miliar_rp"], errors="coerce").fillna(0.0)
    df = df.dropna(subset=["periode_date"])
    if df.empty:
        return empty_res

    df["macro_sector"] = df["sektor_kbli"].apply(_map_bi_to_macro_sector)
    latest_dt = df["periode_date"].max()
    py_dt = latest_dt - pd.DateOffset(years=1)
    periode_label = _fmt_month_id(latest_dt)

    if selected_macro_sector != ALL_SECTORS_LABEL:
        df = df[df["macro_sector"] == selected_macro_sector].copy()

    if df.empty:
        return {**empty_res, "periode_label": periode_label}

    cur_miliar = float(df.loc[df["periode_date"] == latest_dt, "nilai_kredit_miliar_rp"].sum())
    py_miliar = float(df.loc[df["periode_date"] == py_dt, "nilai_kredit_miliar_rp"].sum())
    total_t = cur_miliar / 1000.0
    yoy_pct = ((cur_miliar - py_miliar) / py_miliar) * 100.0 if py_miliar > 0 else None

    cur_kbli = (
        df[df["periode_date"] == latest_dt]
        .groupby("sektor_kbli", as_index=False)["nilai_kredit_miliar_rp"]
        .sum()
        .rename(columns={"nilai_kredit_miliar_rp": "cur_miliar"})
    )
    py_kbli = (
        df[df["periode_date"] == py_dt]
        .groupby("sektor_kbli", as_index=False)["nilai_kredit_miliar_rp"]
        .sum()
        .rename(columns={"nilai_kredit_miliar_rp": "py_miliar"})
    )
    merged = cur_kbli.merge(py_kbli, on="sektor_kbli", how="left")
    merged["kredit_triliun_rp"] = merged["cur_miliar"] / 1000.0
    merged["yoy_growth_pct"] = (
        (merged["cur_miliar"] - merged["py_miliar"])
        / merged["py_miliar"].replace(0, pd.NA)
        * 100.0
    )
    merged = merged[merged["yoy_growth_pct"].notna()].copy()

    if selected_macro_sector == ALL_SECTORS_LABEL:
        large_sectors = merged[merged["kredit_triliun_rp"] >= 50.0]
        pool = large_sectors if len(large_sectors) >= 5 else merged[merged["kredit_triliun_rp"] >= 10.0]
        if pool.empty:
            pool = merged
    else:
        pool = merged

    top5_kbli = pool.sort_values("yoy_growth_pct", ascending=False).head(5).reset_index(drop=True)

    return {
        "periode_label": periode_label,
        "total_t": total_t,
        "yoy_pct": yoy_pct,
        "top5_kbli": top5_kbli,
    }


def _build_idx_kurs_note(df: pd.DataFrame) -> str:
    """Susun keterangan kurs USD -> IDR secara dinamis berdasarkan data IDX yang tampil."""
    if df.empty or "mata_uang" not in df.columns or "kurs_konversi_idr" not in df.columns:
        return "seluruh nilai dalam Rupiah (laporan USD dikonversi dengan kurs acuan periode laporan)"

    usd_df = df[df["mata_uang"].fillna("").astype(str).str.upper().str.contains("USD")].copy()
    if usd_df.empty:
        return "seluruh emiten pada filter aktif melaporkan keuangan dalam Rupiah (IDR)"

    usd_df["kurs_konversi_idr"] = pd.to_numeric(usd_df["kurs_konversi_idr"], errors="coerce")
    usd_df["tanggal_laporan"] = pd.to_datetime(usd_df["tanggal_laporan"], errors="coerce")
    summary = (
        usd_df.dropna(subset=["kurs_konversi_idr"])
        .groupby("kurs_konversi_idr", as_index=False)
        .agg(
            jumlah=("kode_emiten", "count"),
            tgl_utama=(
                "tanggal_laporan",
                lambda s: s.mode().iloc[0] if not s.mode().empty else s.max(),
            ),
        )
        .sort_values("jumlah", ascending=False)
    )
    if summary.empty:
        return "seluruh nilai dalam Rupiah (laporan USD dikonversi dengan kurs acuan periode laporan)"
    if len(summary) == 1:
        rate_str = format_id_number(float(summary.iloc[0]["kurs_konversi_idr"]), 0)
        return (
            f"seluruh nilai dalam Rupiah; sebanyak {len(usd_df):,} emiten pelapor USD "
            f"dikonversi dengan kurs acuan Rp {rate_str}"
        )
    parts = [
        f"{_fmt_month_id(r['tgl_utama'])}: Rp {format_id_number(float(r['kurs_konversi_idr']), 0)}"
        for _, r in summary.iterrows()
    ]
    return (
        f"seluruh nilai dalam Rupiah; sebanyak {len(usd_df):,} emiten pelapor USD "
        f"dikonversi sesuai tanggal laporan ({' | '.join(parts)})"
    )


def _prepare_idx_metrics(df_idx: pd.DataFrame, selected_macro_sector: str) -> dict[str, Any]:
    empty_res = {
        "period_label": "-",
        "kurs_note": "seluruh nilai dalam Rupiah (laporan USD dikonversi dengan kurs acuan periode laporan)",
        "total": 0,
        "sehat": 0,
        "sehat_pct": None,
        "profit_pos": 0,
        "rev_up": 0,
        "with_pl": 0,
        "high_lev": 0,
        "defisiensi": 0,
        "sector_summary": pd.DataFrame(),
        "risk_rows": pd.DataFrame(),
    }
    if df_idx.empty:
        return empty_res

    df = df_idx.copy()
    period_label = "-"
    if "tahun" in df.columns and "kuartal" in df.columns:
        valid_p = df.dropna(subset=["tahun", "kuartal"])
        if not valid_p.empty:
            t_num = pd.to_numeric(valid_p["tahun"].iloc[0], errors="coerce")
            q_str = str(valid_p["kuartal"].iloc[0]).strip().upper()
            if pd.notna(t_num) and q_str:
                period_label = f"{q_str} {int(t_num)}"

    numeric_cols = [
        "kurs_konversi_idr",
        "revenue_current_idr",
        "revenue_prior_idr",
        "profit_current_idr",
        "profit_prior_idr",
        "revenue_growth_pct",
        "profit_growth_pct",
        "net_profit_margin_pct",
        "der_ratio",
    ]
    for col in numeric_cols:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")

    df["macro_sector"] = df.apply(
        lambda r: _map_idx_to_macro_sector(r.get("sektor_nama"), r.get("subsektor_nama")),
        axis=1,
    )
    if selected_macro_sector != ALL_SECTORS_LABEL:
        df = df[df["macro_sector"] == selected_macro_sector].copy()

    if df.empty:
        return {**empty_res, "period_label": period_label}

    kurs_note = _build_idx_kurs_note(df)

    df["revenue_triliun_idr"] = df["revenue_current_idr"] / 1e12
    df["revenue_prior_triliun_idr"] = df["revenue_prior_idr"] / 1e12
    df["profit_triliun_idr"] = df["profit_current_idr"] / 1e12
    df["is_sehat"] = df["financial_health_flag"] == "Sehat"

    total = len(df)
    sehat_cnt = int(df["is_sehat"].sum())
    sehat_pct = (sehat_cnt / total * 100.0) if total else None
    with_pl = int(df["revenue_current_idr"].notna().sum())
    profit_pos = int((df["profit_current_idr"] > 0).sum())
    rev_up = int((df["revenue_growth_pct"] > 0).sum())

    high_lev_df = df[df["financial_health_flag"] == "High Leverage (DER > 2)"].copy()
    defisiensi_df = df[df["financial_health_flag"] == "Defisiensi Modal (High Risk)"].copy()

    # Agregasi SEKTORAL sesuai arahan checkpoint (Total Revenue, Total Profit, % Emiten Sehat)
    sec_rows = []
    for sec_name, grp in df.groupby("sektor_nama", dropna=True):
        n_emiten = int(len(grp))
        n_sehat = int(grp["is_sehat"].sum())
        pct_sehat = (n_sehat / n_emiten * 100.0) if n_emiten else 0.0
        rev_cur_sum = (
            float(grp["revenue_triliun_idr"].sum(min_count=1))
            if grp["revenue_triliun_idr"].notna().any()
            else None
        )
        rev_pri_sum = (
            float(grp["revenue_prior_triliun_idr"].sum(min_count=1))
            if grp["revenue_prior_triliun_idr"].notna().any()
            else None
        )
        prof_cur_sum = (
            float(grp["profit_triliun_idr"].sum(min_count=1))
            if grp["profit_triliun_idr"].notna().any()
            else None
        )

        rev_yoy = None
        if rev_cur_sum is not None and rev_pri_sum is not None and abs(rev_pri_sum) > 1e-9:
            rev_yoy = ((rev_cur_sum - rev_pri_sum) / abs(rev_pri_sum)) * 100.0

        npm_agg = None
        if prof_cur_sum is not None and rev_cur_sum is not None and abs(rev_cur_sum) > 1e-9:
            npm_agg = (prof_cur_sum / rev_cur_sum) * 100.0

        sec_rows.append(
            {
                "sektor_nama": str(sec_name),
                "jumlah_emiten": n_emiten,
                "jumlah_sehat": n_sehat,
                "pct_sehat": round(pct_sehat, 1),
                "total_revenue_t": rev_cur_sum,
                "revenue_yoy_pct": round(rev_yoy, 1) if rev_yoy is not None else None,
                "total_profit_t": prof_cur_sum,
                "margin_laba_pct": round(npm_agg, 1) if npm_agg is not None else None,
            }
        )

    sector_summary = (
        pd.DataFrame(sec_rows)
        .sort_values(by=["total_revenue_t", "pct_sehat"], ascending=[False, False], na_position="last")
        .reset_index(drop=True)
        if sec_rows
        else pd.DataFrame()
    )

    risk_df = pd.concat([defisiensi_df, high_lev_df], ignore_index=True)
    if not risk_df.empty:
        risk_df["prioritas_risiko"] = risk_df["financial_health_flag"].map(
            {"Defisiensi Modal (High Risk)": 1, "High Leverage (DER > 2)": 2}
        ).fillna(3)
        risk_df = risk_df.sort_values(
            by=["prioritas_risiko", "revenue_triliun_idr"],
            ascending=[True, False],
            na_position="last",
        ).reset_index(drop=True)

    return {
        "period_label": period_label,
        "kurs_note": kurs_note,
        "total": total,
        "sehat": sehat_cnt,
        "sehat_pct": sehat_pct,
        "profit_pos": profit_pos,
        "rev_up": rev_up,
        "with_pl": with_pl,
        "high_lev": len(high_lev_df),
        "defisiensi": len(defisiensi_df),
        "sector_summary": sector_summary,
        "risk_rows": risk_df,
    }


# ============================================================================
# AI EXECUTIVE INTELLIGENCE PANEL (ISOLATED FRAGMENT - TANPA GHOSTING)
# ============================================================================
AI_MODES = [
    "📊 Ringkasan Eksekutif",
    "🎯 Fokus Peluang Sales",
    "🛡️ Fokus Mitigasi Risiko",
]


def _parse_ai_json(raw_text: str) -> dict[str, Any] | None:
    """Parse output JSON AI secara aman (bersihkan fence markdown jika ada)."""
    cleaned = raw_text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict) and "kesimpulan" in parsed and "kartu" in parsed:
            return parsed
    except Exception:
        pass
    return None


def _build_deterministic_risk_rows(
    idx_metrics: dict[str, Any],
    ca_delist_df: pd.DataFrame,
    ojk_redflag_cnt: int,
) -> list[dict[str, str]]:
    """Bangun tabel risiko konsisten langsung dari data database (tanpa halusinasi AI)."""
    rows: list[dict[str, str]] = []
    risk_df = idx_metrics.get("risk_rows", pd.DataFrame())

    defisiensi_cnt = int(idx_metrics.get("defisiensi", 0) or 0)
    if defisiensi_cnt > 0:
        def_codes = ""
        if not risk_df.empty:
            def_only = risk_df[risk_df["financial_health_flag"] == "Defisiensi Modal (High Risk)"]
            codes = def_only["kode_emiten"].dropna().astype(str).unique().tolist()[:3]
            def_codes = f" (a.l. {', '.join(codes)})" if codes else ""
        rows.append(
            {
                "Entitas / Sinyal": f"{defisiensi_cnt:,} Emiten{def_codes}",
                "Status Risiko": "Modal Minus (Ekuitas ≤ 0)",
                "Tindakan Pengamanan": "Wajib bayar di muka (prepaid) atau jaminan bank penuh",
            }
        )

    delist_cnt = len(ca_delist_df) if not ca_delist_df.empty else 0
    if delist_cnt > 0:
        d_codes = ca_delist_df["kode_emiten"].dropna().astype(str).unique().tolist()[:4]
        d_suffix = f" (a.l. {', '.join(d_codes)})" if d_codes else ""
        rows.append(
            {
                "Entitas / Sinyal": f"{delist_cnt:,} Aksi{d_suffix}",
                "Status Risiko": "Risiko Delisting (IDX)",
                "Tindakan Pengamanan": "Stop penawaran baru dan tinjau kelayakan layanan",
            }
        )

    if ojk_redflag_cnt > 0:
        rows.append(
            {
                "Entitas / Sinyal": f"{ojk_redflag_cnt:,} Dokumen Pengumuman OJK",
                "Status Risiko": "Red Flag OJK (Sanksi / Cabut Izin)",
                "Tindakan Pengamanan": "Verifikasi izin usaha dan kepatuhan hukum sebelum kontrak",
            }
        )

    high_lev_cnt = int(idx_metrics.get("high_lev", 0) or 0)
    if high_lev_cnt > 0:
        rows.append(
            {
                "Entitas / Sinyal": f"{high_lev_cnt:,} Emiten (DER > 2,0x ekuitas)",
                "Status Risiko": "Utang Tinggi (High Leverage)",
                "Tindakan Pengamanan": "Batasi nilai kredit dan terapkan termin pembayaran pendek",
            }
        )

    return rows


def _ai_json_to_markdown(
    mode: str,
    data: dict[str, Any],
    risk_rows: list[dict[str, str]],
) -> str:
    """Konversi JSON terstruktur dan tabel risiko ke file Markdown untuk Unduh Brief (.md)."""
    lines = [
        f"# AI Executive Summary — {mode}",
        "",
        f"**Kesimpulan:** {data.get('kesimpulan', '-')}",
        "",
        "## Prioritas Aksi",
    ]
    for i, item in enumerate(data.get("kartu", []), start=1):
        lines.append(f"{i}. **{item.get('judul', '-')}**")
        lines.append(f"   - Target: {item.get('target', '-')}")
        lines.append(f"   - Aksi/Solusi: {item.get('aksi', '-')}")
        lines.append(f"   - Alasan: {item.get('alasan', '-')}")
    if risk_rows:
        lines.extend(
            [
                "",
                "## Risiko yang Perlu Diwaspadai",
                "_Catatan: Berlaku sebagai saringan prospek baru; jika ada kontrak berjalan, lakukan evaluasi termin dan mitigasi piutang._",
                "",
            ]
        )
        for r in risk_rows:
            lines.append(
                f"- **{r['Entitas / Sinyal']}** ({r['Status Risiko']}): {r['Tindakan Pengamanan']}"
            )
    return "\n".join(lines)


def _build_primary_ai_prompt(mode: str, ai_context: str) -> str:
    if mode == "🎯 Fokus Peluang Sales":
        mode_instruction = """PERAN: Fokus 100% pada peluang akuisisi proyek dan penjualan B2B PLN Icon Plus.
ISI 3 KARTU WAJIB BEDA SUMBER SINYAL:
- Kartu 1: Sektor pertumbuhan kredit BI atau nilai investasi BKPM terbesar + produk yang cocok (manufaktur/logam -> fiber optic antar pabrik/SD-WAN/IoT; konstruksi -> konektivitas proyek/dedicated).
- Kartu 2: Sektor emiten IDX dengan total Revenue & Profit terbesar dan proporsi sehat tinggi + solusi ICT spesifik.
- Kartu 3: Momentum berita industri terbaru, ekspansi bursa, atau prospek izin usaha baru OJK + solusi (misal interkoneksi data center/cloud/jaringan awal).
Aturan "aksi": Nama produk/solusi PLN Icon Plus saja (frasa benda, TANPA kata kerja Tawarkan/Sediakan), maksimal 8 kata."""

    elif mode == "🛡️ Fokus Mitigasi Risiko":
        mode_instruction = """PERAN: Fokus 100% pada mitigasi risiko kredit, kepatuhan hukum, dan pengamanan kontrak B2B.
DILARANG KERAS membahas penawaran ekspansi sektor Otomotif, Konstruksi, atau berita Data Center di 3 kartu ini.
ISI 3 KARTU WAJIB 3 PILAR RISIKO BERBEDA:
- Kartu 1: Pengamanan kontrak dan termin pembayaran untuk emiten Modal Minus (sebut kode dari data) dan Utang Tinggi.
- Kartu 2: Saringan kepatuhan dan legalitas terhadap entitas Delisting (sebut kode dari data) dan Red Flag OJK.
- Kartu 3: Peluang layanan kepatuhan IT (keamanan siber, disaster recovery, jaringan aman) untuk sektor dengan rancangan regulasi OJK terbanyak (ambil langsung dari data Rancangan Regulasi OJK, JANGAN kaitkan dengan data lowongan kerja).
Aturan "aksi": Langkah pengamanan konkret untuk prospek baru tanpa mengasumsikan entitas sudah menjadi pelanggan aktif, maksimal 10 kata."""

    else:
        mode_instruction = """PERAN: Fokus pada ringkasan strategis untuk pimpinan (level manajemen), BUKAN sekadar daftar jualan.
ISI 3 KARTU WAJIB 3 PILAR LINTAS SEKTOR:
- Kartu 1: Arah makro dari realisasi investasi BKPM, pertumbuhan kredit usaha BI, dan neraca dagang.
- Kartu 2: Kekuatan korporasi dari proporsi emiten sehat IDX serta sektor dengan total Revenue & Profit tertinggi versus sinyal ekspansi bursa.
- Kartu 3: Keseimbangan momentum berita industri terbaru dengan arah rancangan regulasi OJK dan prospek izin baru (JANGAN jadikan jumlah lowongan kerja kecil sebagai bukti utama).
Aturan "aksi": Arahan prioritas manajemen yang lugas dan konkret, maksimal 10 kata."""

    return f"""Kamu adalah Analis Bisnis Senior PLN Icon Plus.
{mode_instruction}

ATURAN WAJIB:
1. Bahasa Indonesia bisnis yang lugas, baku, dan TANPA kiasan aneh. DILARANG menulis "pemenang kredit", "berkas tebal/raksasa", "defasiasi", atau "sektor modal minus". Gunakan istilah baku seperti "pendapatan dan laba kuat", "defisiensi modal", dan "emiten modal minus".
2. Gunakan HANYA angka, sektor, dan entitas dari DATA AKTUAL di bawah. Jangan mengarang nama perusahaan.
3. "judul" WAJIB berisi aksi + target spesifik (maksimal 6 kata), contoh: "Tawarkan fiber ke proyek konstruksi" atau "Amankan termin emiten modal minus". DILARANG menulis judul generik seperti "Sinyal Pasar dan Industri" atau "Momentum Makro".
4. DILARANG menggabungkan dua sumber data yang tidak berhubungan menjadi hubungan sebab-akibat (contoh: jangan mengaitkan Red Flag OJK dengan lowongan kerja Financial Services, dan jangan mencampur bukti kredit Konstruksi untuk menargetkan emiten Tambang).
5. Jangan berasumsi entitas berisiko sudah menjadi pelanggan aktif atau memiliki kontrak berjalan.
6. Tulis judul berita secara utuh jika menyebutnya.
7. Balas HANYA dengan objek JSON valid sesuai skema ini:
{{
  "kesimpulan": "1 kalimat tajam sesuai fokus mode ini, maksimal 22 kata",
  "kartu": [
    {{
      "judul": "Aksi + target spesifik, maksimal 6 kata",
      "target": "Nama sektor, segmen, atau kode entitas spesifik dari data",
      "aksi": "Isi sesuai aturan aksi di atas",
      "alasan": "Bukti data singkat (maksimal 2 angka) yang nyambung langsung dengan target, maksimal 22 kata"
    }}
  ]
}}
Isi "kartu" TEPAT 3 item.

DATA AKTUAL:
{ai_context}
"""


def _clean_aksi_text(aksi_raw: str, aksi_label: str) -> str:
    """Hilangkan kata kerja pembuka dobel jika label kartu adalah 'Tawarkan'."""
    cleaned = str(aksi_raw or "-").strip()
    if aksi_label == "Tawarkan":
        cleaned = re.sub(
            r"^(?:tawarkan|menawarkan|sediakan|menyediakan|berikan|memberikan|ajukan|usulkan|solusi\s+berupa)\s+",
            "",
            cleaned,
            flags=re.IGNORECASE,
        ).strip()
        if cleaned:
            cleaned = cleaned[0].upper() + cleaned[1:]
    return cleaned


def _render_ai_action_card(
    item: dict[str, Any],
    aksi_label: str,
    accent: str = "cyan",
) -> None:
    light = is_light_mode()
    if light:
        if accent == "red":
            border = "rgba(185, 28, 28, 0.36)"
            bg = "linear-gradient(155deg, rgba(220,38,38,0.09) 0%, #efeae1 78%)"
            title_color = "#b91c1c"
            tag_bg = "rgba(185, 28, 28, 0.13)"
            tag_txt = "#991b1b"
        else:
            border = "rgba(14, 116, 144, 0.34)"
            bg = "linear-gradient(155deg, rgba(14,116,144,0.10) 0%, #efeae1 78%)"
            title_color = "#0e7490"
            tag_bg = "rgba(4, 120, 87, 0.14)"
            tag_txt = "#065f46"
        target_color = "#1f1d1a"
        label_muted = "#524c44"
        alasan_color = "#3f3a34"
        divider_color = "#c7beb0"
    else:
        if accent == "red":
            border = "rgba(239, 91, 102, 0.45)"
            bg = "linear-gradient(155deg, rgba(239,91,102,0.10) 0%, rgba(16,25,52,0.88) 75%)"
            title_color = "#ff8a93"
            tag_bg = "rgba(239, 91, 102, 0.16)"
            tag_txt = "#ffb3b9"
        else:
            border = "rgba(55, 243, 255, 0.35)"
            bg = "linear-gradient(155deg, rgba(55,243,255,0.09) 0%, rgba(16,25,52,0.88) 75%)"
            title_color = "#67f5ff"
            tag_bg = "rgba(22, 184, 135, 0.18)"
            tag_txt = "#6ef3cb"
        target_color = "#e2e8f0"
        label_muted = "#9eb0c7"
        alasan_color = "#b8c6d9"
        divider_color = "rgba(148,163,184,0.16)"

    judul = html.escape(str(item.get("judul", "-")))
    target = html.escape(str(item.get("target", "-")))
    aksi = html.escape(_clean_aksi_text(item.get("aksi", "-"), aksi_label))
    alasan = html.escape(str(item.get("alasan", "-")))

    card_html = (
        f'<div style="background:{bg};border:1px solid {border};border-radius:12px;'
        f'padding:13px 15px;min-height:176px;display:flex;flex-direction:column;'
        f'justify-content:space-between;box-sizing:border-box;">'
        f"<div>"
        f'<div style="color:{title_color};font-size:0.96rem;font-weight:800;margin-bottom:6px;">{judul}</div>'
        f'<div style="font-size:0.82rem;color:{target_color};margin-bottom:7px;line-height:1.35;">'
        f'<strong style="color:{label_muted};">Target:</strong> {target}</div>'
        f'<div style="margin-bottom:8px;">'
        f'<span style="display:inline-block;background:{tag_bg};color:{tag_txt};'
        f'font-size:0.78rem;font-weight:700;padding:3px 9px;border-radius:8px;line-height:1.3;">'
        f"{html.escape(aksi_label)}: {aksi}</span></div>"
        f"</div>"
        f'<div style="font-size:0.80rem;color:{alasan_color};line-height:1.38;'
        f'border-top:1px solid {divider_color};padding-top:7px;">{alasan}</div>'
        f"</div>"
    )
    st.markdown(card_html, unsafe_allow_html=True)


@st.fragment
def _render_ai_executive_panel(
    ai_context: str,
    risk_rows: list[dict[str, str]],
) -> None:
    context_hash = hashlib.sha256(ai_context.encode("utf-8")).hexdigest()[:12]
    light = is_light_mode()

    with st.container(border=True):
        st.markdown("#### ✨ AI Executive Summary (Lintas Sektor)")
        st.caption(
            "Pilih sudut pandang analisis lalu klik Generate untuk merangkum peluang, kinerja emiten, dan risiko lintas sektor secara otomatis (on-demand)."
        )

        ctrl_mode, ctrl_btn = st.columns([2.2, 1.0], vertical_alignment="center")
        with ctrl_mode:
            selected_mode = (
                st.segmented_control(
                    "Fokus Analisis AI",
                    options=AI_MODES,
                    default=AI_MODES[0],
                    label_visibility="collapsed",
                    width="stretch",
                    key="overview_ai_mode",
                )
                or AI_MODES[0]
            )
        with ctrl_btn:
            generate_clicked = st.button(
                "✨ Generate AI Insight",
                type="primary",
                width="stretch",
                key="overview_btn_generate_ai",
            )

        mode_key = hashlib.sha256(f"{selected_mode}|{context_hash}".encode("utf-8")).hexdigest()[:14]
        main_cache_key = f"overview_ai_json_v4_{mode_key}"

        result_area = st.container()

        if generate_clicked and main_cache_key not in st.session_state:
            with result_area:
                with st.spinner(f"Menyusun {selected_mode}..."):
                    try:
                        prompt = _build_primary_ai_prompt(selected_mode, ai_context)
                        raw_resp = generate_ai_summary(
                            prompt,
                            max_output_tokens=550,
                            response_mime_type="application/json",
                        )
                        st.session_state[main_cache_key] = raw_resp
                    except Exception as exc:
                        st.error(f"Gagal menghasilkan AI Insight: {exc}")

        if main_cache_key in st.session_state:
            raw_output = st.session_state[main_cache_key]
            parsed = _parse_ai_json(raw_output)

            with result_area:
                st.markdown(
                    '<hr style="border:none;border-top:1px solid var(--sg-divider);margin:4px 0 12px 0;">',
                    unsafe_allow_html=True,
                )
                if parsed is None:
                    st.markdown(raw_output)
                    dl_content = raw_output
                else:
                    is_risk_mode = selected_mode == "🛡️ Fokus Mitigasi Risiko"
                    if light:
                        banner_border = "#dc2626" if is_risk_mode else "#0284c7"
                        banner_bg = (
                            "rgba(239, 68, 68, 0.10)" if is_risk_mode else "rgba(14, 165, 233, 0.11)"
                        )
                        banner_text = "#0f172a"
                    else:
                        banner_border = (
                            "rgba(239,91,102,0.55)" if is_risk_mode else "rgba(55,243,255,0.45)"
                        )
                        banner_bg = (
                            "rgba(239,91,102,0.12)" if is_risk_mode else "rgba(55,243,255,0.10)"
                        )
                        banner_text = "#f1f5f9"

                    kesimpulan = html.escape(str(parsed.get("kesimpulan", "")))

                    st.markdown(
                        f'<div style="background:{banner_bg};border-left:4px solid {banner_border};'
                        f"border-radius:8px;padding:10px 14px;margin-bottom:12px;"
                        f'color:{banner_text};font-size:0.93rem;font-weight:600;line-height:1.4;">'
                        f"💡 {kesimpulan}</div>",
                        unsafe_allow_html=True,
                    )

                    if selected_mode == "🛡️ Fokus Mitigasi Risiko":
                        aksi_label = "Mitigasi"
                    elif selected_mode == "🎯 Fokus Peluang Sales":
                        aksi_label = "Tawarkan"
                    else:
                        aksi_label = "Arahan"

                    cards = parsed.get("kartu", [])[:3]
                    if cards:
                        cols = st.columns(len(cards), gap="medium")
                        for col, item in zip(cols, cards):
                            with col:
                                _render_ai_action_card(
                                    item,
                                    aksi_label=aksi_label,
                                    accent="red" if is_risk_mode else "cyan",
                                )

                    if risk_rows:
                        st.markdown("<div style='height:10px;'></div>", unsafe_allow_html=True)
                        with st.expander(
                            f"⚠️ Risiko yang Perlu Diwaspadai ({len(risk_rows)} Poin)",
                            expanded=False,
                        ):
                            st.caption(
                                "Berlaku sebagai saringan prospek baru; jika entitas memiliki kontrak berjalan, lakukan evaluasi termin dan mitigasi piutang."
                            )
                            st.dataframe(
                                pd.DataFrame(risk_rows),
                                hide_index=True,
                                width="stretch",
                            )

                    dl_content = _ai_json_to_markdown(selected_mode, parsed, risk_rows)

                st.markdown("<div style='height:6px;'></div>", unsafe_allow_html=True)
                c_cap, c_dl = st.columns([3.0, 1.0], vertical_alignment="center")
                with c_cap:
                    st.caption(f"Fokus aktif: {selected_mode} · Tersimpan di sesi ini.")
                with c_dl:
                    st.download_button(
                        "📥 Unduh Brief (.md)",
                        data=dl_content,
                        file_name=f"ai_overview_{mode_key}.md",
                        mime="text/markdown",
                        width="stretch",
                        key=f"dl_{main_cache_key}",
                    )


# ============================================================================
# MAIN RENDER FUNCTION
# ============================================================================
def render() -> None:
    render_page_header(
        "🏠 Executive Overview — Sector Growth & Risk Intelligence",
        "Ringkasan lintas sektor untuk membaca peluang proyek, kinerja revenue & profit emiten, serta sinyal risiko utama.",
        tags=["BKPM", "BI SEKI", "BPS Exim", "Job Portals", "IDX", "OJK"],
    )

    snapshot = _load_overview_snapshot()
    errors = snapshot["errors"]

    # ------------------------------------------------------------------------
    # 0. FILTER SEKTOR TERPADU (DEFAULT: SEMUA SEKTOR / NASIONAL)
    # ------------------------------------------------------------------------
    with st.container(border=True):
        selected_macro_sector = st.selectbox(
            "Filter Sektor Usaha (Lintas Sumber)",
            options=MACRO_SECTOR_OPTIONS,
            index=0,
            help=(
                "7 kelompok sektor makro hasil pemetaan lintas standar (KBLI BI, 23 Sektor BKPM, dan 11 Sektor IDX-IC). "
                "Neraca Dagang (BPS) & Radar Risiko OJK tetap berskala nasional."
            ),
            key="overview_macro_sector_filter",
        )
        if selected_macro_sector == ALL_SECTORS_LABEL:
            filter_note_html = (
                "Pilih satu sektor untuk menyaring "
                "<strong>Investasi BKPM</strong>, <strong>Kredit Usaha BI</strong>, "
                "dan <strong>Emiten IDX</strong> sekaligus."
            )
        else:
            filter_note_html = (
                f"Menyaring <strong>Investasi BKPM</strong>, <strong>Kredit Usaha BI</strong>, "
                f"dan <strong>Emiten IDX</strong> pada sektor <strong>{html.escape(selected_macro_sector)}</strong> "
                "(Neraca Dagang BPS &amp; Red Flag OJK tetap nasional)."
            )
        st.markdown(
            f'<div style="color:var(--sg-text);font-size:0.86rem;font-weight:500;'
            f'margin:4px 0 8px 2px;line-height:1.45;">{filter_note_html}</div>',
            unsafe_allow_html=True,
        )

    is_sector_filtered = selected_macro_sector != ALL_SECTORS_LABEL

    bkpm_metrics = _prepare_bkpm_metrics(snapshot["bkpm_recent"], selected_macro_sector)
    bi_metrics = _prepare_bi_metrics(snapshot["bi"], selected_macro_sector)
    idx_metrics = _prepare_idx_metrics(snapshot["idx_fin"], selected_macro_sector)

    ojk_p_df = snapshot["ojk_p"].copy()
    if not ojk_p_df.empty:
        ojk_p_df["tanggal_rilis"] = pd.to_datetime(ojk_p_df["tanggal_rilis"], errors="coerce")
        ojk_p_df["url_efektif"] = ojk_p_df.apply(_pick_url, axis=1)

    ojk_r_df = snapshot["ojk_r"].copy()
    ca_df = snapshot["ca"].copy()
    if not ca_df.empty:
        ca_df["tanggal_pencatatan"] = pd.to_datetime(ca_df["tanggal_pencatatan"], errors="coerce")
        ca_df["der_ratio"] = pd.to_numeric(ca_df["der_ratio"], errors="coerce")

    trade_latest = snapshot["trade_latest"]
    trade_hs2 = snapshot["trade_hs2"]
    talent_sum = snapshot["talent_sum"]
    talent_top = snapshot["talent_top"]
    news_sum = snapshot["news_sum"]
    news_latest = snapshot["news_latest"]

    # Agregasi OJK & Bursa (tetap nasional agar transparan)
    ojk_prospek_df = (
        ojk_p_df[ojk_p_df["kategori_pengumuman"] == "Prospek Baru (Izin Usaha Baru)"]
        if not ojk_p_df.empty
        else pd.DataFrame()
    )
    ojk_redflag_df = (
        ojk_p_df[ojk_p_df["kategori_pengumuman"] == "Red Flag (Sanksi / Cabut Izin / Tutup)"]
        if not ojk_p_df.empty
        else pd.DataFrame()
    )
    ca_delist_df = (
        ca_df[ca_df["kategori_sinyal"] == "Risiko Tinggi (Delisting)"]
        if not ca_df.empty
        else pd.DataFrame()
    )
    ca_ekspansi_df = (
        ca_df[ca_df["kategori_sinyal"] == "Sinyal Ekspansi / Pendanaan"]
        if not ca_df.empty
        else pd.DataFrame()
    )

    ojk_prospek_cnt = len(ojk_prospek_df)
    ojk_redflag_cnt = len(ojk_redflag_df)
    ca_delist_cnt = len(ca_delist_df)
    ca_ekspansi_cnt = len(ca_ekspansi_df)

    # ------------------------------------------------------------------------
    # 1. BARIS 1 — 6 KARTU KPI BERWARNA + PENJELASAN RAMAH NON-FINANSIAL
    # ------------------------------------------------------------------------
    st.caption("💡 Arahkan kursor ke setiap kartu di bawah untuk melihat penjelasan istilah.")
    # Tata letak 3 + 3: baris 1 = BKPM, Kredit BI, Neraca Dagang;
    # baris 2 = Emiten Sehat, Lowongan Kerja Aktif, Radar Risiko (paling kanan).
    r1_c1, r1_c2, r1_c3 = st.columns(3, gap="medium")

    bkpm_period = bkpm_metrics["period_label"]
    inv_total = bkpm_metrics["total_t"]
    if inv_total is not None:
        with r1_c1:
            render_kpi_card(
                f"Investasi BKPM ({bkpm_period})",
                format_rp_triliun(inv_total, 1),
                f"PMA {format_id_number(bkpm_metrics['pma_share'], 0)}% · PMDN {format_id_number(bkpm_metrics['pmdn_share'], 0)}%",
                accent="cyan",
                subnote=(
                    f"Realisasi investasi {selected_macro_sector}"
                    if is_sector_filtered
                    else "Modal asing (PMA) & dalam negeri (PMDN)"
                ),
                tooltip=(
                    "Total realisasi penanaman modal (BKPM) pada triwulan terakhir. "
                    "PMA = Penanaman Modal Asing; PMDN = Penanaman Modal Dalam Negeri. "
                    "Realisasi investasi yang tinggi menandakan ekspansi pabrik, proyek, dan kebutuhan infrastruktur baru."
                ),
            )
    else:
        with r1_c1:
            render_kpi_card(
                "Investasi BKPM",
                "—",
                "Data belum tersedia" if not errors["bkpm"] else "Gagal memuat BKPM",
                accent="slate",
            )

    if bi_metrics["total_t"] is not None:
        yoy_val = bi_metrics["yoy_pct"]
        yoy_txt = f"{format_pct(yoy_val)} YoY" if yoy_val is not None else "YoY N/A"
        kredit_accent = "cyan" if (yoy_val is None or yoy_val >= 0) else "amber"
        with r1_c2:
            render_kpi_card(
                f"Kredit Usaha B2B ({bi_metrics['periode_label']})",
                format_rp_triliun(bi_metrics["total_t"], 1),
                yoy_txt,
                accent=kredit_accent,
                subnote=(
                    f"Pinjaman bank sektor {selected_macro_sector}"
                    if is_sector_filtered
                    else "Pinjaman bank ke korporasi (vs tahun lalu)"
                ),
                tooltip=(
                    "Total kredit perbankan khusus Lapangan Usaha / B2B dari Bank Indonesia (SEKI). "
                    "Angka YoY (Year-on-Year) menunjukkan persentase kenaikan dibanding bulan yang sama tahun sebelumnya."
                ),
            )
    else:
        with r1_c2:
            render_kpi_card(
                "Kredit Usaha B2B (BI)",
                "—",
                "Data belum tersedia" if not errors["bi"] else "Gagal memuat BI",
                accent="slate",
            )

    if not trade_latest.empty:
        t_row = trade_latest.iloc[0]
        trade_period = _fmt_month_id(t_row["periode_date"])
        tb_usd = pd.to_numeric(t_row["neraca_perdagangan_usd"], errors="coerce")
        ekspor_usd = pd.to_numeric(t_row["nilai_ekspor_usd"], errors="coerce")
        impor_usd = pd.to_numeric(t_row["nilai_impor_usd"], errors="coerce")

        if pd.notna(tb_usd):
            tb_bil = float(tb_usd) / 1_000_000_000.0
            sign_prefix = "+" if tb_bil > 0 else ("-" if tb_bil < 0 else "")
            tb_val_str = f"{sign_prefix}USD {format_id_number(abs(tb_bil), 2)} Miliar"

            eksp_str = (
                f"${format_id_number(float(ekspor_usd) / 1e9, 1)} Miliar"
                if pd.notna(ekspor_usd)
                else "-"
            )
            imp_str = (
                f"${format_id_number(float(impor_usd) / 1e9, 1)} Miliar"
                if pd.notna(impor_usd)
                else "-"
            )

            if tb_bil > 0:
                tb_status = "Surplus Perdagangan"
                tb_accent = "green"
                tb_subnote = (
                    f"Ekspor {eksp_str} > Impor {imp_str}"
                    if pd.notna(ekspor_usd) and pd.notna(impor_usd)
                    else "Nilai ekspor lebih besar dari impor (Nasional)"
                )
            elif tb_bil < 0:
                tb_status = "Defisit Perdagangan"
                tb_accent = "red"
                tb_subnote = (
                    f"Impor {imp_str} > Ekspor {eksp_str}"
                    if pd.notna(ekspor_usd) and pd.notna(impor_usd)
                    else "Nilai impor lebih besar dari ekspor (Nasional)"
                )
            else:
                tb_status = "Seimbang"
                tb_accent = "slate"
                tb_subnote = "Nilai ekspor setara dengan impor (Nasional)"

            if is_sector_filtered:
                tb_subnote += " · Nasional"
        else:
            tb_val_str = "—"
            tb_status = "N/A"
            tb_accent = "slate"
            tb_bil = None
            tb_subnote = "Data neraca perdagangan tidak tersedia"

        with r1_c3:
            render_kpi_card(
                f"Neraca Dagang ({trade_period})",
                tb_val_str,
                tb_status,
                accent=tb_accent,
                subnote=tb_subnote,
                tooltip=(
                    "Neraca Perdagangan (BPS) = Nilai Ekspor dikurangi Nilai Impor Indonesia pada bulan tersebut "
                    "(dalam Miliar Dolar AS / Billion USD). Surplus berarti nilai ekspor lebih besar daripada impor "
                    "(aliran devisa masuk bersih dan aktivitas ekspor-impor yang positif). "
                    + (
                        f"Komoditas ekspor terbesar bulan ini: HS {trade_hs2.iloc[0]['kode_hs']} "
                        f"({trade_hs2.iloc[0]['deskripsi_hs']})."
                        if not trade_hs2.empty
                        else ""
                    )
                ),
            )
    else:
        trade_period = "-"
        tb_bil = None
        tb_status = "-"
        with r1_c3:
            render_kpi_card(
                "Neraca Dagang (BPS)",
                "—",
                "Data belum tersedia" if not errors["trade"] else "Gagal memuat Trade",
                accent="slate",
            )
    st.markdown("<div style='height: 16px;'></div>", unsafe_allow_html=True)

    r2_c1, r2_c2, r2_c3 = st.columns(3, gap="medium")

    idx_period = idx_metrics["period_label"]
    idx_card_title = f"Emiten Sehat ({idx_period})" if idx_period != "-" else "Emiten Sehat (IDX)"

    with r2_c1:
        if idx_metrics["total"] > 0 and idx_metrics["sehat_pct"] is not None:
            subnote_idx = "Modal bersih positif (Ekuitas > 0) & total utang ≤ 2x ekuitas"
            render_kpi_card(
                idx_card_title,
                f"{format_id_number(idx_metrics['sehat_pct'], 0)}% Sehat",
                f"{idx_metrics['sehat']:,} / {idx_metrics['total']:,} Perusahaan",
                accent="green",
                subnote=subnote_idx,
                tooltip=(
                    f"Periode {idx_period} ({idx_metrics['total']:,} emiten korporasi IDX). "
                    "Label 'Sehat' dihitung otomatis dari Laporan Keuangan (Neraca) IDX, bukan label bawaan bursa. "
                    "Kriteria: Ekuitas (modal bersih) > 0 dan Debt-to-Equity Ratio "
                    "(DER = Total Liabilitas / Total Ekuitas) ≤ 2,0x ekuitas "
                    "(total utang tidak melebihi 2 kali modal bersih)."
                ),
            )
            _render_card_note(subnote_idx)
        else:
            render_kpi_card(
                idx_card_title,
                "—",
                "Tidak ada emiten pada sektor ini" if not errors["idx"] else "Gagal memuat IDX",
                accent="slate",
            )

    # Baris 2 tengah: Lowongan Kerja Aktif (Talent & Trade — Job Portals + Career Pages)
    talent_sum_df = snapshot["talent_sum"]
    talent_top_df = snapshot["talent_top"]
    talent_src_note, talent_src_detail = _talent_source_texts(snapshot.get("talent_src", pd.DataFrame()))
    with r2_c2:
        if not talent_sum_df.empty:
            kpi_jobs = int(talent_sum_df.iloc[0]["total_lowongan"] or 0)
            kpi_comp = int(talent_sum_df.iloc[0]["total_perusahaan"] or 0)
            kpi_career = int(talent_sum_df.iloc[0]["career_open_count"] or 0)
            kpi_sector = (
                f"Sektor tersibuk: {_short_text(talent_top_df.iloc[0]['sector'], 32)} "
                f"({int(talent_top_df.iloc[0]['total_lowongan']):,} lowongan)"
                if not talent_top_df.empty
                else "Job Portals & Career Pages"
            )
            _render_purple_kpi_card(
                "Lowongan Kerja Aktif",
                f"{format_id_number(kpi_jobs, 0)} Lowongan",
                f"{format_id_number(kpi_comp, 0)} Perusahaan",
                tooltip=(
                    "Jumlah lowongan kerja yang masih OPEN dari Job Portals dan Career Pages "
                    f"resmi perusahaan ({kpi_career:,} dari Career Pages). "
                    f"Rincian per sumber — {talent_src_detail}. "
                    + (
                        f"Sektor industri tersibuk: {talent_top_df.iloc[0]['sector']} "
                        f"({int(talent_top_df.iloc[0]['total_lowongan']):,} lowongan). "
                        if not talent_top_df.empty
                        else ""
                    )
                    + "Banyaknya lowongan menandakan perusahaan sedang ekspansi dan menambah tenaga kerja."
                ),
            )
            _render_card_note(kpi_sector + (" · Nasional" if is_sector_filtered else ""))
            _render_card_note(talent_src_note)
        else:
            render_kpi_card(
                "Lowongan Kerja Aktif",
                "—",
                "Data belum tersedia" if not errors["talent"] else "Gagal memuat Talent",
                accent="slate",
            )

    with r2_c3:
        if not errors["ojk"] or not errors["ca"]:
            total_risk_signals = ojk_redflag_cnt + ca_delist_cnt
            subnote_risk = (
                "Red Flag = sanksi/cabut izin OJK · Delisting = keluar bursa"
                + (" (Nasional)" if is_sector_filtered else "")
            )
            render_kpi_card(
                "Radar Risiko (OJK & IDX)",
                f"{total_risk_signals:,} Sinyal",
                f"{ojk_redflag_cnt} Red Flag · {ca_delist_cnt} Delisting",
                accent="red" if total_risk_signals > 0 else "green",
                subnote=subnote_risk,
                tooltip=(
                    f"Total {total_risk_signals:,} sinyal kewaspadaan gabungan dari 2 sumber resmi: "
                    f"(1) {ojk_redflag_cnt:,} Red Flag OJK = pengumuman sanksi administratif, perintah tindakan tertentu, pembubaran, atau pencabutan izin usaha; "
                    f"(2) {ca_delist_cnt:,} Aksi Delisting IDX = penghapusan pencatatan saham emiten dari bursa. "
                    f"Di sisi peluang, tercatat {ojk_prospek_cnt:,} izin baru OJK dan {ca_ekspansi_cnt:,} aksi galang dana bursa."
                ),
            )
            _render_card_note(subnote_risk)
        else:
            render_kpi_card(
                "Radar Risiko (OJK & IDX)",
                "—",
                "Gagal memuat OJK/Bursa",
                accent="slate",
            )

    st.divider()

    # ------------------------------------------------------------------------
    # 2. BAGIAN TENGAH ATAS — SINYAL PELUANG TERATAS (2 CHART TOP 5 + AI SUMMARY + TABEL SEKTOR IDX)
    # ------------------------------------------------------------------------
    st.subheader("🟢 Sinyal Peluang Teratas")

    opp_left, opp_right = st.columns(2, gap="large")
    top5_kbli = bi_metrics["top5_kbli"]
    light = is_light_mode()
    grid_col = "rgba(15, 23, 42, 0.10)" if light else "rgba(157,168,191,0.12)"
    title_col = "#342f2a" if light else "#ecf7ff"

    # Kiri: Top 5 Sektor Kredit Usaha Tumbuh Tercepat (BI SEKI)
    with opp_left:
        with st.container(border=True, height=410):
            st.markdown(
                f'<div style="min-height:40px;display:flex;align-items:center;'
                f'font-size:1.0rem;font-weight:700;color:var(--sg-text);line-height:1.25;">'
                f'🏦 Top 5 Sektor Kredit Usaha Tumbuh Tercepat (% YoY, {html.escape(bi_metrics["periode_label"])})'
                f'</div>',
                unsafe_allow_html=True,
            )
            st.markdown(
                '<div style="color:var(--sg-subtext);font-size:0.78rem;min-height:22px;margin-bottom:4px;">'
                'Klasifikasi KBLI (Bank Indonesia) · YoY = dibanding bulan sama tahun lalu</div>',
                unsafe_allow_html=True,
            )

            if errors["bi"]:
                st.warning(f"Data kredit sektor BI belum dapat dimuat: {errors['bi']}")
            elif top5_kbli.empty:
                st.info("Belum ada data pertumbuhan kredit sektor KBLI pada filter ini.")
            else:
                plot_kbli = top5_kbli.sort_values("yoy_growth_pct", ascending=True).copy()
                plot_kbli["label_pendek"] = plot_kbli["sektor_kbli"].astype(str).apply(
                    lambda s: _short_text(s, 28)
                )
                plot_kbli["bar_text"] = plot_kbli.apply(
                    lambda r: f"{r['yoy_growth_pct']:+.1f}% (Rp {r['kredit_triliun_rp']:,.1f} T)",
                    axis=1,
                )
                bi_x_range, bi_x_mid = _calc_axis_layout(plot_kbli["yoy_growth_pct"], high_mult=1.4)

                fig_bi = px.bar(
                    plot_kbli,
                    x="yoy_growth_pct",
                    y="label_pendek",
                    orientation="h",
                    text="bar_text",
                    custom_data=["sektor_kbli", "kredit_triliun_rp"],
                    color="yoy_growth_pct",
                    color_continuous_scale=[COLORS["blue"], COLORS["green"]],
                )
                fig_bi.update_traces(
                    width=0.52,
                    textposition="outside",
                    cliponaxis=False,
                    hovertemplate=(
                        "<b>%{customdata[0]}</b><br>"
                        "Pertumbuhan Kredit (YoY): %{x:+.2f}%<br>"
                        "Total Kredit: Rp %{customdata[1]:,.2f} T<extra></extra>"
                    ),
                )
                apply_plotly_theme(fig_bi, transparent_plot=True)
                fig_bi.update_layout(
                    font=dict(size=11, color=title_col),
                    height=290,
                    bargap=0.45,
                    margin=dict(l=8, r=16, t=10, b=48),
                    xaxis=dict(
                        title=dict(text=""),
                        range=bi_x_range,
                        gridcolor=grid_col,
                        zeroline=False,
                    ),
                    yaxis=dict(title=dict(text=""), showgrid=False),
                    coloraxis_showscale=False,
                    annotations=[
                        dict(
                            text="Pertumbuhan Tahunan / YoY (%)",
                            xref="x",
                            yref="paper",
                            x=bi_x_mid,
                            y=-0.19,
                            xanchor="center",
                            yanchor="top",
                            showarrow=False,
                            font=dict(size=12, color=title_col),
                        )
                    ],
                )
                st.plotly_chart(fig_bi, width="stretch", key="overview_top5_kbli_chart")

    # Kanan: Top 5 Sektor Investasi BKPM (Judul utuh, tinggi & warna seragam dengan kiri)
    with opp_right:
        with st.container(border=True, height=410):
            bk_hdr, bk_mode = st.columns([1.2, 1.0], vertical_alignment="center")
            with bk_hdr:
                st.markdown(
                    f'<div style="min-height:40px;display:flex;align-items:center;'
                    f'font-size:1.0rem;font-weight:700;color:var(--sg-text);line-height:1.25;">'
                    f'📈 Top 5 Sektor Investasi BKPM ({html.escape(bkpm_period)})'
                    f'</div>',
                    unsafe_allow_html=True,
                )
            with bk_mode:
                bkpm_metric_mode = (
                    st.segmented_control(
                        "Urutkan Investasi",
                        options=["Nilai (Rp T)", "Tumbuh (%)"],
                        default="Nilai (Rp T)",
                        label_visibility="collapsed",
                        width="stretch",
                        key="overview_bkpm_chart_mode",
                    )
                    or "Nilai (Rp T)"
                )

            st.markdown(
                '<div style="color:var(--sg-subtext);font-size:0.78rem;min-height:22px;margin-bottom:4px;">'
                'Klasifikasi Subsektor BKPM · QoQ = dibanding triwulan sebelumnya</div>',
                unsafe_allow_html=True,
            )

            if errors["bkpm"]:
                st.warning(f"Data BKPM belum dapat dimuat: {errors['bkpm']}")
            elif bkpm_metrics["top5_by_value"].empty:
                st.info("Belum ada data realisasi investasi BKPM pada filter ini.")
            else:
                if bkpm_metric_mode == "Nilai (Rp T)":
                    plot_bkpm = bkpm_metrics["top5_by_value"].sort_values("cur_t", ascending=True).copy()
                    plot_bkpm["label_pendek"] = plot_bkpm["subsektor"].astype(str).apply(
                        lambda s: _short_text(s, 28)
                    )
                    plot_bkpm["bar_text"] = plot_bkpm.apply(
                        lambda r: (
                            f"Rp {r['cur_t']:,.1f} T ({r['growth_qoq_pct']:+.1f}% QoQ)"
                            if pd.notna(r["growth_qoq_pct"])
                            else f"Rp {r['cur_t']:,.1f} T"
                        ),
                        axis=1,
                    )
                    x_col = "cur_t"
                    x_title = "Nilai Realisasi Investasi (Rp Triliun)"
                    hover_tpl = (
                        "<b>%{customdata[0]}</b><br>"
                        "Realisasi Investasi: Rp %{x:,.2f} T<br>"
                        "Pertumbuhan QoQ: %{customdata[1]}<extra></extra>"
                    )
                    plot_bkpm["extra_hover"] = plot_bkpm["growth_qoq_pct"].apply(
                        lambda v: f"{v:+.1f}%" if pd.notna(v) else "N/A"
                    )
                else:
                    plot_bkpm = bkpm_metrics["top5_by_qoq"].sort_values("growth_qoq_pct", ascending=True).copy()
                    plot_bkpm["label_pendek"] = plot_bkpm["subsektor"].astype(str).apply(
                        lambda s: _short_text(s, 28)
                    )
                    plot_bkpm["bar_text"] = plot_bkpm.apply(
                        lambda r: f"{r['growth_qoq_pct']:+.1f}% (Rp {r['cur_t']:,.1f} T)",
                        axis=1,
                    )
                    x_col = "growth_qoq_pct"
                    x_title = "Pertumbuhan Triwulanan / QoQ (%)"
                    hover_tpl = (
                        "<b>%{customdata[0]}</b><br>"
                        "Pertumbuhan QoQ: %{x:+.1f}%<br>"
                        "Realisasi Investasi: Rp %{customdata[1]}<extra></extra>"
                    )
                    plot_bkpm["extra_hover"] = plot_bkpm["cur_t"].apply(lambda v: f"{v:,.2f} T")

                bk_x_range, bk_x_mid = _calc_axis_layout(plot_bkpm[x_col], high_mult=1.55)

                fig_bkpm = px.bar(
                    plot_bkpm,
                    x=x_col,
                    y="label_pendek",
                    orientation="h",
                    text="bar_text",
                    custom_data=["subsektor", "extra_hover"],
                    color=x_col,
                    color_continuous_scale=[COLORS["blue"], COLORS["green"]],
                )
                fig_bkpm.update_traces(
                    width=0.52,
                    textposition="outside",
                    cliponaxis=False,
                    hovertemplate=hover_tpl,
                )
                apply_plotly_theme(fig_bkpm, transparent_plot=True)
                fig_bkpm.update_layout(
                    font=dict(size=11, color=title_col),
                    height=290,
                    bargap=0.45,
                    margin=dict(l=8, r=16, t=10, b=48),
                    xaxis=dict(
                        title=dict(text=""),
                        range=bk_x_range,
                        gridcolor=grid_col,
                        zeroline=False,
                    ),
                    yaxis=dict(title=dict(text=""), showgrid=False),
                    coloraxis_showscale=False,
                    annotations=[
                        dict(
                            text=x_title,
                            xref="x",
                            yref="paper",
                            x=bk_x_mid,
                            y=-0.19,
                            xanchor="center",
                            yanchor="top",
                            showarrow=False,
                            font=dict(size=12, color=title_col),
                        )
                    ],
                )
                st.plotly_chart(fig_bkpm, width="stretch", key="overview_top5_bkpm_chart")

    # ------------------------------------------------------------------------
    # SIAPKAN RINGKASAN TEMUAN TERBARU (UNTUK AI PANEL & GRID 2x2)
    # ------------------------------------------------------------------------
    bkpm_top_val = bkpm_metrics["top5_by_value"]
    top_bkpm_txt = (
        f"{_short_text(bkpm_top_val.iloc[0]['subsektor'], 34)} (Rp {float(bkpm_top_val.iloc[0]['cur_t']):,.1f} T)"
        if not bkpm_top_val.empty
        else "data investasi subsektor tersedia"
    )
    top_kbli_txt = (
        f"{_short_text(top5_kbli.iloc[0]['sektor_kbli'], 30)} ({float(top5_kbli.iloc[0]['yoy_growth_pct']):+.1f}% YoY)"
        if not top5_kbli.empty
        else "data kredit perbankan tersedia"
    )
    macro_finding_html = (
        f"Investasi terbesar: <strong style='color:var(--sg-text);'>{html.escape(top_bkpm_txt)}</strong> · "
        f"Kredit B2B tercepat: <strong style='color:var(--sg-text);'>{html.escape(top_kbli_txt)}</strong>."
    )

    if not ojk_r_df.empty:
        top_reg = ojk_r_df.iloc[0]
        satker_name = SATKER_SHORT.get(str(top_reg["satker"]), str(top_reg["satker"]))
        reg_cnt = int(top_reg["jumlah"])
        reg_finding_html = (
            f"Rancangan aturan terbanyak di <strong style='color:var(--sg-text);'>{html.escape(satker_name)}</strong> "
            f"({reg_cnt:,} dokumen), disertai <strong style='color:var(--sg-text);'>{ca_ekspansi_cnt:,} aksi galang dana</strong> bursa."
        )
    else:
        reg_finding_html = (
            f"Tercatat <strong style='color:var(--sg-text);'>{ojk_prospek_cnt:,} izin baru OJK</strong> dan "
            f"<strong style='color:var(--sg-text);'>{ojk_redflag_cnt:,} peringatan Red Flag</strong>."
        )

    # Sama dengan halaman Talent & Trade: Job Portals + Career Pages OPEN.
    open_jobs = int(talent_sum.iloc[0]["total_lowongan"] or 0) if not talent_sum.empty else 0
    open_comp = int(talent_sum.iloc[0]["total_perusahaan"] or 0) if not talent_sum.empty else 0
    top_hire_sector = (
        f"{talent_top.iloc[0]['sector']} ({int(talent_top.iloc[0]['total_lowongan']):,} lowongan)"
        if not talent_top.empty
        else "berbagai sektor"
    )
    top_hs2_txt = (
        f"HS {trade_hs2.iloc[0]['kode_hs']} ({_short_text(trade_hs2.iloc[0]['deskripsi_hs'], 28)})"
        if not trade_hs2.empty
        else "data komoditas HS2 tersedia"
    )
    talent_finding_html = (
        f"<strong style='color:var(--sg-text);'>{open_jobs:,} lowongan</strong> dari "
        f"<strong style='color:var(--sg-text);'>{open_comp:,} perusahaan</strong> "
        f"(sektor industri tersibuk: {html.escape(top_hire_sector)}) · "
        f"Ekspor terbesar: {html.escape(top_hs2_txt)}."
    )

    if not news_sum.empty and pd.notna(news_sum.iloc[0]["total_articles"]):
        total_news = int(news_sum.iloc[0]["total_articles"] or 0)
        recent_news = int(news_sum.iloc[0]["recent_14d"] or 0)
        latest_news_dt = _fmt_date_id(news_sum.iloc[0]["latest_pub"])
        headline_full = str(news_latest.iloc[0]["judul"]).strip() if not news_latest.empty else ""
        headline_raw = _short_text(headline_full, 48) if headline_full else ""
        headline_html = (
            f' — terbaru: <em>"{html.escape(headline_raw)}"</em>' if headline_raw else ""
        )
        news_finding_html = (
            f"<strong style='color:var(--sg-text);'>{total_news:,} artikel</strong> "
            f"(<strong style='color:var(--sg-text);'>{recent_news:,}</strong> dalam 14 hari terakhir, "
            f"update {html.escape(latest_news_dt)}){headline_html}."
        )
        news_finding_plain = (
            f"{total_news:,} artikel ({recent_news:,} dalam 14 hari terakhir, update {latest_news_dt})"
            + (f' — judul berita terbaru: "{headline_full}"' if headline_full else "")
        )
    else:
        news_finding_html = "Ringkasan berita AI, Data Center, dan IT Enterprise siap ditelusuri."
        news_finding_plain = news_finding_html

    # ------------------------------------------------------------------------
    # 3. BARIS AI EXECUTIVE SUMMARY (TEPAT DI BAWAH CHART SINYAL PELUANG TERATAS)
    # ------------------------------------------------------------------------
    top_kbli_lines = (
        "; ".join(
            f"{r['sektor_kbli']} ({r['yoy_growth_pct']:+.1f}% YoY, Rp {r['kredit_triliun_rp']:,.1f} T)"
            for _, r in top5_kbli.head(3).iterrows()
        )
        if not top5_kbli.empty
        else "tidak tersedia"
    )
    top_bkpm_lines = (
        "; ".join(
            f"{r['subsektor']} (Rp {float(r['cur_t']):,.2f} T"
            + (f", {float(r['growth_qoq_pct']):+.1f}% QoQ)" if pd.notna(r["growth_qoq_pct"]) else ")")
            for _, r in bkpm_top_val.head(3).iterrows()
        )
        if not bkpm_top_val.empty
        else "tidak tersedia"
    )
    sec_df_ai = idx_metrics["sector_summary"]
    if not sec_df_ai.empty:
        top_idx_sec_lines = "; ".join(
            f"{r['sektor_nama']} ({int(r['jumlah_emiten'])} emiten, {r['pct_sehat']:.0f}% Sehat, "
            f"Total Revenue Rp {r['total_revenue_t']:,.2f} T, Total Profit Rp {r['total_profit_t']:,.2f} T)"
            for _, r in sec_df_ai.head(4).iterrows()
            if pd.notna(r["total_revenue_t"]) and pd.notna(r["total_profit_t"])
        )
    else:
        top_idx_sec_lines = "tidak tersedia"

    risk_examples = (
        "; ".join(
            f"{r['kode_emiten']} ({r['financial_health_flag']})"
            for _, r in idx_metrics["risk_rows"].head(3).iterrows()
        )
        if not idx_metrics["risk_rows"].empty
        else "tidak ada"
    )
    delist_examples = (
        ", ".join(ca_delist_df["kode_emiten"].dropna().astype(str).unique().tolist()[:5])
        if not ca_delist_df.empty
        else "tidak ada"
    )
    ojk_reg_lines = (
        "; ".join(
            f"{SATKER_SHORT.get(str(r['satker']), str(r['satker']))} ({int(r['jumlah'])} dokumen)"
            for _, r in ojk_r_df.head(3).iterrows()
        )
        if not ojk_r_df.empty
        else "tidak tersedia"
    )

    ai_context = f"""
Filter Sektor Aktif: {selected_macro_sector}
Investasi BKPM ({bkpm_period}): Total {format_rp_triliun(inv_total, 2) if inv_total is not None else 'N/A'} | Top subsektor investasi terbesar: {top_bkpm_lines}
Kredit Usaha BI B2B ({bi_metrics['periode_label']}): Total {format_rp_triliun(bi_metrics['total_t'], 2) if bi_metrics['total_t'] is not None else 'N/A'} ({format_pct(bi_metrics['yoy_pct']) if bi_metrics['yoy_pct'] is not None else 'N/A'} YoY) | Top sektor KBLI: {top_kbli_lines}
Kesehatan & Kinerja Sektor IDX ({idx_period}): {idx_metrics['sehat']} dari {idx_metrics['total']} emiten Sehat ({format_id_number(idx_metrics['sehat_pct'], 0) if idx_metrics['sehat_pct'] is not None else 'N/A'}%), Modal Minus: {idx_metrics['defisiensi']}, Utang Tinggi: {idx_metrics['high_lev']} | Top sektor IDX (Revenue & Profit): {top_idx_sec_lines} | Contoh berisiko: {risk_examples}
Regulasi OJK & Aksi Bursa (Nasional): Prospek Izin Baru OJK {ojk_prospek_cnt}, Red Flag OJK {ojk_redflag_cnt} dokumen (sanksi administratif/cabut izin), Rancangan Regulasi OJK terbanyak: {ojk_reg_lines}, Sinyal Ekspansi Bursa {ca_ekspansi_cnt}, Delisting {ca_delist_cnt} ({delist_examples})
Perdagangan & Rekrutmen (Nasional): Neraca Dagang ({trade_period}): {tb_status} ({f'USD {format_id_number(abs(tb_bil), 2)} Miliar' if tb_bil is not None else 'N/A'}), Top HS2: {top_hs2_txt} | Rekrutmen (Job Portals + Career Pages): {open_jobs} lowongan di {open_comp} perusahaan, sektor industri tersibuk {top_hire_sector}
Berita: {news_finding_plain}
""".strip()

    deterministic_risk_rows = _build_deterministic_risk_rows(
        idx_metrics,
        ca_delist_df,
        ojk_redflag_cnt,
    )
    _render_ai_executive_panel(ai_context, deterministic_risk_rows)

    # Di bawah AI Executive Summary: Ringkasan SEKTORAL Emiten IDX (Revenue, Profit & % Sehat)
    with st.container(border=True):
        idx_sort_options = {
            "Urut: Total Revenue": "total_revenue_t",
            "Urut: Tumbuh Rev. (YoY)": "revenue_yoy_pct",
            "Urut: Total Profit": "total_profit_t",
            "Urut: Margin Laba (%)": "margin_laba_pct",
            "Urut: Porsi Sehat (%)": "pct_sehat",
        }
        sec_hdr, sec_sort_col, sec_opt = st.columns([1.8, 1.1, 0.9], vertical_alignment="center")
        with sec_hdr:
            sec_period_txt = f" {idx_period}" if idx_period != "-" else ""
            st.markdown(f"**💎 Kinerja & Kesehatan Emiten per Sektor (IDX{sec_period_txt} — Total Revenue & Profit)**")
        with sec_sort_col:
            selected_idx_sort_label = st.selectbox(
                "Urutkan Sektor IDX",
                options=list(idx_sort_options.keys()),
                index=0,
                label_visibility="collapsed",
                key="overview_idx_sector_sort",
            )
        with sec_opt:
            show_all_idx_sectors = st.toggle(
                "Tampilkan semua sektor",
                value=False,
                key="overview_show_all_idx_sectors",
            )

        sec_df = idx_metrics["sector_summary"]
        if errors["idx"]:
            st.warning(f"Data keuangan emiten IDX belum dapat dimuat: {errors['idx']}")
        elif sec_df.empty:
            st.info("Belum ada data kinerja emiten IDX pada filter sektor ini.")
        else:
            sort_col = idx_sort_options[selected_idx_sort_label]
            sec_sorted = sec_df.sort_values(
                by=[sort_col, "total_revenue_t"],
                ascending=[False, False],
                na_position="last",
            ).reset_index(drop=True)
            sec_view = sec_sorted if show_all_idx_sectors else sec_sorted.head(5)
            disp_sec = pd.DataFrame(
                {
                    "Sektor (IDX)": sec_view["sektor_nama"],
                    "Total Emiten": sec_view["jumlah_emiten"],
                    "Porsi Sehat": sec_view.apply(
                        lambda r: f"{format_id_number(r['pct_sehat'], 0)}% ({int(r['jumlah_sehat'])} sehat)",
                        axis=1,
                    ),
                    "Total Revenue (Rp T)": pd.to_numeric(sec_view["total_revenue_t"], errors="coerce").round(2),
                    "Tumbuh Rev. (YoY)": pd.to_numeric(sec_view["revenue_yoy_pct"], errors="coerce").round(1),
                    "Total Profit (Rp T)": pd.to_numeric(sec_view["total_profit_t"], errors="coerce").round(2),
                    "Margin Laba": pd.to_numeric(sec_view["margin_laba_pct"], errors="coerce").round(1),
                }
            )
            st.dataframe(
                disp_sec,
                hide_index=True,
                width="stretch",
                height=48 + 35 * max(len(disp_sec), 1),
                column_config={
                    "Sektor (IDX)": st.column_config.TextColumn("Sektor (IDX)", width="medium"),
                    "Total Emiten": st.column_config.NumberColumn("Total Emiten", format="%d", width="small"),
                    "Porsi Sehat": st.column_config.TextColumn(
                        "Porsi Sehat",
                        width="small",
                        help="Persentase dan jumlah perusahaan yang kondisi keuangannya sehat di sektor tersebut (modal bersih positif & total utang maksimal 2x ekuitas / modal sendiri).",
                    ),
                    "Total Revenue (Rp T)": st.column_config.NumberColumn(
                        "Total Revenue (Rp T)",
                        format="Rp %.2f T",
                        help="Total penjualan dan pendapatan usaha seluruh emiten di sektor tersebut sebelum dikurangi biaya operasional & pajak.",
                    ),
                    "Tumbuh Rev. (YoY)": st.column_config.NumberColumn(
                        "Tumbuh Rev.",
                        format="%+.1f%%",
                        help="Pertumbuhan total Revenue sektor dibanding periode yang sama tahun sebelumnya.",
                    ),
                    "Total Profit (Rp T)": st.column_config.NumberColumn(
                        "Total Profit (Rp T)",
                        format="Rp %.2f T",
                        help="Total laba (rugi) bersih setelah seluruh biaya operasional & pajak. Tanda minus berarti agregat sektor sedang rugi.",
                    ),
                    "Margin Laba": st.column_config.NumberColumn(
                        "Margin Laba",
                        format="%.1f%%",
                        help="Rasio Total Profit dibagi Total Revenue pada sektor tersebut.",
                    ),
                },
            )
            _render_note_box(
                [
                    "<strong>Cara baca Porsi Sehat:</strong> Contoh <em>80% (93 sehat)</em> pada kolom <em>Total Emiten = 117</em> berarti 93 dari 117 perusahaan di sektor tersebut kondisi keuangannya sehat.",
                    "<strong>Kriteria Perusahaan Sehat (dari Neraca IDX):</strong> Punya <strong>modal bersih positif</strong> (total aset lebih besar daripada total utang / Ekuitas &gt; 0) <strong>dan total utang maksimal 2x ekuitas / modal sendiri</strong> (DER ≤ 2,0x ekuitas). Contoh: modal Rp 100 M &amp; utang Rp 150 M → DER 1,5x = <em>Sehat</em>; utang Rp 250 M → DER 2,5x = <em>Utang Tinggi</em>; utang melebihi aset → Ekuitas ≤ 0 = <em>Modal Minus</em>.",
                    f"<strong>Periode, Klasifikasi &amp; Kurs:</strong> Seragam periode <strong>{html.escape(idx_period)}</strong> (fokus emiten korporasi dengan format XBRL standar IDX) menggunakan 11 sektor resmi BEI (IDX-IC); {html.escape(idx_metrics['kurs_note'])}.",
                ]
            )

    st.divider()

    # ------------------------------------------------------------------------
    # 4. BAGIAN TENGAH BAWAH — RADAR RISIKO & KEWASPADAAN (FULL-WIDTH)
    # ------------------------------------------------------------------------
    st.subheader("🔴 Radar Risiko & Kewaspadaan")

    _render_risk_grid_4col(
        [
            (
                "Red Flag OJK",
                f"{ojk_redflag_cnt:,} Dokumen",
                "Sanksi administratif, perintah tindakan, tutup, atau cabut izin (Nasional)",
                "red",
            ),
            (
                "Risiko Keluar Bursa",
                f"{ca_delist_cnt:,} Aksi",
                "Penghapusan pencatatan saham penuh/sebagian emiten di IDX (Nasional)",
                "red",
            ),
            (
                "Emiten Modal Minus",
                f"{idx_metrics['defisiensi']:,} Perusahaan",
                "Total utang melebihi seluruh aset (Ekuitas ≤ 0)"
                + (f" · {idx_period}" if idx_period != "-" else "")
                + (f" — {selected_macro_sector}" if is_sector_filtered else ""),
                "red",
            ),
            (
                "Emiten Utang Tinggi",
                f"{idx_metrics['high_lev']:,} Perusahaan",
                "Rasio utang terhadap modal > 2,0x ekuitas (DER > 2,0x)"
                + (f" · {idx_period}" if idx_period != "-" else "")
                + (f" — {selected_macro_sector}" if is_sector_filtered else ""),
                "amber",
            ),
        ]
    )

    tab_ojk_rf, tab_idx_risk = st.tabs(
        [
            f"🔴 Peringatan OJK Terbaru ({ojk_redflag_cnt} Dokumen)",
            "⚠️ Emiten Berisiko — Delisting / Modal Minus / Utang Tinggi",
        ]
    )

    with tab_ojk_rf:
        if errors["ojk"]:
            st.warning(f"Data pengumuman OJK belum dapat dimuat: {errors['ojk']}")
        elif ojk_redflag_df.empty:
            st.info("Tidak ada peringatan sanksi/cabut izin OJK yang tercatat.")
        else:
            rf_view = ojk_redflag_df.head(10)
            disp_rf = pd.DataFrame(
                {
                    "Tanggal": rf_view["tanggal_rilis"].apply(_fmt_date_id),
                    "Judul Peringatan OJK": rf_view["judul"],
                    "Dokumen": rf_view["url_efektif"],
                }
            )
            st.dataframe(
                disp_rf,
                hide_index=True,
                width="stretch",
                height=265,
                column_config={
                    "Tanggal": st.column_config.TextColumn(width="small"),
                    "Judul Peringatan OJK": st.column_config.TextColumn(width="large"),
                    "Dokumen": st.column_config.LinkColumn(
                        "Dokumen", display_text="Buka ↗", width="small"
                    ),
                },
            )

    with tab_idx_risk:
        risk_rows = []
        if not ca_delist_df.empty:
            for _, r in ca_delist_df.iterrows():
                has_lk = pd.notna(r["nama_perusahaan"])
                risk_rows.append(
                    {
                        "Kode": r["kode_emiten"],
                        "Perusahaan": r["nama_perusahaan"] if has_lk else "Tidak tersedia (Belum Ada LK IDX)",
                        "Sektor": r["sektor_nama"] if pd.notna(r["sektor_nama"]) else "—",
                        "Kategori": "Delisting",
                        "Sinyal Risiko": f"🔴 {r['jenis_tindakan']}",
                        "DER": _format_risk_der("Delisting", r["der_ratio"]),
                    }
                )
        if not idx_metrics["risk_rows"].empty:
            for _, r in idx_metrics["risk_rows"].iterrows():
                is_def = "Defisiensi" in str(r["financial_health_flag"])
                flag_lbl = (
                    "🔴 Modal Minus (Ekuitas ≤ 0)"
                    if is_def
                    else "🟡 Utang Tinggi (DER > 2)"
                )
                risk_rows.append(
                    {
                        "Kode": r["kode_emiten"],
                        "Perusahaan": r["nama_perusahaan"],
                        "Sektor": r["sektor_nama"] if pd.notna(r["sektor_nama"]) else "—",
                        "Kategori": "Modal Minus" if is_def else "Utang Tinggi",
                        "Sinyal Risiko": flag_lbl,
                        "DER": _format_risk_der(flag_lbl, r["der_ratio"]),
                    }
                )

        if errors["idx"] and errors["ca"]:
            st.warning("Data emiten berisiko belum dapat dimuat dari database.")
        elif not risk_rows:
            st.info("Tidak ada emiten berisiko tinggi yang tercatat saat ini.")
        else:
            df_risk_all = pd.DataFrame(risk_rows).drop_duplicates(
                subset=["Kode", "Sinyal Risiko"]
            )
            n_del = int((df_risk_all["Kategori"] == "Delisting").sum())
            n_def = int((df_risk_all["Kategori"] == "Modal Minus").sum())
            n_hl = int((df_risk_all["Kategori"] == "Utang Tinggi").sum())

            opt_all = f"Semua ({len(df_risk_all)})"
            opt_def = f"Modal Minus ({n_def})"
            opt_hl = f"Utang Tinggi ({n_hl})"
            opt_del = f"Delisting ({n_del})"

            selected_risk_cat = (
                st.segmented_control(
                    "Filter Kategori Risiko",
                    options=[opt_all, opt_def, opt_hl, opt_del],
                    default=opt_all,
                    label_visibility="collapsed",
                    width="stretch",
                    key="overview_risk_table_filter",
                )
                or opt_all
            )

            if selected_risk_cat == opt_def:
                df_risk_view = df_risk_all[df_risk_all["Kategori"] == "Modal Minus"]
            elif selected_risk_cat == opt_hl:
                df_risk_view = df_risk_all[df_risk_all["Kategori"] == "Utang Tinggi"]
            elif selected_risk_cat == opt_del:
                df_risk_view = df_risk_all[df_risk_all["Kategori"] == "Delisting"]
            else:
                df_risk_view = df_risk_all

            st.dataframe(
                df_risk_view.drop(columns=["Kategori"]).head(25),
                hide_index=True,
                width="stretch",
                height=265,
                column_config={
                    "Kode": st.column_config.TextColumn("Kode", width="small"),
                    "Perusahaan": st.column_config.TextColumn("Perusahaan", width="medium"),
                    "Sektor": st.column_config.TextColumn("Sektor", width="medium"),
                    "Sinyal Risiko": st.column_config.TextColumn("Sinyal Risiko", width="medium"),
                    "DER": st.column_config.TextColumn(
                        "DER",
                        width="small",
                        help="Rasio Utang terhadap Modal. Untuk emiten Modal Minus (Ekuitas ≤ 0), DER tidak relevan dihitung; untuk Delisting yang belum memiliki laporan keuangan IDX, data tidak tersedia.",
                    ),
                },
            )
            risk_note_items = [
                "<strong>Pratinjau Tabel:</strong> Tabel menampilkan pratinjau hingga 25 emiten per tab/kategori (jumlah total tertera di judul tab filter di atas).",
                "<strong>Delisting vs Partial Delisting:</strong> <em>Delisting</em> berarti penghapusan pencatatan seluruh saham emiten dari bursa (keluar penuh dari BEI), sedangkan <em>Partial Delisting</em> berarti penghapusan hanya atas sebagian seri atau jumlah efek tertentu sementara emiten masih tercatat.",
                "<strong>Modal Minus &amp; Utang Tinggi:</strong> <em>Modal Minus</em> (Ekuitas ≤ 0) terjadi ketika total utang melebihi seluruh aset sehingga rasio DER tidak relevan dihitung (<em>Ekuitas ≤ 0 (N/A)</em>). <em>Utang Tinggi</em> berarti rasio utang terhadap modal melebihi 2,0x ekuitas (DER &gt; 2,0x).",
                "<strong>&quot;Tidak tersedia&quot; / &quot;—&quot; (Belum Ada LK IDX):</strong> Menunjukkan emiten tersebut (umumnya berstatus Delisting atau efek tertentu) belum memiliki laporan keuangan di basis data IDX sehingga nama perusahaan, sektor, dan rasio DER tidak tersedia.",
            ]
            risk_note_li = "".join(
                f'<li style="margin:3px 0;line-height:1.5;opacity:1;font-weight:500;">{line}</li>'
                for line in risk_note_items
            )
            st.markdown(
                '<div style="background:var(--sg-surface);border:1px solid var(--sg-border);'
                'border-radius:10px;padding:12px 16px;margin:14px 4px 10px 4px;'
                'color:var(--sg-text);font-size:0.85rem;opacity:1;font-weight:500;">'
                f'<ul style="margin:0;padding-left:18px;opacity:1;font-weight:500;">{risk_note_li}</ul>'
                "</div>",
                unsafe_allow_html=True,
            )

    st.divider()

    # ------------------------------------------------------------------------
    # 5. BARIS EKSPLORASI HALAMAN DETAIL (GRID 2x2 SERAGAM)
    # ------------------------------------------------------------------------
    st.subheader("🧭 Eksplorasi Halaman Detail")

    row1_c1, row1_c2 = st.columns(2, gap="medium")
    row2_c1, row2_c2 = st.columns(2, gap="medium")

    with row1_c1:
        with st.container(border=True):
            _render_module_card_content(
                "🏦",
                "Macro & Corporate Health",
                ["BKPM Investasi", "PDRB BPS", "Kredit BI SEKI", "Emiten IDX"],
                macro_finding_html,
            )
            _render_module_nav_link(
                "views.macro_corporate",
                "Macro & Corporate Health",
                "🏦",
                "macro-corporate",
            )

    with row1_c2:
        with st.container(border=True):
            _render_module_card_content(
                "🛡️",
                "Regulatory & Risk Radar",
                ["Izin & Red Flag OJK", "Rancangan Regulasi", "Aksi Bursa IDX"],
                reg_finding_html,
            )
            _render_module_nav_link(
                "views.regulatory_risk",
                "Regulatory & Risk Radar",
                "🛡️",
                "regulatory-risk",
            )

    with row2_c1:
        with st.container(border=True):
            _render_module_card_content(
                "💼",
                "Talent & Trade Activity",
                ["Job Portals", "Career Pages", "Ekspor-Impor HS2 BPS"],
                talent_finding_html,
            )
            _render_module_nav_link(
                "views.talent_trade",
                "Talent & Trade Activity",
                "💼",
                "talent-trade",
            )

    with row2_c2:
        with st.container(border=True):
            _render_module_card_content(
                "📰",
                "News Intelligence",
                ["IT Enterprise", "Data Center", "AI & Data"],
                news_finding_html,
            )
            _render_module_nav_link(
                "views.news_intelligence",
                "News Intelligence",
                "📰",
                "news-intelligence",
            )