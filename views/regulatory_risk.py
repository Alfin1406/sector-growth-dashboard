import html

import pandas as pd
import plotly.express as px
import streamlit as st

from utils.ai import generate_ai_summary
from utils.db import fetch_cached_dataframe

# ============================================================================
# QUERY DEFINITIONS (SILVER VIEW + FALLBACK CTE IDENTIK SAAT PRA-MIGRASI)
# ============================================================================
VIEW_CHECK_SQL = """
    SELECT table_name
    FROM information_schema.views
    WHERE table_schema = 'public'
      AND table_name IN (
          'silver_ojk_pengumuman',
          'silver_ojk_rancangan_regulasi',
          'silver_idx_corporate_actions',
          'silver_idx_financials_idr'
      )
"""

OJK_PENGUMUMAN_SILVER_SQL = """
    SELECT
        id,
        tanggal_rilis,
        judul,
        kategori_pengumuman,
        link_halaman,
        link_lampiran,
        isi_teks
    FROM public.silver_ojk_pengumuman
    ORDER BY tanggal_rilis DESC NULLS LAST, id DESC
"""

OJK_PENGUMUMAN_FALLBACK_SQL = r"""
    SELECT
        id,
        tanggal_rilis,
        judul,
        CASE
            WHEN judul ~* '(cabut izin|sanksi administratif|perintah tindakan tertentu|pembubaran|penolakan permohonan)'
                THEN 'Red Flag (Sanksi / Cabut Izin / Tutup)'
            WHEN judul ~* '(perubahan nama|pemberlakuk?an izin|penetapan penggunaan izin)'
                THEN 'Update Entitas (Rebranding)'
            WHEN judul ~* '(pemberian izin usaha|pengesahan pembentukan)'
                THEN 'Prospek Baru (Izin Usaha Baru)'
            ELSE 'Lainnya'
        END AS kategori_pengumuman,
        link_halaman,
        link_lampiran,
        isi_teks
    FROM public.ojk_pengumuman
    ORDER BY tanggal_rilis DESC NULLS LAST, id DESC
"""

OJK_REGULASI_SILVER_SQL = """
    SELECT
        id,
        tanggal_rilis,
        satker,
        target_industri,
        judul,
        link_halaman,
        link_lampiran,
        isi_teks
    FROM public.silver_ojk_rancangan_regulasi
    ORDER BY tanggal_rilis DESC NULLS LAST, id DESC
"""

OJK_REGULASI_FALLBACK_SQL = """
    SELECT
        id,
        tanggal_rilis,
        TRIM(satker) AS satker,
        CASE TRIM(satker)
            WHEN 'PPDP' THEN 'Asuransi, Penjaminan & Dana Pensiun'
            WHEN 'PVML' THEN 'Pembiayaan, Modal Ventura, Pergadaian & LKM'
            WHEN 'Pasar Modal' THEN 'Emiten, Manajer Investasi & Sekuritas'
            WHEN 'Perbankan' THEN 'Bank Umum & BPR/BPRS'
            WHEN 'ITSK' THEN 'Fintech, Inovasi Teknologi & Aset Kripto'
            WHEN 'EPK' THEN 'Edukasi & Pelindungan Konsumen'
            ELSE 'Lintas Sektor / Konglomerasi Keuangan'
        END AS target_industri,
        judul,
        link_halaman,
        link_lampiran,
        isi_teks
    FROM public.ojk_rancangan_regulasi
    ORDER BY tanggal_rilis DESC NULLS LAST, id DESC
"""

CORP_ACTION_SILVER_SQL = """
    WITH latest_fin AS (
        SELECT DISTINCT ON (kode_emiten)
            kode_emiten,
            nama_perusahaan,
            sektor_nama,
            tanggal_laporan,
            financial_health_flag,
            der_ratio,
            link_sumber
        FROM public.silver_idx_financials_idr
        ORDER BY kode_emiten, tanggal_laporan DESC NULLS LAST
    )
    SELECT
        ca.id,
        ca.kode_emiten,
        ca.tanggal_pencatatan,
        ca.jenis_tindakan,
        ca.kategori_sinyal,
        ca.jumlah_saham,
        ca.jumlah_saham_setelah_tindakan,
        lf.nama_perusahaan,
        lf.sektor_nama,
        lf.tanggal_laporan,
        lf.financial_health_flag,
        lf.der_ratio,
        lf.link_sumber
    FROM public.silver_idx_corporate_actions ca
    LEFT JOIN latest_fin lf
        ON UPPER(TRIM(ca.kode_emiten)) = UPPER(TRIM(lf.kode_emiten))
    ORDER BY ca.tanggal_pencatatan DESC NULLS LAST, ca.id DESC
"""

