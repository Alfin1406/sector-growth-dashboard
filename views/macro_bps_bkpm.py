from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import html
from typing import Any

import pandas as pd
import plotly.express as px
import streamlit as st
from sqlalchemy import text
from sqlalchemy.engine import Engine

from utils.ai import generate_ai_summary
from utils.db import get_engine
from utils.ui import format_id_number


# ============================================================
# KONTRAK DATA SILVER VIEWS (PRE-AGGREGATED SEKALI TARIK)
# ============================================================
# BPS: silver_bps_sector_timeseries, silver_bps_pdrb_reconciliation
# BKPM: silver_bkpm_investments
# Agregasi dasar dilakukan sekali di PostgreSQL secara paralel lalu
# di-cache; seluruh perubahan filter dieksekusi di memori (Pandas).

BKPM_SUMMARY_PREAGG_SQL = """
    SELECT
        year,
        quarter,
        MAX(source_quarter) AS source_quarter,
        period_status,
        status_penanaman_modal,
        BTRIM(sektor_utama) AS sektor_utama,
        COALESCE(SUM(investasi_rp_juta), 0) / 1000000.0 AS investasi_triliun,
        COALESCE(SUM(tki), 0) AS total_tki,
        COUNT(*) AS total_records,
        COUNT(*) FILTER (WHERE zero_investment_flag) AS zero_investment,
        COUNT(*) FILTER (WHERE negative_tki_flag) AS negative_tki,
        COUNT(*) FILTER (WHERE negative_investment_flag) AS negative_investment,
        COUNT(*) FILTER (WHERE period_status = 'NEEDS_REVIEW') AS invalid_periods
    FROM public.silver_bkpm_investments
    GROUP BY
        year,
        quarter,
        period_status,
        status_penanaman_modal,
        BTRIM(sektor_utama)
"""

BKPM_SUBSECTOR_PREAGG_SQL = """
    SELECT
        year,
        quarter,
        status_penanaman_modal,
        BTRIM(sektor_utama) AS sektor_utama,
        BTRIM(nama_sektor) AS nama_sektor,
        COALESCE(BTRIM(provinsi), '') AS provinsi,
        COALESCE(SUM(investasi_rp_juta), 0) / 1000000.0 AS investasi_triliun,
        COUNT(*) AS total_records,
        COUNT(*) FILTER (WHERE zero_investment_flag) AS zero_records
    FROM public.silver_bkpm_investments
    WHERE period_status = 'VALID'
      AND year IS NOT NULL
      AND quarter IS NOT NULL
      AND NULLIF(BTRIM(nama_sektor), '') IS NOT NULL
    GROUP BY
        year,
        quarter,
        status_penanaman_modal,
        BTRIM(sektor_utama),
        BTRIM(nama_sektor),
        COALESCE(BTRIM(provinsi), '')
"""

BPS_SECTOR_PREAGG_SQL = """
    SELECT
        year,
        CASE
            WHEN UPPER(BTRIM(quarter)) IN ('Q1', 'Q2', 'Q3', 'Q4')
            THEN RIGHT(UPPER(BTRIM(quarter)), 1)::INTEGER
            ELSE NULL
        END AS quarter_num,
        CASE
            WHEN LOWER(BTRIM(sector_group)) LIKE '%primer%' THEN 'Primer'
            WHEN LOWER(BTRIM(sector_group)) LIKE '%sekunder%' THEN 'Sekunder'
            WHEN LOWER(BTRIM(sector_group)) LIKE '%tersier%' THEN 'Tersier'
            ELSE NULL
        END AS sector_group_display,
        price_basis,
        SUM(value)::double precision AS sum_value,
        COUNT(value) AS count_value
    FROM public.silver_bps_sector_timeseries
    WHERE LOWER(BTRIM(frequency)) = 'quarterly'
    GROUP BY 1, 2, 3, 4
"""

BPS_RECON_PREAGG_SQL = """
    SELECT
        year,
        price_basis,
        COUNT(*) AS total_records,
        COUNT(*) FILTER (
            WHERE reconciliation_status = 'WITHIN_TOLERANCE'
              AND within_review_tolerance IS TRUE
        ) AS within_tolerance
    FROM public.silver_bps_pdrb_reconciliation
    WHERE quarter IN ('Q1', 'Q2')
    GROUP BY year, price_basis
"""


