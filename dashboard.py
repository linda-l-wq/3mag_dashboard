import io
import json
from datetime import datetime, timedelta
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import pandas as pd
import plotly.express as px
import requests
import streamlit as st
from google.oauth2 import service_account
from googleapiclient.discovery import build

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.platypus import (
    HRFlowable,
    Image,
    Paragraph,
    SimpleDocTemplate,
    Table,
    TableStyle,
)

# ==========================================
# 0. SEITEN-KONFIGURATION
# ==========================================
st.set_page_config(page_title="SEO Dashboard", page_icon="📈", layout="wide")

# ==========================================
# 1. DATEN AUS DEM TRESOR LADEN
# ==========================================
try:
  CLIENT_DOMAIN = str(st.secrets["client_domain"]).strip()
  APP_PASSWORD = str(st.secrets["app_password"])
  AHREFS_KEY = str(st.secrets["ahrefs_api_key"]).strip()
  AHREFS_PROJECT_ID = str(st.secrets["ahrefs_project_id"]).strip()
  GSC_JSON_RAW = st.secrets["gsc_json"]
except KeyError as e:
  st.error(f"Fehler im Tresor (Secrets): Der Schlüssel '{e}' fehlt!")
  st.stop()
