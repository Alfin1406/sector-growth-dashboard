import re
from html import escape

import pandas as pd
import plotly.express as px
import streamlit as st

from utils.ai import generate_ai_summary
from utils.db import fetch_cached_dataframe
from utils.ui import render_page_header

AI_NEWS_MODEL = "gemini-3.5-flash-lite"


# ============================================================================
# DIALOG AI — SUB-TAB 1 (OVERVIEW BERITA)
# ============================================================================
@st.dialog("✨ Laporan Eksekutif AI")
def _popup_laporan_ai(dataframe: pd.DataFrame, fokus: str) -> None:
    cache_key = f"news_laporan_ai_{fokus}"

    if cache_key in st.session_state:
        st.info(f"Menampilkan laporan tersimpan dari ranah {fokus}...")
        st.write(st.session_state[cache_key])
        st.caption("✅ Menggunakan hasil cache (menghemat token API).")
        return

    st.info(f"Menganalisis {len(dataframe)} berita terbaru dari ranah {fokus}...")
    teks_berita = "".join(
        f"- {row['judul']}: {str(row.get('ringkasan', ''))}\n"
        for _, row in dataframe.iterrows()
    )

    prompt = (
        f"Kamu adalah Analis Bisnis Senior PLN Icon Plus.\n"
        f"Buat Laporan Eksekutif singkat dari ringkasan berita 14 HARI TERAKHIR di sektor: {fokus}.\n"
        f"Berita:\n{teks_berita}\n"
        f"Format 2 poin:\n"
        f"1. Tren AI & Data Terkini (2 kalimat)\n"
        f"2. Rekomendasi Peluang Bisnis (bullet points)."
    )

    try:
        hasil_teks = generate_ai_summary(prompt, model=AI_NEWS_MODEL)
        st.session_state[cache_key] = hasil_teks
        st.write(hasil_teks)
    except Exception as exc:
        st.error(f"Gagal menghasilkan laporan: {exc}")


# ============================================================================
# SUB-TAB 1: OVERVIEW & LAPORAN EKSEKUTIF AI
# ============================================================================
def _render_news_overview() -> None:
    overview_query = """
        SELECT
            source,
            article_count,
            latest_publication
        FROM (
            SELECT 'Digital Transformation & IT Enterprise'::text AS source, COUNT(*)::bigint AS article_count, MAX(published_at)::date AS latest_publication
            FROM public.atha_sector3_articles
            UNION ALL
            SELECT 'Data Center & Infrastruktur'::text AS source, COUNT(*)::bigint AS article_count, MAX(published_date)::date AS latest_publication
            FROM public.arza_data_center_news
            WHERE record_type = 'ARTICLE'
            UNION ALL
            SELECT 'AI & Data'::text AS source, COUNT(*)::bigint AS article_count, MAX(tanggal)::date AS latest_publication
            FROM public.alfin_berita_ai
        ) AS source_summary
        ORDER BY CASE source
            WHEN 'Digital Transformation & IT Enterprise' THEN 1
            WHEN 'Data Center & Infrastruktur' THEN 2
            WHEN 'AI & Data' THEN 3
            ELSE 4
        END
    """

    try:
        df_kpi = fetch_cached_dataframe(overview_query)
    except Exception as exc:
        st.error(f"Gagal memuat ringkasan berita: {exc}")
        return

    st.subheader("Key Performance Indicators")
    col1, col2, col3 = st.columns(3)
    kpi_dict = dict(zip(df_kpi["source"], df_kpi["article_count"]))
    col1.metric("Digital Transformation & IT Enterprise", f"{kpi_dict.get('Digital Transformation & IT Enterprise', 0):,}")
    col2.metric("Data Center & Infrastruktur", f"{kpi_dict.get('Data Center & Infrastruktur', 0):,}")
    col3.metric("AI & Data", f"{kpi_dict.get('AI & Data', 0):,}")

    st.divider()

    # 1. Fitur AI Summary Dinamis
    st.subheader("🤖 Laporan Eksekutif AI (14 Hari Terakhir)")
    st.caption("Pilih sektor untuk mendapatkan ringkasan analitik AI dari berita terbaru.")

    opsi_sektor = {
        "Semua Tema": """
            SELECT title AS judul, insight_summary AS ringkasan FROM public.atha_sector3_articles WHERE published_at >= CURRENT_DATE - INTERVAL '14 days'
            UNION ALL
            SELECT title AS judul, summary AS ringkasan FROM public.arza_data_center_news WHERE record_type = 'ARTICLE' AND published_date >= CURRENT_DATE - INTERVAL '14 days'
            UNION ALL
            SELECT judul, ringkasan_ai AS ringkasan FROM public.alfin_berita_ai WHERE tanggal >= CURRENT_DATE - INTERVAL '14 days'
            LIMIT 30
        """,
        "Digital Transformation & IT Enterprise": (
            "SELECT title AS judul, insight_summary AS ringkasan FROM public.atha_sector3_articles "
            "WHERE published_at >= CURRENT_DATE - INTERVAL '14 days' ORDER BY published_at DESC LIMIT 15"
        ),
        "Data Center & Infrastruktur": (
            "SELECT title AS judul, summary AS ringkasan FROM public.arza_data_center_news "
            "WHERE record_type = 'ARTICLE' AND published_date >= CURRENT_DATE - INTERVAL '14 days' ORDER BY published_date DESC LIMIT 15"
        ),
        "AI & Data": (
            "SELECT judul, ringkasan_ai AS ringkasan FROM public.alfin_berita_ai "
            "WHERE tanggal >= CURRENT_DATE - INTERVAL '14 days' ORDER BY tanggal DESC LIMIT 15"
        ),
    }

    fokus_laporan = st.selectbox(
        "Pilih Fokus Tema untuk Laporan AI:",
        list(opsi_sektor.keys()),
        key="news_ov_fokus_ai",
    )

    if st.button("🤖 Generate Laporan AI", type="primary", key="news_ov_btn_ai"):
        df_ai = fetch_cached_dataframe(opsi_sektor[fokus_laporan])
        if df_ai.empty:
            st.warning("Tidak ada berita dalam 14 hari terakhir untuk tema ini.")
        else:
            _popup_laporan_ai(df_ai, fokus_laporan)

    st.divider()

    # 2. Grafik & Tabel Sumber Data
    st.subheader("Jumlah Artikel per Tema")
    fig = px.bar(
        df_kpi,
        x="source",
        y="article_count",
        text="article_count",
        labels={"source": "Tema Data", "article_count": "Jumlah Artikel"},
    )
    fig.update_traces(textposition="outside")
    fig.update_layout(
        xaxis_title="Tema Data",
        yaxis_title="Jumlah Artikel",
        yaxis_rangemode="tozero",
    )
    st.plotly_chart(fig, use_container_width=True, key="news_ov_bar_chart")
    st.caption("Perbandingan ini menunjukkan jumlah artikel per tema/tabel. Artikel yang sama mungkin tercatat di lebih dari satu sumber.")

    st.divider()

    st.subheader("Ringkasan Pengumpulan Data")
    display_df = df_kpi.copy()
    display_df["latest_publication"] = (
        pd.to_datetime(display_df["latest_publication"], errors="coerce")
        .dt.strftime("%Y-%m-%d")
        .fillna("Belum tersedia")
    )
    display_df = display_df.rename(
        columns={
            "source": "Tema Data",
            "article_count": "Jumlah Artikel",
            "latest_publication": "Publikasi Terbaru",
        }
    )
    st.dataframe(display_df, hide_index=True, use_container_width=True)
    st.caption("Ringkasan dimuat dari Neon DB dan diperbarui melalui cache setiap lima menit.")