CORP_ACTION_FALLBACK_SQL = """
    WITH ca AS (
        SELECT
            id,
            kode_emiten,
            tanggal_pencatatan,
            jenis_tindakan,
            CASE
                WHEN jenis_tindakan IN (
                    'Warrant',
                    'Preemptive Rights',
                    'Non-Preemptive Rights',
                    'Mandatory Convertible Bond'
                ) THEN 'Sinyal Ekspansi / Pendanaan'
                WHEN jenis_tindakan IN ('Delisting', 'Partial Delisting')
                    THEN 'Risiko Tinggi (Delisting)'
                WHEN jenis_tindakan = 'Stock Split'
                    THEN 'Aksi Likuiditas Pasar'
                ELSE 'Lainnya'
            END AS kategori_sinyal,
            jumlah_saham,
            jumlah_saham_setelah_tindakan
        FROM public.idx_corporate_actions
    ),
    latest_fin AS (
        SELECT DISTINCT ON (kode_emiten)
            kode_emiten,
            nama_perusahaan,
            CASE
                WHEN sektor LIKE '%. %' THEN TRIM(SUBSTRING(sektor FROM POSITION('. ' IN sektor) + 2))
                ELSE TRIM(sektor)
            END AS sektor_nama,
            tanggal_laporan,
            CASE
                WHEN total_ekuitas_current <= 0 THEN 'Defisiensi Modal (High Risk)'
                WHEN (total_liabilitas_current / NULLIF(total_ekuitas_current, 0)) > 2.0
                    THEN 'High Leverage (DER > 2)'
                ELSE 'Sehat'
            END AS financial_health_flag,
            CASE
                WHEN total_ekuitas_current > 0
                    THEN ROUND((total_liabilitas_current / total_ekuitas_current)::numeric, 2)
                ELSE NULL
            END AS der_ratio,
            link_sumber
        FROM public.idx_financial_statements
        ORDER BY kode_emiten, tanggal_laporan DESC NULLS LAST
    )
    SELECT
        ca.id,
        ca.kode_emiten,
        ca.tanggal_pencatatan,
        ca.jenis_tindakan,
        ca.kategori_sinyal,
        ca.jumlah_saham,
        ca.jumlah_saham_setelah_tindakan,
        lf.nama_perusahaan,
        lf.sektor_nama,
        lf.tanggal_laporan,
        lf.financial_health_flag,
        lf.der_ratio,
        lf.link_sumber
    FROM ca
    LEFT JOIN latest_fin lf
        ON UPPER(TRIM(ca.kode_emiten)) = UPPER(TRIM(lf.kode_emiten))
    ORDER BY ca.tanggal_pencatatan DESC NULLS LAST, ca.id DESC
"""

# ============================================================================
# LABEL RAMAH AWAM & FORMATTING HELPERS
# ============================================================================
MONTH_ID = {
    1: "Jan", 2: "Feb", 3: "Mar", 4: "Apr", 5: "Mei", 6: "Jun",
    7: "Jul", 8: "Ags", 9: "Sep", 10: "Okt", 11: "Nov", 12: "Des",
}

SATKER_FRIENDLY_LABEL = {
    "PPDP": "Asuransi & Dana Pensiun (PPDP)",
    "PVML": "Pembiayaan & Pegadaian (PVML)",
    "Pasar Modal": "Pasar Modal & Investasi",
    "Perbankan": "Perbankan (Bank & BPR)",
    "ITSK": "Fintech & Aset Kripto (ITSK)",
    "EPK": "Pelindungan Konsumen (EPK)",
}

RENTANG_DAYS = {
    "Semua Periode": None,
    "90 Hari Terakhir": 90,
    "60 Hari Terakhir": 60,
    "30 Hari Terakhir": 30,
    "180 Hari Terakhir": 180,
}

KATEGORI_OJK_DISPLAY = {
    "Red Flag (Sanksi / Cabut Izin / Tutup)": "Peringatan / Sanksi (Red Flag)",
    "Prospek Baru (Izin Usaha Baru)": "Izin Usaha Baru (Prospek)",
    "Update Entitas (Rebranding)": "Perubahan Nama / Izin (Update)",
    "Lainnya": "Lainnya",
}

KATEGORI_OJK_BADGE = {
    "Red Flag (Sanksi / Cabut Izin / Tutup)": "🔴 Peringatan",
    "Prospek Baru (Izin Usaha Baru)": "🟢 Prospek",
    "Update Entitas (Rebranding)": "🟡 Update",
    "Lainnya": "⚪ Lainnya",
}

SINYAL_FRIENDLY_LABEL = {
    "Sinyal Ekspansi / Pendanaan": "Sedang Galang Dana / Ekspansi",
    "Risiko Tinggi (Delisting)": "Risiko Keluar Bursa (Delisting)",
    "Aksi Likuiditas Pasar": "Pemecahan Saham (Stock Split)",
    "Lainnya": "Lainnya",
}

TINDAKAN_SHORT = {
    "Warrant": "Warrant",
    "Delisting": "Keluar Bursa",
    "Preemptive Rights": "Rights Issue",
    "Non-Preemptive Rights": "Private Placement",
    "Mandatory Convertible Bond": "Obligasi Konversi",
    "Partial Delisting": "Keluar Sebagian",
    "Stock Split": "Stock Split",
}

HEALTH_BADGE_MAP = {
    "Sehat": "🟢 Sehat",
    "High Leverage (DER > 2)": "🟡 Utang Tinggi",
    "Defisiensi Modal (High Risk)": "🔴 Modal Minus",
}


def _fmt_date_id(dt: pd.Timestamp | None, include_year: bool = True) -> str:
    if pd.isna(dt):
        return "-"
    mth = MONTH_ID.get(dt.month, dt.strftime("%b"))
    return f"{dt.day:02d} {mth} {dt.year}" if include_year else f"{dt.day:02d} {mth}"


def _fmt_month_range(series: pd.Series) -> str:
    valid = series.dropna()
    if valid.empty:
        return "-"
    dmin, dmax = valid.min(), valid.max()
    if dmin.year == dmax.year and dmin.month == dmax.month:
        return f"{MONTH_ID[dmin.month]} {dmin.year}"
    if dmin.year == dmax.year:
        return f"{MONTH_ID[dmin.month]}–{MONTH_ID[dmax.month]} {dmax.year}"
    return f"{MONTH_ID[dmin.month]} {dmin.year}–{MONTH_ID[dmax.month]} {dmax.year}"


def _fmt_date_range_compact(series: pd.Series) -> str:
    valid = series.dropna()
    if valid.empty:
        return "-"
    dmin, dmax = valid.min(), valid.max()
    if dmin.date() == dmax.date():
        return _fmt_date_id(dmax, include_year=True)
    if dmin.year == dmax.year and dmin.month == dmax.month:
        return f"{dmin.day:02d} – {dmax.day:02d} {MONTH_ID[dmax.month]} {dmax.year}"
    return _fmt_month_range(valid)


def _pick_url(row: pd.Series) -> str | None:
    for col in ("link_halaman", "link_lampiran"):
        val = row.get(col)
        if pd.notna(val) and str(val).strip().startswith(("http://", "https://")):
            return str(val).strip()
    return None


