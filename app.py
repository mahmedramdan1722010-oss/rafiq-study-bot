#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
بوت رفيق الدراسة — Telegram study bot for https://study-budd-u4ns.zai-ai.site
Student sends a lesson as text / photo / PDF -> Arabic summary + flashcards + quiz.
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
GROQ_KEY = os.environ.get("GROQ_API_KEY", "").strip()
CF_TOKEN = os.environ.get("CF_TOKEN", "").strip()
# one or more Cloudflare account ids, tried in order (free Workers AI daily quota is per account)
CF_ACCOUNTS = [a.strip() for a in os.environ.get(
    "CF_ACCOUNT_IDS", "6f131c8e40ccbd7c02355462ea470e53,8778d4e56f57e565079a61e2f6b3c46a").split(",") if a.strip()]
SITE_URL = os.environ.get("SITE_URL", "https://study-budd-u4ns.zai-ai.site").strip()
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
SESSIONS = {}          # chat_id -> session dict
SEEN_UPDATES = []      # recent update_ids, so a Telegram retry can't double-process
SEEN_LOCK = threading.Lock()
RATE = {}              # user_id -> {"hits": [...], "day": str, "count": int}
RATE_LOCK = threading.Lock()

WEBHOOK_TOKEN = os.environ.get("TELEGRAM_SECRET_TOKEN", "").strip()

LIMIT_PER_5MIN = 10
LIMIT_PER_DAY = 80
MAX_LESSON_CHARS = 14000

DISCLAIMER = ("⚠️ أنا مساعد مذاكرة — مش بعمل الواجب بدالك، وملخصاتي وأسئلتي "
              "أدوات تساعدك تفهم وتراجع. ومش خدمة رسمية تابعة لأي مدرسة أو وزارة.")

# ---------------------------------------------------------------- telegram
def tg(method, **params):
    """Call a Telegram Bot API method. Never raises."""
    try:
        r = requests.post(API + method, json=params, timeout=30)
        data = r.json()
        if not data.get("ok"):
            log.warning("tg %s failed: %s", method, str(data)[:400])
        return data
    except Exception as e:
        log.warning("tg %s error: %s", method, e)
        return {"ok": False, "error": str(e)}


def btn(text, data=None, url=None, style=None):
    b = {"text": text}
    if url:
        b["url"] = url
    else:
        b["callback_data"] = data or "noop"
    if style:
        b["style"] = style
    return b


def send(chat_id, text, keyboard=None, preview=False):
    """Send text, splitting anything over Telegram's 4096-char limit."""
    chunks = split_text(text)
    last = None
    for i, chunk in enumerate(chunks):
        params = {
            "chat_id": chat_id,
            "text": chunk,
            "parse_mode": "HTML",
            "disable_web_page_preview": not preview,
        }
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
                parts.append(buf)
                buf = ""
            parts.append(line[:limit])
            line = line[limit:]
        if len(buf) + len(line) + 1 > limit:
            parts.append(buf)
            buf = line
        else:
            buf = (buf + "\n" + line) if buf else line
    if buf:
        parts.append(buf)
    return parts


def esc(s):
    return html.escape(str(s or ""))


def chunk_typing(chat_id):
    tg("sendChatAction", chat_id=chat_id, action="typing")

# ---------------------------------------------------------------- ai
SYS_PROMPT = """أنت «رفيق الدراسة»، مساعد دراسي عربي للمرحلة المدرسية والجامعية.

قواعد صارمة:
1. اعتمد على نص الدرس المُرسل فقط. لا تختلق معلومات غير موجودة فيه.
2. أنت مساعد للمذاكرة، ولست منفّذ واجبات: لا تُنتج إجابات جاهزة تُسلَّم كما هي، بل ملخصًا وأسئلة تدريب تساعد الطالب يفهم.
3. اكتب بعربية واضحة وسهلة، وبنفس لغة الدرس ومصطلحاته.
4. لو النص غير كافٍ أو غير مفهوم، اكتب ذلك في حقل "note" بدل التخمين.

أرجع JSON فقط بهذا الشكل بالضبط:
{
  "title": "عنوان قصير للدرس",
  "note": "",
  "summary": ["نقطة أولى", "نقطة ثانية", "..."],
  "flashcards": [{"q": "سؤال", "a": "إجابة قصيرة"}],
  "quiz": [{"q": "سؤال", "options": ["أ", "ب", "ج", "د"], "answer_index": 0, "explain": "سبب الإجابة"}]
}

الشروط: من 5 إلى 9 نقاط في summary، من 8 إلى 12 بطاقة، من 5 إلى 8 أسئلة، كل سؤال 4 اختيارات وanswer_index من 0 إلى 3.
وزّع الإجابات الصحيحة على المواضع الأربعة بالتساوي تقريبًا — لا تجعل معظمها في نفس الاختيار.
لو النص ليس درسًا حقيقيًا (إعلان، صفحة موقع، نص غير مفهوم)، أرجع summary وflashcards وquiz كقوائم فارغة واكتب السبب في note."""


