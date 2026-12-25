"""Veri katmanı: Google Sheets (canlı) ya da yerel CSV (deneme). Tüm değerler metin olarak tutulur."""
from __future__ import annotations

import base64
import os
import time
import uuid
from datetime import datetime

import pandas as pd

# sekme adı -> sütunlar
ONBELLEK_SN = 600  # okunan sekmeler bu kadar saniye hafızada tutulur; yazınca ilgili sekme hemen yenilenir

SURUM = str(os.path.getmtime(__file__))  # dosya her güncellendiğinde değişir

FOTO_SEKME = "Fotoğraflar"
FOTO_PARCA = 45000        # bir Sheets hücresine en çok 50.000 karakter sığar
FOTO_PARCA_SAYISI = 4     # en çok ~135 KB'lık fotoğraf
FOTO_SUTUN = ["Küpe No", "Tarih"] + [f"Parça {i}" for i in range(1, FOTO_PARCA_SAYISI + 1)]

SEKMELER = {
    "Hayvanlar": ["Küpe No", "Sırt No", "Ad", "Sınıf", "Amaç", "Irk", "Cinsiyet", "Doğum Tarihi",
                  "Doğum Ağırlığı", "Anne Küpe", "Baba / Sperma", "Grup", "Giriş Tarihi", "Giriş Şekli",
                  "Durum", "Çıkış Tarihi", "Çıkış Nedeni", "Çıkış Notu", "Not"],
    "Olaylar": ["ID", "Tarih", "Küpe No", "Tür", "Detay", "Değer", "Değer2", "Not", "Kullanıcı", "Kayıt Zamanı"],
    "Süt": ["ID", "Tarih", "Küpe No", "Sabah", "Öğle", "Akşam", "Toplam", "Kullanıcı"],
    "Aylık Süt": ["Ay", "Süt (kg)", "Satış Fiyatı (TL/kg)", "Alınan Para (TL)", "Not", "Kullanıcı"],
    "Tank": ["ID", "Tarih", "Litre", "Fiyat (TL/lt)", "SHS (bin/ml)", "Not", "Kullanıcı"],
    "Yem": ["ID", "Tarih", "Yem", "Tür", "Miktar", "Birim", "Tutar", "Not", "Kullanıcı"],
    "Rasyon": ["ID", "Grup", "Yem", "Kg / Baş / Gün"],
    "Tarla Masrafları": ["ID", "Tarih", "Kalem", "Açıklama", "Miktar", "Birim", "Tutar", "Tedarikçi", "Not", "Kullanıcı"],
    "İlaçlar": ["ID", "Ad", "Tür", "Süt Çekme (gün)", "Et Çekme (gün)", "Not"],
    "Aşı Programı": ["ID", "Ad", "Kimlere", "Tekrar (gün)", "İlk Uygulama (gün)", "Not"],
    "Ayarlar": ["Anahtar", "Değer"],
    "Kullanıcılar": ["Kullanıcı", "Ad", "Tuz", "Özet", "Değiştirmeli", "Rol", "E-posta"],
}


def yeni_id() -> str:
    return uuid.uuid4().hex[:10]


def simdi() -> str:
    from zoneinfo import ZoneInfo
    return datetime.now(ZoneInfo("Europe/Istanbul")).strftime("%Y-%m-%d %H:%M")


def _foto_es(kupe: str, liste: list[str]) -> str | None:
    """Küpe sonradan düzeltilmişse fotoğraf eski yazılışla durur; aynı küpenin öteki yazılışını bulur."""
    from logic import kupe_anahtar
    ana, _, ek = kupe.partition("#")
    return next((x for x in liste if x.partition("#")[2] == ek and kupe_anahtar(x.partition("#")[0]) == kupe_anahtar(ana)), None)


