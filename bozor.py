import csv
import json
import os
import re
import time
import urllib.request
import xml.etree.ElementTree as ET
from collections import Counter
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote_plus
from zoneinfo import ZoneInfo

from google import genai
from google.genai import types
from pydantic import BaseModel

DATA = Path("data")
MASHINALAR = DATA / "mashinalar.csv"
KUZATUVLAR = DATA / "kuzatuvlar.csv"
VIDEOLAR = DATA / "videolar.csv"
KANAL_ID = DATA / "kanal_id.json"
SOROVLAR = DATA / "sorovlar.csv"
KORISHLAR = DATA / "korishlar.csv"
YANGI_KANALLAR = DATA / "yangi_kanallar.csv"
ARXIV = DATA / "arxiv.csv"
ARXIV_KUN = 400  # eski videolar shuncha kun orqaga qidiriladi
ARXIV_UZUN = 35 * 60  # bundan uzun video ikki baravar ko'p "band" javobini oladi
ARXIV_QIDIRUV = ["osiyo avto real savdo", "sotilgan mashinalar mashina bozori narxlari"]
SOTILGAN = re.compile("sotilgan|сотилган|сатыл[гғ]ан", re.I)  # bunday videoda 40-80 ta sotilgan mashina bo'ladi, "real savdo"da 3-7 ta
KUNLIK_LIMIT = 20
DAM = 150  # band modelga shuncha soniya tegilmaydi; uzoqroq kutish yordam bermaydi, kunlik 20 urinish esa 90 daqiqaga yetadi
BAND_CHEGARA = 12  # bitta video bir ishda ko'pi bilan shuncha marta "band" javobini oladi
MUDDAT = 90 * 60  # shundan keyin yangi video boshlanmaydi
SOROV_VAQTI = 600_000  # Google serverining o'z chegarasi 10 daqiqa; 5 daqiqada uzilgan so'rov ham kunlik limitdan yer edi
QADAM = 5  # shuncha soniyada bir bo'shagan model qidiriladi
BIRLASHTIRADI = "gemini-4-hydrogen"  # 3 ta qisqa videoni bitta so'rovda xatosiz o'qigani sinovda tekshirilgan model
BIRGA = 3
BIRGA_TOKEN = 350_000
TOSHKENT = ZoneInfo("Asia/Tashkent")
NS = {"a": "http://www.w3.org/2005/Atom", "yt": "http://www.youtube.com/xml/schemas/2015",
      "media": "http://search.yahoo.com/mrss/"}
QIDIRUV = "https://www.youtube.com/results?search_query={}&sp=EgQIAxAB"  # oxirgi hafta, faqat video
QIDIRUV_ESKI = "https://www.youtube.com/results?search_query={}&sp=EgIQAQ%3D%3D"  # istalgan vaqt, faqat video
OYLAR = {"yanvar": "yanvar|январ", "fevral": "fevral|феврал", "mart": "mart|март", "aprel": "aprel|апрел", "may": "may|май",
         "iyun": "iyun|июн", "iyul": "iyul|июл", "avgust": "avgust|август", "sentyabr": "sent(?:ya|a)br|сент(?:я|а)бр",
         "oktyabr": "okt(?:ya|a)br|окт(?:я|а)бр", "noyabr": "noyabr|ноябр", "dekabr": "dekabr|декабр"}
OEMBED = "https://www.youtube.com/oembed?format=json&url=https://www.youtube.com/watch?v={}"
META = ["video_id", "kanal", "sarlavha", "joylangan"]
KORISH = {}  # video_id -> (kanal, sarlavha, joylangan, ko'rishlar)


class Mashina(BaseModel):
    vaqt: str
    model: str
    pozitsiya: str
    yil: str
    probeg: str
    dvigatel: str
    uzatma: str
    yoqilgi: str
    ballon_hajmi: str
    boyalgan_detallar: str
    qaysi_detallar_boyalgan: str
    avariya: str
    qoshimcha_jihozlar: str
    soralgan_narx: str
    oxirgi_narx: str
    oxirgi_narx_turi: str
    xaridor_taklifi: str
    valyuta: str
    tolov_usuli: str
    bolib_tolash_turi: str
    boshlangich_tolov: str
    kredit_qoldigi: str
    oylik_tolov: str
    qolgan_oylar: str
    hujjat: str
    ishonchnoma_muddati: str
    sotish_sababi: str
    noodatiy_holat: str
    boshqa_izoh: str


class Video(BaseModel):
    olingan_sana: str
    bozor: str
    mashinalar: list[Mashina]
    kuzatuvlar: list[str]


MAYDONLAR = list(Mashina.model_fields)
# model tafsilotlarni to'qigan videoda ham narxlar bozornikidan 1% ichida chiqqan, shuning uchun faqat shular qoladi
ISHONCHLI = {"vaqt", "model", "pozitsiya", "yil", "soralgan_narx", "oxirgi_narx", "oxirgi_narx_turi", "valyuta"}