def groq_chat(messages, json_mode=True, max_tokens=2600):
    body = {
        "model": TEXT_MODEL,
        "messages": messages,
        "temperature": 0.4,
        "max_tokens": max_tokens,
    }
    if json_mode:
        body["response_format"] = {"type": "json_object"}
    if TEXT_MODEL.startswith("openai/gpt-oss"):
        body["reasoning_effort"] = "low"
    r = requests.post(GROQ_URL, headers={"Authorization": "Bearer " + GROQ_KEY,
                                         "Content-Type": "application/json"},
                      json=body, timeout=90)
    if r.status_code != 200:
        raise RuntimeError("groq %s: %s" % (r.status_code, r.text[:300]))
    return r.json()["choices"][0]["message"]["content"]


def build_study_pack(lesson_text, source_label=""):
    user = ("هذا نص الدرس%s:\n\n\"\"\"\n%s\n\"\"\"\n\n"
            "أنشئ حزمة المذاكرة الآن بصيغة JSON المطلوبة."
            % ((" (" + source_label + ")") if source_label else "", lesson_text[:MAX_LESSON_CHARS]))
    raw = groq_chat([{"role": "system", "content": SYS_PROMPT},
                     {"role": "user", "content": user}])
    data = parse_json(raw)
    return normalise(data, lesson_text)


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


class EmptyPack(Exception):
    pass


def normalise(d, lesson_text):
    out = {"title": str(d.get("title") or "درسك").strip()[:120],
           "note": str(d.get("note") or "").strip()[:300],
           "summary": [], "flashcards": [], "quiz": []}
    for s in (d.get("summary") or [])[:12]:
        s = str(s).strip()
        if s:
            out["summary"].append(s[:600])
    for c in (d.get("flashcards") or [])[:14]:
        if isinstance(c, dict) and c.get("q") and c.get("a"):
            out["flashcards"].append({"q": str(c["q"]).strip()[:400],
                                      "a": str(c["a"]).strip()[:600]})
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
        # shuffle options so the right answer isn't always in the same slot
        right = opts[ai]
        shuffled = opts[:]
        random.shuffle(shuffled)
        out["quiz"].append({"q": str(q["q"]).strip()[:400], "options": shuffled,
                            "answer_index": shuffled.index(right),
                            "explain": str(q.get("explain") or "").strip()[:400]})
    if not out["summary"] and not out["flashcards"] and not out["quiz"]:
        raise EmptyPack(out["note"])
    return out


def vision_ocr(image_bytes, mime="image/jpeg"):
    """Read the Arabic text off a photo of a page using Cloudflare Workers AI."""
    if not (CF_TOKEN and CF_ACCOUNTS):
        raise RuntimeError("no vision provider configured")
    b64 = base64.b64encode(image_bytes).decode()
    payload = {
        "messages": [
            {"role": "system", "content": "أنت أداة استخراج نصوص عربية من صور صفحات الكتب والملخصات. اكتب النص كما هو، دون شرح أو تعليق."},
            {"role": "user", "content": [
                {"type": "text", "text": "استخرج كل النص العربي المكتوب في هذه الصورة كما هو، سطرًا بسطر. لو فيه معادلات اكتبها. لا تضف أي تعليق."},
                {"type": "image_url", "image_url": {"url": "data:%s;base64,%s" % (mime, b64)}},
            ]},
        ],
        "max_tokens": 2400,
    }
    last_err = None
    for acct in CF_ACCOUNTS:
        try:
            r = requests.post(CF_URL % (acct, VISION_MODEL),
                              headers={"Authorization": "Bearer " + CF_TOKEN,
                                       "Content-Type": "application/json"},
                              json=payload, timeout=120)
            if r.status_code != 200:
                last_err = "cf vision %s: %s" % (r.status_code, r.text[:200])
                continue
            d = r.json()
            if not d.get("success"):
                last_err = "cf vision: %s" % str(d.get("errors"))[:200]
                continue
            res = d.get("result") or {}
            text = res.get("response") if isinstance(res, dict) else str(res)
            if isinstance(text, dict):
                text = text.get("response") or json.dumps(text, ensure_ascii=False)
            if text and text.strip():
                return text.strip()
        except Exception as e:
            last_err = str(e)
    raise RuntimeError(last_err or "vision failed")


