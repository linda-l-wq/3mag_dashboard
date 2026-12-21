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

# Matomo ist optional: Ohne diese drei Werte bleibt der bisherige Report nutzbar.
MATOMO_URL = str(st.secrets.get("matomo_url", "")).strip().rstrip("/")
MATOMO_SITE_ID = str(st.secrets.get("matomo_site_id", "")).strip()
MATOMO_TOKEN_AUTH = str(st.secrets.get("matomo_token_auth", "")).strip()
MATOMO_ENABLED = bool(MATOMO_URL and MATOMO_SITE_ID and MATOMO_TOKEN_AUTH)

# ==========================================
# 2. PASSWORT-SCHUTZ
# ==========================================
st.title("🔒 Login")
eingabe = st.text_input("Passwort:", type="password")

if eingabe != APP_PASSWORD:
  st.warning("Warten auf korrektes Passwort...")
  st.stop()


# ==========================================
# HILFSFUNKTIONEN
# ==========================================
def calc_pct_str(curr, prev):
  if prev == 0 and curr == 0:
    return "0.0%"
  if prev == 0 and curr > 0:
    return "+100% (Neu)"
  return f"{((curr - prev) / prev) * 100:+.1f}%"


def parse_gsc_credentials(raw_creds):
  if isinstance(raw_creds, dict):
    creds_dict = dict(raw_creds)
  else:
    creds_dict = json.loads(str(raw_creds), strict=False)

  if "private_key" in creds_dict and isinstance(creds_dict["private_key"], str):
    creds_dict["private_key"] = creds_dict["private_key"].replace("\\n", "\n")

  return service_account.Credentials.from_service_account_info(
      creds_dict,
      scopes=["https://www.googleapis.com/auth/webmasters.readonly"],
  )


def generate_gsc_chart_bytes(df_trend):
  fig, ax = plt.subplots(figsize=(5.8, 2.3), dpi=200)
  if df_trend is not None and not df_trend.empty:
    ax.plot(
        df_trend["date"],
        df_trend["clicks"],
        color="#4A90E2",
        linewidth=1.8,
        marker="o",
        markersize=3.5,
        markerfacecolor="#4A90E2",
        markeredgecolor="#4A90E2",
        label="Traffic",
    )

  fig.patch.set_facecolor("#ffffff")
  ax.set_facecolor("#ffffff")
  ax.grid(axis="y", color="#E5E7EB", linestyle="-", linewidth=0.8, alpha=0.8)
  for spine in ["top", "right", "left", "bottom"]:
    ax.spines[spine].set_visible(False)

  ax.tick_params(axis="both", colors="#6B7280", labelsize=7)
  ax.xaxis.set_major_formatter(mdates.DateFormatter("%b %d"))
  ax.set_xlabel("Datum", fontsize=7.5, color="#6B7280", labelpad=4)
  ax.set_ylabel("Organischer Traffic", fontsize=7.5, color="#6B7280", labelpad=4)
  ax.set_title(
      "Organischer Traffic (GSC - Letzte 90 Tage)",
      fontsize=8.5,
      fontweight="bold",
      color="#1F2937",
      loc="left",
      pad=10,
  )

  plt.tight_layout()
  buf = io.BytesIO()
  plt.savefig(buf, format="png", dpi=200, bbox_inches="tight")
  plt.close(fig)
  buf.seek(0)
  return buf


def generate_kw_bar_bytes(df_display):
  p1_3 = len(df_display[df_display["Position"].between(1, 3)])
  p4_10 = len(df_display[df_display["Position"].between(4, 10)])
  p11_20 = len(df_display[df_display["Position"].between(11, 20)])
  p21_plus = len(df_display[df_display["Position"] > 20])

  categories = ["Top 1-3", "Top 4-10", "Top 11-20", "21+"]
  counts = [p1_3, p4_10, p11_20, p21_plus]
  colors_list = ["#16A34A", "#2563EB", "#F59E0B", "#94A3B8"]

  fig, ax = plt.subplots(figsize=(2.8, 2.3), dpi=200)
  bars = ax.barh(
      categories[::-1], counts[::-1], color=colors_list[::-1], height=0.55
  )

  max_val = max(counts) if max(counts) > 0 else 1
  for bar in bars:
    width = bar.get_width()
    ax.text(
        width + (max_val * 0.05),
        bar.get_y() + bar.get_height() / 2,
        f"{int(width)}",
        va="center",
        ha="left",
        fontsize=8,
        fontweight="bold",
        color="#0F172A",
    )

  ax.set_facecolor("#ffffff")
  fig.patch.set_facecolor("#ffffff")
  for spine in ["top", "right", "bottom"]:
    ax.spines[spine].set_visible(False)
  ax.spines["left"].set_color("#CBD5E1")
  ax.xaxis.set_visible(False)
  ax.tick_params(axis="y", colors="#0F172A", labelsize=8)
  ax.set_xlim(0, max_val * 1.3)
  ax.set_title(
      "Keyword-Verteilung",
      fontsize=8.5,
      fontweight="bold",
      color="#1F2937",
      pad=10,
  )

  plt.tight_layout()
  buf = io.BytesIO()
  plt.savefig(buf, format="png", dpi=200, bbox_inches="tight")
  plt.close(fig)
  buf.seek(0)
  return buf


