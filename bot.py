import os
import re
import html
import logging
import sqlite3
from datetime import datetime, timezone, date

from telegram import (
    Update, InlineKeyboardButton, InlineKeyboardMarkup,
    ReplyKeyboardMarkup, KeyboardButton
)
from telegram.constants import ParseMode
from telegram.ext import (
    Application, CommandHandler, CallbackQueryHandler,
    MessageHandler, ContextTypes, filters
)

# ======================== CONFIG ========================
BOT_TOKEN = os.getenv("BOT_TOKEN", "PASTE_BOT_TOKEN_HERE")
ADMIN_IDS_RAW = os.getenv("9260949324", "7431977992")
DB_PATH = os.getenv("DB_PATH", "file_store.db")
SUPPORT_USERNAME = os.getenv("@H4XLEON", "@italyalachodhary")
REFERRAL_REWARD_DEFAULT = int(os.getenv("REFERRAL_REWARD", "5"))
DAILY_BONUS = int(os.getenv("DAILY_BONUS", "15"))
PAGE_SIZE = 8

logging.basicConfig(
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    level=logging.INFO
)
log = logging.getLogger("file-store")


def parse_ids(raw):
    return {int(x.strip()) for x in raw.split(",") if x.strip().isdigit()}


BOOTSTRAP_ADMINS = parse_ids(ADMIN_IDS_RAW)


def db():
    con = sqlite3.connect(DB_PATH, timeout=30)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    return con


def stamp():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def init_db():
    with db() as con:
        con.executescript("""
        CREATE TABLE IF NOT EXISTS users(
            user_id INTEGER PRIMARY KEY, first_name TEXT DEFAULT '',
            username TEXT DEFAULT '', joined_at TEXT NOT NULL,
            credits INTEGER NOT NULL DEFAULT 0, banned INTEGER NOT NULL DEFAULT 0,
            referred_by INTEGER
        );
        CREATE TABLE IF NOT EXISTS admins(
            user_id INTEGER PRIMARY KEY, added_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS files(
            id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL,
            description TEXT DEFAULT '', price INTEGER NOT NULL DEFAULT 0,
            file_id TEXT NOT NULL, file_type TEXT NOT NULL,
            file_name TEXT DEFAULT '', file_size INTEGER DEFAULT 0,
            added_by INTEGER NOT NULL, added_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS orders(
            id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL,
            file_id INTEGER, file_title TEXT NOT NULL,
            credits_charged INTEGER NOT NULL DEFAULT 0,
            status TEXT NOT NULL, created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS referrals(
            id INTEGER PRIMARY KEY AUTOINCREMENT, referrer_id INTEGER NOT NULL,
            referred_id INTEGER NOT NULL UNIQUE, reward INTEGER NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS bonus_claims(
            user_id INTEGER NOT NULL, claim_date TEXT NOT NULL,
            credits INTEGER NOT NULL, PRIMARY KEY(user_id, claim_date)
        );
        CREATE TABLE IF NOT EXISTS settings(
            key TEXT PRIMARY KEY, value TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS force_channels(
            channel TEXT PRIMARY KEY
        );
        CREATE TABLE IF NOT EXISTS credit_log(
            id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL,
            amount INTEGER NOT NULL, reason TEXT NOT NULL, created_at TEXT NOT NULL
        );
        """)
        for aid in BOOTSTRAP_ADMINS:
            con.execute(
                "INSERT OR IGNORE INTO admins(user_id,added_at) VALUES(?,?)",
                (aid, stamp())
            )
        defaults = {
            "bot_enabled": "1",
            "referral_reward": str(REFERRAL_REWARD_DEFAULT),
            "support_username": SUPPORT_USERNAME,
            "daily_bonus": str(DAILY_BONUS),
        }
        for key, value in defaults.items():
            con.execute("INSERT OR IGNORE INTO settings(key,value) VALUES(?,?)", (key, value))


def setting(key, default=""):
    with db() as con:
        row = con.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return row["value"] if row else default


def set_setting(key, value):
    with db() as con:
        con.execute(
            "INSERT INTO settings(key,value) VALUES(?,?) "
            "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, str(value))
        )


