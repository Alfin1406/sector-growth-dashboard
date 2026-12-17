from __future__ import annotations

import html
from typing import Any

import pandas as pd
import plotly.express as px
import streamlit as st

from utils.ai import generate_ai_summary
from utils.db import fetch_cached_dataframe
from utils.ui import format_id_number


# ============================================================
# KONTRAK DATA SILVER VIEWS
# ============================================================
# BPS: silver_bps_observations, silver_bps_sector_timeseries,
#      silver_bps_pdrb_reconciliation
# BKPM: silver_bkpm_investments
# Semua agregasi utama dilakukan di PostgreSQL, bukan memuat record mentah.

BPS_OPTIONS_SQL = """
    SELECT DISTINCT year
    FROM public.silver_bps_observations
    WHERE variable_id IN (2775, 2776)
      AND category_type = 'industry'
      AND LOWER(BTRIM(frequency)) = 'quarterly'
    ORDER BY year DESC
"""

BKPM_PERIODS_SQL = """
    SELECT year, quarter, MAX(source_quarter) AS source_quarter
    FROM public.silver_bkpm_investments
    WHERE period_status = 'VALID'
      AND year IS NOT NULL
      AND quarter IS NOT NULL
    GROUP BY year, quarter
    ORDER BY year DESC, quarter DESC
"""

BKPM_SECTORS_SQL = """
    SELECT DISTINCT BTRIM(sektor_utama) AS sektor_utama
    FROM public.silver_bkpm_investments
    WHERE NULLIF(BTRIM(sektor_utama), '') IS NOT NULL
    ORDER BY sektor_utama
"""

# Average PDRB per kabupaten/kota, 17 business-field categories, and price basis.
# variable_id 2776 = ADHB; variable_id 2775 = ADHK (verified against BPS observations).
BPS_SECTOR_AVERAGE_SQL = """
    SELECT
        turvar_id,
        BTRIM(turvar_label) AS industry_category,
        sector_group,
        price_basis,
        AVG(value)::numeric AS average_value,
        COUNT(*) AS total_observations,
        COUNT(DISTINCT vervar_id) AS total_regions
    FROM public.silver_bps_observations
    WHERE year = :year
      AND variable_id IN (2775, 2776)
      AND category_type = 'industry'
      AND LOWER(BTRIM(frequency)) = 'quarterly'
      AND value IS NOT NULL
      AND CASE
          WHEN UPPER(BTRIM(quarter)) IN ('Q1', 'Q2', 'Q3', 'Q4')
          THEN RIGHT(UPPER(BTRIM(quarter)), 1)::INTEGER
          ELSE NULL
      END BETWEEN :start_quarter AND :end_quarter
      AND (:price_basis = 'ADHB & ADHK' OR price_basis = :price_basis)
    GROUP BY turvar_id, BTRIM(turvar_label), sector_group, price_basis
    ORDER BY turvar_id, price_basis
"""

BPS_RECONCILIATION_KPI_SQL = """
    SELECT
        COUNT(*) AS total_records,
        COUNT(*) FILTER (
            WHERE reconciliation_status = 'WITHIN_TOLERANCE'
              AND within_review_tolerance IS TRUE
        ) AS within_tolerance
    FROM public.silver_bps_pdrb_reconciliation
    WHERE year = :year
      AND quarter IN ('Q1', 'Q2')
      AND (:price_basis = 'ADHB & ADHK' OR price_basis = :price_basis)
"""

# Latest quarter within selected period. PMA and PMDN values are kept
# separately for the card caption, while the selected status filters totals.
BKPM_LATEST_KPI_SQL = """
    WITH latest_period AS (
        SELECT MAX(quarter) AS quarter
        FROM public.silver_bkpm_investments
        WHERE year = :year
          AND period_status = 'VALID'
          AND quarter BETWEEN :start_quarter AND :end_quarter
    ),
    base AS (
        SELECT
            b.status_penanaman_modal,
            BTRIM(b.sektor_utama) AS sektor_utama,
            SUM(b.investasi_rp_juta) / 1000000.0 AS investasi_triliun,
            SUM(b.investasi_us_ribu) / 1000000.0 AS investasi_us_miliar,
            SUM(b.tki) AS total_tki,
            COUNT(*) AS total_records
        FROM public.silver_bkpm_investments b
        CROSS JOIN latest_period p
        WHERE b.year = :year
          AND b.quarter = p.quarter
          AND b.period_status = 'VALID'
          AND (:status = 'PMA + PMDN' OR b.status_penanaman_modal = :status)
          AND (:sector = 'Semua' OR BTRIM(b.sektor_utama) = :sector)
        GROUP BY b.status_penanaman_modal, BTRIM(b.sektor_utama)
    )
    SELECT
        (SELECT quarter FROM latest_period) AS latest_quarter,
        COALESCE(SUM(investasi_triliun), 0) AS total_investasi_triliun,
        COALESCE(SUM(investasi_triliun) FILTER (WHERE status_penanaman_modal = 'PMA'), 0) AS pma_triliun,
        COALESCE(SUM(investasi_triliun) FILTER (WHERE status_penanaman_modal = 'PMDN'), 0) AS pmdn_triliun,
        COALESCE(SUM(total_tki), 0) AS total_tki,
        COALESCE(SUM(total_records), 0) AS total_records
    FROM base
"""

