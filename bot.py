#!/usr/bin/env python3
# ARSLAN TOOLS - single-file Telegram bot
# Library: python-telegram-bot v21+
# Configure BOT_TOKEN and ADMIN_ID as environment variables on your host.

import os
import re
import sqlite3
import logging
from datetime import datetime, timezone

from telegram import (
    Update, InlineKeyboardButton, InlineKeyboardMarkup
)
from telegram.constants import ParseMode
from telegram.error import TelegramError
from telegram.ext import (
    Application, CommandHandler, CallbackQueryHandler, MessageHandler,
    ContextTypes, filters
)

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
ADMIN_ID_RAW = os.getenv("ADMIN_ID", "").strip()
DB_PATH = os.getenv("DB_PATH", "arslan_tools.db")
BOT_NAME = os.getenv("BOT_NAME", "ARSLAN TOOLS")
SUPPORT_URL = os.getenv("SUPPORT_URL", "").strip()
# Optional comma-separated channels, e.g. @channel_one,@channel_two
INITIAL_FORCE_JOIN = [
    x.strip() for x in os.getenv("FORCE_JOIN_CHANNELS", "").split(",") if x.strip()
]

if not BOT_TOKEN:
    raise SystemExit("ERROR: BOT_TOKEN environment variable is missing.")
if not ADMIN_ID_RAW.isdigit():
    raise SystemExit("ERROR: ADMIN_ID must be your numeric Telegram user ID.")
OWNER_ID = int(ADMIN_ID_RAW)

logging.basicConfig(
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    level=logging.INFO
)
log = logging.getLogger("arslan-tools")

# Conversation states stored in memory for admin add/edit workflows.
STATE_ADD_TITLE = "add_title"
STATE_ADD_DESC = "add_desc"
STATE_ADD_URL = "add_url"
STATE_ADD_CATEGORY = "add_category"
STATE_EDIT_DESC = "edit_desc"
STATE_EDIT_URL = "edit_url"
STATE_BROADCAST = "broadcast"
STATE_BAN_ID = "ban_id"
STATE_UNBAN_ID = "unban_id"
STATE_ADD_ADMIN = "add_admin"
STATE_REMOVE_ADMIN = "remove_admin"
STATE_FORCE_JOIN = "force_join"


def db():
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    return con


def init_db():
    with db() as con:
        con.execute("""CREATE TABLE IF NOT EXISTS users(
            user_id INTEGER PRIMARY KEY, username TEXT, first_name TEXT,
            joined_at TEXT, is_banned INTEGER DEFAULT 0
        )""")
        con.execute("""CREATE TABLE IF NOT EXISTS admins(
            user_id INTEGER PRIMARY KEY, added_by INTEGER, added_at TEXT
        )""")
        con.execute("""CREATE TABLE IF NOT EXISTS tools(
            id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL,
            description TEXT DEFAULT '', url TEXT NOT NULL,
            category TEXT DEFAULT 'General', added_by INTEGER,
            added_at TEXT
        )""")
        con.execute("""CREATE TABLE IF NOT EXISTS settings(
            key TEXT PRIMARY KEY, value TEXT
        )""")
        con.execute("INSERT OR IGNORE INTO admins(user_id, added_by, added_at) VALUES(?,?,?)",
                    (OWNER_ID, OWNER_ID, datetime.now(timezone.utc).isoformat()))
        con.execute("INSERT OR IGNORE INTO settings(key,value) VALUES('bot_enabled','1')")
        con.execute("INSERT OR IGNORE INTO settings(key,value) VALUES('force_join','')")
        if INITIAL_FORCE_JOIN:
            con.execute("UPDATE settings SET value=? WHERE key='force_join'",
                        (",".join(INITIAL_FORCE_JOIN),))


def setting(key, default=""):
    with db() as con:
        row = con.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return row["value"] if row else default


