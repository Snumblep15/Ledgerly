import csv
import hashlib
import html
import json
from datetime import datetime
from pathlib import Path

import streamlit as st

from invoice_workflow import process_uploaded_invoice

DATA_DIR = Path(__file__).resolve().parent / "data"
HISTORY_PATH = DATA_DIR / "invoice_history.json"
VENDORS_PATH = DATA_DIR / "vendors.csv"
PURCHASE_ORDERS_PATH = DATA_DIR / "purchase_orders.csv"
DECISIONS = ("Approved", "Pending Review", "Rejected")

st.set_page_config(
    page_title="Ledgerly | Accounts Payable",
    page_icon="📒",
    layout="wide",
    initial_sidebar_state="auto",
)

st.markdown(
    """
<style>
    @import url('https://fonts.googleapis.com/css2?family=Manrope:wght@400;500;600;700;800&display=swap');

    :root {
        --ledgerly-ink: #20213d;
        --ledgerly-muted: #6f718b;
        --ledgerly-line: #e3ebe5;
        --ledgerly-blue: #6558e8;
        --ledgerly-blue-deep: #5144d4;
        --ledgerly-blue-soft: #f0edff;
        --ledgerly-navy: #171b3d;
        --ledgerly-canvas: #f1f7f3;
        --ledgerly-font: "Manrope", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
        --ledgerly-teal: #16b8a6;
        --ledgerly-coral: #f49a55;
        --ledgerly-violet: #a78bfa;
        --ledgerly-green: #23734c;
        --ledgerly-green-soft: #edf7f1;
        --ledgerly-amber: #8b6415;
        --ledgerly-amber-soft: #fff7e8;
        --ledgerly-red: #a3403b;
        --ledgerly-red-soft: #fff1f0;
        --ledgerly-shadow: 0 10px 28px rgba(35, 31, 71, .065);
    }
    [data-testid="stAppViewContainer"] {
        background: var(--ledgerly-canvas);
        font-family: var(--ledgerly-font);
    }
    [data-testid="stMainBlockContainer"],
    [data-testid="stSidebar"] { font-family: var(--ledgerly-font); }
    [data-testid="stAppViewContainer"] h1,
    [data-testid="stAppViewContainer"] h2,
    [data-testid="stAppViewContainer"] h3,
    [data-testid="stAppViewContainer"] p,
    [data-testid="stAppViewContainer"] label,
    [data-testid="stAppViewContainer"] button,
    [data-testid="stAppViewContainer"] input,
    [data-testid="stAppViewContainer"] textarea,
    [data-testid="stAppViewContainer"] th,
    [data-testid="stAppViewContainer"] td,
    [data-testid="stSidebar"] button {
        font-family: var(--ledgerly-font);
    }
    [data-testid="stHeader"] { background: transparent; }
    [data-testid="stMainBlockContainer"] {
        max-width: 1480px;
        padding-bottom: 3rem;
        padding-top: 1.7rem;
    }
    .ledgerly-page, .ledgerly-sidebar, .ledgerly-page * {
        box-sizing: border-box;
        font-family: var(--ledgerly-font);
    }
    [data-testid="stMain"] button,
    [data-testid="stSidebar"] button { font-family: var(--ledgerly-font); }
    .ledgerly-page { color: var(--ledgerly-ink); width: 100%; }
    .ledgerly-header {
        border-bottom: 1px solid #e9e6f1;
        margin: 0 0 1.35rem;
        padding: 0 0 1rem;
    }
    .ledgerly-title {
        color: var(--ledgerly-ink);
        font-size: 1.72rem;
        font-weight: 720;
        letter-spacing: -.045em;
        line-height: 1.2;
        margin: 0;
    }
    .ledgerly-subtitle {
        color: var(--ledgerly-muted);
        font-size: .88rem;
        line-height: 1.45;
        margin: .42rem 0 0;
    }
    .st-key-ledgerly_hero {
        align-items: center;
        background:
            radial-gradient(circle at 86% 18%, rgba(22, 184, 166, .2), transparent 24%),
            linear-gradient(118deg, #171b3d 0%, #292855 58%, #4b3f9f 100%);
        border: 1px solid rgba(167, 139, 250, .25);
        border-radius: 22px;
        box-shadow: 0 20px 48px rgba(23, 27, 61, .18);
        color: #fff;
        display: grid;
        gap: 1rem 2rem;
        grid-template-columns: minmax(0, 1fr) auto;
        margin: 0 0 1.3rem;
        overflow: hidden;
        padding: 1.8rem 2rem;
        position: relative;
    }
    .ledgerly-hero-copy { min-width: 0; }
    .ledgerly-hero-eyebrow {
        color: #8de0d4;
        font-size: .68rem;
        font-weight: 750;
        letter-spacing: .16em;
        margin: 0 0 .75rem;
    }
    .ledgerly-hero-title {
        color: #fff;
        font-size: clamp(2.5rem, 5vw, 4rem);
        font-weight: 760;
        letter-spacing: -.075em;
        line-height: .98;
        margin: 0;
    }
    .ledgerly-hero-tagline {
        color: #e5e2ff;
        font-size: 1.25rem;
        font-weight: 560;
        letter-spacing: -.025em;
        margin: .7rem 0 .35rem;
    }
    .ledgerly-hero-description {
        color: #c7c7df;
        font-size: .87rem;
        line-height: 1.55;
        margin: 0;
        max-width: 43rem;
    }
    .st-key-ledgerly_hero .stButton button {
        background: #fff !important;
        border: 1px solid rgba(255, 255, 255, .8) !important;
        border-radius: 11px !important;
        box-shadow: 0 8px 22px rgba(12, 14, 38, .2) !important;
        color: #28254f !important;
        font-weight: 700 !important;
        min-height: 2.9rem !important;
        padding: .72rem 1.05rem !important;
        white-space: nowrap;
    }
    .st-key-ledgerly_hero .stButton button:hover {
        background: #f0edff !important;
        border-color: #d4ccff !important;
        color: #322a8b !important;
        transform: translateY(-1px);
    }
    .ledgerly-kpis {
        display: grid;
        gap: .8rem;
        grid-template-columns: repeat(4, minmax(0, 1fr));
        margin: 0 0 1rem;
    }
    .ledgerly-kpi, .ledgerly-panel, .ledgerly-detail-card, .ledgerly-decision-card,
    .ledgerly-upload-card {
        background: #fff;
        border: 1px solid var(--ledgerly-line);
        border-radius: 15px;
        box-shadow: var(--ledgerly-shadow);
    }
    .ledgerly-kpi {
        border-top: 3px solid #dbe4fb;
        min-height: 120px;
        padding: 1rem 1.05rem;
        transition: box-shadow .18s ease, transform .18s ease;
    }
    .ledgerly-kpi:hover {
        box-shadow: 0 15px 32px rgba(35, 31, 71, .11);
        transform: translateY(-2px);
    }
    .ledgerly-kpi:nth-child(1) { border-top-color: var(--ledgerly-violet); }
    .ledgerly-kpi:nth-child(2) { border-top-color: var(--ledgerly-teal); }
    .ledgerly-kpi:nth-child(3) { border-top-color: var(--ledgerly-coral); }
    .ledgerly-kpi:nth-child(4) { border-top-color: #e47b78; }
    .ledgerly-kpi-top {
        align-items: center;
        color: var(--ledgerly-muted);
        display: flex;
        font-size: .76rem;
        font-weight: 600;
        justify-content: space-between;
        gap: .5rem;
    }
    .ledgerly-kpi-icon {
        align-items: center;
        background: var(--ledgerly-blue-soft);
        border: 1px solid #e4dfff;
        border-radius: 9px;
        color: var(--ledgerly-blue);
        display: inline-flex;
        font-size: .9rem;
        font-weight: 700;
        height: 1.75rem;
        justify-content: center;
        width: 1.75rem;
    }
    .ledgerly-kpi-icon.approved { background: var(--ledgerly-green-soft); color: var(--ledgerly-green); }
    .ledgerly-kpi-icon.review { background: var(--ledgerly-amber-soft); color: var(--ledgerly-amber); }
    .ledgerly-kpi-icon.rejected { background: var(--ledgerly-red-soft); color: var(--ledgerly-red); }
    .ledgerly-kpi-value {
        color: var(--ledgerly-ink);
        font-size: 1.85rem;
        font-variant-numeric: tabular-nums;
        font-weight: 680;
        letter-spacing: -.04em;
        line-height: 1;
        margin-top: .9rem;
    }
    .st-key-ledgerly_dashboard_grid {
        display: grid;
        gap: .9rem;
        grid-template-columns: minmax(0, 1.7fr) minmax(260px, .85fr);
    }
    .ledgerly-panel { min-width: 0; padding: 1.1rem; }
    .st-key-ledgerly_activity_panel,
    .st-key-ledgerly_breakdown_panel { min-width: 0; }
    .st-key-ledgerly_breakdown_panel {
        background: #fff;
        border: 1px solid var(--ledgerly-line);
        border-radius: 15px;
        box-shadow: var(--ledgerly-shadow);
        padding: 1.1rem;
    }
    .ledgerly-panel-heading {
        align-items: flex-start;
        display: flex;
        justify-content: space-between;
        gap: .75rem;
        margin-bottom: .95rem;
    }
    .ledgerly-panel-title {
        color: var(--ledgerly-ink);
        font-size: 1rem;
        font-weight: 650;
        line-height: 1.3;
        margin: 0;
    }
    .ledgerly-table-wrap {
        background: #fff;
        border: 1px solid var(--ledgerly-line);
        border-radius: 11px;
        max-width: 100%;
        overflow-x: auto;
        overscroll-behavior-x: contain;
        width: 100%;
    }
    .ledgerly-table {
        background: #fff;
        border-collapse: separate;
        border-spacing: 0;
        color: var(--ledgerly-ink);
        font-size: .82rem;
        min-width: 650px;
        width: 100%;
    }
    .ledgerly-table th {
        background: #f5f7fb;
        border-bottom: 1px solid var(--ledgerly-line);
        color: #53627a;
        font-size: .69rem;
        font-weight: 700;
        letter-spacing: .045em;
        padding: .72rem .7rem;
        text-align: left;
        text-transform: uppercase;
        white-space: nowrap;
    }
    .ledgerly-table td {
        background: #fff;
        border-bottom: 1px solid #edf1f6;
        color: var(--ledgerly-ink);
        line-height: 1.4;
        padding: .72rem .7rem;
        vertical-align: middle;
    }
    .ledgerly-table tbody tr:not(.ledgerly-history-summary-row):hover td {
        background: #f8faff;
    }
    .ledgerly-table tbody tr:last-child td { border-bottom: 0; }
    .ledgerly-table .numeric { font-variant-numeric: tabular-nums; white-space: nowrap; }
    .ledgerly-table .primary-cell { font-weight: 620; white-space: nowrap; }
    .ledgerly-muted-cell { color: var(--ledgerly-muted) !important; }
    .ledgerly-activity-table {
        font-size: .74rem;
        min-width: 0;
        table-layout: fixed;
    }
    .ledgerly-activity-table th {
        font-size: .64rem;
        padding: .55rem .42rem;
    }
    .ledgerly-activity-table td {
        overflow: hidden;
        padding: .58rem .42rem;
        text-overflow: ellipsis;
    }
    .ledgerly-activity-table .status-cell {
        overflow: visible;
        white-space: nowrap;
    }
    .ledgerly-activity-table .ledgerly-status {
        font-size: .66rem;
        padding: .18rem .4rem;
    }
    .ledgerly-status {
        border: 1px solid transparent;
        border-radius: 999px;
        display: inline-flex;
        font-size: .72rem;
        font-weight: 650;
        line-height: 1.25;
        padding: .22rem .55rem;
        white-space: nowrap;
    }
    .ledgerly-status.approved { background: var(--ledgerly-green-soft); border-color: #d4eadd; color: var(--ledgerly-green); }
    .ledgerly-status.review { background: var(--ledgerly-amber-soft); border-color: #f1e0b9; color: var(--ledgerly-amber); }
    .ledgerly-status.rejected { background: var(--ledgerly-red-soft); border-color: #f0d6d3; color: var(--ledgerly-red); }
    .ledgerly-status.open { background: #e9f8f5; border-color: #c7eee7; color: #0e7468; }
    .ledgerly-status.unknown { background: #f0f3f7; border-color: #e1e6ed; color: #596980; }
    .ledgerly-history-summary-row td {
        background: #f7f9fc;
        padding: .55rem .75rem;
    }
    .ledgerly-history-decision-card {
        align-items: center;
        border: 1px solid var(--ledgerly-line);
        border-radius: 10px;
        display: grid;
        gap: .85rem;
        grid-template-columns: 12rem minmax(0, 1fr);
        padding: .68rem .8rem;
    }
    .ledgerly-history-decision-card.approved {
        background: #fbfefc;
        border-color: #d4eadd;
    }
    .ledgerly-history-decision-card.review {
        background: #fffdf8;
        border-color: #f1e0b9;
    }
    .ledgerly-history-decision-card.rejected {
        background: #fffafa;
        border-color: #f0d6d3;
    }
    .ledgerly-history-decision-heading {
        align-items: flex-start;
        display: flex;
        flex-direction: column;
        gap: .35rem;
    }
    .ledgerly-history-decision-title {
        color: var(--ledgerly-ink);
        font-size: .79rem;
        font-weight: 700;
    }
    .ledgerly-history-decision-items {
        display: grid;
        grid-template-columns: repeat(2, minmax(0, 1fr));
        gap: .2rem .8rem;
    }
    .ledgerly-history-decision-item {
        align-items: flex-start;
        color: #48576b;
        display: flex;
        font-size: .76rem;
        gap: .42rem;
        line-height: 1.4;
        min-width: 0;
        padding: .12rem 0;
    }
    .ledgerly-history-decision-indicator {
        align-items: center;
        border-radius: 50%;
        display: inline-flex;
        flex: 0 0 1rem;
        font-size: .65rem;
        font-weight: 750;
        height: 1rem;
        justify-content: center;
        margin-top: .04rem;
        width: 1rem;
    }
    .ledgerly-history-decision-card.approved .ledgerly-history-decision-indicator {
        background: var(--ledgerly-green-soft);
        color: var(--ledgerly-green);
    }
    .ledgerly-history-decision-card.review .ledgerly-history-decision-indicator {
        background: var(--ledgerly-amber-soft);
        color: var(--ledgerly-amber);
    }
    .ledgerly-history-decision-card.rejected .ledgerly-history-decision-indicator {
        background: var(--ledgerly-red-soft);
        color: var(--ledgerly-red);
    }
    .ledgerly-history-decision-unavailable {
        color: var(--ledgerly-muted);
        font-size: .78rem;
        font-style: italic;
    }
    .ledgerly-empty {
        background: #f8fafc;
        border: 1px dashed #d9e0e9;
        border-radius: 8px;
        color: var(--ledgerly-muted);
        font-size: .84rem;
        padding: 1.1rem;
        text-align: center;
    }
    .ledgerly-distribution { margin: .3rem 0 .65rem; }
    .ledgerly-bar {
        background: #edf0f4;
        border-radius: 999px;
        display: flex;
        height: 7px;
        overflow: hidden;
        width: 100%;
    }
    .ledgerly-bar-segment.approved { background: #32845a; }
    .ledgerly-bar-segment.review { background: #d2a03b; }
    .ledgerly-bar-segment.rejected { background: #c35a54; }
    .ledgerly-bar-segment.unknown { background: #9aa7b7; }
    .ledgerly-legend {
        display: grid;
        gap: .45rem .8rem;
        grid-template-columns: repeat(2, minmax(0, 1fr));
        margin-top: .7rem;
    }
    .ledgerly-legend-row {
        align-items: center;
        color: #48576b;
        display: flex;
        font-size: .8rem;
        gap: .5rem;
    }
    .ledgerly-legend-count {
        color: var(--ledgerly-ink);
        font-variant-numeric: tabular-nums;
        font-weight: 650;
        margin-left: auto;
    }
    .ledgerly-legend-dot { border-radius: 50%; height: 8px; width: 8px; }
    .ledgerly-legend-dot.approved { background: #32845a; }
    .ledgerly-legend-dot.review { background: #d2a03b; }
    .ledgerly-legend-dot.rejected { background: #c35a54; }
    .ledgerly-legend-dot.unknown { background: #9aa7b7; }
    .st-key-ledgerly_sidebar_nav button:focus-visible,
    .st-key-ledgerly_breakdown_process button:focus-visible {
        outline: 3px solid #91a9e2;
        outline-offset: 2px;
    }
    .st-key-ledgerly_breakdown_process { margin-top: .75rem; }
    .st-key-ledgerly_breakdown_process button {
        align-items: center;
        background: linear-gradient(105deg, #f3f0ff, #eef9f7) !important;
        border: 1px solid #e4e0f7 !important;
        border-radius: 11px !important;
        box-shadow: none !important;
        color: var(--ledgerly-ink) !important;
        display: flex;
        justify-content: space-between;
        padding: .7rem .8rem !important;
        transition: border-color .18s ease, box-shadow .18s ease, transform .18s ease;
        width: 100%;
    }
    .st-key-ledgerly_breakdown_process button:hover {
        border-color: #c8c0f2 !important;
        box-shadow: 0 8px 20px rgba(81, 68, 212, .1) !important;
        color: var(--ledgerly-ink) !important;
        transform: translateY(-1px);
    }
    .st-key-ledgerly_breakdown_process button p {
        color: var(--ledgerly-ink);
        font-size: .84rem;
        font-weight: 650;
        margin: 0;
        text-align: left;
    }
    .st-key-ledgerly_breakdown_process button::after {
        color: var(--ledgerly-blue);
        content: "→";
        font-size: 1.2rem;
        font-weight: 650;
    }
    [data-testid="stSidebar"],
    [data-testid="stSidebar"] > div,
    [data-testid="stSidebar"] [data-testid="stSidebarContent"] {
        background: var(--ledgerly-navy) !important;
    }
    [data-testid="stSidebar"] {
        border-right: 1px solid #26354d;
    }
    [data-testid="stSidebar"] [data-testid="stSidebarContent"] {
        padding-top: 1.15rem;
    }
    .ledgerly-sidebar { color: #f4f7fc; padding: .35rem .3rem; }
    .ledgerly-brand {
        align-items: center;
        color: #f4f3ff;
        display: flex;
        font-size: 1.25rem;
        font-weight: 720;
        gap: .58rem;
        letter-spacing: -.045em;
        margin: .2rem 0 1.5rem;
    }
    .ledgerly-brand-mark {
        align-items: center;
        background: #1b2b47;
        border: 1px solid #344766;
        border-radius: 9px;
        display: inline-flex;
        height: 2rem;
        justify-content: center;
        flex: 0 0 2rem;
        width: 2rem;
    }
    .ledgerly-brand > span:last-child {
        letter-spacing: .075em;
        text-transform: uppercase;
    }
    .ledgerly-brand-mark svg path:first-child { stroke: #f4f3ff !important; }
    .ledgerly-brand-mark svg path:last-child { stroke: #a78bfa !important; }
    .ledgerly-brand-mark svg {
        display: block;
        height: 1.35rem;
        width: 1.35rem;
    }
    .st-key-ledgerly_sidebar_nav { display: grid; gap: .25rem; }
    .st-key-ledgerly_sidebar_nav button {
        background: transparent !important;
        border: 1px solid transparent !important;
        border-radius: 9px !important;
        box-shadow: none !important;
        color: #c0cada !important;
        font-size: .87rem !important;
        font-weight: 550 !important;
        justify-content: flex-start !important;
        min-height: 2.65rem !important;
        padding: .62rem .72rem !important;
        text-align: left !important;
        width: 100% !important;
    }
    .st-key-ledgerly_sidebar_nav button:hover {
        background: #1a2a44 !important;
        border-color: #2a3d5b !important;
        color: #fff !important;
    }
    .st-key-ledgerly_sidebar_nav_active button {
        background: #302d62 !important;
        border-color: #514c8a !important;
        box-shadow: inset 3px 0 0 var(--ledgerly-violet) !important;
        color: #fff !important;
        font-weight: 650 !important;
    }
    .st-key-ledgerly_sidebar_nav button:focus-visible {
        outline: 2px solid #9cb2f5 !important;
        outline-offset: 2px;
    }
    [data-testid="stMain"] .stButton button {
        border-radius: 9px;
        font-weight: 620;
        min-height: 2.55rem;
        transition: background-color .15s ease, border-color .15s ease, color .15s ease;
    }
    [data-testid="stMain"] .stButton button:hover {
        border-color: #aab9d9;
        color: #304f9f;
        transform: translateY(-1px);
    }
    [data-testid="stMain"] .stButton button[kind="primary"] {
        background: var(--ledgerly-blue-deep);
        border-color: var(--ledgerly-blue-deep);
        color: #fff;
    }
    [data-testid="stMain"] .stButton button[kind="primary"]:hover {
        background: #304eaa;
        border-color: #304eaa;
        color: #fff;
    }
    [data-testid="stMain"] input,
    [data-testid="stMain"] textarea {
        border-radius: 9px !important;
    }
    [data-testid="stMain"] [data-testid="stFileUploaderDropzone"] {
        background: #fbfcff;
        border: 1px dashed #b8c5da;
        border-radius: 12px;
    }
    [data-testid="stMain"] [data-testid="stFileUploaderDropzone"]:hover {
        border-color: var(--ledgerly-blue);
        background: #f6f3ff;
    }
    .ledgerly-attention-table { font-size: .79rem; min-width: 0; table-layout: fixed; }
    .ledgerly-attention-table th { padding: .55rem .6rem; }
    .ledgerly-attention-table td {
        overflow-wrap: anywhere;
        padding: .62rem .6rem;
        vertical-align: top;
    }
    .ledgerly-attention-reason + .ledgerly-attention-reason { margin-top: .3rem; }
    .ledgerly-attention-empty {
        align-items: center;
        background: #f6f8fb;
        border: 1px solid #e6ebf2;
        border-radius: 10px;
        color: #536278;
        display: flex;
        font-size: .82rem;
        gap: .55rem;
        padding: .7rem .8rem;
    }
    .ledgerly-attention-check {
        align-items: center;
        background: var(--ledgerly-green-soft);
        border-radius: 50%;
        color: var(--ledgerly-green);
        display: inline-flex;
        flex: 0 0 1.3rem;
        font-size: .75rem;
        font-weight: 700;
        height: 1.3rem;
        justify-content: center;
        width: 1.3rem;
    }
    .ledgerly-filter-label {
        color: #4c5d73;
        font-size: .77rem;
        font-weight: 650;
        margin: 0 0 .3rem;
    }
    .ledgerly-detail-grid {
        display: grid;
        gap: .9rem;
        grid-template-columns: repeat(2, minmax(0, 1fr));
        margin: 1rem 0;
    }
    .ledgerly-detail-card { min-width: 0; padding: 1.05rem 1.1rem; }
    .ledgerly-detail-title {
        border-bottom: 1px solid #e9edf3;
        color: var(--ledgerly-ink);
        font-size: .9rem;
        font-weight: 680;
        margin: 0 0 .75rem;
        padding-bottom: .68rem;
    }
    .ledgerly-fields {
        display: grid;
        gap: .75rem 1rem;
        grid-template-columns: repeat(2, minmax(0, 1fr));
    }
    .ledgerly-field { min-width: 0; }
    .ledgerly-field-label {
        color: #5d6d83;
        font-size: .72rem;
        font-weight: 600;
        margin-bottom: .18rem;
    }
    .ledgerly-field-value {
        color: var(--ledgerly-ink);
        font-size: .86rem;
        font-weight: 620;
        overflow-wrap: anywhere;
    }
    .ledgerly-confidence { color: #77869b; font-size: .68rem; margin-top: .18rem; }
    .ledgerly-section-title {
        color: var(--ledgerly-ink);
        font-size: 1rem;
        font-weight: 680;
        margin: 1.2rem 0 .65rem;
    }
    .ledgerly-decision-card {
        border-left: 4px solid #8290a2;
        border-radius: 12px;
        margin: .9rem 0;
        padding: 1.05rem 1.15rem;
    }
    .ledgerly-decision-card.approved { background: #fbfefc; border-left-color: #32845a; }
    .ledgerly-decision-card.review { background: #fffdf8; border-left-color: #d2a03b; }
    .ledgerly-decision-card.rejected { background: #fffafa; border-left-color: #c35a54; }
    .ledgerly-decision-top {
        align-items: center;
        display: flex;
        flex-wrap: wrap;
        gap: .55rem;
        justify-content: space-between;
    }
    .ledgerly-decision-heading { color: var(--ledgerly-ink); font-size: .94rem; font-weight: 700; }
    .ledgerly-decision-summary { color: #46566d; font-size: .84rem; line-height: 1.5; margin-top: .5rem; }
    .ledgerly-recommendation {
        border-top: 1px solid #e9edf2;
        color: #536278;
        font-size: .79rem;
        line-height: 1.5;
        margin-top: .75rem;
        padding-top: .65rem;
    }
    .ledgerly-exceptions {
        background: #fff;
        border: 1px solid var(--ledgerly-line);
        border-radius: 11px;
        margin: .8rem 0;
        padding: .95rem 1.05rem;
    }
    .ledgerly-exceptions-title {
        color: var(--ledgerly-ink);
        font-size: .83rem;
        font-weight: 650;
        margin-bottom: .45rem;
    }
    .ledgerly-exception-list { color: #43536a; font-size: .81rem; line-height: 1.55; margin: 0; padding-left: 1.1rem; }
    .ledgerly-exception-list li + li { margin-top: .28rem; }
    .ledgerly-checks { margin: .65rem 0 1rem; }
    .ledgerly-checks summary {
        color: #40516a;
        cursor: pointer;
        font-size: .79rem;
        font-weight: 620;
        padding: .3rem 0;
    }
    .ledgerly-upload-intro { color: #5d6d83; font-size: .84rem; line-height: 1.45; margin: 0 0 .7rem; }
    .ledgerly-upload-heading { color: var(--ledgerly-ink); font-size: 1rem; font-weight: 680; margin: 0 0 .25rem; }
    .ledgerly-file-info {
        background: #f6f8fc;
        border: 1px solid var(--ledgerly-line);
        border-radius: 11px;
        color: var(--ledgerly-ink);
        display: grid;
        gap: .6rem;
        grid-template-columns: minmax(0, 2fr) 1fr 1fr;
        margin: .55rem 0 .8rem;
        padding: .8rem .9rem;
    }
    .ledgerly-file-label { color: #64748a; font-size: .68rem; font-weight: 650; margin-bottom: .15rem; }
    .ledgerly-file-value { color: var(--ledgerly-ink); font-size: .79rem; font-weight: 560; overflow-wrap: anywhere; }
    .ledgerly-warning {
        background: var(--ledgerly-amber-soft);
        border: 1px solid #f1e0b9;
        border-radius: 10px;
        color: #745412;
        font-size: .8rem;
        line-height: 1.45;
        margin: .55rem 0;
        padding: .65rem .8rem;
    }
    .ledgerly-record-count { color: var(--ledgerly-muted); font-size: .77rem; font-weight: 550; margin: .6rem 0; }
    .ledgerly-master-kpis {
        display: grid;
        gap: .8rem;
        grid-template-columns: repeat(2, minmax(0, 1fr));
        margin: 0 0 1rem;
    }
    .ledgerly-master-kpi {
        background: linear-gradient(135deg, #fff 0%, #f7f4ff 100%);
        border: 1px solid #e7e2f4;
        border-radius: 14px;
        box-shadow: var(--ledgerly-shadow);
        padding: .9rem 1rem;
    }
    .ledgerly-master-kpi-label {
        color: var(--ledgerly-muted);
        font-size: .75rem;
        font-weight: 650;
    }
    .ledgerly-master-kpi-value {
        color: var(--ledgerly-ink);
        font-size: 1.55rem;
        font-variant-numeric: tabular-nums;
        font-weight: 720;
        letter-spacing: -.05em;
        margin-top: .28rem;
    }
    .ledgerly-master-panel { margin: .9rem 0; }
    .ledgerly-master-note {
        background: #f1effb;
        border: 1px solid #e4e0f5;
        border-radius: 10px;
        color: #545274;
        font-size: .77rem;
        line-height: 1.45;
        margin: .5rem 0 .75rem;
        padding: .62rem .8rem;
    }
    .ledgerly-master-table { min-width: 620px; }
    .ledgerly-master-table.purchase-orders { min-width: 980px; }
    .ledgerly-master-table td { white-space: nowrap; }
    .ledgerly-master-table .description-cell {
        max-width: 19rem;
        overflow: hidden;
        text-overflow: ellipsis;
    }
    .ledgerly-master-empty {
        background: #f8f6fc;
        border: 1px dashed #d8d2e9;
        border-radius: 11px;
        color: var(--ledgerly-muted);
        padding: 1rem;
    }
    @media (max-width: 1100px) {
        .st-key-ledgerly_dashboard_grid { grid-template-columns: minmax(0, 1fr); }
    }
    @media (max-width: 900px) {
        .ledgerly-kpis { grid-template-columns: repeat(2, minmax(0, 1fr)); }
    }
    @media (max-width: 560px) {
        [data-testid="stMainBlockContainer"] { padding-top: 1.05rem; }
        .st-key-ledgerly_hero {
            border-radius: 17px;
            grid-template-columns: minmax(0, 1fr);
            padding: 1.35rem;
        }
        .ledgerly-hero-title { font-size: 2.65rem; }
        .ledgerly-hero-tagline { font-size: 1.08rem; }
        .st-key-ledgerly_hero .stButton { justify-self: start; }
        .ledgerly-kpis { gap: .55rem; }
        .ledgerly-kpi { min-height: 102px; padding: .75rem; }
        .ledgerly-kpi-value { font-size: 1.45rem; }
        .ledgerly-detail-grid { grid-template-columns: minmax(0, 1fr); }
        .ledgerly-fields { gap: .65rem; }
        .ledgerly-file-info { grid-template-columns: minmax(0, 1fr) 1fr; }
        .ledgerly-file-info > :first-child { grid-column: 1 / -1; }
        .ledgerly-title { font-size: 1.38rem; }
        .ledgerly-page .ledgerly-activity-table { display: block; min-width: 0; }
        .ledgerly-activity-table thead { display: none; }
        .ledgerly-activity-table tbody {
            display: grid;
            gap: .45rem;
            width: 100%;
        }
        .ledgerly-activity-table tr {
            border: 1px solid var(--ledgerly-line);
            border-radius: 8px;
            display: grid;
            grid-template-columns: repeat(2, minmax(0, 1fr));
            overflow: hidden;
            width: 100%;
        }
        .ledgerly-activity-table td {
            border-bottom: 0;
            min-width: 0;
            padding: .45rem .5rem;
            white-space: normal;
        }
        .ledgerly-activity-table td::before {
            color: var(--ledgerly-muted);
            content: attr(data-label);
            display: block;
            font-size: .58rem;
            font-weight: 700;
            letter-spacing: .04em;
            margin-bottom: .15rem;
            text-transform: uppercase;
        }
        .ledgerly-activity-table .numeric,
        .ledgerly-activity-table .primary-cell { white-space: normal; }
        .ledgerly-legend { gap: .4rem .55rem; }
        .ledgerly-master-kpis { gap: .55rem; }
        .ledgerly-master-kpi { padding: .75rem; }
        .ledgerly-master-kpi-value { font-size: 1.3rem; }
    }
    @media (max-width: 760px) {
        .ledgerly-history-decision-card { grid-template-columns: minmax(0, 1fr); gap: .4rem; }
        .ledgerly-history-decision-heading { align-items: center; flex-direction: row; }
        .ledgerly-history-decision-items { grid-template-columns: minmax(0, 1fr); }
    }
</style>
""",
    unsafe_allow_html=True,
)


