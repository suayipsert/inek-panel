"""Çiftlik sürü takip paneli (süt + besi) + tarla masrafları. Her çiftlik için ayrı kurulum: gizli ayarlarda [farm] ve Google Sheets."""
import os
import sys
import threading

import streamlit as st

# Sunucu güncellemeden sonra eski modülleri hafızada tutabiliyor; dosyası değişen varsa hepsi yeniden yüklenir.
# Kilit: iki kişi aynı anda açınca biri modülü yüklerken diğeri silmesin (uykudan uyanınca KeyError veriyordu).
MODULLER = ("store", "logic", "boga", "pasaport", "ortak", "sayfalar")
with sys.__dict__.setdefault("_panel_yukleme_kilidi", threading.RLock()):
    _zaman = {m: os.path.getmtime(os.path.join(os.path.dirname(os.path.abspath(__file__)), m + ".py")) for m in MODULLER}
    if any(m in sys.modules and getattr(sys.modules[m], "_yuklenen", None) != _zaman[m] for m in MODULLER):
        for m in MODULLER:
            sys.modules.pop(m, None)

    import ortak  # noqa: E402
    import sayfalar  # noqa: E402

    for m in MODULLER:
        if m in sys.modules:
            sys.modules[m]._yuklenen = _zaman[m]

st.set_page_config(page_title=ortak.ciftlik_adi(), page_icon=f"static/{ortak.ikon_adi()}-180.png", layout="wide", initial_sidebar_state="auto")

SAYFALAR = [
    ("Genel Bakış", sayfalar.genel_bakis),
    ("Kayıt Gir", sayfalar.kayit_gir),
    ("Hayvan Kartı", sayfalar.hayvan_karti),
    ("Sürü", sayfalar.suru),
    ("Üreme", sayfalar.ureme),
    ("Süt", sayfalar.sut),
    ("Sağlık", sayfalar.saglik),
    ("Yem", sayfalar.yem),
    ("Tarla Masrafları", sayfalar.tarla),
    ("Raporlar", sayfalar.raporlar),
    ("Ayarlar", sayfalar.ayarlar_sayfasi),
]
IKON = {"Genel Bakış": "🏠", "Kayıt Gir": "✍️", "Hayvan Kartı": "🐄", "Sürü": "📋", "Üreme": "🍼", "Süt": "🥛", "Sağlık": "💉",
        "Yem": "🌾", "Tarla Masrafları": "🚜", "Raporlar": "📊", "Ayarlar": "⚙️"}


def main() -> None:
    try:
        ortak.depo()
    except Exception as exc:  # noqa: BLE001
        ortak.css()
        st.error("Veri tablosuna bağlanılamadı. Gizli ayarlar ve tablo paylaşımı kontrol edilmeli.")
        st.caption(f"{type(exc).__name__}: {str(exc)[:200]}")
        st.stop()
    ortak.turkce_ceviri()  # giriş ekranında da geçerli olsun
    ortak.giris_kapisi()
    ortak.css()
    ortak.oturum_isaretleri()
    adlar = [a for a, _ in SAYFALAR]
    with st.sidebar:
        st.markdown(f"### 🐄 {ortak.ciftlik_adi()}")
        st.caption(f"Giriş: {st.session_state.get('ad', '')}")
        sec = st.radio("Menü", adlar, format_func=lambda a: f"{IKON[a]}  {a}", key="menu", label_visibility="collapsed")
        st.write("")
        if st.button("Çıkış yap", use_container_width=True):
            ortak.cikis_yap()
    V = sayfalar.veri()
    _m = st.session_state.pop("_bildir", None)
    yer = st.empty()  # yer hep ayrılır; mesaj kaybolunca alttaki sekmeler başa dönmesin
    if _m:
        yer.success(_m, icon="✅")
        st.toast(_m, icon="✅")  # sayfa aşağı kaymışsa da görünsün
    dict(SAYFALAR)[sec](V)


main()
