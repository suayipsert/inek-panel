"""Yalnızca yerel deneme için KURGUSAL veri üretir (gerçek çiftlik verisi değildir)."""
import random, sys
from datetime import date, timedelta
import store

klasor = sys.argv[1] if len(sys.argv) > 1 else "/tmp/inek_demo"
bugun = date(2026, 12, 18)
random.seed(7)
d = store.YerelDepo(klasor); d.hazirla()
adlar = ["Sarı", "Benek", "Çiçek", "Gelin", "Pamuk", "Lale", "Karaca", "Duman", "Elmas", "Nazlı", "Boncuk", "Yıldız", "Kına", "Bahar", "Sultan", "Zeytin", "Fındık", "Ceylan"]
H, O, S = [], [], []
def hay(kupe, sirt, ad, sinif, cins, dogum, grup, amac="Süt", anne="", baba="", dkg="", irk="Siyah Alaca (Holstein)"):
    H.append({"Küpe No": kupe, "Sırt No": sirt, "Ad": ad, "Sınıf": sinif, "Amaç": amac, "Irk": irk, "Cinsiyet": cins,
              "Doğum Tarihi": dogum.isoformat(), "Doğum Ağırlığı": dkg, "Anne Küpe": anne, "Baba / Sperma": baba, "Grup": grup,
              "Giriş Tarihi": dogum.isoformat(), "Giriş Şekli": "Doğum", "Durum": "Sürüde", "Çıkış Tarihi": "", "Çıkış Nedeni": "", "Çıkış Notu": "", "Not": ""})
def ev(t, k, tur, detay="", deger="", deger2="", notu=""):
    O.append({"ID": store.yeni_id(), "Tarih": t.isoformat(), "Küpe No": k, "Tür": tur, "Detay": detay, "Değer": deger, "Değer2": deger2,
              "Not": notu, "Kullanıcı": "deneme", "Kayıt Zamanı": "2026-12-18 08:00"})
# durumlar: (son doğum gün önce, tohumlama gün önce, kontrol, kuruda)
plan = [(40,None,None,0),(75,15,None,0),(95,45,"Gebe",0),(120,70,"Gebe",0),(150,100,"Gebe",0),(180,130,"Gebe",0),(210,160,"Gebe",0),(240,190,"Gebe",0),
        (265,215,"Gebe",0),(290,235,"Gebe",1),(310,262,"Gebe",1),(330,270,"Gebe",1),(200,None,None,0),(130,None,None,0),(65,23,None,0),(88,34,None,0),(150,60,"Boş",0),(105,None,None,0)]
for i,(dg,th,kn,ku) in enumerate(plan):
    k = f"TR9900000{100+i}"; sirt = str(10+i)
    hay(k, sirt, adlar[i], "İnek", "Dişi", bugun - timedelta(days=365*3+random.randint(0,300)), "Sağmal")
    ev(bugun - timedelta(days=dg), k, "Doğum", "Tek", "", "Normal")
    if th is not None:
        t = bugun - timedelta(days=th)
        ev(t, k, "Tohumlama", random.choice(["Boğa-A", "Boğa-B", "Boğa-C"]))
        if kn:
            ev(t + timedelta(days=33), k, "Gebelik Kontrolü", kn, "Ultrason")
    if ku:
        ev(bugun - timedelta(days=20), k, "Kuruya Çıkarma")
    if not ku:
        base = random.uniform(18, 34) * (1.1 if dg < 100 else 0.9)
        for g in range(45, -1, -1):
            gun = bugun - timedelta(days=g)
            v = base * (0.97 if g < 3 and i == 4 else 1) * random.uniform(0.94, 1.06)
            if i == 4 and g < 3: v *= 0.7
            a = round(v * 0.55, 1); ak = round(v * 0.45, 1)
            S.append({"ID": store.yeni_id(), "Tarih": gun.isoformat(), "Küpe No": k, "Sabah": a, "Öğle": "", "Akşam": ak, "Toplam": round(a + ak, 1), "Kullanıcı": "deneme"})