@st.cache_data(ttl=1800)
def load_matomo_report(matomo_url, site_id, token_auth):
  """Lädt Matomo-KPIs, Tagesverlauf, Top-Seiten, Kanäle und Social-Media-Quellen."""
  endpoint = f"{matomo_url}/index.php"

  def api_call(method, **params):
    payload = {
        "module": "API",
        "method": method,
        "idSite": site_id,
        "period": params.pop("period", "range"),
        "date": params.pop("date", "last30"),
        "format": "JSON",
        "token_auth": token_auth,
        "language": "de",
        **params,
    }
    response = requests.post(endpoint, data=payload, timeout=30)
    if response.status_code >= 400:
      detail = response.text.strip()[:300]
      raise RuntimeError(
          f"Matomo HTTP {response.status_code} bei {method}:"
          f" {detail or 'Bad Request'}"
      )
    result = response.json()
    if isinstance(result, dict) and result.get("result") == "error":
      raise RuntimeError(result.get("message", "Unbekannter Matomo-API-Fehler"))
    return result

  def clean_num(val):
    if isinstance(val, (int, float)):
      return float(val)
    if isinstance(val, str):
      cleaned = val.strip().rstrip("%").replace(",", ".")
      try:
        return float(cleaned)
      except ValueError:
        return 0.0
    return 0.0

  def unwrap_list(raw):
    if isinstance(raw, list):
      return raw
    if isinstance(raw, dict):
      first_val = next(iter(raw.values()), [])
      return first_val if isinstance(first_val, list) else []
    return []

  # 1. Tageswerte über VisitsSummary.get laden
  daily_summary = api_call("VisitsSummary.get", period="day", date="last30")

  range_summary = {}
  try:
    raw_range = api_call("VisitsSummary.get", period="range", date="last30")
    if isinstance(raw_range, dict):
      range_summary = raw_range
  except Exception:
    range_summary = {}

  trend_rows = []
  sum_visits = 0.0
  sum_uniq_daily = 0.0
  sum_actions = 0.0
  sum_bounces = 0.0
  sum_time_spent = 0.0

  if isinstance(daily_summary, dict):
    for day_str, day_data in daily_summary.items():
      if isinstance(day_data, dict):
        v = clean_num(day_data.get("nb_visits", 0))
        u = clean_num(day_data.get("nb_uniq_visitors", 0))
        a = clean_num(day_data.get("nb_actions", 0))
        b = clean_num(day_data.get("bounce_count", 0))
        t = clean_num(day_data.get("sum_visit_length", 0))
      elif (
          isinstance(day_data, list)
          and day_data
          and isinstance(day_data[0], dict)
      ):
        d0 = day_data[0]
        v = clean_num(d0.get("nb_visits", 0))
        u = clean_num(d0.get("nb_uniq_visitors", 0))
        a = clean_num(d0.get("nb_actions", 0))
        b = clean_num(d0.get("bounce_count", 0))
        t = clean_num(d0.get("sum_visit_length", 0))
      else:
        v = u = a = b = t = 0.0

      sum_visits += v
      sum_uniq_daily += u
      sum_actions += a
      sum_bounces += b
      sum_time_spent += t
      trend_rows.append({"date": day_str, "visits": v})

  visits_total = clean_num(range_summary.get("nb_visits", 0)) or sum_visits
  actions_total = clean_num(range_summary.get("nb_actions", 0)) or sum_actions
  uniq_total = (
      clean_num(range_summary.get("nb_uniq_visitors", 0))
      or clean_num(range_summary.get("sum_daily_nb_uniq_visitors", 0))
      or sum_uniq_daily
  )

  if "bounce_rate" in range_summary:
    bounce_rate = clean_num(range_summary.get("bounce_rate", 0))
  else:
    bounce_rate = (
        (sum_bounces / visits_total * 100.0) if visits_total > 0 else 0.0
    )

  if "avg_time_on_site" in range_summary:
    avg_duration = clean_num(range_summary.get("avg_time_on_site", 0))
  else:
    avg_duration = (sum_time_spent / visits_total) if visits_total > 0 else 0.0

  metrics = {
      "visits": visits_total,
      "unique_visitors": uniq_total,
      "actions": actions_total,
      "bounce_rate": bounce_rate,
      "avg_duration": avg_duration,
  }

  df_matomo_trend = pd.DataFrame(trend_rows)
  if not df_matomo_trend.empty:
    df_matomo_trend["date"] = pd.to_datetime(
        df_matomo_trend["date"], errors="coerce"
    )
    df_matomo_trend["visits"] = pd.to_numeric(
        df_matomo_trend["visits"], errors="coerce"
    ).fillna(0)
    df_matomo_trend = df_matomo_trend.dropna(subset=["date"]).sort_values(
        "date"
    )

  # 2. Besucher-Kanäle (Organisch / Suchmaschinen, Direkt, Social Media, Websites, Kampagnen)
  df_matomo_channels = pd.DataFrame()
  try:
    channels_raw = unwrap_list(
        api_call("Referrers.getReferrerType", period="range", date="last30")
    )
    if channels_raw:
      channel_map = {
          "Search Engines": "Suchmaschinen (Organisch)",
          "Suchmaschinen": "Suchmaschinen (Organisch)",
          "Direct Entry": "Direkte Zugriffe",
          "Direkte Zugriffe": "Direkte Zugriffe",
          "Social Networks": "Social Media",
          "Soziale Netzwerke": "Social Media",
          "Websites": "Verweisende Websites",
          "Campaigns": "Kampagnen",
          "Kampagnen": "Kampagnen",
      }
      ch_rows = []
      for row in channels_raw:
        raw_label = str(row.get("label", "-"))
        v_cnt = int(clean_num(row.get("nb_visits", 0)))
        a_cnt = int(clean_num(row.get("nb_actions", 0)))
        ch_rows.append({
            "Kanal": channel_map.get(raw_label, raw_label),
            "Besuche": v_cnt,
            "Aktionen": a_cnt,
        })
      df_matomo_channels = pd.DataFrame(ch_rows)
      if not df_matomo_channels.empty:
        total_ch_visits = df_matomo_channels["Besuche"].sum()
        if total_ch_visits > 0:
          df_matomo_channels["Anteil"] = (
              df_matomo_channels["Besuche"] / total_ch_visits * 100
          ).round(1).astype(str) + "%"
        else:
          df_matomo_channels["Anteil"] = "0.0%"
        df_matomo_channels = df_matomo_channels.sort_values(
            by="Besuche", ascending=False
        ).reset_index(drop=True)
  except Exception:
    df_matomo_channels = pd.DataFrame()

  # 3. Social-Media-Plattformen im Detail (Instagram, Facebook, LinkedIn, etc.)
  df_matomo_socials = pd.DataFrame()
  try:
    socials_raw = unwrap_list(
        api_call(
            "Referrers.getSocials",
            period="range",
            date="last30",
            filter_limit=10,
        )
    )
    if socials_raw:
      soc_rows = []
      for row in socials_raw:
        v_cnt = int(clean_num(row.get("nb_visits", 0)))
        if v_cnt > 0:
          soc_rows.append({
              "Plattform": str(row.get("label", "-")),
              "Besuche": v_cnt,
              "Aktionen": int(clean_num(row.get("nb_actions", 0))),
          })
      df_matomo_socials = pd.DataFrame(soc_rows)
      if not df_matomo_socials.empty:
        df_matomo_socials = df_matomo_socials.sort_values(
            by="Besuche", ascending=False
        ).reset_index(drop=True)
  except Exception:
    df_matomo_socials = pd.DataFrame()

  # 4. Meistbesuchte Seiten laden
  pages_raw = unwrap_list(
      api_call(
          "Actions.getPageUrls",
          period="range",
          date="last30",
          filter_limit=10,
          flat=1,
      )
  )
  df_matomo_pages = pd.DataFrame(pages_raw)
  if not df_matomo_pages.empty:
    hit_col = (
        "nb_hits" if "nb_hits" in df_matomo_pages.columns else "nb_visits"
    )
    df_matomo_pages = df_matomo_pages.rename(
        columns={"label": "Seite", hit_col: "Aufrufe"}
    )
    if "Seite" not in df_matomo_pages:
      df_matomo_pages["Seite"] = "-"
    if "Aufrufe" not in df_matomo_pages:
      df_matomo_pages["Aufrufe"] = 0
    df_matomo_pages = (
        df_matomo_pages[["Seite", "Aufrufe"]]
        .sort_values(by="Aufrufe", ascending=False)
        .head(10)
    )

  return (
      metrics,
      df_matomo_trend,
      df_matomo_pages,
      df_matomo_channels,
      df_matomo_socials,
  )