def format_file_size(size_in_bytes):
    """Turn a file size in bytes into a short label such as '24.0 KB'."""
    if size_in_bytes < 1024:
        return f"{size_in_bytes} B"
    if size_in_bytes < 1024 * 1024:
        return f"{size_in_bytes / 1024:.1f} KB"
    return f"{size_in_bytes / (1024 * 1024):.1f} MB"


def is_pdf(uploaded_file):
    """Return True when the file name ends in .pdf and the type is not something else."""
    file_name = uploaded_file.name.lower()
    file_type = (uploaded_file.type or "").lower()
    allowed_types = {"", "application/pdf", "application/x-pdf", "application/octet-stream"}
    return file_name.endswith(".pdf") and file_type in allowed_types


def file_digest(uploaded_file):
    """Hash the file so the same PDF is recognized after a refresh."""
    return hashlib.sha256(uploaded_file.getvalue()).hexdigest()


def file_token(uploaded_file):
    """Identify the current upload so an older extraction is not reused."""
    return f"{uploaded_file.name}:{uploaded_file.size}:{file_digest(uploaded_file)}"


def load_invoice_history():
    """Read persisted decisions for the dashboard and audit trail."""
    if not HISTORY_PATH.exists():
        return [], None
    try:
        with HISTORY_PATH.open("r", encoding="utf-8") as history_file:
            history_data = json.load(history_file)
    except (OSError, json.JSONDecodeError) as exc:
        return [], str(exc)

    if not isinstance(history_data, dict) or not isinstance(
        history_data.get("invoices"), list
    ):
        return [], "The invoice history file does not contain a valid invoices list."
    if any(not isinstance(record, dict) for record in history_data["invoices"]):
        return [], "The invoice history contains a record in an unexpected format."
    return history_data["invoices"], None


