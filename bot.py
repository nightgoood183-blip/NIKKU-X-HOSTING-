"""
ARSLAN BOT — Advanced Telegram Tools Panel
Owner-only inline admin panel: add, edit, delete tools and categories.
Uses SQLite so data survives restarts.

Install: pip install -r requirements.txt
1) Copy config_example.py to config.py and fill BOT_TOKEN + ADMIN_ID.
2) Run: python bot.py

Never share your bot token. If it was exposed, revoke it with @BotFather first.
"""

import logging
import sqlite3
from html import escape
from urllib.parse import urlparse

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.constants import ParseMode
from telegram.ext import (
    Application, CommandHandler, CallbackQueryHandler, MessageHandler,
    ContextTypes, ConversationHandler, filters
)
import config

TOKEN = config.BOT_TOKEN.strip()
ADMIN_ID = int(config.ADMIN_ID)
OWNER_USERNAME = getattr(config, "OWNER_USERNAME", "").strip().lstrip("@")
DB = getattr(config, "DB_PATH", "arslan_tools.db")
PAGE_SIZE = 7

ADD_NAME, ADD_DESC, ADD_URL, EDIT_PICK, EDIT_NAME, EDIT_DESC, EDIT_URL, DEL_PICK, CAT_NAME, MANAGE_ID, FORCE_CHANNEL = range(11)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("arslan-bot")

def connect():
    return sqlite3.connect(DB)

