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
# BPS: silver_bps_observations, silver_bps_pdrb_reconciliation
# BKPM: silver_bkpm_investments
# Agregasi dasar dilakukan sekali di PostgreSQL secara paralel lalu
# di-cache; seluruh perubahan filter dieksekusi di memori (Pandas).
# PDRB memakai 17 kategori lapangan usaha dari silver_bps_observations.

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

BPS_INDUSTRY_PREAGG_SQL = """
    SELECT
        year,
        CASE
            WHEN UPPER(BTRIM(quarter)) IN ('Q1', 'Q2', 'Q3', 'Q4')
            THEN RIGHT(UPPER(BTRIM(quarter)), 1)::INTEGER
            ELSE NULL
        END AS quarter_num,
        turvar_id,
        BTRIM(turvar_label) AS industry_category,
        sector_group,
        price_basis,
        SUM(value)::double precision AS sum_value,
        COUNT(value)::bigint AS count_value,
        COUNT(DISTINCT vervar_id)::bigint AS total_regions
    FROM public.silver_bps_observations
    WHERE variable_id IN (2775, 2776)
      AND category_type = 'industry'
      AND LOWER(BTRIM(frequency)) = 'quarterly'
      AND value IS NOT NULL
      AND CASE
          WHEN UPPER(BTRIM(quarter)) IN ('Q1', 'Q2', 'Q3', 'Q4')
          THEN RIGHT(UPPER(BTRIM(quarter)), 1)::INTEGER
          ELSE NULL
      END IS NOT NULL
    GROUP BY
        year,
        quarter_num,
        turvar_id,
        BTRIM(turvar_label),
        sector_group,
        price_basis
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
    """Tarik empat dataset pra-agregasi secara paralel sekali per 15 menit."""
    engine = get_engine()
    queries = {
        "bkpm_summary": BKPM_SUMMARY_PREAGG_SQL,
        "bkpm_subsector": BKPM_SUBSECTOR_PREAGG_SQL,
        "bps_industry": BPS_INDUSTRY_PREAGG_SQL,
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

    bps_df = results["bps_industry"]
    if not bps_df.empty:
        bps_df["year"] = pd.to_numeric(bps_df["year"], errors="coerce")
        bps_df["quarter_num"] = pd.to_numeric(bps_df["quarter_num"], errors="coerce")
        bps_df["turvar_id"] = pd.to_numeric(bps_df["turvar_id"], errors="coerce")
        bps_df["industry_category"] = (
            bps_df["industry_category"].fillna("").astype(str).str.strip()
        )
        bps_df["price_basis"] = bps_df["price_basis"].fillna("").astype(str).str.strip()
        bps_df["sum_value"] = pd.to_numeric(
            bps_df["sum_value"], errors="coerce"
        ).fillna(0.0)
        bps_df["count_value"] = pd.to_numeric(
            bps_df["count_value"], errors="coerce"
        ).fillna(0).astype(int)
        bps_df["total_regions"] = pd.to_numeric(
            bps_df["total_regions"], errors="coerce"
        ).fillna(0).astype(int)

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
        "bps_industry": bps_df,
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


def _render_top5_chart(top5: pd.DataFrame) -> None:
    st.markdown("**Top 5 Subsektor · Pertumbuhan QoQ**")
    if top5.empty:
        st.info("Belum ada subsektor yang memenuhi kriteria pertumbuhan QoQ.")
        return

    chart_df = top5[["subsektor", "growth_qoq_pct"]].copy()
    chart_df["growth_qoq_pct"] = pd.to_numeric(
        chart_df["growth_qoq_pct"], errors="coerce"
    )
    chart_df = chart_df.dropna(subset=["growth_qoq_pct"]).sort_values(
        "growth_qoq_pct", ascending=True
    )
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
        labels={
            "subsektor": "Subsektor",
            "growth_qoq_pct": "Pertumbuhan QoQ (%)",
        },
    )
    fig.update_traces(
        texttemplate="%{x:.1f}%",
        textposition="outside",
        cliponaxis=False,
    )
    _dark_chart(fig, max(300, 58 * len(chart_df) + 80))
    fig.update_layout(
        showlegend=False,
        xaxis_title="Pertumbuhan QoQ (%)",
        yaxis_title="",
        margin=dict(l=12, r=48, t=24, b=36),
    )
    # Urutan ascending pada data membuat pertumbuhan tertinggi tampil paling atas.
    st.plotly_chart(
        fig,
        use_container_width=True,
        key="atha_wire_top5_growth_bar",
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
    bps_df: pd.DataFrame = bundle["bps_industry"]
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
    # GLOBAL FILTERS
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

    period_cfg = next(
        item for item in period_options if item["label"] == selected_period_label
    )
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
    # IN-MEMORY AGGREGATION FROM CACHED PRE-AGGREGATED DATA
    # --------------------------------------------------------
    valid_period = summary_df[
        (summary_df["period_status"] == "VALID")
        & (summary_df["year"] == selected_year)
        & (summary_df["quarter"].between(start_quarter, end_quarter))
    ].copy()

    if valid_period.empty:
        st.warning("Periode terakhir tidak tersedia untuk kombinasi filter ini.")
        return

    latest_quarter = int(valid_period["quarter"].max())
    latest_label = f"TW{latest_quarter} {selected_year}"

    latest_filtered = valid_period[valid_period["quarter"] == latest_quarter].copy()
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
            latest_filtered["status_penanaman_modal"] == "PMA",
            "investasi_triliun",
        ].sum()
    )
    pmdn_value = float(
        latest_filtered.loc[
            latest_filtered["status_penanaman_modal"] == "PMDN",
            "investasi_triliun",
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
            latest_filtered["sektor_utama"].str.upper().str.contains(
                "SEKUNDER", na=False
            ),
            "investasi_triliun",
        ].sum()
    )
    secondary_share = (
        secondary_value / total_value * 100.0 if total_value > 0 else None
    )
    secondary = {
        "secondary_triliun": secondary_value,
        "total_triliun": total_value,
        "secondary_share_pct": secondary_share,
    }

    if not recon_df.empty:
        recon_filtered = recon_df[recon_df["year"] == selected_year].copy()
        if selected_basis != "ADHB & ADHK":
            recon_filtered = recon_filtered[
                recon_filtered["price_basis"] == selected_basis
            ]
        reconciliation = {
            "total_records": int(recon_filtered["total_records"].sum()),
            "within_tolerance": int(recon_filtered["within_tolerance"].sum()),
        }
    else:
        reconciliation = {"total_records": 0, "within_tolerance": 0}

    top5_chart_df = _compute_top5(
        sub_df,
        selected_year,
        end_quarter,
        latest_quarter,
        selected_status if selected_status != "PMA + PMDN" else "Semua",
        selected_sector,
    )

    # --------------------------------------------------------
    # KPI CARDS
    # --------------------------------------------------------
    c1, c2, c3 = st.columns([1.0, 1.0, 1.0])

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
        recon_share = (
            recon_valid / recon_total * 100 if recon_total else None
        )
        _card_metric(
            f"REKONSILIASI PDRB {selected_year} (Q1–Q2)",
            f"{_num(recon_valid, 0)} / {_num(recon_total, 0)}",
            (
                f"Baris dalam toleransi 0,20 Mi Rp · {_num(recon_share, 1)}%"
                if recon_share is not None
                else "Data rekonsiliasi belum tersedia"
            ),
        )

    # --------------------------------------------------------
    # PDRB: FULL-WIDTH CHART SO 17 CATEGORIES REMAIN READABLE
    # --------------------------------------------------------
    st.markdown(
        "**PDRB Rata-rata per Kab/Kota–Triwulan · 17 Kategori Lapangan Usaha (Miliar Rp)**"
    )
    if "bps_industry" in errors:
        st.warning(f"Grafik PDRB tidak dapat dimuat: {errors['bps_industry']}")
    elif bps_df.empty:
        st.info("Data PDRB kategori lapangan usaha belum tersedia.")
    else:
        bps_year = (
            selected_year
            if selected_year in bps_year_options
            else (max(bps_year_options) if bps_year_options else selected_year)
        )
        bps_filtered = bps_df[
            (bps_df["year"] == bps_year)
            & bps_df["quarter_num"].between(start_quarter, end_quarter)
        ].copy()
        if selected_basis != "ADHB & ADHK":
            bps_filtered = bps_filtered[
                bps_filtered["price_basis"] == selected_basis
            ]

        if bps_filtered.empty:
            st.info(
                "Data PDRB kategori lapangan usaha belum tersedia untuk periode/basis harga ini."
            )
        else:
            bps_chart_df = (
                bps_filtered.groupby(
                    ["turvar_id", "industry_category", "price_basis"],
                    as_index=False,
                    dropna=False,
                )[["sum_value", "count_value"]]
                .sum()
            )
            bps_chart_df = bps_chart_df[
                (bps_chart_df["count_value"] > 0)
                & bps_chart_df["industry_category"].ne("")
            ].copy()
            bps_chart_df["average_value"] = (
                bps_chart_df["sum_value"] / bps_chart_df["count_value"]
            )

            ranking_basis = bps_chart_df
            if (ranking_basis["price_basis"] == "ADHB").any():
                ranking_basis = ranking_basis[
                    ranking_basis["price_basis"] == "ADHB"
                ]
            default_categories = (
                ranking_basis.groupby("industry_category")["average_value"]
                .mean()
                .nlargest(5)
                .index.astype(str)
                .tolist()
            )
            category_options = (
                bps_chart_df[["turvar_id", "industry_category"]]
                .drop_duplicates()
                .sort_values("turvar_id")["industry_category"]
                .astype(str)
                .tolist()
            )
            selected_categories = st.multiselect(
                "Pilih kategori lapangan usaha",
                options=category_options,
                default=default_categories,
                key="atha_bps_industry_categories",
                help=(
                    "Pilih kategori lapangan usaha BPS yang ingin dibandingkan. "
                    "Default menampilkan lima kategori dengan rata-rata PDRB ADHB tertinggi."
                ),
            )
            selected_bps = bps_chart_df[
                bps_chart_df["industry_category"].astype(str).isin(
                    selected_categories
                )
            ].copy()

            if selected_bps.empty:
                st.info(
                    "Pilih minimal satu kategori lapangan usaha untuk menampilkan PDRB."
                )
            else:
                category_order = [
                    category
                    for category in category_options
                    if category in selected_categories
                ]
                selected_bps["industry_category"] = pd.Categorical(
                    selected_bps["industry_category"],
                    categories=category_order,
                    ordered=True,
                )
                fig_bps = px.bar(
                    selected_bps.sort_values(
                        ["turvar_id", "price_basis"]
                    ),
                    x="average_value",
                    y="industry_category",
                    orientation="h",
                    color="price_basis",
                    barmode="group",
                    text="average_value",
                    color_discrete_map={
                        "ADHB": COLORS["green"],
                        "ADHK": COLORS["gold"],
                    },
                    labels={
                        "industry_category": "Kategori Lapangan Usaha",
                        "average_value": "Rata-rata PDRB (Miliar Rp)",
                        "price_basis": "Basis Harga",
                    },
                    category_orders={"industry_category": category_order},
                )
                fig_bps.update_traces(
                    texttemplate="%{x:,.0f}",
                    textposition="outside",
                    cliponaxis=False,
                )
                # Give each selected category enough vertical room.
                chart_height = max(420, 38 * len(selected_categories) + 150)
                _dark_chart(fig_bps, chart_height)
                fig_bps.update_layout(
                    legend_title_text="",
                    bargap=0.28,
                    margin=dict(l=18, r=72, t=42, b=48),
                )
                fig_bps.update_xaxes(
                    title_text="Rata-rata PDRB (Miliar Rp)",
                    tickangle=0,
                    automargin=True,
                    tickformat=",.0f",
                )
                fig_bps.update_yaxes(
                    title_text="",
                    autorange="reversed",
                    automargin=True,
                    tickfont=dict(size=10),
                )
                st.plotly_chart(
                    fig_bps,
                    use_container_width=True,
                    key="atha_wire_bps_avg_industry",
                )
                region_count = int(bps_filtered["total_regions"].max())
                st.caption(
                    "Sumber: silver_bps_observations · rata-rata value per "
                    "kategori lapangan usaha, wilayah, dan basis harga. "
                    f"Cakupan wilayah maksimum per triwulan: {region_count:,}. "
                    "Grafik menggunakan lebar penuh agar label tetap terbaca saat "
                    "seluruh 17 kategori dipilih."
                )

    # --------------------------------------------------------
    # BKPM SUBSECTOR DISTRIBUTION FILTER
    # --------------------------------------------------------
    st.divider()
    st.markdown("**Distribusi Subsektor (% Investasi)**")
    distribution_base = sub_df[
        (sub_df["year"] == selected_year)
        & (sub_df["quarter"].between(start_quarter, end_quarter))
    ].copy()
    if selected_status != "PMA + PMDN":
        distribution_base = distribution_base[
            distribution_base["status_penanaman_modal"] == selected_status
        ]
    if selected_sector != "Semua":
        distribution_base = distribution_base[
            distribution_base["sektor_utama"] == selected_sector
        ]

    denominator_base = valid_period.copy()
    if selected_status != "PMA + PMDN":
        denominator_base = denominator_base[
            denominator_base["status_penanaman_modal"] == selected_status
        ]
    if selected_sector != "Semua":
        denominator_base = denominator_base[
            denominator_base["sektor_utama"] == selected_sector
        ]
    period_totals = (
        denominator_base.groupby(["year", "quarter"], as_index=False)[
            "investasi_triliun"
        ]
        .sum()
        .rename(columns={"investasi_triliun": "total_investasi_triliun"})
    )

    if distribution_base.empty or period_totals.empty:
        distribution_df = pd.DataFrame()
        selected_subsectors: list[str] = []
        selected_distribution = pd.DataFrame()
        st.info("Distribusi subsektor tidak tersedia untuk filter ini.")
    else:
        distribution_df = (
            distribution_base.groupby(
                ["year", "quarter", "subsektor"],
                as_index=False,
            )["investasi_triliun"]
            .sum()
        )
        distribution_df = distribution_df.merge(
            period_totals,
            on=["year", "quarter"],
            how="left",
        )
        distribution_df["share_pct"] = (
            distribution_df["investasi_triliun"]
            / distribution_df["total_investasi_triliun"].replace(0, pd.NA)
            * 100.0
        )
        distribution_df["period_label"] = distribution_df["quarter"].apply(
            lambda quarter: f"TW{int(quarter)}"
        )

        subsector_options = sorted(
            distribution_df["subsektor"].dropna().astype(str).unique().tolist()
        )
        default_subsectors = (
            distribution_df.groupby("subsektor")["investasi_triliun"]
            .sum()
            .nlargest(5)
            .index.astype(str)
            .tolist()
        )
        selected_subsectors = st.multiselect(
            "Pilih subsektor yang ditampilkan",
            options=subsector_options,
            default=default_subsectors,
            key="atha_bkpm_distribution_subsectors",
            help=(
                "Pilih subsektor yang ingin dibandingkan. Jika lebih dari enam "
                "subsektor dipilih, grafik otomatis berubah menjadi grouped bar "
                "horizontal agar label dan periode tidak bertumpuk."
            ),
        )
        selected_distribution = distribution_df[
            distribution_df["subsektor"].astype(str).isin(
                selected_subsectors
            )
        ].copy()

    # --------------------------------------------------------
    # BKPM TREND + DISTRIBUTION CHARTS
    # --------------------------------------------------------
    trend_base = valid_period.copy()
    if selected_sector != "Semua":
        trend_base = trend_base[
            trend_base["sektor_utama"] == selected_sector
        ]

    trend_df = pd.DataFrame()
    if not trend_base.empty:
        trend_wide = (
            trend_base.groupby(
                ["year", "quarter", "status_penanaman_modal"],
                as_index=False,
            )["investasi_triliun"]
            .sum()
            .pivot(
                index=["year", "quarter"],
                columns="status_penanaman_modal",
                values="investasi_triliun",
            )
            .fillna(0.0)
            .reset_index()
        )
        for status_name in ("PMA", "PMDN"):
            if status_name not in trend_wide.columns:
                trend_wide[status_name] = 0.0
        trend_wide["Total"] = trend_wide["PMA"] + trend_wide["PMDN"]
        trend_wide["period_label"] = trend_wide["quarter"].apply(
            lambda quarter: f"TW{int(quarter)}"
        )
        trend_df = trend_wide.melt(
            id_vars=["year", "quarter", "period_label"],
            value_vars=["PMA", "PMDN", "Total"],
            var_name="series",
            value_name="investasi_triliun",
        )

    def _render_bkpm_trend_chart() -> None:
        st.markdown("**Tren Investasi BKPM: PMA, PMDN & Total (Rp T)**")
        if trend_df.empty:
            st.info("Data investasi tidak tersedia untuk filter ini.")
            return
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
            category_orders={
                "period_label": [
                    f"TW{quarter}"
                    for quarter in sorted(
                        trend_df["quarter"].dropna().astype(int).unique()
                    )
                ],
                "series": ["PMA", "PMDN", "Total"],
            },
        )
        fig_invest.update_traces(
            line=dict(width=3),
            marker=dict(size=8),
        )
        _dark_chart(fig_invest, 340)
        fig_invest.update_layout(legend_title_text="")
        st.plotly_chart(
            fig_invest,
            use_container_width=True,
            key="atha_wire_bkpm_trend",
        )
        st.caption(
            "Sumber: silver_bkpm_investments. Total = PMA + PMDN. "
            "Ketiga seri ditampilkan bersama agar tren dapat dibandingkan."
        )

    def _render_bkpm_distribution_chart() -> None:
        if selected_distribution.empty:
            st.info(
                "Pilih minimal satu subsektor untuk menampilkan distribusi investasi."
            )
            return

        selected_count = len(selected_subsectors)
        if selected_count <= 6:
            st.markdown("**Komposisi Subsektor per Triwulan**")
            fig_sector = px.bar(
                selected_distribution,
                x="period_label",
                y="share_pct",
                color="subsektor",
                barmode="stack",
                color_discrete_sequence=[
                    COLORS["cyan"],
                    COLORS["green"],
                    COLORS["purple"],
                    COLORS["gold"],
                    COLORS["indigo"],
                    COLORS["sage"],
                ],
                labels={
                    "period_label": "Periode",
                    "share_pct": "Porsi Investasi (%)",
                    "subsektor": "Subsektor",
                },
                category_orders={
                    "period_label": [
                        f"TW{quarter}"
                        for quarter in sorted(
                            selected_distribution["quarter"].dropna().astype(int).unique()
                        )
                    ]
                },
            )
            _dark_chart(fig_sector, 340)
            fig_sector.update_layout(
                barmode="stack",
                yaxis_ticksuffix="%",
                legend_title_text="",
                margin=dict(l=16, r=16, t=48, b=42),
            )
            fig_sector.update_yaxes(title_text="Porsi Investasi (%)")
            st.plotly_chart(
                fig_sector,
                use_container_width=True,
                key="atha_wire_subsector_mix",
            )
            st.caption(
                "Komposisi subsektor terpilih terhadap total investasi pada setiap "
                "triwulan. Pilihan hingga enam subsektor ditampilkan sebagai stacked bar."
            )
            return

        # For many selected subsectors, use grouped horizontal bars.
        # This avoids dozens of colors/legend entries competing in one stacked chart.
        st.markdown("**Perbandingan Porsi Investasi per Subsektor dan Triwulan**")
        subsector_order = (
            selected_distribution.groupby("subsektor")["investasi_triliun"]
            .sum()
            .sort_values(ascending=True)
            .index.astype(str)
            .tolist()
        )
        period_order = [
            f"TW{quarter}"
            for quarter in sorted(
                selected_distribution["quarter"].dropna().astype(int).unique()
            )
        ]
        fig_sector = px.bar(
            selected_distribution,
            x="share_pct",
            y="subsektor",
            orientation="h",
            color="period_label",
            barmode="group",
            color_discrete_map={
                "TW1": COLORS["cyan"],
                "TW2": COLORS["purple"],
                "TW3": COLORS["green"],
                "TW4": COLORS["gold"],
            },
            labels={
                "subsektor": "Subsektor",
                "share_pct": "Porsi Investasi (%)",
                "period_label": "Periode",
            },
            category_orders={
                "subsektor": subsector_order,
                "period_label": period_order,
            },
        )
        chart_height = min(2200, max(520, 30 * selected_count + 170))
        _dark_chart(fig_sector, chart_height)
        fig_sector.update_layout(
            barmode="group",
            bargap=0.26,
            bargroupgap=0.08,
            legend_title_text="",
            margin=dict(l=24, r=48, t=48, b=48),
        )
        fig_sector.update_xaxes(
            title_text="Porsi Investasi (%)",
            ticksuffix="%",
            tickangle=0,
            automargin=True,
        )
        fig_sector.update_yaxes(
            title_text="",
            automargin=True,
            tickfont=dict(size=10),
        )
        st.plotly_chart(
            fig_sector,
            use_container_width=True,
            key="atha_wire_subsector_mix",
        )
        st.caption(
            f"{selected_count} subsektor dipilih. Untuk menjaga keterbacaan, "
            "grafik otomatis menampilkan grouped horizontal bar dengan warna "
            "berbeda untuk setiap triwulan. Persentase dihitung terhadap total "
            "investasi pada triwulan dan filter yang dipilih."
        )

    if len(selected_subsectors) > 6:
        _render_bkpm_trend_chart()
        st.divider()
        _render_bkpm_distribution_chart()
    else:
        trend_col, distribution_col = st.columns([1.05, 1.05])
        with trend_col:
            _render_bkpm_trend_chart()
        with distribution_col:
            _render_bkpm_distribution_chart()

    # Top 5 is a chart per stakeholder feedback, not a KPI card.
    st.divider()
    _render_top5_chart(top5_chart_df)

    # --------------------------------------------------------
    # SEARCH + STATUS PILLS + AI ACTION
    # --------------------------------------------------------
    st.divider()
    search_col, status_col, ai_col = st.columns([2.2, 1.8, 1.2])
    with search_col:
        subsector_search = st.text_input(
            "Cari subsektor / provinsi",
            placeholder="Cari subsektor / provinsi...",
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
            "Generate AI Insight",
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
            "Top 5 diurutkan berdasarkan pertumbuhan QoQ pada triwulan terakhir yang "
            "dipilih. Record investasi nol tetap dihitung dan tidak dihapus. "
            "Filter pencarian mencakup nama subsektor dan provinsi."
        )

    # --------------------------------------------------------
    # DATA QUALITY NOTE
    # --------------------------------------------------------
    with st.expander("Data Quality & Anomaly Monitoring BKPM"):
        quality_filtered = summary_df[
            (summary_df["year"] == selected_year)
            & (summary_df["quarter"] == latest_quarter)
        ]
        if not quality_filtered.empty:
            q1, q2, q3, q4 = st.columns(4)
            q1.metric(
                "Total Record",
                _num(int(quality_filtered["total_records"].sum()), 0),
            )
            q2.metric(
                "Investasi Nol",
                _num(int(quality_filtered["zero_investment"].sum()), 0),
            )
            q3.metric(
                "TKI Negatif",
                _num(int(quality_filtered["negative_tki"].sum()), 0),
            )
            q4.metric(
                "Investasi Negatif",
                _num(int(quality_filtered["negative_investment"].sum()), 0),
            )
            st.caption(
                "Anomali dipertahankan dan ditandai melalui quality flags; "
                "tidak dihapus dari Bronze."
            )

    # --------------------------------------------------------
    # AI INSIGHTS - ON DEMAND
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