def load_master_csv(path, columns):
    """Read master-data rows for display without modifying the source CSV."""
    try:
        with path.open(newline="", encoding="utf-8-sig") as csv_file:
            reader = csv.DictReader(csv_file)
            headers = reader.fieldnames or []
            missing = [column for column in columns if column not in headers]
            if missing:
                return [], f"{path.name} is missing columns: {', '.join(missing)}."
            rows = [
                {
                    column: str(row.get(column) or "").strip()
                    for column in columns
                }
                for row in reader
            ]
    except (OSError, UnicodeError, csv.Error) as exc:
        return [], str(exc)
    return rows, None


def clear_invoice_history(history_path=HISTORY_PATH):
    """Persist an empty invoice list using the history file's expected structure."""
    Path(history_path).write_text(
        json.dumps({"invoices": []}, indent=2) + "\n",
        encoding="utf-8",
    )


def decision_class(decision):
    return {
        "Approved": "approved",
        "Pending Review": "review",
        "Rejected": "rejected",
    }.get(decision, "unknown")


def status_badge(decision):
    safe_decision = html.escape(str(decision or "Unknown"))
    return (
        f'<span class="ledgerly-status {decision_class(decision)}">'
        f"{safe_decision}</span>"
    )


def check_badge(outcome):
    status, label = {
        "pass": ("approved", "Passed"),
        "fail": ("rejected", "Failed"),
        "uncertain": ("review", "Needs review"),
    }.get(outcome, ("unknown", "Unknown"))
    return (
        f'<span class="ledgerly-status {status}">{html.escape(label)}</span>'
    )


