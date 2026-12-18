# Çiftlik Sürü Takip Paneli

Süt + besi sığır sürü takibi ve tarla masrafları. Her çiftlik için ayrı kurulum (ayrı Google Sheet, ayrı Streamlit uygulaması).
Gizli ayarlar `.streamlit/secrets.toml` / Streamlit Secrets içindedir (repoya konmaz). Şablon: `secrets_ornek.toml`.
Yerel deneme: `INEK_YEREL=/tmp/veri python demo_veri.py /tmp/veri && INEK_YEREL=/tmp/veri streamlit run app.py`
