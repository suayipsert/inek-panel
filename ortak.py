"""Ortak yardımcılar: bağlantı, giriş/şifre, tema, küçük arayüz parçaları."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import secrets as _secrets
import smtplib
import ssl
import time
from datetime import date
from email.message import EmailMessage
from email.utils import formataddr

import pandas as pd
import streamlit as st
import streamlit.components.v1 as components

import logic
import store

# ----------------------------------------------------------------- renkler
INK, INK_SOFT = "#23282B", "#5A6368"
BG, CARD = "#F2F5F1", "#FFFFFF"
GREEN, GREEN_MID, GREEN_PALE = "#1F4D3A", "#3C7A5A", "#DCEBE1"
BLUE, BLUE_PALE = "#2A5D86", "#DCE8F2"
AMBER, AMBER_PALE = "#A77A12", "#F6EBCB"
RED, RED_PALE = "#A33A2D", "#F5DDD9"
GOLD = "#B9964A"
LINE, GRAY = "#D6DDD6", "#8A948F"

AUTH_COOKIE = "inek_auth"
AUTH_GUN = 30


# ----------------------------------------------------------------- yapılandırma / bağlantı
def ciftlik_adi() -> str:
    try:
        return str(st.secrets["farm"]["ad"])
    except Exception:  # noqa: BLE001
        return os.environ.get("INEK_AD", "Çiftlik Paneli")


def ikon_adi() -> str:
    """static/ içindeki simge dosyasının ön adı (çiftliğe göre)."""
    ad = ciftlik_adi().lower().replace("ö", "o")
    return "tezel" if ad.startswith("tezel") else "ozen" if ad.startswith("ozen") or ad.startswith("özen") else "ciftlik"


def depo() -> store.SheetsDepo | store.YerelDepo:
    # Depo nesnesi süreç boyunca önbellekte kalır; kod güncellenince eski sınıfın nesnesi kalmasın diye store.py sürümü anahtardır.
    return _depo_olustur(store.SURUM)


@st.cache_resource(show_spinner=False)
def _depo_olustur(surum: str) -> store.SheetsDepo | store.YerelDepo:
    yerel = os.environ.get("INEK_YEREL")
    if yerel:
        d = store.YerelDepo(yerel)
    else:
        import gspread
        from google.oauth2.service_account import Credentials
        scopes = ["https://www.googleapis.com/auth/spreadsheets", "https://www.googleapis.com/auth/drive"]
        cr = Credentials.from_service_account_info(dict(st.secrets["gcp_service_account"]), scopes=scopes)
        d = store.SheetsDepo(gspread.authorize(cr), str(st.secrets["farm"]["dosya_id"]).strip())
    d.hazirla()
    return d


def bugun() -> date:
    from zoneinfo import ZoneInfo
    from datetime import datetime
    return datetime.now(ZoneInfo("Europe/Istanbul")).date()


def ayarlar() -> dict:
    return logic.ayar_sozluk(depo().oku("Ayarlar"))


# ----------------------------------------------------------------- şifre / giriş
def _ozet(sifre: str, tuz: str) -> str:
    return hashlib.pbkdf2_hmac("sha256", sifre.encode("utf-8"), bytes.fromhex(tuz), 200_000).hex()


def yeni_tuz() -> str:
    return _secrets.token_hex(16)


def gecici_sifre() -> str:
    alfabe = "abcdefghjkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    return "".join(_secrets.choice(alfabe) for _ in range(10))


def _imza_anahtari() -> bytes:
    try:
        ham = str(st.secrets["gcp_service_account"]["private_key"])
    except Exception:  # noqa: BLE001
        ham = os.environ.get("INEK_IMZA", "yerel-deneme-anahtari")
    return hashlib.sha256(b"inek-auth-v1|" + ham.encode("utf-8")).digest()


def kullanici_bul(kullanici: str):
    df = depo().oku("Kullanıcılar", taze=True)
    m = df[df["Kullanıcı"].str.lower() == kullanici.strip().lower()]
    return m.iloc[0] if len(m) else None


def kullanicilari_tohumla() -> None:
    """Kullanıcılar sekmesi boşsa, gizli ayarlardaki geçici şifrelerle ilk kullanıcıları oluşturur
    (hepsi ilk girişte şifre değiştirmek zorunda)."""
    d = depo()
    d.on_yukle(["Kullanıcılar"])
    mevcut = d.oku("Kullanıcılar")
    if len(mevcut):  # silinen kullanıcı ilk şifresiyle geri gelmesin
        return
    try:
        ilk = dict(st.secrets.get("ilk_kullanicilar", {}))
        yon = [str(x).lower() for x in st.secrets["farm"].get("yoneticiler", [])]
    except Exception:  # noqa: BLE001
        ilk, yon = {}, []
    if os.environ.get("INEK_YEREL") and not ilk:
        ilk, yon = {"deneme": "Deneme-123"}, ["deneme"]
    yeni = []
    for k, s in ilk.items():
        if (mevcut["Kullanıcı"].str.lower() == str(k).lower()).any():
            continue
        tuz = yeni_tuz()
        yeni.append({"Kullanıcı": str(k).lower(), "Ad": str(k).capitalize(), "Tuz": tuz, "Özet": _ozet(str(s), tuz),
                     "Değiştirmeli": "1", "Rol": "yonetici" if str(k).lower() in yon else "kullanici"})
    if yeni:
        d.ekle("Kullanıcılar", yeni)


_DENEME: dict[str, list[float]] = {}


def _kilit(kullanici: str) -> bool:
    t = [x for x in _DENEME.get(kullanici, []) if time.time() - x < 300]
    _DENEME[kullanici] = t
    return len(t) >= 5


def giris_dene(kullanici: str, sifre: str):
    """(durum, satir): 'tamam' | 'hatali' | 'kilitli'"""
    kullanici = kullanici.strip().lower()
    if _kilit(kullanici):
        return "kilitli", None
    u = kullanici_bul(kullanici)
    if u is None or not hmac.compare_digest(_ozet(sifre, u["Tuz"]), u["Özet"]):
        _DENEME.setdefault(kullanici, []).append(time.time())
        return "hatali", None
    _DENEME.pop(kullanici, None)
    return "tamam", u


def sifre_degistir(kullanici: str, yeni: str) -> None:
    tuz = yeni_tuz()
    depo().guncelle("Kullanıcılar", "Kullanıcı", kullanici,
                    {"Tuz": tuz, "Özet": _ozet(yeni, tuz), "Değiştirmeli": "0"})


def sifre_sorunu(yeni: str, eski_kullanici: str) -> str:
    if len(yeni) < 8:
        return "Şifre en az 8 karakter olmalı."
    if yeni.lower() == eski_kullanici.lower():
        return "Şifre kullanıcı adıyla aynı olamaz."
    if yeni.isdigit() or yeni.isalpha():
        return "Şifrede hem harf hem rakam olsun."
    return ""


def _token_uret(u) -> str:
    bitis = int(time.time()) + AUTH_GUN * 86400
    yuk = base64.urlsafe_b64encode(f"{u['Kullanıcı']}|{bitis}".encode()).decode().rstrip("=")
    imza = hmac.new(_imza_anahtari(), f"{yuk}|{u['Özet']}".encode(), hashlib.sha256).hexdigest()
    return f"{yuk}.{imza}"


def _token_dogrula(token: str):
    try:
        yuk, imza = token.split(".", 1)
        kul, bitis = base64.urlsafe_b64decode(yuk + "=" * (-len(yuk) % 4)).decode().rsplit("|", 1)
        if int(bitis) < time.time():
            return None
        u = kullanici_bul(kul)
        if u is None or u["Değiştirmeli"] == "1":
            return None
        bekl = hmac.new(_imza_anahtari(), f"{yuk}|{u['Özet']}".encode(), hashlib.sha256).hexdigest()
        return u if hmac.compare_digest(bekl, imza) else None
    except Exception:  # noqa: BLE001
        return None


def _cerez_yaz(token: str, sil: bool = False) -> None:
    js = (f'd.cookie = "{AUTH_COOKIE}=; max-age=0; path=/; SameSite=Lax; Secure";' if sil else
          f'd.cookie = "{AUTH_COOKIE}={token}; max-age={AUTH_GUN * 86400}; path=/; SameSite=Lax; Secure";')
    components.html("<script>try{const d=window.parent.document;" + js + "}catch(e){}</script>", height=0)


def _oturum_ac(u) -> None:
    st.session_state.authed = True
    st.session_state.kullanici = u["Kullanıcı"]
    st.session_state.ad = u["Ad"] or u["Kullanıcı"].capitalize()
    st.session_state.rol = u["Rol"]
    st.session_state.cikis = False


def otomatik_giris() -> bool:
    if st.session_state.get("cikis"):
        return False
    for token in (st.context.cookies.get(AUTH_COOKIE), st.query_params.get("t")):
        if token:
            u = _token_dogrula(token)
            if u is not None:
                _oturum_ac(u)
                return True
    return False


def sistem_yoneticileri() -> set[str]:
    """Gizli ayarlardaki yöneticiler; başka kullanıcılara listelenmez."""
    try:
        return {str(x).lower() for x in st.secrets["farm"].get("yoneticiler", [])}
    except Exception:  # noqa: BLE001
        return {"deneme"} if os.environ.get("INEK_YEREL") else set()


def sistem_yoneticisi() -> bool:
    return str(st.session_state.get("kullanici", "")).lower() in sistem_yoneticileri()


def giris_kapisi() -> None:
    """Giriş yapılmamışsa giriş / zorunlu şifre değiştirme ekranını gösterir ve durur."""
    kullanicilari_tohumla()
    if not st.session_state.get("authed") and not st.session_state.get("zorunlu"):
        if otomatik_giris():
            return
    if st.session_state.get("zorunlu"):
        _zorunlu_degisim_ekrani()
        st.stop()
    if not st.session_state.get("authed"):
        _giris_ekrani()
        st.stop()


def _baslik_blok(alt: str) -> None:
    st.markdown(
        f"<div style='text-align:center;margin:40px 0 18px'><div style='font-size:46px'>🐄</div>"
        f"<div style='font-family:Georgia,serif;font-size:26px;color:{GREEN};font-weight:700'>{ciftlik_adi()}</div>"
        f"<div style='color:{INK_SOFT};font-size:13px;margin-top:4px'>{alt}</div></div>", unsafe_allow_html=True)


def _giris_ekrani() -> None:
    css()
    _baslik_blok("Sürü Takip Paneli")
    _, orta, _ = st.columns([1, 2, 1])
    if st.session_state.pop("sifre_yenilendi", False):
        orta.success("Şifreniz yenilendi. Yeni şifrenizle giriş yapın.")
    with orta, st.container(border=True):
        with st.form("giris"):
            kul = st.text_input("Kullanıcı adı")
            sif = st.text_input("Şifre", type="password")
            git = st.form_submit_button("Giriş Yap", use_container_width=True)
    if git:
        durum, u = giris_dene(kul, sif)
        if durum == "kilitli":
            st.error("Çok fazla hatalı deneme. 5 dakika sonra tekrar deneyin.")
        elif durum == "hatali":
            st.error("Kullanıcı adı veya şifre hatalı.")
        elif u["Değiştirmeli"] == "1":
            st.session_state.zorunlu = u["Kullanıcı"]
            st.rerun()
        else:
            _oturum_ac(u)
            tok = _token_uret(u)
            st.session_state["_yaz"] = tok
            st.rerun()


    with orta, st.expander("Şifremi unuttum", expanded="unuttum_kul" in st.session_state):
        _unuttum_formu()


def _unuttum_formu() -> None:
    kul = st.session_state.get("unuttum_kul")
    if not kul:
        with st.form("unuttum"):
            ad = st.text_input("Kullanıcı adınız", key="unuttum_ad")
            iste = st.form_submit_button("Yeni şifre iste", use_container_width=True)
        if iste:
            if not ad.strip():
                st.error("Kullanıcı adınızı yazın.")
            else:
                kod_iste(ad)
                st.session_state["unuttum_kul"] = ad.strip().lower()
                st.rerun()
        return
    # kullanıcı var mı, e-postası kayıtlı mı belli edilmez
    st.success("Kayıtlı e-postanız varsa 6 haneli kod gönderildi, 10 dakika geçerli. Gelmezse gereksiz (spam) klasörüne bakın.")
    st.caption("Kayıtlı e-postanız yoksa isteğiniz yöneticiye iletildi, yeni şifreniz size gönderilecek.")
    with st.form("unuttum_kod"):
        kod = st.text_input("E-postaya gelen kod", max_chars=6, autocomplete="one-time-code")
        y1 = st.text_input("Yeni şifre (en az 8 karakter, harf ve rakam)", type="password")
        y2 = st.text_input("Yeni şifre (tekrar)", type="password")
        tamam = st.form_submit_button("Şifremi yenile", type="primary", use_container_width=True)
    if tamam:
        if y1 != y2:
            st.error("Yeni şifreler aynı değil.")
        elif sifre_sorunu(y1, kul):
            st.error(sifre_sorunu(y1, kul))
        else:
            sorun = kodla_yenile(kul, kod, y1)
            if sorun:
                st.error(sorun)
            else:
                st.session_state.pop("unuttum_kul", None)
                st.session_state["sifre_yenilendi"] = True
                st.rerun()
    if st.button("Geri dön", use_container_width=True):
        st.session_state.pop("unuttum_kul", None)
        st.rerun()


# ------------------------------------------------------- e-postaya kod gönderme
KOD_SURE, KOD_HAK, KOD_SAATLIK = 600, 5, 3
_KODLAR: dict[str, dict] = {}            # kullanıcı -> {ozet, bitis, hak}; yalnız bellekte durur
_KOD_GONDERIM: dict[str, list[float]] = {}


def _posta_ayari() -> dict | None:
    """Gizli ayarlardaki [eposta] adres / sifre (Gmail uygulama şifresi). Yoksa None."""
    try:
        a = st.secrets["eposta"]
        return {"adres": str(a["adres"]).strip(), "sifre": str(a["sifre"]).replace(" ", "")}
    except Exception:  # noqa: BLE001
        return None


def eposta_gecerli(e: str) -> bool:
    return bool(re.fullmatch(r"[^@\s,;<>\"]+@[^@\s,;<>\"]+\.[A-Za-z]{2,}", e))


def _epostasi(kullanici: str) -> str:
    u = kullanici_bul(kullanici)
    return "" if u is None else str(u["E-posta"]).strip()


def _posta_gonder(alici: str, konu: str, metin: str) -> None:
    ayar = _posta_ayari()
    m = EmailMessage()
    m["From"], m["To"], m["Subject"] = formataddr((f"{ciftlik_adi()} Paneli", ayar["adres"])), alici, konu
    m.set_content(metin)
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=15, context=ssl.create_default_context()) as sm:
        sm.login(ayar["adres"], ayar["sifre"])
        sm.send_message(m)


def kod_iste(kullanici: str) -> None:
    """E-postası kayıtlı kullanıcıya kod gönderir; gönderilemiyorsa istek yöneticiye düşer."""
    u = kullanici_bul(kullanici)
    if u is None:
        return
    kul, alici = u["Kullanıcı"], str(u["E-posta"]).strip()
    if not _posta_ayari() or not eposta_gecerli(alici):
        sifre_iste(kul)
        return
    son = [x for x in _KOD_GONDERIM.get(kul, []) if time.time() - x < 3600]
    if len(son) >= KOD_SAATLIK:
        return
    kod = f"{_secrets.randbelow(1_000_000):06d}"
    try:
        _posta_gonder(alici, f"{ciftlik_adi()} paneli şifre kodu: {kod}",
                      f"Şifre yenileme kodunuz: {kod}\n\n10 dakika geçerlidir. Kodu kimseyle paylaşmayın.\n"
                      f"Bu isteği siz yapmadıysanız bu mesajı silin, şifreniz değişmez.\n\n{panel_linki()}")
    except Exception:  # noqa: BLE001  — mail gitmezse kullanıcı ortada kalmasın
        sifre_iste(kul)
        return
    _KOD_GONDERIM[kul] = son + [time.time()]
    _KODLAR[kul] = {"ozet": hashlib.sha256(kod.encode()).hexdigest(), "bitis": time.time() + KOD_SURE, "hak": KOD_HAK}


def kodla_yenile(kullanici: str, kod: str, yeni: str) -> str:
    """Kod doğruysa şifreyi değiştirir. Sorun varsa açıklamasını, yoksa boş yazı döndürür."""
    kul = kullanici.strip().lower()
    k = _KODLAR.get(kul)
    if not k or time.time() > k["bitis"] or k["hak"] <= 0:
        _KODLAR.pop(kul, None)
        return "Kod yanlış ya da süresi dolmuş. Geri dönüp yeni kod isteyin."
    if not hmac.compare_digest(hashlib.sha256(kod.strip().encode()).hexdigest(), k["ozet"]):
        k["hak"] -= 1
        return "Kod yanlış ya da süresi dolmuş."
    _KODLAR.pop(kul, None)
    sifre_degistir(kul, yeni)
    _DENEME.pop(kul, None)
    if kul in sifre_istekleri():
        depo().sil("Ayarlar", "Anahtar", SIFRE_ISTEK + kul)
    return ""


SIFRE_ISTEK = "sifre_istek:"   # Ayarlar sekmesinde bekleyen şifre isteği anahtarının başı


def sifre_iste(kullanici: str) -> None:
    u = kullanici_bul(kullanici.strip().lower())
    if u is None:
        return
    d, anahtar = depo(), SIFRE_ISTEK + u["Kullanıcı"]
    if not (d.oku("Ayarlar")["Anahtar"] == anahtar).any():  # bekleyen istek varken tekrar yazılmaz
        d.ekle("Ayarlar", [{"Anahtar": anahtar, "Değer": bugun().isoformat()}])


def sifre_istekleri() -> list[str]:
    a = depo().oku("Ayarlar")["Anahtar"]
    return [k[len(SIFRE_ISTEK):] for k in a if k.startswith(SIFRE_ISTEK)]


def yeni_sifre_ver(kullanici: str) -> str:
    """Kullanıcıya geçici şifre yazar, bekleyen isteğini kapatır, şifreyi döndürür."""
    gs, tuz, d = gecici_sifre(), yeni_tuz(), depo()
    d.guncelle("Kullanıcılar", "Kullanıcı", kullanici, {"Tuz": tuz, "Özet": _ozet(gs, tuz), "Değiştirmeli": "1"})
    if kullanici in sifre_istekleri():
        d.sil("Ayarlar", "Anahtar", SIFRE_ISTEK + kullanici)
    return gs


def panel_linki() -> str:
    return f"https://{ikon_adi()}-ciftligi.streamlit.app/~/+/"


def _zorunlu_degisim_ekrani() -> None:
    css()
    kul = st.session_state["zorunlu"]
    _baslik_blok("İlk girişiniz: lütfen kendi şifrenizi belirleyin")
    _, orta, _ = st.columns([1, 2, 1])
    with orta, st.container(border=True):
        st.info("Size verilen geçici şifre yalnızca ilk giriş içindir. Yeni bir şifre belirleyene kadar panel açılmaz.")
        with st.form("zorunlu_form"):
            y1 = st.text_input("Yeni şifre (en az 8 karakter, harf ve rakam)", type="password")
            y2 = st.text_input("Yeni şifre (tekrar)", type="password")
            ep = st.text_input("E-posta (şifrenizi unutursanız kod buraya gelir)", value=_epostasi(kul), autocomplete="email")
            ok = st.form_submit_button("Şifremi Kaydet ve Gir", use_container_width=True)
    if ok:
        u = kullanici_bul(kul)
        sorun = sifre_sorunu(y1, kul)
        if y1 != y2:
            st.error("İki şifre aynı değil.")
        elif sorun:
            st.error(sorun)
        elif hmac.compare_digest(_ozet(y1, u["Tuz"]), u["Özet"]):
            st.error("Yeni şifre geçici şifreyle aynı olamaz.")
        elif ep.strip() and not eposta_gecerli(ep.strip()):
            st.error("E-posta adresi hatalı görünüyor. Düzeltin ya da boş bırakın.")
        else:
            sifre_degistir(kul, y1)
            if ep.strip() != _epostasi(kul):
                depo().guncelle("Kullanıcılar", "Kullanıcı", kul, {"E-posta": ep.strip()})
            u = kullanici_bul(kul)
            st.session_state.pop("zorunlu", None)
            _oturum_ac(u)
            st.session_state["_yaz"] = _token_uret(u)
            st.rerun()


def cikis_yap() -> None:
    for k in ("authed", "kullanici", "ad", "rol", "zorunlu"):
        st.session_state.pop(k, None)
    st.session_state["cikis"] = True
    st.session_state["_cerez_sil"] = True
    try:
        st.query_params.clear()
    except Exception:  # noqa: BLE001
        pass
    st.rerun()


def oturum_isaretleri() -> None:
    """Girişten sonra çerez + adres anahtarı yazar (sayfa yenilenince tekrar şifre sorulmasın)."""
    tok = st.session_state.pop("_yaz", None)
    if tok:
        _cerez_yaz(tok)
        try:
            st.query_params["t"] = tok
        except Exception:  # noqa: BLE001
            pass
    if st.session_state.pop("_cerez_sil", False):
        _cerez_yaz("", sil=True)


# ----------------------------------------------------------------- tema
def css() -> None:
    st.markdown(f"""
