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
              height=
