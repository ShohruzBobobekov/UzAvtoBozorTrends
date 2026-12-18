# Bozor videolari

Dastur kanallar ro'yxatidagi yangi mashina bozori videolarini topadi, har birini Gemini API'ga yuboradi va natijani `data/` papkasiga yozadi.

## Fayllar

| Fayl | Vazifasi |
|---|---|
| `bozor.py` | Asosiy dastur |
| `shablon.txt` | Gemini'ga beriladigan shablon. Dasturga tegmasdan shu faylni o'zgartirsa bo'ladi |
| `kanallar.txt` | Kuzatiladigan kanallar. Har qatorda kanal linki, kanal ID (UC...) yoki shu kanalning istalgan video linki |
| `kalit_sozlar.txt` | Sarlavhasida shu so'zlardan biri bor videolar olinadi |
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
- `maks`: bir marta ishga tushganda nechta video ishlansin (standart 15). Bepul tarif kuniga 8 soat video.
- `linklar`: ro'yxatda yo'q kanaldan bitta-ikkita video kerak bo'lsa, linklarini bo'sh joy bilan yozing.
- `model`: Gemini modeli. "Model topilmadi" xatosi chiqsa, shu yerga boshqa model nomini yozing.

## Natijalar (`data/` papkasi)

| Fayl | Ichida |
|---|---|
| `mashinalar.csv` | Har bir mashina bitta qator |
| `kuzatuvlar.csv` | Shablonga sig'magan kuzatuvlar, vaqti bilan |
| `videolar.csv` | Qaysi video qachon ishlandi, holati (ok yoki xato) |
| `kanal_id.json` | Kanal ID'lari xotirasi, har safar qayta qidirmaslik uchun |

Bir marta "ok" bo'lgan video qayta ishlanmaydi. Xato bo'lganlari keyingi safar qayta urinib ko'riladi.
