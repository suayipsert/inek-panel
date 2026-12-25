"""İş mantığı: üreme durumu, doğum/kuruya çıkarma tarihleri, süt çekme süresi, uyarılar, göstergeler (KPI)."""
from __future__ import annotations

import re
from calendar import monthrange
from datetime import date, datetime, timedelta

import pandas as pd

# Ayarlanabilir varsayılanlar (Ayarlar sayfasından değiştirilebilir)
VARSAYILAN_AYAR = {
    "gebelik_gun": "283",          # tohumlamadan doğuma (inek)
    "kuruya_once_gun": "70",       # beklenen doğumdan kaç gün önce kuruya çıkarılır
    "ilk_tohumlama_gun": "60",     # doğumdan sonra ilk tohumlama için beklenecek gün
    "gebelik_kontrol_gun": "32",   # tohumlamadan kaç gün sonra gebelik kontrolü
    "tekrar_kizgin_bas": "20",     # tohumlamanın kaçıncı gününden itibaren "tekrar kızgınlık gözle" uyarısı çıkar
    "tekrar_kizgin_son": "25",
    "sutten_kesim_gun": "60",
    "dogum_uyari_gun": "14",
    "kuruya_uyari_gun": "10",
    "sut_dusus_yuzde": "85",       # son 3 gün ortalaması, önceki 14 gün ortalamasının bu yüzdesinin altına inerse uyar
    "uzun_bos_gun": "120",         # doğumdan bu kadar gün geçti ve hâlâ gebe değil
    "olgun_agirlik_kg": "0",       # çiftliğin olgun inek ağırlığı (kg); 0 = düve tohumlama hatırlatması kapalı
    "dogum_sonrasi_kizginlik_gun": "90",  # doğumdan bu kadar gün geçti, kızgınlık/tohumlama kaydı yok
    "dogum_arasi_uyari_ay": "14",  # son doğumdan bu kadar ay geçti ve hâlâ gebe değil / yeni doğum yok
    "duve_uyari_yas_ay": "14",     # dişi buzağı / düve bu yaşa (ay) gelince tohumlama uyarısı
    "duve_tohumlama_yuzde": "55",  # düve, olgun ağırlığın bu yüzdesine ulaşınca tohumlamaya hazır
}

SINIFLAR = ["İnek", "Düve", "Buzağı", "Boğa", "Dana / Tosun (besi)"]
OLAY_TURLERI = ["Kızgınlık", "Tohumlama", "Gebelik Kontrolü", "Doğum", "Düşük", "Kuruya Çıkarma",
                "Aşı", "Tedavi", "Parazit", "Tartım", "Sütten Kesim", "Not"]


def tarih_oku(s) -> date | None:
    if s is None:
        return None
    s = str(s).strip()
    if not s:
        return None
    for f in ("%Y-%m-%d", "%d.%m.%Y", "%d/%m/%Y", "%Y-%m-%d %H:%M"):
        try:
            return datetime.strptime(s, f).date()
        except ValueError:
            continue
    return None


def tr_tarih(d) -> str:
    if isinstance(d, str):
        d = tarih_oku(d)
    return "" if d is None or pd.isna(d) else d.strftime("%d.%m.%Y")  # boş tarih None, NaN ya da NaT gelebilir


def sayi(s, varsayilan: float = 0.0) -> float:
    try:
        return float(str(s).replace(",", ".").strip())
    except (ValueError, TypeError):
        return varsayilan


def ayar_al(ayarlar: dict, anahtar: str) -> int:
    try:
        return int(float(ayarlar.get(anahtar, VARSAYILAN_AYAR[anahtar])))
    except (ValueError, TypeError):
        return int(VARSAYILAN_AYAR[anahtar])


def ayar_sozluk(df_ayar: pd.DataFrame) -> dict:
    d = dict(VARSAYILAN_AYAR)
    for _, r in df_ayar.iterrows():
        if r["Anahtar"] in d and str(r["Değer"]).strip():
            d[r["Anahtar"]] = r["Değer"]
    return d


def yas_gun(dogum, bugun: date) -> int | None:
    d = tarih_oku(dogum)
    return (bugun - d).days if d else None