def is_admin(uid):
    with db() as con:
        return con.execute("SELECT 1 FROM admins WHERE user_id=?", (uid,)).fetchone() is not None


def is_banned(uid):
    with db() as con:
        row = con.execute("SELECT banned FROM users WHERE user_id=?", (uid,)).fetchone()
    return bool(row and row["banned"])


def esc(value):
    return html.escape(str(value or ""))


def user_keyboard(uid):
    rows = [
        [KeyboardButton("📁 Browse Files"), KeyboardButton("🔎 Search Files")],
        [KeyboardButton("👤 My Profile"), KeyboardButton("🎁 Refer & Earn")],
        [KeyboardButton("🎉 Bonus"), KeyboardButton("👛 Wallet")],
        [KeyboardButton("📜 My History"), KeyboardButton("🧾 My Orders")],
        [KeyboardButton("📊 Store Stats")],
        [KeyboardButton("📞 Support"), KeyboardButton("ℹ️ Help")],
    ]
    if is_admin(uid):
        rows.append([KeyboardButton("🛠 Admin Panel")])
    return ReplyKeyboardMarkup(rows, resize_keyboard=True)


def admin_markup():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("➕ Add Tools", callback_data="adm:add"),
         InlineKeyboardButton("🗑 Delete Tools", callback_data="adm:delete")],
        [InlineKeyboardButton("✏️ Edit Tools", callback_data="adm:edit"),
         InlineKeyboardButton("🧰 Manage Tools", callback_data="adm:manage")],
        [InlineKeyboardButton("👥 All Users", callback_data="adm:users"),
         InlineKeyboardButton("🚫 Ban Users", callback_data="adm:ban")],
        [InlineKeyboardButton("🔓 Unban Users", callback_data="adm:unban"),
         InlineKeyboardButton("👮 Add Admin", callback_data="adm:addadmin")],
        [InlineKeyboardButton("➖ Remove Admin", callback_data="adm:removeadmin"),
         InlineKeyboardButton("📊 Statistics", callback_data="adm:stats")],
        [InlineKeyboardButton("📢 Broadcast", callback_data="adm:broadcast"),
         InlineKeyboardButton("📡 Force Join", callback_data="adm:force")],
        [InlineKeyboardButton("🟢 Bot ON", callback_data="adm:boton"),
         InlineKeyboardButton("🔴 Bot OFF", callback_data="adm:botoff")],
        [InlineKeyboardButton("💳 Add Credits", callback_data="adm:addcredits"),
         InlineKeyboardButton("➖ Deduct Credits", callback_data="adm:deduct")],
        [InlineKeyboardButton("🎁 Set Referral Reward", callback_data="adm:reward")],
        [InlineKeyboardButton("📞 Set Support Username", callback_data="adm:support")],
        [InlineKeyboardButton("🧾 Recent Orders", callback_data="adm:orders")],
    ])


async def save_user(update):
    u = update.effective_user
    with db() as con:
        con.execute("""
        INSERT INTO users(user_id,first_name,username,joined_at)
        VALUES(?,?,?,?)
        ON CONFLICT(user_id) DO UPDATE SET
        first_name=excluded.first_name, username=excluded.username
        """, (u.id, u.first_name or "", u.username or "", stamp()))


async def admin_notify(context, text):
    with db() as con:
        ids = [r["user_id"] for r in con.execute("SELECT user_id FROM admins")]
    for aid in ids:
        try:
            await context.bot.send_message(aid, text, parse_mode=ParseMode.HTML)
        except Exception as e:
            log.warning("Admin notification failed for %s: %s", aid, e)


async def check_force_join(user_id, context):
    with db() as con:
        channels = [r["channel"] for r in con.execute("SELECT channel FROM force_channels")]
    missing = []
    for channel in channels:
        try:
            member = await context.bot.get_chat_member(channel, user_id)
            if member.status in ("left", "kicked"):
                missing.append(channel)
        except Exception:
            # If bot cannot inspect a channel, do not silently bypass it.
            missing.append(channel)
    return missing