def generate_matomo_chart_bytes(df_matomo_trend):
  fig, ax = plt.subplots(figsize=(5.8, 2.3), dpi=200)
  if df_matomo_trend is not None and not df_matomo_trend.empty:
    ax.plot(
        df_matomo_trend["date"],
        df_matomo_trend["visits"],
        color="#16A34A",
        linewidth=1.8,
        marker="o",
        markersize=3,
    )
  fig.patch.set_facecolor("#ffffff")
  ax.set_facecolor("#ffffff")
  ax.grid(axis="y", color="#E5E7EB", linestyle="-", linewidth=0.8, alpha=0.8)
  for spine in ["top", "right", "left", "bottom"]:
    ax.spines[spine].set_visible(False)
  ax.tick_params(axis="both", colors="#6B7280", labelsize=7)
  ax.xaxis.set_major_formatter(mdates.DateFormatter("%d.%m"))
  ax.set_title(
      "Matomo: Besuche (letzte 30 Tage)",
      fontsize=8.5,
      fontweight="bold",
      loc="left",
  )
  plt.tight_layout()
  buf = io.BytesIO()
  plt.savefig(buf, format="png", dpi=200, bbox_inches="tight")
  plt.close(fig)
  buf.seek(0)
  return buf


def generate_matomo_channels_bar_bytes(df_channels):
  fig, ax = plt.subplots(figsize=(3.2, 2.3), dpi=200)
  if df_channels is not None and not df_channels.empty:
    df_plot = df_channels.head(6).iloc[::-1]
    bars = ax.barh(
        df_plot["Kanal"],
        df_plot["Besuche"],
        color="#2563EB",
        height=0.55,
    )
    max_val = max(df_plot["Besuche"].max(), 1)
    for bar in bars:
      width = bar.get_width()
      ax.text(
          width + (max_val * 0.04),
          bar.get_y() + bar.get_height() / 2,
          f"{int(width)}",
          va="center",
          ha="left",
          fontsize=7.5,
          fontweight="bold",
          color="#0F172A",
      )
    ax.set_xlim(0, max_val * 1.28)

  ax.set_facecolor("#ffffff")
  fig.patch.set_facecolor("#ffffff")
  for spine in ["top", "right", "bottom"]:
    ax.spines[spine].set_visible(False)
  ax.spines["left"].set_color("#CBD5E1")
  ax.xaxis.set_visible(False)
  ax.tick_params(axis="y", colors="#0F172A", labelsize=7.5)
  ax.set_title(
      "Besucher nach Kanal",
      fontsize=8.5,
      fontweight="bold",
      color="#1F2937",
      loc="left",
  )
  plt.tight_layout()
  buf = io.BytesIO()
  plt.savefig(buf, format="png", dpi=200, bbox_inches="tight")
  plt.close(fig)
  buf.seek(0)
  return buf


