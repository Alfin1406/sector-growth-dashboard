import streamlit as st

from utils.ui import inject_global_css, render_theme_toggle
from views import (
    macro_corporate,
    news_intelligence,
    overview,
    regulatory_risk,
    talent_trade,
)

st.set_page_config(
    page_title="Sector Growth & Market Intelligence",
    page_icon="📈",
    layout="wide",
    initial_sidebar_state="expanded",
)

with st.sidebar:
    st.caption("Sector Growth & Market Intelligence")
    render_theme_toggle()

inject_global_css()

pages = [
    st.Page(
        overview.render,
        title="Overview",
        icon="🏠",
        url_path="overview",
        default=True,
    ),
    st.Page(
        macro_corporate.render,
        title="Macro & Corporate Health",
        icon="🏦",
        url_path="macro-corporate",
    ),
    st.Page(
        talent_trade.render,
        title="Talent & Trade Activity",
        icon="💼",
        url_path="talent-trade",
    ),
    st.Page(
        regulatory_risk.render,
        title="Regulatory & Risk Radar",
        icon="🛡️",
        url_path="regulatory-risk",
    ),
    st.Page(
        news_intelligence.render,
        title="News Intelligence",
        icon="📰",
        url_path="news-intelligence",
    ),
]

pg = st.navigation(pages)
pg.run()