async def gate(update, context):
    uid = update.effective_user.id
    if is_banned(uid) and not is_admin(uid):
        await update.effective_message.reply_text("🚫 Aapka access admin ne disable kiya hai.")
        return False
    if setting("bot_enabled", "1") != "1" and not is_admin(uid):
        await update.effective_message.reply_text("🔴 Bot abhi maintenance mode mein hai. Baad mein try karein.")
        return False
    if not is_admin(uid):
        missing = await check_force_join(uid, context)
        if missing:
            buttons = [[InlineKeyboardButton("📢 " + c, url="https://t.me/" + c.lstrip("@"))]
                       for c in missing if c.startswith("@")]
            buttons.append([InlineKeyboardButton("✅ Joined — Check Again", callback_data="checkjoin")])
            await update.effective_message.reply_text(
                "📡 Bot use karne ke liye pehle required channel join karo.",
                reply_markup=InlineKeyboardMarkup(buttons)
            )
            return False
    return True


def media_info(msg):
    if msg.document:
        m = msg.document
        return m.file_id, "document", m.file_name or "file", m.file_size or 0
    if msg.photo:
        m = msg.photo[-1]
        return m.file_id, "photo", "photo.jpg", m.file_size or 0
    if msg.video:
        m = msg.video
        return m.file_id, "video", m.file_name or "video", m.file_size or 0
    if msg.audio:
        m = msg.audio
        return m.file_id, "audio", m.file_name or "audio", m.file_size or 0
    if msg.animation:
        m = msg.animation
        return m.file_id, "animation", m.file_name or "animation", m.file_size or 0
    if msg.voice:
        m = msg.voice
        return m.file_id, "voice", "voice.ogg", m.file_size or 0
    return None


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await save_user(update)
    u = update.effective_user
    if context.args and context.args[0].startswith("ref"):
        raw = context.args[0][3:]
        if raw.isdigit() and int(raw) != u.id:
            referrer = int(raw)
            with db() as con:
                exists = con.execute("SELECT 1 FROM referrals WHERE referred_id=?", (u.id,)).fetchone()
                valid = con.execute("SELECT 1 FROM users WHERE user_id=?", (referrer,)).fetchone()
                if not exists and valid:
                    reward = int(setting("referral_reward", str(REFERRAL_REWARD_DEFAULT)))
                    con.execute("INSERT INTO referrals(referrer_id,referred_id,reward,created_at) VALUES(?,?,?,?)",
                                (referrer, u.id, reward, stamp()))
                    con.execute("UPDATE users SET credits=credits+? WHERE user_id=?", (reward, referrer))
                    con.execute("INSERT INTO credit_log(user_id,amount,reason,created_at) VALUES(?,?,?,?)",
                                (referrer, reward, "Referral reward", stamp()))
                    await admin_notify(context, f"🎁 Referral: <code>{referrer}</code> invited <code>{u.id}</code> (+{reward} credits)")
    name = esc(u.first_name or "there")
    msg = (
        f"👋 Welcome to the File Store, <b>{name}</b>!\n\n"
        "📁 Browse Files — available tools dekho.\n"
        "🔎 Search Files — naam se search karo.\n"
        "👤 My Profile — account details.\n"
        "🎁 Refer & Earn — friends invite karo.\n"
        "🎉 Bonus — daily bonus claim karo.\n"
        "👛 Wallet — credits balance.\n"
        "📜 My History — activity history.\n"
        "🧾 My Orders — order details.\n"
        "📞 Support — owner se contact.\n"
        "ℹ️ Help — bot guide."
    )
    await update.message.reply_text(msg, parse_mode=ParseMode.HTML, reply_markup=user_keyboard(u.id))


async def help_command(update, context):
    if not await gate(update, context):
        return
    await update.effective_message.reply_text(
        "ℹ️ <b>HELP</b>\n\n"
        "• /start — main menu\n• /files — browse tools\n"
        "• /search keyword — search tools\n• /profile — profile\n"
        "• /orders — your orders\n• /admin — admin panel (admins only)\n\n"
        "Tool par tap karoge to file deliver hogi aur order history save hogi.",
        parse_mode=ParseMode.HTML, reply_markup=user_keyboard(update.effective_user.id)
    )