def build_live_pdf_report(
    domain,
    gsc_yoy_data,
    ahrefs_analytics_data,
    df_display,
    df_trend,
    device_choice,
    matomo_data=None,
):
  pdf_buffer = io.BytesIO()
  doc = SimpleDocTemplate(
      pdf_buffer,
      pagesize=A4,
      leftMargin=36,
      rightMargin=36,
      topMargin=36,
      bottomMargin=36,
  )
  story = []

  PRIMARY_COLOR = colors.HexColor("#0F172A")
  ACCENT_COLOR = colors.HexColor("#2563EB")
  TEXT_COLOR = colors.HexColor("#334155")
  LIGHT_BG = colors.HexColor("#F8FAFC")

  styles = getSampleStyleSheet()
  title_style = ParagraphStyle(
      "T",
      parent=styles["Heading1"],
      fontName="Helvetica-Bold",
      fontSize=22,
      leading=26,
      textColor=PRIMARY_COLOR,
      spaceAfter=4,
  )
  subtitle_style = ParagraphStyle(
      "ST",
      parent=styles["Normal"],
      fontName="Helvetica",
      fontSize=10,
      leading=14,
      textColor=colors.HexColor("#64748B"),
      spaceAfter=12,
  )
  section_heading = ParagraphStyle(
      "SH",
      parent=styles["Heading2"],
      fontName="Helvetica-Bold",
      fontSize=12,
      leading=16,
      textColor=PRIMARY_COLOR,
      spaceBefore=18,
      spaceAfter=10,
  )
  cell_style = ParagraphStyle(
      "C",
      parent=styles["Normal"],
      fontName="Helvetica",
      fontSize=8.5,
      leading=11,
      textColor=TEXT_COLOR,
  )
  cell_header_style = ParagraphStyle(
      "CH",
      parent=styles["Normal"],
      fontName="Helvetica-Bold",
      fontSize=8.5,
      leading=11,
      textColor=colors.white,
  )

  today_str = datetime.now().strftime("%d.%m.%Y")
  story.append(Paragraph("SEO & Performance Kundenreport", title_style))
  story.append(
      Paragraph(
          f"Website: <b>{domain}</b> &nbsp;|&nbsp; Stand: {today_str}",
          subtitle_style,
      )
  )
  story.append(
      HRFlowable(width="100%", thickness=1.5, color=ACCENT_COLOR, spaceAfter=12)
  )

  story.append(
      Paragraph("Performance Overview (30 Tage vs. Vorjahr)", section_heading)
  )
  c_clicks, p_clicks, c_impr, p_impr = gsc_yoy_data
  c_vis, p_vis, c_pag, p_pag, pages_per_vis_curr, pages_per_vis_prev = (
      ahrefs_analytics_data
  )

  kpi_data = [[
      Paragraph(
          "<b>Organischer Traffic (GSC)</b><br/><font size=11"
          f" color='#0F172A'><b>{int(c_clicks):,}</b></font><br/><font"
          f" color='#16A34A'>{calc_pct_str(c_clicks, p_clicks)}</font>",
          cell_style,
      ),
      Paragraph(
          "<b>Impressionen (GSC)</b><br/><font size=11"
          f" color='#0F172A'><b>{int(c_impr):,}</b></font><br/><font"
          f" color='#16A34A'>{calc_pct_str(c_impr, p_impr)}</font>",
          cell_style,
      ),
      Paragraph(
          "<b>Besucher (Ahrefs)</b><br/><font size=11"
          f" color='#0F172A'><b>{int(c_vis):,}</b></font><br/><font"
          f" color='#16A34A'>{calc_pct_str(c_vis, p_vis)}</font>",
          cell_style,
      ),
      Paragraph(
          "<b>Ø Seiten / Besucher</b><br/><font size=11"
          f" color='#0F172A'><b>{pages_per_vis_curr:.2f}</b></font><br/><font"
          f" color='#D97706'>{calc_pct_str(pages_per_vis_curr, pages_per_vis_prev)}</font>",
          cell_style,
      ),
  ]]
  kpi_table = Table(kpi_data, colWidths=[130, 130, 130, 133])
  kpi_table.setStyle(
      TableStyle([
          ("BACKGROUND", (0, 0), (-1, -1), LIGHT_BG),
          ("BOX", (0, 0), (-1, -1), 1, colors.HexColor("#CBD5E1")),
          ("INNERGRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#E2E8F0")),
          ("PADDING", (0, 0), (-1, -1), 8),
          ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
      ])
  )
  story.append(kpi_table)

  story.append(
      Paragraph("Visuelle Trend- & Keyword-Analyse", section_heading)
  )
  gsc_img = Image(generate_gsc_chart_bytes(df_trend), width=320, height=125)
  kw_img = Image(generate_kw_bar_bytes(df_display), width=185, height=125)

  chart_table = Table([[gsc_img, kw_img]], colWidths=[325, 198])
  chart_table.setStyle(
      TableStyle([
          ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
          ("LEFTPADDING", (0, 0), (-1, -1), 0),
          ("RIGHTPADDING", (0, 0), (-1, -1), 0),
      ])
  )
  story.append(chart_table)

  if matomo_data is not None:
    (
        matomo_metrics,
        df_matomo_trend,
        df_matomo_pages,
        df_matomo_channels,
        df_matomo_socials,
    ) = matomo_data
    story.append(
        Paragraph("Matomo Web Analytics (letzte 30 Tage)", section_heading)
    )

    def fmt_duration(value):
      try:
        seconds = int(float(value))
        return f"{seconds // 60} Min. {seconds % 60} Sek."
      except (TypeError, ValueError):
        return "–"

    matomo_kpis = [[
        Paragraph(
            "<b>Besuche</b><br/><font"
            f" size=11>{int(float(matomo_metrics.get('visits', 0))):,}</font>",
            cell_style,
        ),
        Paragraph(
            "<b>Eindeutige Besucher</b><br/><font"
            f" size=11>{int(float(matomo_metrics.get('unique_visitors', 0))):,}</font>",
            cell_style,
        ),
        Paragraph(
            "<b>Aktionen</b><br/><font"
            f" size=11>{int(float(matomo_metrics.get('actions', 0))):,}</font>",
            cell_style,
        ),
        Paragraph(
            "<b>Absprungrate</b><br/><font"
            f" size=11>{float(matomo_metrics.get('bounce_rate', 0)):.1f}%</font>",
            cell_style,
        ),
        Paragraph(
            "<b>Ø Besuchsdauer</b><br/><font"
            f" size=11>{fmt_duration(matomo_metrics.get('avg_duration', 0))}</font>",
            cell_style,
        ),
    ]]
    matomo_kpi_table = Table(matomo_kpis, colWidths=[106, 106, 106, 106, 99])
    matomo_kpi_table.setStyle(
        TableStyle([
            ("BACKGROUND", (0, 0), (-1, -1), LIGHT_BG),
            ("BOX", (0, 0), (-1, -1), 1, colors.HexColor("#CBD5E1")),
            ("INNERGRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#E2E8F0")),
            ("PADDING", (0, 0), (-1, -1), 7),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ])
    )
    story.append(matomo_kpi_table)

    has_trend = df_matomo_trend is not None and not df_matomo_trend.empty
    has_channels = (
        df_matomo_channels is not None and not df_matomo_channels.empty
    )
    if has_trend and has_channels:
      story.append(
          Paragraph("Besuchsentwicklung & Herkunftskanäle", section_heading)
      )
      m_trend_img = Image(
          generate_matomo_chart_bytes(df_matomo_trend), width=305, height=120
      )
      m_chan_img = Image(
          generate_matomo_channels_bar_bytes(df_matomo_channels),
          width=205,
          height=120,
      )
      m_visual_table = Table(
          [[m_trend_img, m_chan_img]], colWidths=[315, 208]
      )
      m_visual_table.setStyle(
          TableStyle([
              ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
              ("LEFTPADDING", (0, 0), (-1, -1), 0),
              ("RIGHTPADDING", (0, 0), (-1, -1), 0),
          ])
      )
      story.append(m_visual_table)
    elif has_trend:
      story.append(Paragraph("Besuchsentwicklung", section_heading))
      story.append(
          Image(
              generate_matomo_chart_bytes(df_matomo_trend),
              width=320,
              height=125,
          )
      )

    if has_channels:
      story.append(Paragraph("Besucher nach Kanal", section_heading))
      ch_table_data = [[
          Paragraph("Kanal", cell_header_style),
          Paragraph("Besuche", cell_header_style),
          Paragraph("Anteil", cell_header_style),
          Paragraph("Aktionen", cell_header_style),
      ]]
      for _, ch_row in df_matomo_channels.iterrows():
        ch_table_data.append([
            Paragraph(str(ch_row.get("Kanal", "-")), cell_style),
            Paragraph(str(int(ch_row.get("Besuche", 0))), cell_style),
            Paragraph(str(ch_row.get("Anteil", "0%")), cell_style),
            Paragraph(str(int(ch_row.get("Aktionen", 0))), cell_style),
        ])
      ch_table = Table(
          ch_table_data, colWidths=[243, 90, 90, 100], repeatRows=1
      )
      ch_table.setStyle(
          TableStyle([
              ("BACKGROUND", (0, 0), (-1, 0), PRIMARY_COLOR),
              ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, LIGHT_BG]),
              ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#E2E8F0")),
              ("PADDING", (0, 0), (-1, -1), 5),
          ])
      )
      story.append(ch_table)

    if df_matomo_socials is not None and not df_matomo_socials.empty:
      story.append(
          Paragraph("Social-Media-Quellen (Instagram & Co.)", section_heading)
      )
      soc_table_data = [[
          Paragraph("Plattform", cell_header_style),
          Paragraph("Besuche", cell_header_style),
          Paragraph("Aktionen", cell_header_style),
      ]]
      for _, soc_row in df_matomo_socials.iterrows():
        soc_table_data.append([
            Paragraph(str(soc_row.get("Plattform", "-")), cell_style),
            Paragraph(str(int(soc_row.get("Besuche", 0))), cell_style),
            Paragraph(str(int(soc_row.get("Aktionen", 0))), cell_style),
        ])
      soc_table = Table(
          soc_table_data, colWidths=[323, 100, 100], repeatRows=1
      )
      soc_table.setStyle(
          TableStyle([
              ("BACKGROUND", (0, 0), (-1, 0), PRIMARY_COLOR),
              ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, LIGHT_BG]),
              ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#E2E8F0")),
              ("PADDING", (0, 0), (-1, -1), 5),
          ])
      )
      story.append(soc_table)

    if df_matomo_pages is not None and not df_matomo_pages.empty:
      story.append(Paragraph("Meistbesuchte Seiten", section_heading))
      pages_table_data = [[
          Paragraph("Seite", cell_header_style),
          Paragraph("Aufrufe", cell_header_style),
      ]]
      for _, page_row in df_matomo_pages.iterrows():
        page_label = (
            str(page_row.get("Seite", "-"))
            .replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
        )
        pages_table_data.append([
            Paragraph(page_label, cell_style),
            Paragraph(str(int(float(page_row.get("Aufrufe", 0)))), cell_style),
        ])
      pages_table = Table(pages_table_data, colWidths=[423, 100], repeatRows=1)
      pages_table.setStyle(
          TableStyle([
              ("BACKGROUND", (0, 0), (-1, 0), PRIMARY_COLOR),
              ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, LIGHT_BG]),
              ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#E2E8F0")),
              ("PADDING", (0, 0), (-1, -1), 5),
          ])
      )
      story.append(pages_table)

  story.append(
      Paragraph(
          f"Top Keyword Rankings ({device_choice.capitalize()})", section_heading
      )
  )
  kw_table_data = [[
      Paragraph("Keyword", cell_header_style),
      Paragraph("Position", cell_header_style),
      Paragraph("Trend", cell_header_style),
      Paragraph("Volumen", cell_header_style),
      Paragraph("Traffic", cell_header_style),
      Paragraph("KD", cell_header_style),
  ]]

  for _, row in df_display.head(100).iterrows():
    trend_raw = str(row["Trend"])
    if "🟢" in trend_raw:
      trend_pdf = (
          f"<font color='#16A34A'><b>{trend_raw.replace('🟢 ', '')}</b></font>"
      )
    elif "🔴" in trend_raw:
      trend_pdf = (
          f"<font color='#DC2626'><b>{trend_raw.replace('🔴 ', '')}</b></font>"
      )
    else:
      trend_pdf = f"<font color='#94A3B8'>{trend_raw.replace('➖ ', '')}</font>"

    kw_table_data.append([
        Paragraph(f"<b>{row['Keyword']}</b>", cell_style),
        Paragraph(str(row["Position"]), cell_style),
        Paragraph(trend_pdf, cell_style),
        Paragraph(f"{int(row['Suchvolumen']):,}", cell_style),
        Paragraph(f"{int(row['Traffic']):,}", cell_style),
        Paragraph(str(int(row["KD"])), cell_style),
    ])

  kw_table = Table(
      kw_table_data, colWidths=[183, 60, 70, 70, 70, 70], repeatRows=1
  )
  kw_table.setStyle(
      TableStyle([
          ("BACKGROUND", (0, 0), (-1, 0), PRIMARY_COLOR),
          ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, LIGHT_BG]),
          ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#E2E8F0")),
          ("PADDING", (0, 0), (-1, -1), 5),
          ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
      ])
  )
  story.append(kw_table)

  doc.build(story)
  pdf_buffer.seek(0)
  return pdf_buffer


