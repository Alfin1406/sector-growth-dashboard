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
    format_id_number,
    format_pct,
    format_rp_triliun,
    render_page_header,
)


# ============================================================================
# KONFIGURASI WARNA & LABEL RAMAH BISNIS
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


# ============================================================================
# QUERY SILVER VIEWS (READ-ONLY, AGREGASI DI POSTGRESQL)
# ============================================================================
BKPM_LATEST_SQL = """
    WITH latest_period AS (
        SELECT year, quarter
        FROM public.silver_bkpm_investments
        WHERE period_status = 'VALID'
          AND year IS NOT NULL
          AND quarter IS NOT NULL
        ORDER BY year DESC, quarter DESC
        LIMIT 1
    )
    SELECT
        lp.year,
        lp.quarter,
        COALESCE(SUM(b.investasi_rp_juta) / 1000000.0, 0) AS total_triliun,
        COALESCE(
            SUM(b.investasi_rp_juta) FILTER (WHERE b.status_penanaman_modal = 'PMA') / 1000000.0,
            0
        ) AS pma_triliun,
        COALESCE(
            SUM(b.investasi_rp_juta) FILTER (WHERE b.status_penanaman_modal = 'PMDN') / 1000000.0,
            0
        ) AS pmdn_triliun
    FROM latest_period lp
    JOIN public.silver_bkpm_investments b
      ON b.year = lp.year
     AND b.quarter = lp.quarter
     AND b.period_status = 'VALID'
    GROUP BY lp.year, lp.quarter
"""

BKPM_TOP5_QOQ_SQL = """
    WITH latest_period AS (
        SELECT year, quarter
        FROM public.silver_bkpm_investments
        WHERE period_status = 'VALID'
          AND year IS NOT NULL
          AND quarter IS NOT NULL
        ORDER BY year DESC, quarter DESC
        LIMIT 1
    ),
    base AS (
        SELECT
            b.year,
            b.quarter,
            (b.year * 4 + b.quarter) AS period_index,
            b.status_penanaman_modal,
            BTRIM(b.sektor_utama) AS sektor_utama,
            REGEXP_REPLACE(BTRIM(b.nama_sektor), '[[:space:]]+', ' ', 'g') AS subsektor,
            SUM(b.investasi_rp_juta) / 1000000.0 AS investasi_triliun
        FROM public.silver_bkpm_investments b
        CROSS JOIN latest_period lp
        WHERE b.period_status = 'VALID'
          AND b.year BETWEEN lp.year - 1 AND lp.year
          AND (b.year < lp.year OR b.quarter <= lp.quarter)
          AND NULLIF(BTRIM(b.nama_sektor), '') IS NOT NULL
        GROUP BY
            b.year,
            b.quarter,
            b.status_penanaman_modal,
            BTRIM(b.sektor_utama),
            REGEXP_REPLACE(BTRIM(b.nama_sektor), '[[:space:]]+', ' ', 'g')
    ),
    lagged AS (
        SELECT
            *,
            LAG(period_index) OVER (
                PARTITION BY status_penanaman_modal, sektor_utama, subsektor
                ORDER BY period_index
            ) AS previous_period_index,
            LAG(investasi_triliun) OVER (
                PARTITION BY status_penanaman_modal, sektor_utama, subsektor
                ORDER BY period_index
            ) AS previous_investasi_triliun
        FROM base
    )
    SELECT
        l.status_penanaman_modal AS status,
        l.sektor_utama,
        l.subsektor,
        l.investasi_triliun,
        ROUND(
            ((l.investasi_triliun - l.previous_investasi_triliun)
             / NULLIF(l.previous_investasi_triliun, 0) * 100.0)::numeric,
            2
        ) AS growth_qoq_pct
    FROM lagged l
    CROSS JOIN latest_period lp
    WHERE l.year = lp.year
      AND l.quarter = lp.quarter
      AND l.previous_period_index = l.period_index - 1
      AND l.previous_investasi_triliun >= 0.01
      AND l.investasi_triliun > 0
    ORDER BY growth_qoq_pct DESC NULLS LAST
    LIMIT 5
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
    SELECT DISTINCT ON (kode_emiten)
        kode_emiten,
        nama_perusahaan,
        sektor_nama,
        tanggal_laporan,
        cash_current_idr,
        cash_growth_pct,
        der_ratio,
        financial_health_flag,
        link_sumber
    FROM public.silver_idx_financials_idr
    ORDER BY kode_emiten, tanggal_laporan DESC NULLS LAST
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

TALENT_SUMMARY_SQL = """
    SELECT
        (SELECT COUNT(*)::int
         FROM public.silver_arza_job_portals
         WHERE company IS NOT NULL AND TRIM(company) <> '') AS total_job_portals,
        (SELECT COUNT(DISTINCT TRIM(company))::int
         FROM public.silver_arza_job_portals
         WHERE company IS NOT NULL AND TRIM(company) <> '') AS total_job_companies,
        (SELECT COUNT(*)::int
         FROM public.silver_arza_career_pages
         WHERE UPPER(TRIM(COALESCE(status_clean, ''))) = 'OPEN') AS career_open_count,
        (SELECT COUNT(DISTINCT TRIM(company))::int
         FROM public.silver_arza_career_pages
         WHERE UPPER(TRIM(COALESCE(status_clean, ''))) = 'OPEN'
           AND company IS NOT NULL AND TRIM(company) <> '') AS career_open_companies