BKPM_SECONDARY_SHARE_SQL = """
    WITH latest_period AS (
        SELECT MAX(quarter) AS quarter
        FROM public.silver_bkpm_investments
        WHERE year = :year
          AND period_status = 'VALID'
          AND quarter BETWEEN :start_quarter AND :end_quarter
    ),
    totals AS (
        SELECT
            SUM(investasi_rp_juta) FILTER (
                WHERE UPPER(BTRIM(sektor_utama)) LIKE '%SEKUNDER%'
            ) / 1000000.0 AS secondary_triliun,
            SUM(investasi_rp_juta) / 1000000.0 AS total_triliun
        FROM public.silver_bkpm_investments b
        CROSS JOIN latest_period p
        WHERE b.year = :year
          AND b.quarter = p.quarter
          AND b.period_status = 'VALID'
          AND (:status = 'PMA + PMDN' OR b.status_penanaman_modal = :status)
          AND (:sector = 'Semua' OR BTRIM(b.sektor_utama) = :sector)
    )
    SELECT
        COALESCE(secondary_triliun, 0) AS secondary_triliun,
        COALESCE(total_triliun, 0) AS total_triliun,
        CASE WHEN total_triliun > 0
            THEN secondary_triliun / total_triliun * 100.0
            ELSE NULL
        END AS secondary_share_pct
    FROM totals
"""

BKPM_TREND_SQL = """
    WITH quarterly AS (
        SELECT
            year,
            quarter,
            COALESCE(SUM(investasi_rp_juta) FILTER (
                WHERE status_penanaman_modal = 'PMA'
            ), 0) / 1000000.0 AS pma_triliun,
            COALESCE(SUM(investasi_rp_juta) FILTER (
                WHERE status_penanaman_modal = 'PMDN'
            ), 0) / 1000000.0 AS pmdn_triliun
        FROM public.silver_bkpm_investments
        WHERE period_status = 'VALID'
          AND year = :year
          AND quarter BETWEEN :start_quarter AND :end_quarter
          AND (:sector = 'Semua' OR BTRIM(sektor_utama) = :sector)
        GROUP BY year, quarter
    )
    SELECT year, quarter, series, investasi_triliun
    FROM quarterly
    CROSS JOIN LATERAL (
        VALUES
            ('PMA', pma_triliun),
            ('PMDN', pmdn_triliun),
            ('Total', pma_triliun + pmdn_triliun)
    ) AS comparison(series, investasi_triliun)
    ORDER BY year, quarter,
        CASE series WHEN 'PMA' THEN 1 WHEN 'PMDN' THEN 2 ELSE 3 END
"""

BKPM_SECTOR_DISTRIBUTION_SQL = """
    WITH filtered AS (
        SELECT year, quarter, nama_sektor, investasi_rp_juta
        FROM public.silver_bkpm_investments
        WHERE period_status = 'VALID'
          AND year = :year
          AND quarter BETWEEN :start_quarter AND :end_quarter
          AND (:status = 'PMA + PMDN' OR status_penanaman_modal = :status)
          AND (:sector = 'Semua' OR BTRIM(sektor_utama) = :sector)
    ),
    subsector_totals AS (
        SELECT
            year,
            quarter,
            BTRIM(nama_sektor) AS subsektor,
            SUM(investasi_rp_juta) / 1000000.0 AS investasi_triliun
        FROM filtered
        WHERE NULLIF(BTRIM(nama_sektor), '') IS NOT NULL
        GROUP BY year, quarter, BTRIM(nama_sektor)
    ),
    period_totals AS (
        SELECT year, quarter,
               SUM(investasi_rp_juta) / 1000000.0 AS total_investasi_triliun
        FROM filtered
        GROUP BY year, quarter
    )
    SELECT
        s.year,
        s.quarter,
        s.subsektor,
        s.investasi_triliun,
        CASE WHEN t.total_investasi_triliun > 0
             THEN s.investasi_triliun / t.total_investasi_triliun * 100.0
             ELSE 0 END AS share_pct
    FROM subsector_totals s
    JOIN period_totals t USING (year, quarter)
    ORDER BY s.year, s.quarter, s.investasi_triliun DESC
"""