class _Taban:
    def __init__(self):
        self._onbellek: dict[str, tuple[float, pd.DataFrame]] = {}
        self._foto_onbellek: dict[str, tuple[float, bytes | None]] = {}

    # alt sınıflar uygular
    def _oku_ham(self, sekme: str) -> list[list[str]]: raise NotImplementedError
    def _ekle_ham(self, sekme: str, satirlar: list[list[str]]) -> None: raise NotImplementedError
    def _hepsini_yaz(self, sekme: str, df: pd.DataFrame) -> None: raise NotImplementedError
    def _sekme_hazirla(self, sekme: str) -> None: raise NotImplementedError

    def hazirla(self) -> None:
        for s in SEKMELER:
            self._sekme_hazirla(s)

    def _df_yap(self, sekme: str, ham: list[list[str]]) -> pd.DataFrame:
        cols = SEKMELER[sekme]
        satirlar = [r + [""] * (len(cols) - len(r)) for r in ham[1:] if any(str(x).strip() for x in r)]
        df = pd.DataFrame([r[: len(cols)] for r in satirlar], columns=cols, dtype=str).fillna("")
        self._onbellek[sekme] = (time.time(), df)
        return df

    def _taze_mi(self, sekme: str) -> bool:
        t = self._onbellek.get(sekme)
        return bool(t) and time.time() - t[0] < ONBELLEK_SN

    def _oku_coklu(self, sekmeler: list[str]) -> dict:
        return {s: self._oku_ham(s) for s in sekmeler}

    def on_yukle(self, sekmeler: list[str]) -> None:
        """Eskimiş sekmeleri tek seferde okur (Sheets'te tek istek); olmazsa sekme sekme okunur."""
        eski = [s for s in sekmeler if not self._taze_mi(s)]
        if len(eski) < 2:
            return
        try:
            for s, ham in self._oku_coklu(eski).items():
                self._df_yap(s, ham)
        except Exception:  # noqa: BLE001  — toplu okuma olmazsa normal okuma devreye girer
            pass

    def oku(self, sekme: str, taze: bool = False) -> pd.DataFrame:
        if not taze and self._taze_mi(sekme):
            return self._onbellek[sekme][1].copy()
        return self._df_yap(sekme, self._oku_ham(sekme)).copy()

    def ekle(self, sekme: str, kayitlar: list[dict]) -> None:
        cols = SEKMELER[sekme]
        self._ekle_ham(sekme, [[str(k.get(c, "")) for c in cols] for k in kayitlar])
        self._onbellek.pop(sekme, None)

    def guncelle(self, sekme: str, anahtar_sutun: str, anahtar: str, degerler: dict) -> bool:
        df = self.oku(sekme, taze=True)
        m = df[anahtar_sutun] == str(anahtar)
        if not m.any():
            return False
        for k, v in degerler.items():
            df.loc[m, k] = str(v)
        self._hepsini_yaz(sekme, df)
        self._onbellek.pop(sekme, None)
        return True

    def sil(self, sekme: str, anahtar_sutun: str, anahtar: str) -> bool:
        df = self.oku(sekme, taze=True)
        m = df[anahtar_sutun] == str(anahtar)
        if not m.any():
            return False
        self._hepsini_yaz(sekme, df[~m])
        self._onbellek.pop(sekme, None)
        return True

    def degistir_hepsi(self, sekme: str, df: pd.DataFrame) -> None:
        self._hepsini_yaz(sekme, df.astype(str))
        self._onbellek.pop(sekme, None)

    # ---- hayvan fotoğrafları (küçültülmüş JPEG; diğer sekmelerden ayrı tutulur, topluca okunmaz)
    def _foto_ham_oku(self, kupe: str) -> str | None: raise NotImplementedError
    def _foto_ham_yaz(self, kupe: str, b64: str) -> None: raise NotImplementedError

    def foto_oku(self, kupe: str) -> bytes | None:
        t = self._foto_onbellek.get(kupe)
        if t and time.time() - t[0] < ONBELLEK_SN:
            return t[1]
        b64 = self._foto_ham_oku(kupe)
        veri = base64.b64decode(b64) if b64 else None
        self._foto_onbellek[kupe] = (time.time(), veri)
        return veri

    def foto_yaz(self, kupe: str, jpeg: bytes) -> None:
        b64 = base64.b64encode(jpeg).decode("ascii")
        if len(b64) > FOTO_PARCA * FOTO_PARCA_SAYISI:
            raise ValueError("Fotoğraf çok büyük")
        self._foto_ham_yaz(kupe, b64)
        self._foto_onbellek.pop(kupe, None)