def yas_yazi(dogum, bugun: date) -> str:
    g = yas_gun(dogum, bugun)
    if g is None:
        return ""
    if g < 60:
        return f"{g} gün"
    ay = g // 30
    if ay < 24:
        return f"{ay} ay"
    return f"{ay // 12} yaş {ay % 12} ay" if ay % 12 else f"{ay // 12} yaş"


def _olaylar_hazirla(olaylar: pd.DataFrame) -> pd.DataFrame:
    o = olaylar.copy()
    o["_t"] = o["Tarih"].map(tarih_oku)
    o = o[o["_t"].notna()].sort_values(["_t", "Kayıt Zamanı"])
    return o


def ureme_durumu(ev: pd.DataFrame, bugun: date, ay: dict) -> dict:
    """Bir hayvanın olaylarından (tarih sıralı) üreme durumunu çıkarır."""
    g = ay
    sonuc = {"durum": "Boş", "son_dogum": None, "son_tohum": None, "son_kizginlik": None, "beklenen_dogum": None,
             "kuruya_tarih": None, "kurudaki": False, "dim": None, "acik_gun": None, "tohum_sayisi": 0,
             "son_kontrol": None, "boga": ""}
    if ev.empty:
        return sonuc
    dogumlar = ev[ev["Tür"] == "Doğum"]
    son_dogum = dogumlar["_t"].max() if not dogumlar.empty else None
    sonuc["son_dogum"] = son_dogum
    sonrasi = ev if son_dogum is None else ev[ev["_t"] >= son_dogum]
    kuru = sonrasi[sonrasi["Tür"] == "Kuruya Çıkarma"]
    sonuc["kurudaki"] = not kuru.empty
    if son_dogum is not None and not sonuc["kurudaki"]:
        sonuc["dim"] = (bugun - son_dogum).days
    kiz = ev[ev["Tür"] == "Kızgınlık"]
    if not kiz.empty:
        sonuc["son_kizginlik"] = kiz["_t"].max()
    tohum = sonrasi[sonrasi["Tür"] == "Tohumlama"]
    sonuc["tohum_sayisi"] = len(tohum)
    if tohum.empty:
        sonuc["durum"] = "Kuruda" if sonuc["kurudaki"] else "Boş"
        return sonuc
    son = tohum.iloc[-1]
    sonuc["son_tohum"] = son["_t"]
    sonuc["boga"] = son["Detay"]
    sonra = ev[ev["_t"] >= son["_t"]]
    if not sonra[sonra["Tür"] == "Düşük"].empty:
        sonuc["durum"] = "Boş"
        return sonuc
    kont = sonra[sonra["Tür"] == "Gebelik Kontrolü"]
    if not kont.empty:
        sk = kont.iloc[-1]
        sonuc["son_kontrol"] = sk["_t"]
        if str(sk["Detay"]).strip().lower().startswith("gebe"):
            sonuc["durum"] = "Gebe"
        else:
            sonuc["durum"] = "Boş"
            return sonuc
    else:
        sonuc["durum"] = "Tohumlandı"
    sonuc["beklenen_dogum"] = son["_t"] + timedelta(days=ayar_al(g, "gebelik_gun"))
    sonuc["kuruya_tarih"] = sonuc["beklenen_dogum"] - timedelta(days=ayar_al(g, "kuruya_once_gun"))
    if sonuc["durum"] == "Gebe" and sonuc["kurudaki"]:
        sonuc["durum"] = "Gebe (kuruda)"
    if son_dogum is not None and sonuc["durum"].startswith("Gebe"):
        sonuc["acik_gun"] = (son["_t"] - son_dogum).days
    return sonuc


def kupe_anahtar(kupe) -> str:
    """Aynı küpenin farklı yazılışlarını eşler: TR390001402074, Tr390001402074 ve 391402074 aynı hayvandır."""
    s = re.sub(r"\s", "", str(kupe or "")).upper()
    m = re.fullmatch(r"(?:TR)?(\d{2})(\d{5,})", s)
    return m[1] + m[2].lstrip("0") if m else s


