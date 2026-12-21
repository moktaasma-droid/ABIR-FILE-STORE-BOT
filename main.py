# -*- coding: utf-8 -*-
"""
╔═══════════════════════════════════════════════════════════════════╗
║   PREMIUM FILE STORE BOT  (একটাই ফাইল: main.py)                   ║
║   aiogram 3 + SQLite + Gemini AI  — API_ID/API_HASH লাগবে না       ║
║   সব কাজ নিচের মেনু-বাটন ও ইনলাইন বাটনে — কমান্ড লেখা লাগবে না     ║
╚═══════════════════════════════════════════════════════════════════╝

চালানোর নিয়ম:
  1) pip install -r requirements.txt
  2) .env ফাইলে BOT_TOKEN, OWNER_ID, GEMINI_API_KEY বসান
  3) python main.py   →   বটে গিয়ে একবার /start চাপুন, নিচে মেনু-বাটন চলে আসবে

Python 3.10 – 3.13 ব্যবহার করুন।
"""
import os, re, html, json, time, random, string, asyncio, sqlite3, logging
from collections import defaultdict, deque
from datetime import datetime
from urllib.parse import quote
from zoneinfo import ZoneInfo

import aiohttp
from dotenv import load_dotenv

load_dotenv()

from aiogram import Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode, ChatType, ChatMemberStatus, ChatAction
from aiogram.exceptions import (TelegramRetryAfter, TelegramForbiddenError,
                                TelegramBadRequest)
from aiogram.filters import Command
from aiogram.types import (Message, CallbackQuery, ChatJoinRequest,
                           InlineKeyboardMarkup, InlineKeyboardButton,
                           ReplyKeyboardMarkup, KeyboardButton, BotCommand)

try:
    from google import genai
    from google.genai import types
except Exception:  # google-genai ইনস্টল না থাকলে AI বন্ধ থাকবে
    genai = None
    types = None

# ╔══════════════════════ CONFIG — এখানে বসান ══════════════════════╗
# সবচেয়ে নিরাপদ: .env ফাইলে বা হোস্টিং-এর Environment Variables-এ রাখুন।
BOT_TOKEN = os.getenv("BOT_TOKEN", "9175903070:AAEr32_DFeqLswVMZwFZ2Bc1daK5VgmuCTY")                    # @BotFather থেকে
OWNER_ID = int(os.getenv("OWNER_ID", "8761913984") or 0)  # আপনার Telegram numeric ID (@userinfobot থেকে)
OWNER_PASSCODE = os.getenv("OWNER_PASSCODE", "")          # OWNER_ID না দিলে বটে /claim <passcode> দিয়ে owner হওয়া যাবে
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "AQ.Ab8RN6Ijq6BnRIOzEpCG0lNEngNFV3oAI1se8N1KWhaMZnAvEg")          # Google AI Studio থেকে (.env-এ রাখুন)
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "auto")
TIMEZONE = os.getenv("TIMEZONE", "Asia/Dhaka")
DB_PATH = os.getenv("DB_PATH", "bot_data.db")
MAX_FILE_MB = 400
# ╚═══════════════════════════════════════════════════════════════╝

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("fsbot")
TZ = ZoneInfo(TIMEZONE)

# ───────────────────────── DATABASE ─────────────────────────
db = sqlite3.connect(DB_PATH, check_same_thread=False, isolation_level=None)
db.row_factory = sqlite3.Row
db.execute("PRAGMA journal_mode=WAL")

db.executescript("""
CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY, name TEXT, username TEXT, joined INTEGER, last_seen INTEGER,
  banned_until INTEGER DEFAULT 0, ban_reason TEXT DEFAULT '', warns INTEGER DEFAULT 0,
  premium_until INTEGER DEFAULT 0, referred_by INTEGER DEFAULT 0, refs INTEGER DEFAULT 0,
  verified_until INTEGER DEFAULT 0, ai_day TEXT DEFAULT '', ai_count INTEGER DEFAULT 0,
  dead INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS admins(
  id INTEGER PRIMARY KEY, perms TEXT DEFAULT 'upload,broadcast,ban,premium,channels',
  added_by INTEGER, ts INTEGER);
CREATE TABLE IF NOT EXISTS channels(
  id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id INTEGER, title TEXT, link TEXT, admin_id INTEGER,
  is_force INTEGER DEFAULT 1, is_post INTEGER DEFAULT 1, is_active INTEGER DEFAULT 1,
  is_req INTEGER DEFAULT 0, UNIQUE(chat_id, admin_id));
CREATE TABLE IF NOT EXISTS join_requests(chat_id INTEGER, user_id INTEGER, ts INTEGER, PRIMARY KEY(chat_id,user_id));
CREATE TABLE IF NOT EXISTS files(
  code TEXT PRIMARY KEY, title TEXT, tags TEXT, added_by INTEGER, created INTEGER, downloads INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS items(
  id INTEGER PRIMARY KEY AUTOINCREMENT, code TEXT, file_id TEXT, ftype TEXT, fname TEXT, size INTEGER, caption TEXT);
CREATE TABLE IF NOT EXISTS deliveries(
  id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id INTEGER, msg_id INTEGER, delete_at INTEGER, kind TEXT, code TEXT);
CREATE TABLE IF NOT EXISTS dl_log(day TEXT PRIMARY KEY, n INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS verify_tokens(token TEXT PRIMARY KEY, user_id INTEGER, code TEXT, created INTEGER);
CREATE TABLE IF NOT EXISTS coupons(
  code TEXT PRIMARY KEY, days INTEGER, max_uses INTEGER, used INTEGER DEFAULT 0, expires INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS coupon_uses(code TEXT, user_id INTEGER, PRIMARY KEY(code,user_id));
CREATE TABLE IF NOT EXISTS schedules(
  id INTEGER PRIMARY KEY AUTOINCREMENT, admin_id INTEGER, ch_row INTEGER, hhmm TEXT, rep INTEGER DEFAULT 1,
  src_chat INTEGER, src_msg INTEGER, code TEXT, enabled INTEGER DEFAULT 1, last_run TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS settings(k TEXT PRIMARY KEY, v TEXT);
""")


def qa(sql, args=()):
    return db.execute(sql, args).fetchall()


def q1(sql, args=()):
    return db.execute(sql, args).fetchone()


def ex(sql, args=()):
    return db.execute(sql, args).lastrowid


MODULES = {
    "ai": "🤖 AI সহকারী", "referral": "🎁 রেফারেল", "coupon": "🎟 কুপন",
    "shortener": "🔗 শর্টলিংক", "autopost": "⏰ অটো-পোস্ট",
    "antispam": "🛡 অ্যান্টি-স্প্যাম", "autodelete": "⏳ অটো-ডিলিট",
}
DEFAULTS = {
    "force_all": "1",
    "delete_sec": "900", "protect": "0", "warn_limit": "3", "ban_minutes": "60",
    "flood_msgs": "6", "bad_words": "", "ai_free_limit": "30", "ref_days": "1",
    "shortener_url": "", "shortener_key": "", "verify_hours": "12", "verify_min_sec": "8",
    "footer": "", "welcome": "", "ai_moderation": "0", "ai_extra": "", "owner_id": "",
}
for _m in MODULES:
    DEFAULTS["mod_" + _m] = "1"

SETTING_INFO = {
    "delete_sec": ("অটো-ডিলিট সময় (সেকেন্ড, 900 = ১৫ মিনিট)", "num"),
    "warn_limit": ("কয়টা ওয়ার্নিং পর ব্যান", "num"),
    "ban_minutes": ("ব্যানের সময় (মিনিট, 0 = স্থায়ী)", "num"),
    "flood_msgs": ("৫ সেকেন্ডে সর্বোচ্চ মেসেজ (0 = বন্ধ)", "num"),
    "bad_words": ("নিষিদ্ধ শব্দ (কমা দিয়ে আলাদা করুন)", "text"),
    "ai_free_limit": ("ফ্রি ইউজারের দৈনিক AI প্রশ্ন (0 = আনলিমিটেড)", "num"),
    "ref_days": ("প্রতি রেফারে প্রিমিয়াম দিন", "num"),
    "verify_hours": ("শর্টলিংক ভেরিফিকেশন কত ঘণ্টা বৈধ", "num"),
    "verify_min_sec": ("বাইপাস ঠেকাতে ন্যূনতম সেকেন্ড", "num"),
    "shortener_url": ("শর্টনার ডোমেইন (যেমন: example.com)", "text"),
    "shortener_key": ("শর্টনার API key", "text"),
    "footer": ("ফাইল ক্যাপশনের নিচের লেখা", "text"),
    "welcome": ("ওয়েলকাম মেসেজ", "text"),
    "ai_extra": ("AI-এর জন্য অতিরিক্ত নির্দেশ", "text"),
}
TOGGLES = {"force_all": "পুরো বটে ফোর্স-সাব", "protect": "ফরওয়ার্ড/সেভ বন্ধ (প্রটেক্ট)", "ai_moderation": "AI মডারেশন"}
PERMS = {"upload": "আপলোড", "broadcast": "ব্রডকাস্ট", "ban": "ব্যান/আনব্যান",
         "premium": "প্রিমিয়াম", "channels": "চ্যানেল/অটো-পোস্ট"}


def S(k):
    r = q1("SELECT v FROM settings WHERE k=?", (k,))
    return r["v"] if r else DEFAULTS.get(k, "")


def setS(k, v):
    ex("INSERT OR REPLACE INTO settings(k,v) VALUES(?,?)", (k, str(v)))


def Si(k):
    try:
        return int(float(S(k)))
    except Exception:
        return 0


def module_on(n):
    return S("mod_" + n) != "0"


# ───────────────────────── HELPERS / DESIGN ─────────────────────────
LINE = "━━━━━━━━━━━━━━━━━━"


def card(title, *lines, foot=None):
    """সুন্দর কার্ড-স্টাইল মেসেজ"""
    out = f"<b>{title}</b>\n{LINE}\n" + "\n".join(lines)
    if foot:
        out += f"\n{LINE}\n<i>{foot}</i>"
    return out


def now():
    return int(time.time())


def local_now():
    return datetime.now(TZ)


def esc(s):
    return html.escape(str(s if s is not None else ""))


def rand_code(n=10):
    return "".join(random.choices(string.ascii_letters + string.digits, k=n))


def fmt_ts(ts):
    if not ts:
        return "—"
    return datetime.fromtimestamp(ts, TZ).strftime("%d-%m-%Y %H:%M")


def fmt_dur(mins):
    if mins <= 0:
        return "স্থায়ীভাবে"
    if mins < 60:
        return f"{mins} মিনিট"
    if mins < 1440:
        return f"{mins // 60} ঘণ্টা"
    return f"{mins // 1440} দিন"


def dur_text(sec):
    return f"{sec // 60} মিনিট" if sec >= 60 else f"{sec} সেকেন্ড"


def kb(rows):
    out = []
    for row in rows:
        r = []
        for t, d in row:
            if d.startswith(("http://", "https://", "tg://")):
                r.append(InlineKeyboardButton(text=t, url=d))
            else:
                r.append(InlineKeyboardButton(text=t, callback_data=d))
        out.append(r)
    return InlineKeyboardMarkup(inline_keyboard=out)


def md2html(t):
    t = html.escape(t)
    t = re.sub(r"^\s*[\*\-] ", "• ", t, flags=re.M)
    t = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", t, flags=re.S)
    t = re.sub(r"`([^`\n]+)`", r"<code>\1</code>", t)
    return t


def cmd_parts(m: Message):
    parts = (m.text or "").split()
    if parts and parts[0].startswith("/"):
        parts[0] = parts[0].lstrip("/").split("@")[0].lower()
    return parts


async def send_long(m: Message, text: str):
    for i in range(0, len(text), 3900):
        chunk = text[i:i + 3900]
        try:
            await m.answer(chunk)
        except Exception:
            plain = html.unescape(re.sub(r"<[^>]+>", "", chunk))
            await m.answer(plain, parse_mode=None)


async def retry(fn, *a, **k):
    for _ in range(3):
        try:
            return await fn(*a, **k)
        except TelegramRetryAfter as e:
            await asyncio.sleep(int(e.retry_after) + 1)
        except Exception as e:
            log.debug("retry-skip %s: %s", getattr(fn, "__name__", fn), e)
            return None
    return None


async def edit(cb: CallbackQuery, text: str, rows=None):
    try:
        await cb.message.edit_text(text, reply_markup=kb(rows) if rows else None)
    except Exception as e:
        if "message is not modified" not in str(e).lower():
            log.debug("edit fail: %s", e)


# ───────────────────────── ROLES / USERS ─────────────────────────
def owner_id():
    if OWNER_ID:
        return OWNER_ID
    try:
        return int(S("owner_id") or 0)
    except Exception:
        return 0


def is_owner(uid):
    return uid != 0 and uid == owner_id()


def is_admin(uid):
    return is_owner(uid) or q1("SELECT 1 FROM admins WHERE id=?", (uid,)) is not None


def has_perm(uid, p):
    if is_owner(uid):
        return True
    r = q1("SELECT perms FROM admins WHERE id=?", (uid,))
    return bool(r and p in (r["perms"] or "").split(","))


