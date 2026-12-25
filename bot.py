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
    await update.effective_message.reply_text("\n".join(lines), parse_mode=ParseMode.HTML)


async def support(update, context):
    username = setting("support_username", SUPPORT_USERNAME).strip()
    url = username if username.startswith("https://t.me/") else "https://t.me/" + username.lstrip("@")
    await update.effective_message.reply_text(
        "📞 <b>SUPPORT</b>\nSupport team se contact karne ke liye button tap karo.",
        parse_mode=ParseMode.HTML,
        reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("💬 Contact Support", url=url)]])
    )


async def admin_command(update, context):
    if not is_admin(update.effective_user.id):
        await update.effective_message.reply_text("⛔ Admin only.")
        return
    await update.effective_message.reply_text("🛠 <b>ADMIN CONTROL PANEL</b>", parse_mode=ParseMode.HTML, reply_markup=admin_markup())


async def admin_stats(message):
    with db() as con:
        users = con.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        banned = con.execute("SELECT COUNT(*) FROM users WHERE banned=1").fetchone()[0]
        files = con.execute("SELECT COUNT(*) FROM files").fetchone()[0]
        orders_n = con.execute("SELECT COUNT(*) FROM orders").fetchone()[0]
        revenue = con.execute("SELECT COALESCE(SUM(credits_charged),0) FROM orders").fetchone()[0]
    await message.reply_text(
        f"📊 <b>STATISTICS</b>\n\n👥 Users: {users}\n🚫 Banned: {banned}\n"
        f"📁 Tools: {files}\n🧾 Orders: {orders_n}\n💳 Credits collected: {revenue}",
        parse_mode=ParseMode.HTML)


async def begin_admin_state(q, context, state, prompt):
    context.user_data["admin_state"] = state
    await q.message.reply_text(prompt)


async def admin_callback(q, context, action):
    uid = q.from_user.id
    if not is_admin(uid):
        await q.answer("Admin only.", show_alert=True)
        return
    if action == "add":
        await begin_admin_state(q, context, "add_title", "➕ Send tool title:")
    elif action == "delete":
        await begin_admin_state(q, context, "delete_id", "🗑 Send Tool ID to delete:")
    elif action == "edit":
        await begin_admin_state(q, context, "edit_id", "✏️ Send Tool ID to edit:")
    elif action == "manage":
        await q.message.reply_text("🧰 <b>MANAGE TOOLS</b>", parse_mode=ParseMode.HTML)
        await show_files(q.message)
    elif action == "users":
        with db() as con:
            rows = con.execute("SELECT user_id,first_name,username,banned,credits FROM users ORDER BY joined_at DESC LIMIT 50").fetchall()
        lines = ["👥 <b>RECENT USERS (max 50)</b>"]
        for r in rows:
            lines.append(f"\n{esc(r['first_name'])} | <code>{r['user_id']}</code> | {'🚫' if r['banned'] else '✅'} | {r['credits']} cr")
        await q.message.reply_text("\n".join(lines), parse_mode=ParseMode.HTML)
    elif action in ("ban", "unban", "addadmin", "removeadmin", "addcredits", "deduct"):
        prompts = {
            "ban": ("ban_user", "🚫 Send user Telegram ID to ban:"),
            "unban": ("unban_user", "🔓 Send user Telegram ID to unban:"),
            "addadmin": ("add_admin", "👮 Send numeric Telegram ID to add as admin:"),
            "removeadmin": ("remove_admin", "➖ Send admin Telegram ID to remove:"),
            "addcredits": ("add_credits", "💳 Send: USER_ID AMOUNT\nExample: 123456789 50"),
            "deduct": ("deduct_credits", "➖ Send: USER_ID AMOUNT\nExample: 123456789 20"),
        }
        state, prompt = prompts[action]
        await begin_admin_state(q, context, state, prompt)
    elif action == "stats":
        await admin_stats(q.message)
    elif action == "broadcast":
        await begin_admin_state(q, context, "broadcast", "📢 Send the text or media message to broadcast to all users:")
    elif action == "force":
        with db() as con:
            channels = [r["channel"] for r in con.execute("SELECT channel FROM force_channels")]
        listing = "\n".join(channels) if channels else "No channels set."
        await q.message.reply_text(
            f"📡 <b>FORCE JOIN</b> (maximum 10)\nCurrent channels:\n{esc(listing)}\n\n"
            "Use /addchannel @channelusername or /removechannel @channelusername",
            parse_mode=ParseMode.HTML)
    elif action == "boton":
        set_setting("bot_enabled", "1")
        await q.message.reply_text("🟢 Bot is ON.")
    elif action == "botoff":
        set_setting("bot_enabled", "0")
        await q.message.reply_text("🔴 Bot is OFF for users. Admin controls remain available.")
    elif action == "reward":
        await begin_admin_state(q, context, "set_reward", "🎁 Send new referral reward amount (credits):")
    elif action == "support":
        await begin_admin_state(q, context, "set_support", "📞 Send support username, e.g. @YourSupport:")
    elif action == "orders":
        with db() as con:
            rows = con.execute("SELECT * FROM orders ORDER BY id DESC LIMIT 20").fetchall()
        if not rows:
            await q.message.reply_text("🧾 No orders yet.")
        else:
            lines = ["🧾 <b>RECENT ORDERS</b>"]
            for r in rows:
                lines.append(f"\n#{r['id']} | User <code>{r['user_id']}</code>\n{esc(r['file_title'])} | {esc(r['status'])} | {r['credits_charged']} cr")
            await q.message.reply_text("\n".join(lines), parse_mode=ParseMode.HTML)