# ============================================================
# PARALLEL CACHED LOADER
# ============================================================

def _exec_query(engine: Engine, sql: str) -> pd.DataFrame:
    with engine.connect() as connection:
        return pd.read_sql_query(text(sql), connection)


@st.cache_data(ttl=900, show_spinner="Memuat data Makro & Investasi...")
def _load_macro_bundle() -> dict[str, Any]:
    """Tarik 4 dataset pra-agregasi secara paralel sekali per 15 menit."""
    engine = get_engine()
    queries = {
        "bkpm_summary": BKPM_SUMMARY_PREAGG_SQL,
        "bkpm_subsector": BKPM_SUBSECTOR_PREAGG_SQL,
        "bps_sector": BPS_SECTOR_PREAGG_SQL,
        "bps_recon": BPS_RECON_PREAGG_SQL,
    }

    results: dict[str, pd.DataFrame] = {}
    errors: dict[str, str] = {}

    with ThreadPoolExecutor(max_workers=4) as executor:
        futures = {
            name: executor.submit(_exec_query, engine, sql)
            for name, sql in queries.items()
        }
        for name, future in futures.items():
            try:
                results[name] = future.result()
            except Exception as exc:
                results[name] = pd.DataFrame()
                errors[name] = str(exc)

    # Jika sumber utama gagal, jangan simpan error ke cache.
    if "bkpm_summary" in errors:
        raise RuntimeError(errors["bkpm_summary"])

    # Normalisasi tipe & teks sekali saja saat masuk cache.
    summary_df = results["bkpm_summary"]
    if not summary_df.empty:
        summary_df["year"] = pd.to_numeric(summary_df["year"], errors="coerce")
        summary_df["quarter"] = pd.to_numeric(summary_df["quarter"], errors="coerce")
        summary_df["sektor_utama"] = summary_df["sektor_utama"].fillna("").astype(str).str.strip()
        summary_df["status_penanaman_modal"] = (
            summary_df["status_penanaman_modal"].fillna("").astype(str).str.strip()
        )
        summary_df["period_status"] = (
            summary_df["period_status"].fillna("").astype(str).str.strip()
        )
        for col in [
            "investasi_triliun",
            "total_tki",
            "total_records",
            "zero_investment",
            "negative_tki",
            "negative_investment",
            "invalid_periods",
        ]:
            summary_df[col] = pd.to_numeric(summary_df[col], errors="coerce").fillna(0)

    sub_df = results["bkpm_subsector"]
    if not sub_df.empty:
        sub_df["year"] = pd.to_numeric(sub_df["year"], errors="coerce").astype("Int64")
        sub_df["quarter"] = pd.to_numeric(sub_df["quarter"], errors="coerce").astype("Int64")
        sub_df["status_penanaman_modal"] = (
            sub_df["status_penanaman_modal"].fillna("").astype(str).str.strip()
        )
        sub_df["sektor_utama"] = sub_df["sektor_utama"].fillna("").astype(str).str.strip()
        sub_df["subsektor"] = (
            sub_df["nama_sektor"]
            .fillna("")
            .astype(str)
            .str.replace(r"\s+", " ", regex=True)
            .str.strip()
        )
        sub_df["provinsi"] = sub_df["provinsi"].fillna("").astype(str).str.strip()
        sub_df["subsektor_lower"] = sub_df["subsektor"].str.lower()
        sub_df["provinsi_lower"] = sub_df["provinsi"].str.lower()
        sub_df["investasi_triliun"] = pd.to_numeric(
            sub_df["investasi_triliun"], errors="coerce"
        ).fillna(0.0)
        sub_df["total_records"] = pd.to_numeric(
            sub_df["total_records"], errors="coerce"
        ).fillna(0).astype(int)
        sub_df["zero_records"] = pd.to_numeric(
            sub_df["zero_records"], errors="coerce"
        ).fillna(0).astype(int)

    bps_df = results["bps_sector"]
    if not bps_df.empty:
        bps_df["year"] = pd.to_numeric(bps_df["year"], errors="coerce")
        bps_df["quarter_num"] = pd.to_numeric(bps_df["quarter_num"], errors="coerce")
        bps_df["sum_value"] = pd.to_numeric(bps_df["sum_value"], errors="coerce").fillna(0.0)
        bps_df["count_value"] = pd.to_numeric(bps_df["count_value"], errors="coerce").fillna(0)

    recon_df = results["bps_recon"]
    if not recon_df.empty:
        recon_df["year"] = pd.to_numeric(recon_df["year"], errors="coerce")
        recon_df["total_records"] = pd.to_numeric(
            recon_df["total_records"], errors="coerce"
        ).fillna(0).astype(int)
        recon_df["within_tolerance"] = pd.to_numeric(
            recon_df["within_tolerance"], errors="coerce"
        ).fillna(0).astype(int)

    return {
        "bkpm_summary": summary_df,
        "bkpm_subsector": sub_df,
        "bps_sector": bps_df,
        "bps_recon": recon_df,
        "errors": errors,
    }