def whisper_transcribe(file_bytes, filename="voice.ogg"):
    r = requests.post("https://api.groq.com/openai/v1/audio/transcriptions",
                      headers={"Authorization": "Bearer " + GROQ_KEY},
                      files={"file": (filename, file_bytes)},
                      data={"model": "whisper-large-v3-turbo", "language": "ar",
                            "response_format": "text"},
                      timeout=120)
    if r.status_code != 200:
        raise RuntimeError("whisper %s: %s" % (r.status_code, r.text[:200]))
    return r.text.strip()

# ---------------------------------------------------------------- telegram files
def tg_file_bytes(file_id):
    info = tg("getFile", file_id=file_id)
    if not info.get("ok"):
        raise RuntimeError("getFile failed")
    path = info["result"]["file_path"]
    url = "https://api.telegram.org/file/bot%s/%s" % (BOT_TOKEN, path)
    r = requests.get(url, timeout=120)
    r.raise_for_status()
    return r.content

# ---------------------------------------------------------------- keyboards
def main_keyboard():
    return [
        [btn("🌐 افتح رفيق الدراسة", url=SITE_URL, style="primary"),
         btn("📚 إزاي أستخدم البوت", data="help", style="success")],
        [btn("ℹ️ عن البوت", data="about"),
         btn("🔄 درس جديد", data="new", style="primary")],
    ]


def pack_keyboard(sid, has_cards, has_quiz):
    row1 = []
    if has_cards:
        row1.append(btn("🃏 كروت المراجعة", data="cards:%s" % sid, style="primary"))
    if has_quiz:
        row1.append(btn("❓ أسئلة تدريب", data="quiz:%s" % sid, style="success"))
    return [row1,
            [btn("🌐 افتح الموقع", url=SITE_URL, style="primary"),
             btn("🔄 درس جديد", data="new")]] if row1 else main_keyboard()


def card_keyboard(sid, i, total, shown):
    row1 = [btn("⬅️ السابق", data="card:%s:%d:0" % (sid, (i - 1) % total)),
            btn("التالي ➡️", data="card:%s:%d:0" % (sid, (i + 1) % total))]
    row2 = [btn("🙈 اظهر الإجابة", data="card:%s:%d:1" % (sid, i), style="success")] if not shown \
        else [btn("👀 السؤال تاني", data="card:%s:%d:0" % (sid, i))]
    return [row1, row2, [btn("❓ أسئلة تدريب", data="quiz:%s" % sid, style="primary"),
                         btn("🌐 الموقع", url=SITE_URL)]]


def quiz_keyboard(sid):
    return [[btn("✅ الإجابات النموذجية", data="ans:%s" % sid, style="success"),
             btn("🃏 كروت المراجعة", data="cards:%s" % sid, style="primary")],
            [btn("🌐 افتح الموقع", url=SITE_URL),
             btn("🔄 درس جديد", data="new")]]

# ---------------------------------------------------------------- rate limit
def rate_ok(user_id):
    today = time.strftime("%Y-%m-%d")
    now = time.time()
    with RATE_LOCK:
        r = RATE.setdefault(user_id, {"hits": [], "day": today, "count": 0})
        if r["day"] != today:
            r["day"], r["count"] = today, 0
        r["hits"] = [t for t in r["hits"] if now - t < 300]
        if len(r["hits"]) >= LIMIT_PER_5MIN or r["count"] >= LIMIT_PER_DAY:
            return False
        r["hits"].append(now)
        r["count"] += 1
        return True