async def show_files(message, page=0, keyword=None, edit=False):
    offset = page * PAGE_SIZE
    with db() as con:
        if keyword:
            where = "WHERE title LIKE ? OR description LIKE ? OR file_name LIKE ?"
            args = (f"%{keyword}%",) * 3
            total = con.execute(f"SELECT COUNT(*) FROM files {where}", args).fetchone()[0]
            rows = con.execute(f"SELECT id,title,price FROM files {where} ORDER BY id DESC LIMIT ? OFFSET ?",
                               args + (PAGE_SIZE, offset)).fetchall()
        else:
            total = con.execute("SELECT COUNT(*) FROM files").fetchone()[0]
            rows = con.execute("SELECT id,title,price FROM files ORDER BY id DESC LIMIT ? OFFSET ?",
                               (PAGE_SIZE, offset)).fetchall()
    if not rows:
        text = "📭 Store abhi empty hai." if total == 0 else "Is page par tools nahi hain."
        if edit:
            await message.edit_text(text)
        else:
            await message.reply_text(text)
        return
    buttons = [[InlineKeyboardButton(
        f"📦 {r['title'][:32]} · {'Free' if r['price']==0 else str(r['price'])+' cr'}",
        callback_data=f"file:{r['id']}"
    )] for r in rows]
    nav = []
    if page:
        nav.append(InlineKeyboardButton("⬅️ Previous", callback_data=f"pg:{page-1}"))
    if (page + 1) * PAGE_SIZE < total:
        nav.append(InlineKeyboardButton("Next ➡️", callback_data=f"pg:{page+1}"))
    if nav:
        buttons.append(nav)
    title = "🔎 <b>SEARCH RESULTS</b>" if keyword else "📁 <b>BROWSE TOOLS</b>"
    text = f"{title}\nTotal tools: {total}\n\nTool select karo:"
    markup = InlineKeyboardMarkup(buttons)
    if edit:
        await message.edit_text(text, reply_markup=markup, parse_mode=ParseMode.HTML)
    else:
        await message.reply_text(text, reply_markup=markup, parse_mode=ParseMode.HTML)


async def deliver_file(message, row):
    caption = f"📦 {esc(row['title'])}"
    if row["description"]:
        caption += f"\n\n📝 {esc(row['description'])}"
    kind = row["file_type"]
    fid = row["file_id"]
    if kind == "document":
        await message.reply_document(fid, caption=caption, parse_mode=ParseMode.HTML)
    elif kind == "photo":
        await message.reply_photo(fid, caption=caption, parse_mode=ParseMode.HTML)
    elif kind == "video":
        await message.reply_video(fid, caption=caption, parse_mode=ParseMode.HTML)
    elif kind == "audio":
        await message.reply_audio(fid, caption=caption, parse_mode=ParseMode.HTML)
    elif kind == "animation":
        await message.reply_animation(fid, caption=caption, parse_mode=ParseMode.HTML)
    elif kind == "voice":
        await message.reply_voice(fid, caption=caption, parse_mode=ParseMode.HTML)
    else:
        raise ValueError("Unsupported file type")


async def add_order(user, row, context):
    with db() as con:
        cur = con.execute(
            "INSERT INTO orders(user_id,file_id,file_title,credits_charged,status,created_at) VALUES(?,?,?,?,?,?)",
            (user.id, row["id"], row["title"], row["price"], "delivered", stamp())
        )
        oid = cur.lastrowid
    uname = "@" + user.username if user.username else "No username"
    await admin_notify(context,
        "🧾 <b>NEW ORDER / DOWNLOAD</b>\n"
        f"Order: <code>#{oid}</code>\nUser: {esc(user.first_name)} ({esc(uname)})\n"
        f"User ID: <code>{user.id}</code>\nTool: <b>{esc(row['title'])}</b>\n"
        f"Tool ID: <code>{row['id']}</code>\nCredits: {row['price']}\nStatus: ✅ Delivered\n"
        f"Time: {stamp()}")