class YerelDepo(_Taban):
    def __init__(self, klasor: str):
        super().__init__()
        self.klasor = klasor
        os.makedirs(klasor, exist_ok=True)

    def _yol(self, s): return os.path.join(self.klasor, s.replace(" ", "_") + ".csv")

    def _sekme_hazirla(self, s):
        if not os.path.exists(self._yol(s)):
            pd.DataFrame(columns=SEKMELER[s]).to_csv(self._yol(s), index=False)

    def _oku_ham(self, s):
        df = pd.read_csv(self._yol(s), dtype=str).fillna("")
        return [list(df.columns)] + df.values.tolist()

    def _ekle_ham(self, s, satirlar):
        df = pd.read_csv(self._yol(s), dtype=str).fillna("")
        yeni = pd.DataFrame(satirlar, columns=SEKMELER[s])
        pd.concat([df, yeni], ignore_index=True).to_csv(self._yol(s), index=False)

    def _hepsini_yaz(self, s, df):
        df.to_csv(self._yol(s), index=False)

    def _foto_yol(self, kupe):
        guvenli = "".join(c if c.isalnum() else "_" for c in kupe)
        klasor = os.path.join(self.klasor, "fotograflar")
        os.makedirs(klasor, exist_ok=True)
        return os.path.join(klasor, guvenli + ".b64")

    def _foto_ham_oku(self, kupe):
        y = self._foto_yol(kupe)
        if not os.path.exists(y):
            klasor = os.path.dirname(y)
            es = _foto_es(kupe, [f[:-4].replace("_", "#") for f in os.listdir(klasor)])
            y = self._foto_yol(es) if es else y
        return open(y).read() if os.path.exists(y) else None

    def _foto_ham_yaz(self, kupe, b64):
        open(self._foto_yol(kupe), "w").write(b64)


class SheetsDepo(_Taban):
    def __init__(self, istemci, dosya_id: str):
        super().__init__()
        self.sh = istemci.open_by_key(dosya_id)
        self._ws: dict = {}

    def _sayfa(self, s):
        if s not in self._ws:
            self._ws[s] = self.sh.worksheet(s)
        return self._ws[s]

    def _sekme_hazirla(self, s):
        import gspread
        cols = SEKMELER[s]
        try:
            ws = self.sh.worksheet(s)
        except gspread.exceptions.WorksheetNotFound:
            ws = self.sh.add_worksheet(title=s, rows=500, cols=max(len(cols), 8))
            ws.update(range_name="A1", values=[cols], value_input_option="RAW")
            ws.freeze(rows=1)
        else:
            ilk = ws.row_values(1)
            if ilk[: len(cols)] != cols:
                ws.update(range_name="A1", values=[cols], value_input_option="RAW")
        self._ws[s] = ws

    def _oku_ham(self, s):
        return self._sayfa(s).get_all_values()

    def _oku_coklu(self, sekmeler):
        yanit = self.sh.values_batch_get([f"'{s}'" for s in sekmeler])
        sonuc = {}
        for s, vr in zip(sekmeler, yanit.get("valueRanges", [])):
            sonuc[s] = vr.get("values", [])
        if len(sonuc) != len(sekmeler):
            raise RuntimeError("toplu okuma eksik")
        return sonuc

    def _ekle_ham(self, s, satirlar):
        if satirlar:
            self._sayfa(s).append_rows(satirlar, value_input_option="RAW")

    def _hepsini_yaz(self, s, df):
        ws = self._sayfa(s)
        cols = SEKMELER[s]
        ws.clear()
        ws.update(range_name="A1", values=[cols] + df[cols].values.tolist(), value_input_option="RAW")
        ws.freeze(rows=1)

    def _foto_sayfa(self):
        if "_foto" not in self._ws:
            import gspread
            try:
                ws = self.sh.worksheet(FOTO_SEKME)
            except gspread.exceptions.WorksheetNotFound:
                ws = self.sh.add_worksheet(title=FOTO_SEKME, rows=300, cols=len(FOTO_SUTUN))
                ws.update(range_name="A1", values=[FOTO_SUTUN], value_input_option="RAW")
                ws.freeze(rows=1)
            self._ws["_foto"] = ws
        return self._ws["_foto"]

    def _foto_satir(self, kupe):
        """Küpe no'nun satır numarası (yoksa None); yalnız A sütunu okunur."""
        kupeler = self._foto_sayfa().col_values(1)
        return kupeler.index(kupe) + 1 if kupe in kupeler[1:] else None

    def _foto_ham_oku(self, kupe):
        try:
            kupeler = self._foto_sayfa().col_values(1)[1:]
            es = kupe if kupe in kupeler else _foto_es(kupe, kupeler)
            if not es:
                return None
            satir = kupeler.index(es) + 2
            v = self._foto_sayfa().row_values(satir)
            return "".join(v[2:]) or None
        except Exception:  # noqa: BLE001  — fotoğraf okunamazsa kart yine açılsın
            return None

    def _foto_ham_yaz(self, kupe, b64):
        ws = self._foto_sayfa()
        parcalar = [b64[i:i + FOTO_PARCA] for i in range(0, len(b64), FOTO_PARCA)]
        parcalar += [""] * (FOTO_PARCA_SAYISI - len(parcalar))
        satir = [kupe, simdi()] + parcalar
        no = self._foto_satir(kupe)
        if no:
            ws.update(range_name=f"A{no}", values=[satir], value_input_option="RAW")
        else:
            ws.append_rows([satir], value_input_option="RAW")
