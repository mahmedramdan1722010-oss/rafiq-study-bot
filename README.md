# بوت رفيق الدراسة — Rafiq al-Dirasa Telegram bot

بوت تليجرام لمنصة **رفيق الدراسة** (https://study-budd-u4ns.zai-ai.site).

الطالب يبعت الدرس كنص، صورة صفحة، PDF، أو رسالة صوتية — والبوت يرجّع بالعربي:
ملخص 📌 + كروت مراجعة 🃏 + أسئلة تدريب بإجاباتها ❓، وزر يفتح المنصة.

> ⚠️ البوت مساعد مذاكرة: لا يؤدّي الواجبات نيابة عن الطالب، وليس خدمة رسمية تابعة لأي مدرسة أو وزارة.

## المكوّنات

| جزء | التقنية |
| --- | --- |
| الويب هوك + الخدمة | Flask + gunicorn على Render (خطة مجانية) |
| الملخص/الكروت/الأسئلة | Groq — `openai/gpt-oss-120b` (JSON mode) |
| قراءة الصور (OCR عربي) | Cloudflare Workers AI — `@cf/mistralai/mistral-small-3.1-24b-instruct` |
| الرسائل الصوتية | Groq — `whisper-large-v3-turbo` |
| استخراج نص PDF | pypdf |

## المسارات

- `GET /` — صفحة حالة بسيطة
- `GET /health` — JSON: uptime، الموديلات، عدد الجلسات
- `POST /tg/<WEBHOOK_SECRET>` — ويب هوك تليجرام (يرد 200 فورًا ويعالج في ثريد)

## متغيرات البيئة على Render

| المتغير | الوصف |
| --- | --- |
| `BOT_TOKEN` | توكن البوت من BotFather |
| `GROQ_API_KEY` | مفتاح Groq |
| `CF_TOKEN` | توكن Cloudflare بصلاحية Workers AI |
| `CF_ACCOUNT_IDS` | معرّفات حسابات Cloudflare (مفصولة بفاصلة) — تُجرَّب بالترتيب |
| `WEBHOOK_SECRET` | سر المسار `/tg/<secret>` |
| `TELEGRAM_SECRET_TOKEN` | اختياري — يُتحقق منه في هيدر `X-Telegram-Bot-Api-Secret-Token` |
| `SITE_URL` | رابط المنصة |
| `OWNER_ID` | اختياري — آيدي تليجرام للمطور |

البوت يعيد تسجيل الويب هوك تلقائيًا عند كل تشغيل عبر `RENDER_EXTERNAL_URL`.

## الحدود

- 10 طلبات / 5 دقايق لكل مستخدم، و80 طلب / يوم.
- نص الدرس حتى ~14000 حرف.
- PDF: أول 40 صفحة، ولازم يكون نص (مش سكانر).

## تشغيل محلي

```bash
pip install -r requirements.txt
BOT_TOKEN=... GROQ_API_KEY=... CF_TOKEN=... CF_ACCOUNT_IDS=... python app.py
```