# Top 5 is ranked by consecutive-quarter growth, not by absolute investment.
# Current-quarter records and zero-investment counts are returned for the table.
BKPM_TOP5_SQL = """
    WITH base AS (
        SELECT
            year,
            quarter,
            (year * 4 + quarter) AS period_index,
            status_penanaman_modal,
            BTRIM(sektor_utama) AS sektor_utama,
            REGEXP_REPLACE(BTRIM(nama_sektor), '[[:space:]]+', ' ', 'g') AS subsektor,
            SUM(investasi_rp_juta) / 1000000.0 AS investasi_triliun,
            COUNT(*) AS total_records,
            COUNT(*) FILTER (WHERE zero_investment_flag) AS zero_records
        FROM public.silver_bkpm_investments
        WHERE period_status = 'VALID'
          AND year BETWEEN :year - 1 AND :year
          AND (year < :year OR quarter <= :end_quarter)
          AND (:table_status = 'Semua' OR status_penanaman_modal = :table_status)
          AND (:sector = 'Semua' OR BTRIM(sektor_utama) = :sector)
          AND (
              :search_pattern = '%'
              OR REGEXP_REPLACE(BTRIM(nama_sektor), '[[:space:]]+', ' ', 'g') ILIKE :search_pattern
              OR BTRIM(provinsi) ILIKE :search_pattern
          )
          AND NULLIF(BTRIM(nama_sektor), '') IS NOT NULL
        GROUP BY
            year, quarter, status_penanaman_modal,
            BTRIM(sektor_utama),
            REGEXP_REPLACE(BTRIM(nama_sektor), '[[:space:]]+', ' ', 'g')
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
    ),
    latest AS (
        SELECT MAX(quarter) AS quarter
        FROM public.silver_bkpm_investments
        WHERE year = :year
          AND period_status = 'VALID'
          AND quarter BETWEEN :start_quarter AND :end_quarter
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
        ) AS growth_qoq_pct,
        l.total_records,
        l.zero_records
    FROM lagged l
    CROSS JOIN latest p
    WHERE l.year = :year
      AND l.quarter = p.quarter
      AND l.previous_period_index = l.period_index - 1
      AND l.previous_investasi_triliun >= 0.01
      AND l.investasi_triliun > 0
    ORDER BY growth_qoq_pct DESC NULLS LAST
    LIMIT 5
"""

BKPM_QUALITY_SQL = """
    SELECT
        COUNT(*) AS total_records,
        COUNT(*) FILTER (WHERE zero_investment_flag) AS zero_investment,
        COUNT(*) FILTER (WHERE negative_tki_flag) AS negative_tki,
        COUNT(*) FILTER (WHERE negative_investment_flag) AS negative_investment,
        COUNT(*) FILTER (WHERE period_status = 'NEEDS_REVIEW') AS invalid_periods
    FROM public.silver_bkpm_investments
    WHERE year = :year
      AND quarter = :quarter
"""


# ============================================================
# FORMAT / CHART HELPERS
# ============================================================

COLORS = {
    "navy": "#29264f",
    "indigo": "#4f5c9a",
    "sage": "#c4c9a7",
    "cyan": "#00e8fd",
    "purple": "#a45cec",
    "green": "#00fc22",
    "gold": "#eed815",
    "muted": "#9da8bf",
}


def _num(value: Any, decimals: int = 2) -> str:
    if value is None or pd.isna(value):
        return "—"
    return format_id_number(float(value), decimals)


def _money_trillion(value: Any, decimals: int = 3) -> str:
    if value is None or pd.isna(value):
        return "Rp —"
    return f"Rp {_num(value, decimals)} T"


def _dark_chart(fig, height: int = 300):
    fig.update_layout(
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(color="#e8edf8", size=11),
        height=height,
        margin=dict(l=12, r=12, t=48, b=18),
        legend=dict(
            orientation="h",
            yanchor="bottom",
            y=1.02,
            xanchor="left",
            x=0,
            title_text="",
        ),
    )
    fig.update_xaxes(showgrid=False, zeroline=False)
    fig.update_yaxes(gridcolor="rgba(157,168,191,0.14)", zeroline=False)
    return fig


def _card_metric(title: str, value: str, caption: str = "") -> None:
    with st.container(border=True):
        st.caption(title)
        st.markdown(f"<div style='font-size:1.55rem;font-weight:750;line-height:1.2'>{html.escape(value)}</div>", unsafe_allow_html=True)
        if caption:
            st.caption(caption)


def _query(sql: str, params: dict[str, Any] | None = None) -> pd.DataFrame:
    return fetch_cached_dataframe(sql, params=params or {})


def _period_choices(periods: pd.DataFrame) -> list[dict[str, int | str]]:
    """Create a default full available range plus individual quarter ranges."""
    if periods.empty:
        return []

    available: dict[int, list[int]] = {}
    for _, row in periods.iterrows():
        year = int(row["year"])
        quarter = int(row["quarter"])
        available.setdefault(year, []).append(quarter)

    choices: list[dict[str, int | str]] = []
    for year in sorted(available, reverse=True):
        qs = sorted(set(available[year]))
        if not qs:
            continue
        first_q, last_q = qs[0], qs[-1]
        choices.append({
            "label": f"{year} TW{first_q}–TW{last_q}",
            "year": year,
            "start_quarter": first_q,
            "end_quarter": last_q,
        })
        for q in reversed(qs):
            choices.append({
                "label": f"{year} TW{q}",
                "year": year,
                "start_quarter": q,
                "end_quarter": q,
            })
    return choices