def init_db():
    with connect() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS categories(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE)""")
        c.execute("""CREATE TABLE IF NOT EXISTS tools(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            category_id INTEGER,
            name TEXT NOT NULL,
            description TEXT NOT NULL,
            url TEXT NOT NULL,
            FOREIGN KEY(category_id) REFERENCES categories(id))""")
        c.execute("""CREATE TABLE IF NOT EXISTS users(
            user_id INTEGER PRIMARY KEY,
            first_name TEXT,
            username TEXT,
            joined_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)""")
        c.execute("""CREATE TABLE IF NOT EXISTS admins(
            user_id INTEGER PRIMARY KEY,
            added_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)""")
        c.execute("""CREATE TABLE IF NOT EXISTS banned_users(
            user_id INTEGER PRIMARY KEY,
            banned_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)""")
        c.execute("""CREATE TABLE IF NOT EXISTS settings(
            key TEXT PRIMARY KEY, value TEXT NOT NULL)""")
        c.execute("""CREATE TABLE IF NOT EXISTS force_channels(
            chat_id TEXT PRIMARY KEY, invite_url TEXT NOT NULL)""")
        c.execute("INSERT OR IGNORE INTO settings(key,value) VALUES('bot_enabled','1')")
        defaults = ["Video Editing", "AI Tools", "YouTube Tools", "Photo Editing", "PDF & Productivity"]
        for name in defaults:
            c.execute("INSERT OR IGNORE INTO categories(name) VALUES(?)", (name,))
        if c.execute("SELECT COUNT(*) FROM tools").fetchone()[0] == 0:
            seeds = [
                ("Video Editing", "CapCut", "Official CapCut editor and resources.", "https://www.capcut.com/"),
                ("Video Editing", "VN Video Editor", "Official VN video editor website.", "https://www.vlognow.me/"),
                ("Video Editing", "Canva Video", "Create videos and designs with Canva.", "https://www.canva.com/"),
                ("AI Tools", "ChatGPT", "AI assistant for writing, learning and ideas.", "https://chatgpt.com/"),
                ("AI Tools", "Adobe Firefly", "Adobe's official generative AI tools.", "https://firefly.adobe.com/"),
                ("YouTube Tools", "YouTube Studio", "Manage your YouTube channel.", "https://studio.youtube.com/"),
                ("Photo Editing", "remove.bg", "Remove image backgrounds online.", "https://www.remove.bg/"),
                ("PDF & Productivity", "iLovePDF", "Online PDF tools.", "https://www.ilovepdf.com/"),
            ]
            for cat, name, desc, url in seeds:
                cid = c.execute("SELECT id FROM categories WHERE name=?", (cat,)).fetchone()[0]
                c.execute("INSERT INTO tools(category_id,name,description,url) VALUES(?,?,?,?)",
                          (cid, name, desc, url))

def admin(uid):
    if uid == ADMIN_ID:
        return True
    with connect() as c:
        return c.execute("SELECT 1 FROM admins WHERE user_id=?", (uid,)).fetchone() is not None

def owner(uid):
    return uid == ADMIN_ID

def is_banned(uid):
    with connect() as c:
        return c.execute("SELECT 1 FROM banned_users WHERE user_id=?", (uid,)).fetchone() is not None

def bot_enabled():
    with connect() as c:
        row = c.execute("SELECT value FROM settings WHERE key='bot_enabled'").fetchone()
    return bool(row and row[0] == "1")

def force_channels():
    with connect() as c:
        return c.execute("SELECT chat_id, invite_url FROM force_channels ORDER BY chat_id").fetchall()

async def join_check(uid, context):
    missing = []
    for chat_id, invite_url in force_channels():
        try:
            member = await context.bot.get_chat_member(chat_id=chat_id, user_id=uid)
            if member.status in ("left", "kicked"):
                missing.append(invite_url)
        except Exception:
            log.exception("Force-join check failed for %s", chat_id)
            missing.append(invite_url)
    return missing

def remember_user(update):
    u = update.effective_user
    if not u: return
    with connect() as c:
        c.execute("""INSERT INTO users(user_id,first_name,username) VALUES(?,?,?)
        ON CONFLICT(user_id) DO UPDATE SET first_name=excluded.first_name, username=excluded.username""",
        (u.id, u.first_name or "", u.username or ""))

def categories():
    with connect() as c:
        return c.execute("SELECT id,name FROM categories ORDER BY name").fetchall()

def tools_for(cat_id=None):
    with connect() as c:
        if cat_id is None:
            return c.execute("""SELECT t.id,t.name,t.description,t.url,c.name
                FROM tools t LEFT JOIN categories c ON c.id=t.category_id ORDER BY t.name""").fetchall()
        return c.execute("""SELECT id,name,description,url,category_id FROM tools
            WHERE category_id=? ORDER BY name""", (cat_id,)).fetchall()

def home_kb(uid):
    rows = [
        [InlineKeyboardButton("🧰 TOOLS", callback_data="categories:0")],
        [InlineKeyboardButton("🤖 BOT COMMANDS", callback_data="commands"),
         InlineKeyboardButton("📊 MY STATUS", callback_data="mystatus")],
        [InlineKeyboardButton("🟢 BOT STATUS", callback_data="botstatus")],
    ]
    if OWNER_USERNAME:
        rows.append([InlineKeyboardButton("📩 OWNER CONTACT", url=f"https://t.me/{OWNER_USERNAME}")])
    if admin(uid):
        rows.append([InlineKeyboardButton("👑 ADMIN PANEL", callback_data="admin")])
    return InlineKeyboardMarkup(rows)

def admin_kb():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("➕ ADD TOOL", callback_data="adm:add")],
        [InlineKeyboardButton("✏️ EDIT TOOL", callback_data="adm:edit"),
         InlineKeyboardButton("🗑 DELETE TOOL", callback_data="adm:delete")],
        [InlineKeyboardButton("📂 ADD CATEGORY", callback_data="adm:category")],
        [InlineKeyboardButton("📋 VIEW ALL TOOLS", callback_data="adm:list")],
        [InlineKeyboardButton("👥 ALL USERS", callback_data="adm:users")],
        [InlineKeyboardButton("➕ ADD ADMIN", callback_data="adm:addadmin"),
         InlineKeyboardButton("➖ REMOVE ADMIN", callback_data="adm:removeadmin")],
        [InlineKeyboardButton("🚫 BAN USER", callback_data="adm:ban"),
         InlineKeyboardButton("♻️ UNBAN USER", callback_data="adm:unban")],
        [InlineKeyboardButton("📢 FORCE JOIN CHANNELS", callback_data="adm:force")],
        [InlineKeyboardButton("🟢/🔴 BOT ON / OFF", callback_data="adm:togglebot")],
        [InlineKeyboardButton("🏠 MAIN MENU", callback_data="home")],
    ])

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if is_banned(update.effective_user.id):
        return await update.message.reply_text("⛔ You are blocked from using this bot.")
    remember_user(update)
    if not bot_enabled() and not admin(update.effective_user.id):
        return await update.message.reply_text("🔴 Bot is currently under maintenance. Please try again later.")
    missing = await join_check(update.effective_user.id, context)
    if missing and not admin(update.effective_user.id):
        rows = [[InlineKeyboardButton("📢 JOIN CHANNEL", url=url)] for url in missing]
        rows.append([InlineKeyboardButton("✅ I JOINED — CHECK", callback_data="checkjoin")])
        return await update.message.reply_text("To use this bot, join the required channel(s) first:",
                                               reply_markup=InlineKeyboardMarkup(rows))
    await update.message.reply_text(
        "👋 <b>WELCOME TO ARSLAN BOT</b>\n\n"
        "🧰 Useful tools in one place\n🎬 Video editing • 🤖 AI • ▶️ YouTube • 🖼 Photo editing\n\n"
        "👇 Select an option:",
        parse_mode=ParseMode.HTML, reply_markup=home_kb(update.effective_user.id))

async def myid(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        f"Your Telegram numeric ID: <code>{update.effective_user.id}</code>\n"
        "Copy this number into ADMIN_ID in config.py.",
        parse_mode=ParseMode.HTML)

async def home_cb(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    uid = q.from_user.id
    data = q.data
    if is_banned(uid) and not owner(uid):
        return await q.answer("You are blocked from using this bot.", show_alert=True)
    if data == "checkjoin":
        missing = await join_check(uid, context)
        if missing:
            rows = [[InlineKeyboardButton("📢 JOIN CHANNEL", url=url)] for url in missing]
            rows.append([InlineKeyboardButton("✅ I JOINED — CHECK", callback_data="checkjoin")])
            return await q.edit_message_text("You still need to join all required channels:",
                                             reply_markup=InlineKeyboardMarkup(rows))
        return await q.edit_message_text("✅ Membership verified. Send /start to open the bot.")
    if not bot_enabled() and not admin(uid) and data not in ("botstatus",):
        return await q.answer("Bot is currently OFF for maintenance.", show_alert=True)
    if data == "home":
        await q.edit_message_text("🏠 <b>ARSLAN BOT — MAIN MENU</b>\nChoose an option:",
                                  parse_mode=ParseMode.HTML, reply_markup=home_kb(uid))
    elif data == "admin":
        if not admin(uid):
            return await q.answer("Owner only.", show_alert=True)
        await q.edit_message_text("👑 <b>OWNER ADMIN PANEL</b>\nAdded admins can manage tools. Only the main owner can manage admins and bans.",
                                  parse_mode=ParseMode.HTML, reply_markup=admin_kb())
    elif data.startswith("categories:"):
        page = int(data.split(":")[1])
        cats = categories()
        rows = [[InlineKeyboardButton("📦 ALL TOOLS", callback_data="cat:all")]]
        for cid, name in cats[page*8:(page+1)*8]:
            rows.append([InlineKeyboardButton("📁 " + name, callback_data=f"cat:{cid}")])
        nav=[]
        if page: nav.append(InlineKeyboardButton("⬅️ BACK", callback_data=f"categories:{page-1}"))
        if (page+1)*8 < len(cats): nav.append(InlineKeyboardButton("NEXT ➡️", callback_data=f"categories:{page+1}"))
        if nav: rows.append(nav)
        rows.append([InlineKeyboardButton("🏠 MAIN MENU", callback_data="home")])
        await q.edit_message_text("🧰 <b>SELECT TOOL CATEGORY</b>", parse_mode=ParseMode.HTML,
                                  reply_markup=InlineKeyboardMarkup(rows))
    elif data.startswith("cat:"):
        value=data.split(":")[1]
        if value == "all":
            items=tools_for()
            title="📦 ALL TOOLS"
        else:
            cid=int(value)
            items=tools_for(cid)
            title=next((n for i,n in categories() if i==cid),"TOOLS")
        rows=[]
        for tid,name,desc,url,*rest in items:
            rows.append([InlineKeyboardButton("🔹 "+name[:48], callback_data=f"tool:{tid}")])
        rows.append([InlineKeyboardButton("⬅️ CATEGORIES", callback_data="categories:0")])
        rows.append([InlineKeyboardButton("🏠 MAIN MENU", callback_data="home")])
        await q.edit_message_text(f"<b>{escape(title)}</b>\nChoose a tool:",
                                  parse_mode=ParseMode.HTML, reply_markup=InlineKeyboardMarkup(rows))
    elif data.startswith("tool:"):
        tid=int(data.split(":")[1])
        with connect() as c:
            item=c.execute("SELECT name,description,url FROM tools WHERE id=?",(tid,)).fetchone()
        if not item:
            return await q.edit_message_text("This tool is no longer available.", reply_markup=home_kb(uid))
        name,desc,url=item
        kb=InlineKeyboardMarkup([
            [InlineKeyboardButton("🚀 OPEN TOOL", url=url)],
            [InlineKeyboardButton("⬅️ BACK TO TOOLS", callback_data="categories:0")],
            [InlineKeyboardButton("🏠 MAIN MENU", callback_data="home")]])
        await q.edit_message_text(f"🧰 <b>{escape(name)}</b>\n\n{escape(desc)}",
                                  parse_mode=ParseMode.HTML, reply_markup=kb)
    elif data == "commands":
        await q.edit_message_text(
            "🤖 <b>BOT COMMANDS</b>\n/start — Main menu\n/myid — Show your Telegram ID\n/tools — Open tools\n/admin — Owner panel",
            parse_mode=ParseMode.HTML,
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🏠 MAIN MENU",callback_data="home")]]))
    elif data == "mystatus":
        u=q.from_user
        await q.edit_message_text(f"📊 <b>MY STATUS</b>\nID: <code>{u.id}</code>\nName: {escape(u.full_name)}\nUsername: @{escape(u.username or 'not set')}",
            parse_mode=ParseMode.HTML, reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🏠 MAIN MENU",callback_data="home")]]))
    elif data == "botstatus":
        with connect() as c:
            users=c.execute("SELECT COUNT(*) FROM users").fetchone()[0]
            count=c.execute("SELECT COUNT(*) FROM tools").fetchone()[0]
        status = "ONLINE" if bot_enabled() else "OFFLINE / MAINTENANCE"
        await q.edit_message_text(f"🤖 <b>BOT STATUS: {status}</b>\n👥 Users: {users}\n🧰 Tools: {count}",
            parse_mode=ParseMode.HTML, reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🏠 MAIN MENU",callback_data="home")]]))
    elif data.startswith("adm:"):
        if not admin(uid):
            return await q.answer("Owner only.", show_alert=True)
        action=data.split(":")[1]
        if action == "togglebot":
            if not owner(uid):
                return await q.answer("Main owner only.", show_alert=True)
            new_value = "0" if bot_enabled() else "1"
            with connect() as c:
                c.execute("UPDATE settings SET value=? WHERE key='bot_enabled'", (new_value,))
            status = "🟢 ON" if new_value == "1" else "🔴 OFF"
            return await q.edit_message_text(f"Bot status changed: {status}", reply_markup=admin_kb())
        if action == "force":
            if not owner(uid):
                return await q.answer("Main owner only.", show_alert=True)
            channels = force_channels()
            lines = ["📢 <b>FORCE JOIN CHANNELS</b>"]
            lines += [f"\n{escape(ch)} — {escape(url)}" for ch, url in channels]
            lines.append("\n\nSend channel username/ID and invite URL in this format:\n@channel https://t.me/channel\n/cancel to stop.")
            rows = [[InlineKeyboardButton("🗑 REMOVE CHANNEL", callback_data="adm:removeforce")]] if channels else []
            await q.message.reply_text("\n".join(lines), parse_mode=ParseMode.HTML,
                                       reply_markup=InlineKeyboardMarkup(rows) if rows else None)
            context.user_data["manage_action"] = "force"
            return FORCE_CHANNEL
        if action == "removeforce":
            if not owner(uid):
                return await q.answer("Main owner only.", show_alert=True)
            context.user_data["manage_action"] = "removeforce"
            await q.message.reply_text("Send the channel username or ID to remove:")
            return FORCE_CHANNEL
        if action in ("addadmin", "removeadmin", "ban", "unban"):
            if action in ("addadmin", "removeadmin", "ban", "unban") and not owner(uid):
                return await q.answer("Main owner only.", show_alert=True)
            context.user_data["manage_action"] = action
            prompts = {
                "addadmin": "Send Telegram numeric ID to make admin:",
                "removeadmin": "Send Telegram numeric ID to remove admin:",
                "ban": "Send Telegram numeric ID to ban:",
                "unban": "Send Telegram numeric ID to unban:"
            }
            await q.message.reply_text(prompts[action] + "\\n/cancel to stop.")
            return MANAGE_ID
        if action=="users":
            with connect() as c:
                rows = c.execute("SELECT user_id, first_name, username FROM users ORDER BY joined_at DESC LIMIT 100").fetchall()
                total = c.execute("SELECT COUNT(*) FROM users").fetchone()[0]
            lines = [f"👥 <b>ALL USERS</b> — {total} total (latest 100)"]
            for user_id, first, username in rows:
                lines.append(f"\\n<code>{user_id}</code> — {escape(first or '')} (@{escape(username or 'no_username')})")
            await q.message.reply_text("\\n".join(lines), parse_mode=ParseMode.HTML)
            return
        if action=="add":
            context.user_data["flow"]="add"
            context.user_data["draft"]={}
            await q.message.reply_text("➕ Send the new tool name:")
            return ADD_NAME
        if action=="edit":
            items=tools_for()
            if not items:
                return await q.message.reply_text("No tools to edit yet.")
            rows=[[InlineKeyboardButton(f"{name} (ID {tid})",callback_data=f"pickedit:{tid}")] for tid,name,*_ in items]
            await q.message.reply_text("Choose a tool to edit:",reply_markup=InlineKeyboardMarkup(rows))
        if action=="delete":
            items=tools_for()
            if not items:
                return await q.message.reply_text("No tools to delete.")
            rows=[[InlineKeyboardButton(f"🗑 {name} (ID {tid})",callback_data=f"pickdel:{tid}")] for tid,name,*_ in items]
            await q.message.reply_text("Choose a tool to delete:",reply_markup=InlineKeyboardMarkup(rows))
        if action=="category":
            await q.message.reply_text("📂 Send the new category name:")
            return CAT_NAME
        if action=="list":
            items=tools_for()
            lines=["📋 <b>TOOLS LIST</b>"]
            for tid,name,desc,url,cat in items:
                lines.append(f"\nID <code>{tid}</code> — {escape(name)} ({escape(cat or 'Uncategorized')})")
            await q.message.reply_text("\n".join(lines),parse_mode=ParseMode.HTML)

    elif data.startswith("pickedit:"):
        if not admin(uid): return await q.answer("Owner only.",show_alert=True)
        tid=int(data.split(":")[1])
        with connect() as c:
            item=c.execute("SELECT name,description,url,category_id FROM tools WHERE id=?",(tid,)).fetchone()
        if not item: return await q.message.reply_text("Tool not found.")
        context.user_data["edit_id"]=tid
        context.user_data["edit_old"]=item
        await q.message.reply_text(f"Current name: {item[0]}\nSend new name, or send - to keep it:")
        return EDIT_NAME
    elif data.startswith("pickdel:"):
        if not admin(uid): return await q.answer("Owner only.",show_alert=True)
        tid=int(data.split(":")[1])
        with connect() as c:
            c.execute("DELETE FROM tools WHERE id=?",(tid,))
        await q.edit_message_text("🗑 Tool deleted success