# ============================================================
# FORMAT / CHART / IN-MEMORY AGGREGATION HELPERS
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
        st.markdown(
            f"<div style='font-size:1.55rem;font-weight:750;line-height:1.2'>{html.escape(value)}</div>",
            unsafe_allow_html=True,
        )
        if caption:
            st.caption(caption)


def _normalize_sector_display(val: Any) -> str:
    s = str(val or "").strip()
    low = s.lower()
    if "primer" in low:
        return "Primer"
    if "sekunder" in low:
        return "Sekunder"
    if "tersier" in low:
        return "Tersier"
    return s


def _period_choices(summary_df: pd.DataFrame) -> list[dict[str, int | str]]:
    """Create a default full available range plus individual quarter ranges."""
    if summary_df.empty:
        return []

    valid = summary_df[
        (summary_df["period_status"] == "VALID")
        & summary_df["year"].notna()
        & summary_df["quarter"].notna()
    ]
    if valid.empty:
        return []

    periods = valid[["year", "quarter"]].drop_duplicates()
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


def _compute_top5(
    sub_df: pd.DataFrame,
    year: int,
    end_quarter: int,
    latest_quarter: int,
    table_status: str,
    sector: str,
    search_text: str = "",
) -> pd.DataFrame:
    """Hitung Top 5 pertumbuhan QoQ di memori (identik dengan BKPM_TOP5_SQL)."""
    if sub_df.empty:
        return pd.DataFrame()

    mask = (
        sub_df["year"].between(year - 1, year)
        & ((sub_df["year"] < year) | (sub_df["quarter"] <= end_quarter))
    )
    if table_status != "Semua":
        mask &= sub_df["status_penanaman_modal"] == table_status
    if sector != "Semua":
        mask &= sub_df["sektor_utama"] == sector

    q = search_text.strip().lower()
    if q:
        mask &= (
            sub_df["subsektor_lower"].str.contains(q, regex=False)
            | sub_df["provinsi_lower"].str.contains(q, regex=False)
        )

    filtered = sub_df.loc[mask]
    if filtered.empty:
        return pd.DataFrame()

    grouped = (
        filtered.groupby(
            ["year", "quarter", "status_penanaman_modal", "sektor_utama", "subsektor"],
            as_index=False,
        )[["investasi_triliun", "total_records", "zero_records"]]
        .sum()
    )
    grouped["period_index"] = grouped["year"].astype(int) * 4 + grouped["quarter"].astype(int)
    grouped = grouped.sort_values(
        ["status_penanaman_modal", "sektor_utama", "subsektor", "period_index"]
    )

    grp_cols = ["status_penanaman_modal", "sektor_utama", "subsektor"]
    grouped["previous_period_index"] = grouped.groupby(grp_cols)["period_index"].shift(1)
    grouped["previous_investasi_triliun"] = grouped.groupby(grp_cols)["investasi_triliun"].shift(1)

    latest_rows = grouped[
        (grouped["year"] == year)
        & (grouped["quarter"] == latest_quarter)
        & (grouped["previous_period_index"] == grouped["period_index"] - 1)
        & (grouped["previous_investasi_triliun"] >= 0.01)
        & (grouped["investasi_triliun"] > 0)
    ].copy()

    if latest_rows.empty:
        return pd.DataFrame()

    latest_rows["growth_qoq_pct"] = (
        (latest_rows["investasi_triliun"] - latest_rows["previous_investasi_triliun"])
        / latest_rows["previous_investasi_triliun"]
        * 100.0
    ).round(2)

    latest_rows = (
        latest_rows.sort_values("growth_qoq_pct", ascending=False, na_position="last")
        .head(5)
        .rename(columns={"status_penanaman_modal": "status"})
    )
    return latest_rows[
        [
            "status",
            "sektor_utama",
            "subsektor",
            "investasi_triliun",
            "growth_qoq_pct",
            "total_records",
            "zero_records",
        ]
    ].reset_index(drop=True)


