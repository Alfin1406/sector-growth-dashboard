import html

import pandas as pd
import plotly.express as px
import streamlit as st

from utils.ai import generate_ai_summary
from utils.db import fetch_cached_dataframe
from utils.ui import format_id_number, format_pct, format_rp_triliun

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
        cash_current_idr,
        cash_prior_idr,
        total_asset_current_idr,
        total_liabilitas_current_idr,
        total_ekuitas_current_idr,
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
        (cash_current * kurs_konversi_idr) AS cash_current_idr,
        (cash_prior * kurs_konversi_idr) AS cash_prior_idr,
        (total_asset_current * kurs_konversi_idr) AS total_asset_current_idr,
        (total_liabilitas_current * kurs_konversi_idr) AS total_liabilitas_current_idr,
        (total_ekuitas_current * kurs_konversi_idr) AS total_ekuitas_current_idr,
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


def _render_section_subtitle(description: str, tags: list[str]) -> None:
    chips_html = "".join(
        '<span style="display:inline-block;background:rgba(55,243,255,0.10);'
        'border:1px solid rgba(55,243,255,0.28);color:#8ef7ff;font-size:0.72rem;'
        'font-weight:700;padding:2px 9px;border-radius:999px;margin-right:6px;">'
        f"{html.escape(tag)}</span>"
        for tag in tags
    )
    block_html = (
        '<div style="display:flex;flex-wrap:wrap;align-items:center;gap:8px 10px;'
        'margin:-4px 0 14px 0;">'
        f'<span style="color:#cbd5e1;font-size:0.90rem;line-height:1.4;">{html.escape(description)}</span>'
        f"<div>{chips_html}</div>"
        "</div>"
    )
    st.markdown(block_html, unsafe_allow_html=True)