"""

TALENT_TOP_SECTOR_SQL = """
    SELECT
        TRIM(sector) AS sector,
        COUNT(*)::int AS total_lowongan
    FROM public.silver_arza_job_portals
    WHERE company IS NOT NULL
      AND TRIM(company) <> ''
      AND sector IS NOT NULL
      AND TRIM(sector) <> ''
      AND LOWER(TRIM(sector)) NOT IN (
          'nan', 'none', 'null', 'n/a', 'na', 'unknown', 'other',
          'tidak diketahui', '-'
      )
      AND LOWER(TRIM(sector)) !~ '(tidak dicantumkan|tidak ditampilkan|lowongan perusahaan|sektor tidak tersedia|not specified|not available)'
    GROUP BY TRIM(sector)
    ORDER BY total_lowongan DESC
    LIMIT 1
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
        "bkpm_latest": BKPM_LATEST_SQL,
        "bkpm_top5": BKPM_TOP5_QOQ_SQL,
        "bi": BI_B2B_SQL,
        "idx_fin": IDX_LATEST_FINANCIALS_SQL,
        "ojk_p": OJK_PENGUMUMAN_SQL,
        "ojk_r": OJK_REGULASI_SUMMARY_SQL,
        "ca": IDX_CORP_ACTIONS_SQL,
        "trade_latest": TRADE_LATEST_SQL,
        "trade_hs2": TRADE_TOP_HS2_SQL,
        "talent_sum": TALENT_SUMMARY_SQL,
        "talent_top": TALENT_TOP_SECTOR_SQL,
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
            "bkpm": raw_errors["bkpm_latest"],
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


def _render_kpi_card(
    title: str,
    value: str,
    badge: str,
    accent: str = "cyan",
    subnote: str = "",
    horizontal: bool = False,
) -> None:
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
    p = palettes.get(accent, palettes["cyan"])

    if horizontal:
        sub_html = (
            f"<div style='color:#cbd5e1;font-size:0.82rem;margin-top:6px;'>{html.escape(subnote)}</div>"
            if subnote
            else ""
        )
        st.markdown(
            f"""
            <div style="
                background:{p['bg']};
                border:1px solid {p['border']};
                border-radius:12px;
                padding:16px 20px;
                margin-bottom:0;
                display:flex;
                align-items:center;
                justify-content:space-between;
                gap:16px;
                height:116px;
                box-sizing:border-box;
            ">
                <div>
                    <div style="color:#a9bdd6;font-size:0.75rem;font-weight:700;letter-spacing:0.04em;text-transform:uppercase;">
                        {html.escape(title)}
                    </div>
                    <div style="color:{p['val']};font-size:1.82rem;font-weight:800;line-height:1.18;margin-top:6px;">
                        {html.escape(value)}
                    </div>
                </div>
                <div style="text-align:right;">
                    <span style="
                        display:inline-block;
                        background:{p['badge_bg']};
                        color:{p['badge_txt']};
                        font-size:0.78rem;
                        font-weight:700;
                        padding:4px 10px;
                        border-radius:999px;
                        white-space:nowrap;
                    ">{html.escape(badge)}</span>
                    {sub_html}
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )
    else:
        st.markdown(
            f"""
            <div style="
                background:{p['bg']};
                border:1px solid {p['border']};
                border-radius:12px;
                padding:14px 18px;
                margin-bottom:0;
                height:116px;
                display:flex;
                flex-direction:column;
                justify-content:space-between;
                box-sizing:border-box;
            ">
                <div style="color:#a9bdd6;font-size:0.75rem;font-weight:700;letter-spacing:0.04em;text-transform:uppercase;">
                    {html.escape(title)}
                </div>
                <div style="color:{p['val']};font-size:1.82rem;font-weight:800;line-height:1.18;">
                    {html.escape(value)}
                </div>
                <div>
                    <span style="
                        display:inline-block;
                        background:{p['badge_bg']};
                        color:{p['badge_txt']};
                        font-size:0.76rem;
                        font-weight:700;
                        padding:3px 9px;
                        border-radius:999px;
                    ">{html.escape(badge)}</span>
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )


def _render_risk_grid_2x2(cards: list[tuple[str, str, str, str]]) -> None:
    """Render 4 kartu risiko dalam CSS Grid 2x2 setinggi tepat 252px (sejajar grafik kiri)."""
    items_html = []
    for title, value, note, accent in cards:
        if accent == "red":
            border = "rgba(239, 91, 102, 0.50)"
            bg = "linear-gradient(145deg, rgba(239,91,102,0.12) 0%, rgba(16,25,52,0.85) 78%)"
            val_color = "#ff7b85"
        else:
            border = "rgba(238, 216, 21, 0.45)"
            bg = "linear-gradient(145deg, rgba(238,216,21,0.10) 0%, rgba(16,25,52,0.85) 78%)"
            val_color = "#f6e05e"

        card_html = (
            f'<div style="background:{bg};border:1px solid {border};border-radius:12px;'
            f'padding:12px 15px;height:120px;display:flex;flex-direction:column;'
            f'justify-content:center;box-sizing:border-box;">'
            f'<div style="color:#9eb0c7;font-size:0.74rem;font-weight:700;'
            f'letter-spacing:0.03em;text-transform:uppercase;">{html.escape(title)}</div>'
            f'<div style="color:{val_color};font-size:1.50rem;font-weight:800;'
            f'line-height:1.2;margin:4px 0;">{html.escape(value)}</div>'
            f'<div style="color:#b8c6d9;font-size:0.76rem;line-height:1.25;">'
            f'{html.escape(note)}</div>'
            f'</div>'
        )
        items_html.append(card_html)

    grid_html = (
        '<div style="display:grid;grid-template-columns:repeat(2, minmax(0, 1fr));'
        'gap:12px;margin-top:0;">'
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
        "background:rgba(55,243,255,0.10);"
        "border:1px solid rgba(55,243,255,0.24);"
        "color:#93e5ff;"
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
                <div style="font-size:1.12rem;font-weight:750;color:#f1f5f9;margin-bottom:8px;">
                    {icon} {html.escape(title)}
                </div>
                <div style="margin-bottom:10px;">
                    {chips_html}
                </div>
            </div>
            <div style="font-size:0.86rem;line-height:1.45;color:#dbe7f5;">
                📌 <strong style="color:#ffffff;">Temuan terbaru:</strong> {finding_html}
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
# COMPUTE AGGREGATES
# ============================================================================
def _prepare_bi_metrics(df_bi: pd.DataFrame) -> dict[str, Any]:
    if df_bi.empty:
        return {
            "periode_label": "-",
            "total_t": None,
            "yoy_pct": None,
            "top5_kbli": pd.DataFrame(),
        }

    df = df_bi.copy()
    df["periode_date"] = pd.to_datetime(df["periode_date"], errors="coerce")
    df["nilai_kredit_miliar_rp"] = pd.to_numeric(df["nilai_kredit_miliar_rp"], errors="coerce").fillna(0.0)
    df = df.dropna(subset=["periode_date"])
    if df.empty:
        return {
            "periode_label": "-",
            "total_t": None,
            "yoy_pct": None,
            "top5_kbli": pd.DataFrame(),
        }

    latest_dt = df["periode_date"].max()
    py_dt = latest_dt - pd.DateOffset(years=1)
    periode_label = _fmt_month_id(latest_dt)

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

    large_sectors = merged[merged["kredit_triliun_rp"] >= 50.0]
    pool = large_sectors if len(large_sectors) >= 5 else merged[merged["kredit_triliun_rp"] >= 10.0]
    if pool.empty:
        pool = merged
    top5_kbli = pool.sort_values("yoy_growth_pct", ascending=False).head(5).reset_index(drop=True)

    return {
        "periode_label": periode_label,
        "total_t": total_t,
        "yoy_pct": yoy_pct,
        "top5_kbli": top5_kbli,
    }


def _prepare_idx_metrics(df_idx: pd.DataFrame) -> dict[str, Any]:
    if df_idx.empty:
        return {
            "total": 0,
            "sehat": 0,
            "sehat_pct": None,
            "cash_up": 0,
            "high_lev": 0,
            "defisiensi": 0,
            "top_sehat": pd.DataFrame(),
            "risk_rows": pd.DataFrame(),
        }

    df = df_idx.copy()
    for col in ("cash_current_idr", "cash_growth_pct", "der_ratio"):
        df[col] = pd.to_numeric(df[col], errors="coerce")
    df["cash_triliun_idr"] = df["cash_current_idr"] / 1e12

    total = len(df)
    sehat_df = df[df["financial_health_flag"] == "Sehat"].copy()
    high_lev_df = df[df["financial_health_flag"] == "High Leverage (DER > 2)"].copy()
    defisiensi_df = df[df["financial_health_flag"] == "Defisiensi Modal (High Risk)"].copy()

    sehat_cnt = len(sehat_df)
    sehat_pct = (sehat_cnt / total * 100.0) if total else None
    cash_up = int((df["cash_growth_pct"] > 10).sum())

    sehat_up = sehat_df[sehat_df["cash_growth_pct"] > 10].sort_values("cash_triliun_idr", ascending=False)
    top_sehat = (
        sehat_up.head(5)
        if len(sehat_up) >= 5
        else sehat_df.sort_values("cash_triliun_idr", ascending=False).head(5)
    ).reset_index(drop=True)

    risk_df = pd.concat([defisiensi_df, high_lev_df], ignore_index=True)
    if not risk_df.empty:
        risk_df["prioritas_risiko"] = risk_df["financial_health_flag"].map(
            {"Defisiensi Modal (High Risk)": 1, "High Leverage (DER > 2)": 2}
        ).fillna(3)
        risk_df = risk_df.sort_values(
            by=["prioritas_risiko", "cash_triliun_idr"],
            ascending=[True, False],
        ).reset_index(drop=True)

    return {
        "total": total,
        "sehat": sehat_cnt,
        "sehat_pct": sehat_pct,
        "cash_up": cash_up,
        "high_lev": len(high_lev_df),
        "defisiensi": len(defisiensi_df),
        "top_sehat": top_sehat,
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
                "Entitas / Sinyal": f"{high_lev_cnt:,} Emiten (DER > 2,0x)",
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
        mode_instruction = """PERAN: Fokus 100% pada peluang akuisisi dan penjualan B2B PLN Icon Plus.
ISI 3 KARTU WAJIB BEDA SUMBER SINYAL:
- Kartu 1: Sektor pertumbuhan kredit BI atau investasi BKPM tertinggi + produk yang cocok (manufaktur/otomotif -> fiber optic antar pabrik/SD-WAN/IoT; konstruksi -> konektivitas proyek/dedicated).
- Kartu 2: Akun emiten sehat dengan cadangan kas besar (sebut 2-3 kode emiten dari DATA AKTUAL sesuai sektor aslinya) + solusi ICT spesifik.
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
- Kartu 2: Kekuatan korporasi dari proporsi emiten sehat IDX dan emiten bercadangan kas besar versus sinyal ekspansi bursa.
- Kartu 3: Keseimbangan momentum berita industri terbaru dengan arah rancangan regulasi OJK dan prospek izin baru (JANGAN jadikan jumlah lowongan kerja kecil sebagai bukti utama).
Aturan "aksi": Arahan prioritas manajemen yang lugas dan konkret, maksimal 10 kata."""

    return f"""Kamu adalah Analis Bisnis Senior PLN Icon Plus.
{mode_instruction}

ATURAN WAJIB:
1. Bahasa Indonesia bisnis yang lugas, baku, dan TANPA kiasan aneh. DILARANG menulis "pemenang kredit", "berkas tebal/raksasa", "defasiasi", atau "sektor modal minus". Gunakan istilah baku seperti "cadangan kas kuat", "defisiensi modal", dan "emiten modal minus".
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

    judul = html.escape(str(item.get("judul", "-")))
    target = html.escape(str(item.get("target", "-")))
    aksi = html.escape(_clean_aksi_text(item.get("aksi", "-"), aksi_label))
    alasan = html.escape(str(item.get("alasan", "-")))

    card_html = (
        f'<div style="background:{bg};border:1px solid {border};border-radius:12px;'
        f'padding:13px 15px;min-height:176px;display:flex;flex-direction:column;'
        f'justify-content:space-between;box-sizing:border-box;">'
        f'<div>'
        f'<div style="color:{title_color};font-size:0.96rem;font-weight:800;margin-bottom:6px;">{judul}</div>'
        f'<div style="font-size:0.82rem;color:#e2e8f0;margin-bottom:7px;line-height:1.35;">'
        f'<strong style="color:#9eb0c7;">Target:</strong> {target}</div>'
        f'<div style="margin-bottom:8px;">'
        f'<span style="display:inline-block;background:{tag_bg};color:{tag_txt};'
        f'font-size:0.78rem;font-weight:700;padding:3px 9px;border-radius:8px;line-height:1.3;">'
        f'{html.escape(aksi_label)}: {aksi}</span></div>'
        f'</div>'
        f'<div style="font-size:0.80rem;color:#b8c6d9;line-height:1.38;'
        f'border-top:1px solid rgba(148,163,184,0.16);padding-top:7px;">{alasan}</div>'
        f'</div>'
    )
    st.markdown(card_html, unsafe_allow_html=True)


@st.fragment
def _render_ai_executive_panel(
    ai_context: str,
    risk_rows: list[dict[str, str]],
) -> None:
    context_hash = hashlib.sha256(ai_context.encode("utf-8")).hexdigest()[:12]

    with st.container(border=True):
        st.markdown("#### ✨ AI Executive Summary (Lintas Sektor)")

        ctrl_mode, ctrl_btn = st.columns([2.2, 1.0], vertical_alignment="center")
        with ctrl_mode:
            selected_mode = (
                st.segmented_control(
                    "Fokus Analisis AI",
                    options=AI_MODES,
                    default=AI_MODES[0],
                    label_visibility="collapsed",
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
        main_cache_key = f"overview_ai_json_v3_{mode_key}"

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
                    '<hr style="border:none;border-top:1px solid rgba(148,163,184,0.18);margin:4px 0 12px 0;">',
                    unsafe_allow_html=True,
                )
                if parsed is None:
                    st.markdown(raw_output)
                    dl_content = raw_output
                else:
                    is_risk_mode = selected_mode == "🛡️ Fokus Mitigasi Risiko"
                    banner_border = "rgba(239,91,102,0.55)" if is_risk_mode else "rgba(55,243,255,0.45)"
                    banner_bg = "rgba(239,91,102,0.12)" if is_risk_mode else "rgba(55,243,255,0.10)"
                    kesimpulan = html.escape(str(parsed.get("kesimpulan", "")))

                    st.markdown(
                        f'<div style="background:{banner_bg};border-left:4px solid {banner_border};'
                        f'border-radius:8px;padding:10px 14px;margin-bottom:12px;'
                        f'color:#f1f5f9;font-size:0.93rem;font-weight:600;line-height:1.4;">'
                        f'💡 {kesimpulan}</div>',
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
        "Ringkasan lintas sektor untuk membaca peluang pertumbuhan, kekuatan kas emiten, dan sinyal risiko utama.",
    )

    snapshot = _load_overview_snapshot()
    errors = snapshot["errors"]

    bkpm_latest = snapshot["bkpm_latest"]
    bkpm_top5 = snapshot["bkpm_top5"]
    bi_metrics = _prepare_bi_metrics(snapshot["bi"])
    idx_metrics = _prepare_idx_metrics(snapshot["idx_fin"])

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

    # Agregasi OJK & Bursa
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
    # 1. BARIS 1 — 5 KARTU KPI BERWARNA (3 ATAS MAKRO + 2 BAWAH KORPORASI/RISIKO)
    # ------------------------------------------------------------------------
    r1_c1, r1_c2, r1_c3 = st.columns(3, gap="medium")

    # KPI 1: BKPM
    if not bkpm_latest.empty:
        row_b = bkpm_latest.iloc[0]
        bkpm_period = f"TW{int(row_b['quarter'])} {int(row_b['year'])}"
        inv_total = float(row_b["total_triliun"] or 0.0)
        pma_t = float(row_b["pma_triliun"] or 0.0)
        pmdn_t = float(row_b["pmdn_triliun"] or 0.0)
        pma_share = (pma_t / inv_total * 100.0) if inv_total > 0 else 0.0
        pmdn_share = (pmdn_t / inv_total * 100.0) if inv_total > 0 else 0.0
        with r1_c1:
            _render_kpi_card(
                f"Investasi BKPM ({bkpm_period})",
                format_rp_triliun(inv_total, 1),
                f"PMA {format_id_number(pma_share, 0)}% · PMDN {format_id_number(pmdn_share, 0)}%",
                accent="cyan",
            )
    else:
        bkpm_period = "-"
        inv_total = None
        with r1_c1:
            _render_kpi_card(
                "Investasi BKPM",
                "—",
                "Data belum tersedia" if not errors["bkpm"] else "Gagal memuat BKPM",
                accent="slate",
            )

    # KPI 2: BI SEKI Kredit Usaha (B2B)
    if bi_metrics["total_t"] is not None:
        yoy_val = bi_metrics["yoy_pct"]
        yoy_txt = f"{format_pct(yoy_val)} YoY" if yoy_val is not None else "YoY N/A"
        kredit_accent = "cyan" if (yoy_val is None or yoy_val >= 0) else "amber"
        with r1_c2:
            _render_kpi_card(
                f"Kredit Usaha B2B ({bi_metrics['periode_label']})",
                format_rp_triliun(bi_metrics["total_t"], 1),
                yoy_txt,
                accent=kredit_accent,
            )
    else:
        with r1_c2:
            _render_kpi_card(
                "Kredit Usaha B2B (BI)",
                "—",
                "Data belum tersedia" if not errors["bi"] else "Gagal memuat BI",
                accent="slate",
            )

    # KPI 3: Neraca Perdagangan (BPS)
    if not trade_latest.empty:
        t_row = trade_latest.iloc[0]
        trade_period = _fmt_month_id(t_row["periode_date"])
        tb_usd = pd.to_numeric(t_row["neraca_perdagangan_usd"], errors="coerce")
        if pd.notna(tb_usd):
            tb_bil = float(tb_usd) / 1_000_000_000.0
            sign_prefix = "+" if tb_bil > 0 else ("-" if tb_bil < 0 else "")
            tb_val_str = f"{sign_prefix}USD {format_id_number(abs(tb_bil), 2)} M"
            if tb_bil > 0:
                tb_status = "Surplus Perdagangan"
                tb_accent = "green"
            elif tb_bil < 0:
                tb_status = "Defisit Perdagangan"
                tb_accent = "red"
            else:
                tb_status = "Seimbang"
                tb_accent = "slate"
        else:
            tb_val_str = "—"
            tb_status = "N/A"
            tb_accent = "slate"
            tb_bil = None

        with r1_c3:
            _render_kpi_card(
                f"Neraca Dagang ({trade_period})",
                tb_val_str,
                tb_status,
                accent=tb_accent,
            )
    else:
        trade_period = "-"
        tb_bil = None
        tb_status = "-"
        with r1_c3:
            _render_kpi_card(
                "Neraca Dagang (BPS)",
                "—",
                "Data belum tersedia" if not errors["trade"] else "Gagal memuat Trade",
                accent="slate",
            )
    st.markdown("<div style='height: 16px;'></div>", unsafe_allow_html=True)

    # Baris KPI Bawah (2 kartu horizontal compact: Emiten Sehat & Radar Risiko)
    r2_c1, r2_c2 = st.columns(2, gap="medium")

    with r2_c1:
        if idx_metrics["total"] > 0 and idx_metrics["sehat_pct"] is not None:
            _render_kpi_card(
                "Emiten Sehat (IDX)",
                f"{format_id_number(idx_metrics['sehat_pct'], 0)}% Sehat",
                f"{idx_metrics['sehat']:,} / {idx_metrics['total']:,} Perusahaan",
                accent="green",
                subnote=f"{idx_metrics['cash_up']:,} perusahaan kas naik >10%",
                horizontal=True,
            )
        else:
            _render_kpi_card(
                "Emiten Sehat (IDX)",
                "—",
                "Data belum tersedia" if not errors["idx"] else "Gagal memuat IDX",
                accent="slate",
                horizontal=True,
            )

    with r2_c2:
        if not errors["ojk"] or not errors["ca"]:
            total_risk_signals = ojk_redflag_cnt + ca_delist_cnt
            _render_kpi_card(
                "Radar Risiko (OJK & IDX)",
                f"{total_risk_signals:,} Sinyal",
                f"{ojk_redflag_cnt} Red Flag · {ca_delist_cnt} Delisting",
                accent="red" if total_risk_signals > 0 else "green",
                subnote=f"{ojk_prospek_cnt:,} izin baru OJK · {ca_ekspansi_cnt:,} ekspansi bursa",
                horizontal=True,
            )
        else:
            _render_kpi_card(
                "Radar Risiko (OJK & IDX)",
                "—",
                "Gagal memuat OJK/Bursa",
                accent="slate",
                horizontal=True,
            )

    st.divider()

    # ------------------------------------------------------------------------
    # 2. BARIS 2 — SOROTAN UTAMA: PELUANG VS RISIKO (TERPISAH 2 BARIS AGAR SEJAJAR)
    # ------------------------------------------------------------------------

    # BARIS 2A: Judul Kolom + Grafik Kiri & 4 Kartu Risiko Kanan
    top_opp, top_risk = st.columns(2, gap="large")
    top5_kbli = bi_metrics["top5_kbli"]

    with top_opp:
        st.subheader("🟢 Sinyal Peluang Teratas")
        with st.container(border=True, height=252):
            if errors["bi"]:
                st.warning(f"Data kredit sektor BI belum dapat dimuat: {errors['bi']}")
            elif top5_kbli.empty:
                st.info("Belum ada data pertumbuhan kredit sektor KBLI yang memenuhi kriteria.")
            else:
                plot_kbli = top5_kbli.sort_values("yoy_growth_pct", ascending=True).copy()
                plot_kbli["label_pendek"] = plot_kbli["sektor_kbli"].astype(str).apply(
                    lambda s: _short_text(s, 28)
                )
                plot_kbli["bar_text"] = plot_kbli.apply(
                    lambda r: f"{r['yoy_growth_pct']:+.1f}% (Rp {r['kredit_triliun_rp']:,.1f} T)",
                    axis=1,
                )
                max_yoy = float(plot_kbli["yoy_growth_pct"].max())
                x_upper = max_yoy * 1.52 if max_yoy > 0 else 10.0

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
                    textposition="outside",
                    cliponaxis=False,
                    hovertemplate=(
                        "<b>%{customdata[0]}</b><br>"
                        "Pertumbuhan Kredit (YoY): %{x:+.2f}%<br>"
                        "Total Kredit: Rp %{customdata[1]:,.2f} T<extra></extra>"
                    ),
                )
                fig_bi.update_layout(
                    title=dict(
                        text=f"Top 5 Sektor Kredit Usaha Tumbuh Tercepat (% YoY, {bi_metrics['periode_label']})",
                        font=dict(size=13),
                    ),
                    paper_bgcolor="rgba(0,0,0,0)",
                    plot_bgcolor="rgba(0,0,0,0)",
                    font=dict(color="#ecf7ff", size=11),
                    height=194,
                    margin=dict(l=4, r=12, t=28, b=22),
                    xaxis=dict(
                        title=dict(text="", standoff=0),
                        automargin=False,
                        range=[0, x_upper],
                        gridcolor="rgba(157,168,191,0.12)",
                        zeroline=False,
                    ),
                    yaxis=dict(title=dict(text=""), showgrid=False),
                    coloraxis_showscale=False,
                )
                st.plotly_chart(fig_bi, width="stretch", key="overview_top5_kbli_chart")
                st.markdown(
                    '<div style="text-align:center;font-size:0.78rem;color:#cbd5e1;margin-top:-16px;line-height:1.2;">'
                    'Pertumbuhan Tahunan / YoY (%)</div>',
                    unsafe_allow_html=True,
                )

    with top_risk:
        st.subheader("🔴 Radar Risiko & Kewaspadaan")
        _render_risk_grid_2x2(
            [
                (
                    "Red Flag OJK",
                    f"{ojk_redflag_cnt:,} Dokumen",
                    "Sanksi administratif, tutup, atau cabut izin",
                    "red",
                ),
                (
                    "Risiko Keluar Bursa",
                    f"{ca_delist_cnt:,} Aksi",
                    "Delisting penuh/sebagian emiten di IDX",
                    "red",
                ),
                (
                    "Emiten Modal Minus",
                    f"{idx_metrics['defisiensi']:,} Perusahaan",
                    "Total utang melebihi seluruh aset (Ekuitas ≤ 0)",
                    "red",
                ),
                (
                    "Emiten Utang Tinggi",
                    f"{idx_metrics['high_lev']:,} Perusahaan",
                    "Rasio utang terhadap modal > 2,0x (DER > 2)",
                    "amber",
                ),
            ]
        )

    # BARIS 2B: Kedua Tab Tabel di Baris Terpisah (Dijamin 100% Sejajar Atas & Bawah)
    tbl_opp, tbl_risk = st.columns(2, gap="large")

    with tbl_opp:
        tab_bkpm, tab_idx_sehat = st.tabs(
            ["📈 Top 5 Subsektor Investasi (BKPM)", "💎 Top 5 Emiten Sehat (Kas Terbesar)"]
        )

        with tab_bkpm:
            if errors["bkpm"]:
                st.warning(f"Data BKPM belum dapat dimuat: {errors['bkpm']}")
            elif bkpm_top5.empty:
                st.info("Data pertumbuhan QoQ subsektor BKPM belum tersedia.")
            else:
                disp_bkpm = pd.DataFrame(
                    {
                        "Subsektor": bkpm_top5["subsektor"],
                        "Status": bkpm_top5["status"],
                        "Investasi (Rp T)": pd.to_numeric(
                            bkpm_top5["investasi_triliun"], errors="coerce"
                        ).round(2),
                        "Tumbuh QoQ": pd.to_numeric(
                            bkpm_top5["growth_qoq_pct"], errors="coerce"
                        ).round(1),
                    }
                )
                st.dataframe(
                    disp_bkpm,
                    hide_index=True,
                    use_container_width=True,
                    height=225,
                    column_config={
                        "Subsektor": st.column_config.TextColumn("Subsektor", width="medium"),
                        "Status": st.column_config.TextColumn("Status", width="small"),
                        "Investasi (Rp T)": st.column_config.NumberColumn(
                            "Investasi", format="Rp %.2f T", width="small"
                        ),
                        "Tumbuh QoQ": st.column_config.NumberColumn(
                            "QoQ", format="%+.1f%%", width="small"
                        ),
                    },
                )

        with tab_idx_sehat:
            top_sehat_df = idx_metrics["top_sehat"]
            if errors["idx"]:
                st.warning(f"Data keuangan emiten IDX belum dapat dimuat: {errors['idx']}")
            elif top_sehat_df.empty:
                st.info("Belum ada data emiten berstatus Sehat.")
            else:
                disp_sehat = pd.DataFrame(
                    {
                        "Kode": top_sehat_df["kode_emiten"],
                        "Perusahaan": top_sehat_df["nama_perusahaan"],
                        "Sektor": top_sehat_df["sektor_nama"],
                        "Kas (Rp T)": top_sehat_df["cash_triliun_idr"].round(2),
                        "Kenaikan Kas": top_sehat_df["cash_growth_pct"].round(1),
                    }
                )
                st.dataframe(
                    disp_sehat,
                    hide_index=True,
                    use_container_width=True,
                    height=225,
                    column_config={
                        "Kode": st.column_config.TextColumn("Kode", width="small"),
                        "Perusahaan": st.column_config.TextColumn("Perusahaan", width="medium"),
                        "Sektor": st.column_config.TextColumn("Sektor", width="small"),
                        "Kas (Rp T)": st.column_config.NumberColumn(
                            "Kas", format="Rp %.2f T", width="small"
                        ),
                        "Kenaikan Kas": st.column_config.NumberColumn(
                            "Kas %", format="%+.1f%%", width="small"
                        ),
                    },
                )

    with tbl_risk:
        tab_ojk_rf, tab_idx_risk = st.tabs(
            ["🔴 Peringatan OJK Terbaru", "⚠️ Emiten Berisiko (Delisting / Modal Minus)"]
        )

        with tab_ojk_rf:
            if errors["ojk"]:
                st.warning(f"Data pengumuman OJK belum dapat dimuat: {errors['ojk']}")
            elif ojk_redflag_df.empty:
                st.info("Tidak ada peringatan sanksi/cabut izin OJK yang tercatat.")
            else:
                rf_view = ojk_redflag_df.head(8)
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
                    use_container_width=True,
                    height=225,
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
                for _, r in ca_delist_df.head(5).iterrows():
                    risk_rows.append(
                        {
                            "Kode": r["kode_emiten"],
                            "Perusahaan": r["nama_perusahaan"] if pd.notna(r["nama_perusahaan"]) else "—",
                            "Sinyal Risiko": f"🔴 {r['jenis_tindakan']}",
                            "DER": round(float(r["der_ratio"]), 2) if pd.notna(r["der_ratio"]) else None,
                        }
                    )
            if not idx_metrics["risk_rows"].empty:
                for _, r in idx_metrics["risk_rows"].head(8).iterrows():
                    flag_lbl = (
                        "🔴 Modal Minus"
                        if "Defisiensi" in str(r["financial_health_flag"])
                        else "🟡 Utang Tinggi"
                    )
                    risk_rows.append(
                        {
                            "Kode": r["kode_emiten"],
                            "Perusahaan": r["nama_perusahaan"],
                            "Sinyal Risiko": flag_lbl,
                            "DER": round(float(r["der_ratio"]), 2) if pd.notna(r["der_ratio"]) else None,
                        }
                    )

            if errors["idx"] and errors["ca"]:
                st.warning("Data emiten berisiko belum dapat dimuat dari database.")
            elif not risk_rows:
                st.info("Tidak ada emiten berisiko tinggi yang tercatat saat ini.")
            else:
                disp_risk = (
                    pd.DataFrame(risk_rows)
                    .drop_duplicates(subset=["Kode", "Sinyal Risiko"])
                    .head(8)
                )
                st.dataframe(
                    disp_risk,
                    hide_index=True,
                    use_container_width=True,
                    height=225,
                    column_config={
                        "Kode": st.column_config.TextColumn("Kode", width="small"),
                        "Perusahaan": st.column_config.TextColumn("Perusahaan", width="medium"),
                        "Sinyal Risiko": st.column_config.TextColumn("Sinyal Risiko", width="small"),
                        "DER": st.column_config.NumberColumn("DER", format="%.2f", width="small"),
                    },
                )

    st.divider()

    # ------------------------------------------------------------------------
    # SIAPKAN RINGKASAN TEMUAN TERBARU (UNTUK AI PANEL & GRID 2x2)
    # ------------------------------------------------------------------------
    top_bkpm_txt = (
        f"{_short_text(bkpm_top5.iloc[0]['subsektor'], 34)} ({float(bkpm_top5.iloc[0]['growth_qoq_pct']):+.1f}% QoQ)"
        if not bkpm_top5.empty
        else "data pertumbuhan subsektor tersedia"
    )
    top_kbli_txt = (
        f"{_short_text(top5_kbli.iloc[0]['sektor_kbli'], 30)} ({float(top5_kbli.iloc[0]['yoy_growth_pct']):+.1f}% YoY)"
        if not top5_kbli.empty
        else "data kredit perbankan tersedia"
    )
    macro_finding_html = (
        f"Investasi tercepat: <strong style='color:#ffffff;'>{html.escape(top_bkpm_txt)}</strong> · "
        f"Kredit B2B tercepat: <strong style='color:#ffffff;'>{html.escape(top_kbli_txt)}</strong>."
    )

    if not ojk_r_df.empty:
        top_reg = ojk_r_df.iloc[0]
        satker_name = SATKER_SHORT.get(str(top_reg["satker"]), str(top_reg["satker"]))
        reg_cnt = int(top_reg["jumlah"])
        reg_finding_html = (
            f"Rancangan aturan terbanyak di <strong style='color:#ffffff;'>{html.escape(satker_name)}</strong> "
            f"({reg_cnt:,} dokumen), disertai <strong style='color:#ffffff;'>{ca_ekspansi_cnt:,} aksi galang dana</strong> bursa."
        )
    else:
        reg_finding_html = (
            f"Tercatat <strong style='color:#ffffff;'>{ojk_prospek_cnt:,} izin baru OJK</strong> dan "
            f"<strong style='color:#ffffff;'>{ojk_redflag_cnt:,} peringatan Red Flag</strong>."
        )

    open_jobs = int(talent_sum.iloc[0]["career_open_count"] or 0) if not talent_sum.empty else 0
    open_comp = int(talent_sum.iloc[0]["career_open_companies"] or 0) if not talent_sum.empty else 0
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
        f"<strong style='color:#ffffff;'>{open_jobs:,} lowongan OPEN</strong> di "
        f"<strong style='color:#ffffff;'>{open_comp:,} perusahaan</strong> "
        f"(tersibuk: {html.escape(top_hire_sector)}) · Ekspor terbesar: {html.escape(top_hs2_txt)}."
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
            f"<strong style='color:#ffffff;'>{total_news:,} artikel</strong> "
            f"(<strong style='color:#ffffff;'>{recent_news:,}</strong> dalam 14 hari terakhir, "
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
    # 3. BARIS 3 (OPSI 1) — PANEL AI EXECUTIVE SUMMARY (LEGA & ANTI-GHOSTING)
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
            f"{r['subsektor']} [{r['status']}] ({float(r['growth_qoq_pct']):+.1f}% QoQ, Rp {float(r['investasi_triliun']):.2f} T)"
            for _, r in bkpm_top5.head(3).iterrows()
        )
        if not bkpm_top5.empty
        else "tidak tersedia"
    )
    idx_sehat_all = (
        snapshot["idx_fin"][snapshot["idx_fin"]["financial_health_flag"] == "Sehat"].copy()
        if not snapshot["idx_fin"].empty
        else pd.DataFrame()
    )
    if not idx_sehat_all.empty:
        idx_sehat_all["cash_triliun_idr"] = (
            pd.to_numeric(idx_sehat_all["cash_current_idr"], errors="coerce") / 1e12
        )
        diverse_sehat = (
            idx_sehat_all.sort_values("cash_triliun_idr", ascending=False)
            .groupby("sektor_nama", as_index=False)
            .head(2)
            .sort_values("cash_triliun_idr", ascending=False)
            .head(6)
        )
        top_sehat_lines = "; ".join(
            f"{r['kode_emiten']} ({r['nama_perusahaan']}, Sektor: {r['sektor_nama']}, Kas Rp {r['cash_triliun_idr']:,.2f} T)"
            for _, r in diverse_sehat.iterrows()
        )
    else:
        top_sehat_lines = "tidak tersedia"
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
Investasi BKPM ({bkpm_period}): Total {format_rp_triliun(inv_total, 2) if inv_total is not None else 'N/A'} | Top subsektor QoQ: {top_bkpm_lines}
Kredit Usaha BI B2B ({bi_metrics['periode_label']}): Total {format_rp_triliun(bi_metrics['total_t'], 2) if bi_metrics['total_t'] is not None else 'N/A'} ({format_pct(bi_metrics['yoy_pct']) if bi_metrics['yoy_pct'] is not None else 'N/A'} YoY) | Top sektor KBLI: {top_kbli_lines}
Kesehatan Emiten IDX: {idx_metrics['sehat']} dari {idx_metrics['total']} emiten Sehat ({format_id_number(idx_metrics['sehat_pct'], 0) if idx_metrics['sehat_pct'] is not None else 'N/A'}%), Modal Minus: {idx_metrics['defisiensi']}, Utang Tinggi: {idx_metrics['high_lev']} | Contoh emiten sehat cadangan kas besar: {top_sehat_lines} | Contoh berisiko: {risk_examples}
Regulasi OJK & Aksi Bursa: Prospek Izin Baru OJK {ojk_prospek_cnt}, Red Flag OJK {ojk_redflag_cnt} dokumen (sanksi administratif/cabut izin), Rancangan Regulasi OJK terbanyak: {ojk_reg_lines}, Sinyal Ekspansi Bursa {ca_ekspansi_cnt}, Delisting {ca_delist_cnt} ({delist_examples})
Perdagangan & Rekrutmen: Neraca Dagang ({trade_period}): {tb_status} ({f'USD {format_id_number(abs(tb_bil), 2)} M' if tb_bil is not None else 'N/A'}), Top HS2: {top_hs2_txt} | Lowongan terbuka: {open_jobs} posisi di {open_comp} perusahaan
Berita: {news_finding_plain}
""".strip()

    deterministic_risk_rows = _build_deterministic_risk_rows(
        idx_metrics,
        ca_delist_df,
        ojk_redflag_cnt,
    )
    _render_ai_executive_panel(ai_context, deterministic_risk_rows)

    st.divider()

    # ------------------------------------------------------------------------
    # 4. BARIS 4 — PANDUAN EKSPLORASI HALAMAN DETAIL (GRID 2x2 SERAGAM)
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