def set_setting(key, value):
    with db() as con:
        con.execute("INSERT INTO settings(key,value) VALUES(?,?) "
                    "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, str(value)))


def is_admin(user_id):
    with db() as con:
        return con.execute("SELECT 1 FROM admins WHERE user_id=?", (user_id,)).fetchone() is not None


def is_banned(user_id):
    with db() as con:
        row = con.execute("SELECT is_banned FROM users WHERE user_id=?", (user_id,)).fetchone()
        return bool(row and row["is_banned"])


def register_user(user):
    with db() as con:
        con.execute("""INSERT INTO users(user_id,username,first_name,joined_at)
            VALUES(?,?,?,?) ON CONFLICT(user_id) DO UPDATE SET
            username=excluded.username, first_name=excluded.first_name""",
            (user.id, user.username or "", user.first_name or "",
             datetime.now(timezone.utc).isoformat()))


def force_channels():
    return [x.strip() for x in setting("force_join").split(",") if x.strip()]


async def check_joined(user_id, context):
    for channel in force_channels():
        try:
            member = await context.bot.get_chat_member(channel, user_id)
            if member.status in ("left", "kicked"):
                return False
        except TelegramError:
            # A wrong channel name or missing bot admin permission must not silently lock everyone out.
            log.warning("Could not verify force-join channel %s", channel)
            return False
    return True


async def gate(update, context, require_join=True):
    user = update.effective_user
    if not user:
        return False
    register_user(user)
    if is_banned(user.id):
        msg = "⛔ Aapka access admin ne block kiya hai."
        if update.callback_query:
            await update.callback_query.answer(msg, show_alert=True)
        elif update.effective_message:
            await update.effective_message.reply_text(msg)
        return False
    if not is_admin(user.id) and setting("bot_enabled", "1") != "1":
        msg = "🔧 Bot abhi maintenance mode mein hai. Thodi der baad try karein."
        if update.callback_query:
            await update.callback_query.answer(msg, show_alert=True)
        elif update.effective_message:
            await update.effective_message.reply_text(msg)
        return False
    if require_join and not is_admin(user.id) and force_channels():
        if not await check_joined(user.id, context):
            buttons = []
            for ch in force_channels():
                if ch.startswith("@"):
                    buttons.append([InlineKeyboardButton("📢 Join " + ch, url="https://t.me/" + ch[1:])])
            buttons.append([InlineKeyboardButton("✅ Joined - Check Again", callback_data="check_join")])
            text = "🔒 Bot use karne se pehle hamare required channel(s) join karein."
            if update.callback_query:
                await update.callback_query.answer()
                await update.callback_query.message.reply_text(text, reply_markup=InlineKeyboardMarkup(buttons))
            elif update.effective_message:
                await update.effective_message.reply_text(text, reply_markup=InlineKeyboardMarkup(buttons))
            return False
    return True


def main_menu(user_id):
    rows = [
        [InlineKeyboardButton("🧰 All Tools", callback_data="tools:0"),
         InlineKeyboardButton("🔎 Search Tools", callback_data="search")],
        [InlineKeyboardButton("📊 Categories", callback_data="categories"),
         InlineKeyboardButton("ℹ️ Help", callback_data="help")]
    ]
    if SUPPORT_URL:
        rows.append([InlineKeyboardButton("💬 Support", url=SUPPORT_URL)])
    if is_admin(user_id):
        rows.append([InlineKeyboardButton("👑 Admin Panel", callback_data="admin")])
    return InlineKeyboardMarkup(rows)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await gate(update, context):
        return
    user = update.effective_user
    text = (
        f"⚡ <b>WELCOME TO {BOT_NAME}</b>\n\n"
        f"Hello {user.first_name or 'User'}!\n"
        "Yahan aap useful tools browse aur access kar sakte ho.\n\n"
        "👇 Neeche menu se option choose karo."
    )
    await update.effective_message.reply_text(
        text, parse_mode=ParseMode.HTML, reply_markup=main_menu(user.id)
    )


async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await gate(update, context):
        return
    await update.effective_message.reply_text(
        "🧰 <b>ARSLAN TOOLS HELP</b>\n\n"
        "/start - Main menu\n/tools - All tools\n/search - Search tools\n"
        "/help - Help\n\nAdmin commands ke liye Admin Panel open karein.",
        parse_mode=ParseMode.HTML, reply_markup=main_menu(update.effective_user.id)
    )


async def tools_page(query, page=0):
    page = max(0, page)
    limit, offset = 8, page * 8
    with db() as con:
        total = con.execute("SELECT COUNT(*) n FROM tools").fetchone()["n"]
        rows = con.execute("SELECT * FROM tools ORDER BY id DESC LIMIT ? OFFSET ?",
                           (limit, offset)).fetchall()
    if not rows:
        await query.edit_message_text("📭 Abhi koi tool available nahi hai.")
        return
    buttons = []
    for row in rows:
        buttons.append([InlineKeyboardButton(
            f"🧩 {row['title'][:48]}", callback_data=f"tool:{row['id']}"
        )])
    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton("⬅️ Previous", callback_data=f"tools:{page-1}"))
    if offset + limit < total:
        nav.append(InlineKeyboardButton("Next ➡️", callback_data=f"tools:{page+1}"))
    if nav:
        buttons.append(nav)
    buttons.append([InlineKeyboardButton("🏠 Home", callback_data="home")])
    await query.edit_message_text(
        f"🧰 <b>AVAILABLE TOOLS</b>\nTotal: {total}\n\nTool dekhne ke liye select karo:",
        parse_mode=ParseMode.HTML, reply_markup=InlineKeyboardMarkup(buttons)
    )