# ---------------------------------------------------------------- handlers
def handle_update(upd):
    uid = upd.get("update_id")
    if uid is not None:
        with SEEN_LOCK:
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
    except Exception as e:
        log.exception("update failed: %s", e)


def handle_message(msg):
    chat_id = msg["chat"]["id"]
    user = msg.get("from") or {}
    uid = user.get("id", chat_id)
    name = user.get("first_name") or ""

    if msg.get("text", "").startswith("/"):
        cmd = msg["text"].split()[0].split("@")[0]
        if cmd == "/start":
            send(chat_id, welcome(name), main_keyboard(), preview=False)
            return
        if cmd in ("/help", "/about"):
            send(chat_id, HELP_TEXT if cmd == "/help" else ABOUT_TEXT, main_keyboard())
            return
        if cmd == "/site":
            send(chat_id, "🌐 منصة رفيق الدراسة:\n" + SITE_URL,
                 [[btn("🌐 افتح الموقع", url=SITE_URL, style="primary")]], preview=True)
            return
        if cmd == "/id" and OWNER_ID and str(uid) == OWNER_ID:
            send(chat_id, "🆔 chat_id: <code>%s</code>" % chat_id)
            return
        send(chat_id, "ابعت /start نبدأ من الأول 👋", main_keyboard())
        return

    if not rate_ok(uid):
        who = (" يا " + esc(name)) if name else ""
        send(chat_id, "⏳ استنى شوية%s — وصلت لحد الاستخدام دلوقتي. جرّب تاني بعد كام دقيقة 🙏" % who)
        return

    # ---- photo of a page
    if msg.get("photo"):
        if not (CF_TOKEN and CF_ACCOUNTS):
            send(chat_id, "📸 استخراج النص من الصور متوقف مؤقتًا. ابعت الدرس كنص أو PDF 🙏")
            return
        status = send(chat_id, "📸 بقرأ الصورة وأستخرج النص… ⏳")
        try:
            file_id = msg["photo"][-1]["file_id"]
            img = tg_file_bytes(file_id)
            text = vision_ocr(img, "image/jpeg")
            if len(re.sub(r"\s+", "", text)) < 40:
                edit_or_send(chat_id, status, "🤔 مش قادر أقرأ نص واضح في الصورة. جرّب صورة أوضح وإضاءة أحسن، أو ابعت الدرس نص/PDF.")
                return
            run_pipeline(chat_id, text, "صورة صفحة")
        except Exception as e:
            log.warning("photo failed: %s", e)
            edit_or_send(chat_id, status, "⚠️ حصلت مشكلة في قراءة الصورة. جرّب تبعتها تاني أو ابعتها PDF.")
        return

    # ---- document / pdf
    if msg.get("document"):
        doc = msg["document"]
        mime = (doc.get("mime_type") or "").lower()
        fname = doc.get("file_name") or "file"
        if "pdf" not in mime and not fname.lower().endswith(".pdf"):
            send(chat_id, "📄 أنا بقرأ PDF أو صور الصفحات. الملف ده مش PDF — حوّله PDF أو ابعت الدرس نص 🙏")
            return
        status = send(chat_id, "📄 بنزّل الملف وأقرأ الدرس… ⏳")
        try:
            raw = tg_file_bytes(doc["file_id"])
            text = pdf_text(raw)
            if len(re.sub(r"\s+", "", text)) < 60:
                edit_or_send(chat_id, status,
                             "🔍 الـPDF ده صور مش نص (سكانر)، فمش قادر أقرأه.\n"
                             "📸 ابعت صور الصفحات كصور، وأنا أقرأها لك.")
                return
            run_pipeline(chat_id, text, "ملف " + fname[:40])
        except Exception as e:
            log.warning("pdf failed: %s", e)
            edit_or_send(chat_id, status, "⚠️ مش قادر أفتح الـPDF. جرّب ملف تاني أو ابعت صور الصفحات.")
        return

    # ---- voice note (bonus)
    if msg.get("voice") or msg.get("audio"):
        media = msg.get("voice") or msg.get("audio")
        status = send(chat_id, "🎙️ بسمع الرسالة الصوتية… ⏳")
        try:
            raw = tg_file_bytes(media["file_id"])
            text = whisper_transcribe(raw, "voice.ogg")
            if len(re.sub(r"\s+", "", text)) < 30:
                edit_or_send(chat_id, status, "🎙️ الصوت قصير أو مش واضح. ابعت الدرس تاني 🙏")
                return
            run_pipeline(chat_id, text, "رسالة صوتية")
        except Exception as e:
            log.warning("voice failed: %s", e)
            edit_or_send(chat_id, status, "⚠️ مش قادر أسمع الرسالة. ابعت الدرس نص أو صورة.")
        return

    # ---- plain text lesson
    text = (msg.get("text") or "").strip()
    if not text:
        send(chat_id, "ابعتلي درسك نص ✍️ أو صورة صفحة 📸 أو PDF 📄", main_keyboard())
        return
    if len(re.sub(r"\s+", "", text)) < 40:
        send(chat_id, "✍️ ابعتلي الدرس كامل (أقل حاجة كام سطر) وأنا أعملك الملخص والكروت والأسئلة.")
        return
    run_pipeline(chat_id, text, "نص")


