"""Panel sayfaları."""
from __future__ import annotations

import base64
import html
import io
import re
from urllib.parse import quote
from datetime import date, timedelta

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import boga
import logic
import pasaport
import ortak
from logic import tarih_oku, tr_tarih, sayi
from ortak import fmt, kpi_satiri, rozet
from store import SEKMELER, yeni_id, simdi

SUT_ILAC_NOTU = "Süt ve et çekme günlerini ilacın prospektüsünden/veterinerden öğrenip siz girersiniz; panel hiçbir ilaç dozu veya süresi uydurmaz."
IRKLAR = ["", "Siyah Alaca (Holstein)", "Montofon (Simental)", "Jersey", "Esmer (Brown Swiss)", "Angus", "Şarole", "Limuzin",
          "Melez", "Yerli", "Diğer"]
GIRIS = ["Doğum", "Satın alma", "Diğer"]
FOTO_SINIR_BYTE = 130_000  # base64 ile 4 hücreye (4 × 45.000 karakter) sığar
AY_KISA = ["Oca", "Şub", "Mar", "Nis", "May", "Haz", "Tem", "Ağu", "Eyl", "Eki", "Kas", "Ara"]
CIKIS = ["Satıldı", "Öldü", "Kesildi", "Ayıklandı (reform)", "Diğer"]


def _karta_git(anahtar: str) -> None:
    """Seçilen hayvanın kartını açar (geri çağırma olarak çalışır, menü durumu burada değiştirilebilir)."""
    k = st.session_state.get(anahtar)
    if k:
        st.session_state["kart_git"] = k
        st.session_state["menu"] = "Hayvan Kartı"
        st.session_state[anahtar] = None


def veri() -> dict:
    d = ortak.depo()
    d.on_yukle(["Hayvanlar", "Olaylar", "Süt", "Ayarlar"])
    h, o, s = d.oku("Hayvanlar"), d.oku("Olaylar"), d.oku("Süt")
    ay = ortak.ayarlar()
    b = ortak.bugun()
    return {"d": d, "h": h, "o": o, "s": s, "ay": ay, "b": b, "t": logic.hayvan_tablosu(h, o, ay, b)}


def _bildir_yenile(mesaj: str) -> None:
    """Başarı mesajını saklayıp sayfayı yeniler; mesaj yenilemeden sonra gösterilir."""
    st.session_state["_bildir"] = mesaj
    st.rerun()


def _duzelt(d, sekme: str, df: pd.DataFrame, alanlar: list, anahtar: str, etiket, baslik: str = "Bir kaydı düzelt / sil") -> None:
    """Hatalı girilen kaydı düzeltme ya da silme. alanlar: [(kolon, etiket, tip, secenekler)], tip: 'tarih' | 'metin' | 'sayi' | 'sec'."""
    if df.empty:
        return
    with st.expander(baslik):
        sec = st.selectbox("Kayıt", list(df["ID"]), index=None, placeholder="Seçin", key=f"{anahtar}_dz_sec",
                           format_func=lambda i: etiket(df[df["ID"] == i].iloc[0]))
        if not sec:
            return
        r = df[df["ID"] == sec].iloc[0]
        with st.form(f"{anahtar}_dz_form_{sec}"):
            giris = {}
            for kolon, et, tip, secenek in alanlar:
                kk = f"{anahtar}_dz_{kolon}_{sec}"
                if tip == "tarih":
                    giris[kolon] = st.date_input(et, value=tarih_oku(r[kolon]) or ortak.bugun(), format="DD.MM.YYYY", key=kk)
                elif tip == "sec":
                    liste = list(secenek)
                    if r[kolon] not in liste:
                        liste = [r[kolon]] + liste
                    giris[kolon] = st.selectbox(et, liste, index=liste.index(r[kolon]), key=kk)
                else:
                    giris[kolon] = st.text_input(et, r[kolon], key=kk)
            c = st.columns(2)
            kaydet = c[0].form_submit_button("Değişikliği kaydet", type="primary", use_container_width=True)
            sil = c[1].form_submit_button("Bu kaydı sil", use_container_width=True)
        if kaydet:
            yeni, hata = {}, []
            for kolon, et, tip, _ in alanlar:
                v = giris[kolon]
                if tip == "tarih":
                    if v is None or v > ortak.bugun():
                        hata.append(f"{et} boş ya da ileri bir gün olamaz")
                        continue
                    yeni[kolon] = v.isoformat()
                elif tip == "sayi":
                    v = str(v).strip().replace(",", ".")
                    if v and sayi(v, -1) < 0:
                        hata.append(f"{et} sayı olmalı")
                    yeni[kolon] = v
                else:
                    yeni[kolon] = str(v).strip()
            if hata:
                st.error("; ".join(hata))
            else:
                d.guncelle(sekme, "ID", sec, yeni)
                _bildir_yenile("Kayıt düzeltildi.")
        if sil:
            d.sil(sekme, "ID", sec)
            _bildir_yenile("Kayıt silindi.")


def _liste_yonet(d, sekme: str, alanlar: list, zorunlu: list, anahtar: str) -> None:
    """Telefonda rahat liste: tablo + 'Ekle' formu + silme. alanlar: (kolon, etiket, secenekler|None, ipucu)."""
    p = d.oku(sekme)
    if p.empty:
        st.caption("Henüz kayıt yok.")
    else:
        st.dataframe(p.drop(columns=["ID"]), hide_index=True, use_container_width=True)
    with st.form(f"{anahtar}_form", clear_on_submit=True):
        st.markdown("**Yeni ekle**")
        v = {}
        for kolon, etiket, sec, ipucu in alanlar:
            if sec:
                v[kolon] = st.selectbox(etiket, sec, help=ipucu)
            else:
                v[kolon] = st.text_input(etiket, help=ipucu)
        if st.form_submit_button("Ekle", type="primary", use_container_width=True):
            eksik = [e for k, e, _, _ in alanlar if k in zorunlu and not str(v[k]).strip()]
            if eksik:
                st.error("Şunu yazın: " + ", ".join(eksik))
            else:
                kayit = {k: str(x).strip().replace(",", ".") if k.endswith("(gün)") or k.startswith("Kg") else str(x).strip() for k, x in v.items()}
                if _ayni_kayit(p, kayit, list(kayit)):
                    st.error("Aynısı listede zaten var, tekrar eklenmedi.")
                else:
                    kayit["ID"] = yeni_id()
                    d.ekle(sekme, [kayit])
                    _bildir_yenile("Eklendi.")
    sayisal = lambda k: k.endswith("(gün)") or k.startswith("Kg")
    _duzelt(d, sekme, p, [(k, e, "sayi" if sayisal(k) else ("sec" if sec else "metin"), sec) for k, e, sec, _ in alanlar], anahtar,
            lambda r: " · ".join(str(r[k]) for k, _, _, _ in alanlar[:3] if str(r[k]).strip()))


TEK_KAYIT = {"Tohumlama", "Gebelik Kontrolü", "Doğum", "Kızgınlık", "Kuruya Çıkarma", "Tartım", "Sütten Kesim", "Düşük"}  # hayvan başına günde bir


def _olay_var(o: pd.DataFrame, kupe: str, tur: str, tarih: date, detay: str) -> bool:
    """Aynı hayvana aynı gün aynı işlem girilmiş mi? İlaç, aşı ve notta adı/içeriği de aynıysa tekrar sayılır."""
    x = o[(o["Küpe No"] == kupe) & (o["Tür"] == tur) & (o["Tarih"] == tarih.isoformat())]
    if tur not in TEK_KAYIT:
        x = x[x["Detay"].str.strip().str.lower() == str(detay).strip().lower()]
    return not x.empty


def _ayni_kayit(df: pd.DataFrame, kayit: dict, kolonlar: list[str]) -> bool:
    """Tabloda bu kolonların hepsi aynı olan bir satır var mı?"""
    x = df
    for k in kolonlar:
        x = x[x[k].astype(str).str.strip().str.lower() == str(kayit[k]).strip().lower()]
    return not x.empty


def _kim() -> str:
    return st.session_state.get("kullanici", "")


def olay_ekle(d, tarih: date, kupeler: list[str], tur: str, detay="", deger="", deger2="", notu="") -> None:
    d.ekle("Olaylar", [{"ID": yeni_id(), "Tarih": tarih.isoformat(), "Küpe No": k, "Tür": tur, "Detay": detay,
                        "Değer": deger, "Değer2": deger2, "Not": notu, "Kullanıcı": _kim(), "Kayıt Zamanı": simdi()}
                       for k in kupeler])


def sirada(V: dict, siniflar: list[str] | None = None) -> pd.DataFrame:
    t = V["t"]
    t = t[t["Durum"] == "Sürüde"]
    return t if siniflar is None else t[t["Sınıf"].isin(siniflar)]


def df_goster(df: pd.DataFrame, **kw) -> None:
    g = df.copy()
    for c in g.columns:
        if g[c].dtype == object:
            g[c] = g[c].map(lambda x: tr_tarih(x) if isinstance(x, date) else x)
    st.dataframe(g, hide_index=True, use_container_width=True, **kw)


def _tarih_girdi(etiket: str, anahtar: str, varsayilan=None, **kw):
    return st.date_input(etiket, value=varsayilan if varsayilan is not None else ortak.bugun(), key=anahtar,
                         format="DD.MM.YYYY", **kw)


# =====================================================================  GENEL BAKIŞ
def genel_bakis(V: dict) -> None:
    d, t, b = V["d"], V["t"], V["b"]
    k = logic.gostergeler(t, V["o"], V["h"], V["s"], b)
    ortak.ust_serit(ortak.ciftlik_adi(), "Süt sığırcılığı · Sürü takip paneli")
    _sifre_istekleri()
    if k["toplam"] == 0:
        st.info("Henüz hayvan kaydı yok. **Sürü** sayfasından hayvanları ekleyerek başlayın.")
        return
    U = logic.uyarilar(t, V["h"], V["o"], V["s"], V["ay"], b, d.oku("Aşı Programı"))
    sut = V["s"]
    bugun_sut = (not sut.empty) and (sut["Tarih"] == b.isoformat()).any()
    st.markdown(_is_bandi_html(U), unsafe_allow_html=True)
    st.markdown(f"<div class='gb-baslik'><h2>Genel Bakış</h2><span>{tr_tarih(b)}</span></div>", unsafe_allow_html=True)
    etik = ortak.hayvan_etiketleri(V["h"])
    st.selectbox("Hayvan ara", list(t["Küpe No"]), format_func=lambda kk: etik.get(kk, kk), index=None,
                 placeholder="🔍 Küpe no, sırt no veya ad yazın", key="ana_ara", label_visibility="collapsed",
                 on_change=_karta_git, args=("ana_ara",))
    st.markdown(_ozet_html(V, k), unsafe_allow_html=True)
    st.markdown("#### Ayrıntılar")
    t1, t4, t2, t3 = st.tabs(["Bugünün işleri", "Doğum & yavrular", "Sürü durumu", "Ajanda (30 gün)"])
    with t1:
        if k["sagmal"] and not bugun_sut:
            st.warning("Bugünün süt kaydı henüz girilmemiş. **Süt** sayfasından girebilirsiniz.")
        if not U:
            st.success("Şu an bekleyen iş yok. ✅")
        else:
            kir = sum(1 for u in U if u["seviye"] == "kirmizi")
            st.markdown(f"### {rozet(str(kir) + ' acil', 'kirmizi') if kir else ''} "
                        f"{rozet(str(len(U) - kir) + ' diğer', 'sari')}", unsafe_allow_html=True)
            kategoriler: dict[str, list[dict]] = {}
            for u in U:
                kategoriler.setdefault(u["kategori"], []).append(u)
            sira = sorted(kategoriler.items(), key=lambda kv: ({"kirmizi": 0, "sari": 1, "yesil": 2}[kv[1][0]["seviye"]], kv[0]))
            for kat, liste in sira:
                sev = liste[0]["seviye"]
                with st.expander(f":{'red' if sev == 'kirmizi' else 'orange' if sev == 'sari' else 'green'}-badge[{len(liste)}]  **{kat}**",
                                 expanded=(sev == "kirmizi")):
                    for u in liste:
                        st.markdown(f"<div class='uyari {u['seviye']}'><b>{u['ad'] or u['kupe']}</b> "
                                    f"<span class='ipucu'>({u['kupe']})</span><br>{u['mesaj']}</div>", unsafe_allow_html=True)
    with t4:
        _dogum_yavru(V)
    with t2:
        _suru_durumu(V)
    with t3:
        _ajanda(V)


def _gecici_goster() -> None:
    """Yeni verilen geçici şifreyi bir kez gösterir; WhatsApp'a hazır mesajla açılır."""
    if "_gecici" not in st.session_state:
        return
    ad, gs = st.session_state["_gecici"]
    st.success(f"**{ad}** için geçici şifre (bir kez gösterilir, girişte kendi şifresini belirler):")
    st.code(gs)
    mesaj = (f"{ortak.ciftlik_adi()} paneli\nLink: {ortak.panel_linki()}\nKullanıcı adı: {ad}\nGeçici şifre: {gs}\n"
             "Girince kendi şifreni belirlemeni isteyecek.")
    st.link_button("WhatsApp'tan gönder", "https://wa.me/?text=" + quote(mesaj), type="primary", use_container_width=True)
    if st.button("Tamam, gönderdim", use_container_width=True):
        st.session_state.pop("_gecici")
        st.rerun()


def _sifre_istekleri() -> None:
    """Sistem yöneticisine, 'Şifremi unuttum' diyen kullanıcıları gösterir."""
    if not ortak.sistem_yoneticisi():
        return
    for kul in ortak.sifre_istekleri():
        with st.container(border=True):
            st.markdown(f"**{html.escape(kul)}** şifresini unutmuş, yeni şifre istiyor.")
            if st.button("Yeni şifre ver", key=f"sifre_ver_{kul}", type="primary", use_container_width=True):
                st.session_state["_gecici"] = (kul, ortak.yeni_sifre_ver(kul))
                st.rerun()
    _gecici_goster()


def _is_bandi_html(U: list[dict]) -> str:
    """Sayfanın başındaki bant: acil ve sıradaki işler, hayvan adlarıyla."""
    if not U:
        return "<div class='bant iyi'><div class='bant-b'>Bekleyen iş yok</div><div class='ipucu'>Acil ya da yaklaşan bir iş görünmüyor.</div></div>"
    grup: dict[tuple, list[str]] = {}
    for u in U:
        grup.setdefault((0 if u["seviye"] == "kirmizi" else 1, u["kategori"]), []).append(str(u["ad"] or u["kupe"]))
    sira = sorted(grup.items(), key=lambda kv: (kv[0][0], -len(kv[1])))
    acil = len({a for (s_, _), l in grup.items() if s_ == 0 for a in l})
    sat = ""
    if len(sira) > 5:  # tohumlama yaşı bildirimi "başlık daha"nın altında kalmasın
        yer = next((i for i, x in enumerate(sira) if "tohumlama yapılabilir" in x[0][1]), 0)
        if yer > 4:
            sira.insert(4, sira.pop(yer))
    for (s_, kat), adlar in sira[:5]:
        ilk = ", ".join(html.escape(a) for a in adlar[:6]) + (f" +{len(adlar) - 6}" if len(adlar) > 6 else "")
        sat += (f"<div class='bant-s'><span class='etk {'acil' if s_ == 0 else ''}'>{'ACİL' if s_ == 0 else 'SIRADA'}</span> <b>{html.escape(kat)}</b>"
                f"<div>{len(adlar)} hayvan: <b>{ilk}</b></div></div>")
    if len(sira) > 5:
        sat += f"<div class='ipucu'>ve {len(sira) - 5} başlık daha</div>"
    bas = f"{acil} hayvanda acil iş var" if acil else f"{len({a for l in grup.values() for a in l})} hayvan için sırada iş var"
    return (f"<div class='bant{' kirmizi' if acil else ''}'><div class='bant-b'>{bas}</div>{sat}"
            "<div class='ipucu'>Ne yapılacağı: aşağıda <b>Ayrıntılar › Bugünün işleri</b>.</div></div>")


def _sayac_html(tur: str, etiket: str, satir, tarih_kol: str, b: date, alt: str, kim: str) -> str:
    """Büyük geri sayım kartı. satir: en yakın hayvanın tablo satırı ya da None."""
    if satir is None:
        return f"<div class='sayac {tur}'><span class='sayac-r'>{etiket}</span><div class='sayac-g'>–</div><div class='sayac-a'>Gebe ya da tohumlu hayvan yok</div></div>"
    gun = (satir[tarih_kol] - b).days
    ana = f"{gun}<small>gün</small>" if gun > 0 else "BUGÜN" if gun == 0 else f"{-gun}<small>gün geçti</small>"
    return (f"<div class='sayac {tur}'><span class='sayac-r'>{etiket}</span><div class='sayac-g'>{ana}</div>"
            f"<div class='sayac-a'>{html.escape(ortak_ad(satir))} · {alt}: <b>{tr_tarih(satir[tarih_kol])}</b></div><div class='sayac-k'>{kim}</div></div>")


def _halka(dilimler: list[tuple], orta: str, alt: str) -> str:
    """CSS halka grafik. dilimler: (sayı, renk)."""
    top = sum(n for n, _ in dilimler) or 1
    p, bas = [], 0.0
    for n, renk in dilimler:
        son = bas + 100.0 * n / top
        p.append(f"{renk} {bas:.2f}% {son:.2f}%")
        bas = son
    return (f"<div class='halka' style='background:conic-gradient({', '.join(p)})'><div><b>{orta}</b><span>{alt}</span></div></div>")


