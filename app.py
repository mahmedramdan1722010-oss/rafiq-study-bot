#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
بوت رفيق الدراسة — Telegram study bot for https://study-budd-u4ns.zai-ai.site
21-button main menu: the 7 tools + 12 AI features of the site + رفيق AI + the site itself.
"""
import os
import io
import re
import json
import time
import base64
import html
import random
import string
import logging
import threading
import requests
from flask import Flask, request, jsonify

# ---------------------------------------------------------------- config
BOT_TOKEN = os.environ.get("BOT_TOKEN", "").strip()
WEBHOOK_SECRET = os.environ.get("WEBHOOK_SECRET", "").strip() or "rafiq"
WEBHOOK_TOKEN = os.environ.get("TELEGRAM_SECRET_TOKEN", "").strip()
GROQ_KEY = os.environ.get("GROQ_API_KEY", "").strip()
CF_TOKEN = os.environ.get("CF_TOKEN", "").strip()
CF_ACCOUNTS = [a.strip() for a in os.environ.get(
    "CF_ACCOUNT_IDS", "6f131c8e40ccbd7c02355462ea470e53,8778d4e56f57e565079a61e2f6b3c46a").split(",") if a.strip()]
SITE_URL = os.environ.get("SITE_URL", "https://study-budd-u4ns.zai-ai.site").strip().rstrip("/")
OWNER_ID = os.environ.get("OWNER_ID", "").strip()
TEXT_MODEL = os.environ.get("TEXT_MODEL", "openai/gpt-oss-120b").strip()
VISION_MODEL = os.environ.get("VISION_MODEL", "@cf/mistralai/mistral-small-3.1-24b-instruct").strip()

API = "https://api.telegram.org/bot%s/" % BOT_TOKEN
GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
CF_URL = "https://api.cloudflare.com/client/v4/accounts/%s/ai/run/%s"

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("rafiq")

app = Flask(__name__)

STARTED_AT = time.time()
SESSIONS = {}          # chat_id -> {"sid","cards","quiz","wrong","title","last_text","summary"}
PENDING = {}           # chat_id -> mode key waiting for content
RATE = {}
SEEN_UPDATES = []
LOCKS = {"seen": threading.Lock(), "rate": threading.Lock(), "sess": threading.Lock()}

LIMIT_PER_5MIN = 15
LIMIT_PER_DAY = 120
MAX_LESSON_CHARS = 9000

DISCLAIMER = ("⚠️ أنا مساعد مذاكرة — مش بعمل الواجب بدالك، وملخصاتي وأسئلتي "
              "أدوات تساعدك تفهم وتراجع. ومش خدمة رسمية تابعة لأي مدرسة أو وزارة.")

LETTERS = ["أ", "ب", "ج", "د"]

# ---------------------------------------------------------------- menu (21 buttons)
# key, label, kind, target/gen
MENU = [
    # ---- 7 أدوات (أسماء الموقع حرفيًا)
    {"key": "mindmap",   "label": "🗺️ خرائط ذهنية تفاعلية",   "kind": "chat", "gen": "mindmap",
     "ask": "🗺️ ابعت الدرس اللي عايز خريطة ذهنية ليه — نص أو صورة أو PDF."},
    {"key": "flashcards", "label": "🃏 بطاقات حفظ ذكية",        "kind": "chat", "gen": "cards",
     "ask": "🃏 ابعت الدرس وأنا أعملك بطاقات سؤال/إجابة."},
    {"key": "summaries", "label": "📝 ملخصات بثلاثة مستويات",   "kind": "chat", "gen": "summary3",
     "ask": "📝 ابعت الدرس وأنا ألخصه بثلاثة مستويات: مختصر ومتوسط وتفصيلي."},
    {"key": "solved",    "label": "✅ أسئلة محلولة تُعلّمك",     "kind": "chat", "gen": "solved",
     "ask": "✅ ابعت الدرس وأنا أعملك أسئلة محلولة بخطوات الحل."},
    {"key": "exercises", "label": "🏋️ تدريبات على مستواك",       "kind": "chat", "gen": "exercises",
     "ask": "🏋️ ابعت الدرس وأنا أعملك تدريبات تناسب مرحلتك."},
    {"key": "quizzes",   "label": "🧪 اختبارات تفاعلية",         "kind": "chat", "gen": "quiz",
     "ask": "🧪 ابعت الدرس وأنا أعملك اختبار تفاعلي بتصحيح فوري."},
    {"key": "review",    "label": "🔁 مراجعة ذكية متباعدة",     "kind": "url",  "url": SITE_URL + "/dashboard/review"},
    # ---- 12 ميزة (أسماء الموقع حرفيًا)
    {"key": "simplify",  "label": "💡 اشرح لي ببساطة",           "kind": "chat", "gen": "simplify",
     "ask": "💡 ابعت الفكرة أو الدرس اللي عايزه ببساطة، وأنا أشرحهولك بأسهل طريقة."},
    {"key": "askpart",   "label": "🔍 اسأل عن أي جزء",           "kind": "chat", "gen": "askpart",
     "ask": "🔍 اكتب سؤالك، ولو ليه علاقة بدرس معين ابعت الدرس وسؤالك مع بعض."},
    {"key": "examples",  "label": "🧩 أمثلة تطبيقية",            "kind": "chat", "gen": "examples",
     "ask": "🧩 ابعت الدرس وأنا أعملك أمثلة تطبيقية من واقع الحياة."},
    {"key": "voice",     "label": "🔊 التعلم بالصوت",            "kind": "chat", "gen": "voice",
     "ask": "🔊 ابعتلي الدرس بصوتك (رسالة صوتية) وأنا أفرغه وأذاكره لك."},
    {"key": "weakness",  "label": "📉 اكتشف نقاط ضعفك",          "kind": "chat", "gen": "weakness", "ask": None},
    {"key": "challenge", "label": "🎯 تحدي المعلومات اليومي",    "kind": "chat", "gen": "challenge",
     "ask": "🎯 ابعت الموضوع أو الدرس اللي تحب أتحداك فيه النهاردة (٥ أسئلة)."},
    {"key": "everything", "label": "📚 Study Everything",        "kind": "url",  "url": SITE_URL + "/dashboard/upload"},
    {"key": "mistake",   "label": "🩹 Explain My Mistake",       "kind": "chat", "gen": "mistake",
     "ask": "🩹 ابعت السؤال وإجابتك اللي غلطت فيها، وأنا أوريك الغلط فين وإزاي تتجنبه."},
    {"key": "oneclick",  "label": "⚡ One-Click Study",          "kind": "chat", "gen": "pack",
     "ask": "⚡ ابعت الدرس مرة واحدة، وأنا أطلعلك ملخص + كروت + أسئلة في حزمة كاملة."},
    {"key": "path",      "label": "🛤️ Smart Learning Path",      "kind": "url",  "url": SITE_URL + "/dashboard/plan"},
    {"key": "adaptive",  "label": "🎚️ Adaptive Tests",           "kind": "url",  "url": SITE_URL + "/dashboard/quizzes"},
    {"key": "analytics", "label": "📊 Learning Analytics",       "kind": "url",  "url": SITE_URL + "/dashboard/stats"},
    # ---- + الزرارين
    {"key": "rafiqai",   "label": "🤖 رفيق AI",                  "kind": "chat", "gen": "assistant",
     "ask": "🤖 أنا رفيق AI. اسألني أي حاجة في دراستك — شرح، مسألة، أو مفهوم مش واضح."},
    {"key": "site",      "label": "🌐 فتح رفيق الدراسة",         "kind": "url",  "url": SITE_URL},
]
MODE_BY_KEY = {m["key"]: m for m in MENU}


def menu_rows():
    rows = []
    for i in range(0, len(MENU), 2):
        pair = MENU[i:i + 2]
        row = []
        for m in pair:
            if m["kind"] == "url":
                row.append({"text": m["label"], "url": m["url"], "style": "primary"})
            else:
                row.append({"text": m["label"], "callback_data": "m:" + m["key"], "style": "success"})
        rows.append(row)
    return rows

# ---------------------------------------------------------------- telegram
def tg(method, **params):
    try:
        r = requests.post(API + method, json=params, timeout=30)
        data = r.json()
        if not data.get("ok"):
            log.warning("tg %s failed: %s", method, str(data)[:300])
        return data
    except Exception as e:
        log.warning("tg %s error: %s", method, e)
        return {"ok": False, "error": str(e)}


def send(chat_id, text, keyboard=None, preview=False):
    chunks = split_text(text)
    last = None
    for i, chunk in enumerate(chunks):
        params = {"chat_id": chat_id, "text": chunk, "parse_mode": "HTML",
                  "disable_web_page_preview": not preview}
        if keyboard and i == len(chunks) - 1:
            params["reply_markup"] = {"inline_keyboard": keyboard}
        last = tg("sendMessage", **params)
        if i < len(chunks) - 1:
            time.sleep(0.3)
    return last


def split_text(text, limit=3900):
    text = text or ""
    if len(text) <= limit:
        return [text]
    parts, buf = [], ""
    for line in text.split("\n"):
        while len(line) > limit:
            if buf:
                parts.append(buf); buf = ""
            parts.append(line[:limit]); line = line[limit:]
        if len(buf) + len(line) + 1 > limit:
            parts.append(buf); buf = line
        else:
            buf = (buf + "\n" + line) if buf else line
    if buf:
        parts.append(buf)
    return parts


def esc(s):
    return html.escape(str(s or ""))


SAFE = re.compile(r"</?(b|i|u|s|code|pre|blockquote|a)(\s+href=\"[^\"]*\")?\s*/?>", re.I)


def sanitize_html(s):
    """Keep only the Telegram-safe tags the model is allowed to use."""
    s = re.sub(r"<br\s*/?>", "\n", s, flags=re.I)
    s = re.sub(r"<li[^>]*>", "\n• ", s, flags=re.I)
    s = re.sub(r"</li>", "", s, flags=re.I)
    s = re.sub(r"</?(ul|ol|p|div|span|h[1-6]|table|tr|td|th)[^>]*>", "", s, flags=re.I)
    s = re.sub(r"\n{3,}", "\n\n", s)
    out, pos = [], 0
    for m in SAFE.finditer(s):
        out.append(html.escape(s[pos:m.start()], quote=False))
        tag = m.group(0)
        if re.match(r"</?(code|pre|b|i|u|s|blockquote)", tag, re.I):
            out.append(tag)
        elif tag.lower().startswith("<a "):
            href = re.search(r'href="([^"]*)"', tag)
            if href and href.group(1).startswith(("http://", "https://", "tg://")):
                out.append('<a href="%s">' % href.group(1))
            else:
                out.append("")
        pos = m.end()
    out.append(html.escape(s[pos:], quote=False))
    return "".join(out)


def strip_md(s):
    s = re.sub(r"```[a-zA-Z]*\n?", "", s)
    return s.replace("```", "").strip()

# ---------------------------------------------------------------- ai
BASE_RULES = """أنت «رفيق الدراسة»، مساعد دراسي عربي للمرحلات المدرسية والجامعية.
قواعد:
1. اعتمد على المحتوى اللي بيبعته الطالب. لو مش موجود، قول إنك محتاج الدرس.
2. أنت مساعد مذاكرة، مش منفّذ واجبات: علّم الطالب، متعملش الواجب بدله.
3. اكتب بعربية واضحة وسهلة، وبنفس مصطلحات الدرس.
4. لو النص مش درس (إعلان/نص عشوائي)، قول كده بصراحة.
5. التنسيق بـ HTML بسيط فقط: <b> و <i> و <code>. ممنوع Markdown أو نجوم أو شبكات. ممنوع <br>."""

PROMPTS = {
    "mindmap": """اعمل خريطة ذهنية نصية للدرس:
السطر الأول: <b>عنوان الدرس</b>
بعدين الفروع الرئيسية (٤ لـ ٧) بالشكل:
├─ <b>الفرع</b>
│   • نقطة
│   • نقطة
└─ <b>الفرع الأخير</b>
    • نقطة
كل فرع تحته ٢ لـ ٤ نقاط قصيرة. خليك ملتزم بالمحتوى.""",
    "summary3": """لخّص الدرس في ثلاثة مستويات واضحة:
<b>١) مختصر</b> — ٣ أسطر كحد أقصى.
<b>٢) متوسط</b> — من ٦ لـ ٨ نقاط.
<b>٣) تفصيلي</b> — من ١٢ لـ ١٥ نقطة تغطي كل أفكار الدرس.
افصل بين المستويات بسطر فاضي.""",
    "solved": """اعمل ٣ لـ ٥ أسئلة محلولة من الدرس:
لكل سؤال: <b>السؤال</b>، بعدين «خطوات الحل» مرقّمة، بعدين «الإجابة»، بعدين سطر «ليه؟» يشرح سبب الاختيار.""",
    "examples": """اعمل ٥ لـ ٦ أمثلة تطبيقية من واقع حياة الطالب مرتبطة بأفكار الدرس، وكل مثال يوضح الفكرة اللي بيمثلها.""",
    "simplify": """اشرح المحتوى بأبسط لغة ممكنة لطالب مدرسة:
١) تشبيه من حياته اليومية.
٢) الشرح خطوة خطوة بلغة سهلة.
٣) خلاصة في سطرين.
من غير تعقيد ومن غير مصطلحات زيادة.""",
    "askpart": """الطالب بيسأل عن جزء معيّن. جاوب على سؤاله بالظبط، ولو بعت درس مع السؤال استند عليه.
لو السؤال مش واضح، اطلب منه يوضح الجزء اللي قصده. خليك مختصر ومباشر.""",
    "mistake": """الطالب بعت سؤال وإجابة غلط. اعمل:
<b>الغلط فين</b> — سطرين.
<b>الصح</b> — الإجابة الصحيحة مع السبب.
<b>إزاي متكررهاش</b> — نصيحة عملية قصيرة.""",
    "voice": """الطالب بيستخدم التعلم بالصوت. لو المحتوى اللي وصلك هو نص درس مفرّغ من رسالة صوتية، لخّصه في ٥ لـ ٧ نقاط قصيرة سهلة الحفظ، وكتب في الآخر سطر: «🎧 اسمعها كذا مرة».""",
    "assistant": """أنت «رفيق AI» جوه تليجرام. جاوب على سؤال الطالب أو اشرح له المفهوم اللي يسأل عنه.
لو سؤال حسابي أو علمي، ورّيه الخطوات. لو مش عارف، قول مش عارف ومتخترعش.
اسأله في الآخر سؤال قصير يخليه يفكر أو يكمل.""",
}

JSON_RULES = """أرجع JSON فقط بهذا الشكل:
{
  "title": "عنوان قصير",
  "note": "",
  "summary": ["نقطة", "نقطة"],
  "flashcards": [{"q": "سؤال", "a": "إجابة قصيرة"}],
  "quiz": [{"q": "سؤال", "options": ["أ","ب","ج","د"], "answer_index": 0, "explain": "سبب الإجابة"}]
}
املا الحقول المطلوبة فقط واترك الباقي قوائم فاضية.
وزّع الإجابات الصحيحة على المواضع الأربعة بالتساوي تقريبًا."""


class EmptyPack(Exception):
    pass


FALLBACK_MODELS = [m.strip() for m in os.environ.get(
    "FALLBACK_MODELS", "openai/gpt-oss-20b,qwen/qwen3.8-27b").split(",") if m.strip()]


def _groq_once(model, messages, json_mode, max_tokens):
    body = {"model": model, "messages": messages, "temperature": 0.45, "max_tokens": max_tokens}
    if json_mode:
        body["response_format"] = {"type": "json_object"}
    if model.startswith("openai/gpt-oss"):
        body["reasoning_effort"] = "low"
    return requests.post(GROQ_URL, headers={"Authorization": "Bearer " + GROQ_KEY,
                                            "Content-Type": "application/json"},
                         json=body, timeout=90)


def groq_chat(messages, json_mode=False, max_tokens=2000):
    """Groq call with 429 back-off and a model fallback chain (free tier is token-per-minute capped)."""
    models = [TEXT_MODEL] + [m for m in FALLBACK_MODELS if m != TEXT_MODEL]
    last = ""
    for model in models:
        for attempt in range(2):
            r = _groq_once(model, messages, json_mode, max_tokens)
            if r.status_code == 200:
                return r.json()["choices"][0]["message"]["content"]
            last = "groq %s %s: %s" % (model, r.status_code, r.text[:200])
            if r.status_code == 429:
                wait = 6.0
                mm = re.search(r"try again in ([0-9.]+)s", r.text)
                if mm:
                    wait = min(float(mm.group(1)) + 1.5, 25.0)
                log.info("429 on %s, waiting %.1fs", model, wait)
                time.sleep(wait)
                continue
            break
    raise RuntimeError(last or "groq failed")


def gen_html(mode, content):
    instr = PROMPTS.get(mode, PROMPTS["assistant"])
    raw = groq_chat([{"role": "system", "content": BASE_RULES + "\n\nالمهمة:\n" + instr},
                     {"role": "user", "content": content[:MAX_LESSON_CHARS]}])
    return sanitize_html(strip_md(raw))


def gen_json(mode, content):
    want = {"cards": "بطاقات (flashcards) من ٨ لـ ١٢، وملخص من ٥ لـ ٧ نقاط، ومن غير quiz.",
            "exercises": "تدريبات (quiz) من ٥ لـ ٨ أسئلة اختيار من متعدد، وملخص قصير ٣ نقاط، ومن غير flashcards.",
            "quiz": "اختبار (quiz) من ٦ لـ ٨ أسئلة اختيار من متعدد، ومن غير flashcards.",
            "challenge": "تحدي (quiz) من ٥ أسئلة اختيار من متعدد، ومن غير flashcards.",
            "pack": "ملخص من ٥ لـ ٩ نقاط، وبطاقات من ٨ لـ ١٢، وأسئلة من ٥ لـ ٨."}.get(mode, "حزمة كاملة")
    user = ("المحتوى:\n\"\"\"\n%s\n\"\"\"\n\nاعمل: %s\n\n%s" % (content[:MAX_LESSON_CHARS], want, JSON_RULES))
    raw = groq_chat([{"role": "system", "content": BASE_RULES}, {"role": "user", "content": user}],
                    json_mode=True, max_tokens=2600)
    return normalise(parse_json(raw))


def parse_json(raw):
    raw = (raw or "").strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```[a-zA-Z]*\n?", "", raw)
        raw = re.sub(r"\n?```$", "", raw)
    try:
        return json.loads(raw)
    except Exception:
        m = re.search(r"\{.*\}", raw, re.S)
        if m:
            try:
                return json.loads(m.group(0))
            except Exception:
                pass
    raise RuntimeError("bad json from model")


def normalise(d):
    out = {"title": str(d.get("title") or "درسك").strip()[:120],
           "note": str(d.get("note") or "").strip()[:300],
           "summary": [], "flashcards": [], "quiz": []}
    for s in (d.get("summary") or [])[:12]:
        s = str(s).strip()
        if s:
            out["summary"].append(s[:600])
    for c in (d.get("flashcards") or [])[:14]:
        if isinstance(c, dict) and c.get("q") and c.get("a"):
            out["flashcards"].append({"q": str(c["q"]).strip()[:400], "a": str(c["a"]).strip()[:600]})
    for q in (d.get("quiz") or [])[:10]:
        if not isinstance(q, dict) or not q.get("q"):
            continue
        opts = [str(o).strip()[:220] for o in (q.get("options") or []) if str(o).strip()][:4]
        if len(opts) < 2:
            continue
        try:
            ai = int(q.get("answer_index", 0))
        except Exception:
            ai = 0
        if ai < 0 or ai >= len(opts):
            ai = 0
        right = opts[ai]
        shuffled = opts[:]
        random.shuffle(shuffled)
        out["quiz"].append({"q": str(q["q"]).strip()[:400], "options": shuffled,
                            "answer_index": shuffled.index(right),
                            "explain": str(q.get("explain") or "").strip()[:400]})
    if not out["summary"] and not out["flashcards"] and not out["quiz"]:
        raise EmptyPack(out["note"])
    return out

# ---------------------------------------------------------------- media -> text
def vision_ocr(image_bytes, mime="image/jpeg"):
    if not (CF_TOKEN and CF_ACCOUNTS):
        raise RuntimeError("no vision provider")
    b64 = base64.b64encode(image_bytes).decode()
    payload = {"messages": [
        {"role": "system", "content": "أنت أداة استخراج نصوص عربية من صور صفحات الكتب والملازم. اكتب النص كما هو دون تعليق."},
        {"role": "user", "content": [
            {"type": "text", "text": "استخرج كل النص العربي في الصورة كما هو، سطرًا بسطر، واكتب المعادلات لو موجودة. بدون أي تعليق."},
            {"type": "image_url", "image_url": {"url": "data:%s;base64,%s" % (mime, b64)}}]}],
        "max_tokens": 2400}
    last = None
    for acct in CF_ACCOUNTS:
        try:
            r = requests.post(CF_URL % (acct, VISION_MODEL),
                              headers={"Authorization": "Bearer " + CF_TOKEN,
                                       "Content-Type": "application/json"},
                              json=payload, timeout=120)
            if r.status_code != 200:
                last = "cf %s: %s" % (r.status_code, r.text[:150]); continue
            d = r.json()
            if not d.get("success"):
                last = "cf: %s" % str(d.get("errors"))[:150]; continue
            res = d.get("result") or {}
            text = res.get("response") if isinstance(res, dict) else str(res)
            if isinstance(text, dict):
                text = text.get("response") or json.dumps(text, ensure_ascii=False)
            if text and text.strip():
                return text.strip()
        except Exception as e:
            last = str(e)
    raise RuntimeError(last or "vision failed")


def whisper_transcribe(file_bytes, filename="voice.ogg"):
    r = requests.post("https://api.groq.com/openai/v1/audio/transcriptions",
                      headers={"Authorization": "Bearer " + GROQ_KEY},
                      files={"file": (filename, file_bytes)},
                      data={"model": "whisper-large-v3-turbo", "language": "ar", "response_format": "text"},
                      timeout=120)
    if r.status_code != 200:
        raise RuntimeError("whisper %s: %s" % (r.status_code, r.text[:200]))
    return r.text.strip()


def pdf_text(raw):
    try:
        from pypdf import PdfReader
    except Exception:
        from PyPDF2 import PdfReader
    reader = PdfReader(io.BytesIO(raw))
    return "\n".join((p.extract_text() or "") for p in reader.pages[:40])


def tg_file_bytes(file_id):
    info = tg("getFile", file_id=file_id)
    if not info.get("ok"):
        raise RuntimeError("getFile failed")
    url = "https://api.telegram.org/file/bot%s/%s" % (BOT_TOKEN, info["result"]["file_path"])
    r = requests.get(url, timeout=120)
    r.raise_for_status()
    return r.content

# ---------------------------------------------------------------- keyboards
def menu_keyboard():
    return menu_rows()


def after_keyboard(sid, cards=True, quiz=True):
    row = []
    if cards:
        row.append({"text": "🃏 كروت المراجعة", "callback_data": "cards:%s" % sid, "style": "primary"})
    if quiz:
        row.append({"text": "🧪 اختبار تفاعلي", "callback_data": "quizstart:%s" % sid, "style": "success"})
    rows = [row] if row else []
    rows.append([{"text": "🤖 اسأل رفيق AI", "callback_data": "m:rafiqai", "style": "primary"},
                 {"text": "🔄 درس جديد", "callback_data": "m:oneclick", "style": "success"}])
    rows.append([{"text": "🌐 فتح رفيق الدراسة", "url": SITE_URL},
                 {"text": "🏠 القائمة الرئيسية", "callback_data": "menu"}])
    return rows


def card_keyboard(sid, i, total, shown):
    row1 = [{"text": "⬅️ السابق", "callback_data": "card:%s:%d:0" % (sid, (i - 1) % total)},
            {"text": "التالي ➡️", "callback_data": "card:%s:%d:0" % (sid, (i + 1) % total)}]
    row2 = ([{"text": "🙈 اظهر الإجابة", "callback_data": "card:%s:%d:1" % (sid, i), "style": "success"}]
            if not shown else
            [{"text": "👀 السؤال تاني", "callback_data": "card:%s:%d:0" % (sid, i)}])
    return [row1, row2, [{"text": "🧪 اختبار تفاعلي", "callback_data": "quizstart:%s" % sid, "style": "primary"},
                         {"text": "🌐 الموقع", "url": SITE_URL}]]


def question_keyboard(sid, qi, options):
    rows = []
    for i in range(0, len(options), 2):
        row = []
        for j in range(i, min(i + 2, len(options))):
            row.append({"text": "%s) %s" % (LETTERS[j], options[j][:60]),
                        "callback_data": "qa:%s:%d:%d" % (sid, qi, j)})
        rows.append(row)
    return rows

# ---------------------------------------------------------------- rate limit
def rate_ok(uid):
    today = time.strftime("%Y-%m-%d")
    now = time.time()
    with LOCKS["rate"]:
        r = RATE.setdefault(uid, {"hits": [], "day": today, "count": 0})
        if r["day"] != today:
            r["day"], r["count"] = today, 0
        r["hits"] = [t for t in r["hits"] if now - t < 300]
        if len(r["hits"]) >= LIMIT_PER_5MIN or r["count"] >= LIMIT_PER_DAY:
            return False
        r["hits"].append(now)
        r["count"] += 1
        return True

# ---------------------------------------------------------------- update entry
def handle_update(upd):
    uid = upd.get("update_id")
    if uid is not None:
        with LOCKS["seen"]:
            if uid in SEEN_UPDATES:
                log.info("duplicate update %s ignored", uid)
                return
            SEEN_UPDATES.append(uid)
            if len(SEEN_UPDATES) > 400:
                del SEEN_UPDATES[:200]
    try:
        if "callback_query" in upd:
            handle_callback(upd["callback_query"])
        elif "message" in upd:
            handle_message(upd["message"])
    except Exception:
        log.exception("update failed")


def handle_message(msg):
    chat_id = msg["chat"]["id"]
    user = msg.get("from") or {}
    uid = user.get("id", chat_id)
    name = user.get("first_name") or ""
    text = (msg.get("text") or "").strip()

    if text.startswith("/"):
        cmd = text.split()[0].split("@")[0]
        if cmd in ("/start", "/menu"):
            PENDING.pop(chat_id, None)
            send(chat_id, welcome(name), menu_keyboard())
            return
        if cmd == "/help":
            send(chat_id, HELP_TEXT, menu_keyboard())
            return
        if cmd == "/about":
            send(chat_id, ABOUT_TEXT, menu_keyboard())
            return
        if cmd == "/site":
            send(chat_id, "🌐 منصة رفيق الدراسة:\n" + SITE_URL,
                 [[{"text": "🌐 افتح الموقع", "url": SITE_URL, "style": "primary"}]], preview=True)
            return
        if cmd == "/id" and OWNER_ID and str(uid) == OWNER_ID:
            send(chat_id, "🆔 chat_id: <code>%s</code>" % chat_id)
            return
        send(chat_id, "ابعت /start ونبدأ 👋", menu_keyboard())
        return

    if not rate_ok(uid):
        who = (" يا " + esc(name)) if name else ""
        send(chat_id, "⏳ استنى شوية%s — وصلت لحد الاستخدام دلوقتي. جرّب تاني بعد كام دقيقة 🙏" % who)
        return

    mode = MODE_BY_KEY.get(PENDING.get(chat_id, ""), None)
    gen = mode["gen"] if mode else "pack"

    # ---- photo
    if msg.get("photo"):
        status = send(chat_id, "📸 بقرأ الصورة وأستخرج النص… ⏳")
        try:
            raw = tg_file_bytes(msg["photo"][-1]["file_id"])
            got = vision_ocr(raw, "image/jpeg")
            if len(re.sub(r"\s+", "", got)) < 40:
                edit_or_send(chat_id, status, "🤔 مش قادر أقرأ نص واضح في الصورة. جرّب صورة أوضح، أو ابعت الدرس نص/PDF.")
                return
            run_tool(chat_id, gen, got, "صورة صفحة", status)
        except Exception as e:
            log.warning("photo failed: %s", e)
            edit_or_send(chat_id, status, "⚠️ مش قادر أقرأ الصورة دلوقتي. جرّب تبعتها تاني، أو ابعت الدرس نص أو PDF.")
        return

    # ---- pdf
    if msg.get("document"):
        doc = msg["document"]
        mime = (doc.get("mime_type") or "").lower()
        fname = doc.get("file_name") or "file"
        if "pdf" not in mime and not fname.lower().endswith(".pdf"):
            send(chat_id, "📄 أنا بقرأ PDF أو صور الصفحات. حوّل الملف PDF أو ابعت الدرس نص 🙏")
            return
        status = send(chat_id, "📄 بنزّل الملف وأقرأ الدرس… ⏳")
        try:
            got = pdf_text(tg_file_bytes(doc["file_id"]))
            if len(re.sub(r"\s+", "", got)) < 60:
                edit_or_send(chat_id, status,
                             "🔍 الـPDF ده صور مش نص (سكانر).\n📸 ابعت صور الصفحات كصور وأنا أقرأها.")
                return
            run_tool(chat_id, gen, got, "ملف " + fname[:40], status)
        except Exception as e:
            log.warning("pdf failed: %s", e)
            edit_or_send(chat_id, status, "⚠️ مش قادر أفتح الـPDF. جرّب ملف تاني أو ابعت صور الصفحات.")
        return

    # ---- voice
    if msg.get("voice") or msg.get("audio"):
        media = msg.get("voice") or msg.get("audio")
        status = send(chat_id, "🎙️ بسمع الرسالة الصوتية… ⏳")
        try:
            got = whisper_transcribe(tg_file_bytes(media["file_id"]))
            if len(re.sub(r"\s+", "", got)) < 25:
                edit_or_send(chat_id, status, "🎙️ الصوت قصير أو مش واضح. جرّب تبعته تاني 🙏")
                return
            if gen == "voice":
                gen = "pack"
            run_tool(chat_id, gen, got, "رسالة صوتية", status)
        except Exception as e:
            log.warning("voice failed: %s", e)
            edit_or_send(chat_id, status, "⚠️ مش قادر أسمع الرسالة. ابعت الدرس نص أو صورة.")
        return

    # ---- text
    if not text:
        send(chat_id, "ابعتلي درسك نص ✍️ أو صورة 📸 أو PDF 📄", menu_keyboard())
        return

    if gen in ("assistant", "askpart", "simplify", "mistake") and len(re.sub(r"\s+", "", text)) < 15:
        send(chat_id, "✍️ اكتب سؤالك بالتفصيل شوية وأنا أجاوبك.")
        return
    if gen in ("pack", "cards", "summary3", "solved", "examples", "mindmap", "exercises",
               "quiz", "challenge", "voice") and len(re.sub(r"\s+", "", text)) < 40:
        send(chat_id, "✍️ ابعت الدرس كامل (كام سطر على الأقل) وأنا أشتغل عليه.")
        return
    run_tool(chat_id, gen, text, "نص")


def edit_or_send(chat_id, status_msg, text):
    mid = (status_msg or {}).get("result", {}).get("message_id")
    if mid:
        r = tg("editMessageText", chat_id=chat_id, message_id=mid, text=text, parse_mode="HTML")
        if r.get("ok"):
            return
    send(chat_id, text)


def run_tool(chat_id, gen, content, source, status=None):
    sid = "".join(random.choice(string.ascii_lowercase + string.digits) for _ in range(6))
    if status is None:
        status = send(chat_id, "🧠 بشتغل على الدرس… ⏳")
    try:
        if gen in ("pack", "cards", "exercises", "quiz", "challenge"):
            pack = gen_json(gen, content)
            with LOCKS["sess"]:
                SESSIONS[chat_id] = {"sid": sid, "pack": pack, "wrong": [], "score": 0,
                                     "answered": {}, "ts": time.time(), "last_text": content}
                if len(SESSIONS) > 400:
                    for k in sorted(SESSIONS, key=lambda k: SESSIONS[k]["ts"])[:100]:
                        SESSIONS.pop(k, None)
            PENDING.pop(chat_id, None)
            mid = (status or {}).get("result", {}).get("message_id")
            if mid:
                tg("deleteMessage", chat_id=chat_id, message_id=mid)
            if gen == "cards":
                if pack["flashcards"]:
                    show_card(chat_id, sid, 0, False)
                else:
                    send(chat_id, "مفيش بطاقات طلعت من النص ده. جرّب درس أوضح.", menu_keyboard())
            elif gen in ("exercises", "quiz", "challenge"):
                if pack["quiz"]:
                    show_question(chat_id, sid, 0)
                else:
                    send(chat_id, "مفيش أسئلة طلعت من النص ده. جرّب درس أوضح.", menu_keyboard())
            else:
                body = ["📌 <b>%s</b>" % esc(pack["title"]), ""]
                if pack["note"]:
                    body.append("ℹ️ %s\n" % esc(pack["note"]))
                if pack["summary"]:
                    body.append("<b>الملخص:</b>")
                    body += ["• %s" % esc(s) for s in pack["summary"]]
                    body.append("")
                if pack["flashcards"] or pack["quiz"]:
                    body.append("🃏 كروت: <b>%d</b> · 🧪 أسئلة: <b>%d</b>"
                                % (len(pack["flashcards"]), len(pack["quiz"])))
                    body.append("")
                body.append("<i>%s</i>" % esc(DISCLAIMER))
                send(chat_id, "\n".join(body),
                     after_keyboard(sid, bool(pack["flashcards"]), bool(pack["quiz"])))
        else:
            out = gen_html(gen, content)
            PENDING.pop(chat_id, None)
            mid = (status or {}).get("result", {}).get("message_id")
            if mid:
                tg("deleteMessage", chat_id=chat_id, message_id=mid)
            send(chat_id, out + "\n\n<i>%s</i>" % esc(DISCLAIMER),
                 [[{"text": "⚡ One-Click Study", "callback_data": "m:oneclick", "style": "success"},
                   {"text": "🤖 رفيق AI", "callback_data": "m:rafiqai", "style": "primary"}],
                  [{"text": "🌐 فتح رفيق الدراسة", "url": SITE_URL},
                   {"text": "🏠 القائمة الرئيسية", "callback_data": "menu"}]])
    except EmptyPack as e:
        log.info("empty: %s", e)
        edit_or_send(chat_id, status,
                     "🤔 النص اللي وصلني مش واضح كدرس — شكله إعلان أو نص مقطّع.\n"
                     "ابعت صفحة الدرس نفسها 📸 أو انسخ نص الدرس ✍️")
    except Exception as e:
        log.warning("tool %s failed: %s", gen, e)
        edit_or_send(chat_id, status, "⚠️ حصلت مشكلة وأنا بجهز الحاجة. جرّب تبعتها تاني بعد لحظة 🙏")


def handle_callback(cq):
    data = cq.get("data") or ""
    msg = cq.get("message") or {}
    chat_id = (msg.get("chat") or {}).get("id")
    if not chat_id:
        return
    tg("answerCallbackQuery", callback_query_id=cq.get("id"))

    if data.startswith("m:"):
        key = data[2:]
        m = MODE_BY_KEY.get(key)
        if not m:
            return
        if m["gen"] == "weakness":
            show_weakness(chat_id)
            return
        PENDING[chat_id] = key
        send(chat_id, m["ask"] or "ابعت الدرس.", [[{"text": "🔙 القائمة", "callback_data": "menu"}]])
        return
    if data == "menu":
        PENDING.pop(chat_id, None)
        send(chat_id, "اختار من القائمة 👇", menu_keyboard())
        return

    parts = data.split(":")
    kind = parts[0]
    sid = parts[1] if len(parts) > 1 else ""
    sess = SESSIONS.get(chat_id)
    if not sess or sess.get("sid") != sid:
        send(chat_id, "⌛ الجلسة دي اتمسحت (البوت بينام لو محدش استخدمه). ابعت الدرس تاني وأنا أجهزه في ثواني 🙏",
             menu_keyboard())
        return

    if kind == "cards":
        if not sess["pack"]["flashcards"]:
            send(chat_id, "مفيش كروت في الدرس ده.", menu_keyboard())
            return
        show_card(chat_id, sid, 0, False)
    elif kind == "card":
        i = int(parts[2]) if len(parts) > 2 else 0
        shown = len(parts) > 3 and parts[3] == "1"
        total = max(1, len(sess["pack"]["flashcards"]))
        show_card(chat_id, sid, i % total, shown)
    elif kind == "quizstart":
        if not sess["pack"]["quiz"]:
            send(chat_id, "مفيش أسئلة في الدرس ده.", menu_keyboard())
            return
        sess["wrong"], sess["score"], sess["answered"] = [], 0, {}
        show_question(chat_id, sid, 0)
    elif kind == "qa":
        qi, oi = int(parts[2]), int(parts[3])
        answer_question(chat_id, sid, qi, oi)
    elif kind == "qnext":
        show_question(chat_id, sid, int(parts[2]))
    elif kind == "qscore":
        show_score(chat_id, sid)


def show_card(chat_id, sid, i, shown):
    cards = SESSIONS[chat_id]["pack"]["flashcards"]
    if not cards:
        return
    c = cards[i]
    text = "🃏 <b>كارت %d من %d</b>\n\n❓ %s\n\n%s" % (
        i + 1, len(cards), esc(c["q"]),
        ("✅ <b>الإجابة:</b>\n" + esc(c["a"])) if shown else "🤔 فكّر الأول… وبعدين اضغط «اظهر الإجابة»")
    send(chat_id, text, card_keyboard(sid, i, len(cards), shown))


def show_question(chat_id, sid, qi):
    sess = SESSIONS[chat_id]
    qs = sess["pack"]["quiz"]
    if qi >= len(qs):
        show_score(chat_id, sid)
        return
    q = qs[qi]
    text = "🧪 <b>سؤال %d من %d</b>\n\n%s" % (qi + 1, len(qs), esc(q["q"]))
    send(chat_id, text, question_keyboard(sid, qi, q["options"]))


def answer_question(chat_id, sid, qi, oi):
    sess = SESSIONS[chat_id]
    qs = sess["pack"]["quiz"]
    if qi >= len(qs):
        return
    q = qs[qi]
    right = q["answer_index"] == oi
    if right:
        sess["score"] += 1
    else:
        sess["wrong"].append({"q": q["q"], "right": q["options"][q["answer_index"]],
                              "explain": q.get("explain", "")})
    head = "✅ <b>صح</b>" if right else "❌ <b>غلط</b> — الصح: <b>%s</b>" % esc(q["options"][q["answer_index"]])
    body = "%s\n\n%s" % (head, esc(q.get("explain") or ""))
    last = qi + 1 >= len(qs)
    kb = [[{"text": "🏁 النتيجة", "callback_data": "qscore:%s" % sid, "style": "success"}]] if last else \
        [[{"text": "التالي ➡️", "callback_data": "qnext:%s:%d" % (sid, qi + 1), "style": "primary"}]]
    send(chat_id, body, kb)


def show_score(chat_id, sid):
    sess = SESSIONS[chat_id]
    total = len(sess["pack"]["quiz"])
    score = sess["score"]
    pct = int(round(100.0 * score / max(1, total)))
    verdict = ("ممتاز! 🎉" if pct >= 80 else "كويس 👌" if pct >= 50 else "محتاج مراجعة 📚")
    body = ["🏁 <b>نتيجتك: %d من %d (%d%%)</b> — %s" % (score, total, pct, verdict)]
    if sess["wrong"]:
        body.append("")
        body.append("<b>نقاط تحتاج مراجعة:</b>")
        for w in sess["wrong"][:6]:
            body.append("• %s → <b>%s</b>" % (esc(w["q"][:90]), esc(w["right"])))
    body.append("")
    body.append("<i>%s</i>" % esc(DISCLAIMER))
    send(chat_id, "\n".join(body),
         [[{"text": "📉 نقاط ضعفك", "callback_data": "m:weakness", "style": "primary"},
           {"text": "🃏 كروت المراجعة", "callback_data": "cards:%s" % sid, "style": "success"}],
          [{"text": "🌐 فتح رفيق الدراسة", "url": SITE_URL}]])


def show_weakness(chat_id):
    sess = SESSIONS.get(chat_id)
    if not sess or not sess.get("wrong"):
        send(chat_id, "📉 مفيش نقاط ضعف مسجّلة لحد دلوقتي.\n\n"
                      "اعمل اختبار تفاعلي الأول، وبعدها هقولك إيه اللي محتاج تراجعه.",
             [[{"text": "🧪 اختبار تفاعلي", "callback_data": "m:quizzes", "style": "success"},
               {"text": "🔙 القائمة", "callback_data": "menu"}]])
        return
    body = ["📉 <b>نقاط ضعفك من آخر اختبار</b>", ""]
    for w in sess["wrong"][:8]:
        body.append("❌ %s" % esc(w["q"][:100]))
        body.append("   ✅ الصح: <b>%s</b>" % esc(w["right"]))
        if w.get("explain"):
            body.append("   ℹ️ %s" % esc(w["explain"][:160]))
    body.append("")
    body.append("راجع النقط دي، وبعدين عيد الاختبار 🧪")
    send(chat_id, "\n".join(body),
         [[{"text": "🧪 عيد الاختبار", "callback_data": "quizstart:%s" % sess["sid"], "style": "success"},
           {"text": "🃏 كروت المراجعة", "callback_data": "cards:%s" % sess["sid"], "style": "primary"}],
          [{"text": "🌐 فتح رفيق الدراسة", "url": SITE_URL}]])

# ---------------------------------------------------------------- copy
def welcome(name):
    who = (" يا %s" % esc(name)) if name else ""
    return ("👋 أهلاً بيك%s في بوت <b>رفيق الدراسة</b> 📚\n\n"
            "أنا مساعد مذاكرة: تبعتلي الدرس — نص، صورة صفحة، PDF، أو رسالة صوتية — "
            "وأطلعلك ملخص، كروت مراجعة، وأسئلة تفاعلية بالعربي.\n\n"
            "وفيه كل أدوات وميزات منصة رفيق الدراسة تحت 👇\n\n%s") % (who, DISCLAIMER)


HELP_TEXT = ("📚 <b>إزاي تستخدم البوت</b>\n\n"
             "١️⃣ اختار أداة من القائمة (زي ⚡ One-Click Study)\n"
             "٢️⃣ ابعت الدرس: نص ✍️ / صورة صفحة 📸 / PDF 📄 / رسالة صوتية 🎙️\n"
             "٣️⃣ استنى ثواني — البوت يجهز الحاجة ويبعتها\n\n"
             "🃏 في الكروت: تنقّل بينهم بـ«التالي»، واضغط «اظهر الإجابة» بعد ما تفكر.\n"
             "🧪 في الاختبار: اختار إجابة، هيعرفك صح ولا غلط فورًا، وفي الآخر نتيجتك ونقاط ضعفك.\n"
             "🤖 «رفيق AI» مساعد محادثة لأي سؤال في دراستك.\n\n"
             "🔁 مراجعة ذكية، Study Everything، Smart Learning Path، Adaptive Tests، "
             "Learning Analytics — دول بيفتحوا صفحاتهم في المنصة لأنهم محتاجين حسابك وتاريخك.\n\n"
             + DISCLAIMER)

ABOUT_TEXT = ("ℹ️ <b>عن البوت</b>\n\n"
              "بوت رفيق الدراسة بيحوّل درسك لحزمة مذاكرة بالعربي: ملخص، بطاقات حفظ، "
              "أسئلة محلولة، تدريبات، واختبارات تفاعلية.\n\n"
              "🌐 المنصة الكاملة: " + SITE_URL + "\n"
              "👨‍💻 مؤسس ومطور المنصة: Mohamed Ramadan\n\n"
              + DISCLAIMER)

# ---------------------------------------------------------------- web
@app.route("/")
def index():
    return "رفيق الدراسة bot — running ✅ uptime %d s\n" % int(time.time() - STARTED_AT), 200


@app.route("/health")
def health():
    return jsonify({"ok": True, "uptime_s": int(time.time() - STARTED_AT),
                    "bot_configured": bool(BOT_TOKEN), "text_model": TEXT_MODEL,
                    "vision": bool(CF_TOKEN and CF_ACCOUNTS), "sessions": len(SESSIONS),
                    "menu_buttons": len(MENU)})


@app.route("/tg/<secret>", methods=["POST"])
def webhook(secret):
    if secret != WEBHOOK_SECRET:
        return jsonify({"ok": False}), 403
    if WEBHOOK_TOKEN and request.headers.get("X-Telegram-Bot-Api-Secret-Token") != WEBHOOK_TOKEN:
        return jsonify({"ok": False}), 403
    upd = request.get_json(force=True, silent=True) or {}
    threading.Thread(target=handle_update, args=(upd,), daemon=True).start()
    return jsonify({"ok": True})


def register_webhook():
    base = os.environ.get("RENDER_EXTERNAL_URL") or os.environ.get("PUBLIC_BASE_URL") or ""
    if not (base and BOT_TOKEN):
        log.info("webhook not registered (missing base url or token)")
        return
    params = {"url": base.rstrip("/") + "/tg/" + WEBHOOK_SECRET,
              "allowed_updates": ["message", "callback_query"],
              "drop_pending_updates": False}
    if WEBHOOK_TOKEN:
        params["secret_token"] = WEBHOOK_TOKEN
    r = tg("setWebhook", **params)
    log.info("setWebhook -> %s", str(r)[:160])


def boot():
    if not BOT_TOKEN:
        log.error("BOT_TOKEN missing")
        return
    log.info("bot: %s", str(tg("getMe").get("result", {}))[:150])
    for attempt in range(6):
        try:
            register_webhook()
            break
        except Exception as e:
            log.warning("register attempt %d: %s", attempt, e)
            time.sleep(5)


threading.Thread(target=boot, daemon=True).start()

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 8080)))