def master_status_badge(value, positive_status):
    label = str(value or "Unknown").strip()
    css_class = (
        positive_status
        if label.casefold() == positive_status
        else "unknown"
    )
    return (
        f'<span class="ledgerly-status {css_class}">'
        f"{html.escape(label.title())}</span>"
    )


def field_value(field):
    value = field.get("value")
    return "Not found" if value is None or value == "" else str(value)


def field_or_empty(invoice, key):
    field = invoice.get(key)
    if isinstance(field, dict):
        return field
    return {"value": None, "confidence": "low"}


def show_page_header(title, subtitle=None):
    subtitle_markup = (
        f'<p class="ledgerly-subtitle">{html.escape(subtitle)}</p>'
        if subtitle
        else ""
    )
    st.markdown(
        f"""
<header class="ledgerly-page ledgerly-header">
  <h1 class="ledgerly-title">{html.escape(title)}</h1>
  {subtitle_markup}
</header>
""",
        unsafe_allow_html=True,
    )


def show_field_group(title, fields, invoice):
    field_markup = []
    for label, key in fields:
        field = field_or_empty(invoice, key)
        value = html.escape(field_value(field))
        confidence = html.escape(str(field.get("confidence", "low")).title())
        field_markup.append(
            f"""
<div class="ledgerly-field">
  <div class="ledgerly-field-label">{html.escape(label)}</div>
  <div class="ledgerly-field-value">{value}</div>
  <div class="ledgerly-confidence">{confidence} confidence</div>
</div>
"""
        )
    st.markdown(
        f"""
<section class="ledgerly-page ledgerly-detail-card">
  <h2 class="ledgerly-detail-title">{html.escape(title)}</h2>
  <div class="ledgerly-fields">{''.join(field_markup)}</div>
</section>
""",
        unsafe_allow_html=True,
    )