def _satker_display(satker: str) -> str:
    s = str(satker or "").strip()
    if s in SATKER_FRIENDLY_LABEL:
        return SATKER_FRIENDLY_LABEL[s]
    return f"Lintas Sektor Keuangan ({s})" if s else "Lintas Sektor Keuangan (OJK)"


def _filter_by_days(df: pd.DataFrame, date_col: str, days: int | None) -> pd.DataFrame:
    if df.empty or days is None or date_col not in df.columns:
        return df.copy()
    max_dt = df[date_col].max()
    if pd.isna(max_dt):
        return df.copy()
    cutoff = max_dt - pd.Timedelta(days=days)
    return df[df[date_col] >= cutoff].copy()


def _apply_dark_plotly_style(fig, title: str = "") -> None:
    fig.update_layout(
        title=title,
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(16,25,52,0.35)",
        font=dict(color="#ecf7ff"),
        margin=dict(l=12, r=36, t=38 if title else 12, b=12),
    )


def _render_styled_page_header(title: str, subtitle: str, tags: list[str]) -> None:
    chips_html = "".join(
        '<span style="display:inline-block;background:rgba(55,243,255,0.10);'
        'border:1px solid rgba(55,243,255,0.28);color:#8ef7ff;font-size:0.72rem;'
        'font-weight:700;padding:2px 9px;border-radius:999px;margin-right:6px;">'
        f"{html.escape(tag)}</span>"
        for tag in tags
    )
    header_html = (
        '<div style="margin-bottom:14px;">'
        f'<div style="font-size:2.05rem;font-weight:800;color:#ffffff;line-height:1.2;margin-bottom:6px;">'
        f"{html.escape(title)}</div>"
        '<div style="display:flex;flex-wrap:wrap;align-items:center;gap:8px 10px;">'
        f'<span style="color:#cbd5e1;font-size:0.92rem;line-height:1.45;">{html.escape(subtitle)}</span>'
        f"<div>{chips_html}</div>"
        "</div>"
        '<hr style="border:none;border-top:1px solid rgba(148,163,184,0.20);margin:14px 0 0 0;">'
        "</div>"
    )
    st.markdown(header_html, unsafe_allow_html=True)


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


# ============================================================================
# DATA LOADER
# ============================================================================
def _load_regulatory_data() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    df_ojk_p = fetch_cached_dataframe(OJK_PENGUMUMAN_SILVER_SQL).copy()
    df_ojk_r = fetch_cached_dataframe(OJK_REGULASI_SILVER_SQL).copy()
    df_ca = fetch_cached_dataframe(CORP_ACTION_SILVER_SQL).copy()

    if not df_ojk_p.empty:
        df_ojk_p["tanggal_rilis"] = pd.to_datetime(df_ojk_p["tanggal_rilis"], errors="coerce")
        df_ojk_p["url_efektif"] = df_ojk_p.apply(_pick_url, axis=1)

    if not df_ojk_r.empty:
        df_ojk_r["tanggal_rilis"] = pd.to_datetime(df_ojk_r["tanggal_rilis"], errors="coerce")
        df_ojk_r["satker_label"] = df_ojk_r["satker"].apply(_satker_display)
        df_ojk_r["url_efektif"] = df_ojk_r.apply(_pick_url, axis=1)

    if not df_ca.empty:
        df_ca["tanggal_pencatatan"] = pd.to_datetime(df_ca["tanggal_pencatatan"], errors="coerce")
        for col in ("jumlah_saham", "jumlah_saham_setelah_tindakan", "der_ratio"):
            df_ca[col] = pd.to_numeric(df_ca[col], errors="coerce")
        df_ca["terhubung_lk"] = df_ca["nama_perusahaan"].notna()

    return df_ojk_p, df_ojk_r, df_ca


# ============================================================================
# AI DIALOG (TL;DR + TABEL + UNDUH .MD, TANPA TOMBOL GENERATE ULANG)
# ============================================================================
@st.dialog("✨ AI Ringkasan Dampak Regulasi & Risiko", width="large")
def _popup_ai_regulatory_brief(cache_key: str, prompt: str) -> None:
    from_cache = cache_key in st.session_state

    if not from_cache:
        with st.spinner("Menganalisis dampak Rancangan Aturan OJK, Peringatan Risiko, & Aksi Bursa..."):
            try:
                raw_text = generate_ai_summary(prompt)
                st.session_state[cache_key] = (
                    raw_text.replace("<br>", "; ").replace("<br/>", "; ").replace("<br />", "; ")
                )
            except Exception as exc:
                st.error(f"Gagal menghasilkan AI Ringkasan Dampak Regulasi: {exc}")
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
            "📥 Unduh Ringkasan (.md)",
            data=brief_text,
            file_name="ai_ringkasan_regulasi_ojk_idx.md",
            mime="text/markdown",
            width="stretch",
            key=f"dl_{cache_key}",
        )


