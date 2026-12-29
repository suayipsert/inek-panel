"""Panelleri uyanık tutar: siteyi gerçek tarayıcıyla açar, uyku ekranı çıkarsa uyandırır.
Panelin giriş ekranını gerçekten görmeden "tamam" demez; göremezse iş kırmızı biter (GitHub e-posta atar)."""
import os
import sys
import time
from playwright.sync_api import sync_playwright

URLLER = [u.strip() for u in (os.environ.get("APP_URL") or "https://ozen-ciftligi.streamlit.app/,https://tezel-ciftligi.streamlit.app/").split(",") if u.strip()]


def giris_gorundu(sayfa) -> bool:
    return any(f.locator("input[type=password]").count() > 0 for f in sayfa.frames)


def uyandir(p, url: str) -> bool:
    tarayici = p.chromium.launch()
    try:
        sayfa = tarayici.new_page()
        sayfa.goto(url, wait_until="domcontentloaded", timeout=90_000)
        son = time.time() + 240
        while time.time() < son:
            time.sleep(4)
            dugme = sayfa.get_by_role("button", name="get this app back up", exact=False)
            if dugme.count() > 0:
                print("  uykudaydı, uyandırılıyor")
                dugme.first.click()
                time.sleep(20)
            elif giris_gorundu(sayfa):
                time.sleep(15)  # ziyaret sayılsın
                return True
        print("  giriş ekranı görünmedi; başlık:", sayfa.title())
        return False
    finally:
        tarayici.close()


def main() -> int:
    hata = 0
    with sync_playwright() as p:
        for url in URLLER:
            print(url)
            for deneme in (1, 2):
                try:
                    if uyandir(p, url):
                        print("  AÇIK, giriş ekranı görüldü")
                        break
                except Exception as exc:  # noqa: BLE001  (biri hata verirse diğeri yine denensin)
                    print("  HATA:", type(exc).__name__)
            else:
                hata = 1
    return hata


if __name__ == "__main__":
    sys.exit(main())