def tohumlama_sonuclari(ev: pd.DataFrame) -> list[dict]:
    """Hayvanın her tohumlaması ve sonucu (eskiden yeniye). ev: _olaylar_hazirla çıktısı, tek hayvan."""
    th = ev[ev["Tür"] == "Tohumlama"]
    sonuc = []
    for i, (_, e) in enumerate(th.iterrows()):
        sonraki = th.iloc[i + 1]["_t"] if i + 1 < len(th) else None
        ara = ev[(ev["_t"] >= e["_t"]) & ((ev["_t"] < sonraki) if sonraki else True)]
        dogum, dusuk, kont = (ara[ara["Tür"] == x] for x in ("Doğum", "Düşük", "Gebelik Kontrolü"))
        gebe = not kont.empty and str(kont.iloc[-1]["Detay"]).strip().lower().startswith("gebe")
        if not dogum.empty and (dogum.iloc[0]["_t"] - e["_t"]).days >= 200:
            yazi, renk = f"Doğurdu, {tr_tarih(dogum.iloc[0]['_t'])}", "yesil"
        elif not dusuk.empty:
            yazi, renk = f"Düşük yaptı, {tr_tarih(dusuk.iloc[-1]['_t'])}", "kirmizi"
        elif gebe:
            yazi, renk = "Gebe kaldı", "yesil"
        elif not kont.empty or sonraki:
            yazi, renk = "Tutmadı", "kirmizi"
        else:
            yazi, renk = "Kontrol bekliyor", "sari"
        sonuc.append({"tarih": e["_t"], "boga": str(e["Detay"]).strip(), "not": str(e["Not"]).strip(), "sonuc": yazi, "renk": renk})
    return sonuc


def hayvan_tablosu(hayvanlar: pd.DataFrame, olaylar: pd.DataFrame, ayarlar: dict, bugun: date) -> pd.DataFrame:
    """Sürüdeki her hayvan için hesaplanmış durum tablosu."""
    o = _olaylar_hazirla(olaylar)
    satirlar = []
    for _, h in hayvanlar.iterrows():
        ev = o[o["Küpe No"] == h["Küpe No"]]
        r = {"Küpe No": h["Küpe No"], "Sırt No": h["Sırt No"], "Ad": h["Ad"], "Sınıf": h["Sınıf"], "Amaç": h["Amaç"],
             "Grup": h["Grup"], "Cinsiyet": h["Cinsiyet"], "Doğum Tarihi": h["Doğum Tarihi"], "Durum": h["Durum"],
             "Yaş": yas_yazi(h["Doğum Tarihi"], bugun)}
        if h["Sınıf"] in ("İnek", "Düve"):
            u = ureme_durumu(ev, bugun, ayarlar)
            r.update({"Üreme": u["durum"], "Son Doğum": u["son_dogum"], "DIM": u["dim"], "Son Tohumlama": u["son_tohum"],
                      "Beklenen Doğum": u["beklenen_dogum"], "Kuruya Çıkış": u["kuruya_tarih"],
                      "Açık Gün": u["acik_gun"], "Tohum Sayısı": u["tohum_sayisi"], "Boğa/Sperma": u["boga"],
                      "Son Kızgınlık": u["son_kizginlik"], "Kontrol": u["son_kontrol"]})
        sc = sut_cekme_bitis(ev)
        r["Süt Çekme Bitiş"] = sc[0]
        r["Et Çekme Bitiş"] = sc[1]
        satirlar.append(r)
    cols = ["Küpe No", "Sırt No", "Ad", "Sınıf", "Amaç", "Grup", "Cinsiyet", "Doğum Tarihi", "Durum", "Yaş", "Üreme",
            "Son Doğum", "DIM", "Son Tohumlama", "Beklenen Doğum", "Kuruya Çıkış", "Açık Gün", "Tohum Sayısı",
            "Boğa/Sperma", "Son Kızgınlık", "Kontrol", "Süt Çekme Bitiş", "Et Çekme Bitiş"]
    df = pd.DataFrame(satirlar)
    for c in cols:
        if c not in df.columns:
            df[c] = None
    return df[cols]


def sut_cekme_bitis(ev: pd.DataFrame):
    """İlaç/aşı olaylarındaki süt ve et çekme günlerinden (kullanıcının girdiği) en geç bitiş tarihleri."""
    s_son = e_son = None
    if ev.empty:
        return (None, None)
    for _, e in ev[ev["Tür"].isin(["Tedavi", "Aşı", "Parazit"])].iterrows():
        sg = sayi(e["Değer"], 0)
        eg = sayi(e["Değer2"], 0)
        if sg > 0:
            b = e["_t"] + timedelta(days=int(sg))
            s_son = b if s_son is None or b > s_son else s_son
        if eg > 0:
            b = e["_t"] + timedelta(days=int(eg))
            e_son = b if e_son is None or b > e_son else e_son
    return (s_son, e_son)