# ==========================================
# 3. DASHBOARD MAIN
# ==========================================
st.title("Performance-Dashboard")
st.caption(f"Domain: {CLIENT_DOMAIN}")

tab1, tab2, tab3 = st.tabs([
    "📊 Google Search Console",
    "🎯 Ahrefs Analytics & Keywords",
    "📈 Matomo Analytics",
])


@st.cache_data(ttl=3600)
def load_gsc_yoy_totals(raw_creds, site_url):
  credentials = parse_gsc_credentials(raw_creds)
  service = build("searchconsole", "v1", credentials=credentials)

  end_curr = datetime.now() - timedelta(days=2)
  start_curr = end_curr - timedelta(days=30)
  end_prev = end_curr - timedelta(days=365)
  start_prev = start_curr - timedelta(days=365)

  def fetch_totals(s_date, e_date):
    req = {
        "startDate": s_date.strftime("%Y-%m-%d"),
        "endDate": e_date.strftime("%Y-%m-%d"),
    }
    res = service.searchanalytics().query(siteUrl=site_url, body=req).execute()
    rows = res.get("rows") or []
    return (
        rows[0]
        if rows
        else {"clicks": 0, "impressions": 0, "ctr": 0, "position": 0}
    )

  return fetch_totals(start_curr, end_curr), fetch_totals(start_prev, end_prev)