def _render_top5_chart(top5: pd.DataFrame) -> None:
    st.markdown("**Top 5 Subsektor · Pertumbuhan QoQ**")
    if top5.empty:
        st.info("Belum ada subsektor yang memenuhi kriteria pertumbuhan QoQ.")
        return

    chart_df = top5[["subsektor", "growth_qoq_pct"]].copy()
    chart_df["growth_qoq_pct"] = pd.to_numeric(chart_df["growth_qoq_pct"], errors="coerce")
    chart_df = chart_df.dropna(subset=["growth_qoq_pct"]).sort_values("growth_qoq_pct")
    if chart_df.empty:
        st.info("Nilai pertumbuhan subsektor tidak tersedia.")
        return

    fig = px.bar(
        chart_df,
        x="growth_qoq_pct",
        y="subsektor",
        orientation="h",
        text="growth_qoq_pct",
        color_discrete_sequence=[COLORS["cyan"]],
        labels={"subsektor": "Subsektor", "growth_qoq_pct": "Pertumbuhan QoQ (%)"},
    )
    fig.update_traces(texttemplate="%{x:.1f}%", textposition="outside", cliponaxis=False)
    _dark_chart(fig, max(300, 58 * len(chart_df) + 80))
    fig.update_layout(showlegend=False, xaxis_title="Pertumbuhan QoQ (%)", yaxis_title="", margin=dict(l=12, r=48, t=24, b=36))
    fig.update_yaxes(autorange="reversed")
    st.plotly_chart(fig, use_container_width=True, key="atha_wire_top5_growth_bar")

def _top5_params(
    year: int,
    end_quarter: int,
    table_status: str,
    sector: str,
    search_text: str = "",
) -> dict[str, Any]:
    pattern = f"%{search_text.strip()}%" if search_text.strip() else "%"
    return {
        "year": year,
        "start_quarter": 1,
        "end_quarter": end_quarter,
        "table_status": table_status,
        "sector": sector,
        "search_pattern": pattern,
    }


def _generate_ai_insight(
    period_label: str,
    selected_status: str,
    selected_sector: str,
    investment_summary: dict[str, Any],
    secondary: dict[str, Any],
    reconciliation: dict[str, Any],
    top5: pd.DataFrame,
) -> str:
    if top5.empty:
        top5_text = "Belum tersedia karena data pembanding berurutan belum memenuhi kriteria."
    else:
        top5_text = "\n".join(
            f"{i}. {row['subsektor']}: {float(row['growth_qoq_pct']):+.2f}% QoQ; "
            f"realisasi Rp {float(row['investasi_triliun']):.3f} T; "
            f"status {row['status']}; sektor {row['sektor_utama']}"
            for i, (_, row) in enumerate(top5.head(5).iterrows(), start=1)
        )

    prompt = f"""Bertindak sebagai analis ekonomi dan investasi untuk PLN Icon Plus.
Buat insight eksekutif ringkas dalam Bahasa Indonesia, maksimal 220 kata.
Gunakan hanya fakta di bawah. Jangan mengarang penyebab, proyeksi, atau hubungan kausal.

Periode: {period_label}
Filter status: {selected_status}
Filter sektor utama: {selected_sector}
Total investasi periode terakhir: Rp {investment_summary.get('total_investasi_triliun', 0):.3f} T
PMA: Rp {investment_summary.get('pma_triliun', 0):.3f} T
PMDN: Rp {investment_summary.get('pmdn_triliun', 0):.3f} T
Kontribusi sektor sekunder: {secondary.get('secondary_share_pct') if secondary.get('secondary_share_pct') is not None else 'tidak tersedia'} persen
Rekonsiliasi PDRB dalam toleransi: {reconciliation.get('within_tolerance', 0)} dari {reconciliation.get('total_records', 0)} baris
Top subsektor berdasarkan pertumbuhan QoQ:
{top5_text}

Format tepat:
**Ringkasan:** 1 paragraf.
**Peluang:** 2–3 poin terkait konektivitas digital, jaringan enterprise, data center, atau layanan ICT; tandai sebagai peluang analitis, bukan fakta.
**Catatan data:** 1 kalimat tentang batasan data yang relevan.
"""
    return generate_ai_summary(prompt)


# ============================================================
# MAIN VIEW - SESUAI WIREFRAME PPT
# ============================================================

