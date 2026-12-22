import html

import pandas as pd
import plotly.express as px
import streamlit as st

from utils.ai import generate_ai_summary
from utils.db import fetch_cached_dataframe
from utils.ui import (
    apply_plotly_theme,
    format_id_number,
    format_pct,
    format_rp_triliun,
    is_light_mode,
    render_kpi_card,
    render_section_subtitle,
)

# ============================================================================
# QUERY DEFINITIONS (SILVER VIEW + FALLBACK CTE IDENTIK SAAT PRA-MIGRASI)
# ============================================================================
VIEW_CHECK_SQL = """
    SELECT 1
    FROM information_schema.views
    WHERE table_schema = 'public'
      AND table_name = :view_name
    LIMIT 1
"""

BI_SILVER_SQL = """
    SELECT
        periode_date,
        kelompok_bank_clean,
        segmen_kredit,
        sektor_kbli,
        nilai_kredit_miliar_rp
    FROM public.silver_bi_seki_kredit
"""

BI_FALLBACK_SQL = r"""
    SELECT
        MAKE_DATE(tahun, bulan, 1) AS periode_date,
        TRIM(REGEXP_REPLACE(TRIM(kelompok_bank), '^[0-9]+\.\s*', '')) AS kelompok_bank_clean,
        CASE
            WHEN kategori_pinjaman ILIKE '%Bukan Lapangan Usaha%'
                THEN 'Konsumsi Rumah Tangga'
            ELSE 'Lapangan Usaha (B2B)'
        END AS segmen_kredit,
        TRIM(sektor_kbli) AS sektor_kbli,
        nilai_kredit_miliar_rp
    FROM public.seki_kredit_sektor
    WHERE TRIM(kelompok_bank) NOT LIKE '6.%'
"""

IDX_SILVER_SQL = """
    SELECT
        kode_emiten,
        nama_perusahaan,
        tahun,
        kuartal,
        tanggal_laporan,
        sektor_nama,
        subsektor_nama,
        mata_uang,
        kurs_konversi_idr,
        cash_current_idr,
        cash_prior_idr,
        total_asset_current_idr,
        total_liabilitas_current_idr,
        total_ekuitas_current_idr,
        revenue_current_idr,
        revenue_prior_idr,
        profit_current_idr,
        profit_prior_idr,
        revenue_growth_pct,
        profit_growth_pct,
        net_profit_margin_pct,
        cash_growth_pct,
        der_ratio,
        financial_health_flag,
        link_sumber
    FROM public.silver_idx_financials_idr
"""

IDX_FALLBACK_SQL = r"""
    WITH base AS (
        SELECT
            kode_emiten,
            nama_perusahaan,
            tahun,
            kuartal,
            tanggal_laporan,
            CASE
                WHEN sektor LIKE '%. %' THEN TRIM(SUBSTRING(sektor FROM POSITION('. ' IN sektor) + 2))
                ELSE TRIM(sektor)
            END AS sektor_nama,
            CASE
                WHEN subsektor LIKE '%. %' THEN TRIM(SUBSTRING(subsektor FROM POSITION('. ' IN subsektor) + 2))
                ELSE TRIM(subsektor)
            END AS subsektor_nama,
            mata_uang,
            CASE
                WHEN UPPER(COALESCE(mata_uang, '')) LIKE '%USD%' THEN
                    CASE tanggal_laporan
                        WHEN DATE '2026-03-31' THEN 16993.0::numeric
                        WHEN DATE '2026-06-30' THEN 17708.0::numeric
                        ELSE 16993.0::numeric
                    END
                ELSE 1.0::numeric
            END AS kurs_konversi_idr,
            cash_current,
            cash_prior,
            total_asset_current,
            total_liabilitas_current,
            total_ekuitas_current,
            revenue_current,
            revenue_prior,
            profit_current,
            profit_prior,
            link_sumber
        FROM public.idx_financial_statements
    )
    SELECT
        kode_emiten,
        nama_perusahaan,
        tahun,
        kuartal,
        tanggal_laporan,
        sektor_nama,
        subsektor_nama,
        mata_uang,
        kurs_konversi_idr,
        (cash_current * kurs_konversi_idr) AS cash_current_idr,
        (cash_prior * kurs_konversi_idr) AS cash_prior_idr,
        (total_asset_current * kurs_konversi_idr) AS total_asset_current_idr,
        (total_liabilitas_current * kurs_konversi_idr) AS total_liabilitas_current_idr,
        (total_ekuitas_current * kurs_konversi_idr) AS total_ekuitas_current_idr,
        (revenue_current * kurs_konversi_idr) AS revenue_current_idr,
        (revenue_prior * kurs_konversi_idr) AS revenue_prior_idr,
        (profit_current * kurs_konversi_idr) AS profit_current_idr,
        (profit_prior * kurs_konversi_idr) AS profit_prior_idr,
        ROUND((((revenue_current - revenue_prior) / NULLIF(ABS(revenue_prior), 0)) * 100.0)::numeric, 2) AS revenue_growth_pct,
        ROUND((((profit_current - profit_prior) / NULLIF(ABS(profit_prior), 0)) * 100.0)::numeric, 2) AS profit_growth_pct,
        ROUND(((profit_current / NULLIF(revenue_current, 0)) * 100.0)::numeric, 2) AS net_profit_margin_pct,
        ROUND((((cash_current - cash_prior) / NULLIF(ABS(cash_prior), 0)) * 100.0)::numeric, 2) AS cash_growth_pct,
        CASE
            WHEN total_ekuitas_current > 0
                THEN ROUND((total_liabilitas_current / total_ekuitas_current)::numeric, 2)
            ELSE NULL
        END AS der_ratio,
        CASE
            WHEN total_ekuitas_current <= 0 THEN 'Defisiensi Modal (High Risk)'
            WHEN (total_liabilitas_current / NULLIF(total_ekuitas_current, 0)) > 2.0 THEN 'High Leverage (DER > 2)'
            ELSE 'Sehat'
        END AS financial_health_flag,
        link_sumber
    FROM base
"""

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