async def profile(update, context):
    u = update.effective_user
    with db() as con:
        r = con.execute("SELECT * FROM users WHERE user_id=?", (u.id,)).fetchone()
        orders_n = con.execute("SELECT COUNT(*) FROM orders WHERE user_id=?", (u.id,)).fetchone()[0]
        refs = con.execute("SELECT COUNT(*) FROM referrals WHERE referrer_id=?", (u.id,)).fetchone()[0]
    await update.effective_message.reply_text(
        "👤 <b>MY PROFILE</b>\n\n"
        f"Name: {esc(u.first_name)}\nUsername: @{esc(u.username or '-')}\n"
        f"User ID: <code>{u.id}</code>\nWallet: <b>{r['credits'] if r else 0}</b> credits\n"
        f"Orders: {orders_n}\nReferrals: {refs}\nJoined: {r['joined_at'][:10] if r else '-'}",
        parse_mode=ParseMode.HTML)


async def wallet(update, context):
    with db() as con:
        r = con.execute("SELECT credits FROM users WHERE user_id=?", (update.effective_user.id,)).fetchone()
    await update.effective_message.reply_text(
        f"👛 Wallet balance: <b>{r['credits'] if r else 0} credits</b>",
        parse_mode=ParseMode.HTML)


async def refer(update, context):
    u = update.effective_user
    me = await context.bot.get_me()
    with db() as con:
        count = con.execute("SELECT COUNT(*) FROM referrals WHERE referrer_id=?", (u.id,)).fetchone()[0]
    link = f"https://t.me/{me.username}?start=ref{u.id}"
    reward = setting("referral_reward", str(REFERRAL_REWARD_DEFAULT))
    await update.effective_message.reply_text(
        "🎁 <b>REFER &amp; EARN</b>\n\n"
        f"Your link:\n<code>{link}</code>\n\n"
        f"Successful referrals: {count}\nReward per referral: {reward} credits",
        parse_mode=ParseMode.HTML)


async def bonus(update, context):
    uid = update.effective_user.id
    amount = int(setting("daily_bonus", str(DAILY_BONUS)))
    if amount <= 0:
        await update.effective_message.reply_text("🎉 Daily bonus abhi admin ne enable nahi kiya.")
        return
    today = date.today().isoformat()
    try:
        with db() as con:
            con.execute("INSERT INTO bonus_claims(user_id,claim_date,credits) VALUES(?,?,?)", (uid, today, amount))
            con.execute("UPDATE users SET credits=credits+? WHERE user_id=?", (amount, uid))
            con.execute("INSERT INTO credit_log(user_id,amount,reason,created_at) VALUES(?,?,?,?)",
                        (uid, amount, "Daily bonus", stamp()))
    except sqlite3.IntegrityError:
        await update.effective_message.reply_text("⏳ Aaj ka bonus pehle hi claim kar chuke ho.")
        return
    await update.effective_message.reply_text(f"🎉 Bonus claimed: +{amount} credits!")


async def history(update, context):
    uid = update.effective_user.id
    with db() as con:
        orders = con.execute("SELECT * FROM orders WHERE user_id=? ORDER BY id DESC LIMIT 30", (uid,)).fetchall()
        credits = con.execute("SELECT * FROM credit_log WHERE user_id=? ORDER BY id DESC LIMIT 20", (uid,)).fetchall()
    lines = ["📜 <b>MY HISTORY</b>", "\n<b>🧾 Orders / Downloads</b>"]
    lines += [f"• #{r['id']} {esc(r['file_title'])} — {esc(r['status'])} ({r['created_at'][:10]})" for r in orders] or ["• No orders yet."]
    lines.append("\n<b>💳 Credit activity</b>")
    lines += [f"• {r['amount']:+d} — {esc(r['reason'])} ({r['created_at'][:10]})" for r in credits] or ["• No credit activity."]
    await update.effective_message.reply_text("\n".join(lines), parse_mode=ParseMode.HTML)


async def orders_command(update, context):
    uid = update.effective_user.id
    with db() as con:
        rows = con.execute("SELECT * FROM orders WHERE user_id=? ORDER BY id DESC LIMIT 30", (uid,)).fetchall()
    if not rows:
        await update.effective_message.reply_text("🧾 Abhi koi order nahi hai.")
        return
    lines = ["🧾 <b>MY ORDERS</b>"]
    for r in rows:
        lines.append(f"\n<b>Order #{r['id']}</b>\n{esc(r['file_title'])}\nStatus: {esc(r['status'])}\nDate: {r['created_at'][:10]}\nCredits: {r['credits_charged']}")
    await u
