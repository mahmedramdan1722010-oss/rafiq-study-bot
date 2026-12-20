#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Local test of the AI pipeline (no Telegram)."""
import os, sys, json, time
os.environ["BOT_TOKEN"] = ""
os.environ["GROQ_API_KEY"] = open("/home/sandbox/.vault/groq-api-key-db96a8/password").read().strip()
os.environ["CF_TOKEN"] = open("/home/sandbox/.vault/cloudflare-workers-token-26826f/password").read().strip()
os.environ["CF_ACCOUNT_ID"] = "8778d4e56f57e565079a61e2f6b3c46a"
sys.path.insert(0, "/downloads/rafiq-bot")
import app as bot

LESSON = """الخلية هي وحدة بناء الكائن الحي، وهي أصغر تركيب قادر على أداء وظائف الحياة.
تتكون الخلية من عدة أجزاء لكل منها وظيفة محددة:
الغشاء البلازمي: غشاء رقيق يحيط بالخلية وينظم دخول وخروج المواد منها وإليها، ويتكون من طبقتين من الدهون الفوسفاتية مع بروتينات.
السيتوبلازم: مادة هلامية شبه شفافة تملأ الخلية وتحتوي على العضيات، وفيها تحدث معظم التفاعلات الكيميائية.
النواة: تحتوي على المادة الوراثية DNA، وتنظم جميع أنشطة الخلية، ويحيط بها غشاء نووي به ثقوب تسمح بمرور المواد.
الميتوكوندريا: تسمى بيت طاقة الخلية، وفيها تحدث عملية التنفس الخلوي لإنتاج الطاقة في صورة ATP.
الرايبوسومات: تقوم بتصنيع البروتينات، وتوجد حرة في السيتوبلازم أو ملتصقة على الشبكة الإندوبلازمية.
الشبكة الإندوبلازمية: شبكة من الأنابيب تنقل المواد داخل الخلية، وتوجد في نوعين: خشنة عليها رايبوسومات، وملساء بدونها.
أجسام جولجي: تعمل على تجميع وتعبئة وإفراز المواد خارج الخلية.
الليسوسومات: تحتوي على إنزيمات هاضمة تحلل المواد الكبيرة والخلية التالفة.
البلاستيدات الخضراء: توجد في الخلايا النباتية فقط، وتحتوي على الكلوروفيل اللازم لعملية البناء الضوئي.
الفرق بين الخلية النباتية والخلية الحيوانية: الخلية النباتية بها جدار خلوي من السليلوز وبلاستيدات خضراء وفجوة عصارية كبيرة، بينما الخلية الحيوانية تفتقد الجدار الخلوي والبلاستيدات، ولها فجوات صغيرة متعددة."""

t0 = time.time()
pack = bot.build_study_pack(LESSON, "نص")
dt = time.time() - t0
print("ELAPSED %.1fs" % dt)
print("TITLE:", pack["title"])
print("NOTE:", pack["note"])
print("SUMMARY POINTS:", len(pack["summary"]))
for s in pack["summary"]:
    print("  -", s)
print("CARDS:", len(pack["flashcards"]))
for c in pack["flashcards"][:3]:
    print("  Q:", c["q"], "| A:", c["a"][:80])
print("QUIZ:", len(pack["quiz"]))
for q in pack["quiz"][:3]:
    print("  Q:", q["q"])
    for i, o in enumerate(q["options"]):
        print("     ", "ABCD"[i], o, "  <== answer" if i == q["answer_index"] else "")
    print("      explain:", q["explain"][:120])
json.dump(pack, open("/tmp/pack.json", "w"), ensure_ascii=False, indent=1)