def _ozet_html(V: dict, k: dict) -> str:
    """Sayaçlar, yaklaşanlar listesi, sayı kutuları ve grafikler."""
    t, b = V["t"], V["b"]
    x = t[t["Durum"] == "Sürüde"]
    var = lambda v: v is not None and not pd.isna(v)
    g = x[x["Üreme"].isin(["Gebe", "Gebe (kuruda)", "Tohumlandı"]) & x["Beklenen Doğum"].map(var)]
    kesin = g[g["Üreme"] != "Tohumlandı"]
    dog = (kesin if len(kesin) else g).sort_values("Beklenen Doğum")
    kur = g[(g["Üreme"] != "Gebe (kuruda)") & g["Kuruya Çıkış"].map(var)]
    kur_k = kur[kur["Üreme"] == "Gebe"]
    kur = (kur_k if len(kur_k) else kur).sort_values("Kuruya Çıkış")
    bekleyen = len(g) - len(kesin)
    not_ = "" if len(kesin) else " · gebelik henüz doğrulanmadı"
    h = "<div class='sayaclar'>" + _sayac_html(
        "altin", "DOĞUMA KALAN", dog.iloc[0] if len(dog) else None, "Beklenen Doğum", b, "beklenen doğum",
        f"{len(kesin)} gebe · {bekleyen} tohumlu, kontrol bekliyor{not_}") + _sayac_html(
        "yesil", "KURUYA ÇIKARMAYA KALAN", kur.iloc[0] if len(kur) else None, "Kuruya Çıkış", b, "kuruya çıkış",
        f"Doğumdan {logic.ayar_al(V['ay'], 'kuruya_once_gun')} gün önce{not_ if not len(kur_k) else ''}") + "</div>"
    # yaklaşanlar
    olay = [((r["Beklenen Doğum"] - b).days, r, "doğum", r["Beklenen Doğum"]) for _, r in g.iterrows()]
    olay += [((r["Kuruya Çıkış"] - b).days, r, "kuruya çıkarma", r["Kuruya Çıkış"]) for _, r in g.iterrows()
             if r["Üreme"] != "Gebe (kuruda)" and var(r["Kuruya Çıkış"])]
    olay = sorted((o for o in olay if o[0] <= 90), key=lambda o: o[0])[:6]
    if olay:
        sat = "".join(
            f"<div class='yk-s'><span class='yk-g{' gec' if n < 0 else ''}'>{abs(n)} gün</span><div><b>{html.escape(ortak_ad(r))}</b> için {ne} "
            f"{'<b>' + str(n) + ' gün kaldı</b>' if n > 0 else '<b>bugün</b>' if n == 0 else '<b>' + str(-n) + ' gün geçti</b>'}"
            f"<div class='ipucu'>{tr_tarih(ta)}{' · gebelik doğrulanmadı' if r['Üreme'] == 'Tohumlandı' else ''}</div></div></div>" for n, r, ne, ta in olay)
        h += f"<div class='yk'><h4>Yaklaşan doğum ve kuruya çıkarma</h4>{sat}</div>"
    # sayı kutuları
    dogt = [d_ for d_ in x["Doğum Tarihi"].map(tarih_oku) if d_]
    bu_ay = sum(1 for d_ in dogt if (d_.year, d_.month) == (b.year, b.month))
    G, M, A, R = ortak.GREEN, ortak.GREEN_MID, ortak.GOLD, ortak.RED
    kutu = [(k["toplam"], "Toplam sürü", G), (k["inek"], "İnek", G), (k["duve"], "Düve", A), (k["buzagi"], "Buzağı", M),
            (k["sagmal"], "Sağmal", M), (k["kuru"], "Kuruda", A), (k["gebe"], "Gebe inek", A), (bu_ay, "Bu ay doğan buzağı", G),
            (f"{fmt(k['gunluk_sut'], 0)} lt" if k["gunluk_sut"] else "–", "Günlük süt (7 gün ort.)", M), (k["boga"] + k["besi"], "Boğa ve besi", ortak.BLUE)]
    h += "<div class='kutular'>" + "".join(f"<div class='kutu' style='border-top-color:{c}'><div class='kutu-d' style='color:{c}'>{v}</div><div class='kutu-e'>{e}</div></div>" for v, e, c in kutu) + "</div>"
    # grafikler
    renk = {"İnek": G, "Düve": A, "Buzağı": M, "Boğa": R, "Dana / Tosun (besi)": ortak.BLUE}
    say = [(sn, int((x["Sınıf"] == sn).sum())) for sn in renk]
    say = [q for q in say if q[1]]
    h += "<div class='grafikler'><div class='gr'><h4>Sürü dağılımı</h4>" + _halka([(n, renk[s_]) for s_, n in say], str(len(x)), "hayvan")
    h += "".join(f"<div class='gr-s'><i style='background:{renk[s_]}'></i>{s_}<span>{n} adet</span><b>%{fmt(100 * n / len(x), 0)}</b></div>" for s_, n in say) + "</div>"
    yil = [d_ for d_ in dogt if d_.year == b.year]
    h += f"<div class='gr'><h4>Doğan buzağı — {b.year}</h4>"
    if yil:
        ay_say = {m: sum(1 for d_ in yil if d_.month == m) for m in range(1, b.month + 1)}
        enb = max(ay_say.values())
        h += (f"<div class='buyuk'>{len(yil)}<span>{b.year} yılında doğan, sürüde</span></div><div class='cubuklar'>" + "".join(
            f"<div><b>{n or ''}</b><i style='height:{max(3, 96 * n / enb):.0f}px'></i><span>{AY_KISA[m - 1]}</span></div>" for m, n in ay_say.items()) + "</div>")
    else:
        h += "<div class='ipucu'>Bu yıl doğum tarihi girilmiş buzağı yok.</div>"
    h += "</div><div class='gr'><h4>Gebelik durumu</h4>"
    if k["inek"]:
        oran = round(k["gebe_orani"] or 0)
        h += _halka([(oran, A), (100 - oran, "#E4E8E2")], f"%{oran}", "gebe inek")
        if k["tohum_gebelik"] is not None:
            h += f"<div class='orta'><span class='hap'>Gebelik başına {fmt(k['tohum_gebelik'], 1)} tohumlama</span></div>"
        h += f"<div class='orta ipucu'>{k['inek']} inekten {k['gebe']} tanesi gebe</div>"
    else:
        h += "<div class='ipucu'>Sürüde inek yok.</div>"
    di, er = int((x["Cinsiyet"] == "Dişi").sum()), int((x["Cinsiyet"] == "Erkek").sum())
    if di + er:
        h += (f"<div class='de'><div><b style='color:{G}'>Dişi {di} (%{fmt(100 * di / (di + er), 0)})</b><b style='color:#8A6A1F'>Erkek {er} (%{fmt(100 * er / (di + er), 0)})</b></div>"
              f"<p><i style='width:{100 * di / (di + er):.1f}%;background:{G}'></i><i style='width:{100 * er / (di + er):.1f}%;background:{A}'></i></p></div>")
    return h + "</div></div>"


def _ilerleme(yuzde: float, renk: str) -> str:
    yuzde = max(0.0, min(100.0, yuzde))
    return (f"<div style='background:#e8ece6;border-radius:99px;height:8px;margin:6px 0 2px'>"
            f"<div style='width:{yuzde:.0f}%;background:{renk};height:8px;border-radius:99px'></div></div>")


def _dogum_yavru(V: dict) -> None:
    """Gebeler (doğuma kalan süre), yavrular (yaş) ve düveler için özet kartlar."""
    t, b, ay = V["t"], V["b"], V["ay"]
    x = t[t["Durum"] == "Sürüde"]
    gun = logic.ayar_al(ay, "gebelik_gun")
    yas_ay = logic.ayar_al(ay, "duve_uyari_yas_ay")
    sk = logic.ayar_al(ay, "sutten_kesim_gun")
    g = x[x["Üreme"].isin(["Gebe", "Gebe (kuruda)", "Tohumlandı"]) & x["Beklenen Doğum"].notna()].copy()
    g["_kalan"] = g["Beklenen Doğum"].map(lambda d: (d - b).days)
    g = g.sort_values("_kalan")
    bz = x[x["Sınıf"] == "Buzağı"].copy()
    bz["_gun"] = bz["Doğum Tarihi"].map(lambda d: logic.yas_gun(d, b))
    dv = logic.genc_disiler(t, V["h"], V["o"], ay, b)
    yakin = int((g["_kalan"] <= 30).sum()) if len(g) else 0
    kpi_satiri([("Gebe / tohumlu", len(g), f"{yakin} tanesi 30 gün içinde doğuracak"),
                ("Buzağı", len(bz), f"{int((bz['_gun'] >= sk).sum())} tanesi sütten kesim yaşında" if len(bz) else ""),
                (f"{yas_ay} ayını dolduran dişi", sum(1 for x_ in dv["_dolum"] if x_ <= b), "tohumlama yapılabilir"),
                ("En yakın doğum", f"{int(g['_kalan'].iloc[0])} gün" if len(g) else "–", ortak_ad(g.iloc[0]) if len(g) else "")])
    st.markdown("#### Doğuma kalan süre")
    if g.empty:
        st.caption("Gebe veya tohumlanmış hayvan yok.")
    for _, r in g.iterrows():
        kalan = r["_kalan"]
        gecen = gun - kalan
        renk = ortak.RED if kalan <= 3 else ortak.AMBER if kalan <= 14 else ortak.GREEN_MID
        durum = "gebelik doğrulanmadı" if r["Üreme"] == "Tohumlandı" else ("kuruda" if r["Üreme"] == "Gebe (kuruda)" else "gebe")
        kt = r["Kuruya Çıkış"]
        kuruya = (f" · kuruya {tr_tarih(kt)} ({(kt - b).days} gün)" if isinstance(kt, date) and (kt - b).days >= 0 and r["Üreme"] != "Gebe (kuruda)" else "")
        ana = f"{kalan} gün kaldı" if kalan >= 0 else f"{-kalan} gün geçti"
        st.markdown(f"<div class='uyari' style='border-color:{renk}'><b>{ortak_ad(r)}</b> <span class='ipucu'>({r['Küpe No']})</span>"
                    f"<span style='float:right;font-weight:700;color:{renk}'>{ana}</span><br>"
                    f"<span class='ipucu'>Doğum {tr_tarih(r['Beklenen Doğum'])} · {durum} · {max(0, gecen)}. gün{kuruya}</span>"
                    f"{_ilerleme(gecen * 100 / gun, renk)}</div>", unsafe_allow_html=True)
    st.markdown("#### Yavrular (buzağılar)")
    if bz.empty:
        st.caption("Sürüde buzağı yok.")
    else:
        bz = bz.sort_values("_gun", ascending=False)
        for _, r in bz.iterrows():
            gn = r["_gun"]
            kesim = "sütten kesim yaşı geldi" if gn is not None and gn >= sk else (f"sütten kesime {sk - gn} gün" if gn is not None else "")
            cins = (r["Cinsiyet"] or "").strip()
            st.markdown(f"<div class='uyari yesil'><b>{ortak_ad(r)}</b> <span class='ipucu'>({r['Küpe No']})</span>"
                        f"<span style='float:right;font-weight:700'>{r['Yaş'] or '–'}</span><br>"
                        f"<span class='ipucu'>{cins} · {kesim}</span></div>", unsafe_allow_html=True)
    st.markdown("#### Dişi gençler: tohumlama yaşı")
    if dv.empty:
        st.caption("Tohumlanmamış dişi buzağı / düve yok.")
    else:
        for _, r in dv.iterrows():
            kalan = (r["_dolum"] - b).days
            renk = ortak.AMBER if kalan <= 0 else ortak.GREEN_MID
            ana = f"{yas_ay} ayını doldurdu, tohumlama yapılabilir" if kalan <= 0 else f"{yas_ay} ayını {tr_tarih(r['_dolum'])} günü doldurur ({kalan} gün sonra)"
            st.markdown(f"<div class='uyari' style='border-color:{renk}'><b>{ortak_ad(r)}</b> <span class='ipucu'>({r['Küpe No']})</span>"
                        f"<span style='float:right;font-weight:700;color:{renk}'>{r['Yaş'] or '–'}</span><br>"
                        f"<span class='ipucu'>{ana}</span>{_ilerleme((b - r['_dt']).days * 100 / (r['_dolum'] - r['_dt']).days, renk)}</div>", unsafe_allow_html=True)


def _karne_goster(metin: str, baslik: str) -> None:
    """Boğa yazısının karnesi panelde varsa açılır kutuda gösterir."""
    k = boga.bul(metin)
    if not k:
        return
    with st.expander(f"{baslik}: {k['ad']}"):
        st.markdown(f"**{k['tip']}**  \n{k['ulke']}  \n<span class='ipucu'>{k['kimlik']}</span>  \n<span class='ipucu'>{k['pedigri']}</span>",
                    unsafe_allow_html=True)
        st.markdown("<div class='ozellik'>" + "".join(f"<div><span>{a}</span><b>{v}</b><i>{n}</i></div>" for a, v, n in k["ozet"]) + "</div>", unsafe_allow_html=True)
        st.markdown("**Güçlü yanları**\n" + "\n".join(f"- {x}" for x in k["guclu"]))
        st.markdown("**Dikkat**\n" + "\n".join(f"- {x}" for x in k["dikkat"]))
        st.caption(f"Kaynak: {k['kaynak']}. Genetik tahmindir, garanti değildir.")


def _olay_ozet(r) -> str:
    """Bir olayın açıklaması; anlamı türe göre değişen alanlar burada adıyla yazılır."""
    tur, det, x, y = r["Tür"], r["Detay"].strip(), str(r["Değer"]).strip(), str(r["Değer2"]).strip()
    if tur == "Tohumlama":
        p = [f"Boğa: {det}" if det else "Boğa yazılmamış"]
    elif tur in ("Tedavi", "Aşı", "Parazit"):
        p = [det, f"süt çekme {x} gün" if x not in ("", "0") else "", f"et çekme {y} gün" if y not in ("", "0") else ""]
    elif tur == "Tartım":
        p = [f"{x} kg" if x else "", det]
    else:
        p = [det, x, y]
    return " · ".join(q for q in p + [r["Not"].strip()] if q)


def _gecmis_html(ev: pd.DataFrame) -> str:
    renk = {"Tohumlama": "sari", "Gebelik Kontrolü": "yesil", "Doğum": "yesil", "Tedavi": "kirmizi", "Düşük": "kirmizi", "Aşı": "mavi", "Parazit": "mavi"}
    return "<div class='gecmis'>" + "".join(
        f"<div class='olay {renk.get(r['Tür'], 'gri')}'><div class='tarih'>{tr_tarih(r['Tarih'])}</div>"
        f"<div><b>{html.escape(OLAY_ETIKET.get(r['Tür'], r['Tür']))}</b><div class='ipucu'>{html.escape(_olay_ozet(r))}</div></div></div>"
        for _, r in ev.iterrows()) + "</div>"


def ortak_ad(r) -> str:
    return str(r["Ad"] or r["Sırt No"] or r["Küpe No"])