# ============================================================================
# SUB-TAB 2: GROWTH TRENDS
# ============================================================================
def _render_growth_trends() -> None:
    st.caption("Tren publikasi artikel berdasarkan waktu.")

    col_res, col_src, col_opt = st.columns([1, 1, 1.5])
    with col_res:
        time_resolution = st.radio(
            "Resolusi Waktu",
            ["Bulanan", "Mingguan"],
            horizontal=True,
            key="news_gt_resolution",
        )
    with col_src:
        selected_source = st.selectbox(
            "Pilih Tema",
            [
                "Digital Transformation & IT Enterprise",
                "Data Center & Infrastruktur",
                "AI & Data",
            ],
            key="news_gt_source",
        )
    with col_opt:
        st.write("")
        st.write("")
        exclude_current = st.checkbox(
            "Sembunyikan periode berjalan (belum selesai)",
            value=False,
            help="Centang ini agar grafik tidak menukik tajam di akhir periode karena bulan/minggu yang belum genap.",
            key="news_gt_exclude_current",
        )

    sql_trunc = "month" if time_resolution == "Bulanan" else "week"

    queries = {
        "Digital Transformation & IT Enterprise": (
            f"SELECT date_trunc('{sql_trunc}', published_at)::date AS month, COUNT(*)::int AS total_articles "
            "FROM public.atha_sector3_articles WHERE published_at IS NOT NULL GROUP BY 1 ORDER BY 1"
        ),
        "Data Center & Infrastruktur": (
            f"SELECT date_trunc('{sql_trunc}', published_date)::date AS month, COUNT(*)::int AS total_articles "
            "FROM public.arza_data_center_news WHERE record_type = 'ARTICLE' AND published_date IS NOT NULL GROUP BY 1 ORDER BY 1"
        ),
        "AI & Data": (
            f"SELECT date_trunc('{sql_trunc}', tanggal)::date AS month, COUNT(*)::int AS total_articles "
            "FROM public.alfin_berita_ai WHERE tanggal IS NOT NULL GROUP BY 1 ORDER BY 1"
        ),
    }

    try:
        df = fetch_cached_dataframe(queries[selected_source])
    except Exception as exc:
        st.error(f"Gagal mengambil data: {exc}")
        return

    if df.empty:
        st.warning("Belum ada data publikasi untuk tema ini.")
        return

    df = df.copy()
    df["month"] = pd.to_datetime(df["month"])
    df["total_articles"] = pd.to_numeric(df["total_articles"])
    df = df.sort_values("month").reset_index(drop=True)

    if exclude_current and len(df) > 1:
        df = df.iloc[:-1]

    df["change_pct"] = df["total_articles"].pct_change(fill_method=None).mul(100)

    total_articles = int(df["total_articles"].sum())
    average_articles = df["total_articles"].mean()
    peak_row = df.loc[df["total_articles"].idxmax()]
    latest_row = df.iloc[-1]
    date_format = "%d %b %Y" if time_resolution == "Mingguan" else "%b %Y"

    col1, col2, col3, col4 = st.columns(4)
    col1.metric("Total Artikel", f"{total_articles:,}")
    col2.metric("Rata-rata / Periode", f"{average_articles:,.1f}")
    col3.metric(
        "Puncak Publikasi",
        peak_row["month"].strftime(date_format),
        help=f"{int(peak_row['total_articles']):,} artikel",
    )

    change_pct = latest_row["change_pct"]
    val_change = "N/A" if pd.isna(change_pct) else f"{change_pct:+.1f}%"
    col4.metric(
        f"Periode Terakhir ({latest_row['month'].strftime(date_format)})",
        f"{int(latest_row['total_articles']):,}",
        val_change,
    )

    st.divider()

    fig = px.line(
        df,
        x="month",
        y="total_articles",
        markers=True,
        title=f"Pergerakan Publikasi: {selected_source}",
    )
    fig.update_traces(line=dict(width=3), marker=dict(size=8))
    fig.update_layout(
        xaxis_title="Periode",
        yaxis_title="Jumlah Artikel",
        xaxis=dict(tickformat=date_format),
        hovermode="x unified",
    )
    st.plotly_chart(fig, use_container_width=True, key="news_gt_line_chart")

    with st.expander("Lihat Data Tabular & Unduh", expanded=False):
        display_df = df.copy()
        display_df["month"] = display_df["month"].dt.strftime(
            "%Y-%m-%d" if time_resolution == "Mingguan" else "%Y-%m"
        )
        display_df["change_pct"] = display_df["change_pct"].map(
            lambda x: "N/A" if pd.isna(x) else f"{x:+.1f}%"
        )
        display_df = display_df.rename(
            columns={
                "month": "Periode",
                "total_articles": "Jumlah Artikel",
                "change_pct": "Perubahan",
            }
        )
        st.dataframe(display_df, hide_index=True, use_container_width=True)

        csv = display_df.to_csv(index=False).encode("utf-8")
        file_name_clean = selected_source.split(" (")[0].replace(" ", "_").replace("&", "and").lower()
        st.download_button(
            label="📥 Unduh Data (CSV)",
            data=csv,
            file_name=f"trend_{file_name_clean}.csv",
            mime="text/csv",
            key="news_gt_download_csv",
        )