async def handle_admin_text(update, context):
    state = context.user_data.get("admin_state")
    if not state:
        return False
    uid = update.effective_user.id
    if not is_admin(uid):
        context.user_data.pop("admin_state", None)
        await update.message.reply_text("⛔ Admin only.")
        return True
    text = (update.message.text or "").strip()

    if state == "add_title":
        context.user_data["new_tool_title"] = text[:150]
        context.user_data["admin_state"] = "add_description"
        await update.message.reply_text("📝 Send tool description (or send - to skip):")
    elif state == "add_description":
        context.user_data["new_tool_description"] = "" if text == "-" else text[:1000]
        context.user_data["admin_state"] = "add_price"
        await update.message.reply_text("💳 Send tool price in credits (0 = free):")
    elif state == "add_price":
        if not text.isdigit():
            await update.message.reply_text("Price number mein bhejo, e.g. 0 or 25.")
            return True
        context.user_data["new_tool_price"] = int(text)
        context.user_data["admin_state"] = "add_media"
        await update.message.reply_text("📤 Ab document/photo/video/audio file direct yahan upload karo.")
    elif state == "delete_id":
        if not text.isdigit():
            await update.message.reply_text("Tool ID number mein bhejo.")
            return True
        with db() as con:
            cur = con.execute("DELETE FROM files WHERE id=?", (int(text),))
        await update.message.reply_text("✅ Tool deleted." if cur.rowcount else "❌ Tool ID nahi mili.")
        context.user_data.pop("admin_state", None)
    elif state == "edit_id":
        if not text.isdigit():
            await update.message.reply_text("Tool ID number mein bhejo.")
            return True
        with db() as con:
            row = con.execute("SELECT * FROM files WHERE id=?", (int(text),)).fetchone()
        if not row:
            await update.message.reply_text("❌ Tool ID nahi mili.")
            context.user_data.pop("admin_state", None)
            return True
        context.user_data["edit_tool_id"] = int(text)
        context.user_data["admin_state"] = "edit_title"
        await update.message.reply_text(f"Current title: {row['title']}\nNew title bhejo:")
    elif state == "edit_title":
        context.user_data["edit_title"] = text[:150]
        context.user_data["admin_state"] = "edit_description"
        await update.message.reply_text("New description bhejo (- = no description):")
    elif state == "edit_description":
        context.user_data["edit_description"] = "" if text == "-" else text[:1000]
        context.user_data["admin_state"] = "edit_price"
        await update.message.reply_text("New price credits mein bhejo (0 = free):")
    elif state == "edit_price":
        if not text.isdigit():
            await update.message.reply_text("Price number mein bhejo.")
            return True
        with db() as con:
            con.execute("UPDATE files SET title=?,description=?,price=? WHERE id=?",
                        (context.user_data["edit_title"], context.user_data["edit_description"],
                         int(text), context.user_data["edit_tool_id"]))
        context.user_data.pop("admin_state", None)
        await update.message.reply_text("✅ Tool details updated.")
    elif state in ("ban_user", "unban_user", "add_admin", "remove_admin"):
        if not text.isdigit():
            await update.message.reply_text("Numeric Telegram ID bhejo.")
            return True
        target = int(text)
        with db() as con:
            if state == "ban_user":
                con.execute("UPDATE users SET banned=1 WHERE user_id=?", (target,))
                result = "🚫 User banned (agar user registered hai)."
            elif state == "unban_user":
                con.execute("UPDATE users SET banned=0 WHERE user_id=?", (target,))
                result = "🔓 User unbanned."
            elif state == "add_admin":
                con.execute("INSERT OR IGNORE INTO admins(user_id,added_at) VALUES(?,?)", (target, stamp()))
                result = "👮 Admin added."
            else:
                if target in BOOTSTRAP_ADMINS:
                    result = "⚠️ Ye ADMIN_IDS se bootstrap admin hai; environment variable se remove karo."
                else:
                    con.execute("DELETE FROM admins WHERE user_id=?", (target,))
                    result = "➖ Admin removed."
        context.user_data.pop("admin_state", None)
        await update.message.reply_text(result)
    elif state in ("add_credits", "deduct_credits"):
        parts = text.split()
        if len(parts) != 2 or not all(x.isdigit() for x in parts):
            await update.message.reply_text("Format: USER_ID AMOUNT (dono number hone chahiye).")
            return True
        target, amount = map(int, parts)
        if amount <= 0:
            await update.message.reply_text("Amount 0 se bada hona chahiye.")
            return True
        delta = amount if state == "add_credits" else -amount
        with db() as con:
            exists = con.execute("SELECT 1 FROM users WHERE user_id=?", (target,)).fetchone()
            if not exists:
                await update.message.reply_text("User database mein nahi mila.")
                return True
            if delta < 0:
                bal = con.execute("SELECT credits FROM users WHERE user_id=?", (target,)).fetchone()["credits"]
                if bal < amount:
                    await update.message.reply_text(f"User ke paas sirf {bal} credits hain.")
                    return True
            con.execute("UPDATE users SET credits=credits+? WHERE user_id=?", (delta, target))
            con.execute("INSERT INTO credit_log(user_id,amount,reason,created_at) VALUES(?,?,?,?)",
                        (target, delta, "Admin credit adjustment", stamp()))
        context.user_data.pop("admin_state", None)
        await update.message.reply_text(f"✅ Updated user {target}: {delta:+d} credits.")
        try:
            await context.bot.send_message(target, f"💳 Your wallet has been updated: {delta:+d} credits.")
        except Exception:
            pass
    elif state == "set_reward":
        if not text.isdigit():
            await update.message.reply_text("Reward number mein bhejo.")
            return True
        set_setting("referral_reward", int(text))
        context.user_data.pop("admin_state", None)
        await update.message.reply_text(f"🎁 Referral reward set to {text} credits.")
    elif state == "set_support":
        if not (text.startswith("@") or text.startswith("https://t.me/")):
            await update.message.reply_text("@username ya https://t.me/username bhejo.")
            return True
        set_setting("support_username", text)
        context.user_data.pop("admin_state", None)
        await update.message.reply_text("📞 Support username updated.")
    elif state == "broadcast":
        context.user_data.pop("admin_state", None)
        with db() as con:
            ids = [r["user_id"] for r in con.execute("SELECT user_id FROM users WHERE banned=0")]
        sent = failed = 0
        status = await update.message.reply_text("📢 Broadcast sending...")
        for target in ids:
            try:
                await context.bot.copy_message(target, update.effective_chat.id, update.message.message_id)
                sent += 1
            except Exception:
                failed += 1
        await status.edit_text(f"📢 Broadcast complete.\n✅ Sent: {sent}\n❌ Failed: {failed}")
    return True


