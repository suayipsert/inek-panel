"""Veri katmanı: Google Sheets (canlı) ya da yerel CSV (deneme). Tüm değerler metin olarak tutulur."""
from __future__ import annotations

import os
import time
import uuid
from datetime import datetime

import pandas as pd

# sekme adı -> sütunlar
ONBELLEK_SN = 600  # okunan sekmeler bu kadar saniye hafızada tutulur; yazınca ilgili sekme hemen yenilenir

SEKMELER = {
    "Hayvanlar": ["Küpe No", "Sırt No", "Ad", "Sınıf", "Amaç", "Irk", "Cinsiyet", "Doğum Tarihi",
                  "Doğum Ağırlığı", "Anne Küpe", "Baba / Sperma", "Grup", "Giriş Tarihi", "Giriş Şekli",
                  "Durum", "Çıkış Tarihi", "Çıkış Nedeni", "Çıkış Notu", "Not"],
    "Olaylar": ["ID", "Tarih", "Küpe No", "Tür", "Detay", "Değer", "Değer2", "Not", "Kullanıcı", "Kayıt Zamanı"],
    "Süt": ["ID", "Tarih", "Küpe No", "Sabah", "Öğle", "Akşam", "Toplam", "Kullanıcı"],
    "Tank": ["ID", "Tarih", "Litre", "Fiyat (TL/lt)", "SHS (bin/ml)", "Not", "Kullanıcı"],
    "Yem": ["ID", "Tarih", "Yem", "Tür", "Miktar", "Birim", "Tutar", "Not", "Kullanıcı"],
    "Rasyon": ["ID", "Grup", "Yem", "Kg / Baş / Gün"],
    "Tarla Masrafları": ["ID", "Tarih", "Kalem", "Açıklama", "Miktar", "Birim", "Tutar", "Tedarikçi", "Not", "Kullanıcı"],
    "İlaçlar": ["ID", "Ad", "Tür", "Süt Çekme (gün)", "Et Çekme (gün)", "Not"],
    "Aşı Programı": ["ID", "Ad", "Kimlere", "Tekrar (gün)", "İlk Uygulama (gün)", "Not"],
    "Ayarlar": ["Anahtar", "Değer"],
    "Kullanıcılar": ["Kullanıcı", "Ad", "Tuz", "Özet", "Değiştirmeli", "Rol"],
}


def yeni_id() -> str:
    return uuid.uuid4().hex[:10]


def simdi() -> str:
    from zoneinfo import ZoneInfo
    return datetime.now(ZoneInfo("Europe/Istanbul")).strftime("%Y-%m-%d %H:%M")


class _Taban:
    def __init__(self):
        self._onbellek: dict[str, tuple[float, pd.DataFrame]] = {}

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