# ============================================================================
# SUB-TAB 3: SECTOR ANALYSIS
# ============================================================================
def _render_sector_analysis() -> None:
    queries = {
        "Digital Transformation & IT Enterprise": {
            "Topic": "SELECT COALESCE(topic, '(NULL)') AS category, COUNT(*)::int AS total FROM public.atha_sector3_articles WHERE published_at::date >= :start_date AND published_at::date <= :end_date GROUP BY topic ORDER BY total DESC",
            "Subtopic": "SELECT COALESCE(subtopic, '(NULL)') AS category, COUNT(*)::int AS total FROM public.atha_sector3_articles WHERE published_at::date >= :start_date AND published_at::date <= :end_date GROUP BY subtopic ORDER BY total DESC",
            "Industry": "SELECT COALESCE(industry, '(NULL)') AS category, COUNT(*)::int AS total FROM public.atha_sector3_articles WHERE published_at::date >= :start_date AND published_at::date <= :end_date GROUP BY industry ORDER BY total DESC",
            "Publisher": "SELECT COALESCE(source, '(NULL)') AS category, COUNT(*)::int AS total FROM public.atha_sector3_articles WHERE published_at::date >= :start_date AND published_at::date <= :end_date GROUP BY source ORDER BY total DESC",
            "Sunburst Hierarchy": "SELECT 'Digital Transformation & IT Enterprise' AS main_topic, COALESCE(topic, 'Uncategorized') AS category, COALESCE(subtopic, 'Unknown') AS subcategory, COUNT(*)::int AS total FROM public.atha_sector3_articles WHERE published_at::date >= :start_date AND published_at::date <= :end_date GROUP BY topic, subtopic",
        },
        "Data Center & Cloud": {
            "Sector": "SELECT COALESCE(sector, '(NULL)') AS category, COUNT(*)::int AS total FROM public.arza_data_center_news WHERE record_type = 'ARTICLE' AND published_date::date >= :start_date AND published_date::date <= :end_date GROUP BY sector ORDER BY total DESC",
            "Topic": "SELECT COALESCE(topic, '(NULL)') AS category, COUNT(*)::int AS total FROM public.arza_data_center_news WHERE record_type = 'ARTICLE' AND published_date::date >= :start_date AND published_date::date <= :end_date GROUP BY topic ORDER BY total DESC",
            "Subtopic": "SELECT COALESCE(subtopic, '(NULL)') AS category, COUNT(*)::int AS total FROM public.arza_data_center_news WHERE record_type = 'ARTICLE' AND published_date::date >= :start_date AND published_date::date <= :end_date GROUP BY subtopic ORDER BY total DESC",
            "Publisher": "SELECT COALESCE(source, '(NULL)') AS category, COUNT(*)::int AS total FROM public.arza_data_center_news WHERE record_type = 'ARTICLE' AND published_date::date >= :start_date AND published_date::date <= :end_date GROUP BY source ORDER BY total DESC",
            "Relevance": "SELECT COALESCE(relevance, '(NULL)') AS category, COUNT(*)::int AS total FROM public.arza_data_center_news WHERE record_type = 'ARTICLE' AND published_date::date >= :start_date AND published_date::date <= :end_date GROUP BY relevance ORDER BY total DESC",
            "Company Mentions": "SELECT COALESCE(company, '(NULL)') AS category, COUNT(*)::int AS total FROM public.arza_data_center_news WHERE record_type = 'ARTICLE' AND company IS NOT NULL AND company != '' AND published_date::date >= :start_date AND published_date::date <= :end_date GROUP BY company ORDER BY total DESC",
        },
        "AI & Data": {
            "Business Category": "SELECT COALESCE(kategori_bisnis, '(NULL)') AS category, COUNT(*)::int AS total FROM public.alfin_berita_ai WHERE tanggal::date >= :start_date AND tanggal::date <= :end_date GROUP BY kategori_bisnis ORDER BY total DESC",
            "Publisher": "SELECT COALESCE(sumber, '(NULL)') AS category, COUNT(*)::int AS total FROM public.alfin_berita_ai WHERE tanggal::date >= :start_date AND tanggal::date <= :end_date GROUP BY sumber ORDER BY total DESC",
            "Subtopic": "SELECT COALESCE(tech.value, '(NULL)') AS category, COUNT(*)::int AS total FROM public.alfin_berita_ai CROSS JOIN LATERAL unnest(teknologi_dibahas) AS tech(value) WHERE teknologi_dibahas IS NOT NULL AND tanggal::date >= :start_date AND tanggal::date <= :end_date GROUP BY tech.value ORDER BY total DESC",
        },
    }

    column_map = {
        "Digital Transformation & IT Enterprise": {"Subtopic": "subtopic"},
        "Data Center & Cloud": {"Subtopic": "subtopic"},
        "AI & Data": {"Subtopic": "teknologi_dibahas"},
    }

    col1, col2, col3 = st.columns([1, 1, 1])
    with col1:
        selected_source = st.selectbox("Pilih Tema", list(queries.keys()), key="news_sa_source")
    with col2:
        selected_dimension = st.selectbox(
            "Analisis berdasarkan",
            list(queries[selected_source].keys()),
            key="news_sa_dimension",
        )
    with col3:
        default_start = pd.to_datetime("2024-01-01").date()
        default_end = pd.to_datetime("today").date()
        rentang_tanggal = st.date_input(
            "Limit by Tanggal",
            value=(default_start, default_end),
            min_value=default_start,
            max_value=default_end,
            key="news_sa_date_range",
        )

    if len(rentang_tanggal) != 2:
        st.info("Pilih rentang awal dan akhir tanggal untuk memuat data.")
        return

    start_date, end_date = rentang_tanggal

    try:
        df = fetch_cached_dataframe(
            queries[selected_source][selected_dimension],
            params={"start_date": start_date, "end_date": end_date},
        )
    except Exception as exc:
        st.error(f"Gagal memuat data: {exc}")
        return

    if df.empty:
        st.warning("Tidak ada data untuk kombinasi ini pada rentang tanggal tersebut.")
        return

    st.divider()
    st.subheader(f"Analisis {selected_dimension} — {selected_source}")

    if selected_dimension == "Sunburst Hierarchy":
        fig = px.sunburst(
            df,
            path=["main_topic", "category", "subcategory"],
            values="total",
            color="category",
        )
        fig.update_traces(textinfo="label+percent parent", maxdepth=3)
        st.plotly_chart(fig, use_container_width=True, key="news_sa_sunburst")
    else:
        chart_df = df.copy()
        chart_df["total"] = pd.to_numeric(chart_df["total"])
        chart_df = chart_df.sort_values("total", ascending=True)
        fig = px.bar(chart_df, x="total", y="category", orientation="h", text="total")
        fig.update_traces(textposition="outside")
        fig.update_layout(xaxis_title="Jumlah Artikel", yaxis_title="Kategori")
        st.plotly_chart(fig, use_container_width=True, key="news_sa_main_bar")

    # Fitur AI Per-Subtopic
    if selected_dimension == "Subtopic":
        st.divider()
        st.subheader(f"🤖 AI Summary khusus untuk {selected_dimension}")
        st.caption("Pilih salah satu subtopik dari grafik di atas untuk dibuatkan ringkasan khusus oleh AI.")

        list_kategori = df["category"].tolist()
        if not list_kategori:
            st.warning("Tidak ada subtopik untuk dianalisis.")
        else:
            chosen_category = st.selectbox(
                "Pilih Subtopik:",
                list_kategori,
                key="news_sa_ai_category",
            )
            cache_key = f"news_ai_summary_{selected_source.replace(' ', '_')}_{selected_dimension}_{chosen_category}"

            if st.button(
                f"✨ Generate Laporan AI untuk '{chosen_category}'",
                type="primary",
                key="news_sa_ai_btn",
            ):
                if cache_key in st.session_state:
                    st.info(st.session_state[cache_key])
                    st.caption("✅ Menggunakan hasil cache (menghemat token API).")
                else:
                    with st.spinner(f"Mengambil berita '{chosen_category}' (14 Hari Terakhir) dan menganalisis..."):
                        nama_kolom = column_map[selected_source][selected_dimension]

                        if selected_source == "Digital Transformation & IT Enterprise":
                            q_raw = (
                                f"SELECT title AS judul, insight_summary AS ringkasan FROM public.atha_sector3_articles "
                                f"WHERE {nama_kolom} = :cat AND published_at >= CURRENT_DATE - INTERVAL '14 days' "
                                "ORDER BY published_at DESC LIMIT 15"
                            )
                        elif selected_source == "Data Center & Cloud":
                            q_raw = (
                                f"SELECT title AS judul, summary AS ringkasan FROM public.arza_data_center_news "
                                f"WHERE {nama_kolom} = :cat AND record_type = 'ARTICLE' "
                                "AND published_date >= CURRENT_DATE - INTERVAL '14 days' "
                                "ORDER BY published_date DESC LIMIT 15"
                            )
                        else:
                            q_raw = (
                                "SELECT judul, ringkasan_ai AS ringkasan FROM public.alfin_berita_ai "
                                "WHERE :cat = ANY(teknologi_dibahas) AND tanggal >= CURRENT_DATE - INTERVAL '14 days' "
                                "ORDER BY tanggal DESC LIMIT 15"
                            )

                        df_raw = fetch_cached_dataframe(q_raw, params={"cat": chosen_category})
                        if df_raw.empty:
                            st.warning(f"Tidak ada berita mentah untuk subtopik '{chosen_category}' dalam 14 hari terakhir.")
                        else:
                            teks_berita = "".join(
                                f"- {row['judul']}: {str(row.get('ringkasan', ''))}\n"
                                for _, row in df_raw.iterrows()
                            )
                            prompt = (
                                f"Kamu adalah Analis Bisnis. Buat ringkasan singkat dari kumpulan berita 14 HARI TERAKHIR "
                                f"berikut yang secara spesifik membahas tentang subtopik '{chosen_category}'.\n"
                                f"Berita:\n{teks_berita}\n"
                                f"Format: 1. Ringkasan Utama 2. Insight Menarik (Bullet points)."
                            )
                            try:
                                hasil_teks = generate_ai_summary(prompt, model=AI_NEWS_MODEL)
                                st.session_state[cache_key] = hasil_teks
                                st.info(hasil_teks)
                            except Exception as exc:
                                st.error(f"Gagal menghasilkan laporan: {exc}")

    st.divider()

    # Analitik Spesifik Individu
    st.subheader(f"🔍 Analisis Khusus: {selected_source}")

    if selected_source == "Data Center & Cloud":
        st.markdown("### Business Insights & Market Signals")
        query_arza = """
            SELECT topic, technology, investment_value, capacity, company, project_location, organization
            FROM public.arza_data_center_news
            WHERE record_type = 'ARTICLE'
              AND published_date::date >= :start_date
              AND published_date::date <= :end_date
        """
        try:
            df_arza = fetch_cached_dataframe(
                query_arza,
                params={"start_date": start_date, "end_date": end_date},
            ).copy()

            def get_list_counts(series: pd.Series, limit: int = 10) -> pd.DataFrame:
                values = []
                for item in series.dropna().astype(str):
                    values.extend(
                        [
                            part.strip()
                            for part in re.split(r"[;,]", item)
                            if part.strip() and part.strip().lower() not in {"nan", "none"}
                        ]
                    )
                if not values:
                    return pd.DataFrame(columns=["Nama", "Jumlah"])
                counts = pd.Series(values).value_counts().head(limit)
                return pd.DataFrame({"Nama": counts.index, "Jumlah": counts.values})

            def parse_investment_range(val) -> str | None:
                if not val or pd.isna(val):
                    return None
                val_str = str(val).lower().replace(",", ".")
                matches = re.findall(r"([\d.]+)\s*(triliun|miliar|juta|t|m)?", val_str)
                if not matches:
                    return None
                total_idr = 0.0
                for num_str, unit in matches:
                    try:
                        num = float(num_str)
                        if unit in {"triliun", "t"}:
                            num *= 1e12
                        elif unit in {"miliar", "m"}:
                            num *= 1e9
                        elif unit == "juta":
                            num *= 1e6
                        if "us$" in val_str or "usd" in val_str or "$" in val_str:
                            num *= 15500
                        total_idr += num
                    except ValueError:
                        pass
                if total_idr == 0:
                    return None
                if total_idr <= 100e6:
                    return "0 - 100 Juta Rupiah"
                if total_idr <= 1e9:
                    return "100 Juta - 1 Miliar Rupiah"
                if total_idr <= 100e9:
                    return "1 Miliar - 100 Miliar Rupiah"
                if total_idr <= 1e12:
                    return "100 Miliar - 1 Triliun Rupiah"
                return "> 1 Triliun Rupiah"

            def parse_capacity_range(val) -> str | None:
                if not val or pd.isna(val):
                    return None
                val_str = str(val).lower().replace(",", ".")
                matches = re.findall(r"([\d.]+)\s*(gw|mw|kw)", val_str)
                if not matches:
                    return None
                total_mw = 0.0
                for num_str, unit in matches:
                    try:
                        num = float(num_str)
                        if unit == "gw":
                            num *= 1000
                        elif unit == "kw":
                            num /= 1000
                        total_mw += num
                    except ValueError:
                        pass
                if total_mw == 0:
                    return None
                if total_mw < 10:
                    return "< 10 MW"
                if total_mw <= 50:
                    return "10 MW - 50 MW"
                if total_mw <= 100:
                    return "50 MW - 100 MW"
                if total_mw <= 500:
                    return "100 MW - 500 MW"
                return "> 500 MW"

            df_arza["investment_range"] = df_arza["investment_value"].apply(parse_investment_range)
            df_arza["capacity_range"] = df_arza["capacity"].apply(parse_capacity_range)

            col_t1, col_t2 = st.columns(2)
            with col_t1:
                st.markdown("**Topics Being Discussed**")
                st.dataframe(get_list_counts(df_arza["topic"], 10), hide_index=True, use_container_width=True)
            with col_t2:
                st.markdown("**Technologies Detected**")
                st.dataframe(get_list_counts(df_arza["technology"], 10), hide_index=True, use_container_width=True)

            st.markdown("<br>", unsafe_allow_html=True)

            col_i1, col_i2 = st.columns(2)
            with col_i1:
                st.markdown("**Investment Signals (Estimasi Nilai)**")
                inv_counts = df_arza["investment_range"].dropna().value_counts().reset_index()
                inv_counts.columns = ["Sinyal (Rentang Harga)", "Jumlah Artikel"]
                if inv_counts.empty:
                    st.caption("Belum ada data nilai investasi.")
                else:
                    st.dataframe(inv_counts, hide_index=True, use_container_width=True)
            with col_i2:
                st.markdown("**Capacity Signals (Estimasi Kapasitas)**")
                cap_counts = df_arza["capacity_range"].dropna().value_counts().reset_index()
                cap_counts.columns = ["Sinyal (Rentang MW)", "Jumlah Artikel"]
                if cap_counts.empty:
                    st.caption("Belum ada data kapasitas daya/server.")
                else:
                    st.dataframe(cap_counts, hide_index=True, use_container_width=True)

            st.markdown("<br>", unsafe_allow_html=True)

            col_e1, col_e2, col_e3 = st.columns(3)
            with col_e1:
                st.markdown("**Companies Mentioned**")
                st.dataframe(get_list_counts(df_arza["company"], 10), hide_index=True, use_container_width=True)
            with col_e2:
                st.markdown("**Project Locations**")
                st.dataframe(get_list_counts(df_arza["project_location"], 10), hide_index=True, use_container_width=True)
            with col_e3:
                st.markdown("**Organizations Mentioned**")
                st.dataframe(get_list_counts(df_arza["organization"], 10), hide_index=True, use_container_width=True)
        except Exception as exc:
            st.error(f"Gagal memuat analitik spesifik Data Center: {exc}")

    elif selected_source == "AI & Data":
        st.markdown("### Analitik Lisensi & Distribusi Portal")
        query_alfin = (
            "SELECT sumber, kategori_lisensi, teknologi_dibahas FROM public.alfin_berita_ai "
            "WHERE tanggal::date >= :start_date AND tanggal::date <= :end_date"
        )
        try:
            df_alfin = fetch_cached_dataframe(
                query_alfin,
                params={"start_date": start_date, "end_date": end_date},
            )
            col_al1, col_al2 = st.columns([1, 2])
            with col_al1:
                st.markdown("**Sebaran Lisensi Penggunaan**")
                lisensi_count = df_alfin["kategori_lisensi"].value_counts().reset_index()
                lisensi_count.columns = ["Lisensi", "Jumlah"]
                if lisensi_count.empty:
                    st.caption("Tidak ada data lisensi pada rentang ini.")
                else:
                    fig_pie = px.pie(
                        lisensi_count,
                        names="Lisensi",
                        values="Jumlah",
                        hole=0.5,
                        color_discrete_sequence=["#3b82f6", "#10b981", "#f59e0b"],
                    )
                    fig_pie.update_layout(margin=dict(t=10, b=10, l=10, r=10))
                    st.plotly_chart(fig_pie, use_container_width=True, key="news_sa_alfin_pie")

            with col_al2:
                st.markdown("**Top Portal Sumber Berita AI**")
                sumber_count = df_alfin["sumber"].value_counts().reset_index().head(10)
                sumber_count.columns = ["Portal Media", "Artikel"]
                if sumber_count.empty:
                    st.caption("Tidak ada data sumber berita pada rentang ini.")
                else:
                    fig_bar = px.bar(
                        sumber_count,
                        x="Artikel",
                        y="Portal Media",
                        orientation="h",
                        text="Artikel",
                        color_discrete_sequence=["#3b82f6"],
                    )
                    fig_bar.update_layout(
                        yaxis={"categoryorder": "total ascending"},
                        margin=dict(t=10, b=10, l=10, r=10),
                    )
                    st.plotly_chart(fig_bar, use_container_width=True, key="news_sa_alfin_bar")
        except Exception as exc:
            st.error(f"Gagal memuat analitik spesifik AI: {exc}")

    elif selected_source == "Digital Transformation & IT Enterprise":
        st.markdown("### Jenis peristiwa, sumber, dan konteks bisnis")
        query_atha = (
            "SELECT event_type, industry, technology, source FROM public.atha_sector3_articles "
            "WHERE published_at::date >= :start_date AND published_at::date <= :end_date"
        )
        try:
            df_atha = fetch_cached_dataframe(
                query_atha,
                params={"start_date": start_date, "end_date": end_date},
            ).copy()

            def clean_text(value) -> str:
                if value is None or pd.isna(value):
                    return ""
                return " ".join(str(value).replace("\xa0", " ").split()).strip()

            def split_csv_values(value) -> list[str]:
                cleaned = clean_text(value)
                if not cleaned or cleaned.lower() in {"nan", "none", "null", "not detected"}:
                    return []
                return list(dict.fromkeys(part.strip() for part in cleaned.split(",") if part.strip()))

            df_atha["event_type"] = df_atha["event_type"].map(clean_text)
            df_atha["source"] = df_atha["source"].map(clean_text)
            df_atha["industry_items"] = df_atha["industry"].map(split_csv_values)
            df_atha["technology_items"] = df_atha["technology"].map(split_csv_values)

            event_col, source_col = st.columns(2)
            with event_col:
                st.markdown("**Jenis peristiwa**")
                events = (
                    df_atha[df_atha["event_type"] != ""]["event_type"]
                    .value_counts()
                    .head(8)
                    .sort_values(ascending=True)
                    .reset_index()
                )
                events.columns = ["Jenis Peristiwa", "Artikel"]
                if not events.empty:
                    fig_ev = px.bar(events, x="Artikel", y="Jenis Peristiwa", orientation="h", text="Artikel")
                    fig_ev.update_traces(marker_color="#a879ff")
                    fig_ev.update_layout(margin=dict(l=10, r=10, t=10, b=10))
                    st.plotly_chart(fig_ev, use_container_width=True, key="news_sa_atha_event")
                else:
                    st.caption("Tidak ada data jenis peristiwa.")

            with source_col:
                st.markdown("**Distribusi sumber**")
                sources = df_atha[df_atha["source"] != ""]["source"].value_counts().reset_index()
                sources.columns = ["Sumber", "Artikel"]
                if not sources.empty:
                    fig_src = px.pie(sources, names="Sumber", values="Artikel", hole=0.62)
                    fig_src.update_traces(textposition="inside", textinfo="percent+value")
                    fig_src.update_layout(margin=dict(l=10, r=10, t=10, b=10))
                    st.plotly_chart(fig_src, use_container_width=True, key="news_sa_atha_source")
                else:
                    st.caption("Tidak ada data sumber.")

            st.markdown("<br>", unsafe_allow_html=True)

            industry_col, tech_col = st.columns(2)
            with industry_col:
                st.markdown("**Industri yang disebut**")
                st.caption("Satu artikel dapat menyebut lebih dari satu industri.")
                all_industries = [item for items in df_atha["industry_items"] for item in items]
                if all_industries:
                    ind_counts = (
                        pd.Series(all_industries)
                        .value_counts()
                        .head(8)
                        .sort_values(ascending=True)
                        .reset_index()
                    )
                    ind_counts.columns = ["Industri", "Jumlah Penyebutan"]
                    fig_ind = px.bar(ind_counts, x="Jumlah Penyebutan", y="Industri", orientation="h", text="Jumlah Penyebutan")
                    fig_ind.update_traces(marker_color="#ff5ce1")
                    fig_ind.update_layout(margin=dict(l=10, r=10, t=10, b=10))
                    st.plotly_chart(fig_ind, use_container_width=True, key="news_sa_atha_ind")
                else:
                    st.info("Belum ada data industri yang dapat ditampilkan.")

            with tech_col:
                st.markdown("**Teknologi / vendor yang disebut**")
                st.caption("Penyebutan tidak otomatis berarti teknologi tersebut merupakan penyebab atau solusi utama artikel.")
                all_techs = [item for items in df_atha["technology_items"] for item in items]
                if all_techs:
                    tech_counts = (
                        pd.Series(all_techs)
                        .value_counts()
                        .head(8)
                        .sort_values(ascending=True)
                        .reset_index()
                    )
                    tech_counts.columns = ["Teknologi", "Jumlah Penyebutan"]
                    fig_tech = px.bar(tech_counts, x="Jumlah Penyebutan", y="Teknologi", orientation="h", text="Jumlah Penyebutan")
                    fig_tech.update_traces(marker_color="#b6ff6d")
                    fig_tech.update_layout(margin=dict(l=10, r=10, t=10, b=10))
                    st.plotly_chart(fig_tech, use_container_width=True, key="news_sa_atha_tech")
                else:
                    st.info("Belum ada data teknologi yang dapat ditampilkan.")
        except Exception as exc:
            st.error(f"Gagal memuat analitik spesifik IT Enterprise: {exc}")


