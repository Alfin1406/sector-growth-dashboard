import pandas as pd
import plotly.express as px
import streamlit as st

from utils.ai import generate_ai_summary
from utils.db import fetch_cached_dataframe
from utils.ui import (
    apply_plotly_theme,
    is_light_mode,
    render_kpi_card,
    render_page_header,
)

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


def _apply_chart_style(fig, title: str = "") -> None:
    apply_plotly_theme(fig, title=title)
    fig.update_layout(
        margin=dict(l=12, r=36, t=38 if title else 12, b=12),
    )


# ============================================================================
# DATA LOADER
# ============================================================================
def _load_regulatory_data() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    df_ojk_p = fetch_cached_dataframe(OJK_PENGUMUMAN_SILVER_SQL).copy()
    df_ojk_r = fetch_cached_dataframe(OJK_REGULASI_SILVER_SQL).copy()
    df_ca = fetch_cached_dataframe(CORP_ACTION_SILVER_SQL).copy()

    if not df_ojk_p.empty:
        df_ojk_p["tanggal_rilis"] = pd.to_datetime(
            df_ojk_p["tanggal_rilis"], errors="coerce"
        )
        df_ojk_p["url_efektif"] = df_ojk_p.apply(_pick_url, axis=1)

    if not df_ojk_r.empty:
        df_ojk_r["tanggal_rilis"] = pd.to_datetime(
            df_ojk_r["tanggal_rilis"], errors="coerce"
        )
        df_ojk_r["satker_label"] = df_ojk_r["satker"].apply(_satker_display)
        df_ojk_r["url_efektif"] = df_ojk_r.apply(_pick_url, axis=1)

    if not df_ca.empty:
        df_ca["tanggal_pencatatan"] = pd.to_datetime(
            df_ca["tanggal_pencatatan"], errors="coerce"
        )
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
        with st.spinner(
            "Menganalisis dampak Rancangan Aturan OJK, Peringatan Risiko, & Aksi Bursa..."
        ):
            try:
                raw_text = generate_ai_summary(prompt)
                st.session_state[cache_key] = (
                    raw_text.replace("<br>", "; ")
                    .replace("<br/>", "; ")
                    .replace("<br />", "; ")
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
            st.caption(
                "✅ Menampilkan hasil tersimpan pada sesi ini (hemat kuota token AI)."
            )
        else:
            st.caption(
                "✨ Ringkasan baru dihasilkan dari data filter yang sedang aktif."
            )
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
    render_page_header(
        "🛡️ Regulatory & Risk Radar",
        "Radar perusahaan baru berizin OJK, peringatan sanksi/pencabutan izin, arah aturan baru, "
        "serta sinyal ekspansi dan risiko keluar bursa.",
        tags=["OJK Pengumuman", "Rancangan Regulasi OJK", "Aksi Bursa IDX"],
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
                    f"Semua ({len(df_p_time)})"
                    if x == "Semua"
                    else KATEGORI_OJK_DISPLAY.get(x, x)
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
                format_func=lambda x: (
                    "Semua" if x == "Semua" else SINYAL_FRIENDLY_LABEL.get(x, x)
                ),
                help="Saring aksi korporasi perusahaan terbuka di bursa: penggalangan dana ekspansi, risiko keluar bursa, atau pemecahan saham.",
                key="reg_filter_sinyal",
            )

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
    df_prospek = df_p_filt[
        df_p_filt["kategori_pengumuman"] == "Prospek Baru (Izin Usaha Baru)"
    ]
    df_redflag = df_p_filt[
        df_p_filt["kategori_pengumuman"] == "Red Flag (Sanksi / Cabut Izin / Tutup)"
    ]
    df_update = df_p_filt[
        df_p_filt["kategori_pengumuman"] == "Update Entitas (Rebranding)"
    ]

    df_ekspansi = df_ca_filt[
        df_ca_filt["kategori_sinyal"] == "Sinyal Ekspansi / Pendanaan"
    ]
    df_delist = df_ca_filt[df_ca_filt["kategori_sinyal"] == "Risiko Tinggi (Delisting)"]

    cnt_warrant = (
        int((df_ekspansi["jenis_tindakan"] == "Warrant").sum())
        if not df_ekspansi.empty
        else 0
    )
    cnt_rights = (
        int(
            df_ekspansi["jenis_tindakan"]
            .isin(["Preemptive Rights", "Non-Preemptive Rights"])
            .sum()
        )
        if not df_ekspansi.empty
        else 0
    )
    cnt_mcb = (
        int((df_ekspansi["jenis_tindakan"] == "Mandatory Convertible Bond").sum())
        if not df_ekspansi.empty
        else 0
    )

    cnt_delist_full = (
        int((df_delist["jenis_tindakan"] == "Delisting").sum())
        if not df_delist.empty
        else 0
    )
    cnt_delist_part = (
        int((df_delist["jenis_tindakan"] == "Partial Delisting").sum())
        if not df_delist.empty
        else 0
    )

    prospek_period = (
        _fmt_month_range(df_prospek["tanggal_rilis"]) if not df_prospek.empty else "-"
    )

    k1, k2, k3, k4 = st.columns(4, gap="medium")
    with k1:
        render_kpi_card(
            "Prospek Baru OJK",
            f"{len(df_prospek):,} Perusahaan",
            f"Izin Usaha Baru ({prospek_period})",
            accent="green" if len(df_prospek) > 0 else "slate",
            tooltip="Perusahaan yang baru memperoleh izin usaha atau pengesahan dari OJK, potensial membutuhkan infrastruktur jaringan dan IT awal.",
        )
    with k2:
        render_kpi_card(
            "Peringatan OJK (Red Flag)",
            f"{len(df_redflag):,} Dokumen",
            (
                "Sanksi / Cabut Izin / Tutup"
                if len(df_redflag) > 0
                else "Tidak Ada Peringatan"
            ),
            accent="red" if len(df_redflag) > 0 else "green",
            tooltip="Pengumuman resmi OJK terkait sanksi administratif, perintah tindakan tertentu, pembubaran, atau pencabutan izin usaha.",
        )
    with k3:
        render_kpi_card(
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
        render_kpi_card(
            "Keluar Bursa (Delisting)",
            f"{len(df_delist):,} Aksi",
            (
                f"{cnt_delist_full} Penuh · {cnt_delist_part} Sebagian"
                if len(df_delist) > 0
                else "Tidak Ada Delisting"
            ),
            accent="red" if len(df_delist) > 0 else "green",
            tooltip=(
                "Penghapusan pencatatan saham/efek perusahaan dari Bursa Efek Indonesia (BEI). "
                "Penuh (Delisting) = keluar seluruhnya dari bursa; Sebagian (Partial Delisting) = penghapusan sebagian saham tercatat."
            ),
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

        selected_ojk_chip = st.segmented_control(
            "Tag Pengumuman",
            options=[chip_all, chip_rf, chip_pr, chip_up],
            default=chip_all,
            label_visibility="collapsed",
            width="stretch",
            key="reg_ojk_chip",
        )
        if not selected_ojk_chip:
            selected_ojk_chip = chip_all

        q_ojk = st.text_input(
            "Cari Pengumuman OJK",
            placeholder="🔍 Cari nama perusahaan / kata kunci...",
            label_visibility="collapsed",
            key="reg_ojk_search",
        )

        df_feed = df_p_filt.copy()
        if selected_ojk_chip == chip_rf:
            df_feed = df_feed[
                df_feed["kategori_pengumuman"]
                == "Red Flag (Sanksi / Cabut Izin / Tutup)"
            ]
        elif selected_ojk_chip == chip_pr:
            df_feed = df_feed[
                df_feed["kategori_pengumuman"] == "Prospek Baru (Izin Usaha Baru)"
            ]
        elif selected_ojk_chip == chip_up:
            df_feed = df_feed[
                df_feed["kategori_pengumuman"] == "Update Entitas (Rebranding)"
            ]

        if q_ojk.strip():
            kw = q_ojk.strip()
            df_feed = df_feed[
                df_feed["judul"].fillna("").str.contains(kw, case=False, regex=False)
                | df_feed["isi_teks"]
                .fillna("")
                .str.contains(kw, case=False, regex=False)
            ]

        if df_feed.empty:
            st.info("Tidak ada pengumuman OJK yang sesuai dengan filter saat ini.")
        else:
            feed_display = pd.DataFrame(
                {
                    "Tanggal": df_feed["tanggal_rilis"].apply(
                        lambda d: _fmt_date_id(d, include_year=True)
                    ),
                    "Status": df_feed["kategori_pengumuman"]
                    .map(KATEGORI_OJK_BADGE)
                    .fillna("⚪ Lainnya"),
                    "Judul Pengumuman": df_feed["judul"],
                    "Link": df_feed["url_efektif"],
                }
            )
            st.dataframe(
                feed_display,
                use_container_width=True,
                hide_index=True,
                column_config={
                    "Tanggal": st.column_config.TextColumn("Tanggal", width=85),
                    "Status": st.column_config.TextColumn("Status", width=95),
                    "Judul Pengumuman": st.column_config.TextColumn(
                        "Judul Pengumuman", width="medium"
                    ),
                    "Link": st.column_config.LinkColumn(
                        "Dokumen", display_text="Buka ↗", width=70
                    ),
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
            bar_scale = (
                ["#0ea5e9", "#0284c7"] if is_light_mode() else ["#0ea5e9", "#37f3ff"]
            )
            font_color = "#342f2a" if is_light_mode() else "#ecf7ff"
            max_val = max(int(reg_counts["jumlah"].max()), 1)
            x_dtick = 2 if max_val >= 6 else 1

            fig_reg = px.bar(
                reg_counts,
                x="jumlah",
                y="satker_label",
                orientation="h",
                text="jumlah",
                custom_data=["target_industri"],
                color="jumlah",
                color_continuous_scale=bar_scale,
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
            _apply_chart_style(fig_reg, title="")
            fig_reg.update_layout(
                title=dict(
                    text="Rancangan Aturan per Bidang Industri",
                    x=0.04,
                    y=0.94,
                    xanchor="left",
                    yanchor="top",
                    xref="container",
                    yref="container",
                    font=dict(color=font_color, size=15),
                ),
                xaxis_title="",
                yaxis_title="",
                coloraxis_showscale=False,
                height=360,
                margin=dict(l=20, r=36, t=60, b=62),
                xaxis=dict(dtick=x_dtick, range=[0, max_val * 1.14]),
                annotations=[
                    dict(
                        text="Jumlah Rancangan",
                        xref="x",
                        yref="paper",
                        x=max_val / 2,
                        y=-0.18,
                        xanchor="center",
                        yanchor="top",
                        showarrow=False,
                        font=dict(size=13, color=font_color),
                    )
                ],
            )
            st.plotly_chart(fig_reg, width="stretch", key="reg_bar_satker")

            latest_regs = df_r_filt.head(2)
            if not latest_regs.empty:
                latest_dt_str = _fmt_date_id(
                    latest_regs.iloc[0]["tanggal_rilis"], include_year=False
                )
                snippets = [
                    (
                        f"{str(r['judul'])[:46].rstrip()}… ({r['satker']})"
                        if len(str(r["judul"])) > 46
                        else f"{r['judul']} ({r['satker']})"
                    )
                    for _, r in latest_regs.iterrows()
                ]
                st.caption(f"*Terbaru ({latest_dt_str}): {' • '.join(snippets)}*")

    # Daftar & Tautan Rancangan Aturan OJK dipindahkan ke baris penuh (full-width)
    # agar judul peraturan yang panjang mudah dibaca tanpa terpotong.
    if not df_r_filt.empty:
        with st.container(border=True):
            r_hdr, r_search = st.columns([1.4, 1.0], vertical_alignment="center")
            with r_hdr:
                st.markdown(
                    f"**📄 Daftar & Tautan Rancangan Aturan OJK ({len(df_r_filt)} Dokumen)**"
                )
            with r_search:
                q_reg = st.text_input(
                    "Cari Rancangan Aturan OJK",
                    placeholder="🔍 Cari judul, bidang industri, atau kata kunci...",
                    label_visibility="collapsed",
                    key="reg_rancangan_search",
                )

            df_r_table = df_r_filt.copy()
            if q_reg.strip():
                kw_r = q_reg.strip()
                df_r_table = df_r_table[
                    df_r_table["judul"]
                    .fillna("")
                    .str.contains(kw_r, case=False, regex=False)
                    | df_r_table["satker_label"]
                    .fillna("")
                    .str.contains(kw_r, case=False, regex=False)
                    | df_r_table["isi_teks"]
                    .fillna("")
                    .str.contains(kw_r, case=False, regex=False)
                ]

            if df_r_table.empty:
                st.info(
                    "Tidak ada rancangan aturan OJK yang sesuai dengan kata kunci pencarian."
                )
            else:
                reg_table = pd.DataFrame(
                    {
                        "Tanggal": df_r_table["tanggal_rilis"].apply(
                            lambda d: _fmt_date_id(d, include_year=True)
                        ),
                        "Bidang Industri": df_r_table["satker_label"],
                        "Judul Rancangan": df_r_table["judul"],
                        "Link": df_r_table["url_efektif"],
                    }
                )
                st.dataframe(
                    reg_table,
                    hide_index=True,
                    width="stretch",
                    height=320,
                    column_config={
                        "Tanggal": st.column_config.TextColumn(
                            "Tanggal", width="small"
                        ),
                        "Bidang Industri": st.column_config.TextColumn(
                            "Bidang Industri", width="medium"
                        ),
                        "Judul Rancangan": st.column_config.TextColumn(
                            "Judul Rancangan", width="large"
                        ),
                        "Link": st.column_config.LinkColumn(
                            "Dokumen", display_text="Buka ↗", width="small"
                        ),
                    },
                )

    if ai_reg_clicked:
        reg_by_satker = (
            "\n".join(
                f"- {r['satker_label']} ({r['target_industri']}): {r['jumlah']} rancangan"
                for _, r in df_r_filt.groupby(
                    ["satker_label", "target_industri"], as_index=False
                )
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

        df_eks_sehat = df_ekspansi[
            df_ekspansi["financial_health_flag"] == "Sehat"
        ].drop_duplicates(subset=["kode_emiten"])
        df_eks_risk = df_ekspansi[
            df_ekspansi["financial_health_flag"].isin(
                ["High Leverage (DER > 2)", "Defisiensi Modal (High Risk)"]
            )
        ].drop_duplicates(subset=["kode_emiten"])
        df_eks_nol = df_ekspansi[
            df_ekspansi["financial_health_flag"].isna()
        ].drop_duplicates(subset=["kode_emiten"])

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
            ", ".join(
                df_delist["kode_emiten"].dropna().astype(str).unique().tolist()[:12]
            )
            if not df_delist.empty
            else "Tidak ada"
        )

        ai_cache_key = f"reg_ai_brief_v3|{selected_rentang}|{selected_kat_ojk}|{selected_satker}|{selected_sinyal}"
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
    # 4. PANEL BAWAH: RADAR AKSI PERUSAHAAN DI BURSA (IDX) — 1 TABEL TERPADU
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

    with st.container(border=True):
        c_ca_search, c_ca_toggle = st.columns([2.1, 1.0], vertical_alignment="center")
        with c_ca_search:
            q_ca = st.text_input(
                "Cari Kode / Nama Perusahaan",
                placeholder="🔍 Cari kode, nama perusahaan, sektor, atau jenis aksi (mis. INET, PYFA, WSBP...)",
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
                df_ca_detail["kode_emiten"]
                .fillna("")
                .str.contains(kw_ca, case=False, regex=False)
                | df_ca_detail["nama_perusahaan"]
                .fillna("")
                .str.contains(kw_ca, case=False, regex=False)
                | df_ca_detail["sektor_nama"]
                .fillna("")
                .str.contains(kw_ca, case=False, regex=False)
                | df_ca_detail["jenis_tindakan"]
                .fillna("")
                .str.contains(kw_ca, case=False, regex=False)
            ]

        df_ca_detail = df_ca_detail.sort_values(
            by=["terhubung_lk", "tanggal_pencatatan"],
            ascending=[False, False],
            na_position="last",
        )

        matched_emiten = int(
            df_ca_detail.loc[df_ca_detail["terhubung_lk"], "kode_emiten"].nunique()
        )
        rentang_str = _fmt_date_range_compact(df_ca_detail["tanggal_pencatatan"])
        st.caption(
            f"Menampilkan **{len(df_ca_detail)} aksi** ({rentang_str}) · "
            f"**{matched_emiten} perusahaan** sudah terhubung dengan data Laporan Keuangan IDX."
        )

        if df_ca_detail.empty:
            st.info(
                "Tidak ada aksi perusahaan yang cocok dengan pencarian/filter saat ini."
            )
        else:
            detail_display = pd.DataFrame(
                {
                    "Tanggal": df_ca_detail["tanggal_pencatatan"].apply(
                        lambda d: _fmt_date_id(d, include_year=True)
                    ),
                    "Kode": df_ca_detail["kode_emiten"],
                    "Nama Perusahaan": df_ca_detail["nama_perusahaan"].fillna("—"),
                    "Sektor": df_ca_detail["sektor_nama"].fillna("—"),
                    "Kategori Sinyal": df_ca_detail["kategori_sinyal"]
                    .map(SINYAL_FRIENDLY_LABEL)
                    .fillna(df_ca_detail["kategori_sinyal"]),
                    "Jenis Aksi": df_ca_detail["jenis_tindakan"]
                    .map(TINDAKAN_SHORT)
                    .fillna(df_ca_detail["jenis_tindakan"]),
                    "Jumlah Saham": df_ca_detail["jumlah_saham"],
                    "Status Keuangan": df_ca_detail["financial_health_flag"]
                    .map(HEALTH_BADGE_MAP)
                    .fillna("⚪ Data Keuangan Belum Tersedia"),
                    "Laporan Keuangan": df_ca_detail["link_sumber"],
                }
            )

            st.dataframe(
                detail_display,
                use_container_width=True,
                hide_index=True,
                column_config={
                    "Tanggal": st.column_config.TextColumn("Tgl", width=80),
                    "Kode": st.column_config.TextColumn("Kode", width=60),
                    "Nama Perusahaan": st.column_config.TextColumn(
                        "Perusahaan", width=180
                    ),
                    "Sektor": st.column_config.TextColumn("Sektor", width=115),
                    "Kategori Sinyal": st.column_config.TextColumn("Sinyal", width=155),
                    "Jenis Aksi": st.column_config.TextColumn("Aksi", width=105),
                    "Jumlah Saham": st.column_config.NumberColumn(
                        "Jml Saham", width=105
                    ),
                    "Status Keuangan": st.column_config.TextColumn("Status", width=105),
                    "Laporan Keuangan": st.column_config.LinkColumn(
                        "Laporan", display_text="Buka ↗", width=70
                    ),
                },
            )

        st.caption(
            "**Kriteria Status Keuangan (berdasarkan Neraca IDX):** "
            "🟢 **Sehat** = modal positif & total utang ≤ 2x modal (DER ≤ 2,0) · "
            "🟡 **Utang Tinggi** = total utang > 2x modal (DER > 2,0) · "
            "🔴 **Modal Minus** = total utang melebihi aset (Ekuitas ≤ 0)."
        )