def table_cell(field):
    value = field_value(field)
    confidence = field.get("confidence", "low")
    return f"{value} ({confidence})"


def show_line_items(line_items):
    st.markdown('<div class="ledgerly-section-title">Line items</div>', unsafe_allow_html=True)
    if not line_items:
        st.markdown(
            '<div class="ledgerly-empty">No line items were found on this invoice.</div>',
            unsafe_allow_html=True,
        )
        return

    headings = ("Description", "Quantity", "Unit price", "Tax rate", "Line total")
    rows = []
    for item in line_items:
        values = [
            table_cell(item.get(key, {"value": None, "confidence": "low"}))
            for key in ("description", "quantity", "unit_price", "tax_rate", "line_total")
        ]
        cells = "".join(
            f'<td class="{"primary-cell" if index == 0 else "numeric"}">'
            f"{html.escape(str(value))}</td>"
            for index, value in enumerate(values)
        )
        rows.append(f"<tr>{cells}</tr>")
    heading_html = "".join(f"<th>{html.escape(label)}</th>" for label in headings)
    st.markdown(
        f"""
<div class="ledgerly-page ledgerly-panel">
  <div class="ledgerly-table-wrap">
    <table class="ledgerly-table">
      <thead><tr>{heading_html}</tr></thead>
      <tbody>{''.join(rows)}</tbody>
    </table>
  </div>
</div>
""",
        unsafe_allow_html=True,
    )


def sorted_records(records):
    return sorted(
        records,
        key=lambda row: str(row.get("processed_at") or ""),
        reverse=True,
    )


def format_processed_date(value, include_time=False):
    if not value:
        return "—"
    try:
        processed_at = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return str(value)
    format_string = "%d %b %Y %H:%M %Z" if include_time else "%d %b %Y"
    return processed_at.strftime(format_string).strip()


def decision_reason_priority(reason, decision):
    normalized = reason.casefold()
    if decision == "Rejected":
        if "duplicate" in normalized or "already recorded" in normalized:
            return 120
        if "vendor" in normalized and any(
            phrase in normalized
            for phrase in ("not approved", "inactive", "not registered")
        ):
            return 115
        if "purchase order" in normalized and "not found" in normalized:
            return 110
        if (
            "exceed" in normalized
            and "remaining purchase order allowance" in normalized
        ):
            return 105
        if "total billed against" in normalized and "above the allowed" in normalized:
            return 70
        if "unit price" in normalized and "match" in normalized:
            return 90
        if any(
            phrase in normalized
            for phrase in ("does not match", "mismatch", "not a match")
        ):
            return 85
        if "not compared" in normalized or "not calculated" in normalized:
            return 30
        if "missing" in normalized or "low confidence" in normalized:
            return 50
        return 60
    if decision == "Pending Review":
        if any(field in normalized for field in ("bank account", "ifsc")):
            if any(
                phrase in normalized
                for phrase in ("mismatch", "does not match", "not a match")
            ):
                return 110
            if any(
                phrase in normalized for phrase in ("missing", "low confidence")
            ):
                return 105
        if "purchase order" in normalized and "not found" in normalized:
            return 100
        if "conflict" in normalized or "low confidence" in normalized:
            return 95
        if any(
            field in normalized for field in ("invoice total", "tax amount", "gst")
        ):
            return 90
        if "unit price" in normalized and "match" in normalized:
            return 88
        if any(
            phrase in normalized
            for phrase in ("does not match", "mismatch", "not a match")
        ):
            return 85
        if "not compared" in normalized or "not calculated" in normalized:
            return 30
        return 60
    if "duplicate" in normalized or "already recorded" in normalized:
        return 100
    if "not found" in normalized:
        return 95
    if any(
        phrase in normalized
        for phrase in ("does not match", "mismatch", "not a match")
    ):
        return 90
    if "exceed" in normalized or "above the allowed" in normalized:
        return 85
    return 50


def approval_check_priority(name):
    normalized = name.casefold()
    priorities = (
        ("vendor", 0),
        ("purchase order", 1),
        ("amount", 2),
        ("gst", 3),
        ("reconciliation", 3),
        ("line item", 4),
        ("bank account", 5),
        ("ifsc", 6),
        ("duplicate", 7),
        ("balance", 8),
        ("conflict", 9),
    )
    for phrase, priority in priorities:
        if phrase in normalized:
            return priority
    return len(priorities)


def decision_detail_items(record):
    stored_reasons = (
        [] if record.get("decision") == "Approved" else record.get("reasons")
    )
    if isinstance(stored_reasons, str):
        stored_reasons = [stored_reasons]
    if not isinstance(stored_reasons, (list, tuple)):
        stored_reasons = []
    reasons = [
        reason.strip()
        for reason in stored_reasons
        if isinstance(reason, str) and reason.strip()
    ]

    if not reasons:
        checks = record.get("checks")
        if isinstance(checks, list):
            is_approved = record.get("decision") == "Approved"
            check_details = []
            for index, check in enumerate(checks):
                if not isinstance(check, dict):
                    continue
                is_passing = check.get("outcome") == "pass"
                if is_passing == is_approved:
                    detail = check.get("detail") or check.get("name")
                    if isinstance(detail, str) and detail.strip():
                        check_details.append(
                            (
                                index,
                                str(check.get("name") or ""),
                                detail.strip(),
                            )
                        )
            if is_approved:
                check_details.sort(
                    key=lambda item: (
                        approval_check_priority(item[1]),
                        item[0],
                    )
                )
            else:
                check_details.sort(
                    key=lambda item: (
                        -decision_reason_priority(item[2], record.get("decision")),
                        item[0],
                    )
                )
            reasons = [detail for _, _, detail in check_details]

    hard_failure_reasons = []
    if record.get("decision") == "Rejected":
        checks = record.get("checks")
        if isinstance(checks, list):
            hard_failure_reasons = list(
                dict.fromkeys(
                    check["detail"]
                    for check in checks
                    if isinstance(check, dict)
                    and check.get("hard_failure")
                    and isinstance(check.get("detail"), str)
                    and check["detail"].strip()
                )
            )
            if hard_failure_reasons:
                reasons = hard_failure_reasons + [
                    reason for reason in reasons if reason not in hard_failure_reasons
                ]

    if len(reasons) > 3:
        reasons = [
            reason
            for _, reason in sorted(
                enumerate(reasons),
                key=lambda item: (
                    -int(item[1] in hard_failure_reasons),
                    -decision_reason_priority(item[1], record.get("decision")),
                    item[0],
                ),
            )[:3]
        ]
    return reasons[:3]


def decision_summary_markup(record):
    decision = record.get("decision") or "Unknown"
    style = decision_class(decision)
    titles = {
        "Approved": "Approval Checks",
        "Pending Review": "Issues Requiring Attention",
        "Rejected": "Rejection Reasons",
    }
    indicators = {
        "approved": "✓",
        "review": "!",
        "rejected": "×",
        "unknown": "•",
    }
    details = decision_detail_items(record)
    if details:
        content = "".join(
            '<div class="ledgerly-history-decision-item">'
            f'<span class="ledgerly-history-decision-indicator" aria-hidden="true">{indicators[style]}</span>'
            f"<span>{html.escape(detail)}</span></div>"
            for detail in details
        )
    else:
        content = (
            '<div class="ledgerly-history-decision-unavailable">'
            "Decision details unavailable</div>"
        )
    title = titles.get(decision, "Decision Summary")
    return (
        f'<section class="ledgerly-history-decision-card {style}">'
        '<div class="ledgerly-history-decision-heading">'
        f'<span class="ledgerly-history-decision-title">{title}</span>'
        f"{status_badge(decision)}</div>"
        f'<div class="ledgerly-history-decision-items">{content}</div>'
        "</section>"
    )