# ============================================================================
# SUB-TAB 4: DATA EXPLORER
# ============================================================================
def _render_data_explorer() -> None:
    st.markdown(
        """<style>
        .pagination-caption { text-align: center; color: #94a3b8; font-size: 14px; margin-bottom: 15px; }
        </style>""",
        unsafe_allow_html=True,
    )

    source_specs = {
        "Digital Transformation & IT Enterprise": {
            "select": """published_at::date AS "Tanggal", title AS "Judul", source AS "Sumber", COALESCE(topic, '(NULL)') AS "Kategori", COALESCE(subtopic, '(NULL)') AS "Subkategori", url AS "URL", NULL AS "Gambar" """,
            "from": "public.atha_sector3_articles",
            "date": "published_at",
            "search": "concat_ws(' ', title, source, topic, subtopic)",
        },
        "Data Center & Infrastruktur": {
            "select": """published_date AS "Tanggal", title AS "Judul", source AS "Sumber", COALESCE(sector, '(NULL)') AS "Kategori", COALESCE(company, '(NULL)') AS "Subkategori", article_url AS "URL", image_url AS "Gambar" """,
            "from": "public.arza_data_center_news",
            "date": "published_date",
            "search": "concat_ws(' ', title, source, sector, company, summary)",
            "where": "record_type = 'ARTICLE'",
        },
        "AI & Data": {
            "select": """tanggal AS "Tanggal", judul AS "Judul", sumber AS "Sumber", COALESCE(kategori_bisnis, '(NULL)') AS "Kategori", COALESCE(array_to_string(teknologi_dibahas, ', '), '(NULL)') AS "Subkategori", link AS "URL", gambar AS "Gambar" """,
            "from": "public.alfin_berita_ai",
            "date": "tanggal",
            "search": "concat_ws(' ', judul, sumber, kategori_bisnis, ringkasan_ai)",
        },
    }

    col1, col2 = st.columns([1, 2])
    with col1:
        source = st.selectbox("Pilih Tema", list(source_specs.keys()), key="news_de_source")
    with col2:
        search_term = st.text_input("Cari artikel...", placeholder="Kata kunci...", key="news_de_search")

    spec = source_specs[source]
    base_where = spec.get("where", "TRUE")
    search_where = f"{spec['search']} ILIKE :search_pattern" if search_term.strip() else "TRUE"

    query = (
        f"SELECT {spec['select']} FROM {spec['from']} "
        f"WHERE {base_where} AND {search_where} "
        f"ORDER BY {spec['date']} DESC NULLS LAST LIMIT 100"
    )
    params = {"search_pattern": f"%{search_term.strip()}%"}

    try:
        df = fetch_cached_dataframe(query, params=params)
    except Exception as exc:
        st.error(f"Gagal memuat data dari database: {exc}")
        return

    st.divider()

    if df.empty:
        st.warning("Tidak ada artikel yang sesuai.")
        return

    view_mode = st.radio(
        "Mode Tampilan:",
        ["Kartu Visual (Grid)", "Tabel Data (Klasik)"],
        horizontal=True,
        key="news_de_view_mode",
    )

    if view_mode == "Kartu Visual (Grid)":
        item_per_halaman = 21
        total_item = len(df)
        total_halaman = max(1, (total_item - 1) // item_per_halaman + 1)

        if "hal_explorer" not in st.session_state:
            st.session_state.hal_explorer = 1

        def ganti_halaman(nomor: int) -> None:
            st.session_state.hal_explorer = nomor

        if st.session_state.hal_explorer > total_halaman:
            st.session_state.hal_explorer = 1

        idx_awal = (st.session_state.hal_explorer - 1) * item_per_halaman
        df_halaman_ini = df.iloc[idx_awal : idx_awal + item_per_halaman]

        st.markdown(
            f"<p class='pagination-caption'>Menampilkan {idx_awal + 1}–{min(idx_awal + item_per_halaman, total_item)} "
            f"dari total {total_item} artikel</p>",
            unsafe_allow_html=True,
        )

        baris_berita = [df_halaman_ini.iloc[i : i + 3] for i in range(0, len(df_halaman_ini), 3)]
        for baris in baris_berita:
            kolom = st.columns(3)
            for idx, (_, row) in enumerate(baris.iterrows()):
                with kolom[idx]:
                    with st.container(border=True):
                        img_url = str(row["Gambar"])
                        if img_url.startswith("http"):
                            st.image(img_url, use_container_width=True)
                        else:
                            st.image("https://via.placeholder.com/400x200?text=No+Image", use_container_width=True)

                        st.markdown(f"**{escape(str(row['Judul']))}**")
                        tgl = pd.to_datetime(row["Tanggal"]).strftime("%d %b %Y") if pd.notna(row["Tanggal"]) else "-"
                        st.caption(f"📅 {tgl} | 🏢 **{row['Sumber']}**")
                        st.caption(f"🏷️ {escape(str(row['Kategori']))} | 📌 {escape(str(row['Subkategori'])[:40])}")

                        if str(row.get("URL")).startswith("http"):
                            st.link_button("🔗 Baca Artikel ➔", str(row["URL"]), use_container_width=True)

        _, col_nav_tengah, _ = st.columns([1, 4, 1])
        with col_nav_tengah:
            hal_skrg = st.session_state.hal_explorer
            baris_tombol = st.columns(7)
            with baris_tombol[1]:
                st.button(
                    "❮",
                    disabled=(hal_skrg == 1),
                    on_click=ganti_halaman,
                    args=(hal_skrg - 1,),
                    key="news_de_prev",
                )
            with baris_tombol[3]:
                st.button(str(hal_skrg), type="primary", key="news_de_curr")
            with baris_tombol[5]:
                st.button(
                    "❯",
                    disabled=(hal_skrg == total_halaman),
                    on_click=ganti_halaman,
                    args=(hal_skrg + 1,),
                    key="news_de_next",
                )
    else:
        st.dataframe(
            df.drop(columns=["Gambar"]),
            hide_index=True,
            use_container_width=True,
            column_config={"URL": st.column_config.LinkColumn("Buka Artikel")},
        )


# ============================================================================
# ENTRY POINT HALAMAN NEWS INTELLIGENCE
# ============================================================================
def render() -> None:
    render_page_header(
        "📰 News Intelligence",
        "Intelijen berita lintas sektor: Ringkasan AI, Growth Trends, Sector Analysis, dan Data Explorer.",
    )
    tab_ov, tab_gt, tab_sa, tab_de = st.tabs(
        [
            "📊 Overview & AI",
            "📈 Growth Trends",
            "🔍 Sector Analysis",
            "🗂️ Data Explorer",
        ]
    )
    with tab_ov:
        _render_news_overview()
    with tab_gt:
        _render_growth_trends()
    with tab_sa:
        _render_sector_analysis()
    with tab_de:
        _render_data_explorer()