# düveler
for i in range(4):
    hay(f"TR9900000{200+i}", str(30+i), "", "Düve", "Dişi", bugun - timedelta(days=500 + 40 * i), "Düve")
ev(bugun - timedelta(days=50), "TR9900000200", "Tohumlama", "Boğa-A")
# buzağılar
for i, g in enumerate([8, 25, 70, 95]):
    hay(f"TR9900000{300+i}", str(50+i), "", "Buzağı", random.choice(["Dişi", "Erkek"]), bugun - timedelta(days=g), "Buzağı", anne=f"TR9900000{100+i}", dkg=str(random.randint(36, 44)))
# boğa + besi
hay("TR9900000400", "B1", "Aslan", "Boğa", "Erkek", bugun - timedelta(days=900), "Boğa", irk="Montofon (Simental)")
for i in range(3):
    k = f"TR9900000{500+i}"
    hay(k, f"D{i+1}", "", "Dana / Tosun (besi)", "Erkek", bugun - timedelta(days=330), "Besi", amac="Besi", irk="Montofon (Simental)")
    ev(bugun - timedelta(days=60), k, "Tartım", "", str(320 + 8 * i)); ev(bugun - timedelta(days=5), k, "Tartım", "", str(395 + 10 * i))
# tedavi: süt çekmesinde bir inek
ev(bugun - timedelta(days=3), "TR9900000102", "Tedavi", "Örnek ilaç (deneme)", "5", "10")
d.ekle("Hayvanlar", H); d.ekle("Olaylar", O); d.ekle("Süt", S)
d.ekle("İlaçlar", [{"ID": store.yeni_id(), "Ad": "Örnek ilaç (deneme)", "Tür": "Antibiyotik", "Süt Çekme (gün)": "5", "Et Çekme (gün)": "10", "Not": "kurgusal"}])
d.ekle("Tarla Masrafları", [
 {"ID": store.yeni_id(), "Tarih": "2026-10-12", "Kalem": "Gübre", "Açıklama": "20.20.0 gübre, 3 ton", "Miktar": "3", "Birim": "ton", "Tutar": "78000", "Tedarikçi": "Örnek Tarım", "Not": "", "Kullanıcı": "deneme"},
 {"ID": store.yeni_id(), "Tarih": "2026-10-20", "Kalem": "Mazot / yakıt", "Açıklama": "Ekim için mazot", "Miktar": "400", "Birim": "lt", "Tutar": "20800", "Tedarikçi": "", "Not": "", "Kullanıcı": "deneme"},
 {"ID": store.yeni_id(), "Tarih": "2026-11-05", "Kalem": "Tohum", "Açıklama": "Arpa tohumu", "Miktar": "2", "Birim": "ton", "Tutar": "36000", "Tedarikçi": "", "Not": "", "Kullanıcı": "deneme"}])
d.ekle("Yem", [
 {"ID": store.yeni_id(), "Tarih": "2026-12-01", "Yem": "Süt yemi", "Tür": "Alım", "Miktar": "10", "Birim": "ton", "Tutar": "125000", "Not": "", "Kullanıcı": "deneme"},
 {"ID": store.yeni_id(), "Tarih": "2026-12-05", "Yem": "Mısır silajı", "Tür": "Alım", "Miktar": "30", "Birim": "ton", "Tutar": "54000", "Not": "", "Kullanıcı": "deneme"},
 {"ID": store.yeni_id(), "Tarih": "2026-12-10", "Yem": "Süt yemi", "Tür": "Kullanım", "Miktar": "3", "Birim": "ton", "Tutar": "", "Not": "", "Kullanıcı": "deneme"}])
d.ekle("Rasyon", [{"ID": store.yeni_id(), "Grup": "Sağmal", "Yem": "Süt yemi", "Kg / Baş / Gün": "8"}, {"ID": store.yeni_id(), "Grup": "Sağmal", "Yem": "Mısır silajı", "Kg / Baş / Gün": "25"}])
print("demo veri yazıldı:", klasor, len(H), "hayvan", len(O), "olay", len(S), "süt kaydı")