def ensure_user(uid, name="User"):
    if not q1("SELECT 1 FROM users WHERE id=?", (uid,)):
        ex("INSERT INTO users(id,name,username,joined,last_seen) VALUES(?,?,?,?,?)",
           (uid, name, "", now(), now()))


def touch_user(u):
    t = now()
    name = ((u.first_name or "") + " " + (u.last_name or "")).strip() or "User"
    if q1("SELECT 1 FROM users WHERE id=?", (u.id,)):
        ex("UPDATE users SET name=?, username=?, last_seen=?, dead=0 WHERE id=?",
           (name, u.username or "", t, u.id))
    else:
        ex("INSERT INTO users(id,name,username,joined,last_seen) VALUES(?,?,?,?,?)",
           (u.id, name, u.username or "", t, t))


def is_premium(uid):
    if is_admin(uid):
        return True
    r = q1("SELECT premium_until FROM users WHERE id=?", (uid,))
    return bool(r and r["premium_until"] > now())


def add_premium(uid, days):
    ensure_user(uid)
    r = q1("SELECT premium_until FROM users WHERE id=?", (uid,))
    base = max(now(), r["premium_until"] if r else 0)
    ex("UPDATE users SET premium_until=? WHERE id=?", (base + int(days) * 86400, uid))


def rm_premium(uid):
    ex("UPDATE users SET premium_until=0 WHERE id=?", (uid,))


def ban_left(uid):
    """None = ব্যান নেই, -1 = স্থায়ী, নাহলে বাকি সেকেন্ড"""
    r = q1("SELECT banned_until FROM users WHERE id=?", (uid,))
    if not r or r["banned_until"] == 0:
        return None
    if r["banned_until"] == -1:
        return -1
    if r["banned_until"] > now():
        return r["banned_until"] - now()
    ex("UPDATE users SET banned_until=0, warns=0 WHERE id=?", (uid,))
    return None


def do_ban(uid, minutes, reason=""):
    ensure_user(uid)
    until = -1 if minutes <= 0 else now() + minutes * 60
    ex("UPDATE users SET banned_until=?, ban_reason=?, warns=0 WHERE id=?", (until, reason, uid))


def do_unban(uid):
    ex("UPDATE users SET banned_until=0, warns=0 WHERE id=?", (uid,))


def user_info_text(uid):
    r = q1("SELECT * FROM users WHERE id=?", (uid,))
    if not r:
        return "❌ ইউজার পাওয়া যায়নি।"
    bl = ban_left(uid)
    ban = "না" if bl is None else ("স্থায়ী" if bl == -1 else f"হ্যাঁ ({bl // 60} মিনিট বাকি)")
    prem = fmt_ts(r["premium_until"]) if r["premium_until"] > now() else "না"
    role = "👑 Owner" if is_owner(uid) else ("🛡 Admin" if is_admin(uid) else "👤 User")
    uname = ("@" + esc(r["username"])) if r["username"] else "—"
    return card("🔎 ইউজার তথ্য",
                f"👤 নাম: <b>{esc(r['name'])}</b>", f"🔖 ইউজারনেম: {uname}",
                f"🆔 আইডি: <code>{uid}</code>", f"🎭 রোল: {role}",
                f"📅 জয়েন: {fmt_ts(r['joined'])}", f"💎 প্রিমিয়াম: {prem}",
                f"🚫 ব্যান: {ban}", f"⚠️ ওয়ার্ন: {r['warns']}", f"🎁 রেফার: {r['refs']}")


def stats_data():
    t = now()
    ln = local_now()
    day0 = int(ln.replace(hour=0, minute=0, second=0, microsecond=0).timestamp())
    today = ln.strftime("%Y-%m-%d")
    dl = q1("SELECT n FROM dl_log WHERE day=?", (today,))
    return {
        "total_users": q1("SELECT COUNT(*) c FROM users")["c"],
        "new_today": q1("SELECT COUNT(*) c FROM users WHERE joined>=?", (day0,))["c"],
        "active_today": q1("SELECT COUNT(*) c FROM users WHERE last_seen>=?", (day0,))["c"],
        "premium_users": q1("SELECT COUNT(*) c FROM users WHERE premium_until>?", (t,))["c"],
        "banned_users": q1("SELECT COUNT(*) c FROM users WHERE banned_until<>0")["c"],
        "blocked_bot": q1("SELECT COUNT(*) c FROM users WHERE dead=1")["c"],
        "file_links": q1("SELECT COUNT(*) c FROM files")["c"],
        "stored_items": q1("SELECT COUNT(*) c FROM items")["c"],
        "downloads_today": dl["n"] if dl else 0,
        "downloads_total": q1("SELECT COALESCE(SUM(downloads),0) c FROM files")["c"],
        "channels": q1("SELECT COUNT(*) c FROM channels")["c"],
        "admins": q1("SELECT COUNT(*) c FROM admins")["c"],
        "schedules": q1("SELECT COUNT(*) c FROM schedules")["c"],
    }


def stats_text():
    s = stats_data()
    return card("📊 বটের স্ট্যাটাস",
                "<b>👥 ইউজার</b>",
                f"├ মোট: <b>{s['total_users']}</b>",
                f"├ আজ নতুন: <b>{s['new_today']}</b>",
                f"├ আজ সক্রিয়: <b>{s['active_today']}</b>",
                f"├ 💎 প্রিমিয়াম: <b>{s['premium_users']}</b>",
                f"├ 🚫 ব্যান: <b>{s['banned_users']}</b>",
                f"└ 📵 বট ব্লক: <b>{s['blocked_bot']}</b>",
                "",
                "<b>📁 ফাইল</b>",
                f"├ লিংক: <b>{s['file_links']}</b> (আইটেম {s['stored_items']})",
                f"├ আজ ডাউনলোড: <b>{s['downloads_today']}</b>",
                f"└ মোট ডাউনলোড: <b>{s['downloads_total']}</b>",
                "",
                "<b>⚙️ সিস্টেম</b>",
                f"├ 📡 চ্যানেল: <b>{s['channels']}</b>",
                f"├ 🛡 অ্যাডমিন: <b>{s['admins']}</b>",
                f"└ ⏰ শিডিউল: <b>{s['schedules']}</b>",
                foot="আপডেট: " + local_now().strftime("%d-%m-%Y %H:%M"))


def db_search(text, limit=8):
    text = (text or "").lower().strip()
    words = [w for w in re.split(r"\s+", text) if len(w) > 1] or [text]
    cond = " OR ".join(["lower(title) LIKE ? OR lower(tags) LIKE ?"] * len(words))
    args = []
    for w in words:
        args += [f"%{w}%", f"%{w}%"]
    return qa(f"SELECT code,title,tags,downloads FROM files WHERE {cond} ORDER BY downloads DESC LIMIT ?",
              (*args, limit))


def flink(code):
    return f"https://t.me/{ME.username}?start=f_{code}"


def redeem(uid, code):
    code = code.strip().upper()
    c = q1("SELECT * FROM coupons WHERE code=?", (code,))
    if not c or (c["expires"] and c["expires"] < now()):
        return "❌ কুপন অবৈধ বা মেয়াদোত্তীর্ণ।"
    if c["used"] >= c["max_uses"]:
        return "❌ এই কুপনের ব্যবহারের সীমা শেষ।"
    if q1("SELECT 1 FROM coupon_uses WHERE code=? AND user_id=?", (code, uid)):
        return "⚠️ আপনি এই কুপন আগেই ব্যবহার করেছেন।"
    ex("INSERT INTO coupon_uses(code,user_id) VALUES(?,?)", (code, uid))
    ex("UPDATE coupons SET used=used+1 WHERE code=?", (code,))
    add_premium(uid, c["days"])
    return card("🎉 কুপন সফল!", f"💎 আপনি <b>{c['days']} দিনের</b> প্রিমিয়াম পেয়েছেন।", "এখন শর্টলিংক ছাড়াই ফাইল পাবেন।")


# ───────────────────────── BOT & STATE ─────────────────────────
if not BOT_TOKEN:
    raise SystemExit("❌ BOT_TOKEN সেট করা নেই! .env ফাইলে বা main.py-এর CONFIG অংশে BOT_TOKEN বসান।")

bot = Bot(token=BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
dp = Dispatcher()
ME = None
STATE = {}      # uid -> {"act": ..., ...}   (ইনপুট ধাপ)
BATCH = {}      # uid -> [items]
PENDING = {}    # token -> AI-প্রস্তাবিত কাজ (কনফার্ম লাগবে)
FLOOD = defaultdict(lambda: deque(maxlen=30))
AI_HIST = defaultdict(list)
gclient = genai.Client(api_key=GEMINI_API_KEY) if (genai and GEMINI_API_KEY) else None

# ───────────────────────── নিচের মেনু-বাটন (নেভিগেশন) ─────────────────────────
BTN = {
    "search": "🔎 ফাইল খুঁজুন", "ai": "🤖 AI সহকারী", "me": "👤 আমার প্রোফাইল",
    "ref": "🎁 রেফার করুন", "coupon": "🎟 কুপন", "help": "ℹ️ সাহায্য",
    "panel": "🛠 অ্যাডমিন প্যানেল", "stats": "📊 স্ট্যাটাস",
    "batch": "📦 ব্যাচ আপলোড", "bc": "📢 ব্রডকাস্ট",
    "done": "✅ আপলোড শেষ", "cancel": "❌ বাতিল",
}
NAV_LABELS = set(BTN.values())


def main_kb(uid):
    """ইউজার/অ্যাডমিন/ওনার অনুযায়ী স্থায়ী মেনু-কিবোর্ড"""
    if uid in BATCH:
        rows = [[BTN["done"], BTN["cancel"]]]
        ph = "ফাইল/ভিডিও/ছবি পাঠান…"
    else:
        rows = []
        if is_admin(uid):
            rows.append([BTN["panel"], BTN["stats"]])
            r = []
            if has_perm(uid, "upload"):
                r.append(BTN["batch"])
            if has_perm(uid, "broadcast"):
                r.append(BTN["bc"])
            if r:
                rows.append(r)
        rows.append([BTN["search"]] + ([BTN["ai"]] if module_on("ai") else []))
        r = [BTN["me"]]
        if module_on("referral"):
            r.append(BTN["ref"])
        rows.append(r)
        r = []
        if module_on("coupon"):
            r.append(BTN["coupon"])
        r.append(BTN["help"])
        rows.append(r)
        ph = "ফাইলের নাম লিখুন বা প্রশ্ন করুন…"
    return ReplyKeyboardMarkup(keyboard=[[KeyboardButton(text=t) for t in row] for row in rows],
                               resize_keyboard=True, is_persistent=True, input_field_placeholder=ph)


# ───────────────────────── GUARD (ban / spam) ─────────────────────────
async def punish(m: Message, reason: str):
    uid = m.from_user.id
    limit = max(Si("warn_limit"), 1)
    mins = Si("ban_minutes")
    ex("UPDATE users SET warns=warns+1 WHERE id=?", (uid,))
    w = q1("SELECT warns FROM users WHERE id=?", (uid,))["warns"]
    if w >= limit:
        do_ban(uid, mins, reason)
        await m.answer(card("🚫 আপনি ব্যান হয়েছেন", f"কারণ: {esc(reason)}", f"সময়: <b>{fmt_dur(mins)}</b>"))
    else:
        await m.answer(card(f"⚠️ সতর্কতা {w}/{limit}", f"কারণ: {esc(reason)}", f"{limit} বার হলে ব্যান করা হবে।"))


@dp.message.outer_middleware()
async def guard_msg(handler, m: Message, data: dict):
    if not m.from_user or m.chat.type != ChatType.PRIVATE:
        return await handler(m, data)
    uid = m.from_user.id
    touch_user(m.from_user)
    if is_owner(uid):
        return await handler(m, data)
    left = ban_left(uid)
    if left is not None:
        txt = "🚫 আপনি স্থায়ীভাবে ব্যান।" if left == -1 else f"🚫 আপনি ব্যান আছেন। আর {max(left // 60, 1)} মিনিট অপেক্ষা করুন।"
        await m.answer(txt)
        return
    if not is_admin(uid) and module_on("antispam"):
        t = time.time()
        FLOOD[uid].append(t)
        lim = Si("flood_msgs")
        if lim > 0 and len([x for x in FLOOD[uid] if t - x < 5]) > lim:
            FLOOD[uid].clear()
            await punish(m, "ফ্লাড/স্প্যাম (খুব দ্রুত মেসেজ)")
            return
        words = [w.strip().lower() for w in S("bad_words").split(",") if w.strip()]
        txt = (m.text or m.caption or "").lower()
        if words and txt and any(w in txt for w in words):
            await punish(m, "নিষিদ্ধ শব্দ/কনটেন্ট ব্যবহার")
            return
    if not (m.text or "").startswith("/start") and await ask_join(uid, m.chat.id):
        return
    return await handler(m, data)


@dp.callback_query.outer_middleware()
async def guard_cb(handler, cb: CallbackQuery, data: dict):
    uid = cb.from_user.id
    touch_user(cb.from_user)
    if not is_owner(uid) and ban_left(uid) is not None:
        await cb.answer("🚫 আপনি ব্যান আছেন।", show_alert=True)
        return
    if not (cb.data or "").startswith("try:") and cb.message and await ask_join(uid, cb.message.chat.id):
        return await cb.answer()
    return await handler(cb, data)


# ───────────────────────── FORCE-SUB / SHORTLINK / DELIVERY ─────────────────────────
async def is_member(chat_id, uid):
    try:
        mem = await bot.get_chat_member(chat_id, uid)
        if mem.status in (ChatMemberStatus.LEFT, ChatMemberStatus.KICKED):
            return False
        if mem.status == ChatMemberStatus.RESTRICTED and not getattr(mem, "is_member", True):
            return False
        return True
    except TelegramBadRequest:
        return True  # বট অ্যাডমিন না/এরর হলে ইউজারকে আটকাবো না
    except Exception:
        return True


async def missing_channels(uid, added_by):
    if is_admin(uid):
        return []
    rows = qa("SELECT * FROM channels WHERE is_force=1 AND is_active=1 AND (admin_id=? OR admin_id=?)",
              (owner_id(), added_by))
    miss = []
    for ch in rows:
        ok = await is_member(ch["chat_id"], uid)
        if not ok and q1("SELECT 1 FROM join_requests WHERE chat_id=? AND user_id=?", (ch["chat_id"], uid)):
            ok = True
        if not ok:
            miss.append(ch)
    return miss


async def ask_join(uid, chat_id, code=""):
    """ওনারের অন থাকা চ্যানেলে জয়েন না থাকলে জয়েন বাটন দেখায়।"""
    if S("force_all") != "1":
        return False
    miss = await missing_channels(uid, owner_id())
    if not miss:
        return False
    rows = [[("📢 " + ch["title"][:32], ch["link"])] for ch in miss if ch["link"]]
    rows.append([("🔄 জয়েন করেছি", f"try:{code}")])
    await bot.send_message(chat_id, card("🔒 আগে জয়েন করুন", "বট ব্যবহার করতে নিচের চ্যানেলগুলোতে জয়েন করুন,",
                                         "তারপর 🔄 বাটন চাপুন।"), reply_markup=kb(rows))
    return True


async def shorten(url):
    base = S("shortener_url").strip().rstrip("/")
    key = S("shortener_key").strip()
    if not base or not key:
        return None
    api = (base if base.startswith("http") else "https://" + base) + "/api"
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=12)) as s:
            async with s.get(api, params={"api": key, "url": url}) as r:
                raw = await r.text()
        try:
            d = json.loads(raw)
            return d.get("shortenedUrl") or d.get("shortened_url") or d.get("short") or d.get("url")
        except Exception:
            return raw.strip() if raw.strip().startswith("http") else None
    except Exception as e:
        log.warning("shortener error: %s", e)
        return None