def edit_or_send(chat_id, status_msg, text):
    mid = (status_msg or {}).get("result", {}).get("message_id")
    if mid:
        r = tg("editMessageText", chat_id=chat_id, message_id=mid, text=text, parse_mode="HTML")
        if r.get("ok"):
            return
    send(chat_id, text)


def pdf_text(raw):
    try:
        from pypdf import PdfReader
    except Exception:
        from PyPDF2 import PdfReader
    reader = PdfReader(io.BytesIO(raw))
    out = []
    for page in reader.pages[:40]:
        try:
            out.append(page.extract_text() or "")
        except Exception:
            continue
    return "\n".join(out)


def run_pipeline(chat_id, lesson_text, source_label):
    sid = "".join(random.choice(string.ascii_lowercase + string.digits) for _ in range(6))
    status = send(chat_id, "🧠 بذاكر الدرس وأجهز الملخص والكروت والأسئلة… ⏳")
    try:
        pack = build_study_pack(lesson_text, source_label)
    except EmptyPack as e:
        log.info("empty pack: %s", e)
        edit_or_send(chat_id, status,
                     "🤔 النص اللي وصلني مش واضح كدرس — شكله إعلان أو صفحة موقع أو نص مقطّع.\n"
                     "ابعت صفحة الدرس نفسها 📸 أو انسخ نص الدرس ✍️ وأنا أجهزلك الحزمة.")
        return
    except Exception as e:
        log.warning("pack failed: %s", e)
        edit_or_send(chat_id, status, "⚠️ حصلت مشكلة وأنا بجهز الحزمة. جرّب تبعث الدرس تاني بعد لحظة 🙏")
        return
    SESSIONS[chat_id] = {"pack": pack, "ts": time.time(), "sid": sid}
    if len(SESSIONS) > 500:
        for k in sorted(SESSIONS, key=lambda k: SESSIONS[k]["ts"])[:100]:
            SESSIONS.pop(k, None)
    mid = (status or {}).get("result", {}).get("message_id")
    if mid:
        tg("deleteMessage", chat_id=chat_id, message_id=mid)

    body = ["📌 <b>%s</b>" % esc(pack["title"]), ""]
    if pack["note"]:
        body.append("ℹ️ %s\n" % esc(pack["note"]))
    body.append("<b>الملخص:</b>")
    body += ["• %s" % esc(s) for s in pack["summary"]]
    body.append("")
    body.append("🃏 كروت المراجعة: <b>%d</b> · ❓ أسئلة تدريب: <b>%d</b>"
                % (len(pack["flashcards"]), len(pack["quiz"])))
    body.append("")
    body.append("<i>%s</i>" % esc(DISCLAIMER))
    send(chat_id, "\n".join(body),
         pack_keyboard(sid, bool(pack["flashcards"]), bool(pack["quiz"])))