def ay_ekle(d: date, n: int) -> date:
    """Takvim ayı ekler (31'i olmayan ayda ayın son günü)."""
    y, m = divmod(d.month - 1 + n, 12)
    return date(d.year + y, m + 1, min(d.day, monthrange(d.year + y, m + 1)[1]))


def genc_disiler(tablo: pd.DataFrame, hayvanlar: pd.DataFrame, olaylar: pd.DataFrame, ayarlar: dict, bugun: date) -> pd.DataFrame:
    """Hiç doğurmamış, gebe / tohumlu olmayan dişiler; '_dolum' = tohumlama yaşını doldurduğu gün.
    Sınıfa bakmaz: buzağı yanlışlıkla 'İnek' ya da 'Dana' kaydedilmişse de bulunur."""
    x = tablo[(tablo["Durum"] == "Sürüde") & (tablo["Cinsiyet"] == "Dişi")].copy()
    x["_dt"] = x["Doğum Tarihi"].map(tarih_oku)
    x = x[x["_dt"].notna() & ~x["Üreme"].isin(["Gebe", "Gebe (kuruda)", "Tohumlandı", "Kuruda"])]
    anneler = {kupe_anahtar(k) for k in hayvanlar["Anne Küpe"] if k} | {kupe_anahtar(k) for k in olaylar[olaylar["Tür"] == "Doğum"]["Küpe No"]}
    x = x[~x["Küpe No"].map(kupe_anahtar).isin(anneler)]
    # doğum kaydı girilmemiş yaşlı inekler genç sayılmasın
    x = x[~((x["Sınıf"] == "İnek") & x["_dt"].map(lambda d: (bugun - d).days > 36 * 30.4375).astype(bool))]
    x["_dolum"] = x["_dt"].map(lambda d: ay_ekle(d, ayar_al(ayarlar, "duve_uyari_yas_ay")))
    return x.sort_values("_dt")