def show_history_table(records, detailed=False):
    if not records:
        st.markdown(
            '<div class="ledgerly-empty">No invoices have been processed yet.</div>',
            unsafe_allow_html=True,
        )
        return

    columns = [
        ("Invoice", lambda row: row.get("invoice_number") or "—", "primary-cell"),
        ("Vendor", lambda row: row.get("vendor_name") or "—", ""),
        ("PO number", lambda row: row.get("po_number") or "—", ""),
        ("Amount", lambda row: row.get("amount") or "—", "numeric"),
        ("Status", lambda row: row.get("decision") or "Unknown", ""),
        (
            "Date",
            lambda row: format_processed_date(
                row.get("processed_at"),
                include_time=detailed,
            ),
            "numeric",
        ),
    ]
    if detailed:
        columns.append(("Source file", lambda row: row.get("file_name") or "—", ""))

    headers = "".join(f"<th>{html.escape(name)}</th>" for name, _, _ in columns)
    rows = []
    for record in sorted_records(records):
        cells = []
        for name, getter, class_name in columns:
            value = getter(record)
            if name == "Status":
                content = status_badge(value)
            else:
                content = html.escape(str(value))
            classes = f' class="{class_name}"' if class_name else ""
            cells.append(f"<td{classes}>{content}</td>")
        rows.append(f"<tr>{''.join(cells)}</tr>")
        rows.append(
            f'<tr class="ledgerly-history-summary-row"><td colspan="{len(columns)}">'
            f"{decision_summary_markup(record)}</td></tr>"
        )

    st.markdown(
        f"""
<div class="ledgerly-page ledgerly-table-wrap">
  <table class="ledgerly-table">
    <thead><tr>{headers}</tr></thead>
    <tbody>{''.join(rows)}</tbody>
  </table>
</div>
""",
        unsafe_allow_html=True,
    )


def show_dashboard(records):
    with st.container(key="ledgerly_hero"):
        st.markdown(
            """
<div class="ledgerly-hero-copy">
  <div class="ledgerly-hero-eyebrow">INTELLIGENT ACCOUNTS PAYABLE</div>
  <h1 class="ledgerly-hero-title">LEDGERLY</h1>
  <div class="ledgerly-hero-tagline">Invoice operations, simplified.</div>
  <p class="ledgerly-hero-description">
    Extract invoice details with AI, validate them against your vendor and
    purchase-order records, and manage decisions with a clear audit trail.
  </p>
</div>
""",
            unsafe_allow_html=True,
        )
        st.button(
            "Process an invoice",
            key="ledgerly_hero_process",
            type="primary",
            on_click=navigate_to_page,
            args=("process",),
        )

    counts = {
        decision: sum(record.get("decision") == decision for record in records)
        for decision in DECISIONS
    }
    total = len(records)
    kpis = (
        ("Invoices processed", total, "≡", ""),
        ("Approved", counts["Approved"], "✓", "approved"),
        ("Pending review", counts["Pending Review"], "◷", "review"),
        ("Rejected", counts["Rejected"], "!", "rejected"),
    )
    kpi_markup = "".join(
        f"""
<article class="ledgerly-kpi">
  <div class="ledgerly-kpi-top">
    <span>{html.escape(label)}</span>
    <span class="ledgerly-kpi-icon {icon_class}" aria-hidden="true">{icon}</span>
  </div>
  <div class="ledgerly-kpi-value">{value:,}</div>
</article>
"""
        for label, value, icon, icon_class in kpis
    )
    st.markdown(
        f'<section class="ledgerly-page ledgerly-kpis">{kpi_markup}</section>',
        unsafe_allow_html=True,
    )

    unknown_count = total - sum(counts.values())
    distribution = [
        ("Approved", counts["Approved"], "approved"),
        ("Pending review", counts["Pending Review"], "review"),
        ("Rejected", counts["Rejected"], "rejected"),
        ("Other", unknown_count, "unknown"),
    ]
    if total:
        segments = "".join(
            f'<span class="ledgerly-bar-segment {css_class}" '
            f'style="width:{count / total * 100:.2f}%"></span>'
            for _, count, css_class in distribution
            if count
        )
        legend = "".join(
            f"""
<div class="ledgerly-legend-row">
  <span class="ledgerly-legend-dot {css_class}"></span>
  <span>{html.escape(label)}</span>
  <span class="ledgerly-legend-count">{count}</span>
</div>
"""
            for label, count, css_class in distribution
            if count or label != "Other"
        )
        distribution_markup = (
            f'<div class="ledgerly-distribution"><div class="ledgerly-bar">{segments}</div>'
            f'<div class="ledgerly-legend">{legend}</div></div>'
        )
    else:
        distribution_markup = (
            '<div class="ledgerly-empty">Approval distribution will appear when invoices are recorded.</div>'
        )

    recent = sorted_records(records)[:6]
    if recent:
        activity_markup = (
            '<div class="ledgerly-page ledgerly-panel">'
            '<div class="ledgerly-panel-heading"><h2 class="ledgerly-panel-title">'
            "Recent activity</h2></div>"
        )
        activity_markup += (
            '<div class="ledgerly-table-wrap"><table class="ledgerly-table '
            'ledgerly-activity-table"><colgroup><col style="width:16%">'
            '<col style="width:20%"><col style="width:15%">'
            '<col style="width:15%"><col style="width:20%">'
            '<col style="width:14%"></colgroup><thead><tr>'
            "<th>Invoice</th><th>Vendor</th><th>PO number</th><th>Amount</th>"
            "<th>Status</th><th>Date</th></tr></thead><tbody>"
        )
        for record in recent:
            invoice_number = html.escape(str(record.get("invoice_number") or "—"))
            vendor = html.escape(str(record.get("vendor_name") or "—"))
            po_number = html.escape(str(record.get("po_number") or "—"))
            amount = html.escape(str(record.get("amount") or "—"))
            decision = record.get("decision") or "Unknown"
            date = html.escape(format_processed_date(record.get("processed_at")))
            activity_markup += (
                "<tr>"
                f'<td class="primary-cell" data-label="Invoice" title="{invoice_number}">{invoice_number}</td>'
                f'<td data-label="Vendor" title="{vendor}">{vendor}</td>'
                f'<td data-label="PO number" title="{po_number}">{po_number}</td>'
                f'<td class="numeric" data-label="Amount" title="{amount}">{amount}</td>'
                f'<td class="status-cell" data-label="Status">{status_badge(decision)}</td>'
                f'<td class="numeric" data-label="Date" title="{date}">{date}</td>'
                "</tr>"
            )
        activity_markup += "</tbody></table></div></div>"
    else:
        activity_markup = (
            '<section class="ledgerly-page ledgerly-panel">'
            '<div class="ledgerly-panel-heading"><h2 class="ledgerly-panel-title">Recent activity</h2></div>'
            '<div class="ledgerly-empty">No invoice activity yet.</div></section>'
        )

    with st.container(key="ledgerly_dashboard_grid"):
        with st.container(key="ledgerly_activity_panel"):
            st.markdown(activity_markup, unsafe_allow_html=True)
        with st.container(key="ledgerly_breakdown_panel"):
            st.markdown(
                f"""
<div class="ledgerly-panel-heading">
  <h2 class="ledgerly-panel-title">Processing breakdown</h2>
</div>
{distribution_markup}
""",
                unsafe_allow_html=True,
            )
            st.button(
                "Process an invoice",
                key="ledgerly_breakdown_process",
                use_container_width=True,
                on_click=navigate_to_page,
                args=("process",),
            )
    show_needs_attention(records)