async def gate(uid, chat_id, code, check_short=True):
    f = q1("SELECT * FROM files WHERE code=?", (code,))
    if not f:
        return await bot.send_message(chat_id, "❌ ফাইলটি পাওয়া যায়নি বা ডিলিট করা হয়েছে।")
    miss = await missing_channels(uid, f["added_by"])
    if miss:
        rows = [[("📢 " + ch["title"][:32], ch["link"])] for ch in miss if ch["link"]]
        rows.append([("🔄 জয়েন করেছি — আবার চেষ্টা", f"try:{code}")])
        return await bot.send_message(
            chat_id, card("🔒 ফাইল আনলক করুন", "ফাইল পেতে নিচের চ্যানেলগুলোতে জয়েন করুন,",
                          "তারপর 🔄 বাটন চাপুন।"), reply_markup=kb(rows))
    if (check_short and module_on("shortener") and S("shortener_url") and S("shortener_key")
            and not is_premium(uid)):
        vu = q1("SELECT verified_until FROM users WHERE id=?", (uid,))
        if not vu or vu["verified_until"] <= now():
            tok = rand_code(14)
            ex("INSERT INTO verify_tokens(token,user_id,code,created) VALUES(?,?,?,?)", (tok, uid, code, now()))
            short = await shorten(f"https://t.me/{ME.username}?start=v_{tok}")
            if short:
                return await bot.send_message(
                    chat_id,
                    card("🔗 একটি ছোট ভেরিফিকেশন",
                         "নিচের বাটনে চেপে লিংকটি সম্পূর্ণ করুন,", "তারপর ফাইল নিজে থেকেই চলে আসবে।", "",
                         f"✅ ভেরিফাই করলে পরবর্তী <b>{Si('verify_hours')} ঘণ্টা</b> সরাসরি ফাইল পাবেন।",
                         "💎 প্রিমিয়াম ইউজারদের ভেরিফাই লাগে না।"),
                    reply_markup=kb([[("🔗 ভেরিফাই করুন", short)]]))
    await deliver(uid, chat_id, code)


async def verify_token(m: Message, tok: str):
    uid = m.from_user.id
    r = q1("SELECT * FROM verify_tokens WHERE token=?", (tok,))
    if not r or r["user_id"] != uid or now() - r["created"] > 1800:
        return await m.answer("❌ লিংকটি অবৈধ বা মেয়াদোত্তীর্ণ। ফাইলের লিংকে আবার ক্লিক করুন।")
    if now() - r["created"] < Si("verify_min_sec"):
        ex("DELETE FROM verify_tokens WHERE token=?", (tok,))
        return await m.answer("🚫 খুব দ্রুত ভেরিফাই — বাইপাস শনাক্ত হয়েছে! ফাইলের লিংকে আবার ক্লিক করে শর্টলিংক সম্পূর্ণ করুন।")
    ex("DELETE FROM verify_tokens WHERE token=?", (tok,))
    ex("UPDATE users SET verified_until=? WHERE id=?", (now() + Si("verify_hours") * 3600, uid))
    await m.answer("✅ ভেরিফাই সম্পন্ন!")
    await gate(uid, m.chat.id, r["code"], check_short=False)


async def send_cached(chat_id: int, it, cap: str, protect: bool):
    ft, fid = it["ftype"], it["file_id"]
    c = cap[:1024] if cap else None
    if ft == "document":
        return await bot.send_document(chat_id, fid, caption=c, protect_content=protect)
    if ft == "video":
        return await bot.send_video(chat_id, fid, caption=c, protect_content=protect)
    if ft == "audio":
        return await bot.send_audio(chat_id, fid, caption=c, protect_content=protect)
    if ft == "photo":
        return await bot.send_photo(chat_id, fid, caption=c, protect_content=protect)
    if ft == "animation":
        return await bot.send_animation(chat_id, fid, caption=c, protect_content=protect)
    if ft == "voice":
        return await bot.send_voice(chat_id, fid, caption=c, protect_content=protect)
    if ft == "video_note":
        return await bot.send_video_note(chat_id, fid, protect_content=protect)
    if ft == "sticker":
        return await bot.send_sticker(chat_id, fid, protect_content=protect)
    return await bot.send_document(chat_id, fid, caption=c, protect_content=protect)


async def deliver(uid, chat_id, code):
    items = qa("SELECT * FROM items WHERE code=? ORDER BY id", (code,))
    if not items:
        return await bot.send_message(chat_id, "❌ ফাইল পাওয়া যায়নি।")
    protect = S("protect") == "1"
    footer = S("footer")
    dsec = Si("delete_sec") if module_on("autodelete") else 0
    ids = []
    for it in items:
        cap = it["caption"] or ""
        if footer:
            cap = (cap + "\n\n" + footer).strip()
        msg = await retry(send_cached, chat_id, it, cap, protect)
        if msg:
            ids.append(msg.message_id)
        await asyncio.sleep(0.15)
    if not ids:
        return await bot.send_message(chat_id, "❌ ফাইল পাঠানো যায়নি। পরে চেষ্টা করুন।")
    ex("UPDATE files SET downloads=downloads+1 WHERE code=?", (code,))
    today = local_now().strftime("%Y-%m-%d")
    ex("INSERT INTO dl_log(day,n) VALUES(?,1) ON CONFLICT(day) DO UPDATE SET n=n+1", (today,))
    if dsec > 0:
        for i in ids:
            ex("INSERT INTO deliveries(chat_id,msg_id,delete_at,kind,code) VALUES(?,?,?,?,?)",
               (chat_id, i, now() + dsec, "file", code))
        note = await retry(bot.send_message, chat_id,
                           card("⏳ অটো-ডিলিট", f"ফাইলগুলো <b>{dur_text(dsec)}</b> পর মুছে যাবে।",
                                "💾 এখনই ফরওয়ার্ড করুন বা সেভ করে রাখুন।"))
        if note:
            ex("INSERT INTO deliveries(chat_id,msg_id,delete_at,kind,code) VALUES(?,?,?,?,?)",
               (chat_id, note.message_id, now() + dsec, "notice", code))


# ───────────────────────── BACKGROUND LOOPS ─────────────────────────
async def delete_loop():
    while True:
        try:
            rows = qa("SELECT * FROM deliveries WHERE delete_at<=?", (now(),))
            by_chat = defaultdict(list)
            for r in rows:
                if r["kind"] == "file":
                    by_chat[r["chat_id"]].append(r["msg_id"])
            for chat, ids in by_chat.items():
                for i in range(0, len(ids), 90):
                    await retry(bot.delete_messages, chat, ids[i:i + 90])
            for r in rows:
                if r["kind"] == "notice":
                    await retry(bot.edit_message_text,
                                card("⏰ মেয়াদ শেষ", "ফাইলগুলো ডিলিট হয়ে গেছে।", "আবার পেতে নিচের বাটন চাপুন।"),
                                chat_id=r["chat_id"], message_id=r["msg_id"],
                                reply_markup=kb([[("🔁 আবার নিন", flink(r["code"]))]]))
            if rows:
                ex("DELETE FROM deliveries WHERE id IN (%s)" % ",".join(str(r["id"]) for r in rows))
        except Exception as e:
            log.warning("delete_loop: %s", e)
        await asyncio.sleep(15)


def cleanup():
    t = now()
    old_day = datetime.fromtimestamp(t - 90 * 86400, TZ).strftime("%Y-%m-%d")
    ex("DELETE FROM verify_tokens WHERE created<?", (t - 1800,))
    ex("DELETE FROM join_requests WHERE ts<?", (t - 7 * 86400,))
    ex("DELETE FROM dl_log WHERE day<?", (old_day,))
    ex("DELETE FROM deliveries WHERE delete_at<?", (t - 86400,))
    ex("UPDATE users SET banned_until=0, warns=0 WHERE banned_until>0 AND banned_until<?", (t,))
    ex("UPDATE users SET premium_until=0 WHERE premium_until>0 AND premium_until<?", (t,))
    ex("DELETE FROM coupons WHERE expires>0 AND expires<?", (t,))
    ex("DELETE FROM schedules WHERE rep=0 AND last_run<>''")
    for k in list(PENDING):
        if t - PENDING[k]["ts"] > 600:
            PENDING.pop(k, None)
    AI_HIST.clear()
    try:
        db.execute("VACUUM")
    except Exception as e:
        log.warning("vacuum: %s", e)
    log.info("🧹 cleanup done")


async def run_schedule(s):
    ch = q1("SELECT * FROM channels WHERE id=?", (s["ch_row"],))
    today = local_now().strftime("%Y-%m-%d")
    if not ch or not ch["is_active"] or not ch["is_post"]:
        if s["rep"]:
            ex("UPDATE schedules SET last_run=? WHERE id=?", (today, s["id"]))
        return  # চ্যানেল অফ থাকলে পোস্ট যাবে না
    markup = None
    if s["code"]:
        markup = kb([[("📥 ফাইল নিন", flink(s["code"]))]])
    err = None
    try:
        await bot.copy_message(ch["chat_id"], s["src_chat"], s["src_msg"], reply_markup=markup)
    except TelegramRetryAfter as e:
        await asyncio.sleep(int(e.retry_after) + 1)
        return
    except Exception as e:
        err = str(e)
    if s["rep"]:
        ex("UPDATE schedules SET last_run=? WHERE id=?", (today, s["id"]))
    else:
        ex("DELETE FROM schedules WHERE id=?", (s["id"],))
    if err:
        await retry(bot.send_message, s["admin_id"],
                    f"⚠️ অটো-পোস্ট ব্যর্থ ({esc(ch['title'])} • {s['hhmm']}): {esc(err[:200])}")


async def scheduler_loop():
    last_clean = ""
    while True:
        try:
            ln = local_now()
            today, hm = ln.strftime("%Y-%m-%d"), ln.strftime("%H:%M")
            if module_on("autopost"):
                for s in qa("SELECT * FROM schedules WHERE enabled=1 AND hhmm=? AND last_run<>?", (hm, today)):
                    await run_schedule(s)
            if hm in ("04:00", "16:00") and last_clean != today + hm:
                last_clean = today + hm
                cleanup()
        except Exception as e:
            log.warning("scheduler_loop: %s", e)
        await asyncio.sleep(20)