@st.cache_data(ttl=3600)
def load_gsc_timeseries(raw_creds, site_url):
  credentials = parse_gsc_credentials(raw_creds)
  service = build("searchconsole", "v1", credentials=credentials)

  end_date = (datetime.now() - timedelta(days=2)).strftime("%Y-%m-%d")
  start_date = (datetime.now() - timedelta(days=92)).strftime("%Y-%m-%d")
  request_body = {
      "startDate": start_date,
      "endDate": end_date,
      "dimensions": ["date"],
  }

  response = (
      service.searchanalytics()
      .query(siteUrl=site_url, body=request_body)
      .execute()
  )
  rows = response.get("rows", [])
  if not rows:
    return None

  df = pd.DataFrame(rows)
  df["date"] = pd.to_datetime(df["keys"].str[0])
  df = df.sort_values("date")
  df["position"] = df["position"].round(1)
  return df


c_clicks = p_clicks = c_impr = p_impr = 0
c_ctr = p_ctr = c_pos = p_pos = 0.0
df_trend = None

with tab1:
  st.subheader("Performance (Letzte 30 Tage vs. Vorjahr)")

  with st.spinner("Lade GSC-Daten inkl. Vorjahr..."):
    try:
      curr_gsc, prev_gsc = load_gsc_yoy_totals(GSC_JSON_RAW, CLIENT_DOMAIN)
      c_clicks = curr_gsc.get("clicks", 0)
      p_clicks = prev_gsc.get("clicks", 0)
      c_impr = curr_gsc.get("impressions", 0)
      p_impr = prev_gsc.get("impressions", 0)
      c_ctr = curr_gsc.get("ctr", 0) * 100
      p_ctr = prev_gsc.get("ctr", 0) * 100
      c_pos = curr_gsc.get("position", 0)
      p_pos = prev_gsc.get("position", 0)

      col1, col2, col3, col4 = st.columns(4)
      col1.metric(
          "Organischer Traffic",
          f"{int(c_clicks):,}".replace(",", "."),
          delta=calc_pct_str(c_clicks, p_clicks),
      )
      col2.metric(
          "Impressionen",
          f"{int(c_impr):,}".replace(",", "."),
          delta=calc_pct_str(c_impr, p_impr),
      )
      col3.metric("Ø CTR", f"{c_ctr:.2f}%", delta=f"{c_ctr - p_ctr:+.2f}% Punkte")
      col4.metric(
          "Ø Position",
          f"{c_pos:.1f}",
          delta=f"{c_pos - p_pos:+.1f} Plätze",
          delta_color="inverse",
      )
    except Exception as e:
      st.error(f"Fehler beim Abruf der GSC YoY Daten: {e}")

  st.divider()

  try:
    df_trend = load_gsc_timeseries(GSC_JSON_RAW, CLIENT_DOMAIN)
    if df_trend is not None:
      metrik_option = st.selectbox(
          "Metrik für Zeitverlauf auswählen",
          ["Durchschnittliche Position", "Organischer Traffic", "Impressionen"],
      )
      column_name, invert_y = "position", True
      if "Traffic" in metrik_option:
        column_name, invert_y = "clicks", False
      elif "Impressionen" in metrik_option:
        column_name, invert_y = "impressions", False

      fig = px.line(
          df_trend,
          x="date",
          y=column_name,
          markers=True,
          title=f"{metrik_option} (Letzte 90 Tage)",
      )
      fig.update_traces(
          line_color="#4A90E2", line_width=3, marker=dict(size=8, color="#4A90E2")
      )
      fig.update_layout(
          xaxis_title="Datum",
          yaxis_title=metrik_option,
          template="plotly_white",
          hovermode="x unified",
      )
      if invert_y:
        fig.update_yaxes(autorange="reversed")
      st.plotly_chart(fig, use_container_width=True)
  except Exception as e:
    st.warning(
        f"Zeitverlauf konnte nicht geladen werden ({e}). Bitte prüfe die"
        " GSC-Berechtigungen."
    )