def show_needs_attention(records):
    pending = sorted_records(
        [record for record in records if record.get("decision") == "Pending Review"]
    )
    if not pending:
        content = (
            '<div class="ledgerly-attention-empty">'
            '<span class="ledgerly-attention-check" aria-hidden="true">✓</span>'
            "<span>No pending review invoices.</span></div>"
        )
    else:
        rows = []
        for record in pending:
            invoice_number = html.escape(str(record.get("invoice_number") or "—"))
            vendor = html.escape(str(record.get("vendor_name") or "—"))
            reasons = record.get("reasons") or []
            if isinstance(reasons, str):
                reasons = [reasons]
            if not isinstance(reasons, (list, tuple)):
                reasons = []
            reason_texts = [str(reason).strip() for reason in reasons if str(reason).strip()]
            if reason_texts:
                reason_markup = "".join(
                    f'<div class="ledgerly-attention-reason">{html.escape(reason)}</div>'
                    for reason in reason_texts
                )
            else:
                reason_markup = (
                    '<span class="ledgerly-muted-cell">Reason not recorded in history.</span>'
                )
            rows.append(
                "<tr>"
                f'<td class="primary-cell">{invoice_number}</td>'
                f"<td>{vendor}</td><td>{reason_markup}</td>"
                "</tr>"
            )
        content = (
            '<div class="ledgerly-table-wrap"><table class="ledgerly-table '
            'ledgerly-attention-table"><colgroup><col style="width:22%">'
            '<col style="width:24%"><col style="width:54%"></colgroup>'
            "<thead><tr><th>Invoice</th><th>Vendor</th><th>Reason</th></tr></thead>"
            f"<tbody>{''.join(rows)}</tbody></table></div>"
        )

    st.markdown(
        f"""
<section class="ledgerly-page ledgerly-panel">
  <div class="ledgerly-panel-heading">
    <h2 class="ledgerly-panel-title">Needs attention</h2>
  </div>
  {content}
</section>
""",
        unsafe_allow_html=True,
    )


def show_validation(validation):
    decision = validation.get("decision") or "Pending Review"
    reasons = validation.get("reasons") or []
    if decision == "Approved":
        summary = "All required validation checks passed."
        action = "No validation exception was found. Continue with your standard payment workflow."
    elif decision == "Rejected":
        summary = "A blocking validation rule failed. Do not proceed with payment."
        action = "Do not pay this invoice. Resolve the rejection with the supplier or correct the source record before resubmission."
    else:
        summary = "One or more checks need finance team review before payment."
        action = "Hold payment and confirm the exception against the supplier or purchase order records."
    status_type = decision_class(decision)
    st.markdown(
        f"""
<section class="ledgerly-page ledgerly-decision-card {status_type}">
  <div class="ledgerly-decision-top">
    <span class="ledgerly-decision-heading">Validation decision</span>
    {status_badge(decision)}
  </div>
  <div class="ledgerly-decision-summary">{html.escape(summary)}</div>
  <div class="ledgerly-recommendation"><strong>Recommended action:</strong> {html.escape(action)}</div>
</section>
""",
        unsafe_allow_html=True,
    )

    if reasons:
        reason_list = "".join(
            f"<li>{html.escape(str(reason))}</li>" for reason in reasons
        )
        st.markdown(
            f"""
<section class="ledgerly-page ledgerly-exceptions">
  <div class="ledgerly-exceptions-title">Exceptions to review</div>
  <ul class="ledgerly-exception-list">{reason_list}</ul>
</section>
""",
            unsafe_allow_html=True,
        )

    checks = validation.get("checks") or []
    if checks:
        rows = []
        for item in checks:
            outcome = item.get("outcome")
            rows.append(
                "<tr>"
                f'<td class="primary-cell">{html.escape(str(item.get("name") or "Check"))}</td>'
                f"<td>{check_badge(outcome)}</td>"
                f'<td>{html.escape(str(item.get("detail") or ""))}</td>'
                "</tr>"
            )
        st.markdown(
            f"""
<details class="ledgerly-page ledgerly-checks">
  <summary>View validation checks ({len(checks)})</summary>
  <div class="ledgerly-table-wrap"><table class="ledgerly-table">
    <thead><tr><th>Check</th><th>Result</th><th>Details</th></tr></thead>
    <tbody>{''.join(rows)}</tbody>
  </table></div>
</details>
""",
            unsafe_allow_html=True,
        )
    if validation.get("recorded"):
        st.caption("Decision recorded in invoice history.")
    else:
        st.caption("Decision was not recorded because validation could not use the records.")


def show_extraction(result, validation):
    if not result.get("ok"):
        st.error(result.get("error") or "The invoice could not be extracted.")
        return

    if result.get("source") == "demo":
        st.warning("DEMO FALLBACK — CACHED EXTRACTION, NOT LIVE AI")

    invoice = result.get("invoice") or {}
    if validation:
        show_validation(validation)

    warnings = invoice.get("extraction_warnings") or []
    if invoice.get("has_conflicts") or warnings:
        warning_text = warnings or ["The invoice contains conflicting or ambiguous information."]
        warning_markup = "".join(
            f"<div>{html.escape(str(warning))}</div>" for warning in warning_text
        )
        st.markdown(
            f'<section class="ledgerly-page ledgerly-warning">{warning_markup}</section>',
            unsafe_allow_html=True,
        )

    groups = (
        (
            "Vendor",
            (("Vendor name", "vendor_name"), ("Vendor ID", "vendor_id")),
        ),
        (
            "Invoice & purchase order",
            (
                ("Invoice number", "invoice_number"),
                ("Invoice date", "invoice_date"),
                ("Due date", "due_date"),
                ("PO number", "po_number"),
            ),
        ),
        (
            "Amounts",
            (
                ("Currency", "currency"),
                ("Subtotal", "subtotal"),
                ("Tax", "tax_amount"),
                ("Total", "total_amount"),
            ),
        ),
        (
            "Payment details",
            (("Bank account", "bank_account"), ("IFSC code", "ifsc_code")),
        ),
    )
    group_markup = []
    for title, fields in groups:
        inner = []
        for label, key in fields:
            field = field_or_empty(invoice, key)
            inner.append(
                f"""
<div class="ledgerly-field">
  <div class="ledgerly-field-label">{html.escape(label)}</div>
  <div class="ledgerly-field-value">{html.escape(field_value(field))}</div>
  <div class="ledgerly-confidence">{html.escape(str(field.get("confidence", "low")).title())} confidence</div>
</div>
"""
            )
        group_markup.append(
            f'<section class="ledgerly-detail-card"><h2 class="ledgerly-detail-title">{html.escape(title)}</h2>'
            f'<div class="ledgerly-fields">{"".join(inner)}</div></section>'
        )
    st.markdown(
        f'<div class="ledgerly-page ledgerly-detail-grid">{"".join(group_markup)}</div>',
        unsafe_allow_html=True,
    )
    show_line_items(invoice.get("line_items") or [])


def show_upload():
    show_page_header("Process an invoice")
    st.markdown(
        """
<section class="ledgerly-page ledgerly-upload-card" style="padding:1rem 1.1rem;margin-bottom:.9rem">
  <h2 class="ledgerly-upload-heading">Upload invoice PDF</h2>
  <p class="ledgerly-upload-intro">PDF files only · Maximum 20 MB</p>
</section>
""",
        unsafe_allow_html=True,
    )
    uploaded_file = st.file_uploader(
        "Invoice PDF",
        type=["pdf"],
        accept_multiple_files=False,
        label_visibility="collapsed",
    )

    if uploaded_file is None:
        st.session_state.extraction_file_token = None
        st.session_state.extraction_result = None
        st.session_state.validation_result = None
    elif not is_pdf(uploaded_file):
        st.warning(f'"{uploaded_file.name}" is not a PDF.')
    else:
        current_token = file_token(uploaded_file)
        if st.session_state.get("extraction_file_token") != current_token:
            st.session_state.extraction_file_token = current_token
            st.session_state.extraction_result = None
            st.session_state.validation_result = None

        st.markdown(
            f"""
<section class="ledgerly-page ledgerly-file-info">
  <div><div class="ledgerly-file-label">Selected file</div><div class="ledgerly-file-value">{html.escape(uploaded_file.name)}</div></div>
  <div><div class="ledgerly-file-label">File size</div><div class="ledgerly-file-value">{format_file_size(uploaded_file.size)}</div></div>
  <div><div class="ledgerly-file-label">File type</div><div class="ledgerly-file-value">PDF document</div></div>
</section>
""",
            unsafe_allow_html=True,
        )
        previous_result = st.session_state.get("extraction_result")
        button_label = (
            "Retry extraction"
            if previous_result is not None and not previous_result.get("ok")
            else "Extract & validate invoice"
        )
        if st.button(button_label, type="primary"):
            with st.status("Sending invoice to Gemini...", expanded=True) as progress:
                extraction, validation = process_uploaded_invoice(
                    uploaded_file,
                    file_sha256=file_digest(uploaded_file),
                    progress_callback=lambda message: progress.update(
                        label=message,
                        state="running",
                    ),
                )
                if extraction.get("ok"):
                    if extraction.get("source") == "demo":
                        progress.update(
                            label="Cached demo extraction validated.",
                            state="complete",
                        )
                    else:
                        progress.update(
                            label="Invoice extraction and validation complete.",
                            state="complete",
                        )
                else:
                    progress.update(
                        label="Extraction failed. Review the message below or retry.",
                        state="error",
                    )
            st.session_state.extraction_result = extraction
            st.session_state.validation_result = validation
            st.rerun()

    extraction_result = st.session_state.get("extraction_result")
    if extraction_result is not None:
        st.markdown('<div class="ledgerly-section-title">Invoice review</div>', unsafe_allow_html=True)
        show_extraction(
            extraction_result,
            st.session_state.get("validation_result"),
        )