def _suru_durumu(V: dict) -> None:
    t, b, ay = V["t"], V["b"], V["ay"]
    x = t[t["Durum"] == "Sürüde"]
    ilk = logic.ayar_al(ay, "ilk_tohumlama_gun")
    kat = {"Buzağı": 0, "Düve (boş)": 0, "Taze (doğumdan <30 gün)": 0, "Bekleme (30 gün–ilk tohumlama)": 0,
           "Tohumlanmaya hazır": 0, "Tohumlanmış": 0, "Gebe": 0, "Kuruda": 0, "Boğa": 0, "Besi": 0}
    for _, r in x.iterrows():
        sn = r["Sınıf"]
        if sn == "Buzağı":
            kat["Buzağı"] += 1
        elif sn == "Boğa":
            kat["Boğa"] += 1
        elif sn == "Dana / Tosun (besi)":
            kat["Besi"] += 1
        else:
            u = r["Üreme"]
            if u in ("Kuruda", "Gebe (kuruda)"):
                kat["Kuruda"] += 1
            elif u == "Gebe":
                kat["Gebe"] += 1
            elif u == "Tohumlandı":
                kat["Tohumlanmış"] += 1
            elif sn == "Düve":
                kat["Düve (boş)"] += 1
            else:
                dim = r["DIM"]
                if dim is None or dim != dim or dim >= ilk:
                    kat["Tohumlanmaya hazır"] += 1
                elif dim < 30:
                    kat["Taze (doğumdan <30 gün)"] += 1
                else:
                    kat["Bekleme (30 gün–ilk tohumlama)"] += 1
    kat = {a: v for a, v in kat.items() if v}
    if kat:
        f = go.Figure(go.Pie(labels=list(kat), values=list(kat.values()), hole=0.55, textinfo="value", sort=False))
        f.update_layout(title="Sürü dağılımı", height=330, margin=dict(l=10, r=10, t=40, b=10), paper_bgcolor="rgba(0,0,0,0)",
                        legend=dict(orientation="h", y=-0.1))
        st.plotly_chart(f, use_container_width=True, config={"displayModeBar": False})
    g = x[x["Üreme"].isin(["Gebe", "Gebe (kuruda)"]) & x["Beklenen Doğum"].notna()]
    if len(g):
        gun = ay_gun = logic.ayar_al(ay, "gebelik_gun")
        aylar = {}
        for _, r in g.iterrows():
            kalan = (r["Beklenen Doğum"] - b).days
            gebe_ay = min(9, max(1, int((gun - kalan) // 30.4) + 1))
            aylar[gebe_ay] = aylar.get(gebe_ay, 0) + 1
        xs = list(range(1, 10))
        f = go.Figure(go.Bar(x=[f"{i}. ay" for i in xs], y=[aylar.get(i, 0) for i in xs], marker_color=ortak.GREEN_MID))
        f.update_layout(title="Gebelerin gebelik ayına göre dağılımı", height=260, margin=dict(l=10, r=10, t=40, b=10), paper_bgcolor="rgba(0,0,0,0)")
        st.plotly_chart(f, use_container_width=True, config={"displayModeBar": False})
    k = logic.gostergeler(t, V["o"], V["h"], V["s"], b)
    hazir = kat.get("Tohumlanmaya hazır", 0)
    kpi_satiri([("Doğum aralığı", f"{fmt(k['dogum_araligi'], 0)} gün", ""),
                ("Gebelik başına tohumlama", fmt(k["tohum_gebelik"], 1), ""),
                ("Açık gün", fmt(k["acik_gun"], 0), "doğum → gebelik"),
                ("Tohumlanmaya hazır", hazir, "inek / düve")])


def _ajanda(V: dict) -> None:
    t, b, ay = V["t"], V["b"], V["ay"]
    x = t[(t["Durum"] == "Sürüde") & t["Sınıf"].isin(["İnek", "Düve"])]
    kont = logic.ayar_al(ay, "gebelik_kontrol_gun")
    sat = []
    for _, r in logic.genc_disiler(t, V["h"], V["o"], ay, b).iterrows():
        sat.append((r["_dolum"], f"{logic.ayar_al(ay, 'duve_uyari_yas_ay')} ayını dolduruyor, tohumlama yapılabilir", (r["Sırt No"] + " " + r["Ad"]).strip() or r["Küpe No"]))
    for _, r in x.iterrows():
        ad = ((r["Sırt No"] + " " + r["Ad"]).strip() or r["Küpe No"])
        if r["Üreme"] == "Tohumlandı" and r["Son Tohumlama"] is not None and not pd.isna(r["Son Tohumlama"]):
            sat.append((r["Son Tohumlama"] + timedelta(days=int(kont)), "Gebelik kontrolü", ad))
        if r["Üreme"] in ("Gebe", "Tohumlandı") and r["Beklenen Doğum"] is not None and not pd.isna(r["Beklenen Doğum"]):
            if r["Üreme"] == "Gebe":
                sat.append((r["Beklenen Doğum"], "Doğum", ad))
        if r["Üreme"] in ("Gebe", "Tohumlandı") and r["Kuruya Çıkış"] is not None and not pd.isna(r["Kuruya Çıkış"]):
            sat.append((r["Kuruya Çıkış"], "Kuruya çıkarma" + (" (gebelik doğrulanmadı)" if r["Üreme"] == "Tohumlandı" else ""), ad))
        if r["Üreme"] == "Gebe (kuruda)" and r["Beklenen Doğum"] is not None and not pd.isna(r["Beklenen Doğum"]):
            sat.append((r["Beklenen Doğum"], "Doğum", ad))
    bit = b + timedelta(days=30)
    sat = sorted([s_ for s_ in sat if b <= s_[0] <= bit])
    if not sat:
        st.caption("Önümüzdeki 30 günde planlı iş yok.")
        return
    df = pd.DataFrame([{"Tarih": tr_tarih(a), "Kalan gün": (a - b).days, "İş": i, "Hayvan": h} for a, i, h in sat])
    st.dataframe(df, hide_index=True, use_container_width=True)


# =====================================================================  KAYIT GİR
OLAY_ETIKET = {"Tohumlama": "Tohumlama", "Gebelik Kontrolü": "Gebelik kontrolü", "Doğum": "Doğum", "Kızgınlık": "Kızgınlık",
               "Kuruya Çıkarma": "Kuruya çıkarma", "Tedavi": "Tedavi", "Aşı": "Aşı", "Parazit": "Parazit (iç/dış)",
               "Tartım": "Tartım", "Sütten Kesim": "Sütten kesim", "Düşük": "Düşük (atık)", "Not": "Not",
               "Fotoğraf": "Fotoğraf"}
COKLU = {"Aşı", "Parazit", "Sütten Kesim", "Tartım"}
DISI_ISTEYEN = {"Tohumlama", "Gebelik Kontrolü", "Doğum", "Kızgınlık", "Kuruya Çıkarma", "Düşük"}


BOGA_FOTO_EK = "#boga"  # boğa pasaportu fotoğrafı, hayvanın küpe numarasına eklenerek saklanır


def _foto_kucult(ham: bytes) -> bytes:
    """Telefon fotoğrafını Sheets hücrelerine sığacak kadar küçültüp JPEG yapar (dönmüşse düzeltir)."""
    from PIL import Image, ImageOps
    im = ImageOps.exif_transpose(Image.open(io.BytesIO(ham)))
    im = im.convert("RGB")
    sinir = FOTO_SINIR_BYTE
    for kenar, kalite in [(720, 72), (640, 68), (560, 62), (480, 58), (400, 52), (320, 46), (240, 40)]:
        k = im.copy()
        k.thumbnail((kenar, kenar))
        buf = io.BytesIO()
        k.save(buf, "JPEG", quality=kalite, optimize=True)
        if buf.tell() <= sinir:
            return buf.getvalue()
    raise ValueError("Fotoğraf küçültülemedi")


def _foto_yukle(V: dict, akt: pd.DataFrame, etik: dict) -> None:
    d = V["d"]
    st.caption("Telefonda **Dosya seç** deyince kamera ile çekebilir ya da galeriden seçebilirsiniz. Fotoğraf küçültülür; hayvanın **Hayvan Kartı**nda görünür. Aynı hayvana yeni fotoğraf yüklenirse eskisi değişir.")
    n = st.session_state.get("kg_foto_n", 0)   # başarılı kayıttan sonra formu boşaltmak için anahtar değişir
    with st.form("kg_foto", clear_on_submit=False):
        kupe = st.selectbox("Hayvan", list(akt["Küpe No"]), format_func=lambda k: etik.get(k, k), index=None,
                            placeholder="Sırt no, ad ya da küpe yazın", key=f"kg_foto_h{n}")
        dosya = st.file_uploader("Fotoğraf", type=["jpg", "jpeg", "png", "webp"], key=f"kg_foto_d{n}")
        git = st.form_submit_button("Fotoğrafı kaydet", type="primary", use_container_width=True)
    if not git:
        return
    if not kupe:
        st.error("Hayvan seçmediniz.")
        return
    if dosya is None:
        st.error("Fotoğraf seçmediniz.")
        return
    try:
        kucuk = _foto_kucult(dosya.getvalue())
    except Exception:  # noqa: BLE001
        st.error("Bu dosya fotoğraf olarak açılamadı. JPG veya PNG deneyin.")
        return
    d.foto_yaz(kupe, kucuk)
    st.session_state["kg_foto_n"] = n + 1
    _bildir_yenile(f"{etik.get(kupe, kupe)} için fotoğraf kaydedildi. Hayvan Kartı'nda görünür.")


def kayit_gir(V: dict) -> None:
    d, t, b = V["d"], V["t"], V["b"]
    st.markdown("## Kayıt Gir")
    akt = sirada(V)
    if akt.empty:
        st.info("Önce **Sürü** sayfasından hayvan ekleyin.")
        return
    etik = ortak.hayvan_etiketleri(V["h"])
    tur = st.radio("Ne kaydedeceksiniz?", list(OLAY_ETIKET), format_func=lambda x: OLAY_ETIKET[x], horizontal=True,
                   key="kg_tur")
    if tur == "Fotoğraf":
        _foto_yukle(V, akt, etik)
        return
    if tur in DISI_ISTEYEN:
        uygun = akt[akt["Sınıf"].isin(["İnek", "Düve"])]
        if tur in ("Tohumlama", "Kızgınlık"):  # yaşı gelen dişi buzağılar da seçilebilsin
            gd = logic.genc_disiler(V["t"], V["h"], V["o"], V["ay"], V["b"])
            uygun = akt[akt["Küpe No"].isin(set(uygun["Küpe No"]) | set(gd[gd["_dolum"].map(lambda x: x <= V["b"]).astype(bool)]["Küpe No"]))]
    elif tur == "Sütten Kesim":
        uygun = akt[akt["Sınıf"] == "Buzağı"]
    elif tur == "Tartım":
        uygun = akt
    else:
        uygun = akt
    if uygun.empty:
        st.warning("Bu işlem için uygun hayvan yok.")
        return
    secenekler = list(uygun["Küpe No"])
    n_ = st.session_state.get("kg_n", 0)  # başarılı kayıttan sonra form boşalsın diye anahtar değişir
    with st.form(f"kg_{tur}_{n_}", clear_on_submit=False):
        if tur in COKLU:
            secili = st.multiselect("Hayvan(lar)", secenekler, format_func=lambda k: etik.get(k, k), key=f"kg_h_{tur}_{n_}", placeholder="Sırt no, ad ya da küpe yazın")
        else:
            tek = st.selectbox("Hayvan", secenekler, format_func=lambda k: etik.get(k, k), index=None,
                               placeholder="Sırt no, ad ya da küpe yazın", key=f"kg_h_{tur}_{n_}")
            secili = [tek] if tek else []
        tarih = _tarih_girdi("Tarih", f"kg_t_{tur}_{n_}")
        detay = deger = deger2 = notu = ""
        buzagilar: list[dict] = []
        ilac_ad = ""
        if tur == "Tohumlama":
            detay = st.text_input("Boğa / sperma (kod veya ad)")
        elif tur == "Gebelik Kontrolü":
            detay = st.radio("Sonuç", ["Gebe", "Boş"], horizontal=True)
            deger = st.selectbox("Yöntem", ["Ultrason", "Palpasyon", "Kan / süt testi", "Diğer"])
        elif tur == "Kızgınlık":
            detay = st.text_input("Belirti / not (isteğe bağlı)")
        elif tur == "Doğum":
            detay = st.radio("Doğum tipi", ["Tek", "İkiz", "Üçüz"], horizontal=True)
            deger2 = st.selectbox("Doğum şekli", ["Normal", "Zor doğum (yardım)", "Sezaryen"])
            n = {"Tek": 1, "İkiz": 2, "Üçüz": 3}[detay]
            st.markdown("**Buzağı bilgisi**")
            for i in range(n):
                c = st.columns([1.2, 1, 1, 1, 1])
                buzagilar.append({"kupe": c[0].text_input(f"Küpe No {i + 1}", key=f"bz_k{i}_{n_}"),
                                  "sirt": c[1].text_input("Sırt no", key=f"bz_s{i}_{n_}"),
                                  "cins": c[2].selectbox("Cinsiyet", ["Dişi", "Erkek"], key=f"bz_c{i}_{n_}"),
                                  "kg": c[3].text_input("Doğum kg", key=f"bz_g{i}_{n_}"),
                                  "olu": c[4].checkbox("Ölü doğdu", key=f"bz_o{i}_{n_}")})
        elif tur in ("Tedavi", "Aşı", "Parazit"):
            ilaclar = d.oku("İlaçlar")
            adlar = [""] + list(ilaclar["Ad"])
            ilac_ad = st.selectbox("İlaç / aşı (listeden)", adlar, help="Listede yoksa aşağıya elle yazın; Sağlık sayfasından listeye eklenir.")
            detay = st.text_input("Adı / hastalık / açıklama", placeholder="Listeden seçtiyseniz boş bırakabilirsiniz")
            c1, c2 = st.columns(2)
            sc = c1.text_input("Süt çekme (gün)", help="Bu süre boyunca süt tanka verilmez. Boş = yok. " + SUT_ILAC_NOTU)
            ec = c2.text_input("Et çekme (gün)", help="Bu süre boyunca kesim/satış yapılmaz. Boş = yok.")
            deger, deger2 = sc, ec
        elif tur == "Tartım":
            deger = st.text_input("Ağırlık (kg) — seçilen hayvanların hepsine aynı değer yazılır")
        notu = st.text_input("Not (isteğe bağlı)")
        kaydet = st.form_submit_button("Kaydet", type="primary", use_container_width=True)
    bek = st.session_state.get("kg_bek")
    if kaydet:
        st.session_state.pop("kg_bek", None)
        p = {"tur": tur, "secili": secili, "tarih": tarih, "detay": detay, "deger": deger, "deger2": deger2, "notu": notu,
             "buzagilar": buzagilar, "ilac_ad": ilac_ad}
        hata, uyari = _kg_dogrula(V, p, etik)
        for u in hata:
            st.error(u)
        if hata:
            return
        if uyari:
            st.session_state["kg_bek"] = (p, uyari)
            bek = st.session_state["kg_bek"]
        else:
            _kg_kaydet(V, p, etik)
            return
    if bek:
        p, uyari = bek
        if p["tur"] == tur:
            for u in uyari:
                st.warning(u)
            if st.button("Uyarılara rağmen kaydet", type="primary", key="kg_yine"):
                st.session_state.pop("kg_bek", None)
                _kg_kaydet(V, p, etik)


def _kg_dogrula(V: dict, p: dict, etik: dict):
    t, b = V["t"], V["b"]
    tur, secili, tarih, deger, detay, ilac_ad, buzagilar = p["tur"], p["secili"], p["tarih"], p["deger"], p["detay"], p["ilac_ad"], p["buzagilar"]
    hata, uyari = [], []
    if not secili:
        hata.append("Hayvan seçmediniz.")
    if tarih > b:
        hata.append("Tarih ileri bir gün olamaz.")
    for k in secili:
        r = t[t["Küpe No"] == k].iloc[0]
        tekrar_detay = (detay.strip() or ilac_ad) if tur in ("Tedavi", "Aşı", "Parazit") else (detay.strip() or p.get("notu", ""))
        if tur == "Not":
            tekrar = not V["o"][(V["o"]["Küpe No"] == k) & (V["o"]["Tür"] == "Not") & (V["o"]["Tarih"] == tarih.isoformat())
                               & (V["o"]["Not"].str.strip() == p.get("notu", "").strip())].empty
        else:
            tekrar = _olay_var(V["o"], k, tur, tarih, tekrar_detay)
        if tekrar:
            hata.append(f"{etik[k]} için {tr_tarih(tarih)} tarihli {OLAY_ETIKET[tur].lower()} zaten kayıtlı. Yanlışsa Hayvan Kartı'ndan düzeltin.")
            continue
        son_t = r["Son Tohumlama"] if r["Son Tohumlama"] is not None and not pd.isna(r["Son Tohumlama"]) else None
        if tur == "Gebelik Kontrolü" and detay == "Gebe" and son_t and 0 <= (tarih - son_t).days < 25:
            uyari.append(f"{etik[k]} son tohumlaması {tr_tarih(son_t)}, sadece {(tarih - son_t).days} gün önce. Bu kadar erken gebelik görülmez; "
                         "tohumlama tarihi yanlış olabilir. Yanlışsa önce Hayvan Kartı'ndan düzeltin.")
        if tur == "Tohumlama":
            if not detay.strip():
                uyari.append(f"Boğa / sperma yazılmadı. {tr_tarih(tarih)} tarihli tohumlama boğasız kaydedilecek.")
            if son_t and tarih < son_t:
                uyari.append(f"{etik[k]} için daha yeni bir tohumlama var ({tr_tarih(son_t)}). Beklenen doğum yeni olana göre hesaplanır.")
            if r["Üreme"] in ("Gebe", "Gebe (kuruda)"):
                uyari.append(f"{etik[k]} gebe görünüyor.")
            if r["Son Doğum"] is not None and not pd.isna(r["Son Doğum"]) and (tarih - r["Son Doğum"]).days < 30:
                uyari.append(f"{etik[k]} doğumdan 30 günden az süre geçmiş.")
            if r["Son Tohumlama"] is not None and not pd.isna(r["Son Tohumlama"]) and 0 <= (tarih - r["Son Tohumlama"]).days < 10 and r["Üreme"] != "Boş":
                uyari.append(f"{etik[k]} {(tarih - r['Son Tohumlama']).days} gün önce tohumlanmış.")
        if tur == "Gebelik Kontrolü" and r["Üreme"] not in ("Tohumlandı", "Gebe", "Gebe (kuruda)"):
            hata.append(f"{etik[k]} için son doğumdan sonra tohumlama kaydı yok; önce tohumlamayı girin.")
        if tur == "Kuruya Çıkarma" and r["Sınıf"] != "İnek":
            hata.append(f"{etik[k]} inek değil.")
        if tur == "Kuruya Çıkarma" and r["Üreme"] in ("Kuruda", "Gebe (kuruda)"):
            hata.append(f"{etik[k]} zaten kuruda.")
        if tur == "Doğum" and r["Son Doğum"] is not None and not pd.isna(r["Son Doğum"]) and (tarih - r["Son Doğum"]).days < 250:
            uyari.append(f"{etik[k]} son doğumdan sadece {(tarih - r['Son Doğum']).days} gün sonra doğuruyor; tarihleri kontrol edin.")
        if tur == "Doğum" and r["Üreme"] == "Boş":
            uyari.append(f"{etik[k]} için gebelik/tohumlama kaydı yok.")
    if tur == "Tartım" and not (0 < sayi(deger, -1) < 1500):
        hata.append("Ağırlığı kg olarak yazın (ör. 412,5).")
    if tur in ("Tedavi", "Aşı", "Parazit") and not (detay.strip() or ilac_ad):
        hata.append("İlaç/aşı seçin ya da adını yazın.")
    if tur == "Doğum":
        mevcut = set(V["h"]["Küpe No"])
        girilen = [z["kupe"].strip() for z in buzagilar if not z["olu"]]
        if any(not z["olu"] and not z["kupe"].strip() for z in buzagilar):
            hata.append("Canlı doğan her buzağı için küpe no yazın (ölü doğduysa işaretleyin).")
        if len(set(girilen)) != len(girilen):
            hata.append("Aynı küpe numarası iki kez yazılmış.")
        for g in girilen:
            if g in mevcut:
                hata.append(f"{g} küpe numarası zaten kayıtlı.")
    return hata, uyari


def _kg_kaydet(V: dict, p: dict, etik: dict) -> None:
    d, t = V["d"], V["t"]
    tur, secili, tarih, detay, deger, deger2, notu = p["tur"], p["secili"], p["tarih"], p["detay"], p["deger"], p["deger2"], p["notu"]
    if tur in ("Tedavi", "Aşı", "Parazit"):
        ad = detay.strip() or p["ilac_ad"]
        if p["ilac_ad"] and not str(deger).strip() and not str(deger2).strip():
            satir = d.oku("İlaçlar")
            satir = satir[satir["Ad"] == p["ilac_ad"]]
            if len(satir):
                deger, deger2 = satir.iloc[0]["Süt Çekme (gün)"], satir.iloc[0]["Et Çekme (gün)"]
        detay = ad
    if tur == "Doğum":
        k = secili[0]
        r = t[t["Küpe No"] == k].iloc[0]
        olay_ekle(d, tarih, [k], "Doğum", detay, "", deger2, notu)
        if r["Sınıf"] == "Düve":
            d.guncelle("Hayvanlar", "Küpe No", k, {"Sınıf": "İnek"})
        yeniler = []
        for z in p["buzagilar"]:
            if z["olu"]:
                olay_ekle(d, tarih, [k], "Not", "Ölü doğum", "", "", "Buzağı ölü doğdu")
                continue
            yeniler.append({"Küpe No": z["kupe"].strip(), "Sırt No": z["sirt"].strip(), "Ad": "", "Sınıf": "Buzağı",
                            "Amaç": "Süt", "Irk": "", "Cinsiyet": z["cins"], "Doğum Tarihi": tarih.isoformat(),
                            "Doğum Ağırlığı": z["kg"].strip(), "Anne Küpe": k,
                            "Baba / Sperma": str(r["Boğa/Sperma"] or ""), "Grup": "Buzağı", "Giriş Tarihi": tarih.isoformat(),
                            "Giriş Şekli": "Doğum", "Durum": "Sürüde", "Çıkış Tarihi": "", "Çıkış Nedeni": "",
                            "Çıkış Notu": "", "Not": ""})
        if yeniler:
            d.ekle("Hayvanlar", yeniler)
        mesaj = f"Doğum kaydedildi, {len(yeniler)} buzağı sürüye eklendi."
    else:
        olay_ekle(d, tarih, secili, tur, detay, deger, deger2, notu)
        if tur == "Tohumlama":  # tohumlanan dişi buzağı artık düvedir; gebelik takibi böyle başlar
            for k in secili:
                if t[t["Küpe No"] == k].iloc[0]["Sınıf"] not in ("İnek", "Düve"):
                    d.guncelle("Hayvanlar", "Küpe No", k, {"Sınıf": "Düve"})
        mesaj = f"{OLAY_ETIKET[tur]} kaydedildi: " + (etik.get(secili[0], secili[0]) if len(secili) == 1 else f"{len(secili)} hayvan") + f", {tr_tarih(tarih)}."
    st.session_state["kg_n"] = st.session_state.get("kg_n", 0) + 1
    _bildir_yenile(mesaj)


# =====================================================================  HAYVAN KARTI
def hayvan_karti(V: dict) -> None:
    d, t, b = V["d"], V["t"], V["b"]
    st.markdown("## Hayvan Kartı")
    if t.empty:
        st.info("Henüz hayvan yok.")
        return
    etik = ortak.hayvan_etiketleri(V["h"])
    liste = list(t["Küpe No"])
    on = st.session_state.pop("kart_git", None)
    if on in liste:
        st.session_state["kart_sec"] = on
    elif st.session_state.get("kart_sec") not in liste:
        st.session_state.pop("kart_sec", None)
    kupe = st.selectbox("Hayvan seç", liste, format_func=lambda k: etik.get(k, k), index=None,
                        placeholder="Sırt no, ad ya da küpe yazın", key="kart_sec")
    if not kupe:
        return
    r = t[t["Küpe No"] == kupe].iloc[0]
    h = V["h"][V["h"]["Küpe No"] == kupe].iloc[0]
    ev = V["o"][V["o"]["Küpe No"] == kupe].copy()
    ev["_t"] = ev["Tarih"].map(tarih_oku)
    ev = ev.sort_values("_t", ascending=False)
    ad = h["Ad"] or h["Sırt No"] or kupe
    roz = rozet(h["Sınıf"], "mavi") + " " + rozet(h["Durum"], "yesil" if h["Durum"] == "Sürüde" else "gri")
    if h["Sınıf"] in ("İnek", "Düve") and h["Durum"] == "Sürüde":
        roz += " " + rozet(str(r["Üreme"]), {"Gebe": "yesil", "Gebe (kuruda)": "yesil", "Tohumlandı": "sari", "Kuruda": "mavi"}.get(r["Üreme"], "gri"))
    foto = d.foto_oku(kupe)
    resim = (f"<details class='hk-vesika'><summary><img src='data:image/jpeg;base64,{base64.b64encode(foto).decode()}' alt='Hayvanın fotoğrafı'><i>Kapatmak için dokunun</i></summary></details>"
             if foto else "<div class='hk-yok'><span>🐄</span>Fotoğrafı yok</div>")
    gebe = str(r["Üreme"]).startswith("Gebe")
    dolu = lambda v: v is not None and not pd.isna(v)  # noqa: E731
    alt = " · ".join(x for x in (r["Yaş"], h["Irk"], h["Cinsiyet"]) if x)
    gebelik = ""
    if gebe and dolu(r["Beklenen Doğum"]):
        gun, kalan = (b - r["Son Tohumlama"]).days, (r["Beklenen Doğum"] - b).days
        yuzde = max(2, min(100, round(100 * gun / max(1, gun + kalan))))
        gebelik = (f"<div class='hk-gebe'><div><span>Gebeliğin</span><b>{gun}. günü</b></div><div><span>Doğuma</span><b>{f'{kalan} gün' if kalan >= 0 else f'{-kalan} gün geçti'}</b></div>"
                   f"<div class='hk-cubuk'><i style='width:{yuzde}%'></i></div></div>")
    st.markdown(f"<div class='hk-ust'><div class='hk-bas'><div><b class='hk-ad{'' if str(ad).isalpha() else ' no'}'>{html.escape(str(ad))}</b>" + (f"<span class='hk-kupe'>{html.escape(kupe)}</span>" if ad != kupe else "") +
                f"<span class='hk-alt'>{html.escape(alt)}</span><div class='hk-roz'>{roz}</div></div>{resim}</div>{gebelik}</div>", unsafe_allow_html=True)
    _kart_foto(d, kupe, etik.get(kupe, kupe), bool(foto))
    boga_foto = d.foto_oku(kupe + BOGA_FOTO_EK)
    sc, ec = r["Süt Çekme Bitiş"], r["Et Çekme Bitiş"]
    if sc is not None and not pd.isna(sc) and sc >= b:
        st.error(f"SÜT ÇEKME SÜRESİNDE: {tr_tarih(sc)} tarihine kadar sütü tanka vermeyin.")
    if ec is not None and not pd.isna(ec) and ec >= b:
        st.warning(f"ET ÇEKME SÜRESİNDE: {tr_tarih(ec)} tarihine kadar kesim/satış yapmayın.")
    ayni = V["h"]["Küpe No"].map(logic.kupe_anahtar)
    anne_a = logic.kupe_anahtar(h["Anne Küpe"])
    anne = V["h"][ayni == anne_a].iloc[0] if anne_a and (ayni == anne_a).any() else None
    disi = h["Sınıf"] in ("İnek", "Düve")
    kar = V["h"][(V["h"]["Anne Küpe"].map(logic.kupe_anahtar) == anne_a) & (ayni != logic.kupe_anahtar(kupe))] if anne_a else V["h"].iloc[0:0]
    eksik = [a for a, v in [("doğum tarihi", h["Doğum Tarihi"]), ("ırk", h["Irk"]), ("anne", h["Anne Küpe"]), ("baba", h["Baba / Sperma"])] if not str(v).strip()]
    with st.container(key="hkb_kimlik"):
        _bolum("Kimlik ve soy")
        _bilgi_kutu([("Doğum tarihi", tr_tarih(h["Doğum Tarihi"])), ("Amaç", h["Amaç"]), ("Grup / padok", h["Grup"]), ("Sırt no", h["Sırt No"]),
                     ("Doğum ağırlığı", (h["Doğum Ağırlığı"] + " kg") if h["Doğum Ağırlığı"] else ""),
                     ("Sürüye giriş", " · ".join(x for x in (tr_tarih(h["Giriş Tarihi"]), h["Giriş Şekli"]) if x)),
                     ("Sürüden çıkış", " · ".join(x for x in (tr_tarih(h["Çıkış Tarihi"]), h["Çıkış Nedeni"], h["Çıkış Notu"]) if x)),
                     ("Anne", h["Anne Küpe"]), ("Baba / sperma", h["Baba / Sperma"]), ("Anneanne", anne["Anne Küpe"] if anne is not None else ""),
                     ("Annenin babası", anne["Baba / Sperma"] if anne is not None else ""),
                     ("Aynı anneden kardeş", ", ".join(etik.get(k, k) for k in kar["Küpe No"])), ("Not", h["Not"])])
        if eksik:
            st.markdown(f"<div class='hk-eksik'>Yazılmamış: {', '.join(eksik)}</div>", unsafe_allow_html=True)
        if anne is not None:
            st.button("Annenin kartını aç  →", on_click=_kart_ac, args=(anne["Küpe No"],), key="hk_anne", use_container_width=True)
        _karne_goster(h["Baba / Sperma"], "Babanın karnesi")
    yavru = V["h"][V["h"]["Anne Küpe"].map(logic.kupe_anahtar) == logic.kupe_anahtar(kupe)]
    if disi:
        evs = logic._olaylar_hazirla(V["o"][V["o"]["Küpe No"] == kupe])
        toh = logic.tohumlama_sonuclari(evs)
        dog = sorted(set(evs[evs["Tür"] == "Doğum"]["_t"]) | {x for x in yavru["Doğum Tarihi"].map(tarih_oku) if x})
        dog = [x for i, x in enumerate(dog) if i == 0 or (x - dog[i - 1]).days > 200]  # aynı doğumun olayı ve yavrusu bir sayılır
        ara = [(y_ - x_).days for x_, y_ in zip(dog, dog[1:])]
        dt_ = tarih_oku(h["Doğum Tarihi"])
        kuru_t = evs[evs["Tür"] == "Kuruya Çıkarma"]["_t"].max() if "kuru" in str(r["Üreme"]).lower() else None
        ozet = [("Son doğum", tr_tarih(r["Son Doğum"]) or (tr_tarih(dog[-1]) if dog else "–"), f"{fmt(r['DIM'], 0)} gündür sağılıyor" if dolu(r["DIM"]) else ""),
                    ("Son tohumlama", tr_tarih(r["Son Tohumlama"]) or "–", str(r["Boğa/Sperma"] or "")),
                    ("Beklenen doğum", tr_tarih(r["Beklenen Doğum"]) or "–", "" if gebe else "tuttuysa"),
                    ("Kuruya çıktı", tr_tarih(kuru_t), "") if kuru_t else ("Kuruya çıkacak", tr_tarih(r["Kuruya Çıkış"]) or "–", ""),
                    ("Gebelik kontrolü", tr_tarih(r["Kontrol"]) or "–", "gebe" if gebe else "boş"),
                    ("Doğum sayısı", str(len(dog)) if dog else "–", f"ilk doğum yaşı {fmt((dog[0] - dt_).days / 30.4, 0)} ay" if dog and dt_ else ""),
                    ("Doğum aralığı", f"{fmt(sum(ara) / len(ara), 0)} gün" if ara else "–", "ortalama" if ara else ""),
                    ("Açık gün", fmt(r["Açık Gün"], 0), f"bu dönem {int(r['Tohum Sayısı'])} tohumlama" if dolu(r["Tohum Sayısı"]) else "")]
        ozet = [x for x in ozet if x[1] != "–"]
        if ozet:
            with st.container(key="hkb_ureme"):
                _bolum("Üreme ve gebelik")
                _ozet_kutu(ozet)
        if toh or boga_foto:
            with st.container(key="hkb_boga"):
                _bolum("Eşleştiği boğalar", f"{len(toh)} tohumlama" if toh else "")
                st.markdown("".join(
                    f"<div class='hk-satir'><div><b>{html.escape(x['boga'] or 'Boğa yazılmamış')}</b><span>{tr_tarih(x['tarih'])}{' · ' + html.escape(x['not']) if x['not'] else ''}</span></div>"
                    f"{rozet(x['sonuc'], x['renk'])}</div>" for x in reversed(toh)), unsafe_allow_html=True)
                gorulen = set()
                for x in reversed(toh):
                    k_ = boga.bul(x["boga"])
                    if k_ and k_["ad"] not in gorulen:
                        gorulen.add(k_["ad"])
                        _karne_goster(x["boga"], "Boğa karnesi")
                if boga_foto:
                    with st.expander("Boğa pasaportu (son tohumlama)"):
                        st.image(boga_foto, use_container_width=True)
                        _foto_sil(d, kupe + BOGA_FOTO_EK, "Pasaport fotoğrafını sil", "Pasaport fotoğrafı silindi.")
    if not yavru.empty:
        yas_ = dict(zip(t["Küpe No"], t["Yaş"]))
        with st.container(key="hkb_yavru"):
            _bolum("Yavruları", f"{len(yavru)} yavru")
            for _, y in yavru.iterrows():
                ky = y["Küpe No"]
                bilgi_ = " · ".join(x for x in (y["Cinsiyet"], yas_.get(ky, ""), f"doğum {tr_tarih(y['Doğum Tarihi'])}" if y["Doğum Tarihi"] else "",
                                                f"{y['Doğum Ağırlığı']} kg doğdu" if y["Doğum Ağırlığı"] else "", y["Irk"], f"baba {y['Baba / Sperma']}" if y["Baba / Sperma"] else "") if x)
                st.markdown(f"<div class='hk-satir'><div><b>{html.escape(etik.get(ky, ky))}</b><span>{html.escape(bilgi_)}</span></div>"
                            f"{rozet(y['Durum'], 'yesil' if y['Durum'] == 'Sürüde' else 'gri')}</div>", unsafe_allow_html=True)
                st.button("Kartını aç  →", on_click=_kart_ac, args=(ky,), key=f"hk_yavru_{ky}", use_container_width=True)
    # grafikler
    s = V["s"][V["s"]["Küpe No"] == kupe].copy()
    if not s.empty:
        s["_t"] = s["Tarih"].map(tarih_oku)
        s["_v"] = s["Toplam"].map(sayi)
        s = s.sort_values("_t")
        sd = r["Son Doğum"] if disi and dolu(r["Son Doğum"]) else None
        lak = s[s["_t"] >= sd] if sd else s
        sut_k = st.container(key="hkb_sut")
        with sut_k:
            _bolum("Süt")
            _ozet_kutu([("Son ölçüm", f"{fmt(s.iloc[-1]['_v'])} lt", tr_tarih(s.iloc[-1]["_t"])), ("Son 7 kayıt ortalaması", f"{fmt(s.tail(7)['_v'].mean())} lt", ""),
                        ("En yüksek gün", f"{fmt(s['_v'].max())} lt", tr_tarih(s.loc[s["_v"].idxmax(), "_t"])),
                        ("Kayıtlı toplam", f"{fmt(lak['_v'].sum(), 0)} lt", f"son doğumdan beri, {len(lak)} gün" if sd else f"{len(lak)} gün")])
        s = s.tail(90)
        f = go.Figure(go.Scatter(x=[tr_tarih(t) for t in s["_t"]], y=s["_v"], mode="lines+markers", line=dict(color=ortak.GREEN)))
        f.update_layout(title="Günlük süt (lt)", height=240, margin=dict(l=10, r=10, t=40, b=10), paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)")
        f.update_xaxes(type="category", nticks=5)
        sut_k.plotly_chart(f, use_container_width=True, config={"displayModeBar": False})
    tar = ev[ev["Tür"] == "Tartım"].copy()
    if h["Doğum Ağırlığı"] or not tar.empty:
        pts = []
        if h["Doğum Ağırlığı"] and tarih_oku(h["Doğum Tarihi"]):
            pts.append((tarih_oku(h["Doğum Tarihi"]), sayi(h["Doğum Ağırlığı"])))
        pts += [(x["_t"], sayi(x["Değer"])) for _, x in tar.iterrows()]
        pts = sorted(p for p in pts if p[1] > 0)
        if len(pts) >= 2:
            gun = (pts[-1][0] - pts[0][0]).days
            gcaa = (pts[-1][1] - pts[0][1]) / gun * 1000 if gun > 0 else None
            f = go.Figure(go.Scatter(x=[tr_tarih(p[0]) for p in pts], y=[p[1] for p in pts], mode="lines+markers", line=dict(color=ortak.BLUE)))
            f.update_layout(height=210, margin=dict(l=10, r=10, t=10, b=10), paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)")
            f.update_xaxes(type="category", nticks=5)
            with st.container(key="hkb_agirlik"):
                _bolum("Ağırlık", f"günde {fmt(gcaa, 0)} g artış" if gcaa else "")
                st.plotly_chart(f, use_container_width=True, config={"displayModeBar": False})
    sag = ev[ev["Tür"].isin(["Tedavi", "Aşı", "Parazit"])]
    if not sag.empty:
        with st.container(key="hkb_saglik"):
            _bolum("Sağlık, aşı ve ilaç", f"{len(sag)} kayıt")
            st.markdown(_gecmis_html(sag), unsafe_allow_html=True)
    if not ev.empty:
        with st.container(key="hkb_gecmis"):
            _bolum("Geçmiş", f"{len(ev)} kayıt")
            st.markdown(_gecmis_html(ev.head(5)), unsafe_allow_html=True)
            if len(ev) > 5:
                with st.expander(f"Eski kayıtlar ({len(ev) - 5})"):
                    st.markdown(_gecmis_html(ev.iloc[5:]), unsafe_allow_html=True)
    st.markdown("<div class='hk-islem'>İşlemler</div>", unsafe_allow_html=True)
    if not ev.empty:
        _duzelt(d, "Olaylar", ev, [("Tarih", "Tarih", "tarih", None), ("Detay", "Detay (boğa / sonuç / ilaç adı / doğum tipi)", "metin", None),
                                   ("Değer", "Süt çekme (gün) · kg · yöntem", "metin", None), ("Değer2", "Et çekme (gün) · doğum şekli", "metin", None),
                                   ("Not", "Not", "metin", None)], "olay",
                lambda r: f"{tr_tarih(r['Tarih'])} · {r['Tür']} · {r['Detay']}")
    with st.expander("Hayvanın bilgilerini düzelt"):
        with st.form(f"duzenle_{kupe}"):
            c = st.columns(2)
            kupe_y = c[0].text_input("Küpe no", kupe)
            cins_l = ["Dişi", "Erkek"] if h["Cinsiyet"] in ("Dişi", "Erkek") else [h["Cinsiyet"], "Dişi", "Erkek"]
            cins_y = c[1].selectbox("Cinsiyet", cins_l, index=cins_l.index(h["Cinsiyet"]))
            ad_y = c[0].text_input("Ad", h["Ad"])
            sirt_y = c[1].text_input("Sırt no", h["Sırt No"])
            sinif_y = c[0].selectbox("Sınıf", logic.SINIFLAR, index=logic.SINIFLAR.index(h["Sınıf"]) if h["Sınıf"] in logic.SINIFLAR else 0)
            amac_y = c[1].selectbox("Amaç", ["Süt", "Besi"], index=0 if h["Amaç"] != "Besi" else 1)
            irk_y = c[0].selectbox("Irk", IRKLAR, index=IRKLAR.index(h["Irk"]) if h["Irk"] in IRKLAR else 0, placeholder="Seçin")
            grup_y = c[1].text_input("Grup / padok", h["Grup"])
            dt = tarih_oku(h["Doğum Tarihi"])
            dog_y = c[0].date_input("Doğum tarihi", value=dt, format="DD.MM.YYYY")
            dkg_y = c[1].text_input("Doğum ağırlığı (kg)", h["Doğum Ağırlığı"])
            anne_y = c[0].text_input("Anne küpe", h["Anne Küpe"])
            baba_y = c[1].text_input("Baba / sperma", h["Baba / Sperma"])
            not_y = st.text_input("Not", h["Not"])
            if st.form_submit_button("Değişiklikleri kaydet", type="primary", use_container_width=True):
                kupe_y = kupe_y.strip()
                if not kupe_y or len(kupe_y.split()) > 1:
                    st.error("Küpe no boş olamaz ve boşluk içeremez.")
                    return
                if kupe_y != kupe and kupe_y in set(V["h"]["Küpe No"]):
                    st.error(f"{kupe_y} zaten kayıtlı başka bir hayvanın küpesi. Aynı hayvansa yanlış olanı aşağıdan silin.")
                    return
                if kupe_y != kupe:
                    _kupe_tasi(d, kupe, kupe_y)
                    st.session_state["kart_git"] = kupe_y
                d.guncelle("Hayvanlar", "Küpe No", kupe_y, {"Ad": ad_y, "Sırt No": sirt_y, "Sınıf": sinif_y, "Amaç": amac_y, "Irk": irk_y,
                                                         "Cinsiyet": cins_y, "Grup": grup_y, "Doğum Tarihi": dog_y.isoformat() if dog_y else "",
                                                         "Doğum Ağırlığı": dkg_y, "Anne Küpe": anne_y, "Baba / Sperma": baba_y, "Not": not_y})
                _bildir_yenile("Kaydedildi.")
    with st.expander("Sürüden çıkış (satış / ölüm / kesim)" if h["Durum"] == "Sürüde" else "Sürüye geri al"):
        if h["Durum"] == "Sürüde":
            with st.form("cikis"):
                neden = st.selectbox("Çıkış nedeni", CIKIS)
                tr = st.date_input("Çıkış tarihi", value=b, format="DD.MM.YYYY")
                nt = st.text_input("Not (alıcı, ölüm nedeni, fiyat...)")
                if st.form_submit_button("Çıkışı kaydet", type="primary", use_container_width=True):
                    d.guncelle("Hayvanlar", "Küpe No", kupe, {"Durum": neden.split(" ")[0], "Çıkış Tarihi": tr.isoformat(),
                                                             "Çıkış Nedeni": neden.split(" ")[0], "Çıkış Notu": nt})
                    _bildir_yenile("Hayvan sürüden çıkarıldı. Not: resmi çıkış bildirimini ayrıca yapmayı unutmayın.")
        else:
            st.write(f"Çıkış: {h['Çıkış Nedeni']} · {tr_tarih(h['Çıkış Tarihi'])} · {h['Çıkış Notu']}")
            if st.button("Sürüye geri al"):
                d.guncelle("Hayvanlar", "Küpe No", kupe, {"Durum": "Sürüde", "Çıkış Tarihi": "", "Çıkış Nedeni": "", "Çıkış Notu": ""})
                _bildir_yenile("Hayvan sürüye geri alındı.")


    with st.expander("Yanlış eklenen hayvanı sil"):
        say = [f"{len(ev)} işlem kaydı" if len(ev) else "", f"{len(s)} süt kaydı" if len(s) else "", "fotoğrafı" if foto or boga_foto else ""]
        say = ", ".join(x for x in say if x)
        st.warning(f"{etik.get(kupe, kupe)} tamamen silinir" + (f"; {say} da gider" if say else "") + ". Geri alınamaz. "
                   "Hayvan satıldı, öldü ya da kesildiyse silmeyin, yukarıdaki 'Sürüden çıkış'ı kullanın.")
        onay = st.checkbox("Bu hayvan yanlış eklendi, silinsin", key=f"sil_onay_{kupe}")
        if st.button("Hayvanı sil", key=f"sil_{kupe}", disabled=not onay, use_container_width=True):
            for sekme in ("Olaylar", "Süt"):
                d.sil(sekme, "Küpe No", kupe)
            for ek, var in (("", foto), (BOGA_FOTO_EK, boga_foto)):
                if var:
                    d.foto_yaz(kupe + ek, b"")
            d.sil("Hayvanlar", "Küpe No", kupe)
            _bildir_yenile(f"{etik.get(kupe, kupe)} silindi.")


def _bilgi_kutu(bilgi: list[tuple]) -> None:
    """Boş olmayan bilgileri etiket/değer kutusunda gösterir."""
    st.markdown("<div class='bilgi'>" + "".join(f"<div><span>{a}</span><b>{html.escape(str(v))}</b></div>" for a, v in bilgi if str(v or "").strip()) + "</div>",
                unsafe_allow_html=True)


def _bolum(baslik: str, yan: str = "") -> None:
    st.markdown(f"<div class='hk-h'><b>{baslik}</b><span>{yan}</span></div>", unsafe_allow_html=True)


def _ozet_kutu(ogeler: list[tuple]) -> None:
    st.markdown("<div class='hk-oz'>" + "".join(f"<div><span>{a}</span><b>{html.escape(str(v))}</b><i>{html.escape(str(n))}</i></div>" for a, v, n in ogeler) + "</div>",
                unsafe_allow_html=True)


def _kart_ac(kupe: str) -> None:
    st.session_state["kart_git"] = kupe


def _kart_foto(d, kupe: str, ad: str, var: bool) -> None:
    """Karttan fotoğraf ekleme/değiştirme: dosya seçilince kendiliğinden kaydeder."""
    with st.expander("📷 Fotoğrafı değiştir / sil" if var else "📷 Fotoğraf ekle"):
        n = st.session_state.get("hk_foto_n", 0)
        dosya = st.file_uploader("Kamera ile çekin ya da galeriden seçin", type=["jpg", "jpeg", "png", "webp"], key=f"hk_foto_{kupe}_{n}")
        if dosya is not None:
            try:
                kucuk = _foto_kucult(dosya.getvalue())
            except Exception:  # noqa: BLE001
                st.error("Bu dosya fotoğraf olarak açılamadı. JPG veya PNG deneyin.")
                return
            d.foto_yaz(kupe, kucuk)
            st.session_state["hk_foto_n"] = n + 1
            _bildir_yenile(f"{ad} için fotoğraf kaydedildi.")
        if var:
            _foto_sil(d, kupe, "Fotoğrafı sil", "Fotoğraf silindi.")


def _foto_sil(d, anahtar: str, yazi: str, mesaj: str) -> None:
    with st.popover(yazi):
        st.write("Fotoğraf silinsin mi? Değiştirmek için silmeniz gerekmez, yenisini yüklemeniz yeter.")
        if st.button("Evet, sil", key=f"fsil_{anahtar}"):
            d.foto_yaz(anahtar, b"")
            _bildir_yenile(mesaj)


def _kupe_tasi(d, eski: str, yeni: str) -> None:
    """Küpe no düzeltilince hayvanın bütün kayıtları, yavrularının anne bilgisi ve fotoğrafı yeni numaraya geçer."""
    for sekme in ("Olaylar", "Süt"):
        d.guncelle(sekme, "Küpe No", eski, {"Küpe No": yeni})
    d.guncelle("Hayvanlar", "Anne Küpe", eski, {"Anne Küpe": yeni})
    for ek in ("", BOGA_FOTO_EK):
        f = d.foto_oku(eski + ek)
        if f:
            d.foto_yaz(yeni + ek, f)
            d.foto_yaz(eski + ek, b"")
    d.guncelle("Hayvanlar", "Küpe No", eski, {"Küpe No": yeni})


# =====================================================================  SÜRÜ
def suru(V: dict) -> None:
    d, t, b = V["d"], V["t"], V["b"]
    st.markdown("## Sürü")
    sek1, sek2, sek3 = st.tabs(["Liste", "Hayvan ekle", "Toplu ekle"])
    with sek1:
        if t.empty:
            st.info("Henüz hayvan yok. Yan sekmeden ekleyin.")
        else:
            q = st.text_input("Ara", placeholder="Küpe, sırt no ya da ad yazın", label_visibility="collapsed")
            c = st.expander("Filtrele").columns(4)
            fd = c[0].selectbox("Durum", ["Sürüde", "Hepsi"] + [x for x in ("Satıldı", "Öldü", "Kesildi", "Ayıklandı", "Diğer")])
            fs = c[1].multiselect("Sınıf", logic.SINIFLAR, placeholder="Seçin")
            gr = sorted({g for g in t["Grup"] if g})
            fg = c[2].multiselect("Grup", gr, placeholder="Seçin")
            fu = c[3].multiselect("Üreme", ["Boş", "Tohumlandı", "Gebe", "Gebe (kuruda)", "Kuruda"], placeholder="Seçin")
            x = t.copy()
            if fd != "Hepsi":
                x = x[x["Durum"] == fd]
            if fs:
                x = x[x["Sınıf"].isin(fs)]
            if fg:
                x = x[x["Grup"].isin(fg)]
            if fu:
                x = x[x["Üreme"].isin(fu)]
            if q.strip():
                ql = q.strip().lower()
                x = x[x[["Küpe No", "Sırt No", "Ad"]].apply(lambda s: s.str.lower().str.contains(ql, regex=False)).any(axis=1)]
            st.caption(f"{len(x)} hayvan")
            goster = x[["Sırt No", "Ad", "Küpe No", "Sınıf", "Grup", "Yaş", "Üreme", "DIM", "Beklenen Doğum", "Süt Çekme Bitiş"]].copy()
            for kol in ("Beklenen Doğum", "Süt Çekme Bitiş"):
                goster[kol] = goster[kol].map(lambda v: tr_tarih(v) if isinstance(v, date) else "")
            goster["DIM"] = goster["DIM"].map(lambda v: "" if v is None or v != v else int(v))
            goster = goster[[k_ for k_ in goster.columns if k_ == "Küpe No" or (goster[k_].astype(str) != "").any()]]  # boş kolon gösterme
            ol = st.dataframe(goster, hide_index=True, use_container_width=True, on_select="rerun", selection_mode="single-row", key="suru_tablo")
            secim = ol.selection.rows if ol and ol.selection else []
            if secim:
                kk = x.iloc[secim[0]]["Küpe No"]
                st.session_state["_suru_sec"] = kk
                st.button(f"Kartını aç: {kk}", type="primary", on_click=_karta_git, args=("_suru_sec",))
            with st.expander("Toplu grup değiştir"):
                sec = st.multiselect("Hayvanlar", list(x["Küpe No"]), format_func=lambda k: ortak.hayvan_etiketleri(V["h"]).get(k, k), key="gr_sec", placeholder="Seçin")
                yg = st.text_input("Yeni grup / padok adı")
                if st.button("Grubu uygula") and sec and yg.strip():
                    for k in sec:
                        d.guncelle("Hayvanlar", "Küpe No", k, {"Grup": yg.strip()})
                    _bildir_yenile(f"{len(sec)} hayvan '{yg.strip()}' grubuna alındı.")
    with sek2:
        with st.form("hayvan_ekle", clear_on_submit=True):
            c = st.columns(2)
            kupe = c[0].text_input("Küpe No *")
            sirt = c[1].text_input("Sırt / işletme no")
            ad = c[0].text_input("Ad")
            sinif = c[1].selectbox("Sınıf *", logic.SINIFLAR)
            amac = c[0].selectbox("Amaç", ["Süt", "Besi"])
            irk = c[1].selectbox("Irk", IRKLAR, placeholder="Seçin")
            cins = c[0].selectbox("Cinsiyet", ["Dişi", "Erkek"])
            grup = c[1].text_input("Grup / padok")
            dogum = c[0].date_input("Doğum tarihi", value=None, format="DD.MM.YYYY")
            dkg = c[1].text_input("Doğum ağırlığı (kg)")
            anne = c[0].text_input("Anne küpe")
            baba = c[1].text_input("Baba / sperma")
            giris = c[0].selectbox("Giriş şekli", GIRIS)
            gtar = c[1].date_input("Çiftliğe giriş tarihi", value=None, format="DD.MM.YYYY")
            if st.form_submit_button("Hayvanı ekle", type="primary", use_container_width=True):
                mevcut = set(V["h"]["Küpe No"])
                if not kupe.strip():
                    st.error("Küpe no boş olamaz.")
                elif kupe.strip() in mevcut:
                    st.error("Bu küpe numarası zaten kayıtlı.")
                else:
                    d.ekle("Hayvanlar", [{"Küpe No": kupe.strip(), "Sırt No": sirt.strip(), "Ad": ad.strip(), "Sınıf": sinif, "Amaç": amac,
                                          "Irk": irk, "Cinsiyet": cins, "Doğum Tarihi": dogum.isoformat() if dogum else "",
                                          "Doğum Ağırlığı": dkg.strip(), "Anne Küpe": anne.strip(), "Baba / Sperma": baba.strip(),
                                          "Grup": grup.strip(), "Giriş Tarihi": gtar.isoformat() if gtar else "", "Giriş Şekli": giris,
                                          "Durum": "Sürüde", "Çıkış Tarihi": "", "Çıkış Nedeni": "", "Çıkış Notu": "", "Not": ""}])
                    st.success(f"{kupe.strip()} eklendi.")
    with sek3:
        st.caption("Excel'den kopyalayıp yapıştırın. Her satır bir hayvan: küpe no, sırt no, ad, doğum tarihi (gg.aa.yyyy), ırk, cinsiyet, anne küpe — sırasıyla, aralarında sekme veya noktalı virgül/virgül. Yalnızca küpe no zorunlu; satırda cinsiyet yazmıyorsa aşağıdaki seçim kullanılır.")
        c = st.columns(4)
        sinif = c[0].selectbox("Sınıf (hepsi için)", logic.SINIFLAR, key="tp_sinif")
        amac = c[1].selectbox("Amaç", ["Süt", "Besi"], key="tp_amac")
        cins = c[2].selectbox("Cinsiyet", ["Dişi", "Erkek"], key="tp_cins")
        grup = c[3].text_input("Grup / padok", key="tp_grup")
        erkek_sinif = st.selectbox("Listedeki erkeklerin sınıfı", ["Buzağı", "Dana / Tosun (besi)", "Boğa"], key="tp_erkek")
        foto = st.file_uploader("Liste fotoğrafı (kamera ile çekin ya da galeriden seçin)", type=["jpg", "jpeg", "png", "webp"], key="tp_foto")
        if foto:
            imza = (foto.name, foto.size)
            if st.session_state.get("tp_foto_imza") != imza:
                if not pasaport.mevcut():
                    st.info("Fotoğraf okuma bu sunucuda kapalı; listeyi elle yazın.")
                else:
                    with st.spinner("Liste okunuyor…"):
                        try:
                            satirlar_ = pasaport.liste_ayikla(pasaport.ocr_metin(foto.getvalue(), "tur+eng"))
                        except Exception as e:
                            satirlar_ = []
                            st.warning(f"Fotoğraf okunamadı ({e}); listeyi elle yazın.")
                    st.session_state["tp_foto_imza"] = imza
                    if satirlar_:
                        st.session_state["tp_metin"] = "\n".join(satirlar_)
                        st.session_state["tp_foto_say"] = len(satirlar_)
                    else:
                        st.session_state["tp_foto_say"] = 0
            say = st.session_state.get("tp_foto_say")
            if say:
                st.success(f"Fotoğraftan {say} satır okundu. Aşağıdaki listeyi kontrol edin, yanlışları düzeltin, sonra 'Listeyi kontrol et ve ekle'ye basın.")
            elif say == 0:
                st.warning("Fotoğraftan küpe numarası okunamadı. Düz ve net çekin ya da listeyi elle yazın.")
        metin = st.text_area("Hayvan listesi", height=180, key="tp_metin")
        if st.button("Listeyi kontrol et ve ekle", type="primary"):
            satirlar, hatalar, mevcut, goru = [], [], set(V["h"]["Küpe No"]), set()
            for i, ln in enumerate(metin.splitlines(), 1):
                if not ln.strip():
                    continue
                p = [x.strip() for x in ln.replace(";", "\t").replace(",", "\t").split("\t")] + [""] * 7
                kupe, sirt, ad, dog, irk_s, cins_s, anne_s = p[:7]
                dt = tarih_oku(dog) if dog else None
                if not kupe:
                    hatalar.append(f"Satır {i}: hayvanın kendi küpe numarası okunamadı, satırın başına yazın" + (f" (anne {anne_s})" if anne_s else ""))
                elif len(kupe.split()) > 1:
                    hatalar.append(f"Satır {i}: küpe no boşluk içeremez ({kupe}). Alanları virgülle ayırın: küpe no, sırt no, ad, doğum tarihi")
                elif kupe in mevcut or kupe in goru:
                    hatalar.append(f"Satır {i}: {kupe} zaten kayıtlı / listede iki kez")
                elif dog and not dt:
                    hatalar.append(f"Satır {i}: doğum tarihi okunamadı ({dog})")
                elif pasaport.kupe_supheli(kupe) or pasaport.kupe_supheli(anne_s):
                    hatalar.append(f"Satır {i}: küpe TR + 12 rakam olmalı, eksik ya da fazla okunmuş ({kupe}{' / anne ' + anne_s if anne_s else ''})")
                elif cins_s and cins_s not in ("Dişi", "Erkek"):
                    hatalar.append(f"Satır {i}: cinsiyet Dişi ya da Erkek olmalı ({cins_s})")
                else:
                    goru.add(kupe)
                    cins_h = cins_s or cins
                    sinif_h = erkek_sinif if cins_h == "Erkek" and sinif in ("İnek", "Düve") else sinif
                    satirlar.append({"Küpe No": kupe, "Sırt No": sirt, "Ad": ad, "Sınıf": sinif_h, "Amaç": amac, "Irk": irk_s, "Cinsiyet": cins_h,
                                     "Doğum Tarihi": dt.isoformat() if dt else "", "Doğum Ağırlığı": "", "Anne Küpe": anne_s, "Baba / Sperma": "",
                                     "Grup": grup.strip(), "Giriş Tarihi": "", "Giriş Şekli": "", "Durum": "Sürüde", "Çıkış Tarihi": "",
                                     "Çıkış Nedeni": "", "Çıkış Notu": "", "Not": ""})
            for h_ in hatalar:
                st.error(h_)
            if hatalar:
                st.warning("Hatalı satırlar düzeltilmeden hiçbir kayıt eklenmedi.")
            elif satirlar:
                d.ekle("Hayvanlar", satirlar)
                st.success(f"{len(satirlar)} hayvan eklendi.")
            else:
                st.info("Eklenecek satır yok.")


# =====================================================================  ÜREME
def _sperma_basari(V: dict) -> pd.DataFrame:
    o = logic._olaylar_hazirla(V["o"])
    sat = []
    for k, gr in o.groupby("Küpe No"):
        gr = gr.reset_index(drop=True)
        for i, r in gr.iterrows():
            if r["Tür"] != "Tohumlama":
                continue
            sonraki = gr.iloc[i + 1:]
            bir_sonraki_tohum = sonraki[sonraki["Tür"] == "Tohumlama"]
            sinir = bir_sonraki_tohum["_t"].min() if not bir_sonraki_tohum.empty else None
            kont = sonraki[(sonraki["Tür"] == "Gebelik Kontrolü") & ((sonraki["_t"] < sinir) if sinir is not None else True)]
            sonuc = "Bekliyor"
            if not kont.empty:
                sonuc = "Gebe" if str(kont.iloc[0]["Detay"]).lower().startswith("gebe") else "Boş"
            elif sinir is not None:
                sonuc = "Boş"
            sat.append({"Sperma": r["Detay"] or "(yazılmamış)", "Sonuç": sonuc})
    if not sat:
        return pd.DataFrame(columns=["Sperma", "Tohumlama", "Gebe", "Boş", "Bekliyor", "Başarı %"])
    df = pd.DataFrame(sat)
    p = df.pivot_table(index="Sperma", columns="Sonuç", aggfunc=len, fill_value=0)
    for c in ("Gebe", "Boş", "Bekliyor"):
        if c not in p.columns:
            p[c] = 0
    p["Tohumlama"] = p[["Gebe", "Boş", "Bekliyor"]].sum(axis=1)
    sonuclu = (p["Gebe"] + p["Boş"]).astype(float)
    p["Başarı %"] = [round(100 * g / n) if n > 0 else None for g, n in zip(p["Gebe"], sonuclu)]
    return p.reset_index()[["Sperma", "Tohumlama", "Gebe", "Boş", "Bekliyor", "Başarı %"]].sort_values("Tohumlama", ascending=False)


def _tohumlama_kaydet(V: dict, p: dict, etik: dict) -> None:
    k, tarih = p["secili"][0], p["tarih"]
    olay_ekle(V["d"], tarih, [k], "Tohumlama", p["detay"], "", "", p["notu"])
    if p.get("boga_foto"):
        try:
            V["d"].foto_yaz(k + BOGA_FOTO_EK, _foto_kucult(p["boga_foto"]))
        except Exception as e:
            st.warning(f"Tohumlama kaydedildi ama boğa pasaportu fotoğrafı kaydedilemedi: {e}")
    ay = V["ay"]
    bd = tarih + timedelta(days=logic.ayar_al(ay, "gebelik_gun"))
    kt = bd - timedelta(days=logic.ayar_al(ay, "kuruya_once_gun"))
    kz = tarih + timedelta(days=logic.ayar_al(ay, "tekrar_kizgin_bas"))
    st.session_state["ur_toh_n"] = st.session_state.get("ur_toh_n", 0) + 1
    st.session_state.pop("ur_toh_bek", None)
    _bildir_yenile(f"{etik.get(k, k)} tohumlandı ({tr_tarih(tarih)}). Beklenen doğum {tr_tarih(bd)} · kuruya çıkarma {tr_tarih(kt)} · "
                   f"tekrar kızgınlık takibi {tr_tarih(kz)} tarihinde başlar. Tutmazsa yeniden tohumlama girin; doğum tarihi son tohumlamadan hesaplanır.")


def _pasaport_oku(di: pd.DataFrame, n: int, pas) -> None:
    """Yüklenen pasaport fotoğrafını bir kez okuyup form alanlarını doldurur."""
    imza = (pas.name, pas.size)
    if st.session_state.get("ur_pas_imza") == (n, imza):
        o = st.session_state.get("ur_pas_oku")
    else:
        if not pasaport.mevcut():
            st.info("Fotoğraf okuma bu sunucuda kapalı; bilgileri elle yazın. Fotoğraf yine de kaydedilir.")
            return
        with st.spinner("Pasaport okunuyor…"):
            try:
                o = pasaport.oku(pas.getvalue())
            except Exception as e:
                st.warning(f"Fotoğraf okunamadı ({e}); bilgileri elle yazın.")
                return
        st.session_state["ur_pas_imza"], st.session_state["ur_pas_oku"] = (n, imza), o
        if o.get("Tohumlama Tarihi"):
            st.session_state[f"ur_toh_t{n}"] = o["Tohumlama Tarihi"]
        ad, ku = o.get("Boğa Adı", ""), o.get("Boğa Kulak No", "")
        if ad or ku:
            st.session_state[f"ur_toh_b{n}"] = f"{ad} ({ku})" if ad and ku else (ad or ku)
        ek = [f"Belge {o['Belge No']}" if o.get("Belge No") else "", f"teknisyen {o['Teknisyen']}" if o.get("Teknisyen") else ""]
        st.session_state[f"ur_toh_n{n}"] = ", ".join(x for x in ek if x)
        rakam = re.sub(r"\D", "", o.get("İnek Kulak No", ""))
        if rakam:
            for k in di["Küpe No"]:
                if re.sub(r"\D", "", k).endswith(rakam[-9:]):
                    st.session_state[f"ur_toh_h{n}"] = k
                    break
    if not o:
        st.warning("Fotoğraftan bilgi okunamadı. Düz ve net çekin ya da bilgileri elle yazın.")
        return
    satirlar = [f"**{a}:** {tr_tarih(o[a]) if isinstance(o.get(a), date) else o[a]}" for a in pasaport.ALANLAR if o.get(a)]
    st.success("Pasaporttan okunan (kontrol edin, yanlışsa aşağıda düzeltin):  \n" + "  \n".join(satirlar))
    rakam = re.sub(r"\D", "", o.get("İnek Kulak No", ""))
    if rakam and not any(re.sub(r"\D", "", k).endswith(rakam[-9:]) for k in di["Küpe No"]):
        st.warning(f"{o['İnek Kulak No']} küpeli hayvan panelde kayıtlı değil. Önce Sürü sayfasından ekleyin, sonra tohumlamayı kaydedin.")


def _tohumlama_formu(V: dict, di: pd.DataFrame) -> None:
    etik = ortak.hayvan_etiketleri(V["h"])
    n = st.session_state.get("ur_toh_n", 0)  # başarılı kayıttan sonra formu boşaltmak için anahtar değişir
    pas = st.file_uploader("Boğa / aşılama pasaportu fotoğrafı (çekin, bilgiler otomatik dolsun)", type=["jpg", "jpeg", "png", "webp"], key=f"ur_toh_f{n}")
    if pas:
        _pasaport_oku(di, n, pas)
    with st.form("ur_toh", clear_on_submit=False):
        kupe = st.selectbox("Hayvan", list(di["Küpe No"]), format_func=lambda k: etik.get(k, k), index=None,
                            placeholder="Sırt no, ad ya da küpe yazın", key=f"ur_toh_h{n}")
        tarih = _tarih_girdi("Tohumlama tarihi", f"ur_toh_t{n}")
        boga = st.text_input("Boğa / sperma (kod veya ad)", key=f"ur_toh_b{n}")
        notu = st.text_input("Not (isteğe bağlı)", key=f"ur_toh_n{n}")
        kaydet = st.form_submit_button("Tohumlamayı kaydet", type="primary", use_container_width=True)
    bek = st.session_state.get("ur_toh_bek")
    if kaydet:
        st.session_state.pop("ur_toh_bek", None)
        p = {"tur": "Tohumlama", "secili": [kupe] if kupe else [], "tarih": tarih, "detay": boga.strip(), "deger": "", "deger2": "",
             "notu": notu.strip(), "buzagilar": [], "ilac_ad": "", "boga_foto": pas.getvalue() if pas else None}
        hata, uyari = _kg_dogrula(V, p, etik)
        for u in hata:
            st.error(u)
        if hata:
            return
        if uyari:
            st.session_state["ur_toh_bek"] = (p, uyari)
            bek = st.session_state["ur_toh_bek"]
        else:
            _tohumlama_kaydet(V, p, etik)
            return
    if bek:
        p, uyari = bek
        for u in uyari:
            st.warning(u)
        if st.button("Uyarılara rağmen kaydet", type="primary", key="ur_toh_yine"):
            _tohumlama_kaydet(V, p, etik)
    st.caption("Gebelik süresi son tohumlama tarihinden hesaplanır. Tohumlama tutmazsa aynı hayvana yeni tohumlama girin; hesap yenisine göre değişir.")


def ureme(V: dict) -> None:
    t, b = V["t"], V["b"]
    st.markdown("## Üreme")
    di = sirada(V, ["İnek", "Düve"])
    if di.empty:
        st.info("Henüz inek/düve kaydı yok.")
        return
    sekmeler = st.tabs(["Tohumlama ekle", "Gebeler", "Kontrol bekleyen", "Boş olanlar", "Doğum takvimi", "Sperma / boğa başarısı"])

    def goster(x, kolonlar):
        g = x[kolonlar].copy()
        for kol in g.columns:
            if kol in ("Beklenen Doğum", "Kuruya Çıkış", "Son Tohumlama", "Son Doğum", "Son Kızgınlık"):
                g[kol] = g[kol].map(lambda v: tr_tarih(v) if isinstance(v, date) else "")
            if kol in ("DIM", "Açık Gün", "Tohum Sayısı"):
                g[kol] = g[kol].map(lambda v: "" if v is None or v != v else int(v))
        st.dataframe(g, hide_index=True, use_container_width=True)

    with sekmeler[0]:
        _tohumlama_formu(V, di)
    with sekmeler[1]:
        x = di[di["Üreme"].isin(["Gebe", "Gebe (kuruda)"])].sort_values("Beklenen Doğum")
        st.caption(f"{len(x)} gebe hayvan (beklenen doğuma göre sıralı)")
        goster(x, ["Sırt No", "Ad", "Küpe No", "Son Tohumlama", "Boğa/Sperma", "Beklenen Doğum", "Kuruya Çıkış", "Üreme"])
    with sekmeler[2]:
        x = di[di["Üreme"] == "Tohumlandı"].sort_values("Son Tohumlama")
        st.caption(f"{len(x)} hayvan tohumlandı, gebelik kontrolü bekliyor. İlk kontrol {logic.ayar_al(V['ay'], 'gebelik_kontrol_gun')}. günde yapılır (Ayarlar'dan değişir).")
        goster(x, ["Sırt No", "Ad", "Küpe No", "Son Tohumlama", "Boğa/Sperma", "Beklenen Doğum"])
    with sekmeler[3]:
        x = di[di["Üreme"] == "Boş"].sort_values("DIM", ascending=False)
        st.caption(f"{len(x)} boş hayvan")
        goster(x, ["Sırt No", "Ad", "Küpe No", "Sınıf", "Son Doğum", "DIM", "Son Kızgınlık", "Tohum Sayısı"])
    with sekmeler[4]:
        x = di[di["Beklenen Doğum"].notna()].sort_values("Beklenen Doğum")
        if x.empty:
            st.caption("Beklenen doğum yok.")
        else:
            bd = x.copy()
            bd["Ay"] = bd["Beklenen Doğum"].map(lambda v: v.strftime("%Y-%m"))
            say = bd.groupby("Ay").size().reset_index(name="Hayvan")
            f = go.Figure(go.Bar(x=say["Ay"], y=say["Hayvan"], marker_color=ortak.GREEN_MID))
            f.update_layout(title="Aylara göre beklenen doğum", height=260, margin=dict(l=10, r=10, t=40, b=10), paper_bgcolor="rgba(0,0,0,0)")
            f.update_xaxes(type="category")
            st.plotly_chart(f, use_container_width=True, config={"displayModeBar": False})
            goster(x, ["Sırt No", "Ad", "Küpe No", "Beklenen Doğum", "Kuruya Çıkış", "Üreme"])
    with sekmeler[5]:
        p = _sperma_basari(V)
        if p.empty:
            st.caption("Henüz tohumlama kaydı yok.")
        else:
            st.caption("Başarı % = sonucu belli tohumlamalarda gebe kalanların oranı (az sayıda tohumlamada yanıltıcı olabilir).")
            st.dataframe(p, hide_index=True, use_container_width=True)


# =====================================================================  SÜT
AY_ADLARI = ["Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran", "Temmuz", "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık"]


def _ay_yazi(ay: str) -> str:
    """'2026-12' -> 'Aralık 2026'"""
    return f"{AY_ADLARI[int(ay[5:]) - 1]} {ay[:4]}"


def _binlik_sayi(s) -> float:
    """'12.500' ve '12.500,75' yazımında noktayı binlik ayırır. Boş: 0, sayı değilse: -1."""
    s = str(s).strip().replace(" ", "")
    if not s:
        return 0.0
    if re.fullmatch(r"\d{1,3}(\.\d{3})+(,\d+)?", s):
        s = s.replace(".", "")
    return sayi(s, -1)


def _aylik_sut_oku(d) -> pd.DataFrame:
    """Aylık süt kayıtları; alınan para yazılmadıysa kg × fiyat."""
    x = d.oku("Aylık Süt")
    x["_kg"] = x["Süt (kg)"].map(sayi).astype(float)
    x["_fiyat"] = x["Satış Fiyatı (TL/kg)"].map(sayi).astype(float)
    x["_para"] = x["Alınan Para (TL)"].map(sayi).astype(float)
    x["_para"] = x["_para"].where(x["_para"] > 0, x["_kg"] * x["_fiyat"])
    return x


def _aylik_sut(V: dict) -> None:
    d, b = V["d"], V["b"]
    x = _aylik_sut_oku(d)
    aylar = [f"{y}-{m + 1:02d}" for y, m in (divmod(b.year * 12 + b.month - 1 - i, 12) for i in range(24))]
    # ayın başında genelde biten ay yazılır
    ay = st.selectbox("Ay", aylar, index=0 if b.day >= 20 else 1, format_func=_ay_yazi, key="aylik_sut_ay")
    var = x[x["Ay"] == ay]
    eski = var.iloc[0] if not var.empty else None

    def ilk(kolon):
        return eski[kolon].replace(".", ",") if eski is not None else ""
    no = st.session_state.get("as_no", 0)
    with st.form(f"aylik_sut_{ay}"):
        c = st.columns(3)
        kg = c[0].text_input("Süt (kg)", ilk("Süt (kg)"), key=f"as_kg_{ay}_{no}")
        fy = c[1].text_input("Satış fiyatı (TL/kg)", ilk("Satış Fiyatı (TL/kg)"), key=f"as_fy_{ay}_{no}")
        pr = c[2].text_input("Alınan para (TL)", ilk("Alınan Para (TL)"), key=f"as_pr_{ay}_{no}")
        nt = st.text_input("Not", eski["Not"] if eski is not None else "", key=f"as_nt_{ay}_{no}")
        st.caption("Alınan parayı boş bırakırsanız kg × fiyat hesaplanır.")
        kaydet = st.form_submit_button("Değişikliği kaydet" if eski is not None else "Ayı kaydet", type="primary", use_container_width=True)
        sil = eski is not None and st.form_submit_button("Bu ayı sil", use_container_width=True)
    if kaydet:
        k_, f_, p_ = _binlik_sayi(kg), sayi(fy, -1) if fy.strip() else 0.0, _binlik_sayi(pr)
        if k_ <= 0:
            st.error("Süt kilosunu yazın.")
        elif f_ < 0 or p_ < 0:
            st.error("Fiyat ve alınan para sayı olmalı.")
        else:
            kayit = {"Ay": ay, "Süt (kg)": f"{k_:.10g}", "Satış Fiyatı (TL/kg)": f"{f_:.10g}" if f_ else "",
                     "Alınan Para (TL)": f"{p_:.10g}" if p_ else "", "Not": nt.strip(), "Kullanıcı": _kim()}
            if not d.guncelle("Aylık Süt", "Ay", ay, kayit):
                d.ekle("Aylık Süt", [kayit])
            _bildir_yenile(f"{_ay_yazi(ay)} sütü kaydedildi: {fmt(k_, 0)} kg.")
    if sil:
        d.sil("Aylık Süt", "Ay", ay)
        st.session_state["as_no"] = no + 1  # kutular boş açılsın
        _bildir_yenile(f"{_ay_yazi(ay)} süt kaydı silindi.")

    yillar = sorted({str(b.year)} | {a[:4] for a in x["Ay"]}, reverse=True)
    yil = st.selectbox("Yıl", yillar, key="aylik_sut_yil") if len(yillar) > 1 else yillar[0]
    y = x[x["Ay"].str[:4] == yil]
    kg_t, para_t = y["_kg"].sum(), y["_para"].sum()
    fiyatli = y[y["_para"] > 0]["_kg"].sum()
    kpi_satiri([(f"{yil} toplam süt", f"{fmt(kg_t, 0)} kg", f"{len(y)} ay girildi"),
                (f"{yil} alınan para", f"{fmt(para_t, 0)} TL", f"ortalama {fmt(para_t / fiyatli, 2)} TL/kg" if fiyatli else "")])
    satir = []
    for i, ad in enumerate(AY_ADLARI, 1):
        s_ = y[y["Ay"] == f"{yil}-{i:02d}"]
        q = s_.iloc[0] if not s_.empty else None
        satir.append({"Ay": ad, "Süt (kg)": fmt(q["_kg"], 0) if q is not None else "–",
                      "Fiyat (TL/kg)": fmt(q["_fiyat"], 2) if q is not None and q["_fiyat"] else "–",
                      "Alınan para (TL)": fmt(q["_para"], 0) if q is not None and q["_para"] else "–"})
    satir.append({"Ay": "TOPLAM", "Süt (kg)": fmt(kg_t, 0), "Fiyat (TL/kg)": "", "Alınan para (TL)": fmt(para_t, 0)})
    st.dataframe(pd.DataFrame(satir), hide_index=True, use_container_width=True, height=35 * 14 + 3)


def sut(V: dict) -> None:
    d, t, b = V["d"], V["t"], V["b"]
    st.markdown("## Süt")
    s0, s1, s2, s3 = st.tabs(["Aylık süt", "Günlük giriş", "Tank teslimi", "Analiz"])
    with s0:
        _aylik_sut(V)
    with s1:
        tarih = _tarih_girdi("Tarih", "sut_tarih")
        sag = sirada(V, ["İnek"])
        sag = sag[~sag["Üreme"].isin(["Kuruda", "Gebe (kuruda)"])]
        if sag.empty:
            st.info("Sağmal inek yok. Hayvanlar inek olarak kayıtlıysa ve kuruda değilse burada görünür.")
        else:
            mevcut = V["s"][V["s"]["Tarih"] == tarih.isoformat()].set_index("Küpe No")
            rows = []
            for _, r in sag.sort_values("Sırt No").iterrows():
                m = mevcut.loc[r["Küpe No"]] if r["Küpe No"] in mevcut.index else None
                sc = r["Süt Çekme Bitiş"]
                cek = sc is not None and not pd.isna(sc) and sc >= tarih
                rows.append({"Küpe No": r["Küpe No"], "Hayvan": ((r["Sırt No"] + " " + r["Ad"]).strip() or r["Küpe No"]) + (" ⚠" if cek else ""),
                             "Sabah": sayi(m["Sabah"], None) if m is not None and m["Sabah"] != "" else None,
                             "Öğle": sayi(m["Öğle"], None) if m is not None and m["Öğle"] != "" else None,
                             "Akşam": sayi(m["Akşam"], None) if m is not None and m["Akşam"] != "" else None})
            df = pd.DataFrame(rows)
            for c_ in ("Sabah", "Öğle", "Akşam"):
                df[c_] = pd.to_numeric(df[c_], errors="coerce").fillna(0.0)
            if df["Hayvan"].str.contains("⚠").any():
                st.warning("⚠ işaretli hayvanlar süt çekme süresinde: sütleri tanka karışmasın.")
            st.caption("Litre olarak yazın. Sağılmayan ineğin hücresi 0,0 kalsın.")
            ed = st.data_editor(df, hide_index=True, use_container_width=True, key=f"sut_ed_{tarih}",
                                disabled=["Küpe No", "Hayvan"],
                                column_config={"Küpe No": None, "Hayvan": st.column_config.TextColumn("Hayvan", width=115), "Sabah": st.column_config.NumberColumn("Sabah", min_value=0, max_value=100, step=0.1, format="%.1f", default=0.0, width=78),
                                               "Öğle": st.column_config.NumberColumn("Öğle", min_value=0, max_value=100, step=0.1, format="%.1f", default=0.0, width=78),
                                               "Akşam": st.column_config.NumberColumn("Akşam", min_value=0, max_value=100, step=0.1, format="%.1f", default=0.0, width=78)})
            tp = ed[["Sabah", "Öğle", "Akşam"]].fillna(0).sum().sum()
            st.markdown(f"**Toplam: {fmt(tp)} lt** · {int((ed[['Sabah', 'Öğle', 'Akşam']].fillna(0).sum(axis=1) > 0).sum())} inek")
            if st.button("Süt kaydını kaydet", type="primary", use_container_width=True):
                if tarih > b:
                    st.error("Tarih ileri bir gün olamaz.")
                else:
                    yeni = []
                    for _, r in ed.iterrows():
                        a, o_, ak = [0 if pd.isna(r[k]) else float(r[k]) for k in ("Sabah", "Öğle", "Akşam")]
                        if a + o_ + ak > 0:
                            yeni.append({"ID": yeni_id(), "Tarih": tarih.isoformat(), "Küpe No": r["Küpe No"],
                                         "Sabah": a or "", "Öğle": o_ or "", "Akşam": ak or "", "Toplam": round(a + o_ + ak, 2), "Kullanıcı": _kim()})
                    varsa = (V["s"]["Tarih"] == tarih.isoformat()).any()
                    if varsa:
                        kalan = V["s"][~((V["s"]["Tarih"] == tarih.isoformat()) & (V["s"]["Küpe No"].isin(ed["Küpe No"])))]
                        d.degistir_hepsi("Süt", pd.concat([kalan, pd.DataFrame(yeni, columns=SEKMELER["Süt"])], ignore_index=True))
                    elif yeni:
                        d.ekle("Süt", yeni)
                    if not yeni and not varsa:
                        st.error("Hiç litre yazmadınız, kayıt yapılmadı.")
                    elif not yeni:
                        _bildir_yenile(f"{tr_tarih(tarih)} süt kaydı silindi.")
                    else:
                        _bildir_yenile(f"{tr_tarih(tarih)} süt kaydı kaydedildi ({len(yeni)} inek).")
    with s2:
        with st.form("tank", clear_on_submit=True):
            c = st.columns(2)
            tt = c[0].date_input("Tarih", value=b, format="DD.MM.YYYY")
            lt = c[1].text_input("Teslim edilen süt (lt)")
            c = st.columns(2)
            fy = c[0].text_input("Fiyat (TL/lt, isteğe bağlı)")
            shs = c[1].text_input("Somatik hücre (bin/ml, isteğe bağlı)")
            nt = st.text_input("Not")
            if st.form_submit_button("Teslimi kaydet", type="primary", use_container_width=True):
                if sayi(lt, 0) <= 0:
                    st.error("Litreyi yazın.")
                else:
                    kayit = {"ID": yeni_id(), "Tarih": tt.isoformat(), "Litre": lt.replace(",", "."), "Fiyat (TL/lt)": fy.replace(",", "."),
                                     "SHS (bin/ml)": shs.replace(",", "."), "Not": nt, "Kullanıcı": _kim()}
                    if _ayni_kayit(d.oku("Tank"), kayit, ["Tarih", "Litre"]):
                        st.error("Bu tarihte aynı litreyle teslim zaten kayıtlı, tekrar eklenmedi.")
                    else:
                        d.ekle("Tank", [kayit])
                        _bildir_yenile("Kaydedildi.")
        tk = d.oku("Tank")
        if not tk.empty:
            tk = tk.copy()
            tk["_t"] = tk["Tarih"].map(tarih_oku)
            tk = tk.sort_values("_t", ascending=False)
            ind = V["s"].copy()
            ind["_v"] = ind["Toplam"].map(sayi)
            gun = ind.groupby("Tarih")["_v"].sum()
            tk["Bireysel toplam (lt)"] = tk["Tarih"].map(lambda x: round(gun.get(x, 0), 1))
            tk["Fark (lt)"] = (tk["Litre"].map(sayi) - tk["Bireysel toplam (lt)"]).round(1)
            g = tk[["Tarih", "Litre", "Fiyat (TL/lt)", "SHS (bin/ml)", "Bireysel toplam (lt)", "Fark (lt)", "Not"]].copy()
            g["Tarih"] = g["Tarih"].map(tr_tarih)
            st.dataframe(g.head(60), hide_index=True, use_container_width=True)
            st.caption("Fark, tank teslimi ile ineklerin tek tek girilen sütlerinin toplamı arasındaki farktır. Büyük fark hep aynı yöndeyse kayıt eksik olabilir.")
            _duzelt(d, "Tank", d.oku("Tank"), [("Tarih", "Tarih", "tarih", None), ("Litre", "Teslim edilen süt (lt)", "sayi", None),
                                              ("Fiyat (TL/lt)", "Fiyat (TL/lt)", "sayi", None), ("SHS (bin/ml)", "Somatik hücre (bin/ml)", "sayi", None),
                                              ("Not", "Not", "metin", None)], "tank", lambda r: f"{tr_tarih(r['Tarih'])} · {r['Litre']} lt")
    with s3:
        sd = V["s"].copy()
        if sd.empty:
            st.caption("Henüz süt kaydı yok.")
        else:
            sd["_t"] = sd["Tarih"].map(tarih_oku)
            sd["_v"] = sd["Toplam"].map(sayi)
            gun = sd.groupby("_t")["_v"].sum().sort_index().tail(90)
            son = gun.index.max()
            onceki = gun[gun.index < son]
            if len(onceki):
                fark = gun[son] - onceki.iloc[-1]
                yz = 100 * fark / onceki.iloc[-1] if onceki.iloc[-1] else 0
                kpi_satiri([(f"Son kayıt ({tr_tarih(son)})", f"{fmt(gun[son], 0)} lt", ""),
                            ("Önceki kayda göre", f"{'+' if fark >= 0 else ''}{fmt(fark, 0)} lt", f"%{fmt(yz, 1)}")])
            f = go.Figure(go.Scatter(x=[tr_tarih(t) for t in gun.index], y=gun.values, mode="lines+markers", line=dict(color=ortak.GREEN)))
            f.update_layout(title="Günlük toplam süt (lt) — son 90 gün", height=280, margin=dict(l=10, r=10, t=40, b=10), paper_bgcolor="rgba(0,0,0,0)")
            f.update_xaxes(type="category", nticks=6)
            st.plotly_chart(f, use_container_width=True, config={"displayModeBar": False})
            son7 = sd[sd["_t"] > b - timedelta(days=7)]
            if not son7.empty:
                ort = son7.groupby("Küpe No")["_v"].mean().reset_index(name="Ort. lt/gün")
                et = ortak.hayvan_etiketleri(V["h"])
                ort["Hayvan"] = ort["Küpe No"].map(lambda k: et.get(k, k))
                ort["Ort. lt/gün"] = ort["Ort. lt/gün"].round(1)
                ort = ort.sort_values("Ort. lt/gün", ascending=False)
                c1, c2 = st.columns(2)
                c1.markdown("**En yüksek verimli 5**")
                c1.dataframe(ort.head(5)[["Hayvan", "Ort. lt/gün"]], hide_index=True, use_container_width=True)
                c2.markdown("**En düşük 5 (son 7 gün)**")
                c2.dataframe(ort.tail(5).sort_values("Ort. lt/gün")[["Hayvan", "Ort. lt/gün"]], hide_index=True, use_container_width=True)


# =====================================================================  SAĞLIK
def saglik(V: dict) -> None:
    d, t, b = V["d"], V["t"], V["b"]
    st.markdown("## Sağlık")
    s1, s2, s3, s4 = st.tabs(["Geçmiş", "Çekme süreleri", "Aşı programı", "İlaç listesi"])
    et = ortak.hayvan_etiketleri(V["h"])
    with s1:
        o = V["o"][V["o"]["Tür"].isin(["Tedavi", "Aşı", "Parazit"])].copy()
        if o.empty:
            st.caption("Henüz kayıt yok. **Kayıt Gir** sayfasından tedavi/aşı girin.")
        else:
            o["_t"] = o["Tarih"].map(tarih_oku)
            c = st.columns(3)
            ft = c[0].multiselect("Tür", ["Tedavi", "Aşı", "Parazit"], placeholder="Seçin")
            fa = c[1].text_input("Hayvan (küpe/sırt/ad)")
            gun = c[2].selectbox("Dönem", ["Son 30 gün", "Son 90 gün", "Son 1 yıl", "Hepsi"], index=1)
            if ft:
                o = o[o["Tür"].isin(ft)]
            if fa.strip():
                kk = [k for k, v in et.items() if fa.strip().lower() in v.lower()]
                o = o[o["Küpe No"].isin(kk)]
            lim = {"Son 30 gün": 30, "Son 90 gün": 90, "Son 1 yıl": 365}.get(gun)
            if lim:
                o = o[o["_t"] >= b - timedelta(days=lim)]
            o = o.sort_values("_t", ascending=False)
            g = o[["Tarih", "Küpe No", "Tür", "Detay", "Değer", "Değer2", "Not"]].copy()
            g["Hayvan"] = g["Küpe No"].map(lambda k: et.get(k, k))
            g["Tarih"] = g["Tarih"].map(tr_tarih)
            g = g[["Tarih", "Hayvan", "Tür", "Detay", "Değer", "Değer2", "Not"]]
            g.columns = ["Tarih", "Hayvan", "Tür", "Detay", "Süt çekme (gün)", "Et çekme (gün)", "Not"]
            st.dataframe(g, hide_index=True, use_container_width=True)
    with s2:
        ak = sirada(V)
        sc = ak[ak["Süt Çekme Bitiş"].map(lambda v: isinstance(v, date) and v >= b)]
        ec = ak[ak["Et Çekme Bitiş"].map(lambda v: isinstance(v, date) and v >= b)]
        st.markdown("**Süt çekme süresindekiler (sütü tanka VERME)**")
        if sc.empty:
            st.success("Şu an yok ✅")
        else:
            x = sc[["Sırt No", "Ad", "Küpe No", "Süt Çekme Bitiş"]].copy()
            x["Süt Çekme Bitiş"] = x["Süt Çekme Bitiş"].map(tr_tarih)
            st.dataframe(x, hide_index=True, use_container_width=True)
        st.markdown("**Et çekme süresindekiler (kesme / satma)**")
        if ec.empty:
            st.success("Şu an yok ✅")
        else:
            x = ec[["Sırt No", "Ad", "Küpe No", "Et Çekme Bitiş"]].copy()
            x["Et Çekme Bitiş"] = x["Et Çekme Bitiş"].map(tr_tarih)
            st.dataframe(x, hide_index=True, use_container_width=True)
    with s3:
        st.caption("Çiftliğinizin aşı/bakım takvimini siz tanımlarsınız (ör. veterinerinizin söylediği). Panel yalnızca yazdığınız aralıklara göre hatırlatır; ilaç dozu veya aralık önermez.")
        _liste_yonet(d, "Aşı Programı", [
            ("Ad", "Aşı / bakım adı", None, None),
            ("Kimlere", "Kimlere", ["Hepsi", "İnek", "Düve", "Buzağı", "Boğa", "Dana / Tosun (besi)"], None),
            ("Tekrar (gün)", "Tekrar (gün)", None, "Kaç günde bir tekrar edilir; tek seferlikse boş bırakın"),
            ("İlk Uygulama (gün)", "İlk uygulama (doğumdan kaç gün sonra)", None, "Yaşa göre ilk uygulama; boş = hemen"),
            ("Not", "Not", None, None)], ["Ad"], "asi_prog")
    with s4:
        st.caption(SUT_ILAC_NOTU)
        _liste_yonet(d, "İlaçlar", [
            ("Ad", "İlaç adı", None, None),
            ("Tür", "Tür", ["Antibiyotik", "Aşı", "Parazit", "Vitamin", "Ağrı/ateş", "Diğer"], None),
            ("Süt Çekme (gün)", "Süt çekme (gün)", None, "Prospektüsten veya veterinerden öğrenip yazın"),
            ("Et Çekme (gün)", "Et çekme (gün)", None, "Prospektüsten veya veterinerden öğrenip yazın"),
            ("Not", "Not", None, None)], ["Ad"], "ilac_liste")


# =====================================================================  YEM
def yem(V: dict) -> None:
    d, b = V["d"], V["b"]
    st.markdown("## Yem")
    s1, s2, s3 = st.tabs(["Stok", "Rasyon ve günlük maliyet", "Geçmiş / düzelt"])
    y = d.oku("Yem")
    with s1:
        with st.form("yem_hareket", clear_on_submit=True):
            c = st.columns(3)
            tur = c[0].radio("İşlem", ["Alım", "Kullanım"], horizontal=True)
            tt = c[1].date_input("Tarih", value=b, format="DD.MM.YYYY")
            adlar = sorted({x for x in y["Yem"] if x})
            ad = c[2].text_input("Yem adı", placeholder="ör. Süt yemi, Saman")
            c = st.columns(3)
            mik = c[0].text_input("Miktar")
            bir = c[1].selectbox("Birim", ["kg", "ton", "balya", "adet"])
            tut = c[2].text_input("Toplam tutar (TL) — yalnızca alımda")
            nt = st.text_input("Not / tedarikçi")
            if st.form_submit_button("Kaydet", type="primary", use_container_width=True):
                if not ad.strip() or sayi(mik, 0) <= 0:
                    st.error("Yem adı ve miktarı yazın.")
                elif tt > b:
                    st.error("Tarih ileri bir gün olamaz.")
                else:
                    kayit = {"ID": yeni_id(), "Tarih": tt.isoformat(), "Yem": ad.strip(), "Tür": tur, "Miktar": mik.replace(",", "."),
                                    "Birim": bir, "Tutar": tut.replace(",", ".") if tur == "Alım" else "", "Not": nt, "Kullanıcı": _kim()}
                    if _ayni_kayit(d.oku("Yem"), kayit, ["Tarih", "Yem", "Tür", "Miktar", "Birim", "Tutar"]):
                        st.error("Aynı yem kaydı bu tarihte zaten var, tekrar eklenmedi.")
                    else:
                        d.ekle("Yem", [kayit])
                        _bildir_yenile("Kaydedildi.")
        if y.empty:
            st.caption("Henüz yem kaydı yok.")
        else:
            y2 = y.copy()
            y2["_m"] = y2["Miktar"].map(sayi)
            y2["_s"] = y2.apply(lambda r: r["_m"] if r["Tür"] == "Alım" else -r["_m"], axis=1)
            stok = y2.groupby(["Yem", "Birim"])["_s"].sum().reset_index(name="Stok")
            fiyat = {}
            for (ad, br), gr in y2[y2["Tür"] == "Alım"].groupby(["Yem", "Birim"]):
                gr = gr.assign(_t=gr["Tarih"].map(tarih_oku)).sort_values("_t")
                son = gr.iloc[-1]
                fiyat[(ad, br)] = sayi(son["Tutar"]) / son["_m"] if son["_m"] else None
            stok["Son birim fiyat (TL)"] = [round(fiyat.get((a, b_), 0) or 0, 2) for a, b_ in zip(stok["Yem"], stok["Birim"])]
            stok["Stok"] = stok["Stok"].round(1)
            st.dataframe(stok, hide_index=True, use_container_width=True)
            neg = stok[stok["Stok"] < 0]
            if not neg.empty:
                st.warning("Stok eksiye düşen yemler var: " + ", ".join(neg["Yem"]) + ". Alım kaydı eksik olabilir.")
    with s2:
        rs = d.oku("Rasyon")
        st.caption("Gruba göre günlük yem (kg/baş/gün) girin. Maliyet, o yemin SON alım birim fiyatından hesaplanır.")
        _liste_yonet(d, "Rasyon", [
            ("Grup", "Grup", None, "ör. Sağmal, Kuru, Buzağı"),
            ("Yem", "Yem adı", None, "Yem sayfasındaki adla aynı yazın"),
            ("Kg / Baş / Gün", "Kg / baş / gün", None, None)], ["Grup", "Yem"], "rasyon_ed")
        if not rs.empty and not y.empty:
            ya = y[y["Tür"] == "Alım"].copy()
            ya["_t"] = ya["Tarih"].map(tarih_oku)
            ya = ya.sort_values("_t")
            kgfiyat = {}
            for ad, gr in ya.groupby("Yem"):
                son = gr.iloc[-1]
                kg = sayi(son["Miktar"]) * (1000 if son["Birim"] == "ton" else 1 if son["Birim"] == "kg" else 0)
                if kg > 0:
                    kgfiyat[ad] = sayi(son["Tutar"]) / kg
            baslar = V["h"][V["h"]["Durum"] == "Sürüde"].groupby("Grup").size().to_dict()
            sat, top = [], 0.0
            for g, gr in rs.groupby("Grup"):
                bas = int(baslar.get(g, 0))
                gun_bas = sum(sayi(r["Kg / Baş / Gün"]) * kgfiyat.get(r["Yem"], 0) for _, r in gr.iterrows())
                eksik = [r["Yem"] for _, r in gr.iterrows() if r["Yem"] not in kgfiyat]
                sat.append({"Grup": g, "Baş": bas, "Baş başı günlük (TL)": round(gun_bas, 2), "Grup günlük (TL)": round(gun_bas * bas, 2),
                            "Fiyatı bilinmeyen": ", ".join(eksik)})
                top += gun_bas * bas
            st.dataframe(pd.DataFrame(sat), hide_index=True, use_container_width=True)
            st.markdown(f"**Tüm sürü günlük yem maliyeti: {fmt(top, 0)} TL**")
            k = logic.gostergeler(V["t"], V["o"], V["h"], V["s"], b)
            if k["gunluk_sut"]:
                st.markdown(f"Süt başına yem maliyeti: **{fmt(top / k['gunluk_sut'], 2)} TL/lt** (son 7 gün süt ortalamasına göre)")
            st.caption("Birimi ton ve kg olan yemler hesaplanır; balya/adet birimli yemler kg'a çevrilemediği için hesaba katılmaz.")
    with s3:
        ya = y[y["Tür"] == "Alım"].copy()
        if ya.empty:
            st.caption("Alım kaydı yok.")
        else:
            ya["_t"] = ya["Tarih"].map(tarih_oku)
            ya = ya.sort_values("_t", ascending=False)
            g = ya[["Tarih", "Yem", "Miktar", "Birim", "Tutar", "Not"]].copy()
            g["Tarih"] = g["Tarih"].map(tr_tarih)
            st.dataframe(g, hide_index=True, use_container_width=True)
            ya["Ay"] = ya["_t"].map(lambda v: v.strftime("%Y-%m"))
            ay = ya.groupby("Ay")["Tutar"].apply(lambda s: s.map(sayi).sum()).reset_index()
            f = go.Figure(go.Bar(x=ay["Ay"], y=ay["Tutar"], marker_color=ortak.GREEN_MID))
            f.update_layout(title="Aylık yem alımı (TL)", height=260, margin=dict(l=10, r=10, t=40, b=10), paper_bgcolor="rgba(0,0,0,0)")
            f.update_xaxes(type="category")
            st.plotly_chart(f, use_container_width=True, config={"displayModeBar": False})
        _duzelt(d, "Yem", y, [("Tarih", "Tarih", "tarih", None), ("Tür", "İşlem", "sec", ["Alım", "Kullanım"]), ("Yem", "Yem adı", "metin", None), ("Miktar", "Miktar", "sayi", None),
                              ("Birim", "Birim (kg, ton, balya...)", "metin", None), ("Tutar", "Tutar (TL)", "sayi", None), ("Not", "Not", "metin", None)],
                "yem", lambda r: f"{tr_tarih(r['Tarih'])} · {r['Tür']} · {r['Yem']} · {r['Miktar']}")


# =====================================================================  TARLA MASRAFLARI
TARLA_KALEM = ["Gübre", "Tohum", "İlaç (tarla)", "Mazot / yakıt", "İşçilik", "Kira", "Sulama / elektrik", "Bakım / onarım", "Sigorta", "Diğer"]
TARLA_BIRIM = ["", "kg", "ton", "lt", "adet", "saat", "dönüm", "çuval", "balya"]


def tarla(V: dict) -> None:
    d, b = V["d"], V["b"]
    st.markdown("## Tarla Masrafları")
    st.caption("Parsel veya kâr hesabı yok: yalnızca tarlaya yapılan masrafları tarihiyle yazarsınız. Geçmiş tarih de girilebilir.")
    s1, s2 = st.tabs(["Masraf ekle", "Liste ve toplamlar"])
    with s1:
        with st.form("tarla_form", clear_on_submit=True):
            c = st.columns(2)
            tt = c[0].date_input("Tarih", value=b, format="DD.MM.YYYY")
            kalem = c[1].selectbox("Ne için?", TARLA_KALEM)
            ac = st.text_input("Açıklama", placeholder="ör. 20.20.0 gübre, 3 ton")
            c = st.columns(3)
            mik = c[0].text_input("Miktar (isteğe bağlı)")
            bir = c[1].selectbox("Birim", TARLA_BIRIM, format_func=lambda x: x or "—")
            tut = c[2].text_input("Toplam tutar (TL) *")
            c = st.columns(2)
            ted = c[0].text_input("Tedarikçi / kimden (isteğe bağlı)")
            nt = c[1].text_input("Not")
            if st.form_submit_button("Masrafı kaydet", type="primary", use_container_width=True):
                if sayi(tut, 0) <= 0:
                    st.error("Tutarı TL olarak yazın.")
                elif tt > b:
                    st.error("Tarih ileri bir gün olamaz.")
                else:
                    kayit = {"ID": yeni_id(), "Tarih": tt.isoformat(), "Kalem": kalem, "Açıklama": ac.strip(),
                                                 "Miktar": mik.replace(",", "."), "Birim": bir, "Tutar": tut.replace(",", "."),
                                                 "Tedarikçi": ted.strip(), "Not": nt.strip(), "Kullanıcı": _kim()}
                    if _ayni_kayit(d.oku("Tarla Masrafları"), kayit, ["Tarih", "Kalem", "Açıklama", "Miktar", "Birim", "Tutar"]):
                        st.error("Aynı masraf bu tarihte zaten var, tekrar eklenmedi.")
                    else:
                        d.ekle("Tarla Masrafları", [kayit])
                        _bildir_yenile("Masraf kaydedildi.")
    with s2:
        m = d.oku("Tarla Masrafları")
        if m.empty:
            st.caption("Henüz masraf kaydı yok.")
            return
        m = m.copy()
        m["_t"] = m["Tarih"].map(tarih_oku)
        m["_v"] = m["Tutar"].map(sayi)
        yillar = sorted({x.year for x in m["_t"] if x}, reverse=True)
        c = st.columns(3)
        yil = c[0].selectbox("Yıl", ["Hepsi"] + yillar)
        kal = c[1].multiselect("Kalem", TARLA_KALEM, placeholder="Seçin")
        q = c[2].text_input("Ara (açıklama, tedarikçi)")
        x = m.copy()
        if yil != "Hepsi":
            x = x[x["_t"].map(lambda v: v and v.year == yil)]
        if kal:
            x = x[x["Kalem"].isin(kal)]
        if q.strip():
            ql = q.strip().lower()
            x = x[x["Açıklama"].str.lower().str.contains(ql, regex=False) | x["Tedarikçi"].str.lower().str.contains(ql, regex=False)]
        x = x.sort_values("_t", ascending=False)
        kpi_satiri([("Toplam masraf", f"{fmt(x['_v'].sum(), 0)} TL", f"{len(x)} kayıt"),
                    ("En büyük kalem", (x.groupby("Kalem")["_v"].sum().idxmax() if len(x) else "–"),
                     f"{fmt(x.groupby('Kalem')['_v'].sum().max(), 0)} TL" if len(x) else "")])
        st.write("")
        if len(x):
            by = x.groupby("Kalem")["_v"].sum().sort_values()
            f = go.Figure(go.Bar(x=by.values, y=by.index, orientation="h", marker_color=ortak.GREEN_MID))
            f.update_layout(title="Kalemlere göre toplam (TL)", height=60 + 34 * len(by), margin=dict(l=10, r=10, t=40, b=10), paper_bgcolor="rgba(0,0,0,0)")
            st.plotly_chart(f, use_container_width=True, config={"displayModeBar": False})
        g = x[["Tarih", "Kalem", "Açıklama", "Miktar", "Birim", "Tutar", "Tedarikçi", "Not"]].copy()
        g["Tarih"] = g["Tarih"].map(tr_tarih)
        st.dataframe(g, hide_index=True, use_container_width=True)
        with st.expander("Bir masrafı düzenle / sil"):
            sec = st.selectbox("Masraf", list(x["ID"]), index=None, placeholder="Seçin",
                               format_func=lambda i: f"{tr_tarih(m[m['ID'] == i].iloc[0]['Tarih'])} · {m[m['ID'] == i].iloc[0]['Kalem']} · {m[m['ID'] == i].iloc[0]['Açıklama']} · {m[m['ID'] == i].iloc[0]['Tutar']} TL")
            if sec:
                r = m[m["ID"] == sec].iloc[0]
                with st.form("tarla_duz"):
                    c = st.columns(2)
                    dt = c[0].date_input("Tarih", value=tarih_oku(r["Tarih"]) or b, format="DD.MM.YYYY")
                    kk = c[1].selectbox("Kalem", TARLA_KALEM, index=TARLA_KALEM.index(r["Kalem"]) if r["Kalem"] in TARLA_KALEM else 0)
                    ac = st.text_input("Açıklama", r["Açıklama"])
                    c = st.columns(3)
                    mk = c[0].text_input("Miktar", r["Miktar"])
                    br = c[1].selectbox("Birim", TARLA_BIRIM, format_func=lambda x: x or "—", index=TARLA_BIRIM.index(r["Birim"]) if r["Birim"] in TARLA_BIRIM else 0)
                    tu = c[2].text_input("Tutar (TL)", r["Tutar"])
                    c = st.columns(2)
                    kaydet = c[0].form_submit_button("Değişikliği kaydet", type="primary", use_container_width=True)
                    sil = c[1].form_submit_button("Bu masrafı sil", use_container_width=True)
                if kaydet:
                    if sayi(tu, 0) <= 0:
                        st.error("Tutarı yazın.")
                    elif dt > b:
                        st.error("Tarih ileri bir gün olamaz.")
                    else:
                        d.guncelle("Tarla Masrafları", "ID", sec, {"Tarih": dt.isoformat(), "Kalem": kk, "Açıklama": ac, "Miktar": mk.replace(",", "."),
                                                                  "Birim": br, "Tutar": tu.replace(",", ".")})
                        _bildir_yenile("Masraf düzeltildi.")
                if sil:
                    d.sil("Tarla Masrafları", "ID", sec)
                    _bildir_yenile("Masraf silindi.")


# =====================================================================  RAPORLAR
def _excel(V: dict) -> bytes:
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as w:
        for s in ("Hayvanlar", "Olaylar", "Süt", "Aylık Süt", "Tank", "Yem", "Tarla Masrafları"):
            t = V["d"].oku(s)
            if not ortak.sistem_yoneticisi():
                t = t.drop(columns=["Kullanıcı"], errors="ignore")
            t.to_excel(w, sheet_name=s[:31], index=False)
    return buf.getvalue()


def _mali_ozet(V: dict) -> None:
    d = V["d"]
    tk, ye, ta = d.oku("Tank"), d.oku("Yem"), d.oku("Tarla Masrafları")
    satir: dict[str, dict] = {}

    def ekle(tarih, kol, tutar):
        t_ = tarih_oku(tarih)
        if t_ and tutar:
            satir.setdefault(t_.strftime("%Y-%m"), {})
            satir[t_.strftime("%Y-%m")][kol] = satir[t_.strftime("%Y-%m")].get(kol, 0) + tutar
    aylik = _aylik_sut_oku(d)
    aylik = aylik[aylik["_para"] > 0]
    for _, r in aylik.iterrows():
        ekle(r["Ay"] + "-01", "Süt geliri (TL)", r["_para"])
    for _, r in tk[~tk["Tarih"].str[:7].isin(set(aylik["Ay"]))].iterrows():  # aylık yazıldıysa tank ikinci kez sayılmaz
        ekle(r["Tarih"], "Süt geliri (TL)", sayi(r["Litre"]) * sayi(r["Fiyat (TL/lt)"]))
    for _, r in ye[ye["Tür"] == "Alım"].iterrows():
        ekle(r["Tarih"], "Yem alımı (TL)", sayi(r["Tutar"]))
    for _, r in ta.iterrows():
        ekle(r["Tarih"], "Tarla masrafı (TL)", sayi(r["Tutar"]))
    if not satir:
        return
    st.markdown("#### Aylık para özeti")
    st.caption("Süt geliri = aylık süt listesindeki alınan para; o ay listeye yazılmadıysa tank teslimi litresi × fiyat. Yalnızca panele girilen kayıtlardır; diğer gelir ve giderler (işçilik, ilaç, hayvan satışı vb.) dahil değildir.")
    df = pd.DataFrame(satir).T.fillna(0).sort_index(ascending=False)
    for c in ("Süt geliri (TL)", "Yem alımı (TL)", "Tarla masrafı (TL)"):
        if c not in df.columns:
            df[c] = 0.0
    df = df[["Süt geliri (TL)", "Yem alımı (TL)", "Tarla masrafı (TL)"]].round(0).astype(int)
    df.index.name = "Ay"
    st.dataframe(df.reset_index(), hide_index=True, use_container_width=True)


def raporlar(V: dict) -> None:
    t, b = V["t"], V["b"]
    st.markdown("## Raporlar")
    k = logic.gostergeler(t, V["o"], V["h"], V["s"], b)
    if k["toplam"] == 0:
        st.info("Henüz veri yok.")
        return
    st.markdown("#### Sürü göstergeleri")
    kpi_satiri([("Doğum aralığı", f"{fmt(k['dogum_araligi'], 0)} gün", "hedef: 365–400"),
                ("Açık gün", f"{fmt(k['acik_gun'], 0)}", "doğum → gebelik"),
                ("Gebelik başına tohumlama", fmt(k["tohum_gebelik"], 1), "gebe olanlar"),
                ("Ort. laktasyon günü", fmt(k["ort_dim"], 0), "DIM")])
    st.write("")
    kpi_satiri([("Gebe oranı", f"%{fmt(k['gebe_orani'], 0)}" if k["gebe_orani"] is not None else "–", "inekler içinde"),
                ("Ayıklama oranı (12 ay)", f"%{fmt(k['reform_orani'], 0)}" if k["reform_orani"] is not None else "–", "sürüden çıkan inek"),
                ("Buzağı ölüm oranı (12 ay)", f"%{fmt(k['buzagi_olum'], 0)}" if k["buzagi_olum"] is not None else "–", f"{k['dogum_12ay']} doğum"),
                ("İnek başı süt", f"{fmt(k['inek_basi_sut'])} lt", "son 7 gün")])
    st.caption("Hedef değerler genel kabul gören aralıklardır; çiftliğinize özel hedefi veterinerinizle belirleyin. Göstergeler yalnızca panele girilen kayıtlardan hesaplanır, kayıt eksikse sapabilir.")
    sf = sirada(V)
    yap = sf.groupby("Sınıf").size()
    f = go.Figure(go.Bar(x=list(yap.index), y=list(yap.values), marker_color=ortak.GREEN_MID))
    f.update_layout(title="Sürü yapısı", height=260, margin=dict(l=10, r=10, t=40, b=10), paper_bgcolor="rgba(0,0,0,0)")
    st.plotly_chart(f, use_container_width=True, config={"displayModeBar": False})
    o = V["o"]
    dg = o[o["Tür"] == "Doğum"].copy()
    if not dg.empty:
        dg["_t"] = dg["Tarih"].map(tarih_oku)
        dg["Ay"] = dg["_t"].map(lambda v: v.strftime("%Y-%m") if v else "")
        aylik = dg.groupby("Ay").size().tail(12)
        f = go.Figure(go.Bar(x=list(aylik.index), y=list(aylik.values), marker_color=ortak.BLUE))
        f.update_layout(title="Aylık doğum sayısı", height=260, margin=dict(l=10, r=10, t=40, b=10), paper_bgcolor="rgba(0,0,0,0)")
        f.update_xaxes(type="category")
        st.plotly_chart(f, use_container_width=True, config={"displayModeBar": False})
    dim = sf[sf["Sınıf"] == "İnek"]["DIM"].dropna()
    if len(dim):
        f = go.Figure(go.Histogram(x=dim, xbins=dict(size=30), marker_color=ortak.GREEN_MID))
        f.update_layout(title="Laktasyon günü dağılımı (30 günlük aralıklar)", height=260, margin=dict(l=10, r=10, t=40, b=10), paper_bgcolor="rgba(0,0,0,0)")
        st.plotly_chart(f, use_container_width=True, config={"displayModeBar": False})
    _mali_ozet(V)
    st.download_button("Tüm kayıtları Excel olarak indir (yedek)", _excel(V), file_name=f"{ortak.ciftlik_adi()}_{b.isoformat()}.xlsx",
                       mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


# =====================================================================  AYARLAR
AYAR_ACIKLAMA = {
    "gebelik_gun": "Gebelik süresi (tohumlamadan doğuma, gün)",
    "kuruya_once_gun": "Kuruya çıkarma: beklenen doğumdan kaç gün önce",
    "ilk_tohumlama_gun": "Doğumdan kaç gün sonra tohumlamaya başlanır",
    "gebelik_kontrol_gun": "Tohumlamadan kaç gün sonra gebelik kontrolü",
    "tekrar_kizgin_bas": "Tekrar kızgınlık gözleme başlangıcı (tohumlamadan gün)",
    "tekrar_kizgin_son": "Tekrar kızgınlık gözleme bitişi (gün)",
    "sutten_kesim_gun": "Buzağı sütten kesim yaşı (gün)",
    "dogum_uyari_gun": "Doğuma kaç gün kala uyar",
    "kuruya_uyari_gun": "Kuruya çıkarmaya kaç gün kala uyar",
    "sut_dusus_yuzde": "Süt düşüşü uyarısı (%): son 3 gün, önceki 2 haftanın bu yüzdesinin altına inerse",
    "uzun_bos_gun": "Doğumdan bu kadar gün geçtiği halde gebe değilse 'uzun süredir boş'",
    "olgun_agirlik_kg": "Olgun inek ağırlığı (kg) — 3. laktasyon ve üzeri ineklerin ortalaması; 0 = düve hatırlatması kapalı",
    "dogum_sonrasi_kizginlik_gun": "Doğumdan bu kadar gün geçti ve kızgınlık/tohumlama girilmediyse uyar (gün)",
    "dogum_arasi_uyari_ay": "Son doğumdan bu kadar ay geçti ve hâlâ gebe değilse uyar (ay)",
    "duve_uyari_yas_ay": "Dişi buzağı / düve bu yaşa gelince tohumlama uyarısı (ay)",
    "duve_tohumlama_yuzde": "Düve, olgun ağırlığın yüzde kaçına ulaşınca tohumlamaya hazır sayılır",
}


def ayarlar_sayfasi(V: dict) -> None:
    d = V["d"]
    st.markdown("## Ayarlar")
    kul = st.session_state.get("kullanici", "")
    yonetici = st.session_state.get("rol") == "yonetici"
    sek = st.tabs(["Şifre ve e-posta"] + (["Hesaplama ayarları", "Kullanıcılar"] if yonetici else []))
    with sek[0]:
        with st.form("sifre"):
            e = st.text_input("Şimdiki şifre", type="password")
            y1 = st.text_input("Yeni şifre (en az 8 karakter, harf ve rakam)", type="password")
            y2 = st.text_input("Yeni şifre (tekrar)", type="password")
            if st.form_submit_button("Şifreyi değiştir", type="primary", use_container_width=True):
                durum, _ = ortak.giris_dene(kul, e)
                if durum != "tamam":
                    st.error("Şimdiki şifre yanlış.")
                elif y1 != y2:
                    st.error("Yeni şifreler aynı değil.")
                elif ortak.sifre_sorunu(y1, kul):
                    st.error(ortak.sifre_sorunu(y1, kul))
                else:
                    ortak.sifre_degistir(kul, y1)
                    st.success("Şifreniz değişti.")
        kayitli = ortak._epostasi(kul)
        with st.form("eposta"):
            st.markdown("**E-postam**")
            st.caption("Şifrenizi unutursanız yenileme kodu bu adrese gelir.")
            ep = st.text_input("E-posta adresi", value=kayitli, autocomplete="email")
            es = st.text_input("Şifreniz", type="password", key="ep_sifre")
            if st.form_submit_button("E-postayı kaydet", use_container_width=True):
                if ep.strip() and not ortak.eposta_gecerli(ep.strip()):
                    st.error("E-posta adresi hatalı görünüyor.")
                elif ortak.giris_dene(kul, es)[0] != "tamam":
                    st.error("Şifre yanlış, e-posta kaydedilmedi.")
                else:
                    d.guncelle("Kullanıcılar", "Kullanıcı", kul, {"E-posta": ep.strip()})
                    _bildir_yenile("E-posta kaydedildi.")
    if not yonetici:
        return
    with sek[1]:
        st.caption("Bu değerler genel kabul gören varsayılanlardır; veterinerinizin önerisine göre değiştirebilirsiniz.")
        st.caption("Dayanak (üniversite yayın birimleri ve MSD Veteriner El Kitabı): gebelik 279–283 gün; ilk tohumlama bekleme süresi 60 gün (düvede 80–90); kızgınlık döngüsü 18–24 gün (bu panelde tekrar kızgınlık uyarısı tohumlamanın 20. gününden başlar); kuru dönem genelde 60 gün (bu panelde çiftlik sahibinin isteğiyle 70 gün); düve olgun ağırlığın yaklaşık %55'inde tohumlanır (çoğunlukla 13–15 ay).")
        yeni = {}
        with st.form("ayarlar"):
            c = st.columns(2)
            for i, (k, ac) in enumerate(AYAR_ACIKLAMA.items()):
                yeni[k] = c[i % 2].text_input(ac, V["ay"][k], key=f"ay_{k}")
            if st.form_submit_button("Ayarları kaydet", type="primary", use_container_width=True):
                bad = [ac for k, ac in AYAR_ACIKLAMA.items() if sayi(yeni[k], -1) < (0 if k == "olgun_agirlik_kg" else 1e-9)]
                if bad:
                    st.error("Sayı olmalı: " + "; ".join(bad))
                else:
                    eski = d.oku("Ayarlar")
                    istek = eski[eski["Anahtar"].str.startswith(ortak.SIFRE_ISTEK)]  # bekleyen şifre istekleri silinmesin
                    d.degistir_hepsi("Ayarlar", pd.concat([pd.DataFrame([{"Anahtar": k, "Değer": v} for k, v in yeni.items()]), istek], ignore_index=True))
                    _bildir_yenile("Kaydedildi.")
    with sek[2]:
        u = d.oku("Kullanıcılar", taze=True)
        gizli = set() if ortak.sistem_yoneticisi() else ortak.sistem_yoneticileri()
        st.dataframe(u[~u["Kullanıcı"].str.lower().isin(gizli)][["Kullanıcı", "Ad", "Rol", "Değiştirmeli"]].rename(columns={"Değiştirmeli": "İlk giriş bekliyor (1)"}), hide_index=True, use_container_width=True)
        st.markdown("**Yeni kullanıcı ekle / şifre sıfırla**")
        with st.form("kul_ekle"):
            c = st.columns(3)
            ad = c[0].text_input("Kullanıcı adı (küçük harf, boşluksuz)")
            gad = c[1].text_input("Görünen ad")
            rol = c[2].selectbox("Rol", ["kullanici", "yonetici"])
            if st.form_submit_button("Geçici şifre üret", type="primary", use_container_width=True):
                ad = ad.strip().lower()
                if not ad or not ad.replace("_", "").replace(".", "").isalnum():
                    st.error("Kullanıcı adı yalnızca harf/rakam olmalı.")
                elif ad in gizli:
                    st.error("Bu kullanıcı adı kullanılamaz.")
                else:
                    if (u["Kullanıcı"] == ad).any():
                        gs = ortak.yeni_sifre_ver(ad)
                    else:
                        gs, tuz = ortak.gecici_sifre(), ortak.yeni_tuz()
                        d.ekle("Kullanıcılar", [{"Kullanıcı": ad, "Ad": gad.strip() or ad.capitalize(), "Tuz": tuz, "Özet": ortak._ozet(gs, tuz),
                                                 "Değiştirmeli": "1", "Rol": rol}])
                    st.session_state["_gecici"] = (ad, gs)
        _gecici_goster()
        gorunen = [k for k in u["Kullanıcı"] if k.lower() not in gizli]
        with st.expander("Kullanıcıyı düzelt / sil"):
            sec = st.selectbox("Kullanıcı", gorunen, index=None, placeholder="Seçin", key="kul_dz")
            if sec:
                r = u[u["Kullanıcı"] == sec].iloc[0]
                ben = sec.lower() == str(kul).lower()
                with st.form(f"kul_dz_{sec}"):
                    ad_y = st.text_input("Görünen ad", r["Ad"])
                    ep_y = st.text_input("E-posta", r["E-posta"])
                    roller = ["kullanici", "yonetici"]
                    rol_y = st.selectbox("Rol", roller, index=roller.index(r["Rol"]) if r["Rol"] in roller else 0, disabled=ben)
                    c = st.columns(2)
                    kaydet = c[0].form_submit_button("Değişikliği kaydet", type="primary", use_container_width=True)
                    sil = c[1].form_submit_button("Kullanıcıyı sil", use_container_width=True, disabled=ben)
                if ben:
                    st.caption("Kendi hesabınızı silemez, rolünüzü değiştiremezsiniz.")
                if kaydet and ep_y.strip() and not ortak.eposta_gecerli(ep_y.strip()):
                    st.error("E-posta adresi hatalı görünüyor.")
                elif kaydet:
                    d.guncelle("Kullanıcılar", "Kullanıcı", sec, {"E-posta": ep_y.strip(), "Ad": ad_y.strip() or sec.capitalize(), "Rol": r["Rol"] if ben else rol_y})
                    _bildir_yenile("Kullanıcı düzeltildi.")
                if sil and not ben:
                    d.sil("Kullanıcılar", "Kullanıcı", sec)
                    _bildir_yenile(f"{sec} silindi. Girdiği kayıtlar durur, artık giriş yapamaz.")