def olish(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept-Language": "en"})
    for urinish in range(3):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.read().decode("utf-8", "replace")
        except Exception:
            if urinish == 2:
                raise
            time.sleep(10)


def video_idsi(link):
    m = re.search(r"(?:v=|youtu\.be/|shorts/|live/)([0-9A-Za-z_-]{11})", link)
    return m.group(1) if m else None


def kanal_idsi(manzil, kesh):
    if manzil in kesh:
        return kesh[manzil]
    m = re.search(r"(UC[0-9A-Za-z_-]{22})", manzil)
    if m:
        kid = m.group(1)
    else:
        vid = video_idsi(manzil)
        if vid:
            url = json.loads(olish(OEMBED.format(vid)))["author_url"]
        else:
            url = manzil if manzil.startswith("http") else "https://www.youtube.com/" + manzil.lstrip("/")
        html = olish(url)
        m = re.search(r"channel_id=(UC[0-9A-Za-z_-]{22})", html) or re.search(r'"externalId":"(UC[0-9A-Za-z_-]{22})"', html)
        if not m:
            raise ValueError("kanal ID topilmadi")
        kid = m.group(1)
    kesh[manzil] = kid
    return kid


def kanal_videolari(kid, chegara):
    root = ET.fromstring(olish(f"https://www.youtube.com/feeds/videos.xml?channel_id={kid}"))
    kanal = root.findtext("a:title", "-", NS)
    videolar = []
    for e in root.findall("a:entry", NS):
        sana = datetime.fromisoformat(e.findtext("a:published", "", NS))
        link = e.find("a:link", NS)
        if link is not None and "/shorts/" in link.get("href", ""):
            continue
        stat = e.find(".//media:statistics", NS)
        if stat is not None:
            KORISH[e.findtext("yt:videoId", "", NS)] = (kanal, e.findtext("a:title", "-", NS), sana.date().isoformat(), int(stat.get("views") or 0))
        if sana >= chegara:
            videolar.append({"id": e.findtext("yt:videoId", "", NS), "kanal": kanal,
                             "sarlavha": e.findtext("a:title", "-", NS), "joylangan": sana.date().isoformat()})
    return kanal, videolar


def kanal_videolari_ytdlp(kid, chegara):
    from yt_dlp import YoutubeDL
    sozlama = {"extract_flat": True, "playlistend": 20, "quiet": True, "no_warnings": True,
               "extractor_args": {"youtubetab": {"approximate_date": [""]}}}
    with YoutubeDL(sozlama) as y:
        info = y.extract_info(f"https://www.youtube.com/channel/{kid}/videos", download=False)
    kanal = info.get("channel") or info.get("uploader") or "-"
    videolar = []
    for e in info.get("entries") or []:
        if not e.get("timestamp"):
            continue
        sana = datetime.fromtimestamp(e["timestamp"], timezone.utc)
        if e.get("view_count") is not None:
            KORISH[e["id"]] = (kanal, e.get("title") or "-", sana.date().isoformat(), int(e["view_count"]))
        if sana >= chegara:
            videolar.append({"id": e["id"], "kanal": kanal, "sarlavha": e.get("title") or "-",
                             "joylangan": sana.date().isoformat()})
    return kanal, videolar


def korishlarni_yoz():
    if not KORISH:
        return
    jami = {}
    if KORISHLAR.exists():
        with KORISHLAR.open(encoding="utf-8-sig", newline="") as f:
            jami = {r["video_id"]: r for r in csv.DictReader(f, delimiter=";")}
    hozir = datetime.now(timezone.utc).isoformat(timespec="seconds")
    for vid, (kanal, sarlavha, joylangan, soni) in KORISH.items():
        jami[vid] = {"video_id": vid, "kanal": kanal, "sarlavha": sarlavha, "joylangan": joylangan, "korishlar": soni, "olchangan": hozir}
    with KORISHLAR.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, META + ["korishlar", "olchangan"], delimiter=";")
        w.writeheader()
        w.writerows(jami.values())


def kanal_qidir(maydonlar, sozlar, istisno):
    from yt_dlp import YoutubeDL
    topilgan = {}
    with YoutubeDL({"extract_flat": True, "playlistend": 30, "quiet": True, "no_warnings": True, "socket_timeout": 20}) as y:
        for q in sozlar_royxati("qidiruv_sozlari.txt"):
            try:
                natijalar = y.extract_info(QIDIRUV.format(quote_plus(q)), download=False).get("entries") or []
            except Exception as x:
                print("Qidiruv xatosi:", q, str(x)[:100])
                continue
            for e in natijalar:
                sarlavha = (e.get("title") or "").lower()
                kid = e.get("channel_id")
                if not kid or kid in maydonlar or (e.get("duration") or 0) < 180:
                    continue
                if any(s in sarlavha for s in sozlar) and not any(s in sarlavha for s in istisno):
                    k = topilgan.setdefault(kid, {"kanal": e.get("channel") or "-", "videolar": {}})
                    k["videolar"][e["id"]] = (int(e.get("view_count") or 0), e["title"])
    qatorlar = []
    for kid, k in topilgan.items():
        v = sorted(k["videolar"].values(), reverse=True)
        qatorlar.append([k["kanal"], f"https://www.youtube.com/channel/{kid}", len(v), sum(x[0] for x in v), v[0][1]])
    qatorlar.sort(key=lambda r: r[3], reverse=True)
    if not qatorlar:
        print("Yangi kanal topilmadi")
        return
    with YANGI_KANALLAR.open("w", encoding="utf-8-sig", newline="") as f:
        csv.writer(f, delimiter=";").writerows([["kanal", "link", "video_soni", "korishlar", "eng_kop_korilgan"]] + qatorlar)
    jadval = ["### Ro'yxatda yo'q kanallar (oxirgi hafta)", "| Kanal | Video | Ko'rishlar | Misol |", "|---|---|---|---|"]
    jadval += [f"| [{a.replace('|', ' ')}]({b}) | {c} | {d} | {e.replace('|', ' ')[:70]} |" for a, b, c, d, e in qatorlar[:30]]
    print("\n".join(jadval))
    if os.getenv("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write("\n".join(jadval) + "\n\n")


def sarlavha_sanasi(sarlavha, joylangan):
    # "16 APREL" aniq sana; ro'yxatdagi "8 oy oldin" taxminiy, u faqat yilni tanlash va tekshirish uchun
    farq = timedelta(days=35 if (date.today() - joylangan).days < 360 else 370)
    topilgan = []
    for oy, naqsh in enumerate(OYLAR.values(), 1):
        for kun in re.findall(rf"(?<!\d)(\d{{1,2}})\s*[-–.]?\s*(?:{naqsh})", sarlavha.lower()):
            for yil in (joylangan.year, joylangan.year - 1):
                try:
                    sana = date(yil, oy, int(kun))
                except ValueError:
                    continue
                if timedelta(days=-2) <= joylangan - sana <= farq:
                    topilgan.append(sana)
    return max(topilgan, default=None)


def tartibdan_sana(videolar):
    # kanal ro'yxati yangidan eskiga tartiblangan: "5 oy oldin" guruhidagi videolar shu oy ichiga teng taqsimlanadi
    kunlar = [datetime.fromtimestamp(e["timestamp"], timezone.utc).date() if e.get("timestamp") else None for e in videolar]
    guruhlar = sorted({k for k in kunlar if k}, reverse=True)
    keyingi = {a: min((a - b).days, 31) for a, b in zip(guruhlar, guruhlar[1:])}
    soni, orni, natija = Counter(kunlar), Counter(), []
    for k in kunlar:
        natija.append(k and k - timedelta(days=int((orni[k] + 0.5) / soni[k] * keyingi.get(k, 30))))
        orni[k] += 1
    return natija


def oqi(fayl):
    if not fayl.exists():
        return []
    with fayl.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f, delimiter=";"))