async def run_broadcast(actor, target, src=None, text=None):
    t = now()
    cond = {"all": "1=1", "premium": f"premium_until>{t}", "free": f"premium_until<={t}"}.get(target, "1=1")
    ids = [r["id"] for r in qa(f"SELECT id FROM users WHERE dead=0 AND banned_until=0 AND {cond}")]
    ok = fail = 0
    for uid in ids:
        try:
            if src:
                await bot.copy_message(uid, src[0], src[1])
            else:
                await bot.send_message(uid, text)
            ok += 1
        except TelegramRetryAfter as e:
            await asyncio.sleep(int(e.retry_after) + 1)
            fail += 1
        except TelegramForbiddenError:
            ex("UPDATE users SET dead=1 WHERE id=?", (uid,))
            fail += 1
        except TelegramBadRequest as e:
            if any(w in str(e).lower() for w in ("chat not found", "deactivated", "blocked")):
                ex("UPDATE users SET dead=1 WHERE id=?", (uid,))
            fail += 1
        except Exception:
            fail += 1
        await asyncio.sleep(0.05)
    await retry(bot.send_message, actor, card("📢 ব্রডকাস্ট শেষ", f"✅ সফল: <b>{ok}</b>", f"❌ ব্যর্থ/ব্লক: <b>{fail}</b>",
                                             f"👥 মোট টার্গেট: <b>{len(ids)}</b>"))


# ───────────────────────── AI (Gemini) ─────────────────────────
def ai_allowed(uid):
    if is_premium(uid):
        return True
    lim = Si("ai_free_limit")
    if lim <= 0:
        return True
    today = local_now().strftime("%Y-%m-%d")
    r = q1("SELECT ai_day, ai_count FROM users WHERE id=?", (uid,))
    if not r or r["ai_day"] != today:
        ex("UPDATE users SET ai_day=?, ai_count=0 WHERE id=?", (today, uid))
        return True
    return r["ai_count"] < lim


def ai_used(uid):
    ex("UPDATE users SET ai_count=ai_count+1 WHERE id=?", (uid,))


def build_system(uid, admin):
    s = (f"You are the built-in AI assistant of a Telegram file-store bot (@{ME.username}).\n"
         "Reply in the same language the user writes in (Bangla, English, Hindi, etc.); default to Bangla. "
         "Be short, friendly and clear. Use plain text; use **bold** sparingly.\n"
         f"Bot facts: files are delivered through links like https://t.me/{ME.username}?start=f_CODE . "
         f"Delivered files auto-delete after {max(Si('delete_sec') // 60, 0)} minutes (users can forward or save them). "
         "Free users may need a short-link verification; premium users skip it. "
         "Premium can be earned with referral links (the 'Refer' menu button), coupon codes (the 'Coupon' menu button) or from admins. "
         "The bot is used through the bottom menu buttons, not slash commands.\n"
         "When someone asks for a file, use the search_files tool and always include the returned links. "
         "Never invent links or titles; if nothing is found, say so and suggest other keywords.\n"
         "Normal users can only chat and search files. You cannot grant premium, ban, or change anything for them.\n")
    if admin:
        role = "the OWNER" if is_owner(uid) else "an ADMIN"
        s += (f"\nYou are talking to {role} of the bot. Use the read tools to look at bot data. "
              "For changes call the propose_* tools; they only create a Confirm button for the person, "
              "nothing happens until they tap it. Never say an action is already done before confirmation.\n"
              f"Live stats: {json.dumps(stats_data())}\n")
    if S("ai_extra"):
        s += "\nExtra owner instructions: " + S("ai_extra")
    return s


ALLOWED_AI_SETTINGS = {"delete_sec", "warn_limit", "ban_minutes", "flood_msgs", "ai_free_limit", "ref_days",
                       "verify_hours", "footer", "welcome", "bad_words"}


def build_tools(uid, proposals):
    admin = is_admin(uid)

    def search_files(query: str) -> dict:
        """Search stored files by title/tags. Returns matching files with download links."""
        rows = db_search(query)
        return {"results": [{"title": r["title"], "link": flink(r["code"]), "downloads": r["downloads"]} for r in rows]}

    tools = [search_files]
    if not admin:
        return tools

    def _propose(perm, action, args, desc):
        if not has_perm(uid, perm):
            return f"Not allowed: this admin lacks the '{perm}' permission."
        tok = rand_code(8)
        PENDING[tok] = {"uid": uid, "action": action, "args": args, "ts": now()}
        proposals.append((tok, desc))
        return "Confirmation button sent to the person. Tell them to press Confirm. Nothing has happened yet."

    def get_stats() -> dict:
        """Get live bot statistics (users, premium, downloads, files, channels)."""
        return stats_data()

    def find_user(query: str) -> dict:
        """Find users by numeric id, username or name. Returns up to 5 matches."""
        q = query.strip().lstrip("@")
        if q.isdigit():
            rows = qa("SELECT * FROM users WHERE id=?", (int(q),))
        else:
            rows = qa("SELECT * FROM users WHERE lower(name) LIKE ? OR lower(username) LIKE ? LIMIT 5",
                      (f"%{q.lower()}%", f"%{q.lower()}%"))
        return {"users": [{"id": r["id"], "name": r["name"], "username": r["username"],
                           "premium_until": fmt_ts(r["premium_until"]) if r["premium_until"] > now() else "no",
                           "banned": r["banned_until"] != 0, "warns": r["warns"], "referrals": r["refs"],
                           "joined": fmt_ts(r["joined"])} for r in rows]}

    def list_channels() -> dict:
        """List configured channels with their force-sub/post/active flags."""
        rows = qa("SELECT * FROM channels") if is_owner(uid) else qa("SELECT * FROM channels WHERE admin_id=?", (uid,))
        return {"channels": [{"title": r["title"], "force_sub": bool(r["is_force"]), "auto_post": bool(r["is_post"]),
                              "active": bool(r["is_active"])} for r in rows]}

    def top_files(limit: int = 10) -> dict:
        """Most downloaded files."""
        rows = qa("SELECT code,title,downloads FROM files ORDER BY downloads DESC LIMIT ?", (min(max(limit, 1), 30),))
        return {"files": [{"title": r["title"], "downloads": r["downloads"], "link": flink(r["code"])} for r in rows]}

    def propose_ban_user(user_id: int, minutes: int, reason: str) -> str:
        """Propose banning a user for N minutes (0 = permanent). Needs the person's confirmation."""
        return _propose("ban", "ban", {"user_id": user_id, "minutes": minutes, "reason": reason},
                        f"ইউজার {user_id}-কে {fmt_dur(minutes)} ব্যান করা হবে। কারণ: {reason}")

    def propose_unban_user(user_id: int) -> str:
        """Propose unbanning a user. Needs confirmation."""
        return _propose("ban", "unban", {"user_id": user_id}, f"ইউজার {user_id}-কে আনব্যান করা হবে।")

    def propose_add_premium(user_id: int, days: int) -> str:
        """Propose giving premium days to a user. Needs confirmation."""
        return _propose("premium", "prem_add", {"user_id": user_id, "days": days},
                        f"ইউজার {user_id}-কে {days} দিনের প্রিমিয়াম দেওয়া হবে।")

    def propose_remove_premium(user_id: int) -> str:
        """Propose removing premium from a user. Needs confirmation."""
        return _propose("premium", "prem_rm", {"user_id": user_id}, f"ইউজার {user_id}-এর প্রিমিয়াম বাতিল হবে।")

    def propose_broadcast(text: str, target: str) -> str:
        """Propose broadcasting a text notice. target must be all, premium or free. Needs confirmation."""
        return _propose("broadcast", "broadcast", {"text": text, "target": target},
                        f"{target} ইউজারদের কাছে নোটিশ যাবে:\n{text[:300]}")

    def propose_delete_file(code: str) -> str:
        """Propose deleting a file link by its code. Needs confirmation."""
        return _propose("upload", "delfile", {"code": code}, f"ফাইল লিংক {code} ডিলিট হবে।")

    tools += [get_stats, find_user, list_channels, top_files, propose_ban_user, propose_unban_user,
              propose_add_premium, propose_remove_premium, propose_broadcast, propose_delete_file]

    if is_owner(uid):
        def get_settings() -> dict:
            """Read the bot's current settings (secrets hidden)."""
            return {k: ("***" if "key" in k and S(k) else S(k)) for k in SETTING_INFO}

        def propose_setting(key: str, value: str) -> str:
            """Propose changing a bot setting (owner only). Needs confirmation."""
            if key not in ALLOWED_AI_SETTINGS:
                return "This setting cannot be changed by AI. Allowed: " + ", ".join(sorted(ALLOWED_AI_SETTINGS))
            return _propose("upload", "setting", {"key": key, "value": value}, f"সেটিং {key} = {value}")

        tools += [get_settings, propose_setting]
    return tools


AI_FALLBACK = ["gemini-3.8-flash", "gemini-flash-latest", "gemini-3.5-flash-lite"]
AI_PINNED = [] if GEMINI_MODEL == "auto" or GEMINI_MODEL.startswith("gemini-2.") else [GEMINI_MODEL]
AI_MODELS = list(dict.fromkeys(AI_PINNED + AI_FALLBACK))


async def refresh_models():
    """API key-তে যেসব মডেল আছে তার মধ্যে সবচেয়ে নতুন Flash বেছে নেয়।"""
    try:
        names = [x.name.split("/")[-1] async for x in await gclient.aio.models.list()]
    except Exception as e:
        log.warning("model list error: %s", e)
        return [], str(e).replace(GEMINI_API_KEY, "***")[:300]

    def newest(suffix):
        found = []
        for n in names:
            v = re.fullmatch(r"gemini-(\d+)(?:\.(\d+))?-" + suffix, n)
            if v:
                found.append(((int(v[1]), int(v[2] or 0)), n))
        return [max(found)[1]] if found else []

    AI_MODELS[:] = list(dict.fromkeys(AI_PINNED + newest("flash") + AI_FALLBACK + newest("flash-lite")))
    log.info("AI model: %s", AI_MODELS[0])
    return names, None


async def model_loop():
    while gclient:
        await refresh_models()
        await asyncio.sleep(12 * 3600)


async def ai_answer(uid, parts, proposals):
    if not gclient:
        return "⚠️ AI চালু নেই (GEMINI_API_KEY দেওয়া হয়নি বা google-genai ইনস্টল নেই)।"
    cfg = types.GenerateContentConfig(system_instruction=build_system(uid, is_admin(uid)),
                                      tools=build_tools(uid, proposals))
    contents = AI_HIST[uid][-12:] + [types.Content(role="user", parts=parts)]
    err = None
    for model in AI_MODELS:
        try:
            r = await asyncio.wait_for(
                gclient.aio.models.generate_content(model=model, contents=contents, config=cfg), 90)
            text = (r.text or "").strip() or "দুঃখিত, উত্তর তৈরি করতে পারিনি। আবার চেষ্টা করুন।"
            break
        except Exception as e:
            err = e
            log.warning("AI error (%s): %s", model, e)
            if proposals:  # একই কাজ দুবার প্রস্তাব হওয়া ঠেকাতে
                break
    else:
        err = err or "unknown"
    if "text" not in locals():
        msg = "⚠️ AI এখন ব্যস্ত, একটু পরে আবার চেষ্টা করুন।"
        if is_owner(uid):  # আসল কারণ শুধু ওনার দেখবে
            msg += "\n\nকারণ: " + str(err)[:300].replace(GEMINI_API_KEY, "***")
        return msg
    note = "".join(getattr(p, "text", "") or "" for p in parts) or "[media]"
    AI_HIST[uid] += [types.Content(role="user", parts=[types.Part(text=note)]),
                     types.Content(role="model", parts=[types.Part(text=text)])]
    AI_HIST[uid] = AI_HIST[uid][-12:]
    return text


async def ai_title(base, caption):
    """আপলোডের সময় AI দিয়ে টাইটেল ও ট্যাগ বানায় (সার্চের জন্য)।"""
    plain = re.sub(r"<[^>]+>", "", caption or "")
    fallback = ((base or plain or "File")[:60], "")
    if not gclient or not module_on("ai"):
        return fallback
    try:
        prompt = ("Given a file name and caption, return JSON {\"title\": short clean title (max 60 chars), "
                  "\"tags\": comma separated lowercase keywords in English and Bangla}.\n"
                  f"File name: {base}\nCaption: {plain[:300]}")
        r = await asyncio.wait_for(gclient.aio.models.generate_content(
            model=AI_MODELS[0], contents=prompt,
            config=types.GenerateContentConfig(response_mime_type="application/json")), 12)
        d = json.loads(r.text)
        return (str(d.get("title") or fallback[0])[:60], str(d.get("tags") or "")[:200])
    except Exception:
        return fallback


async def ai_unsafe(text):
    if not gclient:
        return False
    try:
        r = await asyncio.wait_for(gclient.aio.models.generate_content(
            model=AI_MODELS[0],
            contents="Classify this message. Reply only SAFE or UNSAFE. UNSAFE = porn, abuse/harassment, scams, "
                     "spam ads or illegal content.\nMessage: " + text[:500]), 10)
        return "UNSAFE" in (r.text or "").upper()
    except Exception:
        return False


