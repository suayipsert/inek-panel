"""Boğa karneleri: pasaportta yazan boğa adı / kulak numarasından eşleşir.
Veriler Semex'in yayımladığı boğa sayfasından (ABD/Kanada ortak değerlendirmesi) alınmıştır; değerler her değerlendirmede değişir."""
import re

KARNELER = [
    {
        "anahtar": ["SANDYVALLEYPUZZLER", "3209481555", "0200HO12372"],
        "ad": "SANDY-VALLEY PUZZLER-ET",
        "tip": "Sütçü (Holstein) · süt boğası, etçi değil",
        "ulke": "ABD (Sandy-Valley, damızlık çiftliği) · tohum dağıtımı: Semex",
        "kimlik": "Tescil HO840M3209481555 · NAAB/AI kodu 0200HO12372 · Doğum 11.02.2021",
        "pedigri": "Baba: Siemers Rengd Parfect-ET · Anne tarafı dede: Pine-Tree CW Legacy-ET · Büyük dede: Blumenfeld Jedi Resolve",
        "ozet": [
            ("Toplam indeks (GTPI)", "2915", "Üst düzey genetik değer"),
            ("Net kâr (NM$)", "359", "Kızlarından yaşam boyu ek kâr tahmini (ABD $)"),
            ("Süt (PTA)", "−522 lb (≈ −237 kg)", "Süt MİKTARI düşük, miktardan çok bileşen verir"),
            ("Yağ / Protein", "+39 lb / +8 lb  (%+0,23 / %+0,10)", "Yağ ve protein oranı yüksek"),
            ("Kızların ort. verimi", "26.007 lb süt (≈ 11.800 kg)", "ABD sürülerinde 305 gün; bizdeki verim farklı olur"),
            ("Kızların döllenmesi (DPR)", "+1,8", "Pozitif: kızlar daha kolay gebe kalır"),
            ("Verimli ömür (PL)", "+3,7", "Kızlar sürüde daha uzun kalır"),
            ("Somatik hücre (SCS)", "2,77", "Mastit riski düşük sayılır"),
            ("Kolay doğum (baba)", "%1,6", "Düşük = buzağılama kolaylığı iyi"),
            ("Bağışıklık", "109", "Hastalığa dayanıklılık yüksek"),
            ("Meme bileşik", "+0,99", "Memeler iyi (ön bağlantı +1,80, meme derinliği +1,82)"),
            ("Ayak-bacak bileşik", "+1,04", "Arka bacak arkadan görünüş +1,54 (düzgün)"),
            ("Süt tipi genler", "Beta kazein A2A2 · Kappa AB", "A2 süt avantajı; kappa AB peynir verimi için iyi"),
        ],
        "guclu": [
            "Yağ ve protein oranı yüksek: süt tanka gidiyorsa süt fiyatı (yağ/protein primi) için avantaj",
            "Kızlarda döllenme, ömür ve bağışıklık iyi: az hastalık, uzun sürüde kalma",
            "Meme yapısı ve ayak-bacak güçlü, meme başı kısa: makineyle sağıma uygun",
            "Doğum kolaylığı iyi: düvelere uygun",
            "A2A2: A2 süt pazarına uygun",
        ],
        "dikkat": [
            "Süt miktarı (PTA −522 lb) düşük: kızlardan en yüksek litre beklenmemeli",
            "Boy ve gövde derinliği küçük (boy −0,81, gövde derinliği −1,39): iri çerçeveli inek beklemeyin",
            "Bu değerler ABD koşullarında hesaplandı; Türkiye'deki bakım ve yemleme ile sonuç farklı çıkabilir",
        ],
        "kaynak": "Semex, boğa sayfası 0200HO12372 (GTPI 2915; bu belgenin tarihi doğrulanamadı, Nisan 2026 tarihli belgede GTPI 2835 yazıyor)",
    },
]


def _norm(s: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", str(s).upper().replace("İ", "I").replace("Ş", "S").replace("Ğ", "G")
                  .replace("Ü", "U").replace("Ö", "O").replace("Ç", "C"))


def bul(metin: str):
    """Tohumlama kaydındaki boğa yazısından karneyi bulur; bulamazsa None."""
    n = _norm(metin)
    if not n:
        return None
    for k in KARNELER:
        if any(a in n for a in k["anahtar"]):
            return k
    return None
