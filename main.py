# -*- coding: utf-8 -*-
"""
PREMIUM FILE STORE BOT  (একটাই ফাইল: main.py)
aiogram 3 + SQLite + Gemini AI  — API_ID/API_HASH লাগবে না

চালানোর নিয়ম:
  VPS:    pip install aiogram google-genai python-dotenv aiohttp
          python main.py
  Render: Build Command → pip install aiogram google-genai python-dotenv aiohttp
          Start Command → python main.py
SQLite ফাইল নিজে থেকেই তৈরি হয়।
BOT_TOKEN ও GEMINI_API_KEY ফাইলে লিখবেন না — Environment Variable বা .env-এ দিন।
Python 3.10 – 3.13
"""
import os, re, html, json, hashlib, time, random, string, asyncio, sqlite3, logging
from collections import defaultdict, deque
from datetime import datetime
from urllib.parse import quote
from zoneinfo import ZoneInfo

import aiohttp
from aiohttp import web

try:
    from dotenv import load_dotenv
    load_dotenv()
except Exception:
    pass

from aiogram import Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode, ChatType, ChatMemberStatus, ChatAction
from aiogram.exceptions import TelegramRetryAfter, TelegramForbiddenError
from aiogram.filters import Command
from aiogram.types import (Message, CallbackQuery, ChatJoinRequest, InlineKeyboardMarkup,
                           InlineKeyboardButton, ReplyKeyboardMarkup, KeyboardButton, BotCommand,
                           ChatPermissions, FSInputFile, ErrorEvent, ReactionTypeEmoji)

try:
    from google import genai
    from google.genai import types
except Exception:
    genai = None
    types = None

# ╔══════════════════════ CONFIG ══════════════════════╗
# Environment Variable দিলে সেটাই নেবে, না দিলে নিচের মান
BOT_TOKEN = os.getenv("BOT_TOKEN") or ""
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY") or ""
OWNER_ID = int(os.getenv("OWNER_ID") or "8761913984")
OWNER_PASSCODE = os.getenv("OWNER_PASSCODE", "")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "auto")
TIMEZONE = os.getenv("TIMEZONE", "Asia/Dhaka")
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.getenv("DB_PATH") or os.path.join(BASE_DIR, "bot_data.db")
MAX_FILE_MB = 400
# ╚════════════════════════════════════════════════════╝

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("fsbot")
TZ = ZoneInfo(TIMEZONE)

# ───────────────────────── DATABASE ─────────────────────────
os.makedirs(os.path.dirname(DB_PATH) or ".", exist_ok=True)
db = sqlite3.connect(DB_PATH, check_same_thread=False, isolation_level=None)
db.row_factory = sqlite3.Row
db.execute("PRAGMA journal_mode=WAL")

SCHEMA = """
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
CREATE TABLE IF NOT EXISTS buttons(
  id INTEGER PRIMARY KEY AUTOINCREMENT, label TEXT UNIQUE, kind TEXT, content TEXT, owner_id INTEGER,
  enabled INTEGER DEFAULT 1, created INTEGER);
CREATE TABLE IF NOT EXISTS guides(
  id INTEGER PRIMARY KEY AUTOINCREMENT, problem TEXT UNIQUE, answer TEXT, ftype TEXT DEFAULT '',
  file_id TEXT DEFAULT '', created INTEGER);
CREATE TABLE IF NOT EXISTS chats(chat_id INTEGER PRIMARY KEY, title TEXT);
CREATE TABLE IF NOT EXISTS group_warns(chat_id INTEGER, user_id INTEGER, warns INTEGER, PRIMARY KEY(chat_id,user_id));
"""
db.executescript(SCHEMA)


def qa(sql, args=()):
    return db.execute(sql, args).fetchall()


def q1(sql, args=()):
    return db.execute(sql, args).fetchone()


def ex(sql, args=()):
    return db.execute(sql, args).lastrowid


MODULES = {"ai": "🤖 AI সহকারী", "referral": "🎁 রেফারেল", "coupon": "🎟 কুপন", "shortener": "🔗 শর্টলিংক",
           "autopost": "⏰ অটো-পোস্ট", "antispam": "🛡 অ্যান্টি-স্প্যাম", "autodelete": "⏳ অটো-ডিলিট"}
DEFAULTS = {"force_all": "1", "delete_sec": "900", "protect": "0", "warn_limit": "3", "ban_minutes": "60",
            "flood_msgs": "6", "bad_words": "", "ai_free_limit": "30", "ref_days": "1", "shortener_url": "",
            "shortener_key": "", "verify_hours": "12", "verify_min_sec": "8", "footer": "", "welcome": "",
            "ai_moderation": "0", "ai_extra": "", "owner_id": "", "group_antilink": "1", "last_backup": ""}
DEFAULTS.update({"mod_" + m: "1" for m in MODULES})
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
TOGGLES = {"force_all": "পুরো বটে ফোর্স-সাব", "protect": "ফরওয়ার্ড/সেভ বন্ধ (প্রটেক্ট)",
           "ai_moderation": "AI মডারেশন", "group_antilink": "গ্রুপে লিংক নিষেধ"}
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


# ───────────────────────── HELPERS ─────────────────────────
LINE = "━━━━━━━━━━━━━━━━━━"


def card(title, *lines, foot=None):
    out = f"<b>{title}</b>\n{LINE}\n" + "\n".join(lines)
    return out + (f"\n{LINE}\n<i>{foot}</i>" if foot else "")


def now():
    return int(time.time())


def local_now():
    return datetime.now(TZ)


def esc(s):
    return html.escape(str(s if s is not None else ""))


def rand_code(n=10):
    return "".join(random.SystemRandom().choices(string.ascii_letters + string.digits, k=n))


def fmt_ts(ts):
    return datetime.fromtimestamp(ts, TZ).strftime("%d-%m-%Y %H:%M") if ts else "—"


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
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text=t, url=d) if d.startswith(("http://", "https://", "tg://"))
        else InlineKeyboardButton(text=t, callback_data=d) for t, d in row] for row in rows])


def md2html(t):
    t = html.escape(t)
    t = re.sub(r"^\s*[\*\-] ", "• ", t, flags=re.M)
    t = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", t, flags=re.S)
    return re.sub(r"`([^`\n]+)`", r"<code>\1</code>", t)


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
            await m.answer(html.unescape(re.sub(r"<[^>]+>", "", chunk)), parse_mode=None)


async def retry(fn, *a, **k):
    for _ in range(3):
        try:
            return await fn(*a, **k)
        except TelegramRetryAfter as e:
            await asyncio.sleep(int(e.retry_after) + 1)
        except Exception as e:
            log.debug("retry-skip: %s", e)
            return None
    return None


async def edit(cb: CallbackQuery, text: str, rows=None):
    try:
        await cb.message.edit_text(text, reply_markup=kb(rows) if rows else None)
    except Exception as e:
        if "message is not modified" not in str(e).lower():
            log.warning("edit fail: %s", e)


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
        ex("INSERT INTO users(id,name,username,joined,last_seen) VALUES(?,?,?,?,?)", (uid, name, "", now(), now()))


def touch_user(u):
    t = now()
    name = ((u.first_name or "") + " " + (u.last_name or "")).strip() or "User"
    if q1("SELECT 1 FROM users WHERE id=?", (u.id,)):
        ex("UPDATE users SET name=?, username=?, last_seen=?, dead=0 WHERE id=?", (name, u.username or "", t, u.id))
    else:
        ex("INSERT INTO users(id,name,username,joined,last_seen) VALUES(?,?,?,?,?)", (u.id, name, u.username or "", t, t))


def is_premium(uid):
    if is_admin(uid):
        return True
    r = q1("SELECT premium_until FROM users WHERE id=?", (uid,))
    return bool(r and r["premium_until"] > now())


def add_premium(uid, days):
    ensure_user(uid)
    r = q1("SELECT premium_until FROM users WHERE id=?", (uid,))
    base = max(now(), r["premium_until"])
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
    return card("🔎 ইউজার তথ্য", f"👤 নাম: <b>{esc(r['name'])}</b>", f"🔖 ইউজারনেম: {uname}",
                f"🆔 আইডি: <code>{uid}</code>", f"🎭 রোল: {role}", f"📅 জয়েন: {fmt_ts(r['joined'])}",
                f"💎 প্রিমিয়াম: {prem}", f"🚫 ব্যান: {ban}", f"⚠️ ওয়ার্ন: {r['warns']}", f"🎁 রেফার: {r['refs']}")


def stats_data():
    t = now()
    ln = local_now()
    day0 = int(ln.replace(hour=0, minute=0, second=0, microsecond=0).timestamp())
    dl = q1("SELECT n FROM dl_log WHERE day=?", (ln.strftime("%Y-%m-%d"),))

    def c(sql, *a):
        return q1(sql, a)[0]

    return {"total_users": c("SELECT COUNT(*) FROM users"),
            "new_today": c("SELECT COUNT(*) FROM users WHERE joined>=?", day0),
            "active_today": c("SELECT COUNT(*) FROM users WHERE last_seen>=?", day0),
            "premium_users": c("SELECT COUNT(*) FROM users WHERE premium_until>?", t),
            "banned_users": c("SELECT COUNT(*) FROM users WHERE banned_until<>0"),
            "blocked_bot": c("SELECT COUNT(*) FROM users WHERE dead=1"),
            "file_links": c("SELECT COUNT(*) FROM files"), "stored_items": c("SELECT COUNT(*) FROM items"),
            "downloads_today": dl["n"] if dl else 0,
            "downloads_total": c("SELECT COALESCE(SUM(downloads),0) FROM files"),
            "channels": c("SELECT COUNT(*) FROM channels"), "admins": c("SELECT COUNT(*) FROM admins"),
            "schedules": c("SELECT COUNT(*) FROM schedules"), "buttons": c("SELECT COUNT(*) FROM buttons")}


def stats_text():
    s = stats_data()
    return card("📊 বটের স্ট্যাটাস",
                f"👥 মোট ইউজার: <b>{s['total_users']}</b>", f"├ আজ নতুন: <b>{s['new_today']}</b>",
                f"├ আজ সক্রিয়: <b>{s['active_today']}</b>", f"├ 💎 প্রিমিয়াম: <b>{s['premium_users']}</b>",
                f"├ 🚫 ব্যান: <b>{s['banned_users']}</b>", f"└ 📵 বট ব্লক: <b>{s['blocked_bot']}</b>", "",
                f"📁 লিংক: <b>{s['file_links']}</b> (আইটেম {s['stored_items']})",
                f"├ আজ ডাউনলোড: <b>{s['downloads_today']}</b>", f"└ মোট ডাউনলোড: <b>{s['downloads_total']}</b>", "",
                f"📡 চ্যানেল: <b>{s['channels']}</b> • 🛡 অ্যাডমিন: <b>{s['admins']}</b>",
                f"⏰ শিডিউল: <b>{s['schedules']}</b> • 🔘 বাটন: <b>{s['buttons']}</b>",
                foot="আপডেট: " + local_now().strftime("%d-%m-%Y %H:%M"))


def db_search(text, limit=8):
    text = (text or "").lower().strip()
    words = [w for w in text.split() if len(w) > 1] or [text]
    cond = " OR ".join(["lower(title) LIKE ? OR lower(tags) LIKE ?"] * len(words))
    args = [f"%{w}%" for w in words for _ in range(2)]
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
    return card("🎉 কুপন সফল!", f"💎 আপনি <b>{c['days']} দিনের</b> প্রিমিয়াম পেয়েছেন।")


# ───────────────────────── BOT & STATE ─────────────────────────
if not BOT_TOKEN:
    raise SystemExit("❌ BOT_TOKEN সেট করা নেই!")
