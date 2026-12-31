# Bozor videolari

Dastur kanallar ro'yxatidagi yangi mashina bozori videolarini topadi, har birini Gemini API'ga yuboradi va natijani `data/` papkasiga yozadi.

## Fayllar

| Fayl | Vazifasi |
|---|---|
| `bozor.py` | Asosiy dastur |
| `shablon.txt` | Gemini'ga beriladigan shablon. Dasturga tegmasdan shu faylni o'zgartirsa bo'ladi |
| `kanallar.txt` | Kuzatiladigan kanallar. Har qatorda kanal linki, kanal ID (UC...) yoki shu kanalning istalgan video linki |
| `kalit_sozlar.txt` | Sarlavhasida shu so'zlardan biri bor videolar olinadi |
| `savdo_sozlar.txt` | Sarlavhasida shu so'zlar bor "real savdo" videolari alohida ulush bilan olinadi |
| `arxiv_kanallar.txt` | Eski "real savdo" va "sotilgan mashinalar" videolari shu kanallardan qidiriladi. Kanal qo'shsangiz, `data/arxiv.csv` ni o'chiring, keyingi ishda ro'yxat qaytadan yig'iladi |
| `navbat.txt` | Birinchi navbatda olinadigan videolar, har qatorda bitta link. Bazaga tushgani qayta olinmaydi |
| `requirements.txt` | Kerakli Python kutubxonalari |
| `.github/workflows/bozor.yml` | GitHub'dagi "Run workflow" tugmasi |

## Bir martalik sozlash

1. https://aistudio.google.com/apikey sahifasida "Create API key" tugmasini bosib, kalitni nusxalang.
2. GitHub'da yangi **Private** repo oching.
3. Repo → Settings → Secrets and variables → Actions → New repository secret. Name: `GEMINI_API_KEY`, Secret: kalitingiz.
4. Shu papkadagi hamma fayllarni repoga yuklang (Add file → Upload files). `.github` papkasi ham yuklanganini tekshiring.
5. `kanallar.txt` ichida "linkini qo'ying" deb yozilgan kanallar uchun istalgan video linkini qo'ying.

## Ishga tushirish

Actions → "Bozor videolari" → Run workflow. Maydonlar:

- `kunlar`: oxirgi necha kunda joylangan videolar olinsin (standart 7).
- `maks`: bir marta ishga tushganda nechta video ishlansin (standart 70). Hamma model bir vaqtda ishlaydi, har birining bepul limiti kuniga 20 so'rov. `gemini-4-hydrogen` 3 tagacha qisqa videoni bitta so'rovda o'qiydi.
- `arxiv`: nechtasi eski "real savdo" videosi bo'lsin (standart 25). Avval butun yil siyrak, keyin oralari to'ladi.
- `linklar`: ro'yxatda yo'q kanaldan bitta-ikkita video kerak bo'lsa, linklarini bo'sh joy bilan yozing.
- `model`: Gemini modeli. "Model topilmadi" xatosi chiqsa, shu yerga boshqa model nomini yozing.

## Natijalar (`data/` papkasi)

| Fayl | Ichida |
|---|---|
| `mashinalar.csv` | Har bir mashina bitta qator |
| `kuzatuvlar.csv` | Shablonga sig'magan kuzatuvlar, vaqti bilan |
| `videolar.csv` | Qaysi video qachon ishlandi, holati (ok yoki xato) |
| `arxiv.csv` | Eski "real savdo" videolari ro'yxati, haftada bir yangilanadi |
| `kanal_id.json` | Kanal ID'lari xotirasi, har safar qayta qidirmaslik uchun |

Bir marta "ok" bo'lgan video qayta ishlanmaydi. Xato bo'lganlari keyingi safar qayta urinib ko'riladi.

Telefon va davlat raqamlari saqlanmaydi: `[tel]`, `60 [raqam]` (viloyat kodi qoladi).