def uyarilar(tablo: pd.DataFrame, hayvanlar: pd.DataFrame, olaylar: pd.DataFrame, sut: pd.DataFrame,
             ayarlar: dict, bugun: date, asi_prog: pd.DataFrame | None = None) -> list[dict]:
    """Bugünün işleri: {'kategori','seviye'(kirmizi|sari|yesil),'kupe','ad','mesaj','tarih'}"""
    g = ayarlar
    sirada = tablo[tablo["Durum"] == "Sürüde"]
    U: list[dict] = []

    def ekle(kat, sev, r, mesaj, tarih=None):
        U.append({"kategori": kat, "seviye": sev, "kupe": r["Küpe No"], "ad": _ad(r), "mesaj": mesaj, "tarih": tarih})

    kontrol_gun = ayar_al(g, "gebelik_kontrol_gun")
    kb, ks = ayar_al(g, "tekrar_kizgin_bas"), ayar_al(g, "tekrar_kizgin_son")
    for _, r in sirada[sirada["Sınıf"].isin(["İnek", "Düve"])].iterrows():
        st_, t = r["Üreme"], r["Son Tohumlama"]
        if st_ == "Tohumlandı" and t is not None and not pd.isna(t):
            gun = (bugun - t).days
            if gun >= kontrol_gun:
                ekle("Gebelik kontrolü zamanı", "kirmizi" if gun > kontrol_gun + 14 else "sari", r,
                     f"{gun} gün önce tohumlandı, gebelik kontrolü yapılmadı", t)
            elif kb <= gun <= ks:
                ekle("Tekrar kızgınlık gözle", "sari", r, f"Tohumlamanın {gun}. günü: kızgınlık görülürse kaydet", t)
        bd = r["Beklenen Doğum"]
        if st_ in ("Gebe", "Gebe (kuruda)", "Tohumlandı") and bd is not None and not pd.isna(bd):
            kalan = (bd - bugun).days
            if kalan < -10:
                ekle("Doğum gecikti", "kirmizi", r, f"Beklenen doğum {tr_tarih(bd)}, {-kalan} gün geçti", bd)
            elif kalan <= ayar_al(g, "dogum_uyari_gun"):
                ekle("Doğuma yaklaşıyor", "kirmizi" if kalan <= 3 else "sari", r,
                     (f"{kalan} gün kaldı" if kalan >= 0 else f"{-kalan} gün geçti") + f" ({tr_tarih(bd)})", bd)
        kt = r["Kuruya Çıkış"]
        if st_ in ("Gebe", "Tohumlandı") and kt is not None and not pd.isna(kt):
            kalan = (kt - bugun).days
            if kalan <= ayar_al(g, "kuruya_uyari_gun"):
                ekle("Kuruya çıkarma zamanı", "kirmizi" if kalan < 0 else "sari", r,
                     (f"{kalan} gün kaldı" if kalan >= 0 else f"{-kalan} gün geçti") + f" ({tr_tarih(kt)})"
                     + (" — gebelik henüz doğrulanmadı" if st_ == "Tohumlandı" else ""), kt)
        if st_ == "Boş" and r["Sınıf"] == "İnek":
            sd = r["Son Doğum"]
            if sd is not None and not pd.isna(sd):
                gun = (bugun - sd).days
                if gun >= ayar_al(g, "uzun_bos_gun"):
                    ekle("Uzun süredir boş", "kirmizi", r, f"Doğumdan {gun} gün geçti, gebe değil", sd)
                elif gun >= ayar_al(g, "ilk_tohumlama_gun"):
                    ekle("Tohumlamaya uygun", "yesil", r, f"Doğumdan {gun} gün geçti, tohumlanabilir", sd)
    for _, r in sirada.iterrows():
        sc = r["Süt Çekme Bitiş"]
        if sc is not None and not pd.isna(sc) and sc >= bugun:
            ekle("Süt çekme süresinde — SÜTÜ TANKA VERME", "kirmizi", r, f"{tr_tarih(sc)} tarihine kadar", sc)
        ec = r["Et Çekme Bitiş"]
        if ec is not None and not pd.isna(ec) and ec >= bugun:
            ekle("Et çekme süresinde — KESME / SATMA", "sari", r, f"{tr_tarih(ec)} tarihine kadar", ec)
    sk = ayar_al(g, "sutten_kesim_gun")
    o = _olaylar_hazirla(olaylar)
    # düve: son tartım, olgun ağırlığın belirlenen yüzdesine ulaştıysa tohumlamaya hazır
    olgun = ayar_al(g, "olgun_agirlik_kg")
    if olgun > 0:
        hedef = olgun * ayar_al(g, "duve_tohumlama_yuzde") / 100.0
        for _, r in sirada[(sirada["Sınıf"] == "Düve") & (sirada["Üreme"] == "Boş")].iterrows():
            t = o[(o["Küpe No"] == r["Küpe No"]) & (o["Tür"] == "Tartım")].sort_values("_t")
            if t.empty:
                continue
            kg = sayi(t.iloc[-1]["Değer"], 0)
            if kg >= hedef > 0:
                ekle("Düve tohumlamaya hazır", "yesil", r,
                     f"Son tartım {kg:.0f} kg (hedef {hedef:.0f} kg = olgun ağırlığın %{ayar_al(g, 'duve_tohumlama_yuzde')}'i)", t.iloc[-1]["_t"])
    # doğumdan 90 gün: kızgınlık ya da tohumlama girilmemişse uyar (girilmişse uyarma)
    kz_gun = ayar_al(g, "dogum_sonrasi_kizginlik_gun")
    for _, r in sirada[sirada["Sınıf"] == "İnek"].iterrows():
        sd = r["Son Doğum"]
        if sd is None or pd.isna(sd) or (bugun - sd).days < kz_gun:
            continue
        ev = o[(o["Küpe No"] == r["Küpe No"]) & o["Tür"].isin(["Kızgınlık", "Tohumlama"]) & (o["_t"] >= sd)]
        if ev.empty:
            ekle("Doğumdan sonra kızgınlık görülmedi", "kirmizi", r,
                 f"Doğum {tr_tarih(sd)}, {(bugun - sd).days} gün geçti; kızgınlık / tohumlama kaydı yok", sd)
    # 14 ay kuralları (ay sayısı Ayarlar'dan değişir)
    ay_gun = 30.4375
    esik_dogum = round(ayar_al(g, "dogum_arasi_uyari_ay") * ay_gun)
    for _, r in sirada[(sirada["Sınıf"] == "İnek") & (sirada["Üreme"] == "Boş")].iterrows():
        sd = r["Son Doğum"]
        if sd is not None and not pd.isna(sd) and (bugun - sd).days >= esik_dogum:
            ekle("Doğumdan 14 ay geçti, gebe değil", "kirmizi", r,
                 f"Son doğum {tr_tarih(sd)} ({(bugun - sd).days // 30} ay önce); tohumlama / veteriner kontrolü gerekli", sd)
    yas_ay = ayar_al(g, "duve_uyari_yas_ay")
    for _, r in genc_disiler(tablo, hayvanlar, olaylar, g, bugun).iterrows():
        if r["_dolum"] <= bugun:
            ekle(f"{yas_ay} ayını doldurdu: tohumlama yapılabilir", "sari", r,
                 f"Doğum {tr_tarih(r['_dt'])}. {yas_ay} ayını {tr_tarih(r['_dolum'])} günü doldurdu, tohumlama yapılabilir.", r["_dolum"])
    kesilenler = set(o[o["Tür"] == "Sütten Kesim"]["Küpe No"])
    for _, r in sirada[sirada["Sınıf"] == "Buzağı"].iterrows():
        gun = yas_gun(r["Doğum Tarihi"], bugun)
        if gun is not None and gun >= sk and r["Küpe No"] not in kesilenler:
            ekle("Sütten kesim zamanı", "sari", r, f"{gun} günlük", tarih_oku(r["Doğum Tarihi"]))
    # süt düşüşü
    if not sut.empty:
        s = sut.copy()
        s["_t"] = s["Tarih"].map(tarih_oku)
        s["_v"] = s["Toplam"].map(sayi)
        s = s[s["_t"].notna() & (s["Küpe No"].str.strip() != "")]
        oran = ayar_al(g, "sut_dusus_yuzde") / 100.0
        for kupe, gr in s.groupby("Küpe No"):
            son3 = gr[gr["_t"] > bugun - timedelta(days=3)]["_v"]
            onc = gr[(gr["_t"] <= bugun - timedelta(days=3)) & (gr["_t"] > bugun - timedelta(days=17))]["_v"]
            if len(son3) >= 2 and len(onc) >= 5 and onc.mean() > 0 and son3.mean() < onc.mean() * oran:
                satir = tablo[tablo["Küpe No"] == kupe]
                if not satir.empty and satir.iloc[0]["Durum"] == "Sürüde":
                    ekle("Süt düşüşü", "sari", satir.iloc[0],
                         f"Son 3 gün ort. {son3.mean():.1f} lt, önceki 2 hafta ort. {onc.mean():.1f} lt")
    # aşı programı
    if asi_prog is not None and not asi_prog.empty:
        for _, p in asi_prog.iterrows():
            tekrar = int(sayi(p["Tekrar (gün)"], 0))
            ilk = int(sayi(p["İlk Uygulama (gün)"], 0))
            kimler = p["Kimlere"]
            for _, r in sirada.iterrows():
                if kimler not in ("Hepsi", "") and r["Sınıf"] != kimler:
                    continue
                ev = o[(o["Küpe No"] == r["Küpe No"]) & (o["Tür"] == "Aşı") & (o["Detay"] == p["Ad"])]
                if not ev.empty:
                    if tekrar <= 0:
                        continue
                    sonraki = ev["_t"].max() + timedelta(days=tekrar)
                elif ilk > 0 and r["Doğum Tarihi"] and tarih_oku(r["Doğum Tarihi"]):
                    sonraki = tarih_oku(r["Doğum Tarihi"]) + timedelta(days=ilk)
                elif ilk == 0 and tekrar > 0:
                    sonraki = bugun
                else:
                    continue
                kalan = (sonraki - bugun).days
                if kalan <= 7:
                    ekle(f"Aşı / bakım: {p['Ad']}", "kirmizi" if kalan < 0 else "sari", r,
                         (f"{kalan} gün kaldı" if kalan >= 0 else f"{-kalan} gün gecikti") + f" ({tr_tarih(sonraki)})", sonraki)
    sira = {"kirmizi": 0, "sari": 1, "yesil": 2}
    U.sort(key=lambda u: (sira[u["seviye"]], u["kategori"], str(u["kupe"])))
    return U