async def ai_handle(m: Message):
    uid = m.from_user.id
    if not module_on("ai") or not gclient:
        return await m.answer("🤖 AI এখন বন্ধ আছে। ফাইল পেতে লিংক ব্যবহার করুন বা নিচের “🔎 ফাইল খুঁজুন” চাপুন।")
    if not ai_allowed(uid):
        return await m.answer(card("⏳ আজকের AI লিমিট শেষ", "রেফার বা কুপন দিয়ে 💎 প্রিমিয়াম নিন,",
                                    "অথবা কাল আবার চেষ্টা করুন।"))
    text = m.text or m.caption or ""
    parts = []
    media = m.voice or m.audio
    try:
        if media:
            if (media.file_size or 0) > 15 * 1024 * 1024:
                return await m.answer("⚠️ অডিও ১৫MB-এর বেশি হলে AI পড়তে পারে না।")
            bio = await bot.download(media)
            parts.append(types.Part.from_bytes(data=bio.getvalue(), mime_type=media.mime_type or "audio/ogg"))
            text = text or "এই ভয়েসে কী বলা হয়েছে বুঝে সরাসরি উত্তর দাও/কাজটি করো।"
        elif m.photo:
            photo = m.photo[-1]
            bio = await bot.download(photo)
            parts.append(types.Part.from_bytes(data=bio.getvalue(), mime_type="image/jpeg"))
            text = text or "এই ছবিতে কী আছে বর্ণনা করো।"
        elif m.document:
            mt = m.document.mime_type or ""
            if not (mt.startswith(("image/", "text/")) or mt == "application/pdf"):
                return await m.answer("⚠️ AI শুধু ছবি, PDF, টেক্সট ও ভয়েস পড়তে পারে।")
            if (m.document.file_size or 0) > 15 * 1024 * 1024:
                return await m.answer("⚠️ ফাইল ১৫MB-এর বেশি হলে AI পড়তে পারে না।")
            bio = await bot.download(m.document)
            parts.append(types.Part.from_bytes(data=bio.getvalue(), mime_type=mt))
            text = text or "এই ফাইলের সারাংশ দাও।"
        elif not text:
            return await m.answer("📝 টেক্সট, ভয়েস, ছবি বা PDF পাঠান।")
    except Exception as e:
        log.warning("media download: %s", e)
        return await m.answer("⚠️ ফাইলটি পড়া যায়নি।")
    if S("ai_moderation") == "1" and not is_admin(uid) and m.text and await ai_unsafe(m.text):
        return await punish(m, "আপত্তিকর/স্প্যাম কনটেন্ট (AI শনাক্ত)")
    parts.append(types.Part(text=text))
    await retry(bot.send_chat_action, m.chat.id, ChatAction.TYPING)
    proposals = []
    ans = await ai_answer(uid, parts, proposals)
    ai_used(uid)
    await send_long(m, md2html(ans))
    for tok, desc in proposals:
        await m.answer(card("🧾 অনুমোদন দরকার", esc(desc)),
                       reply_markup=kb([[("✅ কনফার্ম", f"ai:ok:{tok}"), ("❌ বাতিল", f"ai:no:{tok}")]]))


async def execute_action(uid, action, a):
    """AI-প্রস্তাবিত বা প্যানেলের কাজ — পারমিশন আবার চেক করে।"""
    if action in ("ban", "unban"):
        if not has_perm(uid, "ban"):
            return "❌ অনুমতি নেই।"
        t = int(a["user_id"])
        if is_owner(t) or (is_admin(t) and not is_owner(uid)):
            return "❌ এই ইউজারকে ব্যান/আনব্যান করা যাবে না।"
        if action == "ban":
            do_ban(t, int(a.get("minutes", 0)), a.get("reason", ""))
            return f"✅ {t} ব্যান হয়েছে ({fmt_dur(int(a.get('minutes', 0)))})।"
        do_unban(t)
        return f"✅ {t} আনব্যান হয়েছে।"
    if action in ("prem_add", "prem_rm"):
        if not has_perm(uid, "premium"):
            return "❌ অনুমতি নেই।"
        t = int(a["user_id"])
        if action == "prem_add":
            add_premium(t, int(a["days"]))
            return f"✅ {t}-কে {a['days']} দিনের প্রিমিয়াম দেওয়া হয়েছে।"
        rm_premium(t)
        return f"✅ {t}-এর প্রিমিয়াম বাতিল।"
    if action == "broadcast":
        if not has_perm(uid, "broadcast"):
            return "❌ অনুমতি নেই।"
        asyncio.create_task(run_broadcast(uid, a.get("target", "all"), text=a["text"]))
        return "📢 ব্রডকাস্ট শুরু হয়েছে, শেষে রিপোর্ট পাবেন।"
    if action == "delfile":
        f = q1("SELECT * FROM files WHERE code=?", (a["code"],))
        if not f:
            return "❌ ফাইল পাওয়া যায়নি।"
        if not (is_owner(uid) or (has_perm(uid, "upload") and f["added_by"] == uid)):
            return "❌ অনুমতি নেই।"
        ex("DELETE FROM files WHERE code=?", (a["code"],))
        ex("DELETE FROM items WHERE code=?", (a["code"],))
        return "🗑 ফাইল ডিলিট হয়েছে।"
    if action == "setting":
        if not is_owner(uid) or a["key"] not in ALLOWED_AI_SETTINGS:
            return "❌ অনুমতি নেই।"
        setS(a["key"], a["value"])
        return f"✅ {a['key']} আপডেট হয়েছে।"
    return "❌ অজানা কাজ।"


@dp.callback_query(F.data.startswith("ai:"))
async def ai_confirm_cb(cb: CallbackQuery):
    _, ans, tok = cb.data.split(":")
    p = PENDING.get(tok)
    if not p or p["uid"] != cb.from_user.id or now() - p["ts"] > 600:
        return await cb.answer("⌛ মেয়াদ শেষ বা অনুমতি নেই।", show_alert=True)
    PENDING.pop(tok, None)
    if ans == "no":
        return await edit(cb, "❌ বাতিল করা হয়েছে।")
    res = await execute_action(cb.from_user.id, p["action"], p["args"])
    await edit(cb, res)


# ───────────────────────── USER SCREENS ─────────────────────────
def welcome_text(u):
    custom = S("welcome")
    if custom:
        return custom
    lines = ["📁 ফাইলের লিংকে ক্লিক করলেই ফাইল পাবেন", "🔎 নিচের মেনু থেকে ফাইল খুঁজুন"]
    if module_on("ai"):
        lines.append("🤖 AI-কে লিখে বা ভয়েসে যেকোনো প্রশ্ন করুন")
    if module_on("referral") or module_on("coupon"):
        lines.append("💎 রেফার ও কুপনে ফ্রি প্রিমিয়াম")
    if is_admin(u.id):
        lines += ["", "🛠 আপনি অ্যাডমিন — মেনুতে প্যানেল বাটন আছে"]
    return card(f"✨ স্বাগতম, {esc(u.first_name)}!", *lines, foot="👇 নিচের বাটন থেকে সবকিছু ব্যবহার করুন")


def help_text(uid):
    lines = ["🔎 <b>ফাইল খুঁজুন</b> — নাম লিখে ফাইল খুঁজুন",
             "🤖 <b>AI সহকারী</b> — যেকোনো প্রশ্ন, ভয়েস, ছবি বা PDF পাঠান",
             "👤 <b>আমার প্রোফাইল</b> — প্রিমিয়াম ও রেফারের তথ্য",
             "🎁 <b>রেফার করুন</b> — বন্ধুকে ইনভাইট করে ফ্রি প্রিমিয়াম",
             "🎟 <b>কুপন</b> — কুপন কোড দিয়ে প্রিমিয়াম"]
    if is_admin(uid):
        lines += ["", "<b>🛡 অ্যাডমিন</b>",
                  "🛠 <b>প্যানেল</b> — চ্যানেল, ইউজার, অটো-পোস্ট, সেটিংস সব এখানে",
                  "📦 <b>ব্যাচ আপলোড</b> — একাধিক ফাইল এক লিংকে",
                  "📄 একটি ফাইল সরাসরি পাঠালেই লিংক পাবেন",
                  "💡 AI-কে সাধারণ ভাষায় কাজ বলতেও পারেন"]
    return card("ℹ️ সাহায্য", *lines, foot="কোনো কমান্ড লেখার দরকার নেই — নিচের বাটনই যথেষ্ট")


def profile_text(uid):
    r = q1("SELECT * FROM users WHERE id=?", (uid,))
    prem = f"✅ {fmt_ts(r['premium_until'])} পর্যন্ত" if r["premium_until"] > now() else "❌ নেই"
    if is_admin(uid):
        prem = "👑 সব সুবিধা চালু (অ্যাডমিন)"
    lines = [f"🆔 আইডি: <code>{uid}</code>", f"💎 প্রিমিয়াম: {prem}"]
    if module_on("referral"):
        lines.append(f"🎁 রেফার করেছেন: <b>{r['refs']}</b> জন")
    return card("👤 আমার প্রোফাইল", *lines)


def ref_card(uid):
    if not module_on("referral"):
        return "🎁 রেফারেল সিস্টেম এখন বন্ধ আছে।", None
    r = q1("SELECT refs FROM users WHERE id=?", (uid,))
    link = f"https://t.me/{ME.username}?start=ref_{uid}"
    days = Si("ref_days")
    txt = card("🎁 রেফার করুন, প্রিমিয়াম জিতুন",
               f"প্রতি সফল জয়েনে পাবেন <b>{days} দিনের</b> 💎 প্রিমিয়াম।" if days > 0 else "বন্ধুদের ইনভাইট করুন।",
               "", "🔗 আপনার লিংক:", f"<code>{link}</code>", "",
               f"🏆 এখন পর্যন্ত: <b>{r['refs'] if r else 0}</b> জন")
    share = f"https://t.me/share/url?url={quote(link)}&text={quote('ফাইল ও AI সহকারী — এই বটটা দারুণ!')}"
    return txt, kb([[("📤 বন্ধুদের শেয়ার করুন", share)]])


async def send_search(m: Message, qt: str):
    rows = db_search(qt)
    if not rows:
        return await m.answer(card("😕 কিছু পাওয়া যায়নি", "অন্য শব্দে চেষ্টা করুন,",
                                    "অথবা AI সহকারীকে জিজ্ঞেস করুন।"))
    await m.answer(card(f"🔎 “{esc(qt[:30])}” — {len(rows)}টি ফলাফল", "যেটা দরকার সেটায় চাপুন 👇"),
                   reply_markup=kb([[("📁 " + r["title"][:40], flink(r["code"]))] for r in rows]))


# ───────────────────────── START / NAVIGATION ─────────────────────────
@dp.message(F.chat.type == ChatType.PRIVATE, Command("start"))
async def start_cmd(m: Message):
    uid = m.from_user.id
    parts = cmd_parts(m)
    arg = parts[1] if len(parts) > 1 else ""
    row = q1("SELECT joined, referred_by FROM users WHERE id=?", (uid,))
    is_new = bool(row) and now() - row["joined"] < 60
    if arg.startswith("ref_") and module_on("referral"):
        try:
            rid = int(arg[4:])
        except ValueError:
            rid = 0
        if (rid and rid != uid and row and row["referred_by"] == 0 and is_new
                and q1("SELECT 1 FROM users WHERE id=?", (rid,))):
            ex("UPDATE users SET referred_by=? WHERE id=?", (rid, uid))
            ex("UPDATE users SET refs=refs+1 WHERE id=?", (rid,))
            days = Si("ref_days")
            if days > 0:
                add_premium(rid, days)
            await retry(bot.send_message, rid, card("🎁 নতুন রেফার!", "আপনার লিংকে একজন জয়েন করেছে।",
                                                    f"💎 আপনি <b>{days} দিনের</b> প্রিমিয়াম পেয়েছেন।" if days > 0 else ""))
    if arg.startswith("f_") or arg.startswith("v_"):
        if arg.startswith("f_"):
            await gate(uid, m.chat.id, arg[2:])
        else:
            await verify_token(m, arg[2:])
        if is_new:  # নতুন ইউজারকে মেনু-বাটনও দেখান
            await m.answer(welcome_text(m.from_user), reply_markup=main_kb(uid))
        return
    STATE.pop(uid, None)
    if await ask_join(uid, m.chat.id):
        return
    await m.answer(welcome_text(m.from_user), reply_markup=main_kb(uid))


@dp.message(F.chat.type == ChatType.PRIVATE, Command("cancel"))
async def cancel_cmd(m: Message):
    uid = m.from_user.id
    STATE.pop(uid, None)
    BATCH.pop(uid, None)
    await m.answer("✅ বাতিল করা হয়েছে।", reply_markup=main_kb(uid))


@dp.message(F.chat.type == ChatType.PRIVATE, Command("aicheck"))
async def aicheck_cmd(m: Message):
    if not is_owner(m.from_user.id):
        return
    if not gclient:
        return await m.answer("⚠️ GEMINI_API_KEY নেই বা google-genai ইনস্টল নেই।")
    names, err = await refresh_models()
    if err:
        return await m.answer(f"❌ API key/সংযোগ সমস্যা:\n{esc(err)}")
    try:
        await asyncio.wait_for(gclient.aio.models.generate_content(model=AI_MODELS[0], contents="Say OK"), 30)
        status = "✅ কাজ করছে"
    except Exception as e:
        status = "❌ " + esc(str(e).replace(GEMINI_API_KEY, "***")[:300])
    flash = "\n".join(esc(n) for n in names if n.startswith("gemini") and "flash" in n)
    await send_long(m, f"<b>ব্যবহার হচ্ছে:</b> {esc(AI_MODELS[0])}\n{status}\n\n<b>আপনার key-তে থাকা Flash মডেল:</b>\n{flash}")