def handle_callback(cq):
    data = cq.get("data") or ""
    msg = cq.get("message") or {}
    chat_id = (msg.get("chat") or {}).get("id")
    cq_id = cq.get("id")
    if not chat_id:
        return
    tg("answerCallbackQuery", callback_query_id=cq_id)

    if data == "help":
        send(chat_id, HELP_TEXT, main_keyboard())
        return
    if data == "about":
        send(chat_id, ABOUT_TEXT, main_keyboard())
        return
    if data == "new":
        send(chat_id, "✍️ ابعت الدرس الجديد: نص، صورة صفحة 📸، أو ملف PDF 📄", main_keyboard())
        return
    if data == "noop":
        return

    parts = data.split(":")
    kind, sid = parts[0], parts[1] if len(parts) > 1 else ""
    sess = SESSIONS.get(chat_id)
    if not sess or sess.get("sid") != sid:
        send(chat_id, "⌛ الدرس ده اتمسح من ذاكرة البوت (البوت بينام لو محدش استخدمه). ابعت الدرس تاني وأنا أجهزه في ثواني 🙏",
             main_keyboard())
        return
    pack = sess["pack"]

    if kind == "cards":
        if not pack["flashcards"]:
            send(chat_id, "مفيش كروت في الدرس ده.", pack_keyboard(sid, False, bool(pack["quiz"])))
            return
        show_card(chat_id, sid, 0, False)
        return
    if kind == "card":
        i = int(parts[2]) if len(parts) > 2 else 0
        shown = len(parts) > 3 and parts[3] == "1"
        show_card(chat_id, sid, i % max(1, len(pack["flashcards"])), shown)
        return
    if kind == "quiz":
        show_quiz(chat_id, sid)
        return
    if kind == "ans":
        show_answers(chat_id, sid)
        return


def show_card(chat_id, sid, i, shown):
    pack = SESSIONS[chat_id]["pack"]
    cards = pack["flashcards"]
    if not cards:
        return
    c = cards[i]
    text = "🃏 <b>كارت %d من %d</b>\n\n❓ %s\n\n%s" % (
        i + 1, len(cards), esc(c["q"]),
        ("✅ <b>الإجابة:</b>\n" + esc(c["a"])) if shown else "🤔 فكّر الأول… وبعدين اضغط «اظهر الإجابة»")
    send(chat_id, text, card_keyboard(sid, i, len(cards), shown))


def show_quiz(chat_id, sid):
    pack = SESSIONS[chat_id]["pack"]
    qs = pack["quiz"]
    if not qs:
        send(chat_id, "مفيش أسئلة في الدرس ده.", main_keyboard())
        return
    letters = ["أ", "ب", "ج", "د"]
    blocks = ["❓ <b>أسئلة تدريب — %s</b>" % esc(pack["title"])]
    for n, q in enumerate(qs, 1):
        lines = ["", "<b>%d)</b> %s" % (n, esc(q["q"]))]
        for j, o in enumerate(q["options"]):
            lines.append("   %s) %s" % (letters[j], esc(o)))
        blocks.append("\n".join(lines))
    blocks.append("\n<i>حل بنفسك الأول، وبعدين اضغط «الإجابات النموذجية».</i>")
    send(chat_id, "\n".join(blocks), quiz_keyboard(sid))


def show_answers(chat_id, sid):
    pack = SESSIONS[chat_id]["pack"]
    letters = ["أ", "ب", "ج", "د"]
    blocks = ["✅ <b>الإجابات النموذجية</b>"]
    for n, q in enumerate(pack["quiz"], 1):
        line = "<b>%d)</b> %s" % (n, esc(letters[q["answer_index"]]))
        if q["explain"]:
            line += " — %s" % esc(q["explain"])
        blocks.append(line)
    blocks.append("\n<i>%s</i>" % esc(DISCLAIMER))
    send(chat_id, "\n".join(blocks),
         [[btn("🃏 كروت المراجعة", data="cards:%s" % sid, style="primary"),
           btn("🔄 درس جديد", data="new", style="success")],
          [btn("🌐 افتح الموقع", url=SITE_URL)]])