# ============================================================================
# MAIN RENDER FUNCTION
# ============================================================================
def render() -> None:
    _render_styled_page_header(
        "🛡️ Regulatory & Risk Radar",
        "Radar perusahaan baru berizin OJK, peringatan sanksi/pencabutan izin, arah aturan baru, "
        "serta sinyal ekspansi dan risiko keluar bursa.",
        ["OJK Pengumuman", "Rancangan Regulasi OJK", "Aksi Bursa IDX"],
    )

    try:
        df_ojk_p, df_ojk_r, df_ca = _load_regulatory_data()
    except Exception as exc:
        st.error(f"Gagal memuat data OJK / aksi bursa dari database: {exc}")
        return

    if df_ojk_p.empty and df_ojk_r.empty and df_ca.empty:
        st.warning("Data OJK dan aksi perusahaan di bursa belum tersedia di database.")
        return

    # ------------------------------------------------------------------------
    # 1. BARIS 4 FILTER DROPDOWN DALAM FILTER BAR TERBINGKAI
    # ------------------------------------------------------------------------
    with st.container(border=True):
        f1, f2, f3, f4 = st.columns(4, gap="medium")

        with f1:
            selected_rentang = st.selectbox(
                "Rentang Waktu",
                list(RENTANG_DAYS.keys()),
                index=0,
                help="Rentang waktu dihitung mundur dari tanggal pengumuman/pencatatan terbaru pada masing-masing sumber data.",
                key="reg_filter_rentang",
            )
            rentang_days = RENTANG_DAYS[selected_rentang]

        df_p_time = _filter_by_days(df_ojk_p, "tanggal_rilis", rentang_days)
        df_r_time = _filter_by_days(df_ojk_r, "tanggal_rilis", rentang_days)
        df_ca_time = _filter_by_days(df_ca, "tanggal_pencatatan", rentang_days)

        kat_ojk_opts = [
            "Semua",
            "Red Flag (Sanksi / Cabut Izin / Tutup)",
            "Prospek Baru (Izin Usaha Baru)",
            "Update Entitas (Rebranding)",
            "Lainnya",
        ]
        with f2:
            selected_kat_ojk = st.selectbox(
                "Kategori Pengumuman OJK",
                kat_ojk_opts,
                index=0,
                format_func=lambda x: (
                    f"Semua ({len(df_p_time)})" if x == "Semua" else KATEGORI_OJK_DISPLAY.get(x, x)
                ),
                help="Pisahkan pengumuman OJK berdasarkan peluang izin usaha baru, peringatan sanksi/cabut izin, atau pembaruan nama perusahaan.",
                key="reg_filter_kat_ojk",
            )

        satker_opts = (
            ["Semua"] + sorted(df_r_time["satker_label"].dropna().unique().tolist())
            if not df_r_time.empty
            else ["Semua"]
        )
        with f3:
            selected_satker = st.selectbox(
                "Bidang Industri (OJK)",
                satker_opts,
                index=0,
                help="Kelompok industri keuangan yang menjadi sasaran rancangan peraturan OJK (berdasarkan satuan kerja pengawas).",
                key="reg_filter_satker",
            )

        sinyal_opts = [
            "Semua",
            "Sinyal Ekspansi / Pendanaan",
            "Risiko Tinggi (Delisting)",
            "Aksi Likuiditas Pasar",
            "Lainnya",
        ]
        with f4:
            selected_sinyal = st.selectbox(
                "Sinyal Aksi Bursa (IDX)",
                sinyal_opts,
                index=0,
                format_func=lambda x: "Semua" if x == "Semua" else SINYAL_FRIENDLY_LABEL.get(x, x),
                help="Saring aksi korporasi perusahaan terbuka di bursa: penggalangan dana ekspansi, risiko keluar bursa, atau pemecahan saham.",
                key="reg_filter_sinyal",
            )

    # Terapkan filter ke masing-masing dataset
    df_p_filt = df_p_time.copy()
    if selected_kat_ojk != "Semua":
        df_p_filt = df_p_filt[df_p_filt["kategori_pengumuman"] == selected_kat_ojk]

    df_r_filt = df_r_time.copy()
    if selected_satker != "Semua":
        df_r_filt = df_r_filt[df_r_filt["satker_label"] == selected_satker]

    df_ca_filt = df_ca_time.copy()
    if selected_sinyal != "Semua":
        df_ca_filt = df_ca_filt[df_ca_filt["kategori_sinyal"] == selected_sinyal]

    # ------------------------------------------------------------------------
    # 2. BARIS 4 KARTU KPI RADAR BERWARNA
    # ------------------------------------------------------------------------
    df_prospek = df_p_filt[df_p_filt["kategori_pengumuman"] == "Prospek Baru (Izin Usaha Baru)"]
    df_redflag = df_p_filt[df_p_filt["kategori_pengumuman"] == "Red Flag (Sanksi / Cabut Izin / Tutup)"]
    df_update = df_p_filt[df_p_filt["kategori_pengumuman"] == "Update Entitas (Rebranding)"]

    df_ekspansi = df_ca_filt[df_ca_filt["kategori_sinyal"] == "Sinyal Ekspansi / Pendanaan"]
    df_delist = df_ca_filt[df_ca_filt["kategori_sinyal"] == "Risiko Tinggi (Delisting)"]

    cnt_warrant = int((df_ekspansi["jenis_tindakan"] == "Warrant").sum()) if not df_ekspansi.empty else 0
    cnt_rights = int(
        df_ekspansi["jenis_tindakan"].isin(["Preemptive Rights", "Non-Preemptive Rights"]).sum()
    ) if not df_ekspansi.empty else 0
    cnt_mcb = int(
        (df_ekspansi["jenis_tindakan"] == "Mandatory Convertible Bond").sum()
    ) if not df_ekspansi.empty else 0

    cnt_delist_full = int((df_delist["jenis_tindakan"] == "Delisting").sum()) if not df_delist.empty else 0
    cnt_delist_part = int(
        (df_delist["jenis_tindakan"] == "Partial Delisting").sum()
    ) if not df_delist.empty else 0

    prospek_period = _fmt_month_range(df_prospek["tanggal_rilis"]) if not df_prospek.empty else "-"

    k1, k2, k3, k4 = st.columns(4, gap="medium")
    with k1:
        _render_kpi_card(
            "Prospek Baru OJK",
            f"{len(df_prospek):,} Perusahaan",
            f"Izin Usaha Baru ({prospek_period})",
            accent="green" if len(df_prospek) > 0 else "slate",
            tooltip="Perusahaan yang baru memperoleh izin usaha atau pengesahan dari OJK, potensial membutuhkan infrastruktur jaringan dan IT awal.",
        )
    with k2:
        _render_kpi_card(
            "Peringatan OJK (Red Flag)",
            f"{len(df_redflag):,} Dokumen",
            "Sanksi / Cabut Izin / Tutup" if len(df_redflag) > 0 else "Tidak Ada Peringatan",
            accent="red" if len(df_redflag) > 0 else "green",
            tooltip="Pengumuman resmi OJK terkait sanksi administratif, perintah tindakan tertentu, pembubaran, atau pencabutan izin usaha.",
        )
    with k3:
        _render_kpi_card(
            "Sinyal Ekspansi Bursa",
            f"{len(df_ekspansi):,} Aksi",
            "Sedang Galang Dana / Ekspansi",
            accent="cyan" if len(df_ekspansi) > 0 else "slate",
            tooltip=(
                f"Aksi penggalangan dana perusahaan di bursa saham (IDX). "
                f"Rincian instrumen: Warrant ({cnt_warrant}), Rights Issue ({cnt_rights}), Obligasi Konversi/MCB ({cnt_mcb})."
            ),
        )
    with k4:
        _render_kpi_card(
            "Risiko Keluar Bursa",
            f"{len(df_delist):,} Aksi",
            f"{cnt_delist_full} Keluar Bursa · {cnt_delist_part} Sebagian" if len(df_delist) > 0 else "Tidak Ada Delisting",
            accent="red" if len(df_delist) > 0 else "green",
            tooltip="Perusahaan yang tercatat keluar dari bursa saham (Delisting / Partial Delisting). Wajib diwaspadai untuk kelayakan kredit dan kontrak jangka panjang.",
        )

    st.divider()

    # ------------------------------------------------------------------------
    # 3. PANEL TENGAH: FEED PENGUMUMAN OJK (KIRI) & RANCANGAN ATURAN (KANAN)
    # ------------------------------------------------------------------------
    mid_left, mid_right = st.columns([1.25, 1.0], gap="large")

    with mid_left:
        st.subheader("📢 Feed Pengumuman OJK")

        chip_all = f"Semua ({len(df_p_filt)})"
        chip_rf = f"Peringatan: {len(df_redflag)}"
        chip_pr = f"Prospek: {len(df_prospek)}"
        chip_up = f"Update: {len(df_update)}"

        c_chip, c_q = st.columns([1.65, 1.0], vertical_alignment="bottom")
        with c_chip:
            selected_ojk_chip = st.segmented_control(
                "Tag Pengumuman",
                options=[chip_all, chip_rf, chip_pr, chip_up],
                default=chip_all,
                label_visibility="collapsed",
                key="reg_ojk_chip",
            )
            if not selected_ojk_chip:
                selected_ojk_chip = chip_all
        with c_q:
            q_ojk = st.text_input(
                "Cari Pengumuman OJK",
                placeholder="🔍 Cari nama perusahaan / kata kunci...",
                label_visibility="collapsed",
                key="reg_ojk_search",
            )

        df_feed = df_p_filt.copy()
        if selected_ojk_chip == chip_rf:
            df_feed = df_feed[df_feed["kategori_pengumuman"] == "Red Flag (Sanksi / Cabut Izin / Tutup)"]
        elif selected_ojk_chip == chip_pr:
            df_feed = df_feed[df_feed["kategori_pengumuman"] == "Prospek Baru (Izin Usaha Baru)"]
        elif selected_ojk_chip == chip_up:
            df_feed = df_feed[df_feed["kategori_pengumuman"] == "Update Entitas (Rebranding)"]

        if q_ojk.strip():
            kw = q_ojk.strip()
            df_feed = df_feed[
                df_feed["judul"].fillna("").str.contains(kw, case=False, regex=False)
                | df_feed["isi_teks"].fillna("").str.contains(kw, case=False, regex=False)
            ]

        if df_feed.empty:
            st.info("Tidak ada pengumuman OJK yang sesuai dengan filter saat ini.")
        else:
            feed_display = pd.DataFrame(
                {
                    "Tanggal": df_feed["tanggal_rilis"].apply(lambda d: _fmt_date_id(d, include_year=True)),
                    "Status": df_feed["kategori_pengumuman"].map(KATEGORI_OJK_BADGE).fillna("⚪ Lainnya"),
                    "Judul Pengumuman": df_feed["judul"],
                    "Link": df_feed["url_efektif"],
                }
            )
            st.dataframe(
                feed_display,
                hide_index=True,
                width="stretch",
                height=350,
                column_config={
                    "Tanggal": st.column_config.TextColumn("Tanggal", width="small"),
                    "Status": st.column_config.TextColumn("Status", width="small"),
                    "Judul Pengumuman": st.column_config.TextColumn("Judul Pengumuman", width="large"),
                    "Link": st.column_config.LinkColumn("Dokumen", display_text="Buka ↗", width="small"),
                },
            )

    with mid_right:
        hdr_l, hdr_r = st.columns([1.28, 1.0], vertical_alignment="center")
        with hdr_l:
            st.subheader(f"📜 {len(df_r_filt)} Rancangan Aturan OJK")
        with hdr_r:
            ai_reg_clicked = st.button(
                "✨ AI Ringkasan Regulasi",
                type="primary",
                width="stretch",
                help="Merangkum rancangan aturan OJK, peringatan risiko, dan aksi bursa secara dinamis sesuai 4 filter yang sedang aktif di atas.",
                key="reg_btn_ai_summary",
            )

        if df_r_filt.empty:
            st.info("Tidak ada rancangan aturan OJK untuk filter aktif.")
        else:
            reg_counts = (
                df_r_filt.groupby(["satker_label", "target_industri"], as_index=False)
                .size()
                .rename(columns={"size": "jumlah"})
                .sort_values("jumlah", ascending=True)
            )
            fig_reg = px.bar(
                reg_counts,
                x="jumlah",
                y="satker_label",
                orientation="h",
                text="jumlah",
                custom_data=["target_industri"],
                color="jumlah",
                color_continuous_scale=["#0ea5e9", "#37f3ff"],
            )
            fig_reg.update_traces(
                textposition="outside",
                cliponaxis=False,
                hovertemplate=(
                    "<b>%{y}</b><br>"
                    "Cakupan Industri: %{customdata[0]}<br>"
                    "Jumlah Rancangan: %{x} dokumen<extra></extra>"
                ),
            )
            _apply_dark_plotly_style(fig_reg, title="Rancangan Aturan per Bidang Industri")
            fig_reg.update_layout(
                xaxis_title="Jumlah Rancangan",
                yaxis_title="",
                coloraxis_showscale=False,
                height=295,
                xaxis=dict(dtick=2),
            )
            st.plotly_chart(fig_reg, width="stretch", key="reg_bar_satker")

            latest_regs = df_r_filt.head(2)
            if not latest_regs.empty:
                latest_dt_str = _fmt_date_id(latest_regs.iloc[0]["tanggal_rilis"], include_year=False)
                snippets = [
                    f"{str(r['judul'])[:46].rstrip()}… ({r['satker']})"
                    if len(str(r["judul"])) > 46
                    else f"{r['judul']} ({r['satker']})"
                    for _, r in latest_regs.iterrows()
                ]
                st.caption(f"*Terbaru ({latest_dt_str}): {' • '.join(snippets)}*")

            with st.expander(f"📄 Lihat Daftar & Tautan Rancangan Aturan ({len(df_r_filt)} Dokumen)"):
                reg_table = pd.DataFrame(
                    {
                        "Tanggal": df_r_filt["tanggal_rilis"].apply(lambda d: _fmt_date_id(d, include_year=True)),
                        "Bidang Industri": df_r_filt["satker_label"],
                        "Judul Rancangan": df_r_filt["judul"],
                        "Link": df_r_filt["url_efektif"],
                    }
                )
                st.dataframe(
                    reg_table,
                    hide_index=True,
                    width="stretch",
                    height=240,
                    column_config={
                        "Link": st.column_config.LinkColumn("Dokumen", display_text="Buka ↗", width="small"),
                    },
                )

    # Trigger popup AI Ringkasan Dampak Regulasi
    if ai_reg_clicked:
        reg_by_satker = (
            "\n".join(
                f"- {r['satker_label']} ({r['target_industri']}): {r['jumlah']} rancangan"
                for _, r in df_r_filt.groupby(["satker_label", "target_industri"], as_index=False)
                .size()
                .rename(columns={"size": "jumlah"})
                .sort_values("jumlah", ascending=False)
                .iterrows()
            )
            if not df_r_filt.empty
            else "- Tidak ada data rancangan aturan."
        )
        sample_reg_titles = (
            "\n".join(
                f"- [{_fmt_date_id(r['tanggal_rilis'])} | {r['satker_label']}] {r['judul']}"
                for _, r in df_r_filt.head(12).iterrows()
            )
            if not df_r_filt.empty
            else "- Tidak ada judul rancangan."
        )
        sample_prospek = (
            "\n".join(
                f"- [{_fmt_date_id(r['tanggal_rilis'])}] {r['judul']}"
                for _, r in df_prospek.head(6).iterrows()
            )
            if not df_prospek.empty
            else "- Tidak ada izin usaha baru pada filter aktif."
        )
        sample_redflag = (
            "\n".join(
                f"- [{_fmt_date_id(r['tanggal_rilis'])}] {r['judul']}"
                for _, r in df_redflag.head(6).iterrows()
            )
            if not df_redflag.empty
            else "- Tidak ada peringatan sanksi/cabut izin OJK pada filter aktif."
        )

        df_eks_sehat = (
            df_ekspansi[df_ekspansi["financial_health_flag"] == "Sehat"]
            .drop_duplicates(subset=["kode_emiten"])
        )
        df_eks_risk = (
            df_ekspansi[
                df_ekspansi["financial_health_flag"].isin(
                    ["High Leverage (DER > 2)", "Defisiensi Modal (High Risk)"]
                )
            ]
            .drop_duplicates(subset=["kode_emiten"])
        )
        df_eks_nol = (
            df_ekspansi[df_ekspansi["financial_health_flag"].isna()]
            .drop_duplicates(subset=["kode_emiten"])
        )

        eks_sehat_txt = (
            ", ".join(
                f"{r['kode_emiten']} ({r['nama_perusahaan']})"
                for _, r in df_eks_sehat.head(10).iterrows()
            )
            if not df_eks_sehat.empty
            else "Tidak ada pada filter aktif"
        )
        eks_risk_txt = (
            ", ".join(
                f"{r['kode_emiten']} ({r['nama_perusahaan']} — "
                f"{'Modal Minus' if 'Defisiensi' in str(r['financial_health_flag']) else 'Utang Tinggi'})"
                for _, r in df_eks_risk.head(10).iterrows()
            )
            if not df_eks_risk.empty
            else "Tidak ada pada filter aktif"
        )
        eks_nol_txt = (
            ", ".join(df_eks_nol["kode_emiten"].dropna().astype(str).tolist()[:10])
            if not df_eks_nol.empty
            else "Tidak ada"
        )
        sample_delist = (
            ", ".join(df_delist["kode_emiten"].dropna().astype(str).unique().tolist()[:12])
            if not df_delist.empty
            else "Tidak ada"
        )

        ai_cache_key = (
            f"reg_ai_brief_v3|{selected_rentang}|{selected_kat_ojk}|{selected_satker}|{selected_sinyal}"
        )
        prompt = f"""Kamu adalah Senior Regulatory Intelligence & B2B Risk Strategist di PLN Icon Plus.
Susun ringkasan dampak aturan OJK dan radar peluang/risiko bisnis yang ringkas, padat, dan langsung dipahami pembaca non-finansial. Gunakan HANYA angka & nama perusahaan dari data di bawah.

ATURAN WAJIB:
1. Langsung masuk ke isi tanpa kalimat pembuka basa-basi. Target panjang total 220–280 kata agar nyaman dibaca cepat dalam 30 detik.
2. Gunakan Bahasa Indonesia bisnis yang ramah orang awam. Hindari singkatan teknis tanpa penjelasan (jangan sekadar menulis CBD, ToP, TKS, solvabilitas, atau LPHE—pakai bahasa praktis seperti "pembayaran di muka", "kesehatan keuangan", atau "laporan kepatuhan").
3. JANGAN gunakan tag HTML apa pun (seperti <br>) di dalam tabel Markdown.
4. BATAS CONTOH: Jangan mengabsen semua nama/kode perusahaan! Cukup sebutkan **3–4 contoh teratas** per poin lalu ringkas sisanya (misal: "seperti INET, CYBR, PJHB, dan 6 perusahaan sehat lainnya").
5. PEMISAHAN WAJIB KONDISI KEUANGAN: Di bagian Prioritas Akuisisi Prospek, HANYA rekomendasikan perusahaan ekspansi IDX yang berstatus **Sehat** (yang belum ada data keuangannya cukup disebut singkat perlu verifikasi awal). JANGAN pernah memasukkan perusahaan **Utang Tinggi / Modal Minus** ke prospek aman—wajib masuk bagian Peringatan Risiko!

KONTEKS FILTER:
- Rentang: {selected_rentang} | Kategori OJK: {KATEGORI_OJK_DISPLAY.get(selected_kat_ojk, selected_kat_ojk)} | Bidang Industri: {selected_satker} | Sinyal Bursa: {SINYAL_FRIENDLY_LABEL.get(selected_sinyal, selected_sinyal)}

RINGKASAN KPI:
- Prospek Baru OJK (Izin Usaha Baru): {len(df_prospek)} perusahaan
- Peringatan OJK (Sanksi / Cabut Izin / Tutup): {len(df_redflag)} dokumen
- Sinyal Ekspansi Bursa (Galang Dana): {len(df_ekspansi)} aksi (Warrant {cnt_warrant}, Rights Issue {cnt_rights}, Obligasi Konversi {cnt_mcb})
- Risiko Keluar Bursa (Delisting): {len(df_delist)} aksi ({cnt_delist_full} Keluar Bursa, {cnt_delist_part} Sebagian) — contoh kode: {sample_delist}

PERUSAHAAN EKSPANSI BURSA DIPISAH BERDASARKAN STATUS KEUANGAN:
- Kondisi SEHAT ({len(df_eks_sehat)} perusahaan, aman diprioritaskan): {eks_sehat_txt}
- Kondisi BERISIKO ({len(df_eks_risk)} perusahaan, Utang Tinggi / Modal Minus — WAJIB masuk peringatan risiko): {eks_risk_txt}
- Belum ada data laporan keuangan ({len(df_eks_nol)} perusahaan, perlu verifikasi awal): {eks_nol_txt}

DISTRIBUSI RANCANGAN ATURAN OJK ({len(df_r_filt)} DOKUMEN):
{reg_by_satker}

CONTOH JUDUL RANCANGAN ATURAN TERBARU:
{sample_reg_titles}

CONTOH PROSPEK BARU OJK (IZIN USAHA BARU):
{sample_prospek}

CONTOH PERINGATAN OJK TERBARU:
{sample_redflag}

Susun output dalam PERSIS 4 bagian ringkas ini:
1. **Ringkasan Eksekutif:** Maksimal 2 kalimat merangkum arah aturan baru OJK serta keseimbangan peluang vs risiko saat ini.
2. **Peta Dampak Aturan & Peluang Solusi (Tabel Markdown):** Kolom `Bidang Industri | Fokus Aturan OJK | Peluang Solusi PLN Icon Plus` (3–4 baris padat, maksimal 1 kalimat singkat per sel).
3. **Prioritas Akuisisi Prospek:** 2–3 bullet singkat (1–2 kalimat per bullet) menyorot 3–4 contoh perusahaan baru berizin OJK & 3–4 contoh perusahaan ekspansi bursa berkondisi **Sehat** (plus 1 catatan singkat bagi yang belum ada data keuangannya).
4. **Peringatan Risiko & Kehati-hatian:** 3 bullet singkat (1–2 kalimat per bullet) menyorot maksimal 3–4 contoh teratas masing-masing untuk: (a) sanksi/cabut izin OJK, (b) perusahaan galang dana berstatus **Utang Tinggi / Modal Minus**, dan (c) risiko keluar bursa — beserta arahan pengamanan pembayaran yang praktis.
"""
        _popup_ai_regulatory_brief(ai_cache_key, prompt)

    st.divider()

    # ------------------------------------------------------------------------
    # 4. PANEL BAWAH: RADAR AKSI PERUSAHAAN DI BURSA (IDX)
    # ------------------------------------------------------------------------
    st.subheader(f"📊 Radar Aksi Perusahaan di Bursa ({len(df_ca_filt)} Aksi Tercatat)")

    if df_ca_filt.empty:
        st.info("Tidak ada data aksi perusahaan di bursa untuk filter aktif.")
        return

    tindakan_counts = df_ca_filt["jenis_tindakan"].value_counts()
    chip_options = [f"Semua ({len(df_ca_filt)})"]
    chip_to_tindakan: dict[str, str | None] = {chip_options[0]: None}

    for tindakan_raw, cnt in tindakan_counts.items():
        short_lbl = TINDAKAN_SHORT.get(str(tindakan_raw), str(tindakan_raw))
        chip_txt = f"{short_lbl}: {int(cnt)}"
        chip_options.append(chip_txt)
        chip_to_tindakan[chip_txt] = str(tindakan_raw)

    selected_tindakan_chip = st.segmented_control(
        "Filter Jenis Aksi",
        options=chip_options,
        default=chip_options[0],
        label_visibility="collapsed",
        key="reg_ca_tindakan_chip",
    )
    if not selected_tindakan_chip or selected_tindakan_chip not in chip_to_tindakan:
        selected_tindakan_chip = chip_options[0]

    target_tindakan = chip_to_tindakan[selected_tindakan_chip]
    df_ca_view = (
        df_ca_filt[df_ca_filt["jenis_tindakan"] == target_tindakan].copy()
        if target_tindakan
        else df_ca_filt.copy()
    )

    summary_rows = []
    kategori_order = [
        "Sinyal Ekspansi / Pendanaan",
        "Risiko Tinggi (Delisting)",
        "Aksi Likuiditas Pasar",
        "Lainnya",
    ]
    for kat in kategori_order:
        sub = df_ca_view[df_ca_view["kategori_sinyal"] == kat]
        if sub.empty:
            continue
        matched_emiten = int(sub.loc[sub["terhubung_lk"], "kode_emiten"].nunique())
        matched_rows = int(sub["terhubung_lk"].sum())
        total_aksi = int(len(sub))
        tindakan_list = ", ".join(
            f"{TINDAKAN_SHORT.get(k, k)} ({int(v)})"
            for k, v in sub["jenis_tindakan"].value_counts().items()
        )
        if kat == "Sinyal Ekspansi / Pendanaan":
            ket = (
                f"Prioritas peluang ekspansi; {matched_emiten} perusahaan sudah dilengkapi data Laporan Keuangan."
            )
        elif kat == "Risiko Tinggi (Delisting)":
            ket = (
                f"Perlu kewaspadaan tinggi; {total_aksi - matched_rows} dari {total_aksi} aksi "
                "belum memiliki data Laporan Keuangan terbaru."
            )
        elif kat == "Aksi Likuiditas Pasar":
            ket = (
                f"Aksi untuk mempermudah transaksi saham di bursa "
                f"({matched_emiten} perusahaan dilengkapi data Laporan Keuangan)."
            )
        else:
            ket = f"{matched_emiten} perusahaan dilengkapi data Laporan Keuangan."

        summary_rows.append(
            {
                "Rentang / Tgl": _fmt_date_range_compact(sub["tanggal_pencatatan"]),
                "Kategori Sinyal": SINYAL_FRIENDLY_LABEL.get(kat, kat),
                "Jenis Aksi": tindakan_list,
                "Jumlah": f"{total_aksi} aksi",
                "Catatan Kondisi": ket,
            }
        )

    if summary_rows:
        st.dataframe(
            pd.DataFrame(summary_rows),
            hide_index=True,
            width="stretch",
            height=min(185, 42 + 36 * len(summary_rows)),
        )

    with st.expander(
        f"🔍 Lihat Detail Perusahaan & Aksi Bursa ({len(df_ca_view)} Baris)",
        expanded=False,
    ):
        c_ca_search, c_ca_toggle = st.columns([2.1, 1.0], vertical_alignment="center")
        with c_ca_search:
            q_ca = st.text_input(
                "Cari Kode / Nama Perusahaan",
                placeholder="🔍 Cari kode atau nama perusahaan (mis. INET, PYFA, WSBP...)",
                label_visibility="collapsed",
                key="reg_ca_search",
            )
        with c_ca_toggle:
            only_matched = st.toggle(
                "Hanya yang punya Laporan Keuangan",
                value=False,
                key="reg_ca_only_matched",
            )

        df_ca_detail = df_ca_view.copy()
        if only_matched:
            df_ca_detail = df_ca_detail[df_ca_detail["terhubung_lk"]]
        if q_ca.strip():
            kw_ca = q_ca.strip()
            df_ca_detail = df_ca_detail[
                df_ca_detail["kode_emiten"].fillna("").str.contains(kw_ca, case=False, regex=False)
                | df_ca_detail["nama_perusahaan"].fillna("").str.contains(kw_ca, case=False, regex=False)
                | df_ca_detail["jenis_tindakan"].fillna("").str.contains(kw_ca, case=False, regex=False)
            ]

        df_ca_detail = df_ca_detail.sort_values(
            by=["terhubung_lk", "tanggal_pencatatan"],
            ascending=[False, False],
            na_position="last",
        )

        detail_display = pd.DataFrame(
            {
                "Tanggal": df_ca_detail["tanggal_pencatatan"].apply(
                    lambda d: _fmt_date_id(d, include_year=True)
                ),
                "Kode": df_ca_detail["kode_emiten"],
                "Nama Perusahaan": df_ca_detail["nama_perusahaan"].fillna("—"),
                "Sektor": df_ca_detail["sektor_nama"].fillna("—"),
                "Kategori Sinyal": df_ca_detail["kategori_sinyal"].map(SINYAL_FRIENDLY_LABEL).fillna(
                    df_ca_detail["kategori_sinyal"]
                ),
                "Jenis Aksi": df_ca_detail["jenis_tindakan"].map(TINDAKAN_SHORT).fillna(
                    df_ca_detail["jenis_tindakan"]
                ),
                "Jumlah Saham": df_ca_detail["jumlah_saham"],
                "Status Keuangan": df_ca_detail["financial_health_flag"]
                .map(HEALTH_BADGE_MAP)
                .fillna("⚪ Data Keuangan Belum Tersedia"),
                "Laporan Keuangan": df_ca_detail["link_sumber"],
            }
        )

        st.dataframe(
            detail_display,
            hide_index=True,
            width="stretch",
            height=340,
            column_config={
                "Jumlah Saham": st.column_config.NumberColumn("Jumlah Saham", format="%,.0f"),
                "Status Keuangan": st.column_config.TextColumn(
                    "Status Keuangan",
                    help="Sehat: utang terkendali | Utang Tinggi: total utang > 2x modal (DER > 2) | Modal Minus: utang melebihi aset (Ekuitas ≤ 0).",
                ),
                "Laporan Keuangan": st.column_config.LinkColumn("Laporan Keuangan", display_text="Buka ↗"),
            },
        )