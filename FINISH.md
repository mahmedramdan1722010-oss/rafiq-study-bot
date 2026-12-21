# الحالة وخطوات الإنهاء — بوت رفيق الدراسة

## اللي خلص

- **الكود كامل ومتجرّب**: ٢١ زرار في القائمة الرئيسية (٧ أدوات + ١٢ ميزة بأسماء الموقع حرفيًا + رفيق AI + لينك الموقع).
- **منشور على Render** (خطة مجانية): https://rafiq-study-bot.onrender.com — `/health` بيرجّع `menu_buttons: 21`.
- **متغيرات البيئة متظبطة** على السيرفر: `GROQ_API_KEY`, `CF_TOKEN`, `CF_ACCOUNT_IDS`, `WEBHOOK_SECRET`, `TELEGRAM_SECRET_TOKEN`, `SITE_URL`, `OWNER_ID`, `TEXT_MODEL`.
- **الويبهوك محمي**: بيرفض أي طلب من غير الهيدر السري (`X-Telegram-Bot-Api-Secret-Token`)، وبيرجّع 403.
- اتجرّب محليًا بالكامل: نص عربي، صورة صفحة (OCR)، PDF نصي، PDF سكانر، فويس، كروت، اختبار تفاعلي بنتيجة ونقاط ضعف، خريطة ذهنية، ملخص ٣ مستويات، أسئلة محلولة، أمثلة، شرح مبسط، شرح الغلط، رفيق AI.

## الفاضي — خطوة واحدة

**توكن البوت من BotFather.**

1. حمو يفتح @BotFather → `/newbot` → الاسم: رفيق الدراسة → اليوزرنيم: RafiqStudyBot (أو أي يوزرنيم ينتهي بـ bot).
2. ينسخ التوكن ويحطه في الفولت:
   https://app.instinct.com/session/vault/fill?r=request_SI642G4K7AR4RM4BZHQIWLY7CU3VZ3TA&src=web

## بعد ما التوكن يدخل

1. `tools vault write-file --key password --name "Telegram bot token - Rafiq al-Dirasa bot" --return-channel app_chat`
   (لو رجّع `approval_url` ابعته لـ main زي ما هو)
2. شغّل `live_test.sh` (بيرفع `BOT_TOKEN` على سيرفس `srv-dcjv0hk0916s73c5js10` من غير ما يمسح باقي المتغيرات، وينشر، ويستنى `live`، ويتشيك على `/health` و`getMe` و`getWebhookInfo`).
3. التيست الحي: POST على `https://rafiq-study-bot.onrender.com/tg/<WEBHOOK_SECRET>` بالهيدر `X-Telegram-Bot-Api-Secret-Token`، مرتين: نص درس عربي، وصورة صفحة — لـ chat id `8668731985`.
   - الإرسال الحقيقي محتاج حمو يدوس Start في البوت الأول، وإلا Telegram بيرجّع 403 `bot can't initiate conversation`.
4. بلّغ main بـ @username ونتيجة التيست.

## حدود لازم تتقال بصراحة

- **Render المجاني بينوّم السيرفر بعد ١٥ دقيقة سكون** → أول رسالة بعد السكون بتاخد ~٤٠ ثانية. مع ٥ بوتات على نفس الحساب المجاني مينفعش نخليه صاحي ٢٤ ساعة.
- **Groq المجاني ٨٠٠٠ توكن/دقيقة** → استخدام متكرر بسرعة بيستنى ٥-١٠ ثواني ويعيد المحاولة تلقائيًا (البوت مش بيقع، بس مش فوري). الحل: ترقية Groq أو مفتاح Gemini.
- **OCR الصور** على Cloudflare Workers AI بحصة مجانية يومية (١٠٠٠٠ نيورون) — ممكن تخلص. لو خلصت البوت بيقول للطالب يبعت نص/PDF. الحل الدائم: مفتاح Gemini.
- **الإخراج الصوتي** (البوت يقرأ بصوت) مش متاح: موديل الصوت العربي على Groq محتاج حمو يقبل شروطه في كونسول Groq، ومفيش صوت عربي على Cloudflare. الإدخال الصوتي شغال.
- البوت **مساعد مذاكرة**: مكتوب في `/start` وفي `/help` وفي كل حزمة إنه مش بيعمل الواجب ومش خدمة رسمية تابعة لأي مدرسة.