async def upload_handler(update, context):
    uid = update.effective_user.id
    if not is_admin(uid):
        return
    state = context.user_data.get("admin_state")
    if state == "broadcast":
        context.user_data.pop("admin_state", None)
        with db() as con:
            targets = [r["user_id"] for r in con.execute("SELECT user_id FROM users WHERE banned=0")]
        sent = failed = 0
        status = await update.message.reply_text("📢 Media broadcast sending...")
        for target in targets:
            try:
                await context.bot.copy_message(
                    chat_id=target,
                    from_chat_id=update.effective_chat.id,
                    message_id=update.message.message_id
                )
                sent += 1
            except Exception:
                failed += 1
        await status.edit_text(f"📢 Media broadcast complete.\\n✅ Sent: {sent}\\n❌ Failed: {failed}")
        return
    if state != "add_media":
        await update.message.reply_text("ℹ️ File upload karne se pehle Admin Panel → Add Tools select karo.")
        return
    media = media_info(update.message)
    if not media:
        await update.message.reply_text("Supported file bhejo: document/photo/video/audio/animation.")
        return
    fid, ftype, fname, fsize = media
    title = context.user_data.get("new_tool_title", fname)
    desc = context.user_data.get("new_tool_description", "")
    price = context.user_data.get("new_tool_price", 0)
    with db() as con:
        cur = con.execute(
            "INSERT INTO files(title,description,price,file_id,file_type,file_name,file_size,added_by,added_at) "
            "VALUES(?,?,?,?,?,?,?,?,?)",
            (title, desc, price, fid, ftype, fname, fsize, uid, stamp())
        )
        tool_id = cur.lastrowid
    context.user_data.pop("admin_state", None)
    context.user_data.pop("new_tool_title", None)
    context.user_data.pop("new_tool_description", None)
    context.user_data.pop("new_tool_price", None)
    await update.message.reply_text(
        f"✅ Tool successfully store mein add ho gaya!\n🆔 ID: {tool_id}\n📦 {esc(title)}\n💳 Price: {price} credits",
        parse_mode=ParseMode.HTML)
    await admin_notify(context, f"➕ Tool added: <b>{esc(title)}</b> (ID {tool_id})")


