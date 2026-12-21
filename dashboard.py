          if not df_display.empty:
            top10_count = len(df_display[df_display["Position"] <= 10])
            st.markdown(f"### 🏆 Rank Tracker Keywords ({device_choice.capitalize()})")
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
                st.warning(f"Matomo-Daten konnten nicht in den PDF-Report übernommen werden: {e}")

            pdf_bytes = build_live_pdf_report(
                CLIENT_DOMAIN,
                (c_clicks, p_clicks, c_impr, p_impr),
                (c_vis, p_vis, c_pag, p_pag, pages_per_vis_curr, pages_per_vis_prev),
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
            st.warning(f"Keine gerankten Keywords auf {device_choice.capitalize()} gefunden.")
        else:
          st.warning("Keine Keywords in Ahrefs gefunden.")
      else:
        st.error(f"Fehler bei Ahrefs Rank Tracker API ({res_rank.status_code}): {res_rank.text}")