with tab2:
  st.subheader("🎯 Ahrefs Web Analytics & Keywords")
  device_choice = st.radio(
      "Gerät für Rank Tracker auswählen:",
      ["desktop", "mobile"],
      horizontal=True,
  )

  if st.button("Ahrefs Daten jetzt live abrufen"):
    headers = {
        "Authorization": f"Bearer {AHREFS_KEY}",
        "Accept": "application/json",
    }
    where_filter = json.dumps({
        "and": [{"and": [{"field": "source_channel", "is": ["eq", "search"]}]}]
    })

    c_vis = p_vis = c_pag = p_pag = 0
    pages_per_vis_curr = pages_per_vis_prev = 0.0

    with st.spinner("Lade organischen Traffic inkl. Vorjahr..."):
      now = datetime.now()
      params_curr = {
          "from": (now - timedelta(days=30)).strftime("%Y-%m-%dT00:00:00Z"),
          "to": now.strftime("%Y-%m-%dT23:59:59Z"),
          "project_id": AHREFS_PROJECT_ID,
          "where": where_filter,
      }
      params_prev = {
          "from": (now - timedelta(days=395)).strftime("%Y-%m-%dT00:00:00Z"),
          "to": (now - timedelta(days=365)).strftime("%Y-%m-%dT23:59:59Z"),
          "project_id": AHREFS_PROJECT_ID,
          "where": where_filter,
      }

      res_curr = requests.get(
          "https://api.ahrefs.com/v3/web-analytics/stats",
          headers=headers,
          params=params_curr,
      )
      res_prev = requests.get(
          "https://api.ahrefs.com/v3/web-analytics/stats",
          headers=headers,
          params=params_prev,
      )

      if res_curr.status_code == 200 and res_prev.status_code == 200:
        stats_curr = res_curr.json().get("stats") or {}
        stats_prev = res_prev.json().get("stats") or {}
        c_vis, p_vis = (
            int(stats_curr.get("visitors") or 0),
            int(stats_prev.get("visitors") or 0),
        )
        c_pag, p_pag = (
            int(stats_curr.get("pageviews") or 0),
            int(stats_prev.get("pageviews") or 0),
        )
        pages_per_vis_curr = (c_pag / c_vis) if c_vis > 0 else 0
        pages_per_vis_prev = (p_pag / p_vis) if p_vis > 0 else 0

        st.markdown("### 👥 Organischer Traffic (30 Tage vs. Vorjahr)")
        col_a, col_b, col_c = st.columns(3)
        col_a.metric(
            "Einzelne Besucher",
            f"{c_vis:,}".replace(",", "."),
            delta=calc_pct_str(c_vis, p_vis),
        )
        col_b.metric(
            "Ø Seiten / Besucher",
            f"{pages_per_vis_curr:.2f}",
            delta=calc_pct_str(pages_per_vis_curr, pages_per_vis_prev),
        )
        col_c.metric(
            "Seitenaufrufe",
            f"{c_pag:,}".replace(",", "."),
            delta=calc_pct_str(c_pag, p_pag),
        )
      else:
        st.error("Fehler beim Abruf der Ahrefs Analytics Vorjahresdaten.")

    st.divider()

    with st.spinner("Lade Keyword-Rankings aus Ahrefs..."):
      rank_url = "https://api.ahrefs.com/v3/rank-tracker/overview"
      ahrefs_exact_select = (
          "keyword,keyword_difficulty,clicks,cost_per_click,parent_topic,location,language,"
          "target_positions_count,position,position_prev,position_diff,url,url_prev,created_at,"
          "serp_updated,serp_updated_prev,best_position_kind,best_position_kind_previous,"
          "best_position_has_thumbnail,best_position_has_thumbnail_previous,best_position_has_video_preview,"
          "best_position_has_video_preview_previous,tags,country,serp_features,is_branded,is_local,"
          "is_navigational,is_informational,is_commercial,is_transactional,search_type_image,"
          "search_type_news,search_type_video,search_type_web,volume,traffic,traffic_prev,traffic_diff,clicks_per_search"
      )
      rank_params = {
          "project_id": AHREFS_PROJECT_ID,
          "date": datetime.now().strftime("%Y-%m-%d"),
          "date_compared": (datetime.now() - timedelta(days=30)).strftime(
              "%Y-%m-%d"
          ),
          "device": device_choice,
          "limit": 1000,
          "order_by": "traffic:desc",
          "select": ahrefs_exact_select,
      }
      res_rank = requests.get(rank_url, headers=headers, params=rank_params)

      if res_rank.status_code == 200:
        json_data = res_rank.json()
        keywords_raw = (
            json_data.get("overviews")
            or json_data.get("overview")
            or json_data.get("keywords")
            or []
        )

        if keywords_raw:
          df_rank = pd.DataFrame(keywords_raw)
          df_rank["position"] = pd.to_numeric(
              df_rank.get("position"), errors="coerce"
          )
          df_rank = df_rank.dropna(subset=["position"]).copy()

          df_display = pd.DataFrame()
          df_display["Keyword"] = df_rank.get("keyword", "-").fillna("-")
          df_display["Position"] = df_rank["position"].astype(int)

          def format_trend_arrow(diff):
            try:
              d = float(diff)
              if pd.isna(d) or d == 0:
                return "➖ 0"
              return f"🟢 +{abs(int(d))}" if d < 0 else f"🔴 -{abs(int(d))}"
            except Exception:
              return "➖ 0"

          df_display["Trend"] = df_rank.get(
              "position_diff", pd.Series([0] * len(df_rank))
          ).apply(format_trend_arrow)
          df_display["Suchvolumen"] = (
              pd.to_numeric(df_rank.get("volume", 0), errors="coerce")
              .fillna(0)
              .astype(int)
          )
          df_display["Traffic"] = (
              pd.to_numeric(df_rank.get("traffic", 0), errors="coerce")
              .fillna(0)
              .astype(int)
          )
          df_display["KD"] = (
              pd.to_numeric(
                  df_rank.get("keyword_difficulty", 0), errors="coerce"
              )
              .fillna(0)
              .astype(int)
          )
          df_display["URL"] = df_rank.get("url", "-").fillna("-")
          df_display = df_display.sort_values(
              by=["Position", "Suchvolumen"], ascending=[True, False]
          ).reset_index(drop=True)

          if not df_display.empty:
            top10_count = len(df_display[df_display["Position"] <= 10])
            st.markdown(
                f"### 🏆 Rank Tracker Keywords ({device_choice.capitalize()})"
            )
            st.metric("TRACKED KEYWORDS IN DEN TOP 10", f"{top10_count} Keywords")
            st.dataframe(df_display, use_container_width=True, hide_index=True)
            st.success(f"{len(df_display)} gerankte Keywords geladen!")

            st.divider()
            matomo_data = None
            if MATOMO_ENABLED:
              try:
                with st.spinner("Lade Matomo-Daten für den PDF-Report..."):
                  matomo_data = load_matomo_report(
                      MATOMO_URL, MATOMO_SITE_ID, MATOMO_TOKEN_AUTH
                  )
              except Exception as e:
                st.warning(
                    "Matomo-Daten konnten nicht in den PDF-Report übernommen"
                    f" werden: {e}"
                )

            pdf_bytes = build_live_pdf_report(
                CLIENT_DOMAIN,
                (c_clicks, p_clicks, c_impr, p_impr),
                (
                    c_vis,
                    p_vis,
                    c_pag,
                    p_pag,
                    pages_per_vis_curr,
                    pages_per_vis_prev,
                ),
                df_display,
                df_trend,
                device_choice,
                matomo_data,
            )
            st.markdown("### 📄 PDF-Export für Kunden")
            st.download_button(
                label="📥 Als PDF-Kundenreport herunterladen",
                data=pdf_bytes,
                file_name=f"SEO_Report_{CLIENT_DOMAIN.replace('sc-domain:', '').replace('https://', '').replace('/', '')}_{datetime.now().strftime('%Y%m%d')}.pdf",
                mime="application/pdf",
                use_container_width=True,
            )
          else:
            st.warning(
                f"Keine gerankten Keywords auf {device_choice.capitalize()}"
                " gefunden."
            )
        else:
          st.warning("Keine Keywords in Ahrefs gefunden.")
      else:
        st.error(
            f"Fehler bei Ahrefs Rank Tracker API ({res_rank.status_code}):"
            f" {res_rank.text}"
        )