def arxivni_yangila(kesh, savdo_sozlari, istisno):
    # eski "real savdo" videolari ro'yxati, haftada bir yangilanadi
    hozir = datetime.now(timezone.utc)
    jami = {r["video_id"]: r for r in oqi(ARXIV)}
    if jami and max(r["olchangan"] for r in jami.values()) > (hozir - timedelta(days=7)).isoformat():
        return
    from yt_dlp import YoutubeDL
    manbalar = []
    for qator in Path("arxiv_kanallar.txt").read_text(encoding="utf-8").splitlines():
        manzil = qator.split("#")[0].strip()
        if manzil:
            try:
                manbalar.append((f"https://www.youtube.com/channel/{kanal_idsi(manzil, kesh)}/videos", 1500))
            except Exception as x:
                print("Arxiv kanali xatosi:", manzil, x)
    manbalar += [(QIDIRUV_ESKI.format(quote_plus(f"{q} {oy}")), 60) for q in ARXIV_QIDIRUV for oy in OYLAR]
    boshlandi = time.time()
    for url, chegara in manbalar:
        if time.time() - boshlandi > 600:  # ro'yxat yig'ish videolar vaqtini yemasin
            print("Arxiv: 10 daqiqa tugadi, qolgan manbalar keyingi safar")
            break
        sozlama = {"extract_flat": True, "playlistend": chegara, "quiet": True, "no_warnings": True, "socket_timeout": 20,
                   "extractor_args": {"youtubetab": {"approximate_date": [""]}}}
        try:
            with YoutubeDL(sozlama) as y:
                info = y.extract_info(url, download=False)
        except Exception as x:
            print("Arxiv xatosi:", url, str(x)[:100])
            continue
        videolar = [e for e in info.get("entries") or [] if e]
        # qidiruv natijasi sana bo'yicha tartiblanmagan, unda faqat sarlavhasida sanasi bor videolar olinadi
        hisob = tartibdan_sana(videolar) if url.endswith("/videos") else [None] * len(videolar)
        topildi, farqlar = 0, []
        for e, taxmin in zip(videolar, hisob):
            sarlavha = e.get("title") or ""
            kichik = sarlavha.lower()
            if not e.get("timestamp") or not any(s in kichik for s in savdo_sozlari) or any(s in kichik for s in istisno):
                continue
            aniq = sarlavha_sanasi(sarlavha, datetime.fromtimestamp(e["timestamp"], timezone.utc).date())
            sana = aniq or taxmin
            if not sana or sana < (hozir - timedelta(days=ARXIV_KUN if aniq else 330)).date():
                continue
            if aniq and taxmin:
                farqlar.append(abs((aniq - taxmin).days))
            topildi += 1
            jami[e["id"]] = {"video_id": e["id"], "kanal": e.get("channel") or info.get("channel") or "-", "sarlavha": sarlavha,
                             "joylangan": sana.isoformat(), "aniq": int(bool(aniq)), "korishlar": int(e.get("view_count") or 0),
                             "davomiylik": int(e.get("duration") or 0), "olchangan": hozir.isoformat(timespec="seconds")}
        if farqlar:
            print(f"   sana hisobi sarlavhadagidan o'rtacha {sum(farqlar) / len(farqlar):.0f} kun farq qildi ({len(farqlar)} ta video)")
        print(f"Arxiv: {info.get('channel') or info.get('title') or url} | {topildi} ta mos video")
    if jami:
        with ARXIV.open("w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, META + ["aniq", "korishlar", "davomiylik", "olchangan"], delimiter=";")
            w.writeheader()
            w.writerows(sorted(jami.values(), key=lambda r: r["joylangan"], reverse=True))


def arxiv_videosi(r):
    return {"id": r["video_id"], "kanal": r["kanal"], "sarlavha": r["sarlavha"], "joylangan": r["joylangan"],
            "arxiv": {"1": " [arxiv]", "0": " [arxiv, sana taxminiy]"}.get(r.get("aniq"), "")}


def arxivdan(soni, bor, chegara, savdo_sozlari):
    # 8 tadan 7 tasi "sotilgan mashinalar", 1 tasi "real savdo": birinchisida bitta videodan 50-90 ta savdo chiqadi, ikkinchisida 2-3 ta. Mashinasi eng kam va to'lgan oylardan eng uzoq oy oldin olinadi,
    # shunda butun yil avval siyrak, keyin zich to'ladi. Oy ichida bitta videosidan eng ko'p mashina chiqadigan kanal oldin
    oy_raqami = lambda s: int(s[:4]) * 12 + int(s[5:7])
    turi = lambda r: bool(SOTILGAN.search(r["sarlavha"]))
    unum = unumi()
    kutilgan = lambda r: unum.get(r["kanal"].split(" and ")[0], 12)
    qatorlar = [r for r in oqi(ARXIV) if r["video_id"] not in bor and r["joylangan"] < chegara and int(r["davomiylik"]) <= ARXIV_UZUN]
    oyda, kunda, tanlangan = {True: Counter(), False: Counter()}, Counter(), []

    def belgila(r, mashina):
        oyda[turi(r)][oy_raqami(r["joylangan"])] += mashina
        kunda[r["joylangan"]] += 1

    def navbati(r):
        oy, sanoq = oy_raqami(r["joylangan"]), oyda[turi(r)]
        uzoqlik = min((abs(oy - o) for o, n in sanoq.items() if n // 40 > sanoq[oy] // 40), default=99)
        return sanoq[oy] // 40, -uzoqlik, -round(kutilgan(r) / 10), kunda[r["joylangan"]], -int(r["korishlar"])

    for r in oqi(VIDEOLAR):
        if r["holat"].startswith("ok") and any(s in r["sarlavha"].lower() for s in savdo_sozlari):
            belgila(r, max(int(r["mashina_soni"] or 0), 20))  # kam mashinali videolar bitta oyda to'planib qolmasin
    for i in range(min(soni, len(qatorlar))):
        r = min([r for r in qatorlar if turi(r) == (i % 8 != 7)] or qatorlar, key=navbati)
        qatorlar.remove(r)
        belgila(r, max(int(kutilgan(r)), 20))
        tanlangan.append(arxiv_videosi(r))
    return tanlangan


def arxiv_hisoboti(bor):
    oylar = {}
    for r in oqi(ARXIV):
        o = oylar.setdefault(r["joylangan"][:7], [0, 0])
        o[0] += 1
        o[1] += r["video_id"] in bor
    if not oylar:
        return
    jadval = ["### Eski \"real savdo\" videolari", "| Oy | Topildi | Bazada |", "|---|---|---|"]
    jadval += [f"| {oy} | {a} | {b} |" for oy, (a, b) in sorted(oylar.items(), reverse=True)]
    print("\n".join(jadval))
    if os.getenv("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write("\n".join(jadval) + "\n\n")


def arala(guruhlar):
    # ish yarmida to'xtab qolsa ham har turdan bo'lishi uchun tekis aralashtiriladi
    joylar = [((i + 0.5) / len(g), n, v) for n, g in enumerate(guruhlar) for i, v in enumerate(g)]
    return [v for _, _, v in sorted(joylar, key=lambda j: j[:2])]


def qolda_berilgan(link):
    vid = video_idsi(link)
    if not vid:
        raise ValueError("video ID topilmadi")
    eski = next((r for r in oqi(KORISHLAR) + oqi(ARXIV) if r["video_id"] == vid), None)  # birinchisida sana aniq
    if eski:
        return arxiv_videosi(eski) | {"qolda": True}
    try:
        info = json.loads(olish(OEMBED.format(vid)))
    except Exception:
        info = {}
    return {"id": vid, "kanal": info.get("author_name", "-"), "sarlavha": info.get("title", "-"), "joylangan": "-", "qolda": True}


def sozlar_royxati(fayl):
    return [s.strip().lower() for s in Path(fayl).read_text(encoding="utf-8").splitlines()
            if s.strip() and not s.startswith("#")]


def bajarilganlar():
    qatorlar = oqi(VIDEOLAR)
    # o'chirilgan yoki yopiq video limitni behuda yemasligi uchun 3 marta doimiy xatodan keyin olinmaydi
    xato = Counter(r["video_id"] for r in qatorlar if r["holat"].startswith("xato") and not vaqtinchalik_xato(r["holat"]))
    return {r["video_id"] for r in qatorlar if r["holat"].startswith(("ok", "uzun"))} | {v for v, n in xato.items() if n >= 3}


def yoz(fayl, sarlavhalar, qatorlar):
    yangi = not fayl.exists()
    with fayl.open("a", encoding="utf-8-sig" if yangi else "utf-8", newline="") as f:
        w = csv.writer(f, delimiter=";")
        if yangi:
            w.writerow(sarlavhalar)
        w.writerows(qatorlar)


def sorov_yoz(model, natija):
    yoz(SOROVLAR, ["vaqt", "model", "natija"], [[datetime.now(timezone.utc).isoformat(timespec="seconds"), model, natija]])


def limit_hisoboti():
    # kunlik limit Tinch okeani vaqti bilan yarim tunda yangilanadi
    kun_boshi = datetime.now(ZoneInfo("America/Los_Angeles")).replace(hour=0, minute=0, second=0, microsecond=0)
    hisob = {}
    if SOROVLAR.exists():
        with SOROVLAR.open(encoding="utf-8-sig", newline="") as f:
            for r in csv.DictReader(f, delimiter=";"):
                if datetime.fromisoformat(r["vaqt"]) >= kun_boshi:
                    h = hisob.setdefault(r["model"], {"jami": 0, "ok": 0, "band": 0, "limit": 0})
                    h["jami"] += r["natija"] != "limit"
                    h[r["natija"]] = h.get(r["natija"], 0) + 1
                    h["tugagan"] = r["natija"] == "limit"
    qatorlar = [f"### Gemini limiti ({kun_boshi.astimezone(TOSHKENT):%d.%m %H:%M} dan beri)", "",
                "| Model | Ishlatildi | Qoldi | Video o'tdi | Band | Holat |", "|---|---|---|---|---|---|"]
    for model, h in hisob.items():
        qatorlar.append(f"| {model} | {h['jami']} | ~{0 if h['tugagan'] else max(KUNLIK_LIMIT - h['jami'], 0)} | {h['ok']} | {h['band']} | {'limit tugagan' if h['tugagan'] else 'ochiq'} |")
    if not hisob:
        qatorlar.append("| - | 0 | - | 0 | 0 | bugun so'rov yuborilmagan |")
    qatorlar += ["", f"Keyingi yangilanish: {(kun_boshi + timedelta(days=1)).astimezone(TOSHKENT):%d.%m %H:%M} (Toshkent)"]
    print("\n".join(qatorlar))
    if os.getenv("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write("\n".join(qatorlar) + "\n")


def buzilgan(mashinalar):
    # ustunlar siljib ketgan javob: valyuta o'rnida boshqa maydon matni turadi
    yomon = sum(not re.fullmatch(r"-|\$|usd|(aqsh )?dollar[i]?|(mln |million )?(so.?m|sum)i?|yevro|euro", tozala(m.valyuta).lower()) for m in mashinalar)
    return yomon >= 2 and yomon * 4 >= len(mashinalar)


def mijoz_och():
    return genai.Client(http_options=types.HttpOptions(timeout=SOROV_VAQTI))


def yil_izohi(guruh):
    # ayrim modellar hozirni 2024-yil deb o'ylab, undan yangi mashinalarning hammasiga 2024 yozgan
    yil = max((int(v["joylangan"][:4]) for v in guruh if v["joylangan"] != "-"), default=date.today().year)
    return f"Video {yil}-yilda joylangan. Mashinalar orasida {yil - 2}, {yil - 1} va {yil}-yilgilari ham bo'lishi mumkin.\n\n"


def tahlil(client, model, shablon, guruh):
    # fps berilsa, helium videoni bo'laklab qayta-qayta ochmaydi, boshqa modellardek bir marta ko'radi
    korish, soni, qismlar = types.VideoMetadata(fps=1) if "helium" in model else None, len(guruh), []
    for i, v in enumerate(guruh, 1):
        if soni > 1:
            qismlar.append(types.Part(text=f"{i}-video:"))
        qismlar.append(types.Part(file_data=types.FileData(file_uri=f"https://www.youtube.com/watch?v={v['id']}"), video_metadata=korish))
    topshiriq = yil_izohi(guruh) + shablon
    if soni > 1:
        topshiriq = (f"Yuqorida {soni} ta alohida video berilgan. Har biri uchun alohida yozuv qaytar, yozuvlar tartibi videolar tartibi bilan bir xil "
                     "bo'lsin. Bir videodagi mashinani boshqasiga yozma, vaqtni har videoning o'z boshidan hisobla. "
                     "Har bir video uchun quyidagi topshiriqni to'liq bajar.\n\n" + topshiriq)
    javob = client.models.generate_content(
        model=model,
        contents=types.Content(parts=qismlar + [types.Part(text=topshiriq)]),
        config=types.GenerateContentConfig(response_mime_type="application/json", response_schema=Video if soni == 1 else list[Video]),
    )
    if javob.parsed is None:
        raise ValueError("bo'sh javob: " + (javob.text or "")[:150])
    natijalar = [javob.parsed] if soni == 1 else javob.parsed
    if len(natijalar) != soni or soni > 1 and not all(n.mashinalar for n in natijalar):
        raise ValueError(f"birlashtirilgan javob: {soni} ta videoga {[len(n.mashinalar) for n in natijalar]} ta mashina yozildi")
    u = javob.usage_metadata
    kirish = ((u.prompt_token_count or 0) + (getattr(u, "tool_use_prompt_token_count", None) or 0)) // soni if u else 0
    chiqish = ((u.candidates_token_count or 0) + (u.thoughts_token_count or 0)) // soni if u else 0
    for v, natija in zip(guruh, natijalar):
        n = len(natija.mashinalar)
        if buzilgan(natija.mashinalar):
            raise ValueError("buzilgan javob: ustunlar siljigan")
        if n < 3 and toqima(natija.mashinalar) and kirish > 50_000:
            raise ValueError("to'qima javob: uzun videoda 1-2 mashina, hamma katak to'la")
        if n < 8 and SOTILGAN.search(v["sarlavha"]) and kirish > 50_000:
            raise ValueError(f"chala javob: \"sotilgan mashinalar\" videosidan atigi {n} ta mashina yozildi")
    return natijalar, f"kirish {kirish}, chiqish {chiqish}" + (f", {soni} tasi birga" if soni > 1 else "")


def limit_xatosi(x):
    return "429" in str(x) or "RESOURCE_EXHAUSTED" in str(x)


def kvota_turi(x):
    return ", ".join(sorted(set(re.findall(r"quotaId['\"]?\s*:\s*['\"]([^'\"]+)", str(x))))) or "noma'lum"


def vaqtinchalik_xato(x):
    return limit_xatosi(x) or any(k in str(x) for k in ("500", "503", "504", "UNAVAILABLE", "INTERNAL", "timed out"))


NOL_MUMKIN = {"probeg", "boyalgan_detallar", "avariya"}


BOSH_SOZLAR = {"", "-", "_", "aytilmadi", "ko'rsatilmadi", "-float", "none", "null", "n/a", "aytilmagan", "ko'rsatilmagan", "aniqlanmagan", "--"}
NARXLAR = ("soralgan_narx", "oxirgi_narx", "xaridor_taklifi")
TELEFON = re.compile(r"\+?998[\s-]?\(?\d{2}\)?[\s-]?\d{3}[\s-]?\d{2}[\s-]?\d{2}(?!\d)|(?<!\d)\(?\d{2}\)?[\s-]\d{3}[\s-]?\d{2}[\s-]?\d{2}(?!\d)|(?<!\d)(?:33|50|55|77|88|9\d)\d{7}(?!\d)")


DAVLAT_RAQAMI = re.compile(r"\b(\d{2})\s?(?:[A-Z]\s?\d{3}(?:\s?[A-Z]{2})?|\d{3}\s?[A-Z]{3})\b|\b[A-Z] \d{3} [A-Z]{2}\b")


def shaxsiysiz(matn):
    # repo ochiq: telefon va davlat raqami saqlanmaydi, faqat viloyat kodi qoladi
    return DAVLAT_RAQAMI.sub(lambda m: f"{m[1]} [raqam]" if m[1] else "[raqam]", TELEFON.sub("[tel]", matn or ""))


def tozala(qiymat, maydon=""):
    q = (qiymat or "").strip()
    kichik = q.lower()
    if kichik in BOSH_SOZLAR or (q == "0" and maydon not in NOL_MUMKIN):
        return "-"
    if kichik in ("noma'lum", "nomalum") and maydon != "probeg":
        return "-"
    if kichik in ("yo'q", "yoq") and maydon != "avariya":
        return "0" if maydon == "boyalgan_detallar" else "-"
    return q if maydon in NARXLAR else shaxsiysiz(q)


PUL = NARXLAR + ("boshlangich_tolov", "kredit_qoldigi", "oylik_tolov")


def narx_tozala(qiymat):
    # to'liq so'mda yozilgan narx mln so'mga o'tkaziladi
    q = re.sub(r"\s|so'm", "", qiymat or "")
    return f"{int(q) / 1e6:g}" if q.isdigit() and len(q) >= 7 else qiymat


def mashina_qatori(m):
    q = {k: tozala(getattr(m, k), k) for k in MAYDONLAR}
    q.update({k: narx_tozala(q[k]) for k in PUL})
    if q["valyuta"].lower() in ("so'm", "som", "sum"):
        q["valyuta"] = "mln so'm"
    return list(q.values())


def toqima(mashinalar):
    # blogerlar har bir egadan hammasini so'ramaydi: shu uch maydon deyarli hamma mashinada to'la bo'lsa, model ularni o'zi to'qigan
    return bool(mashinalar) and all(sum(tozala(getattr(m, k), k) not in ("-", "noma'lum") for m in mashinalar) >= 0.8 * len(mashinalar)
                                    for k in ("sotish_sababi", "tolov_usuli", "hujjat"))


def andozani_ol(mashinalar):
    # "sotilgan mashinalar" videosida bloger faqat yili va narxini so'raydi: ustun hamma mashinada to'la va yarmidan ko'pi bir xil bo'lsa ("naqd", "yo'q", 0 km), uni model o'zi to'ldirgan
    n = len(mashinalar)
    for k in ("probeg", "boyalgan_detallar", "avariya", "tolov_usuli", "hujjat", "xaridor_taklifi"):
        qiymat = [tozala(getattr(m, k), k).lower() for m in mashinalar]
        if k == "xaridor_taklifi":  # taklif o'rniga sotilgan narxning o'zi takrorlangan
            qiymat = ["narxi" if q != "-" and q == tozala(m.oxirgi_narx).lower() else "-" for q, m in zip(qiymat, mashinalar)]
        elif qiymat.count("-") > 0.1 * n:
            continue
        andoza, soni = Counter(qiymat).most_common(1)[0] if n else ("-", 0)
        if n >= 10 and andoza != "-" and soni * 2 > n:
            for m, q in zip(mashinalar, qiymat):
                if q == andoza:
                    setattr(m, k, "-")


def hajmi():
    # kanalning bitta videosi o'rtacha necha token bo'ladi: qaysi videolar bitta so'rovga sig'ishi shunga qarab bilinadi
    jami = {}
    for r in oqi(VIDEOLAR):
        m = re.search(r"\[kirish (\d+)", r["holat"])
        if m:
            jami.setdefault(r["kanal"], []).append(int(m[1]))
    return {k: sum(x) // len(x) for k, x in jami.items()}


def unumi():
    # kanalning bitta videosidan o'rtacha nechta mashina chiqadi; videosi kam kanal o'rtacha 12 ga yaqin turadi
    soni = {}
    for r in oqi(VIDEOLAR):
        if r["holat"].startswith("ok"):
            soni.setdefault(r["kanal"], []).append(int(r["mashina_soni"] or 0))
    return {k: (sum(x) + 24) / (len(x) + 2) for k, x in soni.items()}


def saqla(v, holat, natija=None):
    meta = [v["id"], v["kanal"], v["sarlavha"], v["joylangan"]]
    if natija:
        if toqima(natija.mashinalar):
            holat += " [to'qima: faqat narxlar qoldirildi]"
            for m in natija.mashinalar:
                for k in set(MAYDONLAR) - ISHONCHLI:
                    setattr(m, k, "-")
        if SOTILGAN.search(v["sarlavha"]):
            andozani_ol(natija.mashinalar)
        holat += v.get("arxiv", "")
        yoz(MASHINALAR, META + ["olingan_sana", "bozor"] + MAYDONLAR,
            [meta + [tozala(natija.olingan_sana, "olingan_sana"), tozala(natija.bozor, "bozor")] + mashina_qatori(m) for m in natija.mashinalar])
        yoz(KUZATUVLAR, META + ["kuzatuv"], [meta + [shaxsiysiz(k)] for k in natija.kuzatuvlar])
    yoz(VIDEOLAR, META + ["holat", "mashina_soni", "ishlangan"],
        [meta + [holat, len(natija.mashinalar) if natija else 0, datetime.now(timezone.utc).isoformat(timespec="seconds")]])
    return holat


def ishla(modellar, shablon, tanlangan):
    # hamma model bir vaqtda ishlaydi, har biri navbatdan o'ziga video oladi: bittasi band bo'lsa, boshqalari kutib turmaydi
    mijoz = {m: mijoz_och() for m in modellar}
    navbat = [v | {"band": 0, "xato": set()} for v in tanlangan]
    tayyor, tugagan, limit_soni, ishda, otdi = dict.fromkeys(modellar, 0), set(), Counter(), {}, 0
    boshlandi = time.time()

    def xabar(model, matn, v):
        print(f"{datetime.now(TOSHKENT):%H:%M} {model} {matn} | {v['kanal']} | {v['sarlavha'][:90]}{' | eski, ' + v['joylangan'] if v.get('arxiv') else ''}")

    with ThreadPoolExecutor(len(modellar)) as hovuz:
        while True:
            vaqt_bor = time.time() - boshlandi < MUDDAT
            for model in modellar:
                if not vaqt_bor or model in tugagan or tayyor[model] > time.time() or any(m == model for m, _, _ in ishda.values()):
                    continue
                nomzod = [v for v in navbat if model not in v["xato"]]
                if nomzod:
                    # qisqa videolar ularni birlashtira oladigan modelga, qolganlari boshqa modellarga; o'zinikisi tugagani navbatdagisini oladi
                    v = next((v for v in nomzod if bool(v.get("hajm")) == (model == BIRLASHTIRADI)), nomzod[0])
                    guruh = [v]
                    if model == BIRLASHTIRADI and v.get("hajm"):
                        for u in nomzod:
                            if u is not v and u.get("hajm") and len(guruh) < BIRGA and sum(g["hajm"] for g in guruh) + u["hajm"] <= BIRGA_TOKEN:
                                guruh.append(u)
                    for u in guruh:
                        navbat.remove(u)
                    ishda[hovuz.submit(tahlil, mijoz[model], model, shablon, guruh)] = (model, guruh, time.time())
            if not ishda:
                if not vaqt_bor or not any(m not in tugagan and m not in v["xato"] for v in navbat for m in modellar):
                    break
                time.sleep(QADAM)
                continue
            for ish in wait(ishda, timeout=QADAM, return_when=FIRST_COMPLETED).done:
                model, guruh, boshi = ishda.pop(ish)
                x = ish.exception()
                # daqiqalik token limitiga tegmaslik uchun bitta modelga daqiqada bittadan ortiq video yuborilmaydi
                tayyor[model] = max(boshi + 65, time.time() + 10)
                sorov_yoz(model, "ok" if not x else "limit" if limit_xatosi(x) else "band" if vaqtinchalik_xato(x) else "xato")
                if not x:
                    natijalar, tokenlar = ish.result()
                    otdi, limit_soni[model] = otdi + len(guruh), 0
                    for v, natija in zip(guruh, natijalar):
                        xabar(model, f"ok, {len(natija.mashinalar)} ta mashina ({time.time() - boshi:.0f} s)", v)
                        print("  ", saqla(v, f"ok ({model}) [{tokenlar}]", natija))
                    continue
                holat, qaytadi, birga = f"xato ({model}): " + str(x)[:200].replace("\n", " "), True, f", {len(guruh)} tasi birga" if len(guruh) > 1 else ""
                if limit_xatosi(x):
                    kvota = kvota_turi(x)
                    xabar(model, f"limit: {kvota}", guruh[0])
                    limit_soni[model] += 1
                    tayyor[model] = time.time() + 60
                    if "PerDay" in kvota or limit_soni[model] >= 5:
                        tugagan.add(model)
                elif "404" in str(x) or "NOT_FOUND" in str(x):
                    xabar(model, "topilmadi, bu ishda boshqa ishlatilmaydi", guruh[0])
                    tugagan.add(model)
                elif vaqtinchalik_xato(x):
                    for v in guruh:
                        v["band"] += 1
                    qaytadi = max(v["band"] for v in guruh) < BAND_CHEGARA
                    tayyor[model] = time.time() + DAM
                    xabar(model, f"band ({time.time() - boshi:.0f} s{birga})", guruh[0])
                elif len(guruh) > 1:
                    for v in guruh:
                        v["hajm"] = 0  # endi yolg'iz yuboriladi
                    xabar(model, f"yaroqsiz javob{birga}, endi alohida yuboriladi: {str(x)[:120]}", guruh[0])
                elif "PERMISSION_DENIED" in str(x):
                    qaytadi = False  # video yopilgan yoki o'chirilgan, boshqa model ham ocholmaydi
                    xabar(model, "video yopiq, o'tkazib yuborildi", guruh[0])
                elif "exceeds the maximum number of tokens" in str(x):
                    holat, qaytadi = "uzun: video Gemini uchun juda uzun, qayta olinmaydi", False
                else:
                    guruh[0]["xato"].add(model)
                    qaytadi = any(m not in guruh[0]["xato"] and m not in tugagan for m in modellar)
                    xabar(model, f"yaroqsiz javob: {str(x)[:120]}", guruh[0])
                for v in reversed(guruh):
                    if qaytadi:
                        navbat.insert(3, v)
                    else:
                        print("  ", saqla(v, holat))
    print(f"Tugadi: {otdi} ta video o'tdi, {len(navbat)} tasi keyingi ishga tushirishga qoldi ({(time.time() - boshlandi) / 60:.0f} daqiqa).")


def main():
    kunlar = int(os.getenv("KUNLAR") or 7)
    maks = int(os.getenv("MAKS") or 15)
    diler_maks = int(os.getenv("DILER") or 3)
    arxiv_soni = int(os.getenv("ARXIV") or 4)
    modellar = [m.strip() for m in (os.getenv("MODEL") or "gemini-helium,gemini-4-hydrogen,gemini-3.8-flash,gemini-3.6-flash").split(",") if m.strip()]
    linklar = (os.getenv("LINKLAR") or "").split() + [q.split()[0] for q in Path("navbat.txt").read_text(encoding="utf-8").splitlines()
                                                       if q.strip() and not q.startswith("#")]

    DATA.mkdir(exist_ok=True)
    shablon = Path("shablon.txt").read_text(encoding="utf-8")
    bozor_sozlari = sozlar_royxati("bozor_sozlar.txt")
    savdo_sozlari = sozlar_royxati("savdo_sozlar.txt")
    sozlar = sozlar_royxati("kalit_sozlar.txt") + bozor_sozlari + savdo_sozlari
    istisno = sozlar_royxati("istisno_sozlar.txt")
    kesh = json.loads(KANAL_ID.read_text(encoding="utf-8")) if KANAL_ID.exists() else {}
    chegara = datetime.now(timezone.utc) - timedelta(days=kunlar)

    navbat, kanaldan = [], []
    for link in linklar:
        try:
            navbat.append(qolda_berilgan(link))
        except Exception as x:
            print("Link xatosi:", link, x)
    for qator in Path("kanallar.txt").read_text(encoding="utf-8").splitlines():
        manzil = qator.split("#")[0].strip()
        if not manzil:
            continue
        try:
            kid, yol = kanal_idsi(manzil, kesh), "RSS"
            try:
                kanal, videolar = kanal_videolari(kid, chegara)
            except Exception as x:
                print(f"  RSS ishlamadi ({x}), yt-dlp bilan olinadi: {manzil}")
                kanal, videolar, yol = *kanal_videolari_ytdlp(kid, chegara), "yt-dlp"
            mos = 0
            for v in videolar:
                sarlavha = v["sarlavha"].lower()
                if any(s in sarlavha for s in sozlar) and not any(s in sarlavha for s in istisno):
                    v["savdo"] = any(s in sarlavha for s in savdo_sozlari)
                    v["bozor_videosi"] = v["savdo"] or any(s in sarlavha for s in bozor_sozlari)
                    kanaldan.append(v)
                    mos += 1
            print(f"Kanal: {kanal} | {manzil} | {yol} | yangi video {len(videolar)}, mos {mos}")
        except Exception as x:
            print("Kanal xatosi:", manzil, x)
    try:
        arxivni_yangila(kesh, savdo_sozlari, istisno)
    except Exception as x:
        print("Arxiv yangilanmadi:", x)
    KANAL_ID.write_text(json.dumps(kesh, ensure_ascii=False, indent=1), encoding="utf-8")
    korishlarni_yoz()
    try:
        kanal_qidir(set(kesh.values()), sozlar, istisno)
    except Exception as x:
        print("Kanal qidiruvi ishlamadi:", x)
    # bir kunda joylanganlardan ko'p ko'rilgani oldin
    kanaldan.sort(key=lambda v: (v["joylangan"], KORISH.get(v["id"], (0, 0, 0, 0))[3]), reverse=True)
    bor, tanlangan, sarlavhalar, diler_soni = bajarilganlar(), [], set(), 0
    # avval har kanaldan 2 tadan, keyin yana 2 tadan: bitta kanal navbatni egallab olmasin
    soni = {}
    for v in kanaldan:
        if v["id"] not in bor:
            v["davra"] = soni.get(v["kanal"], 0) // 2
            soni[v["kanal"]] = soni.get(v["kanal"], 0) + 1
    unum = unumi()
    kanaldan = sorted((v for v in kanaldan if "davra" in v), key=lambda v: (v["davra"], -unum.get(v["kanal"], 12)))
    navbat += [v for v in kanaldan if v["bozor_videosi"]] + [v for v in kanaldan if not v["bozor_videosi"]]
    for v in navbat:
        kalit = (v["kanal"], v["sarlavha"])
        if v["id"] not in bor and kalit not in sarlavhalar:
            if not v.get("bozor_videosi", True):
                if diler_soni >= diler_maks:
                    continue
                diler_soni += 1
            bor.add(v["id"])
            sarlavhalar.add(kalit)
            tanlangan.append(v)
    # 15 videodan 3 tasi yangi "real savdo", 4 tasi eski, qolgani oddiy bozor; oddiysi yetmasa, joyini eskilari to'ldiradi
    qolda = [v for v in tanlangan if v.get("qolda")][:maks]
    qolgan = [v for v in tanlangan if not v.get("qolda")]
    savdo = [v for v in qolgan if v.get("savdo") and SOTILGAN.search(v["sarlavha"])]
    # "real savdo" videolari uzun va mashinasi kam, shuning uchun bittadan ortiq olinmaydi
    savdo = (savdo + [v for v in qolgan if v.get("savdo") and v not in savdo][:1])[:maks // 5]
    oddiy = [v for v in qolgan if not v.get("savdo")]
    joy = max(maks - len(qolda) - len(savdo), 0)
    arxiv = arxivdan(min(max(arxiv_soni, joy - len(oddiy)), joy), bor, chegara.date().isoformat(), savdo_sozlari) if arxiv_soni else []
    oddiy, hajm = oddiy[:joy - len(arxiv)], hajmi()
    for v in oddiy:
        v["hajm"] = hajm.get(v["kanal"], 0)
    tanlangan = (qolda + arala([oddiy, arxiv, savdo]))[:maks]
    arxiv_hisoboti(bajarilganlar())
    print(f"Ishlanadigan videolar: {len(tanlangan)} (tanlangan {len(qolda)}, oddiy {len(oddiy)}, yangi savdo {len(savdo)}, eski savdo {len(arxiv)})")

    ishla(modellar, shablon, tanlangan)


if __name__ == "__main__":
    try:
        main()
    finally:
        limit_hisoboti()
