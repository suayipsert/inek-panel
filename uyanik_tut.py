"""Streamlit uygulamasını uyanık tutar: siteyi gerçek bir tarayıcıyla açar,
uyku ekranı çıkarsa "Yes, get this app back up!" düğmesine basar."""
import os
import sys
import time
from playwright.sync_api import sync_playwright

# Panel adresleri APP_URL gizli ayarından gelir (virgülle ayrılmış); yoksa üç çiftlik paneli.
URLLER = [u.strip() for u in (os.environ.get("APP_URL") or "https://ozen-ciftligi.streamlit.app/,https://tezel-ciftligi.streamlit.app/,https://daban-ciftligi.streamlit.app/").split(",") if u.strip()]
BEKLE_SN = int(os.environ.get("BEKLE_SN", "45"))


def uyandir(p, URL) -> None:
        tarayici = p.chromium.launch()
        sayfa = tarayici.new_page()
        print("Panel:", URLLER.index(URL) + 1)
        sayfa.goto(URL, wait_until="domcontentloaded", timeout=90_000)
        time.sleep(8)
        uyandirildi = False
        for etiket in ("get this app back up", "Yes, get this app back up"):
            dugme = sayfa.get_by_role("button", name=etiket, exact=False)
            if dugme.count() > 0:
                dugme.first.click()
                uyandirildi = True
                print("Uyku ekranı vardı, uyandırma düğmesine basıldı.")
                break
        if not uyandirildi:
            print("Uygulama zaten uyanıktı.")
        # websocket bağlantısı kurulsun ve ziyaret sayılsın diye açık tut
        time.sleep(BEKLE_SN)
        print("Sayfa başlığı:", sayfa.title())
        tarayici.close()


def main() -> int:
    hata = 0
    with sync_playwright() as p:
        for url in URLLER:
            try:
                uyandir(p, url)
            except Exception as exc:  # noqa: BLE001  — biri hata verirse diğeri yine denensin
                print("HATA:", URLLER.index(url) + 1, type(exc).__name__)
                hata = 1
    return hata


if __name__ == "__main__":
    sys.exit(main())