async def show_categories(query):
    with db() as con:
        rows = con.execute("SELECT category, COUNT(*) n FROM tools GROUP BY category ORDER BY category").fetchall()
    if not rows:
        await query.edit_message_text("📭 Abhi categories available nahi hain.")
        return
    buttons = [[InlineKeyboardButton(f"📂 {r['category']} ({r['n']})",
                                     callback_data="cat:" + r["category"])] for r in rows]
    buttons.append([InlineKeyboardButton("🏠 Home", callback_data="home")])
    await query.edit_message_text("📊 <b>TOOL CATEGORIES</b>", parse_mode=ParseMode.HTML,
                                  reply_markup=InlineKeyboardMarkup(buttons))


async def show_tool(query, tool_id):
    with db() as con:
        row = con.execute("SELECT * FROM tools WHERE id=?", (tool_id,)).fetchone()
    if not row:
        await query.edit_message_text("❌ Ye tool ab available nahi hai.")
        return
    text = (f"🧩 <b>{row['title']}</b>\n\n"
            f"📂 Category: {row['category']}\n"
            f"📝 Description: {row['description'] or 'No description'}")
    buttons = [[InlineKeyboardButton("🚀 Open / Download Tool", url=row["url"])],
               [InlineKeyboardButton("⬅️ Back to Tools", callback_data="tools:0")],
               [InlineKeyboardButton("🏠 Home", callback_data="home")]]
    await query.edit_message_text(text, parse_mode=ParseMode.HTML,
                                  reply_markup=InlineKeyboardMarkup(buttons))


def admin_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("➕ Add Tool", callback_data="adm:add"),
         InlineKeyboardButton("🗑 Delete Tool", callback_data="adm:delete")],
        [InlineKeyboardButton("✏️ Edit Tool", callback_data="adm:edit"),
         InlineKeyboardButton("📦 Manage Tools", callback_data="adm:list")],
        [InlineKeyboardButton("👥 All Users", callback_data="adm:users"),
         InlineKeyboardButton("📊 Statistics", callback_data="adm:stats")],
        [InlineKeyboardButton("🚫 Ban User", callback_data="adm:ban"),
         InlineKeyboardButton("♻️ Unban User", callback_data="adm:unban")],
        [InlineKeyboardButton("➕ Add Admin", callback_data="adm:addadmin"),
         InlineKeyboardButton("➖ Remove Admin", callback_data="adm:removeadmin")],
        [InlineKeyboardButton("📢 Broadcast", callback_data="adm:broadcast")],
        [InlineKeyboardButton("🔒 Force Join", callback_data="adm:force")],
        [InlineKeyboardButton("🔴/🟢 Bot ON/OFF", callback_data="adm:toggle")],
        [InlineKeyboardButton("🏠 Home", callback_data="home")]
    ])