def _render_top5_card(top5: pd.DataFrame) -> None:
    with st.container(border=True):
        st.caption("TOP 5 SUBSEKTOR · PERTUMBUHAN QoQ")
        if top5.empty:
            st.markdown("**Belum tersedia**")
            st.caption("Butuh dua triwulan berurutan dan basis investasi positif.")
            return

        for rank, (_, row) in enumerate(top5.head(5).iterrows(), start=1):
            name = html.escape(str(row["subsektor"]))
            growth = row.get("growth_qoq_pct")
            growth_text = f"{float(growth):+.1f}%" if pd.notna(growth) else "—"
            st.markdown(
                "<div style='display:flex;justify-content:space-between;gap:8px;"
                "padding:3px 0;border-bottom:1px solid rgba(150,160,190,.15);'>"
                f"<span style='font-size:.78rem'><b>{rank}.</b> {name}</span>"
                f"<b style='font-size:.78rem;color:#14b889'>{growth_text}</b>"
                "</div>",
                unsafe_allow_html=True,
            )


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
# INTERACTIVE FRAGMENT (FILTER TIDAK MEMICU RERUN SUB-TAB LAIN)
# ============================================================

@st.fragment
def _render_interactive_body(bundle: dict[str, Any]) -> None:
    summary_df: pd.DataFrame = bundle["bkpm_summary"]
    sub_df: pd.DataFrame = bundle["bkpm_subsector"]
    bps_df: pd.DataFrame = bundle["bps_sector"]
    recon_df: pd.DataFrame = bundle["bps_recon"]
    errors: dict[str, str] = bundle["errors"]

    period_options = _period_choices(summary_df)
    if not period_options:
        st.warning("Belum ada periode valid di silver_bkpm_investments.")
        return

    sectors = sorted(
        s for s in summary_df["sektor_utama"].dropna().astype(str).unique().tolist() if s
    )
    sector_options = ["Semua"] + sectors

    bps_year_options = (
        sorted(bps_df["year"].dropna().astype(int).unique().tolist(), reverse=True)
        if not bps_df.empty
        else []
    )

    # --------------------------------------------------------
    # GLOBAL FILTERS - one compact row
    # --------------------------------------------------------
    f_period, f_status, f_sector, f_basis = st.columns([1.2, 1.0, 1.0, 1.0])

    with f_period:
        period_labels = [str(item["label"]) for item in period_options]
        selected_period_label = st.selectbox(
            "Periode",
            period_labels,
            index=0,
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

    # --------------------------------------------------------
    # IN-MEMORY AGGREGATION FOR KPI + TOP 5 CARD
    # --------------------------------------------------------
    valid_period = summary_df[
        (summary_df["period_status"] == "VALID")
        & (summary_df["year"] == selected_year)
        & (summary_df["quarter"].between(start_quarter, end_quarter))
    ]
    if valid_period.empty:
        st.warning("Periode terakhir tidak tersedia untuk kombinasi filter ini.")
        return

    latest_quarter = int(valid_period["quarter"].max())
    latest_label = f"TW{latest_quarter} {selected_year}"

    latest_filtered = valid_period[valid_period["quarter"] == latest_quarter]
    if selected_status != "PMA + PMDN":
        latest_filtered = latest_filtered[
            latest_filtered["status_penanaman_modal"] == selected_status
        ]
    if selected_sector != "Semua":
        latest_filtered = latest_filtered[
            latest_filtered["sektor_utama"] == selected_sector
        ]

    total_value = float(latest_filtered["investasi_triliun"].sum())
    pma_value = float(
        latest_filtered.loc[
            latest_filtered["status_penanaman_modal"] == "PMA", "investasi_triliun"
        ].sum()
    )
    pmdn_value = float(
        latest_filtered.loc[
            latest_filtered["status_penanaman_modal"] == "PMDN", "investasi_triliun"
        ].sum()
    )
    kpi = {
        "latest_quarter": latest_quarter,
        "total_investasi_triliun": total_value,
        "pma_triliun": pma_value,
        "pmdn_triliun": pmdn_value,
        "total_tki": float(latest_filtered["total_tki"].sum()),
        "total_records": int(latest_filtered["total_records"].sum()),
    }

    secondary_value = float(
        latest_filtered.loc[
            latest_filtered["sektor_utama"].str.upper().str.contains("SEKUNDER", na=False),
            "investasi_triliun",
        ].sum()
    )
    secondary_share = (secondary_value / total_value * 100.0) if total_value > 0 else None
    secondary = {
        "secondary_triliun": secondary_value,
        "total_triliun": total_value,
        "secondary_share_pct": secondary_share,
    }

    if not recon_df.empty:
        recon_filtered = recon_df[recon_df["year"] == selected_year]
        if selected_basis != "ADHB & ADHK":
            recon_filtered = recon_filtered[recon_filtered["price_basis"] == selected_basis]
        reconciliation = {
            "total_records": int(recon_filtered["total_records"].sum()),
            "within_tolerance": int(recon_filtered["within_tolerance"].sum()),
        }
    else:
        reconciliation = {"total_records": 0, "within_tolerance": 0}

    top5_card_df = _compute_top5(
        sub_df,
        selected_year,
        end_quarter,
        latest_quarter,
        selected_status if selected_status != "PMA + PMDN" else "Semua",
        selected_sector,
    )

    # --------------------------------------------------------
    # FOUR KPI CARDS - PPT wireframe order
    # --------------------------------------------------------
    c1, c2, c3, c4 = st.columns([1.0, 1.0, 1.12, 1.0])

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
        _render_top5_card(top5_card_df)

    with c4:
        recon_total = int(reconciliation.get("total_records") or 0)
        recon_valid = int(reconciliation.get("within_tolerance") or 0)
        recon_share = (recon_valid / recon_total * 100) if recon_total else None
        _card_metric(
            f"REKONSILIASI PDRB {selected_year} (Q1–Q2)",
            f"{_num(recon_valid, 0)} / {_num(recon_total, 0)}",
            f"Baris dalam toleransi 0,20 Mi Rp · {_num(recon_share, 1)}%"
            if recon_share is not None
            else "Data rekonsiliasi belum tersedia",
        )

    # --------------------------------------------------------
    # THREE CHARTS IN ONE ROW
    # --------------------------------------------------------
    ch1, ch2, ch3 = st.columns([1.05, 1.05, 1.05])

    with ch1:
        st.markdown("**PDRB Rata-rata per Kab/Kota–Triwulan (Mi Rp)**")
        if "bps_sector" in errors:
            st.warning(f"Grafik PDRB tidak dapat dimuat: {errors['bps_sector']}")
        else:
            bps_year = (
                selected_year
                if selected_year in bps_year_options
                else (max(bps_year_options) if bps_year_options else selected_year)
            )
            bps_filtered = bps_df[
                (bps_df["year"] == bps_year)
                & (bps_df["quarter_num"].between(start_quarter, end_quarter))
                & (bps_df["sector_group_display"].isin(["Primer", "Sekunder", "Tersier"]))
            ]
            if selected_basis != "ADHB & ADHK":
                bps_filtered = bps_filtered[bps_filtered["price_basis"] == selected_basis]

            if bps_filtered.empty:
                st.info("Data PDRB sektoral belum tersedia untuk periode/basis harga ini.")
            else:
                bps_chart_df = (
                    bps_filtered.groupby(["sector_group_display", "price_basis"], as_index=False)[
                        ["sum_value", "count_value"]
                    ]
                    .sum()
                )
                bps_chart_df = bps_chart_df[bps_chart_df["count_value"] > 0].copy()
                bps_chart_df["average_value"] = (
                    bps_chart_df["sum_value"] / bps_chart_df["count_value"]
                )
                order = ["Primer", "Sekunder", "Tersier"]
                bps_chart_df["sector_group_display"] = pd.Categorical(
                    bps_chart_df["sector_group_display"], categories=order, ordered=True
                )
                fig_bps = px.bar(
                    bps_chart_df.sort_values("sector_group_display"),
                    x="sector_group_display",
                    y="average_value",
                    color="price_basis",
                    barmode="group",
                    text="average_value",
                    color_discrete_map={"ADHB": COLORS["green"], "ADHK": COLORS["gold"]},
                    labels={
                        "sector_group_display": "Kelompok Sektor",
                        "average_value": "Rata-rata PDRB (Mi Rp)",
                        "price_basis": "Basis Harga",
                    },
                )
                fig_bps.update_traces(
                    texttemplate="%{y:,.1f}", textposition="outside", cliponaxis=False
                )
                _dark_chart(fig_bps, 285)
                fig_bps.update_layout(legend_title_text="", bargap=0.22)
                st.plotly_chart(fig_bps, use_container_width=True, key="atha_wire_bps_avg")
                st.caption(
                    "Sumber: silver_bps_sector_timeseries · AVG(value) per sector_group dan price_basis."
                )

    with ch2:
        st.markdown("**Investasi BKPM: PMA vs PMDN (Rp T)**")
        trend_filtered = valid_period.copy()
        if selected_status != "PMA + PMDN":
            trend_filtered = trend_filtered[
                trend_filtered["status_penanaman_modal"] == selected_status
            ]
        if selected_sector != "Semua":
            trend_filtered = trend_filtered[
                trend_filtered["sektor_utama"] == selected_sector
            ]

        if trend_filtered.empty:
            st.info("Data investasi tidak tersedia untuk filter ini.")
        else:
            trend_df = (
                trend_filtered.groupby(
                    ["year", "quarter", "status_penanaman_modal"], as_index=False
                )["investasi_triliun"]
                .sum()
                .sort_values(["year", "quarter", "status_penanaman_modal"])
            )
            trend_df["period_label"] = trend_df["quarter"].apply(lambda q: f"TW{int(q)}")
            fig_invest = px.bar(
                trend_df,
                x="period_label",
                y="investasi_triliun",
                color="status_penanaman_modal",
                barmode="group",
                text="investasi_triliun",
                color_discrete_map={"PMA": COLORS["cyan"], "PMDN": COLORS["purple"]},
                labels={
                    "period_label": "Periode",
                    "investasi_triliun": "Investasi (Rp T)",
                    "status_penanaman_modal": "Status",
                },
            )
            fig_invest.update_traces(
                texttemplate="%{y:,.1f}", textposition="outside", cliponaxis=False
            )
            _dark_chart(fig_invest, 285)
            fig_invest.update_layout(legend_title_text="", bargap=0.22)
            st.plotly_chart(fig_invest, use_container_width=True, key="atha_wire_bkpm_trend")
            st.caption("Sumber: silver_bkpm_investments · SUM(investasi_rp_juta) / 1.000.000.")

    with ch3:
        st.markdown("**Distribusi Sektor Utama (% Investasi)**")
        dist_base = valid_period.copy()
        if selected_status != "PMA + PMDN":
            dist_base = dist_base[dist_base["status_penanaman_modal"] == selected_status]

        if dist_base.empty:
            st.info("Distribusi sektor tidak tersedia untuk filter ini.")
        else:
            dist_base["sektor_display"] = dist_base["sektor_utama"].map(_normalize_sector_display)
            distribution_df = (
                dist_base.groupby(["year", "quarter", "sektor_display"], as_index=False)[
                    "investasi_triliun"
                ]
                .sum()
            )
            quarter_totals = distribution_df.groupby(["year", "quarter"])[
                "investasi_triliun"
            ].transform("sum")
            distribution_df["share_pct"] = (
                distribution_df["investasi_triliun"] / quarter_totals * 100.0
            ).where(quarter_totals > 0, 0.0)

            if selected_sector != "Semua":
                distribution_df = distribution_df[
                    distribution_df["sektor_display"] == _normalize_sector_display(selected_sector)
                ]

            if distribution_df.empty:
                st.info("Distribusi sektor tidak tersedia untuk filter ini.")
            else:
                distribution_df = distribution_df.sort_values(
                    ["year", "quarter", "sektor_display"]
                ).rename(columns={"sektor_display": "sektor_utama"})
                distribution_df["period_label"] = distribution_df["quarter"].apply(
                    lambda q: f"TW{int(q)}"
                )
                fig_sector = px.bar(
                    distribution_df,
                    x="period_label",
                    y="share_pct",
                    color="sektor_utama",
                    barmode="stack",
                    text="share_pct",
                    color_discrete_map={
                        "Primer": COLORS["cyan"],
                        "Sekunder": COLORS["green"],
                        "Tersier": COLORS["purple"],
                    },
                    labels={
                        "period_label": "Periode",
                        "share_pct": "Porsi Investasi (%)",
                        "sektor_utama": "Sektor Utama",
                    },
                )
                fig_sector.update_traces(texttemplate="%{y:.1f}", textposition="inside")
                _dark_chart(fig_sector, 285)
                fig_sector.update_layout(
                    barmode="stack",
                    yaxis_range=[0, 100],
                    yaxis_ticksuffix="%",
                    legend_title_text="",
                )
                st.plotly_chart(fig_sector, use_container_width=True, key="atha_wire_sector_mix")
                st.caption("Distribusi sektor per triwulan berdasarkan nilai investasi.")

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
        table_status = (
            st.segmented_control(
                "Status tabel",
                options=["PMA", "PMDN", "Semua"],
                default="Semua",
                key="atha_macro_table_status",
                label_visibility="collapsed",
            )
            or "Semua"
        )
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
    if "bkpm_subsector" in errors:
        table_df = pd.DataFrame()
        st.error(f"Gagal memuat Top 5 subsektor: {errors['bkpm_subsector']}")
    else:
        table_df = _compute_top5(
            sub_df,
            selected_year,
            end_quarter,
            latest_quarter,
            table_status,
            selected_sector,
            subsector_search,
        )

    if table_df.empty:
        st.info(
            "Belum ada subsektor yang memenuhi kriteria pertumbuhan QoQ. "
            "Diperlukan data pada dua triwulan berurutan dan nilai pembanding minimal Rp10 miliar."
        )
    else:
        table_df = table_df.copy()
        table_df.insert(0, "Rank", range(1, len(table_df) + 1))
        table_df["investasi_triliun"] = pd.to_numeric(
            table_df["investasi_triliun"], errors="coerce"
        )
        table_df["growth_qoq_pct"] = pd.to_numeric(
            table_df["growth_qoq_pct"], errors="coerce"
        )
        display_df = table_df[
            [
                "Rank",
                "status",
                "sektor_utama",
                "subsektor",
                "investasi_triliun",
                "growth_qoq_pct",
                "total_records",
                "zero_records",
            ]
        ].rename(
            columns={
                "status": "Status",
                "sektor_utama": "Sektor Utama",
                "subsektor": f"Subsektor · {latest_label}",
                "investasi_triliun": "Investasi (Rp T)",
                "growth_qoq_pct": "Pertumbuhan QoQ (%)",
                "total_records": "Total Record",
                "zero_records": "Record Investasi 0",
            }
        )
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
        q_filtered = summary_df[
            (summary_df["year"] == selected_year)
            & (summary_df["quarter"] == latest_quarter)
        ]
        if not q_filtered.empty:
            q1, q2, q3, q4 = st.columns(4)
            q1.metric("Total Record", _num(int(q_filtered["total_records"].sum()), 0))
            q2.metric("Investasi Nol", _num(int(q_filtered["zero_investment"].sum()), 0))
            q3.metric("TKI Negatif", _num(int(q_filtered["negative_tki"].sum()), 0))
            q4.metric("Investasi Negatif", _num(int(q_filtered["negative_investment"].sum()), 0))
            st.caption(
                "Anomali dipertahankan dan ditandai melalui quality flags; tidak dihapus dari Bronze."
            )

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


# ============================================================
# MAIN VIEW - SESUAI WIREFRAME PPT
# ============================================================

def render() -> None:
    st.subheader("Makro & Investasi (BPS/BKPM — Atha)")
    st.caption(
        "Ringkasan PDRB BPS dan realisasi investasi BKPM untuk mendukung analisis "
        "skala wilayah, pergeseran sektor, serta prioritas subsektor."
    )

    try:
        bundle = _load_macro_bundle()
    except Exception as exc:
        st.error(f"Gagal memuat data Silver Views: {exc}")
        return

    _render_interactive_body(bundle)