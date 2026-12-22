"""Suni tohumlama belgesi (pasaport) fotoğrafından/ekran görüntüsünden alanları okur (OCR)."""
import io
import re
import shutil
from datetime import date

ALANLAR = ["Boğa Adı", "Boğa Kulak No", "Boğa Irkı", "İnek Kulak No", "Tohumlama Tarihi", "Belge No", "Teknisyen"]


def mevcut() -> bool:
    return shutil.which("tesseract") is not None


def _sade(s: str) -> str:
    for a, b in (("İ", "I"), ("ı", "i"), ("Ş", "S"), ("ş", "s"), ("Ğ", "G"), ("ğ", "g"), ("Ü", "U"), ("ü", "u"), ("Ö", "O"), ("ö", "o"), ("Ç", "C"), ("ç", "c")):
        s = s.replace(a, b)
    return s


def _temizle(ad: str) -> str:
    """Sondaki OCR artıklarını (1-2 harfli parçalar, işaretler) atar."""
    p = ad.upper().replace("§", " ").split()
    while p and not re.fullmatch(r"[A-Z][A-Z0-9\-']{2,}", p[-1]):
        p.pop()
    return " ".join(p)


def ocr_metin(ham: bytes, dil: str = "eng") -> str:
    import pytesseract
    from PIL import Image, ImageOps
    im = ImageOps.exif_transpose(Image.open(io.BytesIO(ham))).convert("L")
    im.thumbnail((2600, 2600))
    im = ImageOps.autocontrast(im)
    try:
        return pytesseract.image_to_string(im, lang=dil, config="--psm 6")
    except pytesseract.TesseractError:  # istenen dil paketi yoksa İngilizce ile dene
        return pytesseract.image_to_string(im, lang="eng", config="--psm 6")


def ayikla(metin: str) -> dict:
    """OCR metninden alanları çıkarır; bulunamayan alan sonuçta yer almaz."""
    sonuc: dict = {}
    for satir in _sade(metin).splitlines():
        s = re.sub(r"[|_\[\]{}]+", " ", satir).strip()
        if not s:
            continue
        kucuk = s.lower()
        deger = lambda etiket: re.sub(r"^\W+|\W+$", "", re.split(etiket, s, maxsplit=1, flags=re.I)[-1]).strip()
        if re.search(r"boga\s*kulak", kucuk):
            m = re.search(r"\b([A-Z]{2}\s?\d{8,12})\b", s.upper())
            if m:
                sonuc["Boğa Kulak No"] = m.group(1).replace(" ", "")
        elif re.search(r"boga\s*ir", kucuk):
            sonuc["Boğa Irkı"] = deger(r"boga\s*ir\w*").upper()
        elif re.search(r"boga\s*ad", kucuk):
            sonuc["Boğa Adı"] = _temizle(deger(r"boga\s*ad\w*"))
        elif re.search(r"suni.*tarih|toh.*tarih", kucuk):
            m = re.search(r"(\d{1,2})[-./](\d{1,2})[-./](\d{4})", s)
            if m:
                try:
                    sonuc["Tohumlama Tarihi"] = date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
                except ValueError:
                    pass
        elif re.search(r"belge", kucuk):
            m = re.search(r"\b(\d{2}-\d{6,10})\b", s)
            if m:
                sonuc["Belge No"] = m.group(1)
        elif re.search(r"teknisyen\s*ad", kucuk):
            sonuc["Teknisyen"] = _temizle(deger(r"teknisyen\s*ad\w*"))
        elif re.match(r"kulak\s*no", kucuk):
            m = re.search(r"\b([A-Za-z]{2}\s?\d{8,12})\b", s)
            if m:
                sonuc["İnek Kulak No"] = m.group(1).replace(" ", "")
    return sonuc


def oku(ham: bytes) -> dict:
    return ayikla(ocr_metin(ham))


LISTE_ALANLARI = "küpe no, sırt no, ad, doğum tarihi, ırk, cinsiyet, anne küpe"
_KUPE = re.compile(r"\b[Tt][RrTt]\s?([0-9OoIlSBe]{9,14})\b")
_IRK = (("holst", "Siyah Alaca (Holstein)"), ("siyah", "Siyah Alaca (Holstein)"), ("simen", "Montofon (Simental)"),
        ("jerse", "Jersey"), ("esmer", "Esmer (Brown Swiss)"), ("montof", "Montofon (Simental)"), ("angus", "Angus"),
        ("sarol", "Şarole"), ("limuz", "Limuzin"))


def _rakam(s: str) -> str:
    return s.translate(str.maketrans({"O": "0", "o": "0", "I": "1", "l": "1", "S": "5", "B": "8", "e": "8"}))


def liste_ayikla(metin: str) -> list[str]:
    """Hayvan listesi fotoğrafının OCR metninden LISTE_ALANLARI sırasıyla satırlar üretir (kullanıcı kontrol edip düzeltir).
    Resmi listede (ırk / cinsiyet / ikinci küpe olan satır) baştaki sayı sıra numarasıdır, ikinci küpe annenindir."""
    cikti, goru = [], set()
    for satir in metin.splitlines():
        s = re.sub(r"[|_\[\]{}]+", " ", satir).strip()
        if not s:
            continue
        kupeler = list(_KUPE.finditer(s))
        if kupeler:
            kupe = "TR" + _rakam(kupeler[0].group(1))
            anne = "TR" + _rakam(kupeler[1].group(1)) if len(kupeler) > 1 else ""
            once = _sade(s[:kupeler[0].start()]).lower()
            if not anne and (any(ek in once for ek, _ in _IRK) or re.search(r"\berkek\b|\bdis[il1]\b", once)):
                kupe, anne = "", kupe  # ırk/cinsiyetten sonra gelen küpe annenindir; hayvanın kendi küpesi okunamamış
            for m in reversed(kupeler):
                s = s[:m.start()] + " " + s[m.end():]
        else:
            m = re.search(r"\b(\d{9,12})\b", s)
            if not m:
                continue
            kupe, anne = "TR" + m.group(1), ""
            s = s[:m.start()] + " " + s[m.end():]
        if kupe and kupe in goru:
            continue
        goru.add(kupe)
        dog = ""
        md = re.search(r"\b(\d{1,2})[-./](\d{1,2})[-./](\d{4})\b", s)
        if md:
            dog = f"{int(md.group(1)):02d}.{int(md.group(2)):02d}.{md.group(3)}"
            s = s.replace(md.group(0), " ")
        sade = _sade(s).lower()
        irk = next((ad for ek, ad in _IRK if ek in sade), "")
        cins = "Erkek" if re.search(r"\berkek\b", sade) else ("Dişi" if re.search(r"\bdis[il1]?\b", sade) else "")
        sirt = ad = ""
        if not (irk or cins or anne):  # sade liste: küpe, sırt no, ad
            ms = re.search(r"(?<![\w.])(\d{1,6})(?![\w.])", s)
            if ms:
                sirt = ms.group(1)
                s = s.replace(ms.group(0), " ", 1)
            ad = " ".join(w for w in re.split(r"\s+", re.sub(r"[^\w\s-]", " ", s)) if len(w) > 1 and not w.isdigit())
        cikti.append(", ".join([kupe, sirt, ad, dog, irk, cins, anne]).rstrip(", "))
    return cikti


def kupe_supheli(kupe: str) -> bool:
    """TR ile başlayan devlet küpesi 12 haneli olmalı."""
    return bool(re.match(r"(?i)tr", kupe)) and not re.fullmatch(r"(?i)tr\d{12}", kupe)