async def admin_panel(query):
    await query.edit_message_text("👑 <b>ARSLAN TOOLS - ADMIN PANEL</b>\n\nChoose an option:",
                                  parse_mode=ParseMode.HTML, reply_markup=admin_keyboard())


async def callback_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    user_id = q.from_user.id
    data = q.data or ""
    if not await gate(update, context, require_join=(data != "check_join")):
        return
    if data == "check_join":
        if await check_joined(user_id, context):
            await q.answer("✅ Join verified!", show_alert=True)
            await q.message.reply_text("Welcome! /start press karke bot use karein.")
        else:
            await q.answer("Pehle required channels join karo.", show_alert=True)
        return
    await q.answer()
    if data == "home":
        await q.edit_message_text(f"⚡ <b>{BOT_NAME}</b>\n\nMain menu:", parse_mode=ParseMode.HTML,
                                  reply_markup=main_menu(user_id))
    elif data == "help":
        await q.edit_message_text("ℹ️ Commands: /start, /tools, /search, /help",
                                  reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🏠 Home", callback_data="home")]]))
    elif data.startswith("tools:"):
        await tools_page(q, int(data.split(":")[1]))
    elif data.startswith("tool:"):
        await show_tool(q, int(data.split(":")[1]))
    elif data == "categories":
        await show_categories(q)
    elif data.startswith("cat:"):
        category = data[4:]
        with db() as con:
            rows = con.execute("SELECT id,title FROM tools WHERE category=? ORDER BY id DESC", (category,)).fetchall()
        buttons = [[InlineKeyboardButton("🧩 " + r["title"][:48], callback_data=f"tool:{r['id']}")] for r in rows]
        buttons.append([InlineKeyboardButton("⬅️ Categories", callback_data="categories")])
        await q.edit_message_text(f"📂 <b>{category}</b>", parse_mode=ParseMode.HTML,
                                  reply_markup=InlineKeyboardMarkup(buttons))
    elif data == "search":
        context.user_data["await_search"] = True
        await q.message.reply_text("🔎 Tool ka naam ya keyword bhejo:")
    elif data == "admin":
        if is_admin(user_id):
            await admin_panel(q)
    elif data.startswith("adm:"):
        if not is_admin(user_id):
            return
        action = data.split(":", 1)[1]
        prompts = {
            "add": ("Tool ka title bhejo:", STATE_ADD_TITLE),
            "delete": ("Delete karne ke liye Tool ID bhejo. IDs /manage command se bhi dekh sakte ho.", "delete_id"),
            "edit": ("Edit karne ke liye Tool ID bhejo:", "edit_id"),
            "ban": ("Ban karne ke liye user ka numeric Telegram ID bhejo:", STATE_BAN_ID),
            "unban": ("Unban karne ke liye user ka numeric Telegram ID bhejo:", STATE_UNBAN_ID),
            "addadmin": ("New admin ka numeric Telegram ID bhejo:", STATE_ADD_ADMIN),
            "removeadmin": ("Remove karne wale admin ka numeric Telegram ID bhejo:", STATE_REMOVE_ADMIN),
            "broadcast": ("Broadcast ke liye message bhejo. Ye sabhi unbanned users ko jayega:", STATE_BROADCAST),
            "force": ("Force-join channels bhejo, comma separated. Example: @channel1,@channel2\nDisable karne ke liye NONE bhejo:", STATE_FORCE_JOIN)
        }
        if action == "toggle":
            new_value = "0" if setting("bot_enabled", "1") == "1" else "1"
            set_setting("bot_enabled", new_value)
            await q.edit_message_text("✅ Bot status: " + ("🟢 ON" if new_value == "1" else "🔴 OFF"),
                                      reply_markup=admin_keyboard())
        elif action == "stats":
            with db() as con:
                users = con.execute("SELECT COUNT(*) n FROM users").fetchone()["n"]
                banned = con.execute("SELECT COUNT(*) n FROM users WHERE is_banned=1").fetchone()["n"]
                tools_count = con.execute("SELECT COUNT(*) n FROM tools").fetchone()["n"]
                admins = con.execute("SELECT COUNT(*) n FROM admins").fetchone()["n"]
            await q.edit_message_text(
                f"📊 <b>BOT STATISTICS</b>\n\n👥 Users: {users}\n🚫 Banned: {banned}\n"
                f"🧰 Tools: {tools_count}\n👑 Admins: {admins}\n"
                f"⚙️ Status: {'ON' if setting('bot_enabled','1')=='1' else 'OFF'}",
                parse_mode=ParseMode.HTML, reply_markup=admin_keyboard())
        elif action == "users":
            with db() as con:
                rows = con.execute("SELECT user_id,username,first_name,is_banned FROM users ORDER BY joined_at DESC LIMIT 30").fetchall()
                total = con.execute("SELECT COUNT(*) n FROM users").fetchone()["n"]
            lines = [f"{r['user_id']} | @{r['username'] or '-'} | {r['first_name'] or '-'} | {'BANNED' if r['is_banned'] else 'Active'}" for r in rows]
            await q.edit_message_text(f"👥 <b>USERS (latest 30 / {total})</b>\n\n" + ("\n".join(lines) or "No users"),
                                      parse_mode=ParseMode.HTML, reply_markup=admin_keyboard())
        elif action == "list":
            with db() as con:
                rows = con.execute("SELECT id,title,category FROM tools ORDER BY id DESC LIMIT 50").fetchall()
            lines = [f"ID {r['id']} — {r['title']} [{r['category']}]" for r in rows]
            await q.edit_message_text("📦 <b>TOOLS (latest 50)</b>\n\n" + ("\n".join(lines) or "No tools"),
                                      parse_mode=ParseMode.HTML, reply_markup=admin_keyboard())
        else:
            prompt, state = prompts[action]
            context.user_data["admin_state"] = state
            await q.message.reply_text(prompt)
    else:
        await q.answer("Unknown option", show_alert=True)


async def tools_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await gate(update, context):
        return
    with db() as con:
        rows = con.execute("SELECT id,title FROM tools ORDER BY id DESC LIMIT 30").fetchall()
    if not rows:
        await update.effective_message.reply_text("📭 Abhi koi tool available nahi hai.")
        return
    buttons = [[InlineKeyboardButton("🧩 " + r["title"][:48], callback_data=f"tool:{r['id']}")] for r in rows]
    await update.effective_message.reply_text("🧰 Available tools:", reply_markup=InlineKeyboardMarkup(buttons))


async def search_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await gate(update, context):
        return
    context.user_data["await_search"] = True
    await update.effective_message.reply_text("🔎 Tool ka naam ya keyword bhejo:")


async def message_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if not user:
        return
    register_user(user)
    if is_banned(user.id):
        await update.effective_message.reply_text("⛔ Aapka access blocked hai.")
        return
    state = context.user_data.get("admin_state")
    text = (update.effective_message.text or "").strip()

    if context.user_data.pop("await_search", False):
        with db() as con:
            rows = con.execute("SELECT id,title,category FROM tools WHERE title LIKE ? OR description LIKE ? OR category LIKE ? ORDER BY id DESC LIMIT 20",
                               (f"%{text}%", f"%{text}%", f"%{text}%")).fetchall()
        buttons = [[InlineKeyboardButton(f"🧩 {r['title']} [{r['category']}]", callback_data=f"tool:{r['id']}")] for r in rows]
        if not rows:
            await update.effective_message.reply_text("❌ Is keyword se koi tool nahi mila.")
        else:
            await update.effective_message.reply_text("🔎 Search results:", reply_markup=InlineKeyboardMarkup(buttons))
        return

    if not state:
        return
    if not is_admin(user.id):
        context.user_data.pop("admin_state", None)
        return

    if state == STATE_ADD_TITLE:
        context.user_data["new_tool"] = {"title": text}
        context.user_data["admin_state"] = STATE_ADD_DESC
        await update.effective_message.reply_text("Tool ki description bhejo (skip ke liye - bhejo):")
    elif state == STATE_ADD_DESC:
        context.user_data["new_tool"]["description"] = "" if text == "-" else text
        context.user_data["admin_state"] = STATE_ADD_URL
        await update.effective_message.reply_text("Tool ka valid link bhejo (https:// ya http://):")
    elif state == STATE_ADD_URL:
        if not re.match(r"^https?://\S+$", text):
            await update.effective_message.reply_text("❌ Valid http/https link bhejo.")
            return
        context.user_data["new_tool"]["url"] = text
        context.user_data["admin_state"] = STATE_ADD_CATEGORY
        await update.effective_message.reply_text("Category bhejo (skip ke liye General):")
    elif state == STATE_ADD_CATEGORY:
        item = context.user_data.pop("new_tool", {})
        category = "General" if text in ("", "-") else text[:40]
        with db() as con:
            cur = con.execute("INSERT INTO tools(title,description,url,category,added_by,added_at) VALUES(?,?,?,?,?,?)",
                              (item["title"][:100], item.get("description",""), item["url"], category,
                               user.id, datetime.now(timezone.utc).isoformat()))
            tool_id = cur.lastrowid
        context.user_data.pop("admin_state", None)
        await update.effective_message.reply_text(f"✅ Tool add ho gaya!\nTool ID: {tool_id}",
                                                   reply_markup=admin_keyboard())
    elif state == "delete_id":
        if not text.isdigit():
            await update.effective_message.reply_text("Numeric Tool ID bhejo.")
            return
        with db() as con:
            cur = con.execute("DELETE FROM tools WHERE id=?", (int(text),))
        context.user_data.pop("admin_state", None)
        await update.effective_message.reply_text("✅ Tool deleted." if cur.rowcount else "❌ Tool ID nahi mila.",
                                                   reply_markup=admin_keyboard())
    elif state == "edit_id":
        if not text.isdigit():
            await update.effective_message.reply_text("Numeric Tool ID bhejo.")
            return
        with db() as con:
            row = con.execute("SELECT id,title FROM tools WHERE id=?", (int(text),)).fetchone()
        if not row:
            await update.effective_message.reply_text("❌ Tool ID nahi mila.")
            context.user_data.pop("admin_state", None)
            return
        context.user_data["edit_tool_id"] = int(text)
        context.user_data["admin_state"] = STATE_EDIT_DESC
        await update.effective_message.reply_text(f"Tool: {row['title']}\nNew description bhejo:")
    elif state == STATE_EDIT_DESC:
        context.user_data["edit_description"] = text
        context.user_data["admin_state"] = STATE_EDIT_URL
        await update.effective_message.reply_text("New tool URL bhejo (same rakhna ho to -):")
    elif state == STATE_EDIT_URL:
        tool_id = context.user_data.pop("edit_tool_id")
        desc = context.user_data.pop("edit_description")
        if text == "-":
            with db() as con:
                con.execute("UPDATE tools SET description=? WHERE id=?", (desc, tool_id))
        elif re.match(r"^https?://\S+$", text):
            with db() as con:
                con.execute("UPDATE tools SET description=?,url=? WHERE id=?", (desc, text, tool_id))
        else:
            await update.effective_message.reply_text("❌ Invalid URL. Edit cancel kar diya.")
            context.user_data.pop("admin_state", None)
            return
        context.user_data.pop("admin_state", None)
        await update.effective_message.reply_text("✅ Tool updated.", reply_markup=admin_keyboard())
    elif state in (STATE_BAN_ID, STATE_UNBAN_ID, STATE_ADD_ADMIN, STATE_REMOVE_ADMIN):
        if not text.isdigit():
            await update.effective_message.reply_text("Numeric Telegram user ID bhejo.")
            return
        target = int(text)
        if state == STATE_BAN_ID:
            with db() as con:
                con.execute("INSERT OR IGNORE INTO users(user_id,joined_at) VALUES(?,?)",
                            (target, datetime.now(timezone.utc).isoformat()))
                con.execute("UPDATE users SET is_banned=1 WHERE user_id=?", (target,))
            result = f"✅ User {target} banned."
        elif state == STATE_UNBAN_ID:
            with db() as con:
                con.execute("UPDATE users SET is_banned=0 WHERE user_id=?", (target,))
            result = f"✅ User {target} unbanned."
        elif state == STATE_ADD_ADMIN:
            with db() as con:
                con.execute("INSERT OR IGNORE INTO admins(user_id,added_by,added_at) VALUES(?,?,?)",
                            (target, user.id, datetime.now(timezone.utc).isoformat()))
            result = f"✅ Admin {target} added."
        else:
            if target == OWNER_ID:
                result = "❌ Owner admin ko remove nahi kar sakte."
            else:
                with db() as con:
                    con.execute("DELETE FROM admins WHERE user_id=?", (target,))
                result = f"✅ Admin {target} removed."
        context.user_data.pop("admin_state", None)
        await update.effective_message.reply_text(result, reply_markup=admin_keyboard())
    elif state == STATE_FORCE_JOIN:
        channels = [] if text.upper() == "NONE" else [x.strip() for x in text.split(",") if x.strip()]
        if any(not x.startswith("@") for x in channels):
            await update.effective_message.reply_text("❌ Har channel @username format mein bhejo, jaise @mychannel.")
            return
        set_setting("force_join", ",".join(channels))
        context.user_data.pop("admin_state", None)
        await update.effective_message.reply_text("✅ Force join updated: " + (", ".join(channels) or "Disabled"),
                                                   reply_markup=admin_keyboard())
    elif state == STATE_BROADCAST:
        context.user_data.pop("admin_state", None)
        with db() as con:
            ids = [r["user_id"] for r in con.execute("SELECT user_id FROM users WHERE is_banned=0").fetchall()]
        sent, failed = 0, 0
        status = await update.effective_message.reply_text("📢 Broadcast start ho gaya...")
        for uid in ids:
            try:
                await context.bot.copy_message(chat_id=uid, from_chat_id=update.effective_chat.id,
                                               message_id=update.effective_message.message_id)
                sent += 1
            except TelegramError:
                failed += 1
        await status.edit_text(f"✅ Broadcast complete!\nDelivered: {sent}\nFailed: {failed}",
                               reply_markup=admin_keyboard())


async def admin_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await gate(update, context, require_join=False):
        return
    if not is_admin(update.effective_user.id):
        await update.effective_message.reply_text("⛔ Admin only.")
        return
    await update.effective_message.reply_text("👑 Admin Panel:", reply_markup=admin_keyboard())


async def post_init(app: Application):
    me = await app.bot.get_me()
    log.info("%s started as @%s", BOT_NAME, me.username)


def main():
    init_db()
    app = Application.builder().token(BOT_TOKEN).post_init(post_init).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_cmd))
    app.add_handler(CommandHandler("tools", tools_cmd))
    app.add_handler(CommandHandler("search", search_cmd))
    app.add_handler(CommandHandler("admin", admin_command))
    app.add_handler(CallbackQueryHandler(callback_handler))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, message_handler))
    log.info("Starting %s...", BOT_NAME)
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