@dp.message(F.chat.type == ChatType.PRIVATE, Command("claim"))
async def claim_cmd(m: Message):
    if owner_id():
        return await m.answer("Owner আগেই সেট করা আছে।")
    parts = cmd_parts(m)
    if OWNER_PASSCODE and len(parts) > 1 and parts[1] == OWNER_PASSCODE:
        setS("owner_id", m.from_user.id)
        await retry(m.delete)
        return await bot.send_message(m.chat.id, "👑 আপনি এখন বটের Owner!", reply_markup=main_kb(m.from_user.id))
    await m.answer("❌ পাসকোড ভুল।")


def panel_header(uid):
    role = "👑 Owner" if is_owner(uid) else "🛡 Admin"
    return card("🛠 অ্যাডমিন প্যানেল", f"{role} • নিচের বাটন থেকে কাজ বেছে নিন",
                foot="💡 AI-কে সাধারণ ভাষায় বললেও কাজ হবে")


@dp.message(F.chat.type == ChatType.PRIVATE, Command("panel", "admin"))
async def panel_cmd(m: Message):
    if not is_admin(m.from_user.id):
        return
    STATE.pop(m.from_user.id, None)
    await m.answer(panel_header(m.from_user.id), reply_markup=kb(home_rows(m.from_user.id)))


@dp.message(F.chat.type == ChatType.PRIVATE, F.text.in_(NAV_LABELS))
async def nav(m: Message):
    uid, t = m.from_user.id, m.text
    if t == BTN["done"]:
        return await batch_done(m)
    if t == BTN["cancel"]:
        return await cancel_cmd(m)
    if uid in BATCH:
        return await m.answer("📦 ব্যাচ চলছে — ফাইল পাঠান, শেষে “✅ আপলোড শেষ” চাপুন।", reply_markup=main_kb(uid))
    STATE.pop(uid, None)
    if t == BTN["search"]:
        STATE[uid] = {"act": "search"}
        return await m.answer(card("🔎 ফাইল খুঁজুন", "কী খুঁজছেন? নাম বা বিষয় লিখুন (বাংলা/ইংরেজি)।"),
                              reply_markup=kb([[("❌ বাতিল", "u:cancel")]]))
    if t == BTN["ai"]:
        return await m.answer(card("🤖 AI সহকারী", "এখানে সরাসরি লিখুন বা ভয়েস পাঠান ✍️🎙",
                                    "ছবি বা PDF পাঠালেও আমি পড়ে উত্তর দেব।", "ফাইল খুঁজে দিতেও পারি।"))
    if t == BTN["me"]:
        return await m.answer(profile_text(uid))
    if t == BTN["ref"]:
        txt, mk = ref_card(uid)
        return await m.answer(txt, reply_markup=mk)
    if t == BTN["coupon"]:
        if not module_on("coupon"):
            return await m.answer("🎟 কুপন সিস্টেম এখন বন্ধ আছে।")
        STATE[uid] = {"act": "redeem"}
        return await m.answer(card("🎟 কুপন", "আপনার কুপন কোডটি লিখে পাঠান।"), reply_markup=kb([[("❌ বাতিল", "u:cancel")]]))
    if t == BTN["help"]:
        return await m.answer(help_text(uid))
    if not is_admin(uid):
        return
    if t == BTN["panel"]:
        return await m.answer(panel_header(uid), reply_markup=kb(home_rows(uid)))
    if t == BTN["stats"]:
        return await m.answer(stats_text(), reply_markup=kb([[("🔄 রিফ্রেশ", "p:stats")]]))
    if t == BTN["batch"] and has_perm(uid, "upload"):
        BATCH[uid] = []
        return await m.answer(card("📦 ব্যাচ আপলোড চালু", "একটার পর একটা ফাইল/ভিডিও/ছবি পাঠান।",
                                    "শেষ হলে নিচের “✅ আপলোড শেষ” চাপুন।"), reply_markup=main_kb(uid))
    if t == BTN["bc"] and has_perm(uid, "broadcast"):
        return await m.answer(card("📢 ব্রডকাস্ট", "কাদের কাছে নোটিশ পাঠাবেন?"),
                              reply_markup=kb([[("👥 সবাই", "p:bct:all"), ("💎 প্রিমিয়াম", "p:bct:premium"),
                                                ("🆓 ফ্রি", "p:bct:free")]]))


@dp.callback_query(F.data.startswith("u:"))
async def user_cb(cb: CallbackQuery):
    if cb.data == "u:cancel":
        STATE.pop(cb.from_user.id, None)
        await retry(cb.message.delete)
    await cb.answer()


@dp.callback_query(F.data.startswith("try:"))
async def try_cb(cb: CallbackQuery):
    code = cb.data.split(":", 1)[1]
    await retry(cb.message.delete)
    uid, chat_id = cb.from_user.id, cb.message.chat.id
    if code:
        await gate(uid, chat_id, code)
    elif not await ask_join(uid, chat_id):
        await bot.send_message(chat_id, welcome_text(cb.from_user), reply_markup=main_kb(uid))
    await cb.answer()


@dp.chat_join_request()
async def join_req(r: ChatJoinRequest):
    ex("INSERT OR REPLACE INTO join_requests(chat_id,user_id,ts) VALUES(?,?,?)", (r.chat.id, r.from_user.id, now()))


# ───────────────────────── UPLOAD (single / batch) ─────────────────────────
def media_info(m: Message):
    for attr in ("document", "video", "audio", "photo", "animation", "video_note", "sticker", "voice"):
        o = getattr(m, attr, None)
        if o:
            if attr == "photo":
                o = o[-1]
            return attr, o.file_id, getattr(o, "file_name", None) or "", getattr(o, "file_size", 0) or 0
    return None


async def batch_done(m: Message):
    uid = m.from_user.id
    if not (is_admin(uid) and has_perm(uid, "upload")):
        return
    items = BATCH.pop(uid, None)
    if not items:
        BATCH.pop(uid, None)
        return await m.answer("⚠️ ব্যাচে কোনো ফাইল নেই।", reply_markup=main_kb(uid))
    await finalize_upload(m, uid, items)
    await m.answer("🏠 মূল মেনুতে ফিরে এসেছেন।", reply_markup=main_kb(uid))


async def finalize_upload(m: Message, uid, items):
    code = rand_code()
    base = items[0]["fname"] or re.sub(r"<[^>]+>", "", items[0]["caption"])[:60] or items[0]["ftype"]
    title, tags = await ai_title(base, items[0]["caption"])
    ex("INSERT INTO files(code,title,tags,added_by,created) VALUES(?,?,?,?,?)", (code, title, tags, uid, now()))
    for it in items:
        ex("INSERT INTO items(code,file_id,ftype,fname,size,caption) VALUES(?,?,?,?,?,?)",
           (code, it["file_id"], it["ftype"], it["fname"], it["size"], it["caption"]))
    link = flink(code)
    await m.answer(card("✅ আপলোড সম্পন্ন", f"📝 {esc(title)}", f"🏷 {esc(tags) or '—'}", f"📦 আইটেম: <b>{len(items)}</b>",
                        "", "🔗 লিংক:", f"<code>{link}</code>"),
                   reply_markup=kb([[("📤 শেয়ার", f"https://t.me/share/url?url={quote(link)}"),
                                     ("🗑 ডিলিট", f"p:fd:{code}")]]))


async def handle_upload(m: Message):
    uid = m.from_user.id
    info = media_info(m)
    if not info:
        return False
    ftype, fid, fname, size = info
    if size > MAX_FILE_MB * 1024 * 1024:
        await m.answer(f"❌ ফাইল {MAX_FILE_MB}MB-এর বেশি।")
        return True
    cap = m.html_text if m.caption else ""
    item = dict(file_id=fid, ftype=ftype, fname=fname, size=size, caption=cap)
    if uid in BATCH:
        BATCH[uid].append(item)
        await m.answer(f"➕ <b>{len(BATCH[uid])}</b>টি যোগ হয়েছে।")
    else:
        await finalize_upload(m, uid, [item])
    return True


# ───────────────────────── CHANNELS ─────────────────────────
async def make_invite(chat_id, req):
    inv = await bot.create_chat_invite_link(chat_id, creates_join_request=bool(req))
    return inv.invite_link


async def add_channel(uid, ref):
    chat = await bot.get_chat(ref)
    me_m = await bot.get_chat_member(chat.id, bot.id)
    if me_m.status not in (ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.CREATOR):
        raise ValueError("বটকে আগে ওই চ্যানেলে অ্যাডমিন বানান (invite link তৈরির অনুমতিসহ)।")
    link = ("https://t.me/" + chat.username) if chat.username else await make_invite(chat.id, False)
    owner_key = owner_id() if is_owner(uid) else uid
    return ex("INSERT OR REPLACE INTO channels(chat_id,title,link,admin_id) VALUES(?,?,?,?)",
              (chat.id, chat.title or str(chat.id), link, owner_key)), chat.title


def can_manage_ch(uid, ch):
    return bool(ch) and (is_owner(uid) or ch["admin_id"] == uid)


def ch_flags(ch):
    on = lambda v: "🟢" if v else "🔴"
    return "\n".join([f"{on(ch['is_active'])} সক্রিয়", f"{on(ch['is_force'])} ফোর্স-সাব",
                      f"{on(ch['is_post'])} অটো-পোস্ট", f"{on(ch['is_req'])} রিকোয়েস্ট-জয়েন"])


# ───────────────────────── ADMIN PANEL ─────────────────────────
def home_rows(uid):
    rows = [[("📊 স্ট্যাটাস", "p:stats"), ("📁 ফাইল", "p:fl:0")]]
    r2 = []
    if has_perm(uid, "broadcast"):
        r2.append(("📢 ব্রডকাস্ট", "p:bc"))
    if has_perm(uid, "ban") or has_perm(uid, "premium"):
        r2.append(("👥 ইউজার", "p:users"))
    if r2:
        rows.append(r2)
    if has_perm(uid, "channels"):
        rows.append([("📢 ফোর্স-সাব চ্যানেল", "p:ch"), ("⏰ অটো-পোস্ট", "p:ap")])
    if is_owner(uid):
        rows.append([("🎟 কুপন", "p:cp"), ("👑 অ্যাডমিন", "p:adm")])
        rows.append([("⚙️ সেটিংস", "p:set"), ("🧩 মডিউল", "p:mod")])
    rows.append([("❌ বন্ধ", "p:x")])
    return rows


BACK = [("⬅️ ফিরুন", "p:home")]
CANCEL_ROWS = [[("❌ বাতিল", "p:home")]]


def save_schedule(uid, st, code):
    ex("INSERT INTO schedules(admin_id,ch_row,hhmm,rep,src_chat,src_msg,code) VALUES(?,?,?,?,?,?,?)",
       (uid, st["ch"], st["hhmm"], st["rep"], st["src"][0], st["src"][1], code))
    return card("✅ অটো-পোস্ট সেট হয়েছে", f"🕒 সময়: <b>{st['hhmm']}</b>",
                f"🔁 {'প্রতিদিন' if st['rep'] else 'একবার'}",
                f"📎 ফাইল বাটন: {'আছে' if code else 'নেই'}",
                foot="চ্যানেল অফ থাকলে পোস্ট যাবে না • বটের চ্যাটে মূল পোস্ট ডিলিট করবেন না")