with tab3:
  st.subheader("📈 Matomo Web Analytics (letzte 30 Tage)")

  if not MATOMO_ENABLED:
    st.info(
        "Matomo ist aktuell nicht aktiviert. Hinterlege `matomo_url`,"
        " `matomo_site_id` und `matomo_token_auth` in den Streamlit Secrets."
    )
  else:
    with st.spinner("Lade Matomo-Daten..."):
      try:
        (
            matomo_metrics,
            df_matomo_trend,
            df_matomo_pages,
            df_matomo_channels,
            df_matomo_socials,
        ) = load_matomo_report(MATOMO_URL, MATOMO_SITE_ID, MATOMO_TOKEN_AUTH)

        def fmt_duration_ui(value):
          try:
            seconds = int(float(value))
            return f"{seconds // 60} Min. {seconds % 60} Sek."
          except (TypeError, ValueError):
            return "–"

        m1, m2, m3, m4, m5 = st.columns(5)
        m1.metric(
            "Besuche",
            f"{int(float(matomo_metrics.get('visits', 0))):,}".replace(
                ",", "."
            ),
        )
        m2.metric(
            "Eindeutige Besucher",
            f"{int(float(matomo_metrics.get('unique_visitors', 0))):,}".replace(
                ",", "."
            ),
        )
        m3.metric(
            "Aktionen",
            f"{int(float(matomo_metrics.get('actions', 0))):,}".replace(
                ",", "."
            ),
        )
        m4.metric(
            "Absprungrate",
            f"{float(matomo_metrics.get('bounce_rate', 0)):.1f}%",
        )
        m5.metric(
            "Ø Besuchsdauer",
            fmt_duration_ui(matomo_metrics.get("avg_duration", 0)),
        )

        st.divider()

        if df_matomo_trend is not None and not df_matomo_trend.empty:
          fig_matomo = px.line(
              df_matomo_trend,
              x="date",
              y="visits",
              markers=True,
              title="Matomo: Besuche (Letzte 30 Tage)",
          )
          fig_matomo.update_traces(
              line_color="#16A34A",
              line_width=3,
              marker=dict(size=7, color="#16A34A"),
          )
          fig_matomo.update_layout(
              xaxis_title="Datum",
              yaxis_title="Besuche",
              template="plotly_white",
              hovermode="x unified",
          )
          st.plotly_chart(fig_matomo, use_container_width=True)
        else:
          st.warning("Kein Tagesverlauf von Matomo verfügbar.")

        st.divider()

        # Besucher-Kanäle & Social Media Aufschlüsselung nebeneinander
        col_ch1, col_ch2 = st.columns(2)

        with col_ch1:
          st.markdown("### 🧭 Besucher nach Kanal")
          if df_matomo_channels is not None and not df_matomo_channels.empty:
            fig_channels = px.pie(
                df_matomo_channels,
                names="Kanal",
                values="Besuche",
                hole=0.45,
            )
            fig_channels.update_layout(
                margin=dict(t=10, b=10, l=10, r=10),
                height=280,
            )
            st.plotly_chart(fig_channels, use_container_width=True)
            st.dataframe(
                df_matomo_channels, use_container_width=True, hide_index=True
            )
          else:
            st.info("Keine Kanal-Daten für diesen Zeitraum vorhanden.")

        with col_ch2:
          st.markdown("### 📱 Social Media im Detail (Insta & Co.)")
          if df_matomo_socials is not None and not df_matomo_socials.empty:
            fig_socials = px.bar(
                df_matomo_socials,
                x="Besuche",
                y="Plattform",
                orientation="h",
                text="Besuche",
            )
            fig_socials.update_traces(
                marker_color="#2563EB", textposition="outside"
            )
            fig_socials.update_layout(
                yaxis=dict(autorange="reversed"),
                template="plotly_white",
                margin=dict(t=10, b=10, l=10, r=10),
                height=280,
            )
            st.plotly_chart(fig_socials, use_container_width=True)
            st.dataframe(
                df_matomo_socials, use_container_width=True, hide_index=True
            )
          else:
            st.info(
                "Noch keine Social-Media-Zugriffe erkannt (Tipp: Bei"
                " Instagram-Bio-/Story-Links helfen UTM-Parameter wie"
                " `?utm_source=instagram&utm_medium=social`, da In-App-Browser"
                " oft keinen Referrer mitsenden)."
            )

        st.divider()

        if df_matomo_pages is not None and not df_matomo_pages.empty:
          st.markdown("### 📄 Meistbesuchte Seiten")
          st.dataframe(
              df_matomo_pages, use_container_width=True, hide_index=True
          )

      except Exception as e:
        st.error(f"Fehler beim Abruf der Matomo-Daten: {e}")