async def add_channel(update, context):
    if not is_admin(update.effective_user.id):
        await update.message.reply_text("⛔ Admin only.")
        return
    if not context.args:
        await update.message.reply_text("Use: /addchannel @channelusername")
        return
    channel = context.args[0].strip()
    if not channel.startswith("@"):
        await update.message.reply_text("Public channel username @ se start hona chahiye.")
        return
    with db() as con:
        count = con.execute("SELECT COUNT(*) FROM force_channels").fetchone()[0]
        if count >= 10 and not con.execute("SELECT 1 FROM force_channels WHERE channel=?", (channel,)).fetchone():
            await update.message.reply_text("Maximum 10 channels allowed.")
            return
        con.execute("INSERT OR IGNORE INTO force_channels(channel) VALUES(?)", (channel,))
    await update.message.reply_text(f"📡 Force join channel added: {channel}\nBot ko channel mein admin banao.")


async def remove_channel(update, context):
    if not is_admin(update.effective_user.id):
        await update.message.reply_text("⛔ Admin only.")
        return
    if not context.args:
        await update.message.reply_text("Use: /removechannel @channelusername")
        return
    channel = context.args[0].strip()
    with db() as con:
        con.execute("DELETE FROM force_channels WHERE channel=?", (channel,))
    await update.message.reply_text(f"✅ Removed: {channel}")


async def search_command(update, context):
    if not await gate(update, context):
        return
    if not context.args:
        context.user_data["await_search"] = True
        await update.message.reply_text("🔎 Search ke liye tool ka naam bhejo:")
        return
    await show_files(update.message, keyword=" ".join(context.args))


async def files_command(update, context):
    if not await gate(update, context):
        return
    await show_files(update.message)


async def stats_command(update, context):
    if not is_admin(update.effective_user.id):
        await update.effective_message.reply_text("⛔ Admin only.")
        return
    await admin_stats(update.effective_message)


async def text_router(update, context):
    uid = update.effective_user.id
    if not await gate(update, context):
        return
    text = (update.message.text or "").strip()

    if await handle_admin_text(update, context):
        return
    if context.user_data.pop("await_search", False):
        await show_files(update.message, keyword=text)
        return

    routes = {
        "📁 Browse Files": files_command,
        "🔎 Search Files": search_command,
        "👤 My Profile": profile,
        "🎁 Refer & Earn": refer,
        "🎉 Bonus": bonus,
        "👛 Wallet": wallet,
        "📜 My History": history,
        "🧾 My Orders": orders_command,
        "📞 Support": support,
        "ℹ️ Help": help_command,
        "🛠 Admin Panel": admin_command,
        "📊 Store Stats": public_stats,
    }
    fn = routes.get(text)
    if fn:
        await fn(update, context)