MIN_KREDIT_OPTIONS = {
    "> Rp 50 T": 50.0,
    "> Rp 10 T": 10.0,
    "> Rp 100 T": 100.0,
    "Semua (Tanpa Batas)": 0.0,
}

HEALTH_BADGE_MAP = {
    "Sehat": "🟢 Sehat",
    "High Leverage (DER > 2)": "🟡 Utang Tinggi",
    "Defisiensi Modal (High Risk)": "🔴 Modal Minus",
}

IDX_QUARTER_ORDER = {
    "Q1": 1,
    "Q2": 2,
    "Q3": 3,
    "Q4": 4,
    "FY": 5,
}
MIN_COMPLETE_IDX_EMITEN = 100


# ============================================================================
# DATA LOADER & UI HELPERS
# ============================================================================
def _silver_view_exists(view_name: str) -> bool:
    df_check = fetch_cached_dataframe(VIEW_CHECK_SQL, params={"view_name": view_name})
    return not df_check.empty


def _fmt_month_id(dt: pd.Timestamp | None) -> str:
    if pd.isna(dt):
        return "-"
    return f"{MONTH_ID.get(dt.month, dt.strftime('%b'))} {dt.year}"


def _build_kurs_label(df_idx: pd.DataFrame) -> tuple[str, str]:
    """Susun label ringkas & tooltip kurs konversi USD -> IDR berdasarkan tanggal pelaporan."""
    if df_idx.empty or "kurs_konversi_idr" not in df_idx.columns:
        return (
            "Kurs USD = Rp 16.993",
            "Konversi laporan USD ke IDR menggunakan kurs acuan periode pelaporan.",
        )

    usd_df = df_idx[df_idx["mata_uang"].fillna("").str.upper().str.contains("USD")].copy()
    if usd_df.empty:
        return (
            "Seluruh Laporan: IDR",
            "Semua perusahaan pada filter aktif melaporkan keuangan dalam Rupiah (IDR).",
        )

    rate_summary = (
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

    if len(rate_summary) == 1:
        rate_str = format_id_number(float(rate_summary.iloc[0]["kurs_konversi_idr"]), 0)
        label = f"Kurs USD = Rp {rate_str}"
        tooltip = (
            f"Seluruh angka sudah dalam Rupiah (IDR). Sebanyak {len(usd_df):,} perusahaan pelapor USD "
            f"dikonversi seragam dengan kurs acuan 1 USD = Rp {rate_str} pada tanggal pelaporan."
        )
    else:
        parts = [
            f"{_fmt_month_id(r['tgl_utama'])}: Rp {format_id_number(float(r['kurs_konversi_idr']), 0)}"
            for _, r in rate_summary.iterrows()
        ]
        detail_parts = [
            f"{_fmt_month_id(r['tgl_utama'])} = Rp {format_id_number(float(r['kurs_konversi_idr']), 0)} ({int(r['jumlah'])} emiten)"
            for _, r in rate_summary.iterrows()
        ]
        label = "Kurs USD · " + " | ".join(parts)
        tooltip = (
            f"Seluruh angka sudah dalam Rupiah (IDR). Sebanyak {len(usd_df):,} perusahaan pelapor USD "
            f"dikonversi seragam sesuai tanggal akhir periode laporan ({'; '.join(detail_parts)})."
        )
    return label, tooltip


def _load_bi_and_idx() -> tuple[pd.DataFrame, pd.DataFrame]:
    df_bi = fetch_cached_dataframe(BI_SILVER_SQL).copy()
    df_idx = fetch_cached_dataframe(IDX_SILVER_SQL).copy()

    if not df_bi.empty:
        df_bi["periode_date"] = pd.to_datetime(df_bi["periode_date"])
        df_bi["nilai_kredit_miliar_rp"] = pd.to_numeric(
            df_bi["nilai_kredit_miliar_rp"], errors="coerce"
        ).fillna(0.0)

    if not df_idx.empty:
        df_idx["tanggal_laporan"] = pd.to_datetime(df_idx["tanggal_laporan"], errors="coerce")
        df_idx["tahun"] = pd.to_numeric(df_idx["tahun"], errors="coerce").astype("Int64")
        df_idx["kuartal"] = df_idx["kuartal"].fillna("").astype(str).str.strip().str.upper()
        df_idx["q_rank"] = df_idx["kuartal"].map(IDX_QUARTER_ORDER).fillna(0).astype(int)
        df_idx["periode_idx_label"] = df_idx.apply(
            lambda r: f"{r['kuartal']} {int(r['tahun'])}"
            if pd.notna(r["tahun"]) and r["kuartal"]
            else "-",
            axis=1,
        )
        df_idx = (
            df_idx.sort_values(
                ["tahun", "q_rank", "tanggal_laporan"],
                ascending=[False, False, False],
            )
            .drop_duplicates(subset=["kode_emiten", "tahun", "kuartal"], keep="first")
            .reset_index(drop=True)
        )
        numeric_cols = [
            "kurs_konversi_idr",
            "cash_current_idr",
            "cash_prior_idr",
            "total_asset_current_idr",
            "total_liabilitas_current_idr",
            "total_ekuitas_current_idr",
            "revenue_current_idr",
            "revenue_prior_idr",
            "profit_current_idr",
            "profit_prior_idr",
            "revenue_growth_pct",
            "profit_growth_pct",
            "net_profit_margin_pct",
            "cash_growth_pct",
            "der_ratio",
        ]
        for col in numeric_cols:
            if col in df_idx.columns:
                df_idx[col] = pd.to_numeric(df_idx[col], errors="coerce")

        df_idx["revenue_triliun_idr"] = df_idx["revenue_current_idr"] / 1e12
        df_idx["profit_triliun_idr"] = df_idx["profit_current_idr"] / 1e12
        df_idx["cash_triliun_idr"] = df_idx["cash_current_idr"] / 1e12
        df_idx["asset_triliun_idr"] = df_idx["total_asset_current_idr"] / 1e12

    return df_bi, df_idx


def _get_idx_period_options(df_idx: pd.DataFrame) -> tuple[list[str], int]:
    """Kembalikan daftar periode IDX (terbaru dulu) dan indeks default yang datanya memadai."""
    if df_idx.empty or "periode_idx_label" not in df_idx.columns:
        return ["-"], 0

    valid = df_idx[df_idx["periode_idx_label"] != "-"]
    if valid.empty:
        return ["-"], 0

    period_stats = (
        valid.groupby(["tahun", "q_rank", "periode_idx_label"], as_index=False)
        .agg(emiten_cnt=("kode_emiten", "nunique"))
        .sort_values(["tahun", "q_rank"], ascending=[False, False])
        .reset_index(drop=True)
    )
    options = period_stats["periode_idx_label"].tolist()
    complete_matches = period_stats.index[
        period_stats["emiten_cnt"] >= MIN_COMPLETE_IDX_EMITEN
    ].tolist()
    default_idx = int(complete_matches[0]) if complete_matches else 0
    return options, default_idx


def _apply_chart_style(fig, title: str = "") -> None:
    font_color = "#342f2a" if is_light_mode() else "#ecf7ff"
    apply_plotly_theme(fig, title="")
    layout_kwargs = {
        "margin": dict(l=18, r=22, t=54 if title else 18, b=18),
    }
    if title:
        layout_kwargs["title"] = dict(
            text=title,
            x=0.03,
            y=0.95,
            xanchor="left",
            yanchor="top",
            xref="container",
            yref="container",
            font=dict(color=font_color, size=15),
        )
    fig.update_layout(**layout_kwargs)


@st.dialog("✨ AI Sales Brief — Kredit Perbankan & Perusahaan IDX", width="large")
def _popup_ai_sales_brief(cache_key: str, prompt: str) -> None:
    from_cache = cache_key in st.session_state

    if not from_cache:
        with st.spinner("Menyusun AI Sales Brief dari data kredit perbankan & keuangan perusahaan..."):
            try:
                raw_text = generate_ai_summary(prompt)
                st.session_state[cache_key] = (
                    raw_text.replace("<br>", "; ").replace("<br/>", "; ").replace("<br />", "; ")
                )
            except Exception as exc:
                st.error(f"Gagal menghasilkan AI Sales Brief: {exc}")
                return

    brief_text = st.session_state[cache_key]
    st.markdown(brief_text)

    st.divider()
    c_info, c_dl = st.columns([2.2, 1.0], vertical_alignment="center")
    with c_info:
        if from_cache:
            st.caption("✅ Menampilkan hasil tersimpan pada sesi ini (hemat kuota token AI).")
        else:
            st.caption("✨ Ringkasan baru dihasilkan dari data filter yang sedang aktif.")
    with c_dl:
        st.download_button(
            "📥 Unduh Brief (.md)",
            data=brief_text,
            file_name="ai_sales_brief_kredit_bi_idx.md",
            mime="text/markdown",
            width="stretch",
            key=f"dl_{cache_key}",
        )


# ============================================================================
# MAIN RENDER FUNCTION
# ============================================================================
def render() -> None:
    st.subheader("Kredit Perbankan (BI) & Kesehatan Keuangan Perusahaan (IDX)")
    render_section_subtitle(
        "Penyaluran kredit usaha (BI SEKI) serta kinerja pendapatan (revenue), laba (profit), "
        "dan kesehatan utang emiten IDX (seluruh angka disetarakan ke Rupiah).",
        ["BI SEKI", "IDX · Setara IDR"],
    )

    try:
        df_bi, df_idx = _load_bi_and_idx()
    except Exception as exc:
        st.error(f"Gagal memuat data kredit BI / perusahaan IDX dari database: {exc}")
        return

    if df_bi.empty and df_idx.empty:
        st.warning("Data kredit BI dan laporan keuangan perusahaan IDX belum tersedia di database.")
        return

    # ------------------------------------------------------------------------
    # 1. BARIS FILTER DROPDOWN DALAM FILTER BAR TERBINGKAI
    # ------------------------------------------------------------------------
    idx_period_options, default_idx_period = _get_idx_period_options(df_idx)

    with st.container(border=True):
        f_col1, f_col2, f_col3, f_col4, f_col5 = st.columns(
            [1.15, 1.05, 0.9, 1.0, 0.95], gap="small"
        )

        with f_col1:
            selected_segmen = st.selectbox(
                "Segmen Kredit (BI)",
                ["Lapangan Usaha (B2B)", "Konsumsi Rumah Tangga", "Semua Segmen"],
                index=0,
                help="Lapangan Usaha (B2B) = pinjaman untuk modal kerja & ekspansi bisnis. Konsumsi = pinjaman perorangan seperti KPR/kartu kredit.",
                key="bi_idx_segmen",
            )

        bank_list = sorted(df_bi["kelompok_bank_clean"].dropna().unique().tolist()) if not df_bi.empty else []
        with f_col2:
            selected_bank = st.selectbox(
                "Kelompok Bank (BI)",
                ["Semua Bank (1–5)"] + bank_list,
                index=0,
                help="Filter berdasarkan kelompok bank penyalur kredit pada statistik Bank Indonesia (SEKI).",
                key="bi_idx_bank",
            )

        with f_col3:
            selected_idx_periode = st.selectbox(
                "Periode Laporan (IDX)",
                idx_period_options,
                index=default_idx_period,
                help=(
                    "Mengunci seluruh metrik keuangan IDX ke satu periode kuartal yang seragam "
                    "agar perbandingan Revenue, Profit, dan kesehatan emiten tetap sebanding (apple-to-apple)."
                ),
                key="bi_idx_periode",
            )

        df_idx_period = (
            df_idx[df_idx["periode_idx_label"] == selected_idx_periode].copy()
            if not df_idx.empty and selected_idx_periode != "-"
            else df_idx.copy()
        )

        sektor_list = (
            sorted(df_idx_period["sektor_nama"].dropna().unique().tolist())
            if not df_idx_period.empty
            else []
        )
        with f_col4:
            selected_sektor = st.selectbox(
                "Sektor Usaha (IDX)",
                ["Semua"] + sektor_list,
                index=0,
                help="Filter daftar perusahaan terbuka di Bursa Efek Indonesia (IDX) berdasarkan sektor usahanya.",
                key="bi_idx_sektor",
            )

        with f_col5:
            selected_min_label = st.selectbox(
                "Min. Nilai Kredit Sektor",
                list(MIN_KREDIT_OPTIONS.keys()),
                index=0,
                help="Sektor dengan nilai kredit masih kecil disembunyikan agar persentase pertumbuhan tidak menipu (menghindari small-base effect pada klasifikasi KBLI).",
                key="bi_idx_min_kredit",
            )
            min_kredit_t = MIN_KREDIT_OPTIONS[selected_min_label]

    df_bi_filt = df_bi.copy()
    if selected_segmen != "Semua Segmen":
        df_bi_filt = df_bi_filt[df_bi_filt["segmen_kredit"] == selected_segmen]
    if selected_bank != "Semua Bank (1–5)":
        df_bi_filt = df_bi_filt[df_bi_filt["kelompok_bank_clean"] == selected_bank]

    df_idx_filt = df_idx_period.copy()
    if selected_sektor != "Semua":
        df_idx_filt = df_idx_filt[df_idx_filt["sektor_nama"] == selected_sektor]

    # ------------------------------------------------------------------------
    # 2. HITUNG AGREGASI SEKTOR USAHA & 4 KARTU KPI BERWARNA
    # ------------------------------------------------------------------------
    latest_dt = df_bi_filt["periode_date"].max() if not df_bi_filt.empty else pd.NaT
    py_dt = latest_dt - pd.DateOffset(years=1) if pd.notna(latest_dt) else pd.NaT
    periode_label = _fmt_month_id(latest_dt)

    cur_kredit_t = None
    yoy_kredit_pct = None
    kbli_valid = pd.DataFrame()

    if pd.notna(latest_dt):
        cur_miliar = df_bi_filt.loc[df_bi_filt["periode_date"] == latest_dt, "nilai_kredit_miliar_rp"].sum()
        py_miliar = df_bi_filt.loc[df_bi_filt["periode_date"] == py_dt, "nilai_kredit_miliar_rp"].sum()
        cur_kredit_t = cur_miliar / 1000.0
        if py_miliar > 0:
            yoy_kredit_pct = ((cur_miliar - py_miliar) / py_miliar) * 100.0

        cur_kbli = (
            df_bi_filt[df_bi_filt["periode_date"] == latest_dt]
            .groupby("sektor_kbli", as_index=False)["nilai_kredit_miliar_rp"]
            .sum()
            .rename(columns={"nilai_kredit_miliar_rp": "cur_miliar"})
        )
        py_kbli = (
            df_bi_filt[df_bi_filt["periode_date"] == py_dt]
            .groupby("sektor_kbli", as_index=False)["nilai_kredit_miliar_rp"]
            .sum()
            .rename(columns={"nilai_kredit_miliar_rp": "py_miliar"})
        )
        kbli_yoy = cur_kbli.merge(py_kbli, on="sektor_kbli", how="left")
        kbli_yoy["kredit_triliun_rp"] = kbli_yoy["cur_miliar"] / 1000.0
        kbli_yoy["yoy_growth_pct"] = (
            (kbli_yoy["cur_miliar"] - kbli_yoy["py_miliar"])
            / kbli_yoy["py_miliar"].replace(0, pd.NA)
            * 100.0
        )
        kbli_valid = (
            kbli_yoy[
                kbli_yoy["yoy_growth_pct"].notna()
                & (kbli_yoy["kredit_triliun_rp"] >= min_kredit_t)
            ]
            .sort_values("yoy_growth_pct", ascending=False)
            .reset_index(drop=True)
        )

    hot_sector_name = "-"
    hot_sector_full = "-"
    hot_sector_delta = "Data tidak tersedia"
    if not kbli_valid.empty:
        hot_pool = kbli_valid[kbli_valid["kredit_triliun_rp"] >= max(50.0, min_kredit_t)]
        hot_row = hot_pool.iloc[0] if not hot_pool.empty else kbli_valid.iloc[0]
        hot_sector_full = str(hot_row["sektor_kbli"])
        hot_sector_name = (
            hot_sector_full[:18].rstrip() + "…" if len(hot_sector_full) > 20 else hot_sector_full
        )
        hot_sector_delta = (
            f"{format_rp_triliun(hot_row['kredit_triliun_rp'])} "
            f"({format_pct(hot_row['yoy_growth_pct'])} YoY)"
        )

    total_emiten = int(len(df_idx_filt))
    emiten_with_rev = int(df_idx_filt["revenue_current_idr"].notna().sum()) if total_emiten else 0
    emiten_rev_up = int((df_idx_filt["revenue_growth_pct"] > 0).sum()) if total_emiten else 0
    emiten_profit_pos = int((df_idx_filt["profit_current_idr"] > 0).sum()) if total_emiten else 0
    emiten_sehat = int((df_idx_filt["financial_health_flag"] == "Sehat").sum()) if total_emiten else 0
    emiten_high_lev = int(
        (df_idx_filt["financial_health_flag"] == "High Leverage (DER > 2)").sum()
    ) if total_emiten else 0
    emiten_defisiensi = int(
        (df_idx_filt["financial_health_flag"] == "Defisiensi Modal (High Risk)").sum()
    ) if total_emiten else 0
    sehat_pct = (emiten_sehat / total_emiten * 100.0) if total_emiten else 0.0

    k1, k2, k3, k4 = st.columns(4, gap="medium")
    with k1:
        render_kpi_card(
            f"Total Kredit ({periode_label})",
            format_rp_triliun(cur_kredit_t),
            f"{format_pct(yoy_kredit_pct)} YoY" if yoy_kredit_pct is not None else "YoY N/A",
            accent="cyan" if (yoy_kredit_pct is None or yoy_kredit_pct >= 0) else "amber",
            tooltip="Total pinjaman perbankan nasional (BI SEKI). Angka YoY menunjukkan pertumbuhan dibanding bulan yang sama tahun sebelumnya.",
        )
    with k2:
        render_kpi_card(
            "Sektor Tumbuh Tercepat",
            hot_sector_name,
            hot_sector_delta,
            accent="green" if hot_sector_name != "-" else "slate",
            tooltip=f"Sektor usaha skala besar (KBLI Bank Indonesia) dengan lonjakan penyaluran kredit tahunan tertinggi: {hot_sector_full}.",
        )
    idx_period_suffix = f" ({selected_idx_periode})" if selected_idx_periode != "-" else ""
    with k3:
        kpi3_badge = f"{format_id_number(sehat_pct, 0)}% Sehat (DER ≤ 2,0x)" if total_emiten > 0 else "Data belum tersedia"
        render_kpi_card(
            f"Perusahaan Sehat{idx_period_suffix}",
            f"{emiten_sehat:,} / {total_emiten:,}",
            kpi3_badge,
            accent="green" if total_emiten > 0 else "slate",
            tooltip=(
                f"Periode {selected_idx_periode} ({total_emiten:,} emiten korporasi IDX). "
                "Label 'Sehat' dihitung otomatis dari Laporan Keuangan (Neraca) IDX, bukan label bawaan bursa. "
                "Kriteria: Ekuitas (modal bersih) > 0 dan Debt-to-Equity Ratio "
                "(DER = Total Liabilitas / Total Ekuitas) ≤ 2,0x ekuitas "
                "(total utang tidak melebihi 2 kali modal bersih)."
            ),
        )
    with k4:
        render_kpi_card(
            f"Modal Minus{idx_period_suffix}",
            f"{emiten_defisiensi:,} Perusahaan",
            "Utang > Aset (Risiko Tinggi)" if emiten_defisiensi > 0 else "Tidak Ada Modal Minus",
            accent="red" if emiten_defisiensi > 0 else "green",
            tooltip=(
                f"Periode {selected_idx_periode}: perusahaan dengan total utang melebihi seluruh asetnya "
                "(Defisiensi Modal / Ekuitas ≤ 0). Perlu kehati-hatian tinggi saat menawarkan kontrak."
            ),
        )

    st.divider()

    # ------------------------------------------------------------------------
    # 3. GRAFIK BI SEKI BERDAMPINGAN (DENGAN FILTER SEKTOR UNTUK TREN KREDIT)
    # ------------------------------------------------------------------------
    bi_left, bi_right = st.columns([1.2, 1.0])
    top5_kbli_for_ai = kbli_valid.head(5).copy() if not kbli_valid.empty else pd.DataFrame()
    light = is_light_mode()

    with bi_left:
        if df_bi_filt.empty:
            st.info("Tidak ada data tren kredit untuk kombinasi filter BI ini.")
        else:
            bi_sektor_list = sorted(df_bi_filt["sektor_kbli"].dropna().unique().tolist())
            selected_bi_sektor = st.selectbox(
                "Filter Sektor untuk Grafik Tren Kredit (BI)",
                ["Semua Sektor"] + bi_sektor_list,
                index=0,
                help="Pilih 'Semua Sektor' untuk melihat total nasional, atau pilih satu sektor KBLI tertentu untuk melihat tren penyaluran kredit 20 bulan terakhir pada sektor tersebut.",
                key="bi_idx_trend_sektor",
            )

            df_trend_src = (
                df_bi_filt[df_bi_filt["sektor_kbli"] == selected_bi_sektor]
                if selected_bi_sektor != "Semua Sektor"
                else df_bi_filt
            )

            trend_df = (
                df_trend_src.groupby("periode_date", as_index=False)["nilai_kredit_miliar_rp"]
                .sum()
                .sort_values("periode_date")
                .tail(20)
            )
            trend_df["kredit_triliun_rp"] = trend_df["nilai_kredit_miliar_rp"] / 1000.0

            line_col = "#0284c7" if light else "#37f3ff"
            fill_col = "rgba(2, 132, 199, 0.14)" if light else "rgba(55, 243, 255, 0.14)"

            sektor_short = (
                selected_bi_sektor[:32].rstrip() + "…"
                if len(selected_bi_sektor) > 34
                else selected_bi_sektor
            )
            trend_title = (
                f"Tren Kredit (20 Bulan) — {selected_segmen}"
                if selected_bi_sektor == "Semua Sektor"
                else f"Tren Kredit (20 Bulan) — {sektor_short}"
            )

            fig_trend = px.area(
                trend_df,
                x="periode_date",
                y="kredit_triliun_rp",
                markers=True,
                labels={
                    "periode_date": "Periode",
                    "kredit_triliun_rp": "Rp Triliun",
                },
            )
            fig_trend.update_traces(
                line=dict(color=line_col, width=2.8),
                fillcolor=fill_col,
                marker=dict(size=6, color=line_col),
                hovertemplate="<b>%{x|%b %Y}</b><br>Nilai Kredit: Rp %{y:,.2f} T<extra></extra>",
            )
            _apply_chart_style(fig_trend, title=trend_title)
            fig_trend.update_layout(hovermode="x unified", height=390)
            st.plotly_chart(fig_trend, width="stretch", key="bi_idx_trend_chart")

    with bi_right:
        if kbli_valid.empty:
            st.warning(
                f"Tidak ada sektor usaha yang memenuhi batas {selected_min_label}. Coba turunkan batas minimumnya."
            )
        else:
            top5_plot = top5_kbli_for_ai.sort_values("yoy_growth_pct", ascending=True).copy()
            top5_plot["label_pendek"] = top5_plot.apply(
                lambda r: (
                    f"{str(r['sektor_kbli'])[:30]}*"
                    if r["kredit_triliun_rp"] < 10.0
                    else str(r["sektor_kbli"])[:32]
                ),
                axis=1,
            )
            top5_plot["bar_text"] = top5_plot.apply(
                lambda r: f"{r['yoy_growth_pct']:+.1f}% (Rp {r['kredit_triliun_rp']:,.1f} T)",
                axis=1,
            )

            fig_kbli = px.bar(
                top5_plot,
                x="yoy_growth_pct",
                y="label_pendek",
                orientation="h",
                text="bar_text",
                custom_data=["sektor_kbli", "kredit_triliun_rp"],
                color="yoy_growth_pct",
                color_continuous_scale=["#0ea5e9", "#10b981"],
            )
            fig_kbli.update_traces(
                textposition="outside",
                cliponaxis=False,
                hovertemplate=(
                    "<b>%{customdata[0]}</b><br>"
                    "Pertumbuhan Tahunan (YoY): %{x:+.2f}%<br>"
                    "Nilai Kredit: Rp %{customdata[1]:,.2f} T<extra></extra>"
                ),
            )
            _apply_chart_style(
                fig_kbli,
                title=f"Top 5 Sektor Tumbuh Tercepat (% YoY, {periode_label})",
            )
            max_yoy = float(top5_plot["yoy_growth_pct"].max())
            x_upper = max_yoy * 1.48 if max_yoy > 0 else 10.0
            fig_kbli.update_layout(
                xaxis=dict(title="Pertumbuhan Tahunan / YoY (%)", range=[0, x_upper]),
                yaxis_title="",
                coloraxis_showscale=False,
                height=462,
                margin=dict(l=14, r=20, t=54, b=18),
            )
            st.plotly_chart(fig_kbli, width="stretch", key="bi_idx_top5_kbli")
            if (top5_plot["kredit_triliun_rp"] < 10.0).any():
                st.caption(
                    "* Sektor dengan nilai kredit masih kecil (< Rp 10 T), sehingga persentase pertumbuhan bisa tampak jauh lebih tinggi."
                )

    st.divider()

    # ------------------------------------------------------------------------
    # 4. BARIS KONTROL TABEL IDX: SEARCH + AI BRIEF | STATUS CHIPS + KOTAK KURS
    # ------------------------------------------------------------------------
    lbl_all = f"Semua ({total_emiten})"
    lbl_sehat = f"Sehat ({emiten_sehat})"
    lbl_high = f"Utang Tinggi ({emiten_high_lev})"
    lbl_def = f"Modal Minus ({emiten_defisiensi})"

    kurs_label, kurs_tooltip = _build_kurs_label(df_idx_filt)

    r1_search, r1_ai = st.columns([2.2, 0.9], vertical_alignment="center")
    with r1_search:
        search_emiten = st.text_input(
            "Cari Kode / Nama Perusahaan",
            placeholder="🔍 Cari kode, nama perusahaan, atau subsektor (INDF, ADRO, TLKM...)",
            label_visibility="collapsed",
            key="bi_idx_search_emiten",
        )
    with r1_ai:
        ai_clicked = st.button(
            "✨ Generate AI Sales Brief",
            type="primary",
            width="stretch",
            help="Merangkum data kredit BI & kinerja Revenue/Profit perusahaan IDX sesuai filter yang sedang aktif.",
            key="bi_idx_btn_ai",
        )

    r2_status, r2_kurs = st.columns([2.0, 1.0], vertical_alignment="center")
    with r2_status:
        selected_chip = st.segmented_control(
            "Status Keuangan",
            options=[lbl_all, lbl_sehat, lbl_high, lbl_def],
            default=lbl_all,
            label_visibility="collapsed",
            width="stretch",
            key="bi_idx_health_filter",
        )
        if not selected_chip:
            selected_chip = lbl_all
    with r2_kurs:
        st.markdown(
            f'<div title="{html.escape(kurs_tooltip)}" '
            'style="background:var(--sg-surface);border:1px solid var(--sg-border);'
            'border-radius:8px;padding:8px 12px;text-align:center;'
            'color:var(--sg-text);font-size:0.84rem;font-weight:700;'
            'white-space:nowrap;overflow:hidden;text-overflow:ellipsis;">'
            f'💱 {html.escape(kurs_label)}</div>',
            unsafe_allow_html=True,
        )

    if ai_clicked:
        top_kbli_lines = (
            "\n".join(
                f"- {row['sektor_kbli']}: Rp {row['kredit_triliun_rp']:,.2f} T (YoY {row['yoy_growth_pct']:+.2f}%)"
                for _, row in top5_kbli_for_ai.iterrows()
            )
            if not top5_kbli_for_ai.empty
            else "- Tidak ada sektor memenuhi batas minimum filter."
        )

        df_sehat_pool = df_idx_filt[df_idx_filt["financial_health_flag"] == "Sehat"].copy()
        if df_sehat_pool["revenue_triliun_idr"].notna().any():
            top_prospects = (
                df_sehat_pool[df_sehat_pool["revenue_triliun_idr"].notna()]
                .sort_values(["revenue_triliun_idr", "profit_triliun_idr"], ascending=[False, False])
                .head(8)
            )
            prospect_rows = []
            for _, r in top_prospects.iterrows():
                rev_g = (
                    f"{r['revenue_growth_pct']:+.1f}% YoY"
                    if pd.notna(r["revenue_growth_pct"])
                    else "YoY N/A"
                )
                prof_s = (
                    f"Rp {r['profit_triliun_idr']:,.2f} T"
                    if pd.notna(r["profit_triliun_idr"])
                    else "N/A"
                )
                der_s = f"{r['der_ratio']:.2f}x" if pd.notna(r["der_ratio"]) else "N/A"
                prospect_rows.append(
                    f"- {r['kode_emiten']} ({r['nama_perusahaan']}, {r['sektor_nama']}): "
                    f"Revenue Rp {r['revenue_triliun_idr']:,.2f} T ({rev_g}), "
                    f"Profit {prof_s}, DER {der_s}"
                )
            prospect_lines = "\n".join(prospect_rows)
        else:
            prospect_lines = "- Data Revenue & Profit emiten sehat masih dalam proses sinkronisasi."

        df_risky = (
            df_idx_filt[
                df_idx_filt["financial_health_flag"].isin(
                    ["High Leverage (DER > 2)", "Defisiensi Modal (High Risk)"]
                )
            ]
            .sort_values(
                by=["revenue_triliun_idr", "asset_triliun_idr"],
                ascending=[False, False],
                na_position="last",
            )
            .head(5)
        )
        if not df_risky.empty:
            risky_rows = []
            for _, r in df_risky.iterrows():
                status_txt = (
                    "Modal Minus (Utang > Aset)"
                    if "Defisiensi" in str(r["financial_health_flag"])
                    else "Utang Tinggi"
                )
                der_txt = (
                    f"{r['der_ratio']:.2f}x"
                    if pd.notna(r["der_ratio"])
                    else "Ekuitas Negatif"
                )
                rev_txt = (
                    f"Revenue Rp {r['revenue_triliun_idr']:,.2f} T"
                    if pd.notna(r["revenue_triliun_idr"])
                    else f"Aset Rp {r['asset_triliun_idr']:,.2f} T"
                )
                prof_txt = (
                    f", Profit Rp {r['profit_triliun_idr']:,.2f} T"
                    if pd.notna(r["profit_triliun_idr"])
                    else ""
                )
                risky_rows.append(
                    f"- {r['kode_emiten']} ({r['nama_perusahaan']}, {r['sektor_nama']}): "
                    f"Status {status_txt}, {rev_txt}{prof_txt}, DER {der_txt}"
                )
            risky_lines = "\n".join(risky_rows)
        else:
            risky_lines = (
                "- Tidak ada perusahaan berstatus Utang Tinggi / Modal Minus pada filter aktif."
            )

        ai_cache_key = (
            f"bi_idx_ai_brief_v5|{selected_segmen}|{selected_bank}|{selected_idx_periode}|{selected_sektor}|{selected_min_label}"
        )
        prompt = f"""Kamu adalah Senior Market Intelligence & B2B Sales Strategist di PLN Icon Plus.
Susun ringkasan penjualan (AI Sales Brief) yang ringkas, padat, dan langsung dipahami tim Sales & manajemen non-finansial. Gunakan HANYA angka & nama perusahaan dari data di bawah.

ATURAN WAJIB:
1. Langsung masuk ke isi tanpa kalimat pembuka basa-basi. Target panjang total 180–240 kata agar nyaman dibaca cepat tanpa banyak scroll.
2. Gunakan Bahasa Indonesia bisnis yang ramah orang awam (tulis arahan praktis seperti "uang muka lebih besar", "tempo pembayaran lebih singkat", atau "jaminan bank" daripada singkatan ToP/CBD).
3. JANGAN gunakan tag HTML apa pun (seperti <br>) di dalam tabel Markdown. Pisahkan item dalam satu sel dengan tanda titik koma (;) secara ringkas.
4. Bedakan dengan jelas antara Revenue (total pendapatan usaha) dan Profit (laba bersih setelah biaya & pajak).

KONTEKS FILTER:
- Segmen Kredit BI: {selected_segmen} | Kelompok Bank: {selected_bank} | Periode Terakhir: {periode_label}
- Periode Laporan IDX: {selected_idx_periode} | Sektor Usaha IDX: {selected_sektor} | Filter Min. Kredit Sektor: {selected_min_label}

RINGKASAN KPI:
- Total Kredit BI: {format_rp_triliun(cur_kredit_t)} (YoY: {format_pct(yoy_kredit_pct)})
- Sektor Tumbuh Tercepat: {hot_sector_name} ({hot_sector_delta})
- Perusahaan Terpantau: {total_emiten} (Sehat: {emiten_sehat}, Utang Tinggi: {emiten_high_lev}, Modal Minus: {emiten_defisiensi})
- Emiten dengan data Laba Rugi: {emiten_with_rev} ({emiten_rev_up} Revenue tumbuh, {emiten_profit_pos} cetak Profit positif)

TOP 5 SEKTOR USAHA PERTUMBUHAN KREDIT YoY TERTINGGI ({selected_min_label}):
{top_kbli_lines}

TOP PROSPEK PERUSAHAAN (KONDISI SEHAT BERDASARKAN REVENUE & PROFIT TERBESAR):
{prospect_lines}

CONTOH TOP 5 PERUSAHAAN BERISIKO (UTANG TINGGI / MODAL MINUS) TERBESAR PADA FILTER AKTIF:
{risky_lines}

Susun output dalam PERSIS 3 bagian berikut:
1. **Ringkasan Eksekutif:** Maksimal 2 kalimat merangkum arah ekspansi kredit perbankan dan fokus utama tim sales.
2. **Prioritas Prospek B2B (Tabel Markdown):** Kolom `Kluster & Perusahaan | Revenue, Profit & DER | Solusi PLN Icon Plus` (3 baris terkuat). Kelompokkan perusahaan sesuai sektor aslinya, maksimal 3 perusahaan per kluster secara ringkas.
3. **Catatan Mitigasi Risiko:** 2 bullet ringkas (masing-masing 1–2 kalimat) yang menyebut 3–4 contoh konkret perusahaan berisiko terbesar beserta angkanya, serta langkah pengamanan pembayaran yang praktis.
"""
        _popup_ai_sales_brief(ai_cache_key, prompt)

    # ------------------------------------------------------------------------
    # 5. TABEL LEAD SCORING PERUSAHAAN IDX (BERBASIS REVENUE & PROFIT)
    # ------------------------------------------------------------------------
    df_table = df_idx_filt.copy()
    if search_emiten.strip():
        keyword = search_emiten.strip()
        mask = (
            df_table["kode_emiten"].fillna("").str.contains(keyword, case=False, regex=False)
            | df_table["nama_perusahaan"].fillna("").str.contains(keyword, case=False, regex=False)
            | df_table["subsektor_nama"].fillna("").str.contains(keyword, case=False, regex=False)
        )
        df_table = df_table[mask]

    if selected_chip == lbl_sehat:
        df_table = df_table[df_table["financial_health_flag"] == "Sehat"]
    elif selected_chip == lbl_high:
        df_table = df_table[df_table["financial_health_flag"] == "High Leverage (DER > 2)"]
    elif selected_chip == lbl_def:
        df_table = df_table[df_table["financial_health_flag"] == "Defisiensi Modal (High Risk)"]

    df_table = df_table.sort_values(
        by=["revenue_triliun_idr", "profit_triliun_idr"],
        ascending=[False, False],
        na_position="last",
    )

    if df_table.empty:
        st.info("Tidak ada perusahaan yang cocok dengan kriteria pencarian dan filter status saat ini.")
    else:
        if emiten_with_rev < total_emiten:
            st.caption(
                f"ℹ️ Data Revenue & Profit tersedia pada **{emiten_with_rev:,} dari {total_emiten:,} perusahaan** "
                "(sisanya belum memiliki rincian Laba Rugi pada format laporan standar)."
            )

        display_df = pd.DataFrame(
            {
                "Kode": df_table["kode_emiten"],
                "Nama Perusahaan": df_table["nama_perusahaan"],
                "Sektor": df_table["sektor_nama"],
                "Revenue (Rp T)": df_table["revenue_triliun_idr"].round(2),
                "Pertumbuhan Rev. (%)": df_table["revenue_growth_pct"].round(2),
                "Profit (Rp T)": df_table["profit_triliun_idr"].round(2),
                "Rasio Utang (DER)": df_table["der_ratio"].round(2),
                "Status Keuangan": df_table["financial_health_flag"].map(HEALTH_BADGE_MAP).fillna(
                    df_table["financial_health_flag"]
                ),
                "Laporan": df_table["link_sumber"],
            }
        )

        st.dataframe(
            display_df,
            hide_index=True,
            width="stretch",
            height=430,
            column_config={
                "Revenue (Rp T)": st.column_config.NumberColumn(
                    "Revenue (Rp T)",
                    format="Rp %.2f T",
                    help="Total penjualan dan pendapatan usaha (sebelum dikurangi biaya operasional & pajak), sudah disetarakan ke Rupiah Triliun.",
                ),
                "Pertumbuhan Rev. (%)": st.column_config.NumberColumn(
                    "Pertumbuhan Rev.",
                    format="%.2f%%",
                    help="Persentase pertumbuhan Revenue dibanding periode yang sama tahun sebelumnya (YoY).",
                ),
                "Profit (Rp T)": st.column_config.NumberColumn(
                    "Profit (Rp T)",
                    format="Rp %.2f T",
                    help="Laba (rugi) bersih setelah dikurangi seluruh beban operasional dan pajak, sudah disetarakan ke Rupiah Triliun. Nilai minus menandakan rugi (loss).",
                ),
                "Rasio Utang (DER)": st.column_config.NumberColumn(
                    "Rasio Utang (DER)",
                    format="%.2f",
                    help="Perbandingan total utang terhadap modal sendiri (Debt-to-Equity Ratio = Total Liabilitas / Total Ekuitas). Di atas 2,00 berarti Utang Tinggi.",
                ),
                "Status Keuangan": st.column_config.TextColumn(
                    "Status Keuangan",
                    help="Sehat: Modal > 0 & Utang <= 2x modal (DER <= 2,0) | Utang Tinggi: Utang > 2x modal (DER > 2,0) | Modal Minus: Total utang melebihi aset (Ekuitas <= 0).",
                ),
                "Laporan": st.column_config.LinkColumn("Laporan Keuangan", display_text="Buka ↗"),
            },
        )

        note_left, note_right = st.columns(2, gap="large")
        with note_left:
            st.markdown(
                f"""
                <div style="font-size: 0.85rem; line-height: 1.6; font-weight: 500; opacity: 1; margin-top: 6px;">
                    <div style="font-weight: 700; margin-bottom: 4px;">Kriteria Status Keuangan (Neraca IDX — {html.escape(selected_idx_periode)}):</div>
                    <ul style="margin: 0; padding-left: 18px;">
                        <li style="margin-bottom: 2px;">🟢 <b>Sehat:</b> Modal positif (Ekuitas &gt; 0) &amp; Rasio Utang (DER) ≤ 2,0x</li>
                        <li style="margin-bottom: 2px;">🟡 <b>Utang Tinggi:</b> Total utang melebihi 2x modal (DER &gt; 2,0x)</li>
                        <li style="margin-bottom: 2px;">🔴 <b>Modal Minus:</b> Ekuitas ≤ 0 (total utang melebihi total aset)</li>
                        <li>📅 <b>Cakupan:</b> Seragam periode <b>{html.escape(selected_idx_periode)}</b> (emiten korporasi dengan format XBRL standar IDX)</li>
                    </ul>
                </div>
                """,
                unsafe_allow_html=True,
            )
        with note_right:
            st.markdown(
                """
                <div style="font-size: 0.85rem; line-height: 1.6; font-weight: 500; opacity: 1; margin-top: 6px;">
                    <div style="font-weight: 700; margin-bottom: 4px;">Keterangan Metrik Tabel:</div>
                    <ul style="margin: 0; padding-left: 18px;">
                        <li style="margin-bottom: 2px;"><b>Revenue (Rp T):</b> Total pendapatan usaha dalam triliun rupiah (laporan USD dikonversi ke IDR)</li>
                        <li style="margin-bottom: 2px;"><b>Pertumbuhan Rev.:</b> Persentase perubahan omzet dibanding periode pembanding (+ tumbuh, − turun)</li>
                        <li style="margin-bottom: 2px;"><b>Profit (Rp T):</b> Laba/rugi bersih setelah seluruh biaya dan pajak</li>
                        <li><b>Rasio Utang (DER):</b> Total Liabilitas ÷ Total Ekuitas (semakin rendah semakin aman)</li>
                    </ul>
                </div>
                """,
                unsafe_allow_html=True,
            )