bot = Bot(token=BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
dp = Dispatcher()
ME = None
STATE, BATCH, PENDING = {}, {}, {}
PICK, LAST_MEDIA = {}, {}   # মিডিয়া নিয়ে কী করবে, সেই অপেক্ষা
FLOOD = defaultdict(lambda: deque(maxlen=30))
AI_HIST = defaultdict(list)
try:
    gclient = genai.Client(api_key=GEMINI_API_KEY) if (genai and GEMINI_API_KEY) else None
except Exception as e:
    log.warning("Gemini init: %s", e)
    gclient = None

# ───────────────────────── মেনু-বাটন ─────────────────────────
BTN = {"search": "🔎 ফাইল খুঁজুন", "ai": "🤖 AI সহকারী", "me": "👤 আমার প্রোফাইল", "ref": "🎁 রেফার করুন",
       "coupon": "🎟 কুপন", "help": "ℹ️ সাহায্য", "panel": "🛠 অ্যাডমিন প্যানেল", "stats": "📊 স্ট্যাটাস",
       "batch": "📦 ব্যাচ আপলোড", "fsub": "📢 ফোর্স সাবস্ক্রাইব", "bc": "📢 ব্রডকাস্ট", "done": "✅ আপলোড শেষ", "cancel": "❌ বাতিল"}


def main_kb(uid):
    if uid in BATCH:
        rows, ph = [["done", "cancel"]], "ফাইল/লিংক পাঠান…"
    else:
        rows = []
        if is_admin(uid):
            rows.append(["panel", "stats"])
            if has_perm(uid, "channels"):
                rows.append(["fsub"])
            rows.append((["batch"] if has_perm(uid, "upload") else []) + (["bc"] if has_perm(uid, "broadcast") else []))
        rows.append(["search"] + (["ai"] if module_on("ai") else []))
        rows.append(["me"] + (["ref"] if module_on("referral") else []))
        rows.append((["coupon"] if module_on("coupon") else []) + ["help"])
        ph = "ফাইলের নাম লিখুন বা প্রশ্ন করুন…"
    out = [[label_of(k) for k in row if not hidden(k)] for row in rows]
    if uid not in BATCH:
        custom = [r["label"] for r in qa("SELECT label FROM buttons WHERE enabled=1 ORDER BY id")]
        out += [custom[i:i + 2] for i in range(0, len(custom), 2)]
    return ReplyKeyboardMarkup(keyboard=[[KeyboardButton(text=t) for t in row] for row in out if row],
                               resize_keyboard=True, is_persistent=True, input_field_placeholder=ph)


# ───────────────────────── GUARD (ban / spam) ─────────────────────────
async def punish(m: Message, reason: str):
    uid = m.from_user.id
    limit, mins = max(Si("warn_limit"), 1), Si("ban_minutes")
    ex("UPDATE users SET warns=warns+1 WHERE id=?", (uid,))
    w = q1("SELECT warns FROM users WHERE id=?", (uid,))["warns"]
    if w >= limit:
        do_ban(uid, mins, reason)
        await m.answer(card("🚫 আপনি ব্যান হয়েছেন", f"কারণ: {esc(reason)}", f"সময়: <b>{fmt_dur(mins)}</b>"))
    else:
        await m.answer(card(f"⚠️ সতর্কতা {w}/{limit}", f"কারণ: {esc(reason)}"))


@dp.message.outer_middleware()
async def guard_msg(handler, m: Message, data: dict):
    if not m.from_user or m.chat.type != ChatType.PRIVATE:
        return await handler(m, data)
    uid = m.from_user.id
    touch_user(m.from_user)
    bg(bot.send_chat_action(m.chat.id, ChatAction.TYPING))
    if is_owner(uid):
        return await handler(m, data)
    left = ban_left(uid)
    if left is not None:
        await m.answer("🚫 আপনি স্থায়ীভাবে ব্যান।" if left == -1
                       else f"🚫 আপনি ব্যান আছেন। আর {max(left // 60, 1)} মিনিট অপেক্ষা করুন।")
        return
    if not is_admin(uid) and module_on("antispam"):
        t = time.time()
        FLOOD[uid].append(t)
        lim = Si("flood_msgs")
        if lim > 0 and len([x for x in FLOOD[uid] if t - x < 5]) > lim:
            FLOOD[uid].clear()
            return await punish(m, "ফ্লাড/স্প্যাম")
        if bad_text(m.text or m.caption or ""):
            return await punish(m, "গালাগালি/নিষিদ্ধ শব্দ")
    if not (m.text or "").startswith("/start") and await ask_join(uid, m.chat.id):
        return
    return await handler(m, data)


@dp.callback_query.outer_middleware()
async def guard_cb(handler, cb: CallbackQuery, data: dict):
    uid = cb.from_user.id
    ensure_user(uid, cb.from_user.full_name)
    if not is_owner(uid) and ban_left(uid) is not None:
        return await cb.answer("🚫 আপনি ব্যান আছেন।", show_alert=True)
    if (not (cb.data or "").startswith("try:") and cb.message and cb.message.chat.type == ChatType.PRIVATE
            and await ask_join(uid, cb.message.chat.id)):
        return await cb.answer()
    result = await handler(cb, data)
    await retry(cb.answer)  # বাটনের লোডিং থামায়
    return result


# ───────────────────────── FORCE-SUB / SHORTLINK / DELIVERY ─────────────────────────
async def is_member(chat_id, uid):
    try:
        mem = await bot.get_chat_member(chat_id, uid)
        if mem.status in (ChatMemberStatus.LEFT, ChatMemberStatus.KICKED):
            return False
        return not (mem.status == ChatMemberStatus.RESTRICTED and not getattr(mem, "is_member", True))
    except Exception:
        return True  # বট অ্যাডমিন না/এরর হলে ইউজারকে আটকাবো না


async def missing_channels(uid, added_by):
    if is_admin(uid):
        return []
    rows = qa("SELECT * FROM channels WHERE is_force=1 AND is_active=1 AND (admin_id=? OR admin_id=?)",
              (owner_id(), added_by))
    joined = await asyncio.gather(*(is_member(ch["chat_id"], uid) for ch in rows))
    return [ch for ch, ok in zip(rows, joined) if not ok
            and not q1("SELECT 1 FROM join_requests WHERE chat_id=? AND user_id=?", (ch["chat_id"], uid))]


def join_rows(miss, code):
    rows = [[("📢 " + ch["title"][:32], ch["link"])] for ch in miss if ch["link"]]
    return rows + [[("🔄 জয়েন করেছি", f"try:{code}")]]


async def ask_join(uid, chat_id, code=""):
    if S("force_all") != "1":
        return False
    miss = await missing_channels(uid, owner_id())
    if not miss:
        return False
    await bot.send_message(chat_id, card("🔒 আগে জয়েন করুন", "নিচের চ্যানেলগুলোতে জয়েন করে 🔄 চাপুন।"),
                           reply_markup=kb(join_rows(miss, code)))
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
                raw = (await r.text()).strip()
        try:
            d = json.loads(raw)
            return d.get("shortenedUrl") or d.get("shortened_url") or d.get("short") or d.get("url")
        except Exception:
            return raw if raw.startswith("http") else None
    except Exception as e:
        log.warning("shortener error: %s", e)
        return None


async def gate(uid, chat_id, code, check_short=True):
    f = q1("SELECT * FROM files WHERE code=?", (code,))
    if not f:
        return await bot.send_message(chat_id, "❌ ফাইলটি পাওয়া যায়নি বা ডিলিট করা হয়েছে।")
    miss = await missing_channels(uid, f["added_by"])
    if miss:
        return await bot.send_message(chat_id, card("🔒 ফাইল আনলক করুন", "জয়েন করে 🔄 চাপুন।"),
                                      reply_markup=kb(join_rows(miss, code)))
    if (check_short and module_on("shortener") and S("shortener_url") and S("shortener_key")
            and not is_premium(uid)):
        vu = q1("SELECT verified_until FROM users WHERE id=?", (uid,))
        if not vu or vu["verified_until"] <= now():
            tok = rand_code(14)
            ex("INSERT INTO verify_tokens(token,user_id,code,created) VALUES(?,?,?,?)", (tok, uid, code, now()))
            short = await shorten(f"https://t.me/{ME.username}?start=v_{tok}")
            if short:
                return await bot.send_message(
                    chat_id, card("🔗 ছোট ভেরিফিকেশন", "লিংকটি সম্পূর্ণ করলে ফাইল চলে আসবে।",
                                  f"✅ এরপর <b>{Si('verify_hours')} ঘণ্টা</b> সরাসরি ফাইল পাবেন।"),
                    reply_markup=kb([[("🔗 ভেরিফাই করুন", short)]]))
    await deliver(uid, chat_id, code)


async def verify_token(m: Message, tok: str):
    uid = m.from_user.id
    r = q1("SELECT * FROM verify_tokens WHERE token=?", (tok,))
    if not r or r["user_id"] != uid or now() - r["created"] > 1800:
        return await m.answer("❌ লিংকটি অবৈধ বা মেয়াদোত্তীর্ণ। ফাইলের লিংকে আবার ক্লিক করুন।")
    ex("DELETE FROM verify_tokens WHERE token=?", (tok,))
    if now() - r["created"] < Si("verify_min_sec"):
        return await m.answer("🚫 বাইপাস শনাক্ত হয়েছে! ফাইলের লিংকে আবার ক্লিক করুন।")
    ex("UPDATE users SET verified_until=? WHERE id=?", (now() + Si("verify_hours") * 3600, uid))
    await m.answer("✅ ভেরিফাই সম্পন্ন!")
    await gate(uid, m.chat.id, r["code"], check_short=False)


async def send_cached(chat_id: int, it, cap: str, protect: bool):
    ft, fid = it["ftype"], it["file_id"]
    c = cap[:1024] if cap else None
    if ft == "link":
        body = card("🔗 আপনার লিংক", "নিচের বাটনে চাপুন 👇") + ("\n\n" + cap[:1000] if cap else "")
        return await bot.send_message(chat_id, body, reply_markup=kb([[("🚀 খুলুন", fid)]]), protect_content=protect)
    if ft in ("video_note", "sticker"):
        return await getattr(bot, "send_" + ft)(chat_id, fid, protect_content=protect)
    if ft not in ("document", "video", "audio", "photo", "animation", "voice"):
        ft = "document"
    return await getattr(bot, "send_" + ft)(chat_id, fid, caption=c, protect_content=protect)


async def deliver(uid, chat_id, code):
    items = qa("SELECT * FROM items WHERE code=? ORDER BY id", (code,))
    if not items:
        return await bot.send_message(chat_id, "❌ ফাইল পাওয়া যায়নি।")
    protect, footer = S("protect") == "1", S("footer")
    dsec = Si("delete_sec") if module_on("autodelete") else 0
    await play(chat_id, "📥 ফাইল আনা হচ্ছে")
    ids = []
    for it in items:
        cap = it["caption"] or ""
        if footer:
            cap = (cap + "\n\n" + esc(footer)).strip()
        msg = await retry(send_cached, chat_id, it, cap, protect)
        if msg:
            ids.append(msg.message_id)
        await asyncio.sleep(0.15)
    if not ids:
        return await bot.send_message(chat_id, "❌ ফাইল পাঠানো যায়নি। পরে চেষ্টা করুন।")
    ex("UPDATE files SET downloads=downloads+1 WHERE code=?", (code,))
    ex("INSERT INTO dl_log(day,n) VALUES(?,1) ON CONFLICT(day) DO UPDATE SET n=n+1",
       (local_now().strftime("%Y-%m-%d"),))
    if dsec > 0:
        for i in ids:
            ex("INSERT INTO deliveries(chat_id,msg_id,delete_at,kind,code) VALUES(?,?,?,?,?)",
               (chat_id, i, now() + dsec, "file", code))
        note = await retry(bot.send_message, chat_id,
                           card("⏳ অটো-ডিলিট", f"ফাইলগুলো <b>{dur_text(dsec)}</b> পর মুছে যাবে।",
                                "💾 এখনই ফরওয়ার্ড বা সেভ করে রাখুন।"))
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
                                text=card("⏰ মেয়াদ শেষ", "ফাইলগুলো ডিলিট হয়ে গেছে।"),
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
    for k in list(PENDING):
        if t - PENDING[k]["ts"] > 600:
            PENDING.pop(k, None)
    AI_HIST.clear()
    FLOOD.clear()


async def run_schedule(s):
    ch = q1("SELECT * FROM channels WHERE id=?", (s["ch_row"],))
    today = local_now().strftime("%Y-%m-%d")
    if not ch or not ch["is_active"] or not ch["is_post"]:
        ex("UPDATE schedules SET last_run=? WHERE id=?", (today, s["id"]))
        return
    markup = kb([[("📥 ফাইল নিন", flink(s["code"]))]]) if s["code"] else None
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
            if owner_id() and has_data() and hm >= "03:00" and S("last_backup") != today:
                setS("last_backup", today)
                await send_backup(owner_id())
        except Exception as e:
            log.warning("scheduler_loop: %s", e)
        await asyncio.sleep(20)


async def run_broadcast(actor, target, src=None, text=None):
    t = now()
    cond = {"all": "1=1", "premium": f"premium_until>{t}", "free": f"premium_until<={t}"}.get(target, "1=1")
    ids = [r["id"] for r in qa(f"SELECT id FROM users WHERE dead=0 AND banned_until=0 AND {cond}")]
    ok = fail = 0
    for uid in ids:
        for _ in range(2):
            try:
                if src:
                    await bot.copy_message(uid, src[0], src[1])
                else:
                    await bot.send_message(uid, esc(text))
                ok += 1
                break
            except TelegramRetryAfter as e:
                await asyncio.sleep(int(e.retry_after) + 1)
            except TelegramForbiddenError:
                ex("UPDATE users SET dead=1 WHERE id=?", (uid,))
                fail += 1
                break
            except Exception:
                fail += 1
                break
        await asyncio.sleep(0.05)
    await retry(bot.send_message, actor, card("📢 ব্রডকাস্ট শেষ", f"✅ সফল: <b>{ok}</b>",
                                              f"❌ ব্যর্থ: <b>{fail}</b>", f"👥 টার্গেট: <b>{len(ids)}</b>"))


# ───────────────────────── AI (Gemini) ─────────────────────────
def ai_allowed(uid):
    if is_premium(uid) or Si("ai_free_limit") <= 0:
        return True
    today = local_now().strftime("%Y-%m-%d")
    r = q1("SELECT ai_day, ai_count FROM users WHERE id=?", (uid,))
    if not r or r["ai_day"] != today:
        ex("UPDATE users SET ai_day=?, ai_count=0 WHERE id=?", (today, uid))
        return True
    return r["ai_count"] < Si("ai_free_limit")


def ai_used(uid):
    ex("UPDATE users SET ai_count=ai_count+1 WHERE id=?", (uid,))


def build_system(uid, admin):
    s = (f"You are the built-in AI assistant of a Telegram file-store bot (@{ME.username}).\n"
         "Reply in the language the user writes in; default to Bangla. Help with any general task: questions, "
         "writing, translation, coding, math, study. Be friendly and clear; short unless detail is needed. "
         "Use plain text; **bold** sparingly.\n"
         f"Files are delivered through links like https://t.me/{ME.username}?start=f_CODE and auto-delete after "
         f"{max(Si('delete_sec') // 60, 0)} minutes. The bot is used through bottom menu buttons.\n"
         "When someone asks for a file, use search_files and include the returned links. Never invent links.\n"
         "You cannot edit the bot's source code; you can change only what your tools allow, and say so honestly. "
         "Normal users can only chat and search files.\n")
    if admin:
        s += (f"\nYou are talking to {'the OWNER' if is_owner(uid) else 'an ADMIN'}. "
              "For any change call the matching propose_* tool; it only creates a Confirm button, nothing happens "
              "until they tap it. Never say an action is done before confirmation. Use list_buttons, list_chats "
              "or find_user to get ids.\n"
              f"Live stats: {json.dumps(stats_data())}\n")
    guides = qa("SELECT id,problem FROM guides ORDER BY id DESC LIMIT 60")
    if guides:
        s += ("\nSAVED GUIDES from the owner. If the message or screenshot matches one, call show_guide(id), "
              "then add one short line:\n" + "\n".join(f"#{g['id']}: {g['problem']}" for g in guides))
    if is_owner(uid) and admin:
        s += ("\nOWNER RULES: follow the owner's instruction exactly and do it now with tools. For 'make a button' "
              "use create_button. For 'when someone has this problem, tell them this' use save_guide (and also "
              "create_button if asked). Read the attached image carefully; set use_attachment when users should "
              "see it. If the instruction is unclear, ask one short question instead of guessing.")
    if S("ai_extra"):
        s += "\nExtra owner instructions: " + S("ai_extra")
    return s


ALLOWED_AI_SETTINGS = {"delete_sec", "warn_limit", "ban_minutes", "flood_msgs", "ai_free_limit", "ref_days",
                       "verify_hours", "footer", "welcome", "bad_words", "force_all", "protect", "ai_moderation",
                       "group_antilink", "ai_extra"} | {"mod_" + m for m in MODULES}


def build_tools(uid, proposals):
    def search_files(query: str) -> dict:
        """Search stored files by title/tags. Returns matching files with download links."""
        return {"results": [{"title": r["title"], "link": flink(r["code"]), "downloads": r["downloads"]}
                            for r in db_search(query)]}

    if not is_admin(uid):
        return [search_files]
    own = is_owner(uid)

    def _propose(perm, action, args, desc):
        if perm and not has_perm(uid, perm):
            return f"Not allowed: this admin lacks the '{perm}' permission."
        tok = rand_code(8)
        PENDING[tok] = {"uid": uid, "action": action, "args": args, "ts": now()}
        proposals.append((tok, desc))
        return "Confirmation button sent. Ask the person to press Confirm. Nothing has happened yet."

    def get_stats() -> dict:
        """Get live bot statistics."""
        return stats_data()

    def find_user(query: str) -> dict:
        """Find users by numeric id, username or name."""
        q = query.strip().lstrip("@")
        rows = (qa("SELECT * FROM users WHERE id=?", (int(q),)) if q.isdigit() else
                qa("SELECT * FROM users WHERE lower(name) LIKE ? OR lower(username) LIKE ? LIMIT 5",
                   (f"%{q.lower()}%", f"%{q.lower()}%")))
        return {"users": [{"id": str(r["id"]), "name": r["name"], "username": r["username"],
                           "premium": r["premium_until"] > now(), "banned": r["banned_until"] != 0} for r in rows]}

    def top_files(limit: int) -> dict:
        """Most downloaded files with their codes."""
        rows = qa("SELECT code,title,downloads FROM files ORDER BY downloads DESC LIMIT ?", (min(max(limit, 1), 30),))
        return {"files": [{"code": r["code"], "title": r["title"], "downloads": r["downloads"]} for r in rows]}

    def list_buttons() -> dict:
        """List custom menu buttons you may manage; owner also gets built-in menu button keys."""
        rows = qa("SELECT * FROM buttons") if own else qa("SELECT * FROM buttons WHERE owner_id=?", (uid,))
        res = {"custom": [dict(r) for r in rows]}
        if own:
            res["menu"] = {k: {"label": label_of(k), "hidden": hidden(k)} for k in BTN}
        return res

    def list_chats() -> dict:
        """Channels and groups (with chat_id) where you may ban members."""
        return {"chats": [{"chat_id": str(c), "title": t} for c, t in mod_chats(uid)]}

    def propose_delete_button(button_id: int) -> str:
        """Propose deleting a custom button."""
        return _propose(None, "btn_del", {"id": button_id}, f"বাটন #{button_id} মুছে যাবে।")

    def propose_create_link(title: str, url: str) -> str:
        """Propose creating a bot link that delivers the given URL."""
        return _propose("upload", "linkfile", {"title": title, "url": url}, f"লিংক তৈরি: {title}\n{url}")

    def propose_rename_file(code: str, title: str, tags: str) -> str:
        """Propose changing a stored file's title and search tags."""
        return _propose("upload", "rename", {"code": code, "title": title, "tags": tags}, f"{code} → {title}")

    def propose_delete_file(code: str) -> str:
        """Propose deleting a file link."""
        return _propose("upload", "delfile", {"code": code}, f"ফাইল লিংক {code} ডিলিট হবে।")

    def propose_ban_user(user_id: int, minutes: int, reason: str) -> str:
        """Propose banning a user from using the BOT. minutes 0 = permanent."""
        return _propose("ban", "ban", {"user_id": user_id, "minutes": minutes, "reason": reason},
                        f"বট থেকে {user_id} ব্যান: {fmt_dur(minutes)}। কারণ: {reason}")

    def propose_unban_user(user_id: int) -> str:
        """Propose unbanning a bot user."""
        return _propose("ban", "unban", {"user_id": user_id}, f"ইউজার {user_id} আনব্যান।")

    def propose_chat_mod(chat_id: str, user_id: int, action: str, minutes: int) -> str:
        """Propose ban, unban, mute, unmute or kick in a CHANNEL or GROUP. mute is group only. minutes 0 = permanent."""
        return _propose("ban", "chatmod", {"chat_id": chat_id, "target": user_id, "action": action, "minutes": minutes},
                        f"চ্যাট {chat_id}: {action} • ইউজার {user_id} • {fmt_dur(minutes)}")

    def propose_add_premium(user_id: int, days: int) -> str:
        """Propose giving premium days to a user."""
        return _propose("premium", "prem_add", {"user_id": user_id, "days": days}, f"{user_id}: {days} দিন প্রিমিয়াম।")

    def propose_remove_premium(user_id: int) -> str:
        """Propose removing premium."""
        return _propose("premium", "prem_rm", {"user_id": user_id}, f"{user_id}-এর প্রিমিয়াম বাতিল।")

    def propose_broadcast(text: str, target: str) -> str:
        """Propose a broadcast. target must be all, premium or free."""
        return _propose("broadcast", "broadcast", {"text": text, "target": target},
                        f"{target} ইউজারদের নোটিশ:\n{text[:300]}")

    tools = [search_files, get_stats, find_user, top_files, list_buttons, list_chats, propose_create_link, propose_rename_file,
             propose_delete_file, propose_ban_user, propose_unban_user, propose_chat_mod, propose_add_premium,
             propose_remove_premium, propose_broadcast]
    if own:
        def attached():
            x = LAST_MEDIA.get(uid)
            return media_info(x[0]) if x and time.time() - x[1] < 900 else None

        def create_button(label: str, content: str, use_attachment: bool) -> str:
            """Create a menu button now. content = text, URL or file code. use_attachment=true shows the
            owner's latest photo/video/file together with content."""
            media = attached() if use_attachment else None
            if use_attachment and not media:
                return "No attachment found. Ask the owner to send it again."
            res = button_create(uid, label, content, media)
            if res.startswith("✅"):
                proposals.append(("menu", ""))
            return res

        def edit_button(button_id: int, new_label: str, new_content: str) -> str:
            """Edit a custom button now. Empty string keeps a value."""
            res = button_edit(uid, button_id, new_label, new_content)
            proposals.append(("menu", ""))
            return res

        def save_guide(problem: str, answer: str, use_attachment: bool) -> str:
            """Save an instruction: when a user has this problem or asks this, the bot sends the answer.
            problem must describe it well, including exact error text seen in a screenshot."""
            media = attached() if use_attachment else None
            if use_attachment and not media:
                return "No attachment found. Ask the owner to send it again."
            ex("INSERT OR REPLACE INTO guides(problem,answer,ftype,file_id,created) VALUES(?,?,?,?,?)",
               (problem[:500], answer[:3500], media[0] if media else "", media[1] if media else "", now()))
            return "Saved."

        def delete_guide(guide_id: int) -> str:
            """Delete a saved guide."""
            ex("DELETE FROM guides WHERE id=?", (guide_id,))
            return "Deleted."

        tools += [create_button, edit_button, propose_delete_button, save_guide, delete_guide]

        def get_settings() -> dict:
            """Read the bot's settings."""
            return {k: ("***" if k == "shortener_key" else S(k)) for k in ALLOWED_AI_SETTINGS | set(SETTING_INFO)}

        def propose_setting(key: str, value: str) -> str:
            """Propose changing a setting. On/off settings and mod_* use 1 or 0."""
            if key not in ALLOWED_AI_SETTINGS:
                return "Not allowed. Allowed: " + ", ".join(sorted(ALLOWED_AI_SETTINGS))
            return _propose(None, "setting", {"key": key, "value": value}, f"সেটিং {key} = {value}")

        def propose_menu_button(key: str, new_label: str, hide: bool) -> str:
            """Rename or hide a built-in menu button (key from list_buttons). Empty new_label keeps the name,
            '-' restores the default. hide=false shows it."""
            return _propose(None, "menu", {"key": key, "label": new_label, "hide": hide},
                            f"মূল বাটন {key}: {new_label or 'নাম অপরিবর্তিত'}, {'লুকানো' if hide else 'দেখানো'}")

        tools += [get_settings, propose_setting, propose_menu_button]
    return tools


AI_FALLBACK = ["gemini-3.8-flash", "gemini-flash-latest", "gemini-3.5-flash-lite"]
AI_PINNED = [] if GEMINI_MODEL == "auto" else [GEMINI_MODEL]
AI_MODELS = list(dict.fromkeys(AI_PINNED + AI_FALLBACK))


def safe_err(e):
    return str(e).replace(GEMINI_API_KEY or "\0", "***")[:300]


async def refresh_models():
    try:
        names = [x.name.split("/")[-1] async for x in await gclient.aio.models.list()]
    except Exception as e:
        log.warning("model list error: %s", safe_err(e))
        return [], safe_err(e)

    def newest(suffix):
        found = [((int(v[1]), int(v[2] or 0)), n) for n in names
                 if (v := re.fullmatch(r"gemini-(\d+)(?:\.(\d+))?-" + suffix, n))]
        return [max(found)[1]] if found else []

    AI_MODELS[:] = list(dict.fromkeys(AI_PINNED + newest("flash") + AI_FALLBACK + newest("flash-lite")))
    log.info("AI model: %s", AI_MODELS[0])
    return names, None


async def model_loop():
    while gclient:
        await refresh_models()
        await asyncio.sleep(12 * 3600)


MODEL_DOWN = {}   # model -> কখন আবার চেষ্টা করবে


def pick_models(parts):
    """ছোট প্রশ্নে দ্রুত (lite) মডেল, বড়/ফাইলে ভালো মডেল আগে"""
    short = len(parts) == 1 and len(parts[0].text or "") < 120
    live = [m for m in AI_MODELS if MODEL_DOWN.get(m, 0) < time.time()] or AI_MODELS
    return sorted(live, key=lambda m: ("lite" in m) != short)


async def stream_text(model, contents, cfg, on_text):
    text = ""
    stream = await asyncio.wait_for(
        gclient.aio.models.generate_content_stream(model=model, contents=contents, config=cfg), 20)
    it = stream.__aiter__()
    while True:
        try:
            chunk = await asyncio.wait_for(it.__anext__(), 25)
        except StopAsyncIteration:
            return text.strip()
        if chunk.text:
            text += chunk.text
            if on_text:
                await on_text(text.replace("**", ""))


async def ai_answer(uid, parts, proposals, tools=None, key=None, group=False, on_text=None):
    if not gclient:
        return "⚠️ AI চালু নেই।"
    key = key or uid
    system = build_system(uid, is_admin(uid) and not group)
    if group:
        system += "\nYou are replying in a public group. Never reveal private bot data."
    contents = AI_HIST[key][-12:] + [types.Content(role="user", parts=parts)]
    text, err = None, None
    for model in pick_models(parts)[:3]:
        try:
            cfg = types.GenerateContentConfig(system_instruction=system,
                                              tools=tools or build_tools(uid, proposals))
            text = (await stream_text(model, contents, cfg, on_text)
                    or "দুঃখিত, উত্তর তৈরি করতে পারিনি। আবার চেষ্টা করুন।")
            break
        except Exception as e:
            err = e
            MODEL_DOWN[model] = time.time() + 600
            log.warning("AI error (%s): %s", model, safe_err(e))
            if proposals:
                text = "নিচের বাটনে অনুমোদন দিন।"
                break
    if text is None:
        msg = "⚠️ AI এখন ব্যস্ত, একটু পরে আবার চেষ্টা করুন।"
        if is_owner(uid) and not group:
            msg += "\n\nকারণ: " + safe_err(err)
        return msg
    note = "".join(getattr(p, "text", "") or "" for p in parts) or "[media]"
    AI_HIST[key] += [types.Content(role="user", parts=[types.Part(text=note)]),
                     types.Content(role="model", parts=[types.Part(text=text)])]
    AI_HIST[key] = AI_HIST[key][-12:]
    return text


async def ai_title(base, caption):
    plain = re.sub(r"<[^>]+>", "", caption or "")
    fallback = ((base or plain or "File")[:60], "")
    if not gclient or not module_on("ai"):
        return fallback
    try:
        prompt = ('Given a file name and caption, return JSON {"title": short clean title (max 60 chars), '
                  '"tags": comma separated lowercase keywords in English and Bangla}.\n'
                  f"File name: {base}\nCaption: {plain[:300]}")
        r = await asyncio.wait_for(gclient.aio.models.generate_content(
            model=AI_MODELS[0], contents=prompt,
            config=types.GenerateContentConfig(response_mime_type="application/json")), 6)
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
        return await m.answer("🤖 AI এখন বন্ধ আছে।")
    if not ai_allowed(uid):
        return await m.answer(card("⏳ আজকের AI লিমিট শেষ", "রেফার/কুপন দিয়ে 💎 প্রিমিয়াম নিন বা কাল আসুন।"))
    text = m.text or m.caption or ""
    parts = []
    try:
        media = m.voice or m.audio or (m.photo[-1] if m.photo else None) or m.document
        if not media and is_owner(uid) and uid in LAST_MEDIA and time.time() - LAST_MEDIA[uid][1] < 900:
            old = LAST_MEDIA[uid][0]
            if old.photo:
                parts.append(types.Part.from_bytes(data=(await bot.download(old.photo[-1])).getvalue(),
                                                   mime_type="image/jpeg"))
            text = f"[Owner attached earlier: {media_info(old)[0]}]\n{text}"
        if is_owner(uid) and (media or media_info(m)):
            LAST_MEDIA[uid] = (m, time.time())
        if not media and media_info(m) and is_owner(uid):
            text = f"[Owner attached: {media_info(m)[0]}]\n{text}"
        if media:
            mime = "image/jpeg" if m.photo else (getattr(media, "mime_type", None) or "audio/ogg")
            if m.document and not (mime.startswith(("image/", "text/")) or mime == "application/pdf"):
                return await m.answer("⚠️ AI শুধু ছবি, PDF, টেক্সট ও ভয়েস পড়তে পারে।")
            if (media.file_size or 0) > 15 * 1024 * 1024:
                return await m.answer("⚠️ ১৫MB-এর বেশি ফাইল AI পড়তে পারে না।")
            bio = await bot.download(media)
            parts.append(types.Part.from_bytes(data=bio.getvalue(), mime_type=mime))
            text = text or ("এই ভয়েস বুঝে উত্তর দাও বা কাজটি করো।" if m.voice or m.audio
                            else "এটা বিশ্লেষণ করে বলো।")
        elif not text:
            return await m.answer("📝 টেক্সট, ভয়েস, ছবি বা PDF পাঠান।")
    except Exception as e:
        log.warning("media download: %s", e)
        return await m.answer("⚠️ ফাইলটি পড়া যায়নি।")
    if S("ai_moderation") == "1" and not is_admin(uid) and m.text and await ai_unsafe(m.text):
        return await punish(m, "আপত্তিকর/স্প্যাম কনটেন্ট")
    parts.append(types.Part(text=text))
    proposals, shows = [], []

    def show_guide(guide_id: int) -> str:
        """Send a saved guide (with its picture) to this person."""
        shows.append(guide_id)
        return "It will be sent."

    async with Thinking(m.chat.id) as th:
        ans = await ai_answer(uid, parts, proposals, tools=build_tools(uid, proposals) + [show_guide],
                              on_text=th.update)
    ai_used(uid)
    await reveal(m, th.msg, md2html(ans))
    for gid in dict.fromkeys(shows):
        g = q1("SELECT * FROM guides WHERE id=?", (gid,))
        if g:
            await retry(send_guide, m.chat.id, g["ftype"], g["file_id"], g["answer"])
    if any(t == "menu" for t, _ in proposals):
        await m.answer("🔄 মেনু আপডেট হয়েছে।", reply_markup=main_kb(uid))
    for tok, desc in [p for p in proposals if p[0] != "menu"]:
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
            return f"✅ {t}-কে {int(a['days'])} দিনের প্রিমিয়াম দেওয়া হয়েছে।"
        rm_premium(t)
        return f"✅ {t}-এর প্রিমিয়াম বাতিল।"
    if action == "broadcast":
        if not has_perm(uid, "broadcast"):
            return "❌ অনুমতি নেই।"
        asyncio.create_task(run_broadcast(uid, a.get("target", "all"), text=a["text"]))
        return "📢 ব্রডকাস্ট শুরু হয়েছে।"
    if action == "delfile":
        f = q1("SELECT * FROM files WHERE code=?", (a["code"],))
        if not f:
            return "❌ ফাইল পাওয়া যায়নি।"
        if not (is_owner(uid) or (has_perm(uid, "upload") and f["added_by"] == uid)):
            return "❌ অনুমতি নেই।"
        ex("DELETE FROM files WHERE code=?", (a["code"],))
        ex("DELETE FROM items WHERE code=?", (a["code"],))
        return "🗑 ফাইল ডিলিট হয়েছে।"
    if action == "btn_add":
        return button_create(uid, a["label"], a["content"])
    if action == "btn_edit":
        return button_edit(uid, a["id"], a["label"], a["content"])
    if action == "btn_del":
        return button_delete(uid, a["id"])
    if action == "menu":
        return menu_change(uid, a["key"], a["label"], a["hide"])
    if action == "linkfile":
        links = extract_links(a["url"])
        if not has_perm(uid, "upload") or not links:
            return "❌ অনুমতি নেই বা লিংক ঠিক নয়।"
        code = rand_code()
        ex("INSERT INTO files(code,title,tags,added_by,created) VALUES(?,?,?,?,?)",
           (code, a["title"][:60], "", uid, now()))
        ex("INSERT INTO items(code,file_id,ftype,fname,size,caption) VALUES(?,?,?,?,?,?)",
           (code, links[0], "link", "", 0, ""))
        return f"✅ লিংক তৈরি:\n<code>{flink(code)}</code>"
    if action == "rename":
        f = q1("SELECT * FROM files WHERE code=?", (a["code"],))
        if not f or not (is_owner(uid) or (has_perm(uid, "upload") and f["added_by"] == uid)):
            return "❌ ফাইল নেই বা অনুমতি নেই।"
        ex("UPDATE files SET title=?, tags=? WHERE code=?", (a["title"][:60], a["tags"][:200], a["code"]))
        return "✅ ফাইলের নাম বদলানো হয়েছে।"
    if action in ("chatmod", "groupmod"):
        try:
            cid, target = int(a["chat_id"]), int(a["target"])
        except ValueError:
            return "❌ ভুল আইডি।"
        allowed = await is_group_mod(cid, uid) if action == "groupmod" else can_mod_chat(uid, cid)
        if not allowed:
            return "❌ অনুমতি নেই।"
        return await mod_action(cid, a["action"], target, max(int(a["minutes"]), 0) * 60)
    if action == "setting":
        k, v = a["key"], str(a["value"])
        if not is_owner(uid) or k not in ALLOWED_AI_SETTINGS:
            return "❌ অনুমতি নেই।"
        onoff = k in TOGGLES or k.startswith("mod_")
        if (onoff and v not in ("0", "1")) or (SETTING_INFO.get(k, ("", ""))[1] == "num" and not v.isdigit()):
            return "❌ মান ঠিক নয়।"
        setS(k, v)
        return f"✅ {k} আপডেট হয়েছে।"
    return "❌ অজানা কাজ।"


@dp.callback_query(F.data.startswith("ai:"))
async def ai_confirm_cb(cb: CallbackQuery):
    _, ans, tok = cb.data.split(":")
    p = PENDING.get(tok)
    if not p or p["uid"] != cb.from_user.id or now() - p["ts"] > 600:
        return await cb.answer("⌛ মেয়াদ শেষ বা অনুমতি নেই।", show_alert=True)
    PENDING.pop(tok, None)
    await cb.answer()
    if ans == "no":
        return await edit(cb, "❌ বাতিল করা হয়েছে।")
    res = await execute_action(cb.from_user.id, p["action"], p["args"])
    await edit(cb, res)
    if p["action"] in ("btn_add", "btn_edit", "btn_del", "menu", "setting") and cb.message.chat.type == "private":
        await bot.send_message(cb.message.chat.id, "🔄 মেনু রিফ্রেশ হয়েছে।", reply_markup=main_kb(cb.from_user.id))


# ───────────────────────── ANIMATION ─────────────────────────
BG = set()


def bg(coro):
    """উত্তর আটকে না রেখে পেছনে চালায়"""
    async def run():
        try:
            await coro
        except Exception as e:
            log.debug("bg: %s", e)
    t = asyncio.create_task(run())
    BG.add(t)
    t.add_done_callback(BG.discard)


def react(m: Message, emoji):
    bg(bot.set_message_reaction(m.chat.id, m.message_id, reaction=[ReactionTypeEmoji(emoji=emoji)]))


class Thinking:
    """নড়াচড়া করা "টাইপ করছে" লেখা, তারপর উত্তর টাইপ হতে থাকে"""
    FRAMES = ("●○○", "○●○", "○○●", "○●○")

    def __init__(self, chat_id, gap=1.0):
        self.chat_id, self.gap = chat_id, max(gap, 1.0)
        self.msg = self.task = None
        self.last = 0

    async def _animate(self):
        i = 0
        while True:
            await asyncio.sleep(self.gap)
            i += 1
            try:
                if i % 4 == 0:
                    await bot.send_chat_action(self.chat_id, ChatAction.TYPING)
                await self.msg.edit_text(f"টাইপ করছে {self.FRAMES[i % 4]}")
            except Exception:
                pass

    async def __aenter__(self):
        self.msg = await retry(bot.send_message, self.chat_id, "টাইপ করছে ●○○")
        if self.msg:
            self.task = asyncio.create_task(self._animate())
        return self

    def _stop(self):
        if self.task:
            self.task.cancel()
            self.task = None

    async def update(self, text):
        if time.time() - self.last < self.gap:
            return
        self.last = time.time()
        self._stop()
        shown = text[:3800] + " ▌"
        try:
            if self.msg:
                await self.msg.edit_text(shown, parse_mode=None)
            else:
                self.msg = await bot.send_message(self.chat_id, shown, parse_mode=None)
        except Exception as e:
            log.debug("stream edit: %s", e)

    async def __aexit__(self, *exc):
        self._stop()


async def play(chat_id, label="", frames=0):
    """শুধু typing… দেখায়, কোনো দেরি করে না"""
    bg(bot.send_chat_action(chat_id, ChatAction.TYPING))


async def reveal(m: Message, msg, text: str):
    if msg and len(text) <= 3900:
        try:
            await msg.edit_text(text)
            return
        except Exception:
            pass
    if msg:
        await retry(msg.delete)
    await send_long(m, text)


# ───────────────────────── INSTANT REPLY ─────────────────────────
QUICK = [
    (r"(hi+|hello+|hey+|হাই+|হ্যালো|হেলো|hy)", "👋 হাই {n}! কী করতে পারি আপনার জন্য?"),
    (r"(assalamu ?alaikum|salam|সালাম|আসসালামু ?আলাইকুম)", "🌙 ওয়ালাইকুম আসসালাম {n}! বলুন, কীভাবে সাহায্য করব?"),
    (r"(kemon aso|kemon acho|kemon achen|কেমন আছো|কেমন আছেন|কেমন আছ)", "😊 ভালো আছি {n}! আপনি কেমন আছেন?"),
    (r"(thanks|thank you|tnx|ধন্যবাদ)", "🤗 আপনাকেও ধন্যবাদ {n}!"),
]


async def quick_reply(m: Message):
    """সাধারণ সম্ভাষণে AI ছাড়াই সাথে সাথে উত্তর"""
    t = (m.text or "").strip().lower().strip("!.?। ")
    for pattern, answer in QUICK:
        if re.fullmatch(pattern, t):
            await m.answer(answer.format(n=esc(m.from_user.first_name)))
            return True
    return False


# ───────────────────────── FORCE SUB SCREEN ─────────────────────────
def fsub_screen(uid):
    rows = qa("SELECT * FROM channels") if is_owner(uid) else qa("SELECT * FROM channels WHERE admin_id=?", (uid,))
    on = S("force_all") == "1"
    text = card("📢 ফোর্স সাবস্ক্রাইব", f"অবস্থা: {'🟢 চালু' if on else '🔴 বন্ধ'}", f"চ্যানেল: <b>{len(rows)}</b>টি",
                "", "ℹ️ ওনার ও অ্যাডমিনদের জয়েন করতে হয় না।", "অন্য অ্যাকাউন্ট দিয়ে বা 👁 প্রিভিউ চেপে দেখুন।")
    btn = [[(("🟢 " if r["is_active"] and r["is_force"] else "🔴 ") + r["title"][:34], f"p:cd:{r['id']}")]
           for r in rows]
    btn.append([("➕ চ্যানেল/গ্রুপ যোগ করুন", "p:cadd")])
    if is_owner(uid):
        btn.append([("🔴 বন্ধ করুন" if on else "🟢 চালু করুন", "p:fsw"), ("👁 প্রিভিউ", "p:fsp")])
    btn.append([("⬅️ ফিরুন", "p:home")])
    return text, btn


async def seed_channels():
    """FORCE_CHANNELS=@a,@b,-100123 — ডাটাবেস মুছে গেলেও চ্যানেল থাকে"""
    for ref in filter(None, (x.strip() for x in os.getenv("FORCE_CHANNELS", "").split(","))):
        try:
            chat = await bot.get_chat(int(ref) if ref.lstrip("-").isdigit() else ref)
            if not q1("SELECT 1 FROM channels WHERE chat_id=? AND admin_id=?", (chat.id, owner_id())):
                await add_channel(owner_id(), chat.id)
        except Exception as e:
            log.warning("FORCE_CHANNELS %s: %s", ref, e)


# ───────────────────────── CUSTOM BUTTONS ─────────────────────────
ADMIN_BTN_LIMIT = 3
FIXED_KEYS = ("panel", "done", "cancel")   # এগুলো লুকানো যাবে না


def label_of(key):
    return S("btn_" + key) or BTN[key]


def hidden(key):
    return key not in FIXED_KEYS and S("hide_" + key) == "1"


def nav_key(text):
    for k in BTN:
        if text == label_of(k) and not hidden(k):
            return k
    return None


def custom_by_label(text):
    return q1("SELECT * FROM buttons WHERE label=? AND enabled=1", (text,))


def is_menu_text(text):
    return bool(text) and (nav_key(text) is not None or custom_by_label(text) is not None)


def label_error(label, skip_id=0, skip_key=""):
    if not label or len(label) > 30 or label.startswith("/") or "\n" in label:
        return "❌ বাটনের নাম ১–৩০ অক্ষরের হতে হবে।"
    low = label.lower()
    used = [v.lower() for k in BTN if k != skip_key for v in (BTN[k], label_of(k))]
    if low in used or any(r["label"].lower() == low for r in qa("SELECT id,label FROM buttons") if r["id"] != skip_id):
        return "❌ এই নামের বাটন আগেই আছে।"
    return None


def parse_content(content):
    content = (content or "").strip()
    m = re.search(r"start=f_(\w+)", content)
    code = m.group(1) if m and ME and ME.username.lower() in content.lower() else content.removeprefix("f_")
    if code and q1("SELECT 1 FROM files WHERE code=?", (code,)):
        return "file", code
    if re.fullmatch(r"(https?|tg)://\S+", content):
        return "url", content
    return "text", content[:3000]


def can_manage_btn(uid, b):
    return bool(b) and is_owner(uid)


def button_create(uid, label, content, media=None):
    if not is_owner(uid):
        return "❌ শুধু ওনার বাটন তৈরি করতে পারে।"
    label = (label or "").strip()
    err = label_error(label)
    if err:
        return err
    if media:
        kind, value = "media", json.dumps({"t": media[0], "f": media[1], "x": (content or "").strip()})
    elif (content or "").strip():
        kind, value = parse_content(content)
    else:
        return "❌ বাটনে কী থাকবে সেটা দিন।"
    ex("INSERT INTO buttons(label,kind,content,owner_id,created) VALUES(?,?,?,?,?)", (label, kind, value, uid, now()))
    return f"✅ বাটন “{esc(label)}” তৈরি হয়েছে।"


def button_edit(uid, bid, label="", content="", toggle=False):
    b = q1("SELECT * FROM buttons WHERE id=?", (int(bid),))
    if not can_manage_btn(uid, b):
        return "❌ বাটন নেই বা অনুমতি নেই।"
    label = (label or "").strip()
    if label:
        err = label_error(label, skip_id=b["id"])
        if err:
            return err
        ex("UPDATE buttons SET label=? WHERE id=?", (label, b["id"]))
    if (content or "").strip():
        if b["kind"] == "media":
            kind, value = "media", json.dumps({**json.loads(b["content"]), "x": content.strip()})
        else:
            kind, value = parse_content(content)
        ex("UPDATE buttons SET kind=?, content=? WHERE id=?", (kind, value, b["id"]))
    if toggle:
        ex("UPDATE buttons SET enabled=1-enabled WHERE id=?", (b["id"],))
    return "✅ বাটন আপডেট হয়েছে।"


def button_delete(uid, bid):
    b = q1("SELECT * FROM buttons WHERE id=?", (int(bid),))
    if not can_manage_btn(uid, b):
        return "❌ বাটন নেই বা অনুমতি নেই।"
    ex("DELETE FROM buttons WHERE id=?", (b["id"],))
    return "🗑 বাটন মুছে ফেলা হয়েছে।"


def menu_change(uid, key, label="", hide=None):
    if not is_owner(uid) or key not in BTN:
        return "❌ শুধু ওনার মূল মেনু বদলাতে পারে।"
    label = (label or "").strip()
    if label == "-":
        setS("btn_" + key, "")
    elif label:
        err = label_error(label, skip_key=key)
        if err:
            return err
        setS("btn_" + key, label)
    if hide is not None:
        if hide and key in FIXED_KEYS:
            return "❌ এই বাটন লুকানো যাবে না।"
        setS("hide_" + key, "1" if hide else "0")
    return "✅ মেনু আপডেট হয়েছে।"


async def send_guide(chat_id, ftype, file_id, text):
    """ওনারের দেওয়া ছবি/ভিডিও/ফাইল + লেখা ইউজারকে পাঠায়"""
    text = text or ""
    if file_id and ftype in ("photo", "video", "document", "animation", "audio", "voice"):
        await getattr(bot, "send_" + ftype)(chat_id, file_id, caption=esc(text) if len(text) <= 900 else None)
        if len(text) <= 900:
            return
    elif file_id:
        await getattr(bot, "send_" + ftype)(chat_id, file_id)
    if text:
        await bot.send_message(chat_id, esc(text[:3500]))


async def press_custom(m: Message, b):
    if b["kind"] == "media":
        d = json.loads(b["content"])
        return await send_guide(m.chat.id, d["t"], d["f"], d["x"])
    if b["kind"] == "file":
        return await gate(m.from_user.id, m.chat.id, b["content"])
    if b["kind"] == "url":
        return await m.answer(card("🔗 " + esc(b["label"]), "নিচের বাটনে চাপুন 👇"),
                              reply_markup=kb([[("🚀 খুলুন", b["content"])]]))
    await m.answer(card("📌 " + esc(b["label"]), esc(b["content"])))


# ───────────────────────── LINK → LINK ─────────────────────────
def extract_links(text):
    """পুরো মেসেজ শুধু লিংক হলে লিংকগুলো দেয়"""
    out = []
    for p in (text or "").split():
        if re.match(r"(?i)(t\.me|telegram\.me)/", p):
            p = "https://" + p
        if not re.fullmatch(r"(?i)(https?://[^\s/]+\.[^\s]+|tg://\S+)", p):
            return []
        out.append(p)
    return out[:50]


async def link_item(uid, url):
    """টেলিগ্রাম পোস্ট লিংক হলে আসল ফাইল তুলে আনে, নাহলে লিংক হিসেবেই রাখে"""
    mt = re.fullmatch(r"https?://(?:t|telegram)\.me/(?:c/(\d+)|([A-Za-z]\w{3,}))/(?:\d+/)?(\d+)(?:\?\S*)?", url)
    if mt:
        chat = int("-100" + mt[1]) if mt[1] else "@" + mt[2]
        try:
            info_chat = await bot.get_chat(chat)
            row = q1("SELECT * FROM channels WHERE chat_id=? AND admin_id=?", (info_chat.id, uid))
            if is_owner(uid) or row or (info_chat.username and not mt[1]):
                fwd = await bot.forward_message(uid, info_chat.id, int(mt[3]), disable_notification=True)
                info = media_info(fwd)
                cap = fwd.html_text if fwd.caption else ""
                await retry(fwd.delete)
                if info:
                    return dict(ftype=info[0], file_id=info[1], fname=info[2], size=info[3], caption=cap)
        except Exception as e:
            log.info("post link fallback: %s", e)
    return dict(ftype="link", file_id=url, fname=re.sub(r"^\w+://", "", url)[:60], size=0, caption="")


async def handle_links(m: Message, links):
    uid = m.from_user.id
    await play(m.chat.id, "🔗 লিংক তৈরি হচ্ছে")
    items = [await link_item(uid, u) for u in links]
    if uid in BATCH:
        BATCH[uid] += items
        return await m.answer(f"➕ <b>{len(BATCH[uid])}</b>টি যোগ হয়েছে।")
    await finalize_upload(m, uid, items)


# ───────────────────────── CHANNEL / GROUP MODERATION ─────────────────────────
BN_DIGITS = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")
UNITS = {"s": 1, "sec": 1, "সেকেন্ড": 1, "m": 60, "min": 60, "মিনিট": 60, "h": 3600, "hour": 3600,
         "ঘণ্টা": 3600, "ঘন্টা": 3600, "d": 86400, "day": 86400, "দিন": 86400, "w": 604800,
         "সপ্তাহ": 604800, "mo": 2592000, "মাস": 2592000, "y": 31536000, "বছর": 31536000}
DEFAULT_BAD = {"fuck", "fucking", "bitch", "motherfucker", "madarchod", "bhenchod", "chutiya",
               "মাদারচোদ", "বোকাচোদা", "খানকি", "চুদি", "শুয়োরের"}
GROUP_WORDS = {"ban": "ban", "ব্যান": "ban", "mute": "mute", "মিউট": "mute", "unban": "unban",
               "আনব্যান": "unban", "unmute": "unmute", "আনমিউট": "unmute", "kick": "kick", "কিক": "kick"}


def parse_duration(text):
    """'2h কারণ' → (7200, 'কারণ')"""
    t = (text or "").strip().translate(BN_DIGITS)
    mt = re.match(r"(স্থায়ী|permanent|forever|0(?!\d))\s*(.*)", t, re.S)
    if mt:
        return 0, mt[2]
    units = "|".join(sorted(UNITS, key=len, reverse=True))
    mt = re.match(rf"(\d+)\s*({units})?(?=\s|$)\s*(.*)", t, re.S | re.I)
    if mt:
        return int(mt[1]) * UNITS.get((mt[2] or "m").lower(), 60), mt[3]
    return max(Si("ban_minutes"), 0) * 60, t


async def is_group_mod(chat_id, uid):
    if is_owner(uid):
        return True
    try:
        mem = await bot.get_chat_member(chat_id, uid)
    except Exception:
        return False
    return mem.status == ChatMemberStatus.CREATOR or (
        mem.status == ChatMemberStatus.ADMINISTRATOR and bool(getattr(mem, "can_restrict_members", False)))


async def mod_action(chat_id, action, target, secs=0):
    if action in ("ban", "mute", "kick") and (is_owner(target) or target == bot.id):
        return "❌ এই ইউজারের ওপর এটা করা যাবে না।"
    if secs:
        secs = max(secs, 60)
        if secs > 366 * 86400:
            secs = 0
    until = now() + secs if secs else None
    how = fmt_dur(secs // 60) if secs else "স্থায়ীভাবে"
    try:
        if action == "ban":
            await bot.ban_chat_member(chat_id, target, until_date=until)
            return f"🚫 <code>{target}</code> ব্যান হয়েছে ({how})।"
        if action == "unban":
            await bot.unban_chat_member(chat_id, target, only_if_banned=True)
            return f"✅ <code>{target}</code> আনব্যান হয়েছে।"
        if action == "kick":
            await bot.ban_chat_member(chat_id, target)
            await bot.unban_chat_member(chat_id, target, only_if_banned=True)
            return f"👢 <code>{target}</code> বের করে দেওয়া হয়েছে।"
        if action == "mute":
            await bot.restrict_chat_member(chat_id, target, ChatPermissions(can_send_messages=False), until_date=until)
            return f"🔇 <code>{target}</code> মিউট হয়েছে ({how})।"
        if action == "unmute":
            perms = (await bot.get_chat(chat_id)).permissions or ChatPermissions(can_send_messages=True)
            await bot.restrict_chat_member(chat_id, target, perms)
            return f"🔊 <code>{target}</code> আনমিউট হয়েছে।"
    except Exception as e:
        return "❌ করা যায়নি: " + esc(str(e)[:150])
    return "❌ অজানা কাজ।"


def can_mod_chat(uid, chat_id):
    """প্রাইভেট চ্যাট থেকে কোন চ্যানেল/গ্রুপে ব্যান করতে পারবে"""
    if is_owner(uid):
        return True
    return has_perm(uid, "ban") and bool(q1("SELECT 1 FROM channels WHERE chat_id=? AND admin_id=?", (chat_id, uid)))


def mod_chats(uid):
    rows = qa("SELECT chat_id,title FROM channels UNION SELECT chat_id,title FROM chats")
    return list({r["chat_id"]: r["title"] for r in rows if can_mod_chat(uid, r["chat_id"])}.items())


def bad_text(text):
    low = (text or "").lower()
    custom = [w.strip().lower() for w in S("bad_words").split(",") if w.strip()]
    tokens = set(re.split(r"[\s.,!?;:।\"'()\[\]{}<>\-_*~|/\\]+", low))
    return bool(tokens & DEFAULT_BAD) or any(w in low for w in custom)


async def group_violation(m: Message):
    if not module_on("antispam"):
        return None
    text = m.text or m.caption or ""
    ents = list(m.entities or []) + list(m.caption_entities or [])
    if bad_text(text):
        return "গালাগালি/নিষিদ্ধ শব্দ"
    if S("group_antilink") == "1" and (any(e.type in ("url", "text_link") for e in ents)
                                       or re.search(r"(?i)(https?://|t\.me/)", text)):
        return "লিংক শেয়ার"
    lim = Si("flood_msgs")
    if lim > 0 and not m.edit_date:
        q = FLOOD[(m.chat.id, m.from_user.id)]
        t = time.time()
        q.append(t)
        if len([x for x in q if t - x < 5]) > lim:
            q.clear()
            return "ফ্লাড/স্প্যাম"
    return None


async def group_guard(m: Message, mod: bool):
    """নিয়ম ভাঙলে মেসেজ মুছে সতর্ক/মিউট করে। True = আটকানো হয়েছে"""
    if mod or m.is_automatic_forward:
        return False
    reason = await group_violation(m)
    if not reason:
        return False
    await retry(m.delete)
    if m.sender_chat:
        return True
    cid, uid = m.chat.id, m.from_user.id
    ex("INSERT INTO group_warns(chat_id,user_id,warns) VALUES(?,?,1) "
       "ON CONFLICT(chat_id,user_id) DO UPDATE SET warns=warns+1", (cid, uid))
    w = q1("SELECT warns FROM group_warns WHERE chat_id=? AND user_id=?", (cid, uid))["warns"]
    limit = max(Si("warn_limit"), 1)
    name = esc(m.from_user.full_name)
    if w >= limit:
        ex("DELETE FROM group_warns WHERE chat_id=? AND user_id=?", (cid, uid))
        res = await mod_action(cid, "mute", uid, Si("ban_minutes") * 60)
        await retry(bot.send_message, cid, f"{name}: {res}\nকারণ: {reason}")
    else:
        await retry(bot.send_message, cid, f"⚠️ {name}, {reason} নিষেধ। সতর্কতা {w}/{limit}")
    return True


@dp.edited_message(F.chat.type.in_({ChatType.GROUP, ChatType.SUPERGROUP}))
async def group_edited(m: Message):
    if m.from_user and not m.sender_chat:
        mod = is_admin(m.from_user.id) or await is_group_mod(m.chat.id, m.from_user.id)
        await group_guard(m, mod)


@dp.message(F.chat.type.in_({ChatType.GROUP, ChatType.SUPERGROUP}))
async def group_msg(m: Message):
    if not m.from_user:
        return
    cid, uid = m.chat.id, m.from_user.id
    ex("INSERT OR REPLACE INTO chats(chat_id,title) VALUES(?,?)", (cid, m.chat.title or str(cid)))
    anon = bool(m.sender_chat and m.sender_chat.id == cid)
    mod = anon or (not m.sender_chat and await is_group_mod(cid, uid))
    text = (m.text or "").strip()
    reply = m.reply_to_message
    words = text.split(maxsplit=1)
    head = words[0].lower() if words else ""
    action = GROUP_WORDS.get(head.lstrip("/").split("@")[0])
    if action:
        rest = words[1] if len(words) > 1 else ""
        target = None
        if reply and reply.from_user and not reply.sender_chat:
            target = reply.from_user.id
        else:
            mt = re.match(r"(\d{5,})\s*(.*)", rest.translate(BN_DIGITS), re.S)
            if mt:
                target, rest = int(mt[1]), mt[2]
        if target or head.startswith("/"):
            if not mod:
                return await m.reply("❌ শুধু গ্রুপ অ্যাডমিন পারবে।")
            if not target:
                return await m.reply("যার ওপর করবেন তার মেসেজে রিপ্লাই দিন।\nযেমন: <code>ব্যান ২ ঘণ্টা</code>")
            if action in ("ban", "mute", "kick") and await is_group_mod(cid, target):
                return await m.reply("❌ অ্যাডমিনের ওপর এটা করা যাবে না।")
            secs, _ = parse_duration(rest)
            return await m.reply(await mod_action(cid, action, target, secs))
    if await group_guard(m, mod or is_admin(uid)):
        return
    # AI: /ai, মেনশন, বটকে রিপ্লাই, বা "বট ..." লিখলে
    content = text or m.caption or ""
    mention = "@" + ME.username.lower()
    called = (head.split("@")[0] in ("/ai", "/ask") or mention in content.lower()
              or head.rstrip(",") in ("বট", "bot")
              or bool(reply and reply.from_user and reply.from_user.id == bot.id))
    if not called or m.sender_chat and not anon:
        return
    query = re.sub(rf"(?i)^(/ai|/ask|বট|bot)(@\w+)?[,\s]*|{re.escape(mention)}", "", content).strip()
    if reply and (reply.text or reply.caption):
        query = f"[যে মেসেজে রিপ্লাই দেওয়া হয়েছে: {(reply.text or reply.caption)[:1500]}]\n{query}"
    target = reply.from_user.id if reply and reply.from_user and not reply.sender_chat else 0
    await ai_group(m, query or "হ্যালো", mod and not anon, target)


async def ai_group(m: Message, query, mod, target):
    uid, cid = m.from_user.id, m.chat.id
    if not module_on("ai") or not gclient or ban_left(uid) is not None:
        return
    ensure_user(uid, m.from_user.full_name)
    if not ai_allowed(uid):
        return await m.reply("⏳ আজকের AI লিমিট শেষ।")
    proposals = []
    tools = [build_tools(0, proposals)[0]]   # শুধু ফাইল সার্চ

    if mod and target and target != bot.id:
        def propose_group_mod(action: str, minutes: int) -> str:
            """Moderate the replied-to member. action: ban, unban, mute, unmute or kick. minutes 0 = permanent."""
            tok = rand_code(8)
            PENDING[tok] = {"uid": uid, "action": "groupmod", "ts": now(),
                            "args": {"chat_id": cid, "action": action, "target": target, "minutes": minutes}}
            proposals.append((tok, f"{action} • ইউজার {target} • {fmt_dur(minutes)}"))
            return "Confirm button sent. Nothing has happened yet."
        tools.append(propose_group_mod)

    async with Thinking(cid, gap=3.0) as th:
        ans = await ai_answer(uid, [types.Part(text=query)], proposals, tools=tools,
                              key=(cid, uid), group=True, on_text=th.update)
    ai_used(uid)
    await reveal(m, th.msg, md2html(ans))
    for tok, desc in proposals:
        await m.reply(card("🧾 অনুমোদন দরকার", esc(desc)),
                      reply_markup=kb([[("✅ কনফার্ম", f"ai:ok:{tok}"), ("❌ বাতিল", f"ai:no:{tok}")]]))


# ───────────────────────── BACKUP / WEB (Render) ─────────────────────────
async def send_backup(chat_id):
    path = DB_PATH + ".backup.db"
    dst = sqlite3.connect(path)
    db.backup(dst)
    dst.close()
    await retry(bot.send_document, chat_id, FSInputFile(path, filename="bot_backup.db"),
                caption="💾 ডাটাবেস ব্যাকআপ। ফিরিয়ে আনতে এই ফাইলটি ক্যাপশনে <code>restore</code> লিখে পাঠান।")
    os.remove(path)


def load_db(path):
    src = sqlite3.connect(path)
    try:
        names = {r[0] for r in src.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not {"users", "files", "items", "settings"} <= names:
            raise ValueError("এটা এই বটের ব্যাকআপ নয়")
        src.backup(db)
    finally:
        src.close()
    db.executescript(SCHEMA)


async def restore_backup(m: Message):
    path = DB_PATH + ".restore.db"
    try:
        await bot.download(m.document, destination=path)
        load_db(path)
        await m.answer("✅ ডাটাবেস ফিরিয়ে আনা হয়েছে।", reply_markup=main_kb(m.from_user.id))
    except Exception as e:
        await m.answer("❌ রিস্টোর হয়নি: " + esc(str(e)[:200]))
    finally:
        if os.path.exists(path):
            os.remove(path)


def has_data():
    return any(q1(f"SELECT 1 FROM {t} LIMIT 1") for t in ("files", "buttons", "guides", "channels"))


def data_sig():
    cols = {"files": "code,title,tags", "items": "*", "buttons": "*", "guides": "*", "channels": "*",
            "admins": "*", "coupons": "*", "schedules": "id,hhmm,enabled",
            "users": "id,premium_until,banned_until,refs"}
    data = [[tuple(r) for r in qa(f"SELECT {c} FROM {t}")] for t, c in cols.items()]
    data.append([tuple(r) for r in qa("SELECT * FROM settings WHERE k NOT IN ('last_backup','bk_msg')")])
    return hashlib.md5(repr(data).encode()).hexdigest()


LAST_SIG = [""]


async def auto_backup_once():
    """ডাটা বদলালে ওনারের চ্যাটে ব্যাকআপ পিন করে রাখে"""
    if not owner_id() or not has_data() or data_sig() == LAST_SIG[0]:
        return
    sig, path = data_sig(), DB_PATH + ".auto.db"
    dst = sqlite3.connect(path)
    db.backup(dst)
    dst.close()
    msg = await retry(bot.send_document, owner_id(), FSInputFile(path, filename="bot_backup_auto.db"),
                      caption="💾 অটো ব্যাকআপ — এটা ডিলিট বা আনপিন করবেন না।", disable_notification=True)
    os.remove(path)
    if not msg:
        return
    try:
        await bot.pin_chat_message(owner_id(), msg.message_id, disable_notification=True)
    except Exception as e:
        log.warning("pin: %s", e)
        return
    old = S("bk_msg")
    if old:
        await retry(bot.delete_message, owner_id(), int(old))
    setS("bk_msg", msg.message_id)
    LAST_SIG[0] = sig


async def restore_on_start():
    """সার্ভার ডাটা মুছে ফেললে পিন করা ব্যাকআপ থেকে ফিরিয়ে আনে"""
    if has_data() or not owner_id():
        return
    path = DB_PATH + ".restore.db"
    try:
        pm = (await bot.get_chat(owner_id())).pinned_message
        doc = getattr(pm, "document", None)
        if doc and (doc.file_name or "").startswith("bot_backup"):
            await bot.download(doc, destination=path)
            load_db(path)
            setS("bk_msg", pm.message_id)
            log.info("✅ DB restored from pinned backup")
    except Exception as e:
        log.warning("auto restore: %s", e)
    finally:
        if os.path.exists(path):
            os.remove(path)


async def backup_loop():
    while True:
        await asyncio.sleep(60)
        try:
            await auto_backup_once()
        except Exception as e:
            log.warning("backup_loop: %s", e)


async def start_web():
    """Render/Railway ইত্যাদিতে PORT খোলা রাখতে হয়"""
    port = os.getenv("PORT")
    if not port:
        return None

    async def ok(_):
        return web.Response(text="Bot is running ✅")

    app = web.Application()
    app.router.add_get("/", ok)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", int(port)).start()
    log.info("🌐 web server on port %s", port)
    return runner


@dp.error()
async def on_error(event: ErrorEvent):
    log.error("handler error: %s", event.exception, exc_info=event.exception)
    return True


# ───────────────────────── USER SCREENS ─────────────────────────
def welcome_text(u):
    if S("welcome"):
        return esc(S("welcome"))
    lines = ["📁 ফাইলের লিংকে ক্লিক করলেই ফাইল পাবেন", "🔎 নিচের মেনু থেকে ফাইল খুঁজুন"]
    if module_on("ai"):
        lines.append("🤖 AI-কে লিখে বা ভয়েসে যেকোনো প্রশ্ন করুন")
    if module_on("referral") or module_on("coupon"):
        lines.append("💎 রেফার ও কুপনে ফ্রি প্রিমিয়াম")
    if is_admin(u.id):
        lines += ["", "🛠 আপনি অ্যাডমিন — মেনুতে প্যানেল বাটন আছে"]
    return card(f"✨ স্বাগতম, {esc(u.first_name)}!", *lines, foot="👇 নিচের বাটন থেকে সবকিছু ব্যবহার করুন")


def help_text(uid):
    lines = ["🔎 <b>ফাইল খুঁজুন</b> — নাম লিখে খুঁজুন", "🤖 <b>AI</b> — প্রশ্ন, ভয়েস, ছবি বা PDF পাঠান",
             "👤 <b>প্রোফাইল</b> • 🎁 <b>রেফার</b> • 🎟 <b>কুপন</b>"]
    if is_admin(uid):
        lines += ["", "<b>🛡 অ্যাডমিন</b>", "📄 ফাইল বা লিংক পাঠালেই বট-লিংক পাবেন",
                  "🔘 প্যানেল থেকে বা AI-কে বলে বাটন বানান",
                  "👮 গ্রুপে কারও মেসেজে রিপ্লাই দিয়ে: <code>ব্যান ২ ঘণ্টা</code>, <code>মিউট 30m</code>, <code>আনব্যান</code>",
                  "💬 গ্রুপে AI: <code>/ai প্রশ্ন</code> বা বটকে রিপ্লাই"]
    return card("ℹ️ সাহায্য", *lines)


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
    txt = card("🎁 রেফার করুন", f"প্রতি জয়েনে <b>{days} দিন</b> 💎 প্রিমিয়াম।", "",
               f"<code>{link}</code>", "", f"🏆 এখন পর্যন্ত: <b>{r['refs'] if r else 0}</b> জন")
    share = f"https://t.me/share/url?url={quote(link)}&text={quote('এই বটটা দারুণ!')}"
    return txt, kb([[("📤 শেয়ার করুন", share)]])


async def send_search(m: Message, qt: str):
    rows = db_search(qt)
    if not rows:
        return await m.answer(card("😕 কিছু পাওয়া যায়নি", "অন্য শব্দে চেষ্টা করুন।"))
    await m.answer(card(f"🔎 “{esc(qt[:30])}” — {len(rows)}টি ফলাফল"),
                   reply_markup=kb([[("📁 " + r["title"][:40], flink(r["code"]))] for r in rows]))


# ───────────────────────── START / NAVIGATION ─────────────────────────
@dp.message(F.chat.type == ChatType.PRIVATE, Command("start"))
async def start_cmd(m: Message):
    uid = m.from_user.id
    parts = cmd_parts(m)
    arg = parts[1] if len(parts) > 1 else ""
    row = q1("SELECT joined, referred_by FROM users WHERE id=?", (uid,))
    is_new = bool(row) and now() - row["joined"] < 60
    if arg.startswith("ref_") and module_on("referral") and arg[4:].isdigit():
        rid = int(arg[4:])
        if rid != uid and is_new and row["referred_by"] == 0 and q1("SELECT 1 FROM users WHERE id=?", (rid,)):
            ex("UPDATE users SET referred_by=? WHERE id=?", (rid, uid))
            ex("UPDATE users SET refs=refs+1 WHERE id=?", (rid,))
            days = Si("ref_days")
            if days > 0:
                add_premium(rid, days)
            await retry(bot.send_message, rid, card("🎁 নতুন রেফার!", f"💎 {days} দিন প্রিমিয়াম পেলেন।"))
    if arg.startswith(("f_", "v_")):
        if arg.startswith("f_"):
            await gate(uid, m.chat.id, arg[2:])
        else:
            await verify_token(m, arg[2:])
        if is_new:
            await m.answer(welcome_text(m.from_user), reply_markup=main_kb(uid))
        return
    STATE.pop(uid, None)
    if await ask_join(uid, m.chat.id):
        return
    try:   # 🎉 ফুল-স্ক্রিন ইফেক্ট
        await m.answer(welcome_text(m.from_user), reply_markup=main_kb(uid), message_effect_id="5046509860389126442")
    except Exception:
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
        return await m.answer("⚠️ Gemini চালু নেই।")
    names, err = await refresh_models()
    if err:
        return await m.answer(f"❌ {esc(err)}")
    try:
        await asyncio.wait_for(gclient.aio.models.generate_content(model=AI_MODELS[0], contents="Say OK"), 30)
        status = "✅ কাজ করছে"
    except Exception as e:
        status = "❌ " + esc(safe_err(e))
    await m.answer(f"<b>মডেল:</b> {esc(AI_MODELS[0])}\n{status}")


@dp.message(F.chat.type == ChatType.PRIVATE, Command("claim"))
async def claim_cmd(m: Message):
    if owner_id():
        return await m.answer("Owner আগেই সেট করা আছে।")
    parts = cmd_parts(m)
    if OWNER_PASSCODE and len(parts) > 1 and parts[1] == OWNER_PASSCODE:
        setS("owner_id", m.from_user.id)
        return await m.answer("👑 আপনি এখন Owner!", reply_markup=main_kb(m.from_user.id))
    await m.answer("❌ পাসকোড ভুল।")


def panel_header(uid):
    role = "👑 Owner" if is_owner(uid) else "🛡 Admin"
    return card("🛠 অ্যাডমিন প্যানেল", f"{role} • কাজ বেছে নিন", foot="💡 AI-কে সাধারণ ভাষায় বললেও হবে")


@dp.message(F.chat.type == ChatType.PRIVATE, Command("panel", "admin"))
async def panel_cmd(m: Message):
    if not is_admin(m.from_user.id):
        return
    STATE.pop(m.from_user.id, None)
    await m.answer(panel_header(m.from_user.id), reply_markup=kb(home_rows(m.from_user.id)))


@dp.message(F.chat.type == ChatType.PRIVATE, F.text.func(is_menu_text))
async def nav(m: Message):
    uid = m.from_user.id
    key = nav_key(m.text)
    if key == "done":
        return await batch_done(m)
    if key == "cancel":
        return await cancel_cmd(m)
    if uid in BATCH:
        return await m.answer("📦 ব্যাচ চলছে — ফাইল/লিংক পাঠান।", reply_markup=main_kb(uid))
    STATE.pop(uid, None)
    if key is None:
        return await press_custom(m, custom_by_label(m.text))
    await play(m.chat.id, "⏳ খোলা হচ্ছে", frames=2)
    if key == "search":
        STATE[uid] = {"act": "search"}
        return await m.answer(card("🔎 ফাইল খুঁজুন", "নাম বা বিষয় লিখুন।"),
                              reply_markup=kb([[("❌ বাতিল", "u:cancel")]]))
    if key == "ai":
        return await m.answer(card("🤖 AI সহকারী", "লিখুন বা ভয়েস পাঠান ✍️🎙", "ছবি/PDF-ও পড়তে পারি।"))
    if key == "me":
        return await m.answer(profile_text(uid))
    if key == "ref":
        txt, mk = ref_card(uid)
        return await m.answer(txt, reply_markup=mk)
    if key == "coupon":
        if not module_on("coupon"):
            return await m.answer("🎟 কুপন এখন বন্ধ।")
        STATE[uid] = {"act": "redeem"}
        return await m.answer(card("🎟 কুপন", "কুপন কোডটি পাঠান।"), reply_markup=kb([[("❌ বাতিল", "u:cancel")]]))
    if key == "help":
        return await m.answer(help_text(uid))
    if not is_admin(uid):
        return
    if key == "fsub" and has_perm(uid, "channels"):
        text, rows = fsub_screen(uid)
        return await m.answer(text, reply_markup=kb(rows))
    if key == "panel":
        return await m.answer(panel_header(uid), reply_markup=kb(home_rows(uid)))
    if key == "stats":
        return await m.answer(stats_text(), reply_markup=kb([[("🔄 রিফ্রেশ", "p:stats")]]))
    if key == "batch" and has_perm(uid, "upload"):
        BATCH[uid] = []
        return await m.answer(card("📦 ব্যাচ আপলোড চালু", "ফাইল/লিংক পাঠান, শেষে “আপলোড শেষ” চাপুন।"),
                              reply_markup=main_kb(uid))
    if key == "bc" and has_perm(uid, "broadcast"):
        return await m.answer(card("📢 ব্রডকাস্ট", "কাদের কাছে পাঠাবেন?"), reply_markup=kb([BC_ROW]))


BC_ROW = [("👥 সবাই", "p:bct:all"), ("💎 প্রিমিয়াম", "p:bct:premium"), ("🆓 ফ্রি", "p:bct:free")]


@dp.callback_query(F.data.startswith("u:"))
async def user_cb(cb: CallbackQuery):
    if cb.data == "u:cancel":
        STATE.pop(cb.from_user.id, None)
        await retry(cb.message.delete)
    await cb.answer()


@dp.callback_query(F.data.startswith("try:"))
async def try_cb(cb: CallbackQuery):
    code = cb.data.split(":", 1)[1]
    await cb.answer()
    await retry(cb.message.delete)
    uid, chat_id = cb.from_user.id, cb.message.chat.id
    if code:
        await gate(uid, chat_id, code)
    elif not await ask_join(uid, chat_id):
        await bot.send_message(chat_id, welcome_text(cb.from_user), reply_markup=main_kb(uid))


@dp.chat_join_request()
async def join_req(r: ChatJoinRequest):
    ex("INSERT OR REPLACE INTO join_requests(chat_id,user_id,ts) VALUES(?,?,?)", (r.chat.id, r.from_user.id, now()))


# ───────────────────────── UPLOAD ─────────────────────────
def media_info(m: Message):
    for attr in ("animation", "document", "video", "audio", "photo", "video_note", "sticker", "voice"):
        o = getattr(m, attr, None)
        if o:
            if attr == "photo":
                o = o[-1]
            return attr, o.file_id, getattr(o, "file_name", None) or "", getattr(o, "file_size", 0) or 0
    return None


async def batch_done(m: Message):
    uid = m.from_user.id
    if not has_perm(uid, "upload"):
        return
    items = BATCH.pop(uid, None)
    if not items:
        return await m.answer("⚠️ ব্যাচে কিছু নেই।", reply_markup=main_kb(uid))
    await finalize_upload(m, uid, items)
    await m.answer("🏠 মূল মেনু।", reply_markup=main_kb(uid))


async def finalize_upload(m: Message, uid, items):
    await play(m.chat.id, "📤 সেভ করা হচ্ছে")
    code = rand_code()
    base = items[0]["fname"] or re.sub(r"<[^>]+>", "", items[0]["caption"])[:60] or items[0]["ftype"]
    title, tags = await ai_title(base, items[0]["caption"])
    ex("INSERT INTO files(code,title,tags,added_by,created) VALUES(?,?,?,?,?)", (code, title, tags, uid, now()))
    for it in items:
        ex("INSERT INTO items(code,file_id,ftype,fname,size,caption) VALUES(?,?,?,?,?,?)",
           (code, it["file_id"], it["ftype"], it["fname"], it["size"], it["caption"]))
    link = flink(code)
    await m.answer(card("✅ লিংক তৈরি", f"📝 {esc(title)}", f"🏷 {esc(tags) or '—'}",
                        f"📦 আইটেম: <b>{len(items)}</b>", "", f"<code>{link}</code>"),
                   reply_markup=kb([[("📤 শেয়ার", f"https://t.me/share/url?url={quote(link)}"),
                                     ("🗑 ডিলিট", f"p:fd:{code}")]]))


async def handle_upload(m: Message):
    uid = m.from_user.id
    ftype, fid, fname, size = media_info(m)
    if size > MAX_FILE_MB * 1024 * 1024:
        return await m.answer(f"❌ ফাইল {MAX_FILE_MB}MB-এর বেশি।")
    item = dict(file_id=fid, ftype=ftype, fname=fname, size=size, caption=m.html_text if m.caption else "")
    if uid in BATCH:
        BATCH[uid].append(item)
        return await m.answer(f"➕ <b>{len(BATCH[uid])}</b>টি যোগ হয়েছে।")
    await finalize_upload(m, uid, [item])


# ───────────────────────── CHANNELS ─────────────────────────
async def make_invite(chat_id, req):
    return (await bot.create_chat_invite_link(chat_id, creates_join_request=bool(req))).invite_link


async def add_channel(uid, ref):
    chat = await bot.get_chat(ref)
    me_m = await bot.get_chat_member(chat.id, bot.id)
    if me_m.status not in (ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.CREATOR):
        raise ValueError("বটকে আগে ওই চ্যানেলে অ্যাডমিন বানান।")
    if not is_owner(uid):
        # অ্যাডমিন যেন অন্যের চ্যানেল যোগ করে সেখানে ব্যান করতে না পারে
        who = await bot.get_chat_member(chat.id, uid)
        if who.status not in (ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.CREATOR):
            raise ValueError("আপনি ওই চ্যানেলের অ্যাডমিন নন।")
    link = ("https://t.me/" + chat.username) if chat.username else await make_invite(chat.id, False)
    return ex("INSERT OR REPLACE INTO channels(chat_id,title,link,admin_id) VALUES(?,?,?,?)",
              (chat.id, chat.title or str(chat.id), link, owner_id() if is_owner(uid) else uid)), chat.title


def can_manage_ch(uid, ch):
    return bool(ch) and (is_owner(uid) or ch["admin_id"] == uid)


def ch_flags(ch):
    on = lambda v: "🟢" if v else "🔴"
    return "\n".join([f"{on(ch['is_active'])} সক্রিয়", f"{on(ch['is_force'])} ফোর্স-সাব",
                      f"{on(ch['is_post'])} অটো-পোস্ট", f"{on(ch['is_req'])} রিকোয়েস্ট-জয়েন"])


# ───────────────────────── ADMIN PANEL ─────────────────────────
def home_rows(uid):
    rows = [[("📊 স্ট্যাটাস", "p:stats"), ("📁 ফাইল", "p:fl:0")]]
    if has_perm(uid, "channels"):
        rows.insert(0, [("📢 ফোর্স সাবস্ক্রাইব", "p:fs")])
    r2 = []
    if has_perm(uid, "broadcast"):
        r2.append(("📢 ব্রডকাস্ট", "p:bc"))
    if has_perm(uid, "ban") or has_perm(uid, "premium"):
        r2.append(("👥 ইউজার", "p:users"))
    if r2:
        rows.append(r2)
    if has_perm(uid, "channels"):
        rows.append([("📡 চ্যানেল", "p:ch"), ("⏰ অটো-পোস্ট", "p:ap")])
    rows.append([("🔘 বাটন ম্যানেজ", "p:bl")])
    if has_perm(uid, "ban"):
        rows.append([("⛔ চ্যানেল/গ্রুপ ব্যান", "p:gm")])
    if is_owner(uid):
        rows.append([("🎟 কুপন", "p:cp"), ("👑 অ্যাডমিন", "p:adm")])
        rows.append([("⚙️ সেটিংস", "p:set"), ("🧩 মডিউল", "p:mod")])
        rows.append([("💾 ব্যাকআপ", "p:bk")])
    rows.append([("❌ বন্ধ", "p:x")])
    return rows


BACK = [("⬅️ ফিরুন", "p:home")]
CANCEL_ROWS = [[("❌ বাতিল", "p:home")]]


def save_schedule(uid, st, code):
    ex("INSERT INTO schedules(admin_id,ch_row,hhmm,rep,src_chat,src_msg,code) VALUES(?,?,?,?,?,?,?)",
       (uid, st["ch"], st["hhmm"], st["rep"], st["src"][0], st["src"][1], code))
    return card("✅ অটো-পোস্ট সেট হয়েছে", f"🕒 <b>{st['hhmm']}</b> • {'প্রতিদিন' if st['rep'] else 'একবার'}",
                foot="মূল পোস্টটি বটের চ্যাট থেকে ডিলিট করবেন না")


@dp.callback_query(F.data.startswith("p:"))
async def panel_cb(cb: CallbackQuery, override_data: str | None = None):
    uid = cb.from_user.id
    if not is_admin(uid):
        return await cb.answer("❌ অনুমতি নেই", show_alert=True)
    p = (override_data or cb.data).split(":")[1:]
    act = p[0]
    own = is_owner(uid)

    async def deny():
        await cb.answer("❌ অনুমতি নেই", show_alert=True)

    if not override_data and act in ("home", "stats", "bl", "fl"):
        bg(cb.answer("⏳"))

    if act == "home":
        STATE.pop(uid, None)
        return await edit(cb, panel_header(uid), home_rows(uid))
    if act == "x":
        return await retry(cb.message.delete)
    if act == "stats":
        return await edit(cb, stats_text(), [[("🔄 রিফ্রেশ", "p:stats")], BACK])

    if act in ("fs", "fsw", "fsp"):
        if not has_perm(uid, "channels") or (act != "fs" and not own):
            return await deny()
        if act == "fsw":
            setS("force_all", "0" if S("force_all") == "1" else "1")
        if act == "fsp":
            chans = qa("SELECT * FROM channels WHERE is_force=1 AND is_active=1 AND admin_id=?", (owner_id(),))
            return await bot.send_message(cb.message.chat.id, card("🔒 আগে জয়েন করুন (প্রিভিউ)",
                                          "নিচের চ্যানেলগুলোতে জয়েন করে 🔄 চাপুন।"),
                                          reply_markup=kb(join_rows(chans, "")))
        return await edit(cb, *fsub_screen(uid))

    # ── বাটন ──
    if act == "bl":
        STATE.pop(uid, None)
        rows = qa("SELECT * FROM buttons") if own else qa("SELECT * FROM buttons WHERE owner_id=?", (uid,))
        btn = [[(("🟢 " if r["enabled"] else "🔴 ") + r["label"], f"p:bv:{r['id']}")] for r in rows]
        btn.append([("➕ নতুন বাটন", "p:bn")])
        if own:
            btn.append([("🧭 মূল মেনু বাটন", "p:mm")])
        btn.append(BACK)
        return await edit(cb, card("🔘 বাটন", "সীমা: " + ("আনলিমিটেড" if own else f"{len(rows)}/{ADMIN_BTN_LIMIT}")), btn)
    if act == "bn":
        STATE[uid] = {"act": "btn_label"}
        return await edit(cb, card("➕ নতুন বাটন", "বাটনের নাম পাঠান।"), [[("⬅️ ফিরুন", "p:bl")]])
    if act in ("bv", "be", "bt", "bx", "bd"):
        b = q1("SELECT * FROM buttons WHERE id=?", (int(p[1]),))
        if not can_manage_btn(uid, b):
            return await deny()
        i = b["id"]
        if act in ("be", "bt"):
            STATE[uid] = {"act": "btn_edit", "id": i, "field": "label" if act == "be" else "content"}
            return await edit(cb, "✍️ নতুন " + ("নাম" if act == "be" else "কনটেন্ট") + " পাঠান।",
                              [[("⬅️ ফিরুন", "p:bl")]])
        if act in ("bx", "bd"):
            res = button_edit(uid, i, toggle=True) if act == "bx" else button_delete(uid, i)
            await bot.send_message(cb.message.chat.id, res, reply_markup=main_kb(uid))
            return await panel_cb(cb, override_data="p:bl")
        return await edit(cb, card("🔘 " + esc(b["label"]), f"ধরন: {b['kind']}",
                                    f"বানিয়েছে: <code>{b['owner_id']}</code>", esc((json.loads(b["content"])["x"] if b["kind"] == "media" else b["content"])[:500])),
                          [[("✏️ নাম", f"p:be:{i}"), ("📝 কনটেন্ট", f"p:bt:{i}")],
                           [("🔁 অন/অফ", f"p:bx:{i}"), ("🗑 ডিলিট", f"p:bd:{i}")], [("⬅️ ফিরুন", "p:bl")]])
    if act in ("mm", "mk", "mr", "mh"):
        if not own:
            return await deny()
        if act == "mm":
            return await edit(cb, card("🧭 মূল মেনু", "যে বাটন বদলাবেন সেটি চাপুন।"),
                              [[(("🔴 " if hidden(k) else "🟢 ") + label_of(k), f"p:mk:{k}")] for k in BTN]
                              + [[("⬅️ ফিরুন", "p:bl")]])
        k = p[1]
        if act == "mr":
            STATE[uid] = {"act": "menu_name", "key": k}
            return await edit(cb, "✍️ নতুন নাম পাঠান (আগের নাম ফেরাতে <code>-</code>)।", [[("⬅️ ফিরুন", "p:mm")]])
        if act == "mh":
            res = menu_change(uid, k, hide=not hidden(k))
            await bot.send_message(cb.message.chat.id, res, reply_markup=main_kb(uid))
            return await panel_cb(cb, override_data="p:mm")
        return await edit(cb, card(esc(label_of(k))),
                          [[("✏️ নাম বদলান", f"p:mr:{k}"), ("👁 দেখান/লুকান", f"p:mh:{k}")], [("⬅️ ফিরুন", "p:mm")]])
    if act == "bk":
        if not own:
            return await deny()
        await cb.answer()
        return await send_backup(uid)
    if act in ("gm", "gmc"):
        if not has_perm(uid, "ban"):
            return await deny()
        if act == "gm":
            btn = [[(title[:36], f"p:gmc:{c}")] for c, title in mod_chats(uid)[:40]]
            return await edit(cb, card("⛔ কোন চ্যানেল/গ্রুপ?", "বট সেখানে অ্যাডমিন থাকতে হবে।"), btn + [BACK])
        STATE[uid] = {"act": "chatmod", "chat_id": int(p[1])}
        return await edit(cb, card("✍️ লিখে পাঠান", "<code>ban 123456 2d</code>", "<code>unban 123456</code>",
                                    "<code>mute 123456 30m</code> (শুধু গ্রুপ)", "0 = স্থায়ী"),
                          [[("⬅️ ফিরুন", "p:gm")]])

    # ── ফাইল ──
    if act == "fl":
        page = int(p[1])
        where, args = ("", ()) if own else ("WHERE added_by=?", (uid,))
        rows = qa(f"SELECT code,title,downloads FROM files {where} ORDER BY created DESC LIMIT 8 OFFSET ?",
                  (*args, page * 8))
        total = q1(f"SELECT COUNT(*) c FROM files {where}", args)["c"]
        btn = [[(f"🗑 {r['title'][:28]} • ⬇️{r['downloads']}", f"p:fd:{r['code']}")] for r in rows]
        nav_r = ([("◀️", f"p:fl:{page - 1}")] if page > 0 else []) + \
                ([("▶️", f"p:fl:{page + 1}")] if (page + 1) * 8 < total else [])
        if nav_r:
            btn.append(nav_r)
        btn.append(BACK)
        return await edit(cb, card(f"📁 ফাইল ({total})", "ডিলিট করতে ফাইলে চাপুন।"), btn)
    if act == "fd":
        f = q1("SELECT * FROM files WHERE code=?", (p[1],))
        if not f:
            return await cb.answer("ফাইল নেই", show_alert=True)
        if not (own or f["added_by"] == uid):
            return await deny()
        return await edit(cb, card("🗑 ডিলিট করবেন?", f"📝 {esc(f['title'])}", f"<code>{flink(p[1])}</code>"),
                          [[("✅ হ্যাঁ", f"p:fdy:{p[1]}"), ("❌ না", "p:fl:0")]])
    if act == "fdy":
        return await edit(cb, await execute_action(uid, "delfile", {"code": p[1]}), [[("📁 ফাইল", "p:fl:0")], BACK])

    # ── ব্রডকাস্ট ──
    if act in ("bc", "bct", "bcgo"):
        if not has_perm(uid, "broadcast"):
            return await deny()
        if act == "bc":
            return await edit(cb, card("📢 ব্রডকাস্ট", "কাদের কাছে পাঠাবেন?"), [BC_ROW, BACK])
        if act == "bct":
            STATE[uid] = {"act": "bc", "target": p[1]}
            return await edit(cb, card("✍️ নোটিশ পাঠান", "টেক্সট/ছবি/ভিডিও যেকোনো কিছু।"), CANCEL_ROWS)
        st = STATE.pop(uid, None)
        if not st or st.get("act") != "bc_ok":
            return await edit(cb, "⌛ মেয়াদ শেষ", [BACK])
        asyncio.create_task(run_broadcast(uid, st["target"], src=st["src"]))
        return await edit(cb, "📢 ব্রডকাস্ট শুরু হয়েছে।", [BACK])

    # ── ইউজার ──
    if act in ("users", "ua", "ubl"):
        if not (has_perm(uid, "ban") or has_perm(uid, "premium")):
            return await deny()
        if act == "users":
            rows = []
            if has_perm(uid, "ban"):
                rows.append([("🚫 ব্যান", "p:ua:ban"), ("✅ আনব্যান", "p:ua:unban"), ("📃 লিস্ট", "p:ubl")])
            if has_perm(uid, "premium"):
                rows.append([("💎 প্রিমিয়াম দিন", "p:ua:prem_add"), ("➖ বাতিল", "p:ua:prem_rm")])
            rows += [[("🔎 ইউজার তথ্য", "p:ua:uinfo")], BACK]
            return await edit(cb, card("👥 ইউজার ম্যানেজমেন্ট"), rows)
        if act == "ua":
            a = p[1]
            need = {"ban": "ban", "unban": "ban", "prem_add": "premium", "prem_rm": "premium"}.get(a)
            if need and not has_perm(uid, need):
                return await deny()
            STATE[uid] = {"act": a}
            hints = {"ban": "ID [মিনিট] [কারণ]\n<code>123456 60 স্প্যাম</code>", "unban": "ইউজারের ID",
                     "prem_add": "<code>123456 30</code> (ID দিন)", "prem_rm": "ইউজারের ID", "uinfo": "ইউজারের ID"}
            return await edit(cb, card("✍️ তথ্য পাঠান", hints[a]), [[("⬅️ ইউজার", "p:users")]])
        rows = qa("SELECT id,name,banned_until FROM users WHERE banned_until<>0 LIMIT 30")
        lines = [f"• <code>{r['id']}</code> {esc(r['name'])} — "
                 f"{'স্থায়ী' if r['banned_until'] == -1 else fmt_ts(r['banned_until'])}" for r in rows]
        return await edit(cb, card("📃 ব্যান লিস্ট", *(lines or ["কেউ ব্যান নেই।"])), [[("⬅️ ইউজার", "p:users")]])

    # ── চ্যানেল ──
    if act in ("ch", "cadd", "cd", "ct", "cdel", "ap", "apn", "apc", "aprep", "apskip", "apt", "apx"):
        if not has_perm(uid, "channels"):
            return await deny()
    if act == "ch":
        rows = qa("SELECT * FROM channels") if own else qa("SELECT * FROM channels WHERE admin_id=?", (uid,))
        btn = [[(("🟢 " if r["is_active"] and r["is_force"] else "🔴 ") + r["title"][:34], f"p:cd:{r['id']}")]
               for r in rows]
        btn += [[("➕ চ্যানেল যোগ", "p:cadd")], BACK]
        return await edit(cb, card("📡 চ্যানেল", "চাপলে সেটিং পাবেন।"), btn)
    if act == "cadd":
        STATE[uid] = {"act": "addch"}
        return await edit(cb, card("➕ চ্যানেল যোগ", "@username/ID পাঠান বা পোস্ট ফরওয়ার্ড করুন।",
                                    "⚠️ বটকে আগে অ্যাডমিন বানাতে হবে।"), [[("⬅️ চ্যানেল", "p:ch")]])
    if act in ("cd", "ct", "cdel"):
        ch = q1("SELECT * FROM channels WHERE id=?", (int(p[1]),))
        if not can_manage_ch(uid, ch):
            return await deny()
        if act == "cdel":
            ex("DELETE FROM channels WHERE id=?", (ch["id"],))
            return await edit(cb, "🗑 চ্যানেল মুছে ফেলা হয়েছে।", [[("📡 চ্যানেল", "p:ch")]])
        if act == "ct":
            col = {"a": "is_active", "f": "is_force", "p": "is_post", "r": "is_req"}[p[2]]
            ex(f"UPDATE channels SET {col}=1-{col} WHERE id=?", (ch["id"],))
            if col == "is_req":
                try:
                    if not (await bot.get_chat(ch["chat_id"])).username:
                        ex("UPDATE channels SET link=? WHERE id=?",
                           (await make_invite(ch["chat_id"], 1 - ch["is_req"]), ch["id"]))
                except Exception as e:
                    log.warning("invite: %s", e)
            ch = q1("SELECT * FROM channels WHERE id=?", (ch["id"],))
        i = ch["id"]
        return await edit(cb, card(f"📡 {esc(ch['title'])}", ch_flags(ch)), [
            [("সক্রিয় অন/অফ", f"p:ct:{i}:a")], [("ফোর্স-সাব অন/অফ", f"p:ct:{i}:f")],
            [("অটো-পোস্ট অন/অফ", f"p:ct:{i}:p")], [("রিকোয়েস্ট-জয়েন অন/অফ", f"p:ct:{i}:r")],
            [("🗑 মুছুন", f"p:cdel:{i}"), ("⬅️ ফিরুন", "p:ch")]])

    # ── অটো-পোস্ট ──
    if act == "ap":
        rows = qa("SELECT * FROM schedules") if own else qa("SELECT * FROM schedules WHERE admin_id=?", (uid,))
        btn = []
        for s in rows:
            ch = q1("SELECT title FROM channels WHERE id=?", (s["ch_row"],))
            btn.append([(f"{'🟢' if s['enabled'] else '🔴'} {s['hhmm']} • {(ch['title'] if ch else '?')[:22]}",
                         f"p:apt:{s['id']}")])
        btn += [[("➕ নতুন অটো-পোস্ট", "p:apn")], BACK]
        return await edit(cb, card("⏰ অটো-পোস্ট", f"🕒 {TIMEZONE}"), btn)
    if act == "apn":
        rows = qa("SELECT * FROM channels WHERE is_post=1 AND is_active=1" + ("" if own else " AND admin_id=?"),
                  () if own else (uid,))
        if not rows:
            return await edit(cb, "⚠️ আগে চ্যানেল যোগ করুন।", [[("📡 চ্যানেল", "p:ch")]])
        return await edit(cb, card("📡 চ্যানেল বাছুন"),
                          [[(r["title"][:36], f"p:apc:{r['id']}")] for r in rows] + [[("⬅️ ফিরুন", "p:ap")]])
    if act == "apc":
        if not can_manage_ch(uid, q1("SELECT * FROM channels WHERE id=?", (int(p[1]),))):
            return await deny()
        STATE[uid] = {"act": "ap_time", "ch": int(p[1])}
        return await edit(cb, card("🕒 সময় দিন", "উদাহরণ: <code>18:30</code>"), [[("⬅️ ফিরুন", "p:ap")]])
    if act in ("aprep", "apskip"):
        st = STATE.get(uid)
        if act == "aprep" and st and st.get("act") == "ap_rep":
            st.update(act="ap_content", rep=1 if p[1] == "d" else 0)
            return await edit(cb, card("📝 পোস্টটি পাঠান"), CANCEL_ROWS)
        if act == "apskip" and st and st.get("act") == "ap_code":
            STATE.pop(uid)
            return await edit(cb, save_schedule(uid, st, None), [[("⏰ অটো-পোস্ট", "p:ap")]])
        return await edit(cb, "⌛ মেয়াদ শেষ", [BACK])
    if act in ("apt", "apx"):
        s = q1("SELECT * FROM schedules WHERE id=?", (int(p[1]),))
        if not s or not (own or s["admin_id"] == uid):
            return await deny()
        if act == "apx":
            ex("UPDATE schedules SET enabled=1-enabled WHERE id=?" if p[2] == "t"
               else "DELETE FROM schedules WHERE id=?", (s["id"],))
            return await panel_cb(cb, override_data="p:ap")
        return await edit(cb, card(f"⏰ শিডিউল #{s['id']}", f"🕒 {s['hhmm']}",
                                    "🟢 চালু" if s["enabled"] else "🔴 বন্ধ"),
                          [[("🔁 অন/অফ", f"p:apx:{s['id']}:t"), ("🗑 ডিলিট", f"p:apx:{s['id']}:d")],
                           [("⬅️ ফিরুন", "p:ap")]])

    # ── ওনার-অনলি ──
    if not own:
        return await deny()
    if act == "cp":
        rows = qa("SELECT * FROM coupons")
        txt = card("🎟 কুপন", *([f"• <code>{esc(r['code'])}</code> — {r['days']} দিন • {r['used']}/{r['max_uses']}"
                                 for r in rows] or ["কোনো কুপন নেই।"]))
        btn = [[(f"🗑 {r['code'][:30]}", f"p:cpd:{r['code']}")] for r in rows]
        return await edit(cb, txt, btn + [[("➕ নতুন কুপন", "p:cpn")], BACK])
    if act == "cpn":
        STATE[uid] = {"act": "newcoupon"}
        return await edit(cb, card("➕ নতুন কুপন", "<code>কোড দিন ব্যবহার-সংখ্যা [মেয়াদ-দিন]</code>",
                                    "<code>WELCOME 3 100 30</code>"), [[("⬅️ কুপন", "p:cp")]])
    if act == "cpd":
        ex("DELETE FROM coupons WHERE code=?", (p[1],))
        return await panel_cb(cb, override_data="p:cp")
    if act == "adm":
        btn = []
        for r in qa("SELECT * FROM admins"):
            u = q1("SELECT name FROM users WHERE id=?", (r["id"],))
            btn.append([(f"🛡 {(u['name'] if u else r['id'])} ({r['id']})", f"p:ad:{r['id']}")])
        return await edit(cb, card("👑 অ্যাডমিন লিস্ট"), btn + [[("➕ অ্যাডমিন যোগ", "p:ada")], BACK])
    if act == "ada":
        STATE[uid] = {"act": "addadmin"}
        return await edit(cb, card("➕ অ্যাডমিন যোগ", "Telegram ID পাঠান বা তার মেসেজ ফরওয়ার্ড করুন।"),
                          [[("⬅️ অ্যাডমিন", "p:adm")]])
    if act in ("ad", "adp", "adr"):
        aid = int(p[1])
        r = q1("SELECT * FROM admins WHERE id=?", (aid,))
        if not r:
            return await edit(cb, "অ্যাডমিন নেই", [BACK])
        if act == "adr":
            ex("DELETE FROM admins WHERE id=?", (aid,))
            ex("UPDATE buttons SET enabled=0 WHERE owner_id=?", (aid,))
            await retry(bot.send_message, aid, "ℹ️ আপনি আর অ্যাডমিন নন।", reply_markup=main_kb(aid))
            return await panel_cb(cb, override_data="p:adm")
        perms = set(filter(None, (r["perms"] or "").split(",")))
        if act == "adp":
            perms ^= {p[2]}
            ex("UPDATE admins SET perms=? WHERE id=?", (",".join(sorted(perms)), aid))
        btn = [[(("✅ " if k in perms else "⬜ ") + v, f"p:adp:{aid}:{k}")] for k, v in PERMS.items()]
        btn += [[("🚫 ব্যান", f"p:ua2:{aid}"), ("🗑 সরান", f"p:adr:{aid}")], [("⬅️ ফিরুন", "p:adm")]]
        return await edit(cb, card(f"🛡 অ্যাডমিন {aid}", "পারমিশন:"), btn)
    if act == "ua2":
        res = await execute_action(uid, "ban", {"user_id": int(p[1]), "minutes": 0, "reason": "ওনার কর্তৃক"})
        return await edit(cb, res, [[("⬅️ ফিরুন", "p:adm")]])
    if act == "set":
        lines = []
        for k, (label, _t) in SETTING_INFO.items():
            v = "••••••" if k == "shortener_key" and S(k) else S(k)
            lines.append(f"• {label}: <code>{esc(v[:40]) or '—'}</code>")
        btn = [[(label.split(" (")[0][:34], f"p:sv:{k}")] for k, (label, _t) in SETTING_INFO.items()]
        btn += [[(f"{'🟢' if S(k) == '1' else '🔴'} {label}", f"p:st:{k}")] for k, label in TOGGLES.items()]
        return await edit(cb, card("⚙️ সেটিংস", *lines), btn + [BACK])
    if act == "sv":
        k = p[1]
        STATE[uid] = {"act": "setval", "key": k}
        return await edit(cb, card("✍️ " + SETTING_INFO[k][0], "নতুন মান পাঠান (খালি করতে <code>-</code>)।"),
                          [[("⬅️ সেটিংস", "p:set")]])
    if act == "st":
        setS(p[1], "0" if S(p[1]) == "1" else "1")
        return await panel_cb(cb, override_data="p:set")
    if act == "mt":
        setS("mod_" + p[1], "0" if module_on(p[1]) else "1")
        return await panel_cb(cb, override_data="p:mod")
    if act == "mod":
        btn = [[(("🟢 " if module_on(k) else "🔴 ") + v, f"p:mt:{k}")] for k, v in MODULES.items()]
        return await edit(cb, card("🧩 মডিউল", "মেনু পাল্টাতে ইউজারকে /start চাপতে হবে।"), btn + [BACK])
    await cb.answer()


# ───────────────────────── STATE INPUT ─────────────────────────
async def handle_state(m: Message):
    uid = m.from_user.id
    st = STATE[uid]
    act = st["act"]
    text = (m.text or "").strip()

    if act in ("redeem", "search"):
        if not text:
            await m.answer("📝 লিখে পাঠান।")
            return True
        STATE.pop(uid)
        if act == "redeem":
            await m.answer(redeem(uid, text))
        else:
            await send_search(m, text)
        return True
    if not is_admin(uid):
        STATE.pop(uid, None)
        return False

    if act == "btn_label":
        err = label_error(text)
        if err:
            await m.answer(err)
            return True
        STATE[uid] = {"act": "btn_content", "label": text}
        await m.answer("📝 বাটনে চাপলে কী আসবে? লেখা, লিংক বা ফাইল-কোড পাঠান।")
        return True
    if act == "btn_content" and media_info(m):
        STATE.pop(uid)
        res = button_create(uid, st["label"], m.caption or "", media_info(m))
        await m.answer(res, reply_markup=main_kb(uid))
        return True
    if act in ("btn_content", "btn_edit", "menu_name"):
        if not text:
            await m.answer("📝 লিখে পাঠান।")
            return True
        STATE.pop(uid)
        if act == "btn_content":
            res = button_create(uid, st["label"], text)
        elif act == "btn_edit":
            res = button_edit(uid, st["id"], **{st["field"]: text})
        else:
            res = menu_change(uid, st["key"], text)
        await m.answer(res, reply_markup=main_kb(uid))
        return True
    if act == "chatmod":
        mt = re.match(r"(\S+)\s+(\d{5,})\s*(.*)", text.translate(BN_DIGITS))
        action = GROUP_WORDS.get(mt[1].lower().lstrip("/")) if mt else None
        if not action or not can_mod_chat(uid, st["chat_id"]):
            await m.answer("❌ যেমন: <code>ban 123456 2d</code>")
            return True
        STATE.pop(uid)
        await m.answer(await mod_action(st["chat_id"], action, int(mt[2]), parse_duration(mt[3])[0]))
        return True
    if act == "bc":
        STATE[uid] = {"act": "bc_ok", "target": st["target"], "src": (m.chat.id, m.message_id)}
        await m.answer(card("📢 নিশ্চিত করুন", f"👆 <b>{st['target']}</b> টার্গেটে পাঠাবেন?"),
                       reply_markup=kb([[("✅ পাঠান", "p:bcgo"), ("❌ বাতিল", "p:home")]]))
        return True
    if act in ("ban", "unban", "prem_add", "prem_rm", "uinfo"):
        parts = text.split(maxsplit=2)
        back = kb([[("⬅️ ইউজার", "p:users")]])
        if not parts or not parts[0].isdigit():
            await m.answer("❌ সঠিক ID দিন।", reply_markup=back)
            return True
        t = int(parts[0])
        num = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else None
        if act == "prem_add" and not num:
            await m.answer("❌ দিন সংখ্যা দিন: <code>123456 30</code>")
            return True
        STATE.pop(uid)
        if act == "uinfo":
            res = user_info_text(t)
        else:
            res = await execute_action(uid, act, {"user_id": t, "days": num,
                                                  "minutes": num if num is not None else Si("ban_minutes"),
                                                  "reason": parts[2] if len(parts) > 2 else "অ্যাডমিন কর্তৃক"})
        await m.answer(res, reply_markup=back)
        return True
    if act == "addch":
        fc = getattr(m.forward_origin, "chat", None) or getattr(m.forward_origin, "sender_chat", None)
        ref = fc.id if fc else None
        if ref is None and text:
            ref = int(text) if re.fullmatch(r"-?\d+", text) else re.sub(r"^(https?://)?t\.me/", "@", text)
        if ref is None:
            await m.answer("❌ @username/ID পাঠান বা ফরওয়ার্ড করুন।")
            return True
        STATE.pop(uid)
        try:
            rid, title = await add_channel(uid, ref)
            await m.answer(card("✅ চ্যানেল যোগ হয়েছে", f"📡 {esc(title)}"),
                           reply_markup=kb([[("⚙️ সেটিং", f"p:cd:{rid}")]]))
        except Exception as e:
            await m.answer(f"❌ যোগ করা যায়নি: {esc(str(e)[:200])}")
        return True
    if act == "addadmin":
        fu = getattr(m.forward_origin, "sender_user", None)
        if not fu and not text.isdigit():
            await m.answer("❌ সঠিক ID দিন বা মেসেজ ফরওয়ার্ড করুন।")
            return True
        t = fu.id if fu else int(text)
        STATE.pop(uid)
        ex("INSERT OR IGNORE INTO admins(id,added_by,ts) VALUES(?,?,?)", (t, uid, now()))
        ensure_user(t)
        await m.answer(card("✅ অ্যাডমিন যোগ হয়েছে", f"🆔 <code>{t}</code>"),
                       reply_markup=kb([[("🛡 পারমিশন", f"p:ad:{t}")]]))
        await retry(bot.send_message, t, "🛡 আপনি এখন অ্যাডমিন।", reply_markup=main_kb(t))
        return True
    if act == "newcoupon":
        try:
            ps = text.split()
            code, days, uses = ps[0].upper()[:40], int(ps[1]), int(ps[2])
            exp = now() + int(ps[3]) * 86400 if len(ps) > 3 else 0
        except Exception:
            await m.answer("❌ ফরম্যাট: <code>কোড দিন সংখ্যা [মেয়াদ-দিন]</code>")
            return True
        STATE.pop(uid)
        ex("INSERT OR REPLACE INTO coupons(code,days,max_uses,used,expires) VALUES(?,?,?,0,?)", (code, days, uses, exp))
        await m.answer(card("✅ কুপন তৈরি", f"🎟 <code>{esc(code)}</code>"), reply_markup=kb([[("🎟 কুপন", "p:cp")]]))
        return True
    if act == "setval":
        k = st["key"]
        val = "" if text == "-" else text
        if SETTING_INFO[k][1] == "num" and not val.isdigit():
            await m.answer("❌ সংখ্যা দিন।")
            return True
        STATE.pop(uid)
        setS(k, val)
        await m.answer("✅ সেভ হয়েছে।", reply_markup=kb([[("⚙️ সেটিংস", "p:set")]]))
        return True
    if act == "ap_time":
        mt = re.fullmatch(r"([01]?\d|2[0-3]):([0-5]\d)", text.translate(BN_DIGITS))
        if not mt:
            await m.answer("❌ যেমন: <code>18:30</code>")
            return True
        hhmm = f"{int(mt[1]):02d}:{mt[2]}"
        STATE[uid] = {"act": "ap_rep", "ch": st["ch"], "hhmm": hhmm}
        await m.answer(card("🔁 কতবার?", f"🕒 <b>{hhmm}</b>"),
                       reply_markup=kb([[("📆 প্রতিদিন", "p:aprep:d"), ("1️⃣ একবার", "p:aprep:o")]]))
        return True
    if act == "ap_content":
        STATE[uid] = {**st, "act": "ap_code", "src": (m.chat.id, m.message_id)}
        await m.answer("📎 ফাইল বাটন চাইলে ফাইল-লিংক/কোড পাঠান।",
                       reply_markup=kb([[("⏭ বাটন ছাড়া", "p:apskip")], [("❌ বাতিল", "p:home")]]))
        return True
    if act == "ap_code":
        code = text.split("f_")[-1].strip()
        if not q1("SELECT 1 FROM files WHERE code=?", (code,)):
            await m.answer("❌ এই কোডের ফাইল নেই।")
            return True
        STATE.pop(uid)
        await m.answer(save_schedule(uid, st, code), reply_markup=kb([[("⏰ অটো-পোস্ট", "p:ap")]]))
        return True
    return False


@dp.callback_query(F.data.startswith("pk:"))
async def pick_cb(cb: CallbackQuery):
    _, act, tok = cb.data.split(":")
    item = PICK.get(tok)
    if not item or item[0].from_user.id != cb.from_user.id:
        return await cb.answer("⌛ আবার পাঠান।", show_alert=True)
    PICK.pop(tok)
    await retry(cb.message.delete)
    if act == "link":
        LAST_MEDIA.pop(cb.from_user.id, None)
        return await handle_upload(item[0])
    await ai_handle(item[0])


# ───────────────────────── GENERIC ─────────────────────────
@dp.message(F.chat.type == ChatType.PRIVATE)
async def generic(m: Message):
    if not m.from_user:
        return
    uid = m.from_user.id
    if m.text and m.text.startswith("/"):
        return
    if is_owner(uid) and m.document and (m.caption or "").strip().lower() == "restore":
        return await restore_backup(m)
    if uid in STATE and await handle_state(m):
        return
    links = extract_links(m.text) if m.text else []
    if links and is_admin(uid) and has_perm(uid, "upload"):
        return await handle_links(m, links)
    if is_admin(uid) and has_perm(uid, "upload") and not m.voice and media_info(m):
        if uid in BATCH:
            return await handle_upload(m)
        if is_owner(uid):
            LAST_MEDIA[uid] = (m, time.time())
            if m.photo and m.caption:
                return await ai_handle(m)      # ক্যাপশনের নির্দেশ অনুযায়ী কাজ
        tok = rand_code(8)
        PICK[tok] = (m, time.time())
        rows = [[("🔗 লিংক বানাও", f"pk:link:{tok}")], [("🔍 বিশ্লেষণ করো", f"pk:ai:{tok}")]]
        hint = "\n\nঅথবা লিখে বলুন এটা দিয়ে কী করব।" if is_owner(uid) else ""
        return await m.reply("এটা দিয়ে কী করব?" + hint, reply_markup=kb(rows))
    if not (m.text or m.caption or media_info(m)):
        return
    if await quick_reply(m):
        return
    await ai_handle(m)


# ───────────────────────── MAIN ─────────────────────────
async def main():
    global ME
    runner = await start_web()          # Render যেন আগে পোর্ট পায়
    ME = await bot.get_me()
    await restore_on_start()
    await seed_channels()
    log.info("✅ Bot started as @%s | DB: %s", ME.username, DB_PATH)
    await retry(bot.delete_webhook)
    await retry(bot.set_my_commands, [BotCommand(command="start", description="🏠 মেনু খুলুন")])
    tasks = [asyncio.create_task(x()) for x in (delete_loop, scheduler_loop, model_loop, backup_loop)]
    try:
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        for t in tasks:
            t.cancel()
        try:
            await auto_backup_once()          # বন্ধ হওয়ার আগে শেষ ব্যাকআপ
        except Exception as e:
            log.warning("final backup: %s", e)
        if runner:
            await runner.cleanup()
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
