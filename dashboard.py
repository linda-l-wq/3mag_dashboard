          ("PADDING", (0, 0), (-1, -1), 8),
          ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
      ])
  )
  story.append(kpi_table)

  story.append(Paragraph("Visuelle Trend- & Keyword-Analyse", section_heading))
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
    matomo_metrics, df_matomo_trend, df_matomo_pages = matomo_data
    story.append(Paragraph("Matomo Web Analytics (letzte 30 Tage)", section_heading))

    def fmt_duration(value):
      try:
        seconds = int(float(value))
        return f"{seconds // 60} Min. {seconds % 60} Sek."
      except (TypeError, ValueError):
        return "–"

    matomo_kpis = [[
        Paragraph(f"<b>Besuche</b><br/><font size=11>{int(float(matomo_metrics.get('visits', 0))):,}</font>", cell_style),
        Paragraph(f"<b>Eindeutige Besucher</b><br/><font size=11>{int(float(matomo_metrics.get('unique_visitors', 0))):,}</font>", cell_style),
        Paragraph(f"<b>Aktionen</b><br/><font size=11>{int(float(matomo_metrics.get('actions', 0))):,}</font>", cell_style),
        Paragraph(f"<b>Absprungrate</b><br/><font size=11>{float(matomo_metrics.get('bounce_rate', 0)):.1f}%</font>", cell_style),
        Paragraph(f"<b>Ø Besuchsdauer</b><br/><font size=11>{fmt_duration(matomo_metrics.get('avg_duration', 0))}</font>", cell_style),
    ]]
    matomo_kpi_table = Table(matomo_kpis, colWidths=[106, 106, 106, 106, 99])
    matomo_kpi_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), LIGHT_BG),
        ("BOX", (0, 0), (-1, -1), 1, colors.HexColor("#CBD5E1")),
        ("INNERGRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#E2E8F0")),
        ("PADDING", (0, 0), (-1, -1), 7),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ]))
    story.append(matomo_kpi_table)

    if df_matomo_trend is not None and not df_matomo_trend.empty:
      story.append(Paragraph("Besuchsentwicklung", section_heading))
      story.append(Image(generate_matomo_chart_bytes(df_matomo_trend), width=320, height=125))
