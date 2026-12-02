#!/usr/bin/env python3
"""SMMM 2026/3 sinav sonucu takip ajani (GitHub Actions icin; takvim icin google-auth gerekir).

Sonuc bulunursa:
  - Google Takvim'e (veliyavas@hotmail.com) sonuc linkli etkinlik ekler.
    Takvimin varsayilan bildirimleri: telefonda sesli + yazili uyari ve hotmail'e e-posta.
  - Gmail kullanilmaz, e-posta sifresi gerekmez.
  - Cikis kodu 0 ve "FOUND=1" yazar; workflow kendini devre disi birakir.
"""
import os
import re
import sys
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

SINAV_TARIHI = datetime(2026, 11, 29, tzinfo=timezone.utc)  # bu tarihten sonraki haberler dikkate alinir
SONUC_LINKI = "https://teos.tesmer.org.tr"
UA = {"User-Agent": "Mozilla/5.0 (smmm-takip; GitHub Actions)"}

GCAL_SERVIS_HESABI_JSON = os.environ.get("GCAL_SERVIS_HESABI_JSON", "")
GCAL_TAKVIM_ID = os.environ.get("GCAL_TAKVIM_ID", "")
TEST_MODU = os.environ.get("TEST_MODU", "false").lower() == "true"


def norm(s: str) -> str:
    """Turkce karakterlere dayanikli kucuk harf."""
    s = s.replace("İ", "i").replace("I", "ı")
    return s.lower()


def getir(url: str, zaman_asimi: int = 25) -> str:
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=zaman_asimi) as r:
        return r.read().decode("utf-8", errors="replace")


def donem_eslesir(metin: str) -> bool:
    t = norm(metin)
    if "smmm" not in t and "mali müşavir" not in t and "muhasebeci" not in t:
        return False
    if "sonuç" not in t and "sonuc" not in t:
        return False
    if any(k in t for k in ("2026/3", "2026-3", "3. dönem", "üçüncü dönem", "3.dönem", "kasım")):
        return True
    return False


def google_haberler():
    """Google Haberler RSS: sinavdan sonra yayimlanmis 'sonuclar aciklandi' haberleri."""
    bulunan = []
    sorgular = [
        "SMMM+s%C4%B1nav+sonu%C3%A7lar%C4%B1+a%C3%A7%C4%B1kland%C4%B1",
        "TESMER+s%C4%B1nav+sonu%C3%A7lar%C4%B1",
    ]
    for q in sorgular:
        url = f"https://news.google.com/rss/search?q={q}&hl=tr&gl=TR&ceid=TR:tr"
        try:
            kok = ET.fromstring(getir(url))
        except Exception as e:  # ag hatasi vb.
            print(f"[uyari] Google Haberler okunamadi: {e}")
            continue
        for item in kok.iter("item"):
            baslik = item.findtext("title") or ""
            link = item.findtext("link") or ""
            tarih_txt = item.findtext("pubDate") or ""
            try:
                tarih = parsedate_to_datetime(tarih_txt)
            except Exception:
                continue
            if tarih < SINAV_TARIHI:
                continue
            t = norm(baslik)
            # Sinavdan sonra yayimlanan SMMM sonuc haberi = 2026/3 sonucu. Staja giris / YMM sonuclarini disla.
            if any(k in t for k in ("staj", "yeminli", "ymm")):
                continue
            # "Açıklandı mı?", "ne zaman açıklanacak" gibi soru başlıklarını dışla
            if "?" in t or "ne zaman" in t or re.search(r"\bm[ıiuü]\b", t) or "açıklanacak" in t:
                continue
            aciklandi = any(k in t for k in ("açıkland", "belli oldu", "yayımland", "erişime açıld"))
            smmm = "smmm" in t or "serbest muhasebeci" in t or "mali müşavirlik" in t
            if aciklandi and smmm and "sonuç" in t:
                bulunan.append((baslik, link))
    return bulunan