# ---------------------------------------------------------------- copy
def welcome(name):
    who = (" يا %s" % esc(name)) if name else ""
    return ("👋 أهلاً بيك%s في بوت <b>رفيق الدراسة</b> 📚\n\n"
            "ابعتلي درسك وأنا أطلعلك في ثواني:\n"
            "📌 ملخص مرتب\n🃏 كروت مراجعة\n❓ أسئلة تدريب بإجاباتها\n\n"
            "<b>ابعت الدرس كـ:</b>\n"
            "✍️ نص — انسخ الدرس والصقه\n"
            "📸 صورة صفحة من الكتاب\n"
            "📄 ملف PDF\n"
            "🎙️ رسالة صوتية\n\n%s") % (who, DISCLAIMER)


HELP_TEXT = ("📚 <b>إزاي تستخدم البوت</b>\n\n"
             "1️⃣ ابعت الدرس: نص، صورة صفحة، PDF، أو رسالة صوتية\n"
             "2️⃣ استنى شوية — البوت يقرأ ويجهز الحزمة\n"
             "3️⃣ هيوصلك: ملخص 📌 + كروت 🃏 + أسئلة ❓\n"
             "4️⃣ اضغط «كروت المراجعة» وتنقّل بينهم، واضغط «اظهر الإجابة» بعد ما تفكر\n"
             "5️⃣ اضغط «أسئلة تدريب» وحل، وبعدين «الإجابات النموذجية»\n\n"
             "🌐 وعندك زر يفتح منصة رفيق الدراسة كاملة (خرائط ذهنية، اختبارات، مسار مراجعة).\n\n"
             "💡 نصيحة: كل ما الدرس يكون أوضح وأكمل، الملخص والأسئلة يكونوا أحسن.\n\n"
             + DISCLAIMER)

ABOUT_TEXT = ("ℹ️ <b>عن البوت</b>\n\n"
              "بوت رفيق الدراسة بيحوّل درسك لحزمة مذاكرة: ملخص، كروت مراجعة، وأسئلة تدريب — بالعربي.\n\n"
              "🌐 المنصة الكاملة: " + SITE_URL + "\n"
              "👨‍💻 مؤسس ومطور المنصة: Mohamed Ramadan\n\n"
              + DISCLAIMER)

# ---------------------------------------------------------------- web
@app.route("/")
def index():
    return ("رفيق الدراسة bot — running ✅\n"
            "uptime: %d s\n" % int(time.time() - STARTED_AT)), 200


@app.route("/health")
def health():
    return jsonify({
        "ok": True,
        "uptime_s": int(time.time() - STARTED_AT),
        "bot_configured": bool(BOT_TOKEN),
        "text_model": TEXT_MODEL,
        "vision": bool(CF_TOKEN and CF_ACCOUNTS),
        "sessions": len(SESSIONS),
    })


@app.route("/tg/<secret>", methods=["POST"])
def webhook(secret):
    if secret != WEBHOOK_SECRET:
        return jsonify({"ok": False}), 403
    hdr = request.headers.get("X-Telegram-Bot-Api-Secret-Token")
    if WEBHOOK_TOKEN and hdr != WEBHOOK_TOKEN:
        return jsonify({"ok": False}), 403
    upd = request.get_json(force=True, silent=True) or {}
    threading.Thread(target=handle_update, args=(upd,), daemon=True).start()
    return jsonify({"ok": True})


def register_webhook():
    base = os.environ.get("RENDER_EXTERNAL_URL") or os.environ.get("PUBLIC_BASE_URL") or ""
    if not (base and BOT_TOKEN):
        log.info("webhook not registered (missing base url or token)")
        return
    url = base.rstrip("/") + "/tg/" + WEBHOOK_SECRET
    params = {"url": url, "allowed_updates": ["message", "callback_query"],
              "drop_pending_updates": False}
    if WEBHOOK_TOKEN:
        params["secret_token"] = WEBHOOK_TOKEN
    r = tg("setWebhook", **params)
    log.info("setWebhook %s -> %s", url, str(r)[:200])


def boot():
    if not BOT_TOKEN:
        log.error("BOT_TOKEN missing")
        return
    me = tg("getMe")
    log.info("bot: %s", str(me.get("result", {}))[:200])
    for attempt in range(6):
        try:
            register_webhook()
            break
        except Exception as e:
            log.warning("register attempt %d failed: %s", attempt, e)
            time.sleep(5)


threading.Thread(target=boot, daemon=True).start()

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 8080)))