<style>
:root {{ --green:{GREEN}; }}
.stApp {{ background:{BG}; color:{INK}; }}
.block-container {{ padding-top:4rem; padding-bottom:3rem; max-width:1080px; }}
[data-testid=stHeader] {{ background:{BG}; height:3rem; }}
h1,h2,h3,h4 {{ color:{GREEN} !important; letter-spacing:-.01em; font-weight:700 !important; }}
h2 {{ font-size:28px !important; line-height:1.2 !important; padding:0 0 8px !important; }}
h3 {{ font-size:20px !important; }} h4 {{ font-size:17px !important; margin-top:8px; }}
[data-testid=stToolbarActions], [data-testid=stMainMenu], [data-testid=stAppDeployButton], [data-testid=stDecoration], [data-testid=stElementToolbar] {{ display:none !important; }}
[data-testid=stSidebar] {{ background:{GREEN}; }}
[data-testid=stSidebar] * {{ color:#EAF3EC !important; }}
[data-testid=stSidebar] button {{ background:rgba(255,255,255,.10) !important; border:1px solid rgba(255,255,255,.35) !important; }}
[data-testid=stSidebar] button:hover {{ background:rgba(255,255,255,.22) !important; }}
[data-testid=stSidebar] [role=radiogroup] {{ gap:2px; width:100%; }}
[data-testid=stSidebar] [role=radiogroup] label {{ padding:10px 12px; border-radius:10px; width:100%; min-height:44px; align-items:center; }}
[data-testid=stSidebar] [role=radiogroup] label > div > div:first-child:not(:last-child) {{ display:none; }}
[data-testid=stSidebarCollapseButton] {{ visibility:visible !important; }}
[data-testid=stSidebarCollapseButton] button {{ width:auto !important; height:42px !important; padding:0 14px !important; border-radius:12px !important; }}
[data-testid=stSidebarCollapseButton] button > * {{ display:none !important; }}
[data-testid=stSidebarCollapseButton] button::after {{ content:"✕  Kapat"; color:#fff; font-size:15px; font-weight:700; }}
[data-testid=InputInstructions] {{ display:none; }}
[data-testid=stSidebar] [role=radiogroup] label:hover {{ background:rgba(255,255,255,.08); }}
[data-testid=stSidebar] [role=radiogroup] label:has(input:checked) {{ background:rgba(255,255,255,.18); font-weight:700; }}
.serit {{ background:{GREEN}; border-radius:18px; padding:18px 20px; margin-bottom:12px; }}
.serit .ad {{ color:#fff; font-family:Georgia,serif; font-size:27px; font-weight:700; line-height:1.2; }}
.serit .gun {{ color:#C9DDD0; font-size:14px; margin-top:4px; font-variant-numeric:tabular-nums; }}
.bant {{ background:{CARD}; border:1px solid {GOLD}; border-left:5px solid {GOLD}; border-radius:12px; padding:14px 18px; margin-bottom:6px; font-size:15px; line-height:1.5; color:{INK_SOFT}; }}
.bant.kirmizi {{ border-color:{RED}; }} .bant.iyi {{ border-color:{GREEN_MID}; }}
.bant-b {{ font-size:18px; font-weight:700; color:#7A5708; margin-bottom:8px; }} .bant.kirmizi .bant-b {{ color:{RED}; }} .bant.iyi .bant-b {{ color:{GREEN}; margin-bottom:2px; }}
.bant b {{ color:{INK}; }} .bant-s {{ margin-bottom:10px; overflow-wrap:anywhere; }}
.etk {{ display:inline-block; background:#8A6A1F; color:#fff; font-size:12px; font-weight:700; letter-spacing:.5px; border-radius:5px; padding:2px 8px; margin-right:4px; }} .etk.acil {{ background:{RED}; }}
.gb-baslik {{ display:flex; justify-content:space-between; align-items:baseline; margin-top:8px; }} .gb-baslik h2, .gb-baslik h2 * {{ font-family:Georgia,serif !important; font-size:28px !important; color:{GREEN} !important; }} .gb-baslik h2 {{ padding:0 !important; }} .gb-baslik > span {{ color:{INK_SOFT}; font-size:15px; white-space:nowrap; }}
.sayaclar {{ display:grid; grid-template-columns:1fr 1fr; gap:14px; }}
.sayac {{ border-radius:18px; padding:22px 24px 18px; box-shadow:0 8px 24px rgba(26,61,45,.18); }} .sayac, .sayac * {{ color:#fff !important; }}
.sayac.altin {{ background:linear-gradient(135deg,#7A5C16 0%,#A78337 100%); }} .sayac.yesil {{ background:linear-gradient(135deg,{GREEN} 0%,{GREEN_MID} 100%); }}
.sayac-r {{ display:inline-block; font-size:12px; font-weight:700; letter-spacing:1.3px; padding:4px 12px; border-radius:99px; background:rgba(255,255,255,.16); border:1px solid rgba(255,255,255,.35); }}
.sayac-g {{ font-family:Georgia,serif; font-size:60px; font-weight:700; line-height:1.1; margin-top:10px; }} .sayac-g small {{ font-size:19px; font-weight:400; margin-left:8px; }}
.sayac-a {{ font-size:15px; margin-top:4px; }} .sayac-k {{ font-size:13px; margin-top:12px; padding-top:10px; border-top:1px solid rgba(255,255,255,.28); }}
.yk {{ background:{CARD}; border:1px solid {LINE}; border-left:5px solid {GREEN}; border-radius:12px; padding:14px 18px 6px; margin-top:14px; }}
.yk h4, .gr h4 {{ font-family:Georgia,serif; font-size:18px !important; margin:0 0 8px !important; padding:0 !important; }}
.yk-s {{ display:flex; align-items:center; gap:14px; padding:10px 0; border-top:1px solid {LINE}; font-size:15px; line-height:1.4; }}
.yk-g {{ min-width:72px; text-align:center; font-weight:700; color:#fff !important; background:{GREEN}; border-radius:99px; padding:5px 10px; white-space:nowrap; }} .yk-g.gec {{ background:{RED}; }}
.kutular {{ display:grid; grid-template-columns:repeat(5,minmax(0,1fr)); gap:12px; margin-top:14px; }}
.hk-ust {{ background:linear-gradient(140deg,#16382A 0%,{GREEN} 55%,#2F6549 100%); border-radius:20px; padding:18px; margin:4px 0 14px; box-shadow:0 8px 24px rgba(22,56,42,.22); border-bottom:4px solid {GOLD}; }}
.hk-bas {{ display:flex; gap:14px; align-items:flex-start; justify-content:space-between; }} .hk-bas > div:first-child {{ min-width:0; }}
.hk-ust .hk-ad {{ display:block; font-family:Georgia,serif; font-size:24px; line-height:1.25; color:#fff; overflow-wrap:anywhere; }}
.hk-ust .hk-ad.no {{ font-family:inherit; font-size:23px; letter-spacing:.01em; font-variant-numeric:lining-nums tabular-nums; }}
.hk-ust .hk-kupe {{ display:block; font-size:14px; color:#EBDDB8; margin-top:3px; }} .hk-ust .hk-alt {{ display:block; font-size:14px; line-height:1.45; color:rgba(255,255,255,.86); margin-top:6px; }} .hk-roz {{ margin-top:10px; line-height:2.1; }}
.hk-gebe {{ display:grid; grid-template-columns:1fr auto; gap:4px 12px; margin-top:16px; padding-top:14px; border-top:1px solid rgba(255,255,255,.18); }} .hk-gebe span {{ display:block; font-size:13px; color:rgba(255,255,255,.8); }} .hk-gebe b {{ font-size:20px; color:#fff; font-variant-numeric:tabular-nums; }} .hk-gebe > div:nth-child(2) {{ text-align:right; }}
.hk-cubuk {{ grid-column:1/-1; height:8px; border-radius:99px; background:rgba(255,255,255,.2); overflow:hidden; margin-top:6px; }} .hk-cubuk i {{ display:block; height:100%; border-radius:99px; background:linear-gradient(90deg,{GOLD},#E6CD8F); }}
[class*="st-key-hkb_"] {{ background:{CARD}; border:1px solid {LINE}; border-radius:18px; padding:16px 16px 18px; gap:10px; box-shadow:0 2px 12px rgba(26,61,45,.05); }}
[class*="st-key-hkb_"] [data-testid=stMarkdownContainer] {{ margin-bottom:0 !important; }} [class*="st-key-hkb_"] {{ margin-top:2px; }}
.hk-h {{ display:flex; justify-content:space-between; align-items:baseline; gap:10px; padding-bottom:10px; border-bottom:1px solid {LINE}; }} .hk-h b {{ font-family:Georgia,serif; font-size:19px; color:{GREEN}; padding-left:11px; border-left:4px solid {GOLD}; line-height:1.2; }} .hk-h span {{ font-size:13px; color:{INK_SOFT}; white-space:nowrap; }}
.hk-oz {{ display:grid; grid-template-columns:repeat(auto-fill,minmax(135px,1fr)); gap:16px 14px; }} .hk-oz span {{ display:block; font-size:13px; color:{INK_SOFT}; }} .hk-oz b {{ display:block; font-size:19px; line-height:1.35; color:{GREEN}; font-variant-numeric:lining-nums tabular-nums; }} .hk-oz i {{ display:block; font-style:normal; font-size:13px; color:{INK_SOFT}; overflow-wrap:anywhere; }}
.hk-satir {{ display:flex; justify-content:space-between; align-items:center; gap:12px; padding:9px 0; }} .hk-satir + .hk-satir {{ border-top:1px solid {LINE}; }} .hk-satir > div {{ min-width:0; }} .hk-satir b {{ display:block; font-size:16px; overflow-wrap:anywhere; }} .hk-satir div > span {{ display:block; font-size:14px; line-height:1.45; color:{INK_SOFT}; }} .hk-satir .rozet {{ flex:none; max-width:130px; text-align:center; }}
[class*="st-key-hkb_"] .bilgi {{ border:0; padding:0; border-radius:0; }} [class*="st-key-hkb_"] .gecmis {{ border:0; border-radius:0; margin:0; }} [class*="st-key-hkb_"] .olay {{ padding:10px 0 10px 12px; grid-template-columns:84px 1fr; }}
.hk-eksik {{ font-size:13px; color:#7A5708; background:{AMBER_PALE}; border-radius:10px; padding:8px 12px; }}
.hk-islem {{ font-size:13px; font-weight:700; letter-spacing:.06em; text-transform:uppercase; color:{INK_SOFT}; margin-top:10px; }}
.hk-vesika, .hk-yok {{ width:114px; height:146px; flex:none; border-radius:10px; border:1px solid {LINE}; box-shadow:0 2px 8px rgba(26,61,45,.12); }}
.hk-yok {{ background:rgba(255,255,255,.1); border:1px dashed rgba(255,255,255,.45); color:#fff; font-size:13px; display:flex; flex-direction:column; align-items:center; justify-content:center; }} .hk-yok span {{ font-size:40px; line-height:1.3; }}
.hk-vesika {{ border:3px solid {GOLD}; overflow:hidden; }} .hk-vesika summary {{ list-style:none; cursor:zoom-in; padding:0 !important; height:100%; }} .hk-vesika summary::-webkit-details-marker, .hk-vesika summary::marker {{ display:none; content:""; }}
.hk-vesika img {{ width:100%; height:140px; object-fit:cover; display:block; margin:0; border-radius:7px; max-width:none; }}
.hk-vesika[open] {{ overflow:visible; }} .hk-vesika[open] summary {{ position:fixed; inset:0; z-index:1000000; height:auto; background:rgba(0,0,0,.9); display:flex; align-items:center; justify-content:center; cursor:zoom-out; }}
.hk-vesika[open] img {{ width:auto; height:auto; max-width:96vw; max-height:86vh; min-width:min(96vw,520px); object-fit:contain; }}
.hk-vesika summary i {{ display:none; }} .hk-vesika[open] summary i {{ display:block; position:absolute; bottom:28px; left:0; right:0; text-align:center; color:#fff; font-style:normal; font-size:15px; }}
.kutu {{ background:{CARD}; border:1px solid {LINE}; border-top:4px solid {GREEN}; border-radius:12px; padding:16px 8px 14px; text-align:center; box-shadow:0 2px 10px rgba(26,61,45,.06); }}
.kutu-d {{ font-family:Georgia,serif; font-size:32px; font-weight:700; line-height:1.15; white-space:nowrap; }} .kutu-e {{ font-size:13px; color:{INK_SOFT}; margin-top:4px; line-height:1.3; }}
.grafikler {{ display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); gap:14px; margin-top:14px; }}
.gr {{ background:{CARD}; border:1px solid {LINE}; border-radius:14px; padding:16px 18px; }}
.halka {{ width:150px; height:150px; border-radius:50%; margin:6px auto 14px; position:relative; box-shadow:0 4px 14px rgba(35,57,43,.14); }}
.halka > div {{ position:absolute; inset:16px; background:{CARD}; border-radius:50%; display:flex; flex-direction:column; align-items:center; justify-content:center; }}
.halka b {{ font-family:Georgia,serif; font-size:28px; line-height:1.1; }} .halka span {{ font-size:12px; color:{INK_SOFT}; }}
.gr-s {{ display:flex; align-items:center; gap:10px; padding:9px 0; border-bottom:1px solid {LINE}; font-size:15px; }} .gr-s:last-child {{ border-bottom:0; }}
.gr-s i {{ width:12px; height:12px; border-radius:50%; flex:none; }} .gr-s span {{ margin-left:auto; color:{INK_SOFT}; white-space:nowrap; }} .gr-s b {{ min-width:46px; text-align:right; }}
.buyuk {{ text-align:center; font-family:Georgia,serif; font-size:40px; font-weight:700; color:{GREEN}; line-height:1.1; }} .buyuk span {{ display:block; font:400 13px 'Source Sans',sans-serif; color:{INK_SOFT}; }}
.cubuklar {{ display:flex; align-items:flex-end; gap:4px; margin-top:14px; }} .cubuklar > div {{ flex:1; min-width:0; text-align:center; }}
.cubuklar b {{ font-size:13px; display:block; min-height:18px; }} .cubuklar i {{ display:block; max-width:26px; margin:2px auto; border-radius:6px 6px 3px 3px; background:linear-gradient(180deg,{GOLD},{GREEN}); }} .cubuklar span {{ font-size:11px; color:{INK_SOFT}; }}
.orta {{ text-align:center; margin-top:6px; }} .hap {{ display:inline-block; background:{GREEN_PALE}; color:{GREEN}; font-weight:700; font-size:14px; border-radius:99px; padding:5px 14px; }}
.de {{ margin-top:16px; }} .de > div {{ display:flex; justify-content:space-between; font-size:14px; }} .de p {{ display:flex; height:14px; border-radius:99px; overflow:hidden; margin:6px 0 0; }} .de i {{ display:block; height:100%; }}
@media (max-width: 900px) {{ .grafikler {{ grid-template-columns:1fr; }} .kutular {{ grid-template-columns:repeat(2,minmax(0,1fr)); gap:10px; }} }}
@media (max-width: 640px) {{ .sayaclar {{ grid-template-columns:1fr; }} }}
@media (max-width: 768px) {{ input, textarea, select {{ font-size:16px !important; }} }}
div.kpigrid {{ display:grid; grid-template-columns:repeat(4,minmax(0,1fr)); gap:12px; margin-bottom:8px; }}
.kpi {{ background:{CARD}; border:1px solid {LINE}; border-radius:14px; padding:14px 16px; }}
.kpi .e {{ font-size:13px; color:{INK_SOFT}; line-height:1.3; }}
.kpi .d {{ font-size:26px; font-weight:700; color:{GREEN}; line-height:1.2; margin-top:4px; white-space:nowrap; font-variant-numeric:lining-nums tabular-nums; }}
.kpi .d.uzun {{ font-size:20px; }}
.kpi .a {{ font-size:13px; color:{INK_SOFT}; margin-top:4px; line-height:1.35; }}
.rozet {{ display:inline-block; padding:3px 10px; border-radius:99px; font-size:13px; font-weight:600; }}
.r-kirmizi {{ background:{RED_PALE}; color:{RED}; }}
.r-sari {{ background:{AMBER_PALE}; color:#7A5708; }}
.r-yesil {{ background:{GREEN_PALE}; color:{GREEN}; }}
.r-mavi {{ background:{BLUE_PALE}; color:{BLUE}; }}
.r-gri {{ background:#E8ECE8; color:{INK_SOFT}; }}
.uyari {{ border-left:4px solid {GRAY}; background:{CARD}; border-radius:10px; padding:10px 14px; margin:4px 0; font-size:15px; line-height:1.45; }}
.uyari.kirmizi {{ border-color:{RED}; }} .uyari.sari {{ border-color:{AMBER}; }} .uyari.yesil {{ border-color:{GREEN_MID}; }}
.uyari b {{ color:{INK}; }}
.ipucu {{ color:{INK_SOFT}; font-size:14px; }}
.bilgi {{ display:grid; grid-template-columns:repeat(auto-fill,minmax(145px,1fr)); gap:12px 16px; background:{CARD}; border:1px solid {LINE}; border-radius:14px; padding:14px 16px; }}
.bilgi span {{ display:block; font-size:13px; color:{INK_SOFT}; }} .bilgi b {{ font-size:15px; overflow-wrap:anywhere; }}
[data-testid=stExpandSidebarButton] {{ background:{GREEN} !important; border-radius:12px !important; width:auto !important; height:42px !important; padding:0 16px !important; }}
[data-testid=stExpandSidebarButton] > * {{ display:none !important; }}
[data-testid=stExpandSidebarButton]::after {{ content:"☰  Menü"; color:#fff; font-size:15px; font-weight:700; }}
[data-testid=stElementContainer]:has(> [data-testid=stMarkdown] style), [data-testid=stElementContainer]:has(iframe[height="0"]) {{ position:absolute; height:0; overflow:hidden; }}
.gecmis {{ background:{CARD}; border:1px solid {LINE}; border-radius:14px; overflow:hidden; margin-bottom:8px; }}
.olay {{ display:grid; grid-template-columns:92px 1fr; gap:12px; padding:12px 16px; border-left:4px solid {GRAY}; font-size:15px; line-height:1.4; }}
.olay + .olay {{ border-top:1px solid {LINE}; }}
.olay .tarih {{ color:{INK_SOFT}; font-size:14px; font-variant-numeric:tabular-nums; }}
.olay.kirmizi {{ border-left-color:{RED}; }} .olay.sari {{ border-left-color:{AMBER}; }} .olay.yesil {{ border-left-color:{GREEN_MID}; }} .olay.mavi {{ border-left-color:{BLUE}; }}
.ozellik > div {{ display:grid; grid-template-columns:1fr auto; gap:0 12px; padding:8px 0; border-bottom:1px solid {LINE}; font-size:15px; }}
.ozellik b {{ text-align:right; max-width:210px; }} .ozellik i {{ grid-column:1/-1; font-style:normal; font-size:13px; color:{INK_SOFT}; }}
div[data-testid=stForm] {{ background:{CARD}; border:1px solid {LINE}; border-radius:14px; padding:16px; }}
[data-testid=stExpander] details {{ background:{CARD}; border:1px solid {LINE}; border-radius:14px; }}
[data-testid=stExpander] .uyari {{ background:{BG}; }}
.stButton>button, .stFormSubmitButton>button, .stDownloadButton>button {{ border-radius:12px; font-weight:600; min-height:46px; }}
.st-key-kg_tur [role=radiogroup] {{ display:grid; grid-template-columns:repeat(auto-fill,minmax(150px,1fr)); gap:8px; width:100%; }}
.st-key-kg_tur, .st-key-kg_tur [data-testid=stRadio] {{ width:100% !important; }}
.st-key-kg_tur [role=radiogroup] label {{ background:{CARD}; border:1px solid {LINE}; border-radius:12px; min-height:46px; padding:8px 12px; margin:0; align-items:center; }}
.st-key-kg_tur [role=radiogroup] label:has(input:checked) {{ background:{GREEN_PALE}; border-color:{GREEN}; font-weight:700; }}
@media (max-width: 640px) {{
 .block-container {{ padding-left:14px; padding-right:14px; }}
 div.kpigrid {{ grid-template-columns:repeat(2,minmax(0,1fr)); gap:8px; }}
 .kpi {{ padding:12px 14px; }} .kpi .d {{ font-size:23px; }} .kpi .d.uzun {{ font-size:19px; }}
 .st-key-kg_tur [role=radiogroup] {{ grid-template-columns:repeat(2,minmax(0,1fr)); }}
}}
</style>""", unsafe_allow_html=True)


def ust_serit(ad: str, alt: str) -> None:
    st.markdown(f"<div class='serit'><div class='ad'>{ad}</div><div class='gun'>{alt}</div></div>", unsafe_allow_html=True)


def kpi(baslik: str, deger, alt: str = "") -> str:
    return f"<div class='kpi'><div class='e'>{baslik}</div><div class='d{' uzun' if len(str(deger)) > 8 else ''}'>{deger}</div><div class='a'>{alt}</div></div>"


def kpi_satiri(ogeler: list[tuple]) -> None:
    st.markdown("<div class='kpigrid'>" + "".join(kpi(*o) for o in ogeler) + "</div>", unsafe_allow_html=True)


def rozet(metin: str, tur: str = "gri") -> str:
    return f"<span class='rozet r-{tur}'>{metin}</span>"


def fmt(x, ondalik: int = 1, bos: str = "–") -> str:
    if x is None or (isinstance(x, float) and pd.isna(x)):
        return bos
    return f"{x:,.{ondalik}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def hayvan_etiketleri(hayvanlar: pd.DataFrame) -> dict[str, str]:
    """küpe -> 'Sırt No · Ad · Küpe' (seçim kutularında gösterilir)"""
    e = {}
    for _, h in hayvanlar.iterrows():
        parca = [p for p in (h["Sırt No"], h["Ad"]) if str(p).strip()]
        e[h["Küpe No"]] = (" · ".join(parca) + " · " if parca else "") + h["Küpe No"]
    return e


def turkce_ceviri() -> None:
    """Streamlit'in İngilizce birkaç metnini Türkçeye çevirir."""
    js = ("(function(){if(window.__trc)return;window.__trc=1;var S={'Press Enter to submit form':'Kaydetmek için Enter',"
          "'Select all':'Hepsini seç','Choose options':'Seçin','Choose an option':'Seçin','No results':'Sonuç yok','Add row':'Satır ekle','Browse files':'Dosya seç','Upload':'Dosya seç','Drag and drop file here':'Dosyayı buraya sürükleyin'};"
          "function f(){var w=document.createTreeWalker(document.body,NodeFilter.SHOW_TEXT),n;while(n=w.nextNode()){"
          "var t=n.nodeValue.trim();if(S[t])n.nodeValue=S[t];else if(t.indexOf('MB per file')>-1)n.nodeValue=t.replace('200MB per file','En fazla 200 MB');}}"
          "new MutationObserver(f).observe(document.body,{childList:true,subtree:true,characterData:true});f();"
          "var KB='[data-testid=stSidebarCollapseButton] button,[data-testid=stSidebar] button[data-testid=stBaseButton-headerNoPadding]',tik=0,var_=0;"
          # telefonda girişten sonra menü kendiliğinden açılıp sayfayı örtmesin (kullanıcı kendisi açtıysa dokunma)
          "function m(){var s=document.querySelector('[data-testid=stSidebar]');if(!s){var_=0;return;}if(var_)return;var_=1;"
          "if(window.matchMedia('(max-width: 768px)').matches&&Date.now()-tik>2500)setTimeout(function(){var b=document.querySelector(KB);"
          "if(b&&Date.now()-tik>2500&&s.getBoundingClientRect().left>-20)b.click();},200);}"
          "new MutationObserver(m).observe(document.body,{childList:true,subtree:true});m();"
          "document.addEventListener('click',function(e){if(e.target.closest&&e.target.closest('[data-testid=stExpandSidebarButton]'))tik=Date.now();var l=e.target.closest&&e.target.closest('[data-testid=stSidebar] [role=radiogroup] label');"
          "if(!l||!window.matchMedia('(max-width: 768px)').matches)return;"
          "setTimeout(function(){var b=document.querySelector('[data-testid=stSidebarCollapseButton] button,[data-testid=stSidebar] button[data-testid=stBaseButton-headerNoPadding]');if(b)b.click();},350);},true);"
          "})();"
          # telefonda "Ana Ekrana Ekle" için simge ve ad (uygulamanın ve dış çerçevenin başlığına)
          "try{var tb=location.href.split(/[?#]/)[0];if(tb.slice(-1)!='/')tb+='/';[document,window.parent.document].forEach(function(d){"
          "if(d.getElementById('trc-ikon'))return;d.querySelectorAll('link[rel^=apple-touch-icon]').forEach(function(x){x.remove();});"
          "var l=d.createElement('link');l.id='trc-ikon';l.rel='apple-touch-icon';l.setAttribute('sizes','180x180');l.href=tb+'app/static/" + ikon_adi() + "-180.png';d.head.appendChild(l);"
          "var m=d.createElement('meta');m.name='apple-mobile-web-app-title';m.content=" + json.dumps(ciftlik_adi().replace(" Çiftliği", "")) + ";d.head.appendChild(m);});}catch(e){}"
          # Streamlit barındırma simgeleri (kırmızı taç, 'Created by') uygulamanın dışındaki çerçevede durur
          "try{var h=window.parent.document;if(window.parent!==window&&!h.getElementById('trc-gizle')){var c=h.createElement('style');c.id='trc-gizle';"
          "c.textContent='[class*=_viewerBadge_],[class*=_profileContainer_]{display:none !important}';"
          "h.head.appendChild(c);}}catch(e){}")
    components.html("<script>try{var d=window.parent.document;d.documentElement.setAttribute('lang','tr');"
                    "if(!window.parent.__trc){var s=d.createElement('script');s.textContent=" + json.dumps(js) +
                    ";d.head.appendChild(s);}}catch(e){}</script>", height=0)