def render() -> None:
    st.subheader("Makro & Investasi (BPS/BKPM — Atha)")
    st.caption(
        "Ringkasan PDRB BPS dan realisasi investasi BKPM untuk mendukung analisis "
        "skala wilayah, pergeseran sektor, serta prioritas subsektor."
    )

    # Load filter dimensions from database.
    try:
        periods_df = _query(BKPM_PERIODS_SQL)
        sectors_df = _query(BKPM_SECTORS_SQL)
        bps_years_df = _query(BPS_OPTIONS_SQL)
    except Exception as exc:
        st.error(f"Gagal memuat opsi filter Silver Views: {exc}")
        return

    period_options = _period_choices(periods_df)
    if not period_options:
        st.warning("Belum ada periode valid di silver_bkpm_investments.")
        return

    sector_options = ["Semua"]
    if not sectors_df.empty:
        sector_options += sectors_df["sektor_utama"].dropna().astype(str).tolist()

    bps_year_options = (
        bps_years_df["year"].dropna().astype(int).unique().tolist()
        if not bps_years_df.empty else []
    )

    # --------------------------------------------------------
    # GLOBAL FILTERS - one compact row
    # --------------------------------------------------------
    f_period, f_status, f_sector, f_basis = st.columns([1.2, 1.0, 1.0, 1.0])

    with f_period:
        period_labels = [str(item["label"]) for item in period_options]
        default_idx = 0
        selected_period_label = st.selectbox(
            "Periode",
            period_labels,
            index=default_idx,
            key="atha_macro_period",
        )

    period_cfg = next(item for item in period_options if item["label"] == selected_period_label)
    selected_year = int(period_cfg["year"])
    start_quarter = int(period_cfg["start_quarter"])
    end_quarter = int(period_cfg["end_quarter"])

    with f_status:
        selected_status = st.selectbox(
            "Status",
            ["PMA + PMDN", "PMA", "PMDN"],
            key="atha_macro_status",
        )

    with f_sector:
        selected_sector = st.selectbox(
            "Sektor Utama",
            sector_options,
            key="atha_macro_sector",
        )

    with f_basis:
        selected_basis = st.selectbox(
            "Basis Harga PDRB",
            ["ADHB & ADHK", "ADHB", "ADHK"],
            key="atha_macro_price_basis",
        )

    period_label = f"{selected_year} TW{start_quarter}–TW{end_quarter}"
    base_params = {
        "year": selected_year,
        "start_quarter": start_quarter,
        "end_quarter": end_quarter,
        "status": selected_status,
        "sector": selected_sector,
    }

    # --------------------------------------------------------
    # QUERY SUMMARY + TOP 5 FOR THE UPDATED CARD
    # --------------------------------------------------------
    try:
        kpi_df = _query(BKPM_LATEST_KPI_SQL, base_params)
        secondary_df = _query(BKPM_SECONDARY_SHARE_SQL, base_params)
        recon_df = _query(
            BPS_RECONCILIATION_KPI_SQL,
            {"year": selected_year, "price_basis": selected_basis},
        )
        top5_card_df = _query(
            BKPM_TOP5_SQL,
            _top5_params(
                selected_year,
                end_quarter,
                selected_status if selected_status != "PMA + PMDN" else "Semua",
                selected_sector,
            ),
        )
    except Exception as exc:
        st.error(f"Gagal memuat KPI Macro & Investment: {exc}")
        return

    if kpi_df.empty:
        st.warning("Tidak ada agregasi investasi untuk filter yang dipilih.")
        return

    kpi = kpi_df.iloc[0].to_dict()
    secondary = secondary_df.iloc[0].to_dict() if not secondary_df.empty else {}
    reconciliation = recon_df.iloc[0].to_dict() if not recon_df.empty else {}
    latest_quarter = kpi.get("latest_quarter")
    if latest_quarter is None or pd.isna(latest_quarter):
        st.warning("Periode terakhir tidak tersedia untuk kombinasi filter ini.")
        return
    latest_quarter = int(latest_quarter)
    latest_label = f"TW{latest_quarter} {selected_year}"

    # --------------------------------------------------------
    # FOUR KPI CARDS - PPT wireframe order
    # --------------------------------------------------------
    c1, c2, c3 = st.columns([1.0, 1.0, 1.0])

    pma_value = float(kpi.get("pma_triliun") or 0)
    pmdn_value = float(kpi.get("pmdn_triliun") or 0)
    total_value = float(kpi.get("total_investasi_triliun") or 0)
    secondary_value = float(secondary.get("secondary_triliun") or 0)
    secondary_share = secondary.get("secondary_share_pct")

    with c1:
        _card_metric(
            f"TOTAL INVESTASI BKPM ({latest_label})",
            _money_trillion(total_value),
            f"PMA {_money_trillion(pma_value)} · PMDN {_money_trillion(pmdn_value)}",
        )

    with c2:
        _card_metric(
            f"KONTRIBUSI SEKTOR SEKUNDER ({latest_label})",
            f"{_num(secondary_share, 2)}%" if secondary_share is not None else "—",
            f"{_money_trillion(secondary_value)} dari total periode terakhir",
        )

    with c3:
        recon_total = int(reconciliation.get("total_records") or 0)
        recon_valid = int(reconciliation.get("within_tolerance") or 0)
        recon_share = (recon_valid / recon_total * 100) if recon_total else None
        _card_metric(
            f"REKONSILIASI PDRB {selected_year} (Q1–Q2)",
            f"{_num(recon_valid, 0)} / {_num(recon_total, 0)}",
            f"Baris dalam toleransi 0,20 Mi Rp · {_num(recon_share, 1)}%" if recon_share is not None else "Data rekonsiliasi belum tersedia",
        )

    # --------------------------------------------------------
    # THREE CHARTS IN ONE ROW
    # --------------------------------------------------------
    ch1, ch2, ch3 = st.columns([1.05, 1.05, 1.05])

    with ch1:
        st.markdown("**PDRB Rata-rata per Kab/Kota · 17 Kategori Lapangan Usaha (Miliar Rp)**")
        bps_params = {
            "year": selected_year if selected_year in bps_year_options else (max(bps_year_options) if bps_year_options else selected_year),
            "start_quarter": start_quarter,
            "end_quarter": end_quarter,
            "price_basis": selected_basis,
        }
        try:
            bps_chart_df = _query(BPS_SECTOR_AVERAGE_SQL, bps_params)
            if bps_chart_df.empty:
                st.info("Data PDRB kategori lapangan usaha belum tersedia untuk periode/basis harga ini.")
            else:
                bps_chart_df["average_value"] = pd.to_numeric(bps_chart_df["average_value"], errors="coerce")
                bps_chart_df["turvar_id"] = pd.to_numeric(bps_chart_df["turvar_id"], errors="coerce")
                bps_chart_df = bps_chart_df.dropna(subset=["average_value", "industry_category"])

                # Default to five categories with the highest average ADHB value
                # (or highest available average if ADHB is not selected).
                ranking_basis = bps_chart_df
                if (ranking_basis["price_basis"] == "ADHB").any():
                    ranking_basis = ranking_basis[ranking_basis["price_basis"] == "ADHB"]
                default_categories = (
                    ranking_basis.groupby("industry_category")["average_value"]
                    .mean().nlargest(5).index.astype(str).tolist()
                )
                category_options = (
                    bps_chart_df[["turvar_id", "industry_category"]]
                    .drop_duplicates()
                    .sort_values("turvar_id")["industry_category"]
                    .astype(str).tolist()
                )
                selected_categories = st.multiselect(
                    "Pilih kategori lapangan usaha",
                    options=category_options,
                    default=default_categories,
                    key="atha_bps_industry_categories",
                    help="Pilih kategori lapangan usaha BPS yang ingin dibandingkan. Default menampilkan lima kategori dengan rata-rata PDRB ADHB tertinggi.",
                )
                selected_bps = bps_chart_df[
                    bps_chart_df["industry_category"].astype(str).isin(selected_categories)
                ].copy()

                if selected_bps.empty:
                    st.info("Pilih minimal satu kategori lapangan usaha untuk menampilkan PDRB.")
                else:
                    selected_bps["industry_category"] = pd.Categorical(
                        selected_bps["industry_category"],
                        categories=[c for c in category_options if c in selected_categories],
                        ordered=True,
                    )
                    fig_bps = px.bar(
                        selected_bps.sort_values(["turvar_id", "price_basis"]),
                        x="average_value",
                        y="industry_category",
                        orientation="h",
                        color="price_basis",
                        barmode="group",
                        text="average_value",
                        color_discrete_map={"ADHB": COLORS["green"], "ADHK": COLORS["gold"]},
                        labels={
                            "industry_category": "Kategori Lapangan Usaha",
                            "average_value": "Rata-rata PDRB (Miliar Rp)",
                            "price_basis": "Basis Harga",
                        },
                    )
                    fig_bps.update_traces(
                        texttemplate="%{x:,.0f}",
                        textposition="outside",
                        cliponaxis=False,
                    )
                    chart_height = max(340, 58 * len(selected_categories) + 100)
                    _dark_chart(fig_bps, chart_height)
                    fig_bps.update_layout(
                        legend_title_text="",
                        bargap=0.24,
                        margin=dict(l=12, r=48, t=42, b=32),
                    )
                    fig_bps.update_xaxes(title_text="Rata-rata PDRB (Miliar Rp)")
                    fig_bps.update_yaxes(title_text="", autorange="reversed", automargin=True, tickfont=dict(size=9))
                    st.plotly_chart(fig_bps, use_container_width=True, key="atha_wire_bps_avg_industry")
                    region_count = int(selected_bps["total_regions"].max()) if "total_regions" in selected_bps else 0
                    st.caption(
                        "Sumber: silver_bps_observations · AVG(value) per kategori lapangan usaha dan basis harga. "
                        f"Cakupan wilayah maksimum: {region_count:,} kabupaten/kota."
                    )
        except Exception as exc:
            st.warning(f"Grafik PDRB tidak dapat dimuat: {exc}")

    with ch2:
        st.markdown("**Tren Investasi BKPM: PMA, PMDN & Total (Rp T)**")
        try:
            trend_df = _query(BKPM_TREND_SQL, base_params)
            if trend_df.empty:
                st.info("Data investasi tidak tersedia untuk filter ini.")
            else:
                trend_df["investasi_triliun"] = pd.to_numeric(trend_df["investasi_triliun"], errors="coerce")
                trend_df["period_label"] = trend_df.apply(lambda r: f"TW{int(r['quarter'])}", axis=1)
                fig_invest = px.line(
                    trend_df,
                    x="period_label",
                    y="investasi_triliun",
                    color="series",
                    markers=True,
                    color_discrete_map={
                        "PMA": COLORS["cyan"],
                        "PMDN": COLORS["purple"],
                        "Total": COLORS["green"],
                    },
                    labels={
                        "period_label": "Periode",
                        "investasi_triliun": "Investasi (Rp T)",
                        "series": "Status Investasi",
                    },
                )
                fig_invest.update_traces(line=dict(width=3), marker=dict(size=7))
                _dark_chart(fig_invest, 285)
                fig_invest.update_layout(legend_title_text="")
                st.plotly_chart(fig_invest, use_container_width=True, key="atha_wire_bkpm_trend")
                st.caption("Sumber: silver_bkpm_investments. Total = PMA + PMDN.")
        except Exception as exc:
            st.warning(f"Grafik investasi tidak dapat dimuat: {exc}")

    with ch3:
        st.markdown("**Distribusi Subsektor (% Investasi)**")
        try:
            distribution_df = _query(BKPM_SECTOR_DISTRIBUTION_SQL, base_params)
            if distribution_df.empty:
                st.info("Distribusi sektor tidak tersedia untuk filter ini.")
            else:
                distribution_df["share_pct"] = pd.to_numeric(distribution_df["share_pct"], errors="coerce")
                distribution_df["investasi_triliun"] = pd.to_numeric(distribution_df["investasi_triliun"], errors="coerce")
                distribution_df["period_label"] = distribution_df.apply(lambda r: f"TW{int(r['quarter'])}", axis=1)
                subsector_options = sorted(distribution_df["subsektor"].dropna().astype(str).unique().tolist())
                default_subsectors = (
                    distribution_df.groupby("subsektor")["investasi_triliun"]
                    .sum().nlargest(5).index.astype(str).tolist()
                )
                selected_subsectors = st.multiselect(
                    "Pilih subsektor yang ditampilkan",
                    options=subsector_options,
                    default=default_subsectors,
                    key="atha_bkpm_distribution_subsectors",
                    help="Pilih satu atau beberapa subsektor agar grafik tetap mudah dibaca.",
                )
                selected_distribution = distribution_df[
                    distribution_df["subsektor"].astype(str).isin(selected_subsectors)
                ]
                if selected_distribution.empty:
                    st.info("Pilih minimal satu subsektor untuk menampilkan distribusi investasi.")
                else:
                    fig_sector = px.bar(
                        selected_distribution,
                        x="period_label",
                        y="share_pct",
                        color="subsektor",
                        barmode="stack",
                        color_discrete_sequence=[COLORS["cyan"], COLORS["green"], COLORS["purple"], COLORS["gold"], COLORS["indigo"], COLORS["sage"]],
                        labels={
                            "period_label": "Periode",
                            "share_pct": "Porsi Investasi (%)",
                            "subsektor": "Subsektor",
                        },
                    )
                    _dark_chart(fig_sector, 285)
                    fig_sector.update_layout(barmode="stack", yaxis_ticksuffix="%", legend_title_text="")
                    st.plotly_chart(fig_sector, use_container_width=True, key="atha_wire_subsector_mix")
                    st.caption(
                        "Porsi dihitung terhadap seluruh investasi pada periode dan filter yang dipilih. "
                        "Subsektor yang tidak dipilih tidak ditampilkan."
                    )
        except Exception as exc:
            st.warning(f"Grafik distribusi sektor tidak dapat dimuat: {exc}")

    # Top 5 subsektor ditampilkan sebagai chart, bukan KPI card.
    st.divider()
    _render_top5_chart(top5_card_df)
    # --------------------------------------------------------
    # SEARCH + STATUS PILLS + AI ACTION
    # --------------------------------------------------------
    st.divider()
    search_col, status_col, ai_col = st.columns([2.2, 1.8, 1.2])
    with search_col:
        subsector_search = st.text_input(
            "Cari subsektor / provinsi",
            placeholder="🔍 Cari subsektor / provinsi...",
            key="atha_macro_subsector_search",
            label_visibility="collapsed",
        )
    with status_col:
        table_status = st.segmented_control(
            "Status tabel",
            options=["PMA", "PMDN", "Semua"],
            default="Semua",
            key="atha_macro_table_status",
            label_visibility="collapsed",
        ) or "Semua"
    with ai_col:
        generate_ai = st.button(
            "✨ Generate AI Insight",
            type="primary",
            use_container_width=True,
            key="atha_macro_generate_ai",
        )

    # --------------------------------------------------------
    # TOP 5 SUBSECTOR TABLE - RANKED BY QoQ GROWTH
    # --------------------------------------------------------
    try:
        table_df = _query(
            BKPM_TOP5_SQL,
            _top5_params(
                selected_year,
                end_quarter,
                table_status,
                selected_sector,
                subsector_search,
            ),
        )
    except Exception as exc:
        table_df = pd.DataFrame()
        st.error(f"Gagal memuat Top 5 subsektor: {exc}")

    if table_df.empty:
        st.info(
            "Belum ada subsektor yang memenuhi kriteria pertumbuhan QoQ. "
            "Diperlukan data pada dua triwulan berurutan dan nilai pembanding minimal Rp10 miliar."
        )
    else:
        table_df = table_df.copy()
        table_df.insert(0, "Rank", range(1, len(table_df) + 1))
        table_df["investasi_triliun"] = pd.to_numeric(table_df["investasi_triliun"], errors="coerce")
        table_df["growth_qoq_pct"] = pd.to_numeric(table_df["growth_qoq_pct"], errors="coerce")
        display_df = table_df[[
            "Rank",
            "status",
            "sektor_utama",
            "subsektor",
            "investasi_triliun",
            "growth_qoq_pct",
            "total_records",
            "zero_records",
        ]].rename(columns={
            "status": "Status",
            "sektor_utama": "Sektor Utama",
            "subsektor": f"Subsektor · {latest_label}",
            "investasi_triliun": "Investasi (Rp T)",
            "growth_qoq_pct": "Pertumbuhan QoQ (%)",
            "total_records": "Total Record",
            "zero_records": "Record Investasi 0",
        })
        st.dataframe(
            display_df,
            hide_index=True,
            use_container_width=True,
            column_config={
                "Investasi (Rp T)": st.column_config.NumberColumn(format="%.3f"),
                "Pertumbuhan QoQ (%)": st.column_config.NumberColumn(format="%+.2f%%"),
            },
        )
        st.caption(
            "Top 5 diurutkan berdasarkan pertumbuhan QoQ pada triwulan terakhir yang dipilih. "
            "Record investasi nol tetap dihitung dan tidak dihapus. "
            "Filter pencarian mencakup nama subsektor dan provinsi."
        )

    # --------------------------------------------------------
    # DATA QUALITY NOTE (compact, below main wireframe)
    # --------------------------------------------------------
    with st.expander("Data Quality & Anomaly Monitoring BKPM"):
        try:
            quality_df = _query(
                BKPM_QUALITY_SQL,
                {"year": selected_year, "quarter": latest_quarter},
            )
            if not quality_df.empty:
                quality = quality_df.iloc[0]
                q1, q2, q3, q4 = st.columns(4)
                q1.metric("Total Record", _num(quality["total_records"], 0))
                q2.metric("Investasi Nol", _num(quality["zero_investment"], 0))
                q3.metric("TKI Negatif", _num(quality["negative_tki"], 0))
                q4.metric("Investasi Negatif", _num(quality["negative_investment"], 0))
                st.caption("Anomali dipertahankan dan ditandai melalui quality flags; tidak dihapus dari Bronze.")
        except Exception as exc:
            st.warning(f"Quality monitoring tidak dapat dimuat: {exc}")

    # --------------------------------------------------------
    # AI INSIGHTS - on demand, short prompt, selected aggregates only
    # --------------------------------------------------------
    ai_cache_key = (
        "atha_macro_ai_"
        f"{selected_year}_{start_quarter}_{end_quarter}_"
        f"{selected_status}_{selected_sector}_{selected_basis}_"
        f"{table_status}_{subsector_search.strip().lower()}"
    )
    if generate_ai:
        try:
            with st.spinner("Menyusun insight eksekutif dari agregasi Silver..."):
                ai_result = _generate_ai_insight(
                    period_label,
                    selected_status,
                    selected_sector,
                    kpi,
                    secondary,
                    reconciliation,
                    table_df,
                )
            st.session_state[ai_cache_key] = ai_result
        except Exception as exc:
            st.error(f"AI Insight gagal dibuat: {exc}")

    if ai_cache_key in st.session_state:
        st.markdown("### AI Macro & Investment Insight")
        st.markdown(st.session_state[ai_cache_key])