def tesmer_sitesi():
    """TESMER sitesi (WordPress REST API ve ana sayfa) - erisilebilirse."""
    bulunan = []
    adresler = [
        "https://www.tesmer.org.tr/wp-json/wp/v2/posts?search=sonu%C3%A7&per_page=20",
        "https://www.tesmer.org.tr/",
    ]
    for url in adresler:
        try:
            html = getir(url)
        except Exception as e:
            print(f"[uyari] {url} okunamadi: {e}")
            continue
        # Sonuc + 2026/3 iceren basliklari/linkleri yakala
        for m in re.finditer(r'(?is)<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', html):
            href, metin = m.group(1), re.sub("<[^>]+>", " ", m.group(2))
            if donem_eslesir(metin) and ("2026/3" in metin or "3. Dönem" in metin):
                bulunan.append((metin.strip(), href))
        if url.endswith("per_page=20"):
            for m in re.finditer(r'"link":"([^"]+)".{0,400}?"rendered":"([^"]+)"', html):
                href, baslik = m.group(1).replace("\\/", "/"), m.group(2)
                if donem_eslesir(baslik) and "2026/3" in baslik:
                    bulunan.append((baslik, href))
    return bulunan


def takvime_ekle(baslik: str, aciklama: str) -> None:
    """Google Takvim'e (servis hesabı ile) bildirimli etkinlik ekler."""
    import json
    from google.oauth2 import service_account
    from google.auth.transport.requests import AuthorizedSession

    bilgi = json.loads(GCAL_SERVIS_HESABI_JSON)
    kimlik = service_account.Credentials.from_service_account_info(
        bilgi, scopes=["https://www.googleapis.com/auth/calendar.events"]
    )
    oturum = AuthorizedSession(kimlik)
    bas = datetime.now(timezone.utc) + timedelta(minutes=11)
    bit = bas + timedelta(minutes=15)
    etkinlik = {
        "summary": baslik,
        "description": aciklama,
        "location": SONUC_LINKI,
        "start": {"dateTime": bas.isoformat(), "timeZone": "Europe/Istanbul"},
        "end": {"dateTime": bit.isoformat(), "timeZone": "Europe/Istanbul"},
        "colorId": "11",  # kırmızı
        # Takvimin kendi varsayılan bildirimleri kullanılır (telefon + hotmail'e e-posta, 10 dk önce)
        "reminders": {"useDefault": True},
    }
    url = f"https://www.googleapis.com/calendar/v3/calendars/{GCAL_TAKVIM_ID}/events"
    r = oturum.post(url, json=etkinlik, timeout=30)
    if r.status_code >= 300:
        raise RuntimeError(f"Google Takvim hatası {r.status_code}: {r.text[:300]}")
    print("Google Takvim etkinliği eklendi:", r.json().get("htmlLink"))


def bildir(kaynaklar):
    baslik = "🔔 SMMM 2026/3 SINAV SONUÇLARI AÇIKLANDI"
    if TEST_MODU:
        baslik = "🧪 TEST – " + baslik
    satirlar = [
        baslik,
        "",
        f"Sonuçları görmek için: {SONUC_LINKI}",
        "",
        "Bulunan duyurular / haberler:",
    ]
    satirlar += [f"- {b}\n  {l}" for b, l in kaynaklar] or ["- (test bildirimi)"]
    satirlar += [
        "",
        "Hatırlatma: Sonuca itiraz, ilan tarihinden itibaren en geç 7 gün içinde",
        f"{SONUC_LINKI} üzerinden yapılır.",
    ]
    govde = "\n".join(satirlar)

    try:
        takvime_ekle(baslik, govde)
    except Exception as e:
        print(f"[HATA] Google Takvim: {e}")
        sys.exit(1)


def main():
    eksik = [k for k in ("GCAL_SERVIS_HESABI_JSON", "GCAL_TAKVIM_ID") if not globals()[k]]
    if eksik:
        sys.exit("Eksik secret: " + ", ".join(eksik))

    if TEST_MODU:
        bildir([])
        print("FOUND=0 (test)")
        return

    kaynaklar = tesmer_sitesi() + google_haberler()
    # tekrarlari ayikla
    gorulen, tekil = set(), []
    for b, l in kaynaklar:
        if l not in gorulen:
            gorulen.add(l)
            tekil.append((b, l))

    if not tekil:
        print(f"{datetime.now(timezone.utc).isoformat()} - Sonuçlar henüz açıklanmadı.")
        return

    bildir(tekil[:5])
    cikti = os.environ.get("GITHUB_OUTPUT")
    if cikti:
        with open(cikti, "a") as f:
            f.write("found=1\n")
    print("FOUND=1")


if __name__ == "__main__":
    main()