@dp.callback_query(F.data.startswith("p:"))
async def panel_cb(cb: CallbackQuery, override_data: str | None = None):
    uid = cb.from_user.id
    if not is_admin(uid):
        return await cb.answer("❌ অনুমতি নেই", show_alert=True)
    data = override_data or cb.data
    p = data.split(":")[1:]
    act = p[0]
    own = is_owner(uid)

    async def need_owner():
        await cb.answer("👑 শুধু ওনার পারবে", show_alert=True)

    if act == "home":
        STATE.pop(uid, None)
        return await edit(cb, panel_header(uid), home_rows(uid))
    if act == "x":
        return await retry(cb.message.delete)
    if act == "stats":
        return await edit(cb, stats_text(), [[("🔄 রিফ্রেশ", "p:stats")], BACK])

    # ── ফাইল ──
    if act == "fl":
        page = int(p[1])
        where, args = ("", ()) if own else ("WHERE added_by=?", (uid,))
        rows = qa(f"SELECT code,title,downloads FROM files {where} ORDER BY created DESC LIMIT 8 OFFSET ?",
                  (*args, page * 8))
        total = q1(f"SELECT COUNT(*) c FROM files {where}", args)["c"]
        btn = [[(f"🗑 {r['title'][:28]} • ⬇️{r['downloads']}", f"p:fd:{r['code']}")] for r in rows]
        nav_r = []
        if page > 0:
            nav_r.append(("◀️", f"p:fl:{page - 1}"))
        if (page + 1) * 8 < total:
            nav_r.append(("▶️", f"p:fl:{page + 1}"))
        if nav_r:
            btn.append(nav_r)
        btn.append(BACK)
        return await edit(cb, card(f"📁 ফাইল ({total})", "ডিলিট করতে ফাইলে চাপুন।", "",
                                    "📤 নতুন ফাইল: সরাসরি বটে ফাইল পাঠান",
                                    "📦 একাধিক ফাইল: মেনু থেকে “ব্যাচ আপলোড” চাপুন"), btn)
    if act == "fd":
        f = q1("SELECT * FROM files WHERE code=?", (p[1],))
        if not f:
            return await cb.answer("ফাইল নেই", show_alert=True)
        if not (own or f["added_by"] == uid):
            return await cb.answer("❌ এটা আপনার ফাইল নয়", show_alert=True)
        return await edit(cb, card("🗑 ডিলিট করবেন?", f"📝 {esc(f['title'])}", f"<code>{flink(p[1])}</code>"),
                          [[("✅ হ্যাঁ", f"p:fdy:{p[1]}"), ("❌ না", "p:fl:0")]])
    if act == "fdy":
        res = await execute_action(uid, "delfile", {"code": p[1]})
        return await edit(cb, res, [[("📁 ফাইল", "p:fl:0")], BACK])

    # ── ব্রডকাস্ট ──
    if act == "bc":
        if not has_perm(uid, "broadcast"):
            return await cb.answer("❌ অনুমতি নেই", show_alert=True)
        return await edit(cb, card("📢 ব্রডকাস্ট", "কাদের কাছে নোটিশ পাঠাবেন?"),
                          [[("👥 সবাই", "p:bct:all"), ("💎 প্রিমিয়াম", "p:bct:premium"), ("🆓 ফ্রি", "p:bct:free")], BACK])
    if act == "bct":
        STATE[uid] = {"act": "bc", "target": p[1]}
        return await edit(cb, card("✍️ নোটিশ পাঠান", "যে মেসেজটি পাঠাতে চান সেটি এখানে পাঠান",
                                    "(টেক্সট/ছবি/ভিডিও — যেকোনো কিছু)"), CANCEL_ROWS)
    if act == "bcgo":
        st = STATE.pop(uid, None)
        if not st or st.get("act") != "bc_ok":
            return await cb.answer("মেয়াদ শেষ", show_alert=True)
        asyncio.create_task(run_broadcast(uid, st["target"], src=st["src"]))
        return await edit(cb, "📢 ব্রডকাস্ট শুরু হয়েছে। শেষে রিপোর্ট পাবেন।", [BACK])

    # ── ইউজার ──
    if act == "users":
        rows = []
        if has_perm(uid, "ban"):
            rows.append([("🚫 ব্যান", "p:ua:ban"), ("✅ আনব্যান", "p:ua:unban"), ("📃 ব্যান লিস্ট", "p:ubl")])
        if has_perm(uid, "premium"):
            rows.append([("💎 প্রিমিয়াম দিন", "p:ua:prem_add"), ("➖ প্রিমিয়াম বাতিল", "p:ua:prem_rm")])
        rows.append([("🔎 ইউজার তথ্য", "p:ua:uinfo")])
        rows.append(BACK)
        return await edit(cb, card("👥 ইউজার ম্যানেজমেন্ট", "কী করতে চান?"), rows)
    if act == "ua":
        a = p[1]
        need = {"ban": "ban", "unban": "ban", "prem_add": "premium", "prem_rm": "premium"}.get(a)
        if need and not has_perm(uid, need):
            return await cb.answer("❌ অনুমতি নেই", show_alert=True)
        STATE[uid] = {"act": a}
        hints = {"ban": "ID [মিনিট] [কারণ]\nউদাহরণ: <code>123456 60 স্প্যাম</code>\n(মিনিট 0 = স্থায়ী)",
                 "unban": "ইউজারের ID", "prem_add": "ID দিন\nউদাহরণ: <code>123456 30</code>",
                 "prem_rm": "ইউজারের ID", "uinfo": "ইউজারের ID"}
        return await edit(cb, card("✍️ তথ্য পাঠান", hints[a]), [[("⬅️ ইউজার", "p:users")]])
    if act == "ubl":
        rows = qa("SELECT id,name,banned_until FROM users WHERE banned_until<>0 LIMIT 30")
        txt = card("📃 ব্যান লিস্ট", *(
            [f"• <code>{r['id']}</code> {esc(r['name'])} — {'স্থায়ী' if r['banned_until'] == -1 else fmt_ts(r['banned_until'])}"
             for r in rows] or ["কেউ ব্যান নেই।"]))
        return await edit(cb, txt, [[("⬅️ ইউজার", "p:users")]])

    # ── চ্যানেল ──
    if act == "ch":
        if not has_perm(uid, "channels"):
            return await cb.answer("❌ অনুমতি নেই", show_alert=True)
        rows = qa("SELECT * FROM channels") if own else qa("SELECT * FROM channels WHERE admin_id=?", (uid,))
        btn = [[(("🟢 " if r["is_active"] and r["is_force"] else "🔴 ") + r["title"][:34], f"p:cd:{r['id']}")] for r in rows]
        btn.append([("➕ চ্যানেল যোগ", "p:cadd")])
        btn.append(BACK)
        return await edit(cb, card("📡 চ্যানেল", "চ্যানেলে চাপলে অন/অফ ও সেটিং পাবেন।", "",
                                    "ℹ️ ওনারের চ্যানেল সব ফাইলে ফোর্স-সাব হবে;",
                                    "অ্যাডমিনের চ্যানেল শুধু তার আপলোড করা ফাইলে।"), btn)
    if act == "cadd":
        STATE[uid] = {"act": "addch"}
        return await edit(cb, card("➕ চ্যানেল যোগ", "চ্যানেলের @username/ID পাঠান,",
                                    "অথবা চ্যানেল থেকে যেকোনো পোস্ট ফরওয়ার্ড করুন।", "",
                                    "⚠️ বটকে আগে ওই চ্যানেলে অ্যাডমিন বানাতে হবে।"), [[("⬅️ চ্যানেল", "p:ch")]])
    if act in ("cd", "ct", "cdel"):
        ch = q1("SELECT * FROM channels WHERE id=?", (int(p[1]),))
        if not can_manage_ch(uid, ch):
            return await cb.answer("❌ অনুমতি নেই", show_alert=True)
        if act == "cdel":
            ex("DELETE FROM channels WHERE id=?", (ch["id"],))
            return await edit(cb, "🗑 চ্যানেল মুছে ফেলা হয়েছে।", [[("📡 চ্যানেল", "p:ch")]])
        if act == "ct":
            col = {"a": "is_active", "f": "is_force", "p": "is_post", "r": "is_req"}[p[2]]
            ex(f"UPDATE channels SET {col}=1-{col} WHERE id=?", (ch["id"],))
            if col == "is_req" and not (await bot.get_chat(ch["chat_id"])).username:
                try:
                    new = 1 - ch["is_req"]
                    ex("UPDATE channels SET link=? WHERE id=?", (await make_invite(ch["chat_id"], new), ch["id"]))
                except Exception as e:
                    await cb.answer("লিংক বানানো যায়নি: " + str(e)[:100], show_alert=True)
            ch = q1("SELECT * FROM channels WHERE id=?", (ch["id"],))
        i = ch["id"]
        return await edit(cb, card(f"📡 {esc(ch['title'])}", ch_flags(ch)), [
            [("সক্রিয় অন/অফ", f"p:ct:{i}:a")], [("ফোর্স-সাব অন/অফ", f"p:ct:{i}:f")],
            [("অটো-পোস্ট অন/অফ", f"p:ct:{i}:p")], [("রিকোয়েস্ট-জয়েন অন/অফ", f"p:ct:{i}:r")],
            [("🗑 মুছুন", f"p:cdel:{i}"), ("⬅️ ফিরুন", "p:ch")]])

    # ── অটো-পোস্ট ──
    if act == "ap":
        if not has_perm(uid, "channels"):
            return await cb.answer("❌ অনুমতি নেই", show_alert=True)
        rows = qa("SELECT * FROM schedules") if own else qa("SELECT * FROM schedules WHERE admin_id=?", (uid,))
        btn = []
        for s in rows:
            ch = q1("SELECT title FROM channels WHERE id=?", (s["ch_row"],))
            btn.append([(f"{'🟢' if s['enabled'] else '🔴'} {s['hhmm']} • {(ch['title'] if ch else '?')[:22]} • {'প্রতিদিন' if s['rep'] else 'একবার'}",
                         f"p:apt:{s['id']}")])
        btn.append([("➕ নতুন অটো-পোস্ট", "p:apn")])
        btn.append(BACK)
        return await edit(cb, card("⏰ অটো-পোস্ট", f"🕒 সময়ের অঞ্চল: {TIMEZONE}", "শিডিউলে চাপলে অন/অফ বা ডিলিট করা যাবে।"), btn)
    if act == "apn":
        rows = qa("SELECT * FROM channels WHERE is_post=1 AND is_active=1" + ("" if own else " AND admin_id=?"),
                  () if own else (uid,))
        if not rows:
            return await edit(cb, card("⚠️ চ্যানেল নেই", "কোনো অটো-পোস্ট সক্ষম চ্যানেল নেই।",
                                        "আগে চ্যানেল যোগ করে অটো-পোস্ট অন করুন।"), [[("📡 চ্যানেল", "p:ch")]])
        return await edit(cb, card("📡 চ্যানেল বাছুন", "কোন চ্যানেলে পোস্ট হবে?"),
                          [[(r["title"][:36], f"p:apc:{r['id']}")] for r in rows] + [[("⬅️ ফিরুন", "p:ap")]])
    if act == "apc":
        STATE[uid] = {"act": "ap_time", "ch": int(p[1])}
        return await edit(cb, card("🕒 সময় দিন", "২৪ ঘণ্টা ফরম্যাটে সময় লিখুন", "উদাহরণ: <code>18:30</code>"), [[("⬅️ ফিরুন", "p:ap")]])
    if act == "aprep":
        st = STATE.get(uid)
        if not st or st.get("act") != "ap_rep":
            return await cb.answer("মেয়াদ শেষ", show_alert=True)
        st.update(act="ap_content", rep=1 if p[1] == "d" else 0)
        return await edit(cb, card("📝 পোস্ট পাঠান", "যে পোস্টটি যাবে সেটি এখানে পাঠান",
                                    "(টেক্সট/ছবি/ভিডিও — যেমন আছে তেমনই যাবে)"), CANCEL_ROWS)
    if act == "apskip":
        st = STATE.get(uid)
        if not st or st.get("act") != "ap_code":
            return await cb.answer("মেয়াদ শেষ", show_alert=True)
        STATE.pop(uid)
        return await edit(cb, save_schedule(uid, st, None), [[("⏰ অটো-পোস্ট", "p:ap")]])
    if act == "apt":
        s = q1("SELECT * FROM schedules WHERE id=?", (int(p[1]),))
        if not s or not (own or s["admin_id"] == uid):
            return await cb.answer("❌ অনুমতি নেই", show_alert=True)
        return await edit(cb, card(f"⏰ শিডিউল #{s['id']}", f"🕒 {s['hhmm']}", f"🔁 {'প্রতিদিন' if s['rep'] else 'একবার'}",
                                    f"{'🟢 চালু' if s['enabled'] else '🔴 বন্ধ'}"),
                          [[("🔁 অন/অফ", f"p:apx:{s['id']}:t"), ("🗑 ডিলিট", f"p:apx:{s['id']}:d")], [("⬅️ ফিরুন", "p:ap")]])
    if act == "apx":
        s = q1("SELECT * FROM schedules WHERE id=?", (int(p[1]),))
        if s and (own or s["admin_id"] == uid):
            if p[2] == "t":
                ex("UPDATE schedules SET enabled=1-enabled WHERE id=?", (s["id"],))
            else:
                ex("DELETE FROM schedules WHERE id=?", (s["id"],))
        return await panel_cb(cb, override_data="p:ap")

    # ── ওনার-অনলি ──
    if act in ("cp", "cpn", "cpd", "adm", "ada", "ad", "adp", "adr", "ua2", "set", "sv", "st", "mod", "mt") and not own:
        return await need_owner()
    if act == "cp":
        rows = qa("SELECT * FROM coupons")
        txt = card("🎟 কুপন", *([f"• <code>{r['code']}</code> — {r['days']} দিন • {r['used']}/{r['max_uses']}" for r in rows]
                                or ["কোনো কুপন নেই।"]))
        btn = [[(f"🗑 {r['code']}", f"p:cpd:{r['code']}")] for r in rows] + [[("➕ নতুন কুপন", "p:cpn")], BACK]
        return await edit(cb, txt, btn)
    if act == "cpn":
        STATE[uid] = {"act": "newcoupon"}
        return await edit(cb, card("➕ নতুন কুপন", "পাঠান: <code>কোড দিন ব্যবহার-সংখ্যা [মেয়াদ-দিন]</code>",
                                    "উদাহরণ: <code>WELCOME 3 100 30</code>"), [[("⬅️ কুপন", "p:cp")]])
    if act == "cpd":
        ex("DELETE FROM coupons WHERE code=?", (p[1],))
        return await panel_cb(cb, override_data="p:cp")
    if act == "adm":
        rows = qa("SELECT * FROM admins")
        btn = []
        for r in rows:
            u = q1("SELECT name FROM users WHERE id=?", (r["id"],))
            btn.append([(f"🛡 {(u['name'] if u else r['id'])} ({r['id']})", f"p:ad:{r['id']}")])
        btn += [[("➕ অ্যাডমিন যোগ", "p:ada")], BACK]
        return await edit(cb, card("👑 অ্যাডমিন লিস্ট", "চাপলে পারমিশন বদলানো/সরানো যাবে।"), btn)
    if act == "ada":
        STATE[uid] = {"act": "addadmin"}
        return await edit(cb, card("➕ অ্যাডমিন যোগ", "নতুন অ্যাডমিনের Telegram ID পাঠান",
                                    "(অথবা তার কোনো মেসেজ ফরওয়ার্ড করুন)।"), [[("⬅️ অ্যাডমিন", "p:adm")]])
    if act in ("ad", "adp", "adr"):
        aid = int(p[1])
        r = q1("SELECT * FROM admins WHERE id=?", (aid,))
        if not r:
            return await cb.answer("অ্যাডমিন নেই", show_alert=True)
        if act == "adr":
            ex("DELETE FROM admins WHERE id=?", (aid,))
            await retry(bot.send_message, aid, "ℹ️ আপনি আর বটের অ্যাডমিন নন।", reply_markup=main_kb(aid))
            return await panel_cb(cb, override_data="p:adm")
        perms = set(filter(None, (r["perms"] or "").split(",")))
        if act == "adp":
            perms ^= {p[2]}
            ex("UPDATE admins SET perms=? WHERE id=?", (",".join(sorted(perms)), aid))
        btn = [[(("✅ " if k in perms else "⬜ ") + v, f"p:adp:{aid}:{k}")] for k, v in PERMS.items()]
        btn.append([("🚫 ব্যান", f"p:ua2:{aid}"), ("🗑 অ্যাডমিন থেকে সরান", f"p:adr:{aid}")])
        btn.append([("⬅️ ফিরুন", "p:adm")])
        return await edit(cb, card(f"🛡 অ্যাডমিন {aid}", "পারমিশন চালু/বন্ধ করুন:"), btn)
    if act == "ua2":
        res = await execute_action(uid, "ban", {"user_id": int(p[1]), "minutes": 0, "reason": "ওনার কর্তৃক ব্যান"})
        return await edit(cb, res, [[("⬅️ ফিরুন", "p:adm")]])
    if act == "set":
        lines = []
        for k, (label, _t) in SETTING_INFO.items():
            v = S(k)
            if "key" in k and v:
                v = "••••••"
            lines.append(f"• {label}: <code>{esc(v[:40]) or '—'}</code>")
        for k, label in TOGGLES.items():
            lines.append(f"• {label}: {'🟢 অন' if S(k) == '1' else '🔴 অফ'}")
        btn = [[(label.split(" (")[0][:34], f"p:sv:{k}")] for k, (label, _t) in SETTING_INFO.items()]
        btn += [[((f"{'🟢' if S(k) == '1' else '🔴'} " + label), f"p:st:{k}")] for k, label in TOGGLES.items()]
        btn.append(BACK)
        return await edit(cb, card("⚙️ সেটিংস", *lines), btn)
    if act == "sv":
        k = p[1]
        STATE[uid] = {"act": "setval", "key": k}
        return await edit(cb, card("✍️ " + SETTING_INFO[k][0],
                                    f"এখন: <code>{esc(S(k)) if 'key' not in k else '••••'}</code>", "",
                                    "নতুন মান পাঠান (খালি করতে <code>-</code> পাঠান)।"), [[("⬅️ সেটিংস", "p:set")]])
    if act == "st":
        k = p[1]
        setS(k, "0" if S(k) == "1" else "1")
        return await panel_cb(cb, override_data="p:set")
    if act == "mod":
        btn = [[(("🟢 " if module_on(k) else "🔴 ") + v, f"p:mt:{k}")] for k, v in MODULES.items()] + [BACK]
        return await edit(cb, card("🧩 মডিউল", "চাপলে অন/অফ হবে।", "", "ℹ️ নিচের মেনু-বাটন পাল্টাতে ইউজারদের একবার /start চাপতে হবে।"), btn)
    if act == "mt":
        setS("mod_" + p[1], "0" if module_on(p[1]) else "1")
        return await panel_cb(cb, override_data="p:mod")
    await cb.answer()