def _ad(r) -> str:
    ad = str(r.get("Ad", "") or "").strip()
    sirt = str(r.get("Sırt No", "") or "").strip()
    return " · ".join(x for x in (sirt, ad) if x)


def gostergeler(tablo: pd.DataFrame, olaylar: pd.DataFrame, hayvanlar: pd.DataFrame, sut: pd.DataFrame,
                bugun: date) -> dict:
    """Süt sığırcılığı göstergeleri (KPI)."""
    k: dict = {}
    sirada = tablo[tablo["Durum"] == "Sürüde"]
    inek = sirada[sirada["Sınıf"] == "İnek"]
    k["inek"] = len(inek)
    k["duve"] = int((sirada["Sınıf"] == "Düve").sum())
    k["buzagi"] = int((sirada["Sınıf"] == "Buzağı").sum())
    k["boga"] = int((sirada["Sınıf"] == "Boğa").sum())
    k["besi"] = int((sirada["Sınıf"] == "Dana / Tosun (besi)").sum())
    k["toplam"] = len(sirada)
    k["sagmal"] = int(((inek["Üreme"] != "Kuruda") & (inek["Üreme"] != "Gebe (kuruda)")).sum()) if len(inek) else 0
    k["kuru"] = k["inek"] - k["sagmal"]
    k["gebe"] = int(inek["Üreme"].isin(["Gebe", "Gebe (kuruda)"]).sum()) if len(inek) else 0
    k["gebe_orani"] = (100.0 * k["gebe"] / k["inek"]) if k["inek"] else None
    # doğum aralığı: ardışık doğumlar
    o = _olaylar_hazirla(olaylar)
    d = o[o["Tür"] == "Doğum"]
    araliklar = []
    for _, gr in d.groupby("Küpe No"):
        ts = sorted(gr["_t"])
        araliklar += [(b - a).days for a, b in zip(ts, ts[1:]) if (b - a).days > 200]
    k["dogum_araligi"] = sum(araliklar) / len(araliklar) if araliklar else None
    acik = inek["Açık Gün"].dropna() if len(inek) else pd.Series(dtype=float)
    k["acik_gun"] = float(acik.mean()) if len(acik) else None
    # gebelik başına tohumlama sayısı (gebe olanlar)
    ts = inek[inek["Üreme"].isin(["Gebe", "Gebe (kuruda)"])]["Tohum Sayısı"].dropna() if len(inek) else pd.Series(dtype=float)
    k["tohum_gebelik"] = float(ts.mean()) if len(ts) else None
    dim = inek["DIM"].dropna() if len(inek) else pd.Series(dtype=float)
    k["ort_dim"] = float(dim.mean()) if len(dim) else None
    # son 12 ay: çıkışlar
    cikis = hayvanlar[hayvanlar["Durum"] != "Sürüde"].copy()
    cikis["_c"] = cikis["Çıkış Tarihi"].map(tarih_oku)
    son12 = cikis[cikis["_c"].notna() & (cikis["_c"] >= bugun - timedelta(days=365))]
    ik = son12[son12["Sınıf"] == "İnek"]
    k["reform_orani"] = (100.0 * len(ik) / max(k["inek"], 1)) if k["inek"] else None
    d12 = d[d["_t"] >= bugun - timedelta(days=365)]
    k["dogum_12ay"] = len(d12)
    olu_buz = son12[(son12["Sınıf"] == "Buzağı") & (son12["Çıkış Nedeni"] == "Öldü")]
    k["buzagi_olum"] = (100.0 * len(olu_buz) / max(len(d12), 1)) if len(d12) else None
    # süt
    if not sut.empty:
        s = sut.copy()
        s["_t"] = s["Tarih"].map(tarih_oku)
        s["_v"] = s["Toplam"].map(sayi)
        s = s[s["_t"].notna() & (s["Küpe No"].str.strip() != "")]
        son7 = s[s["_t"] > bugun - timedelta(days=7)]
        gunluk = son7.groupby("_t")["_v"].sum()
        k["gunluk_sut"] = float(gunluk.mean()) if len(gunluk) else None
        k["inek_basi_sut"] = float(son7.groupby("Küpe No")["_v"].mean().mean()) if len(son7) else None
    else:
        k["gunluk_sut"] = k["inek_basi_sut"] = None
    return k