def show_history(records):
    show_page_header("Invoice history")
    left, right = st.columns([1, 2])
    with left:
        status_filter = st.selectbox(
            "Decision",
            ("All decisions", *DECISIONS),
        )
    with right:
        search = st.text_input(
            "Search",
            placeholder="Invoice number, vendor, PO or file",
        )

    action_col, _ = st.columns([1, 5])
    with action_col:
        if st.button(
            "Clear Invoice History",
            type="secondary",
            key="clear_invoice_history",
        ):
            st.session_state["confirm_clear_invoice_history"] = True

    if st.session_state.get("confirm_clear_invoice_history", False):
        st.warning("Are you sure? This will permanently clear all invoice history.")
        cancel_col, confirm_col, _ = st.columns([1, 1, 4])
        with cancel_col:
            if st.button("Cancel", key="cancel_clear_invoice_history"):
                st.session_state["confirm_clear_invoice_history"] = False
        with confirm_col:
            if st.button("Confirm clear", key="confirm_clear_invoice_history_action"):
                try:
                    clear_invoice_history()
                except OSError as exc:
                    st.error(f"Unable to clear invoice history: {exc}")
                else:
                    records = []
                    st.session_state["confirm_clear_invoice_history"] = False
                    st.success("Invoice history cleared.")

    filtered = records
    if status_filter != "All decisions":
        filtered = [
            record for record in filtered if record.get("decision") == status_filter
        ]
    search_value = search.strip().casefold()
    if search_value:
        searchable_keys = ("invoice_number", "vendor_name", "po_number", "file_name")
        filtered = [
            record
            for record in filtered
            if any(
                search_value in str(record.get(key) or "").casefold()
                for key in searchable_keys
            )
        ]

    st.markdown(
        f'<div class="ledgerly-record-count">{len(filtered):,} invoice record'
        f'{"s" if len(filtered) != 1 else ""}</div>',
        unsafe_allow_html=True,
    )
    show_history_table(filtered, detailed=True)


def show_master_data_page():
    show_page_header(
        "Vendors & Purchase Orders",
        "Read-only master data currently used by invoice validation.",
    )
    vendor_columns = ("vendor_id", "vendor_name", "email", "status")
    purchase_order_columns = (
        "po_number",
        "vendor_id",
        "description",
        "quantity",
        "unit_price",
        "amount",
        "tax_rate",
        "tolerance_percent",
        "status",
    )
    vendors, vendor_error = load_master_csv(VENDORS_PATH, vendor_columns)
    purchase_orders, purchase_order_error = load_master_csv(
        PURCHASE_ORDERS_PATH,
        purchase_order_columns,
    )

    if vendor_error:
        st.error(f"Unable to load vendor master data: {vendor_error}")
    if purchase_order_error:
        st.error(f"Unable to load purchase-order master data: {purchase_order_error}")

    if not vendor_error and not purchase_order_error:
        open_purchase_orders = sum(
            row["status"].casefold() == "open" for row in purchase_orders
        )
        st.markdown(
            f"""
<section class="ledgerly-page ledgerly-master-kpis">
  <article class="ledgerly-master-kpi">
    <div class="ledgerly-master-kpi-label">Vendors in master data</div>
    <div class="ledgerly-master-kpi-value">{len(vendors):,}</div>
  </article>
  <article class="ledgerly-master-kpi">
    <div class="ledgerly-master-kpi-label">Open purchase orders</div>
    <div class="ledgerly-master-kpi-value">{open_purchase_orders:,}</div>
  </article>
</section>
""",
            unsafe_allow_html=True,
        )

    if not vendor_error:
        vendor_rows = "".join(
            "<tr>"
            f'<td class="primary-cell">{html.escape(row["vendor_id"])}</td>'
            f"<td>{html.escape(row['vendor_name'])}</td>"
            f'<td class="ledgerly-master-contact">{html.escape(row["email"])}</td>'
            f'<td>{master_status_badge(row["status"], "approved")}</td>'
            "</tr>"
            for row in vendors
        )
        vendor_content = (
            f"""
<div class="ledgerly-table-wrap">
  <table class="ledgerly-table ledgerly-master-table">
    <thead><tr><th>Vendor ID</th><th>Vendor</th><th>Contact</th><th>Approval status</th></tr></thead>
    <tbody>{vendor_rows}</tbody>
  </table>
</div>
"""
            if vendors
            else '<div class="ledgerly-master-empty">No vendor records are available.</div>'
        )
        st.markdown(
            f"""
<section class="ledgerly-page ledgerly-panel ledgerly-master-panel">
  <div class="ledgerly-panel-heading">
    <h2 class="ledgerly-panel-title">Vendor directory</h2>
  </div>
  <div class="ledgerly-master-note">
    Payment account and IFSC fields are not shown in this overview.
  </div>
  {vendor_content}
</section>
""",
            unsafe_allow_html=True,
        )

    if not purchase_order_error:
        vendor_names = {
            row["vendor_id"]: row["vendor_name"]
            for row in vendors
        }
        purchase_order_rows = "".join(
            "<tr>"
            f'<td class="primary-cell">{html.escape(row["po_number"])}</td>'
            f"<td>{html.escape(row['vendor_id'])}</td>"
            f"<td>{html.escape(vendor_names.get(row['vendor_id'], '—'))}</td>"
            f'<td class="description-cell" title="{html.escape(row["description"])}">{html.escape(row["description"])}</td>'
            f'<td class="numeric">{html.escape(row["quantity"])}</td>'
            f'<td class="numeric">{html.escape(row["unit_price"])}</td>'
            f'<td class="numeric">{html.escape(row["amount"])}</td>'
            f'<td class="numeric">{html.escape(row["tax_rate"])}%</td>'
            f'<td class="numeric">{html.escape(row["tolerance_percent"])}%</td>'
            f'<td>{master_status_badge(row["status"], "open")}</td>'
            "</tr>"
            for row in purchase_orders
        )
        purchase_order_content = (
            f"""
<div class="ledgerly-table-wrap">
  <table class="ledgerly-table ledgerly-master-table purchase-orders">
    <thead><tr>
      <th>PO number</th><th>Vendor ID</th><th>Vendor</th><th>Description</th>
      <th>Quantity</th><th>Unit price</th><th>Amount (pre-tax)</th>
      <th>GST</th><th>Tolerance</th><th>Status</th>
    </tr></thead>
    <tbody>{purchase_order_rows}</tbody>
  </table>
</div>
"""
            if purchase_orders
            else '<div class="ledgerly-master-empty">No purchase orders are available.</div>'
        )
        st.markdown(
            f"""
<section class="ledgerly-page ledgerly-panel ledgerly-master-panel">
  <div class="ledgerly-panel-heading">
    <h2 class="ledgerly-panel-title">Purchase order register</h2>
  </div>
  {purchase_order_content}
</section>
""",
            unsafe_allow_html=True,
        )


def navigate_to_page(page):
    st.query_params["page"] = page


def show_sidebar(page):
    pages = (
        ("overview", "Overview", "⌂"),
        ("process", "Process invoice", "+"),
        ("history", "Invoice history", "≡"),
        ("master_data", "Vendors & POs", "▦"),
    )
    st.sidebar.markdown(
        """
<div class="ledgerly-sidebar">
  <div class="ledgerly-brand">
    <span class="ledgerly-brand-mark" aria-hidden="true">
      <svg viewBox="0 0 28 28" focusable="false">
        <path d="M6.5 4v18h16" fill="none" stroke="#172337" stroke-linecap="round" stroke-linejoin="round" stroke-width="2.3"/>
        <path d="M12.5 8.5h10M12.5 13h10M12.5 17.5h5.5" fill="none" stroke="#5876c5" stroke-linecap="round" stroke-width="1.7"/>
      </svg>
    </span>
    <span>Ledgerly</span>
  </div>
</div>
""",
        unsafe_allow_html=True,
    )
    with st.sidebar:
        with st.container(key="ledgerly_sidebar_nav"):
            for key, label, icon in pages:
                item_key = (
                    "ledgerly_sidebar_nav_active"
                    if page == key
                    else f"ledgerly_sidebar_nav_item_{key}"
                )
                with st.container(key=item_key):
                    st.button(
                        f"{icon}  {label}",
                        key=f"ledgerly_sidebar_button_{key}",
                        type="tertiary",
                        use_container_width=True,
                        on_click=navigate_to_page,
                        args=(key,),
                    )


def main():
    records, history_error = load_invoice_history()
    page = st.query_params.get("page", "overview")
    if page not in {"overview", "process", "history", "master_data"}:
        page = "overview"
    show_sidebar(page)

    if history_error:
        st.error(f"Unable to load invoice history: {history_error}")

    if page == "process":
        show_upload()
    elif page == "history":
        show_history(records)
    elif page == "master_data":
        show_master_data_page()
    else:
        show_dashboard(records)


main()