# ───────────────────────── STATE INPUT HANDLER ─────────────────────────
async def handle_state(m: Message):
    uid = m.from_user.id
    st = STATE.get(uid)
    act = st["act"]
    text = (m.text or "").strip()

    if act == "redeem":
        STATE.pop(uid)
        await m.answer(redeem(uid, text) if text else "❌ কোড পাঠান।")
        return True
    if act == "search":
        if not text:
            await m.answer("📝 নাম লিখে পাঠান।")
            return True
        STATE.pop(uid)
        await send_search(m, text)
        return True
    if not is_admin(uid):
        STATE.pop(uid, None)
        return False

    if act == "bc":
        STATE[uid] = {"act": "bc_ok", "target": st["target"], "src": (m.chat.id, m.message_id)}
        n = q1("SELECT COUNT(*) c FROM users WHERE dead=0 AND banned_until=0")["c"]
        await m.answer(card("📢 নিশ্চিত করুন", f"👆 এই মেসেজটি <b>{st['target']}</b> টার্গেটে পাঠাবেন?", f"👥 সর্বোচ্চ প্রায় {n} জন"),
                       reply_markup=kb([[("✅ পাঠান", "p:bcgo"), ("❌ বাতিল", "p:home")]]))
        return True
    if act in ("ban", "unban", "prem_add", "prem_rm", "uinfo"):
        parts = text.split(maxsplit=2)
        try:
            t = int(parts[0])
        except Exception:
            await m.answer("❌ সঠিক ID দিন।", reply_markup=kb([[("⬅️ ইউজার", "p:users")]]))
            return True
        STATE.pop(uid)
        back = kb([[("⬅️ ইউজার", "p:users")]])
        if act == "uinfo":
            await m.answer(user_info_text(t), reply_markup=back)
        elif act == "ban":
            mins = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else Si("ban_minutes")
            await m.answer(await execute_action(uid, "ban", {"user_id": t, "minutes": mins,
                                                             "reason": parts[2] if len(parts) > 2 else "অ্যাডমিন কর্তৃক ব্যান"}),
                           reply_markup=back)
        elif act == "unban":
            await m.answer(await execute_action(uid, "unban", {"user_id": t}), reply_markup=back)
        elif act == "prem_add":
            d = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 0
            if d <= 0:
                await m.answer("❌ দিন সংখ্যা দিন। যেমন: <code>123456 30</code>")
                return True
            await m.answer(await execute_action(uid, "prem_add", {"user_id": t, "days": d}), reply_markup=back)
            await retry(bot.send_message, t, card("💎 প্রিমিয়াম পেয়েছেন!", f"আপনাকে <b>{d} দিনের</b> প্রিমিয়াম দেওয়া হয়েছে।"))
        else:
            await m.answer(await execute_action(uid, "prem_rm", {"user_id": t}), reply_markup=back)
        return True
    if act == "addch":
        ref = None
        fo = m.forward_origin
        fc = getattr(fo, "chat", None) or getattr(fo, "sender_chat", None) or getattr(m, "forward_from_chat", None)
        if fc:
            ref = fc.id
        elif text:
            ref = int(text) if re.fullmatch(r"-?\d+", text) else re.sub(r"^(https?://)?t\.me/", "@", text.strip())
        if ref is None:
            await m.answer("❌ @username/ID পাঠান বা চ্যানেল থেকে ফরওয়ার্ড করুন।")
            return True
        STATE.pop(uid)
        try:
            rid, title = await add_channel(uid, ref)
            await m.answer(card("✅ চ্যানেল যোগ হয়েছে", f"📡 {esc(title)}"),
                           reply_markup=kb([[("⚙️ সেটিং", f"p:cd:{rid}")], [("📡 চ্যানেল", "p:ch")]]))
        except Exception as e:
            await m.answer(f"❌ যোগ করা যায়নি: {esc(str(e)[:200])}")
        return True
    if act == "addadmin":
        fo = m.forward_origin
        fu = getattr(fo, "sender_user", None) or getattr(m, "forward_from", None)
        try:
            t = fu.id if fu else int(text)
        except Exception:
            await m.answer("❌ সঠিক ID দিন বা মেসেজ ফরওয়ার্ড করুন।")
            return True
        STATE.pop(uid)
        ex("INSERT OR IGNORE INTO admins(id,added_by,ts) VALUES(?,?,?)", (t, uid, now()))
        ensure_user(t)
        await m.answer(card("✅ অ্যাডমিন যোগ হয়েছে", f"🆔 <code>{t}</code>"),
                       reply_markup=kb([[("🛡 পারমিশন ঠিক করুন", f"p:ad:{t}")]]))
        await retry(bot.send_message, t, card("🛡 আপনি এখন অ্যাডমিন", "নিচের মেনুতে অ্যাডমিন বাটন যোগ হয়েছে।"),
                    reply_markup=main_kb(t))
        return True
    if act == "newcoupon":
        try:
            ps = text.split()
            code, days, uses = ps[0].upper(), int(ps[1]), int(ps[2])
            exp = now() + int(ps[3]) * 86400 if len(ps) > 3 else 0
        except Exception:
            await m.answer("❌ ফরম্যাট: <code>কোড দিন ব্যবহার-সংখ্যা [মেয়াদ-দিন]</code>")
            return True
        STATE.pop(uid)
        ex("INSERT OR REPLACE INTO coupons(code,days,max_uses,used,expires) VALUES(?,?,?,0,?)", (code, days, uses, exp))
        await m.answer(card("✅ কুপন তৈরি", f"🎟 <code>{esc(code)}</code>", f"💎 {days} দিন • {uses} বার"),
                       reply_markup=kb([[("🎟 কুপন", "p:cp")]]))
        return True
    if act == "setval":
        k = st["key"]
        val = "" if text == "-" else text
        if SETTING_INFO[k][1] == "num" and not re.fullmatch(r"\d+", val or "x"):
            await m.answer("❌ সংখ্যা দিন।")
            return True
        STATE.pop(uid)
        setS(k, val)
        await m.answer("✅ সেভ হয়েছে।", reply_markup=kb([[("⚙️ সেটিংস", "p:set")]]))
        return True
    if act == "ap_time":
        mt = re.fullmatch(r"([01]?\d|2[0-3]):([0-5]\d)", text)
        if not mt:
            await m.answer("❌ সময় ঠিক নয়। যেমন: <code>18:30</code>")
            return True
        STATE[uid] = {"act": "ap_rep", "ch": st["ch"], "hhmm": f"{int(mt.group(1)):02d}:{mt.group(2)}"}
        await m.answer(card("🔁 কতবার পোস্ট হবে?", f"🕒 সময়: <b>{int(mt.group(1)):02d}:{mt.group(2)}</b>"),
                       reply_markup=kb([[("📆 প্রতিদিন", "p:aprep:d"), ("1️⃣ একবার", "p:aprep:o")]]))
        return True
    if act == "ap_content":
        STATE[uid] = {**st, "act": "ap_code", "src": (m.chat.id, m.message_id)}
        await m.answer(card("📎 ফাইল বাটন (ঐচ্ছিক)", "পোস্টের নিচে “📥 ফাইল নিন” বাটন চান?",
                            "চাইলে ফাইল-লিংক বা তার কোড পাঠান,", "না চাইলে নিচের বাটন চাপুন।"),
                       reply_markup=kb([[("⏭ বাটন ছাড়া পোস্ট করুন", "p:apskip")], [("❌ বাতিল", "p:home")]]))
        return True
    if act == "ap_code":
        code = text.split("f_")[-1].strip() if text else ""
        if not code or not q1("SELECT 1 FROM files WHERE code=?", (code,)):
            await m.answer("❌ এই কোডের ফাইল নেই। আবার দিন, অথবা “বাটন ছাড়া পোস্ট” চাপুন।")
            return True
        STATE.pop(uid)
        await m.answer(save_schedule(uid, st, code), reply_markup=kb([[("⏰ অটো-পোস্ট", "p:ap")]]))
        return True
    return False


# ───────────────────────── GENERIC (upload / AI) ─────────────────────────
@dp.message(F.chat.type == ChatType.PRIVATE)
async def generic(m: Message):
    if not m.from_user:
        return
    uid = m.from_user.id
    if m.text and m.text.startswith("/"):
        return
    if uid in STATE and await handle_state(m):
        return
    if is_admin(uid) and has_perm(uid, "upload") and not m.voice and media_info(m):
        return await handle_upload(m)
    if not (m.text or m.caption or media_info(m)):
        return  # সার্ভিস মেসেজ এড়িয়ে যান
    await ai_handle(m)


# ───────────────────────── MAIN ─────────────────────────
async def main():
    global ME
    ME = await bot.get_me()
    log.info("✅ Bot started as @%s", ME.username)
    if not owner_id():
        log.warning("⚠️ OWNER_ID সেট নেই! OWNER_ID দিন অথবা OWNER_PASSCODE সেট করে বটে /claim <passcode> লিখুন।")
    if not gclient:
        log.warning("⚠️ Gemini AI বন্ধ (GEMINI_API_KEY নেই বা google-genai ইনস্টল হয়নি)।")
    await retry(bot.set_my_commands, [BotCommand(command="start", description="🏠 মেনু খুলুন")])
    del_task = asyncio.create_task(delete_loop())
    sch_task = asyncio.create_task(scheduler_loop())
    ai_task = asyncio.create_task(model_loop())
    try:
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        del_task.cancel()
        sch_task.cancel()
        ai_task.cancel()
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