async def callback_handler(update, context):
    q = update.callback_query
    await q.answer()
    data = q.data or ""
    if data == "checkjoin":
        missing = await check_force_join(q.from_user.id, context)
        if missing:
            await q.answer("Pehle sab channels join karo.", show_alert=True)
        else:
            await q.message.reply_text("✅ Membership verified. /start dabao.")
        return
    if data.startswith("adm:"):
        await admin_callback(q, context, data.split(":", 1)[1])
        return
    if data.startswith("pg:"):
        if not await gate(update, context):
            return
        try:
            page = max(0, int(data.split(":", 1)[1]))
        except ValueError:
            return
        await show_files(q.message, page=page, edit=True)
        return
    if data.startswith("file:"):
        if not await gate(update, context):
            return
        try:
            file_id = int(data.split(":", 1)[1])
        except ValueError:
            return
        with db() as con:
            row = con.execute("SELECT * FROM files WHERE id=?", (file_id,)).fetchone()
            user = con.execute("SELECT credits FROM users WHERE user_id=?", (q.from_user.id,)).fetchone()
        if not row:
            await q.message.reply_text("❌ Tool nahi mila.")
            return
        price = row["price"]
        if price > 0:
            balance = user["credits"] if user else 0
            if balance < price:
                await q.message.reply_text(f"💳 Insufficient credits. Price: {price}; Wallet: {balance}.")
                return
            with db() as con:
                con.execute("UPDATE users SET credits=credits-? WHERE user_id=?", (price, q.from_user.id))
                con.execute("INSERT INTO credit_log(user_id,amount,reason,created_at) VALUES(?,?,?,?)",
                            (q.from_user.id, -price, f"Purchase: {row['title']}", stamp()))
        try:
            await deliver_file(q.message, row)
        except Exception as e:
            if price > 0:
                with db() as con:
                    con.execute("UPDATE users SET credits=credits+? WHERE user_id=?", (price, q.from_user.id))
                    con.execute("INSERT INTO credit_log(user_id,amount,reason,created_at) VALUES(?,?,?,?)",
                                (q.from_user.id, price, "Refund: delivery failed", stamp()))
            log.exception("Delivery error: %s", e)
            await q.message.reply_text("❌ File delivery fail hui. Credits refund kar diye (agar charge hue the).")
            await admin_notify(context, f"⚠️ Delivery failed for user <code>{q.from_user.id}</code>, tool {file_id}: {esc(e)}")
            return
        await add_order(q.from_user, row, context)


async def main_error(update, context):
    log.exception("Unhandled bot error", exc_info=context.error)


def main():
    if not BOT_TOKEN or BOT_TOKEN == "PASTE_BOT_TOKEN_HERE":
        raise SystemExit("ERROR: BOT_TOKEN environment variable set karo.")
    if not BOOTSTRAP_ADMINS:
        raise SystemExit("ERROR: ADMIN_IDS mein numeric Telegram user ID set karo, e.g. 123456789")
    init_db()
    app = Application.builder().token(BOT_TOKEN).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_command))
    app.add_handler(CommandHandler("admin", admin_command))
    app.add_handler(CommandHandler("files", files_command))
    app.add_handler(CommandHandler("search", search_command))
    app.add_handler(CommandHandler("profile", profile))
    app.add_handler(CommandHandler("orders", orders_command))
    app.add_handler(CommandHandler("stats", stats_command))
    app.add_handler(CommandHandler("addchannel", add_channel))
    app.add_handler(CommandHandler("removechannel", remove_channel))

    media_filter = (filters.Document.ALL | filters.PHOTO | filters.VIDEO |
                    filters.AUDIO | filters.ANIMATION | filters.VOICE)
    app.add_handler(MessageHandler(media_filter, upload_handler))
    app.add_handler(CallbackQueryHandler(callback_handler))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, text_router))
    app.add_error_handler(main_error)

    log.info("File Store bot starting...")
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