def _render_kpi_card(
    title: str,
    value: str,
    badge: str,
    accent: str = "cyan",
    tooltip: str = "",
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
    val_size = "1.46rem" if len(value) > 15 else "1.68rem"
    title_attr = f' title="{html.escape(tooltip)}"' if tooltip else ""

    card_html = (
        f'<div{title_attr} style="background:{p["bg"]};border:1px solid {p["border"]};'
        f'border-radius:12px;padding:14px 16px;height:118px;display:flex;'
        f'flex-direction:column;justify-content:space-between;box-sizing:border-box;">'
        f'<div style="color:#a9bdd6;font-size:0.74rem;font-weight:700;'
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


def _load_bi_and_idx() -> tuple[pd.DataFrame, pd.DataFrame]:
    df_bi = fetch_cached_dataframe(BI_SILVER_SQL).copy()
    df_idx = fetch_cached_dataframe(IDX_SILVER_SQL).copy()

    if not df_bi.empty:
        df_bi["periode_date"] = pd.to_datetime(df_bi["periode_date"])
        df_bi["nilai_kredit_miliar_rp"] = pd.to_numeric(
            df_bi["nilai_kredit_miliar_rp"], errors="coerce"
        ).fillna(0.0)

    if not df_idx.empty:
        df_idx["tanggal_laporan"] = pd.to_datetime(df_idx["tanggal_laporan"])
        df_idx = (
            df_idx.sort_values("tanggal_laporan", ascending=False)
            .drop_duplicates(subset=["kode_emiten"], keep="first")
            .reset_index(drop=True)
        )
        numeric_cols = [
            "cash_current_idr",
            "cash_prior_idr",
            "total_asset_current_idr",
            "total_liabilitas_current_idr",
            "total_ekuitas_current_idr",
            "cash_growth_pct",
            "der_ratio",
        ]
        for col in numeric_cols:
            df_idx[col] = pd.to_numeric(df_idx[col], errors="coerce")

        df_idx["cash_triliun_idr"] = df_idx["cash_current_idr"] / 1e12
        df_idx["asset_triliun_idr"] = df_idx["total_asset_current_idr"] / 1e12
        df_idx["mata_uang_ringkas"] = df_idx["mata_uang"].fillna("IDR").apply(
            lambda m: "USD → IDR" if "USD" in str(m).upper() else "IDR"
        )

    return df_bi, df_idx


def _apply_dark_plotly_style(fig, title: str = "") -> None:
    fig.update_layout(
        title=title,
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(16,25,52,0.35)",
        font=dict(color="#ecf7ff"),
        margin=dict(l=12, r=18, t=42 if title else 16, b=12),
    )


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
    _render_section_subtitle(
        "Penyaluran kredit usaha (BI SEKI) dan kesehatan kas serta utang emiten IDX (disetarakan ke Rupiah).",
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
    # 1. BARIS 4 FILTER DROPDOWN DALAM FILTER BAR TERBINGKAI
    # ------------------------------------------------------------------------
    with st.container(border=True):
        f_col1, f_col2, f_col3, f_col4 = st.columns(4, gap="medium")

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

        sektor_list = sorted(df_idx["sektor_nama"].dropna().unique().tolist()) if not df_idx.empty else []
        with f_col3:
            selected_sektor = st.selectbox(
                "Sektor Usaha (IDX)",
                ["Semua"] + sektor_list,
                index=0,
                help="Filter daftar perusahaan terbuka di Bursa Efek Indonesia (IDX) berdasarkan sektor usahanya.",
                key="bi_idx_sektor",
            )

        with f_col4:
            selected_min_label = st.selectbox(
                "Min. Nilai Kredit Sektor",
                list(MIN_KREDIT_OPTIONS.keys()),
                index=0,
                help="Sektor dengan nilai kredit masih kecil disembunyikan agar persentase pertumbuhan tidak menipu (menghindari small-base effect pada klasifikasi KBLI).",
                key="bi_idx_min_kredit",
            )
            min_kredit_t = MIN_KREDIT_OPTIONS[selected_min_label]

    # Terapkan filter BI SEKI
    df_bi_filt = df_bi.copy()
    if selected_segmen != "Semua Segmen":
        df_bi_filt = df_bi_filt[df_bi_filt["segmen_kredit"] == selected_segmen]
    if selected_bank != "Semua Bank (1–5)":
        df_bi_filt = df_bi_filt[df_bi_filt["kelompok_bank_clean"] == selected_bank]

    # Terapkan filter IDX
    df_idx_filt = df_idx.copy()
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
    emiten_cash_up = int((df_idx_filt["cash_growth_pct"] > 10).sum()) if total_emiten else 0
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
        _render_kpi_card(
            f"Total Kredit ({periode_label})",
            format_rp_triliun(cur_kredit_t),
            f"{format_pct(yoy_kredit_pct)} YoY" if yoy_kredit_pct is not None else "YoY N/A",
            accent="cyan" if (yoy_kredit_pct is None or yoy_kredit_pct >= 0) else "amber",
            tooltip="Total pinjaman perbankan nasional (BI SEKI). Angka YoY menunjukkan pertumbuhan dibanding bulan yang sama tahun sebelumnya.",
        )
    with k2:
        _render_kpi_card(
            "Sektor Tumbuh Tercepat",
            hot_sector_name,
            hot_sector_delta,
            accent="green" if hot_sector_name != "-" else "slate",
            tooltip=f"Sektor usaha skala besar (KBLI Bank Indonesia) dengan lonjakan penyaluran kredit tahunan tertinggi: {hot_sector_full}.",
        )
    with k3:
        _render_kpi_card(
            "Perusahaan Kas Naik >10%",
            f"{emiten_cash_up:,} / {total_emiten:,}",
            f"{emiten_sehat:,} Kondisi Sehat ({format_id_number(sehat_pct, 0)}%)",
            accent="green" if total_emiten > 0 else "slate",
            tooltip="Perusahaan terbuka (IDX) dengan kenaikan kas >10% dibanding laporan sebelumnya, indikasi kesiapan anggaran ekspansi.",
        )
    with k4:
        _render_kpi_card(
            "Peringatan Modal Minus",
            f"{emiten_defisiensi:,} Perusahaan",
            "Utang > Aset (Risiko Tinggi)" if emiten_defisiensi > 0 else "Tidak Ada Modal Minus",
            accent="red" if emiten_defisiensi > 0 else "green",
            tooltip="Perusahaan dengan total utang lebih besar dari seluruh asetnya (Defisiensi Modal / Ekuitas <= 0). Perlu kehati-hatian tinggi saat menawarkan kontrak.",
        )

    st.divider()

    # ------------------------------------------------------------------------
    # 3. GRAFIK BI SEKI BERDAMPINGAN
    # ------------------------------------------------------------------------
    bi_left, bi_right = st.columns([1.2, 1.0])
    top5_kbli_for_ai = kbli_valid.head(5).copy() if not kbli_valid.empty else pd.DataFrame()

    with bi_left:
        if df_bi_filt.empty:
            st.info("Tidak ada data tren kredit untuk kombinasi filter BI ini.")
        else:
            trend_df = (
                df_bi_filt.groupby("periode_date", as_index=False)["nilai_kredit_miliar_rp"]
                .sum()
                .sort_values("periode_date")
                .tail(20)
            )
            trend_df["kredit_triliun_rp"] = trend_df["nilai_kredit_miliar_rp"] / 1000.0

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
                line=dict(color="#37f3ff", width=2.8),
                fillcolor="rgba(55, 243, 255, 0.14)",
                marker=dict(size=6, color="#37f3ff"),
                hovertemplate="<b>%{x|%b %Y}</b><br>Total Kredit: Rp %{y:,.2f} T<extra></extra>",
            )
            _apply_dark_plotly_style(
                fig_trend,
                title=f"Tren Kredit Bulanan (20 Bulan Terakhir) — {selected_segmen}",
            )
            fig_trend.update_layout(hovermode="x unified")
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
            _apply_dark_plotly_style(
                fig_kbli,
                title=f"Top 5 Sektor Usaha Tumbuh Tercepat (% YoY, {periode_label})",
            )
            max_yoy = float(top5_plot["yoy_growth_pct"].max())
            x_upper = max_yoy * 1.48 if max_yoy > 0 else 10.0
            fig_kbli.update_layout(
                xaxis=dict(title="Pertumbuhan Tahunan / YoY (%)", range=[0, x_upper]),
                yaxis_title="",
                coloraxis_showscale=False,
                margin=dict(l=10, r=18, t=42, b=12),
            )
            st.plotly_chart(fig_kbli, width="stretch", key="bi_idx_top5_kbli")
            if (top5_plot["kredit_triliun_rp"] < 10.0).any():
                st.caption(
                    "* Sektor dengan nilai kredit masih kecil (< Rp 10 T), sehingga persentase pertumbuhan bisa tampak jauh lebih tinggi."
                )

    st.divider()

    # ------------------------------------------------------------------------
    # 4. BARIS KONTROL SEJAJAR: SEARCH + STATUS CHIPS + TOMBOL AI SALES BRIEF
    # ------------------------------------------------------------------------
    lbl_all = f"Semua ({total_emiten})"
    lbl_sehat = f"Sehat ({emiten_sehat})"
    lbl_high = f"Utang Tinggi ({emiten_high_lev})"
    lbl_def = f"Modal Minus ({emiten_defisiensi})"

    c_search, c_status, c_ai = st.columns([1.1, 2.0, 0.9], vertical_alignment="bottom")

    with c_search:
        search_emiten = st.text_input(
            "Cari Kode / Nama Perusahaan",
            placeholder="🔍 Cari kode/perusahaan (INDF, ADRO, TLKM...)",
            label_visibility="collapsed",
            key="bi_idx_search_emiten",
        )

    with c_status:
        selected_chip = st.segmented_control(
            "Status Keuangan",
            options=[lbl_all, lbl_sehat, lbl_high, lbl_def],
            default=lbl_all,
            label_visibility="collapsed",
            key="bi_idx_health_filter",
        )
        if not selected_chip:
            selected_chip = lbl_all

    with c_ai:
        ai_clicked = st.button(
            "✨ Generate AI Sales Brief",
            type="primary",
            width="stretch",
            help="Merangkum data kredit BI & keuangan perusahaan IDX secara dinamis sesuai 4 filter yang sedang aktif di atas.",
            key="bi_idx_btn_ai",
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
        top_prospects = (
            df_idx_filt[
                (df_idx_filt["financial_health_flag"] == "Sehat")
                & (df_idx_filt["cash_growth_pct"] > 10)
            ]
            .sort_values("cash_triliun_idr", ascending=False)
            .head(8)
        )
        prospect_lines = (
            "\n".join(
                f"- {r['kode_emiten']} ({r['nama_perusahaan']}, {r['sektor_nama']}): "
                f"Uang Tunai Rp {r['cash_triliun_idr']:,.2f} T, Kenaikan Kas {r['cash_growth_pct']:+.1f}% (vs periode sebelumnya), "
                f"Rasio Utang (DER) {r['der_ratio']:.2f}x"
                for _, r in top_prospects.iterrows()
            )
            if not top_prospects.empty
            else "- Tidak ada perusahaan berstatus Sehat dengan kenaikan kas > 10% pada filter ini."
        )

        df_risky = (
            df_idx_filt[
                df_idx_filt["financial_health_flag"].isin(
                    ["High Leverage (DER > 2)", "Defisiensi Modal (High Risk)"]
                )
            ]
            .sort_values("cash_triliun_idr", ascending=False)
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
                risky_rows.append(
                    f"- {r['kode_emiten']} ({r['nama_perusahaan']}, {r['sektor_nama']}): "
                    f"Status {status_txt}, Uang Tunai Rp {r['cash_triliun_idr']:,.2f} T, DER {der_txt}"
                )
            risky_lines = "\n".join(risky_rows)
        else:
            risky_lines = (
                "- Tidak ada perusahaan berstatus Utang Tinggi / Modal Minus pada filter aktif."
            )

        ai_cache_key = (
            f"bi_idx_ai_brief_v3|{selected_segmen}|{selected_bank}|{selected_sektor}|{selected_min_label}"
        )
        prompt = f"""Kamu adalah Senior Market Intelligence & B2B Sales Strategist di PLN Icon Plus.
Susun ringkasan penjualan (AI Sales Brief) yang ringkas, padat, dan langsung dipahami tim Sales & manajemen non-finansial. Gunakan HANYA angka & nama perusahaan dari data di bawah.

ATURAN WAJIB:
1. Langsung masuk ke isi tanpa kalimat pembuka basa-basi. Target panjang total 180–240 kata agar nyaman dibaca cepat tanpa banyak scroll.
2. Gunakan Bahasa Indonesia bisnis yang ramah orang awam (tulis arahan praktis seperti "uang muka lebih besar", "tempo pembayaran lebih singkat", atau "jaminan bank" daripada singkatan ToP/CBD).
3. ATURAN KETAT LABEL YoY: Kata "YoY" HANYA boleh dipakai untuk pertumbuhan kredit BI SEKI. Untuk kenaikan kas perusahaan IDX, JANGAN pernah menulis "YoY"—cukup tulis "(+X%)" atau "naik +X%".
4. JANGAN gunakan tag HTML apa pun (seperti <br>) di dalam tabel Markdown. Pisahkan item dalam satu sel dengan tanda titik koma (;) secara ringkas.

KONTEKS FILTER:
- Segmen Kredit BI: {selected_segmen} | Kelompok Bank: {selected_bank} | Periode Terakhir: {periode_label}
- Sektor Usaha IDX: {selected_sektor} | Filter Min. Kredit Sektor: {selected_min_label}

RINGKASAN KPI:
- Total Kredit BI: {format_rp_triliun(cur_kredit_t)} (YoY: {format_pct(yoy_kredit_pct)})
- Sektor Tumbuh Tercepat: {hot_sector_name} ({hot_sector_delta})
- Perusahaan Terpantau: {total_emiten} (Sehat: {emiten_sehat}, Utang Tinggi: {emiten_high_lev}, Modal Minus: {emiten_defisiensi})
- Perusahaan dengan Uang Tunai Naik > 10%: {emiten_cash_up} / {total_emiten}

TOP 5 SEKTOR USAHA PERTUMBUHAN KREDIT YoY TERTINGGI ({selected_min_label}):
{top_kbli_lines}

TOP PROSPEK PERUSAHAAN (KONDISI SEHAT & UANG TUNAI NAIK > 10%):
{prospect_lines}

CONTOH TOP 5 PERUSAHAAN BERISIKO (UTANG TINGGI / MODAL MINUS) TERBESAR PADA FILTER AKTIF:
{risky_lines}

Susun output dalam PERSIS 3 bagian berikut:
1. **Ringkasan Eksekutif:** Maksimal 2 kalimat merangkum arah ekspansi kredit perbankan dan fokus utama tim sales.
2. **Prioritas Prospek B2B (Tabel Markdown):** Kolom `Kluster & Perusahaan | Uang Tunai & Rasio Utang | Solusi PLN Icon Plus` (3 baris terkuat). Kelompokkan perusahaan sesuai sektor aslinya (jangan mencampur sektor tambang/material ke infrastruktur), maksimal 3 perusahaan per kluster dengan format ringkas: `ADRO Rp 19,69 T (+11,0%, DER 0,32x)`.
3. **Catatan Mitigasi Risiko:** 2 bullet ringkas (masing-masing 1–2 kalimat) yang menyebut 3–4 contoh konkret perusahaan berisiko terbesar beserta angkanya, serta langkah pengamanan pembayaran yang praktis.
"""
        _popup_ai_sales_brief(ai_cache_key, prompt)

    # ------------------------------------------------------------------------
    # 5. TABEL LEAD SCORING PERUSAHAAN IDX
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
        by=["cash_triliun_idr", "cash_growth_pct"],
        ascending=[False, False],
        na_position="last",
    )

    if df_table.empty:
        st.info("Tidak ada perusahaan yang cocok dengan kriteria pencarian dan filter status saat ini.")
    else:
        display_df = pd.DataFrame(
            {
                "Kode": df_table["kode_emiten"],
                "Nama Perusahaan": df_table["nama_perusahaan"],
                "Sektor": df_table["sektor_nama"],
                "Mata Uang": df_table["mata_uang_ringkas"],
                "Uang Tunai (Rp T)": df_table["cash_triliun_idr"].round(2),
                "Kenaikan Kas (%)": df_table["cash_growth_pct"].round(2),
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
                "Uang Tunai (Rp T)": st.column_config.NumberColumn(
                    "Uang Tunai (Rp T)",
                    format="Rp %.2f T",
                    help="Posisi kas & setara kas terbaru yang sudah disetarakan ke Rupiah Triliun.",
                ),
                "Kenaikan Kas (%)": st.column_config.NumberColumn(
                    "Kenaikan Kas",
                    format="%.2f%%",
                    help="Perubahan uang tunai dibanding periode laporan keuangan sebelumnya.",
                ),
                "Rasio Utang (DER)": st.column_config.NumberColumn(
                    "Rasio Utang (DER)",
                    format="%.2f",
                    help="Perbandingan total utang terhadap modal sendiri (Debt-to-Equity Ratio). Di atas 2,00 berarti Utang Tinggi.",
                ),
                "Status Keuangan": st.column_config.TextColumn(
                    "Status Keuangan",
                    help="Sehat: utang terkendali | Utang Tinggi: total utang > 2x modal (DER > 2) | Modal Minus: utang melebihi seluruh aset (Ekuitas ≤ 0).",
                ),
                "Laporan": st.column_config.LinkColumn("Laporan Keuangan", display_text="Buka ↗"),
            },
        )