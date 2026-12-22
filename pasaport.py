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


def liste_ayikla(metin: str) -> list[str]:
    """Hayvan listesi fotoğrafının OCR metninden 'küpe, sırt, ad, doğum' satırları üretir (kullanıcı kontrol edip düzeltir)."""
    cikti, goru = [], set()
    for satir in metin.splitlines():
        s = re.sub(r"[|_\[\]{}]+", " ", satir).strip()
        if not s:
            continue
        m = re.search(r"\b([Tt][Rr])\s?([0-9OoIl]{9,12})\b", s)
        kalan = s
        if m:
            kupe = "TR" + re.sub(r"[Oo]", "0", re.sub(r"[Il]", "1", m.group(2)))
            kalan = s.replace(m.group(0), " ")
        else:
            m = re.search(r"\b(\d{9,12})\b", s)
            if not m:
                continue
            kupe = "TR" + m.group(1)
            kalan = s.replace(m.group(0), " ")
        if sum(c.isdigit() for c in kupe) < 8 or kupe in goru:
            continue
        goru.add(kupe)
        dog = ""
        md = re.search(r"\b(\d{1,2})[-./](\d{1,2})[-./](\d{4})\b", kalan)
        if md:
            dog = f"{int(md.group(1)):02d}.{int(md.group(2)):02d}.{md.group(3)}"
            kalan = kalan.replace(md.group(0), " ")
        sirt = ""
        ms = re.search(r"(?<![\w.])(\d{1,6})(?![\w.])", kalan)
        if ms:
            sirt = ms.group(1)
            kalan = kalan.replace(ms.group(0), " ", 1)
        ad = " ".join(w for w in re.split(r"\s+", re.sub(r"[^\w\sğüşöçıİĞÜŞÖÇ-]", " ", kalan)) if len(w) > 1 and not w.isdigit())
        cikti.append(", ".join([kupe, sirt, ad, dog]).rstrip(", ") if (sirt or ad or dog) else kupe)
    return cikti
