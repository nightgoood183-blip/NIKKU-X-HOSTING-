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

ADD_NAME, ADD_DESC, ADD_URL, EDIT_PICK, EDIT_NAME, EDIT_DESC, EDIT_URL, DEL_PICK, CAT_NAME = range(9)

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
    return uid == ADMIN_ID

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
        rows.append([InlineKeyboardButton("👑 OWNER ADMIN PANEL", callback_data="admin")])
    return InlineKeyboardMarkup(rows)

def admin_kb():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("➕ ADD TOOL", callback_data="adm:add")],
        [InlineKeyboardButton("✏️ EDIT TOOL", callback_data="adm:edit"),
         InlineKeyboardButton("🗑 DELETE TOOL", callback_data="adm:delete")],
        [InlineKeyboardButton("📂 ADD CATEGORY", callback_data="adm:category")],
        [InlineKeyboardButton("📋 VIEW ALL TOOLS", callback_data="adm:list")],
        [InlineKeyboardButton("🏠 MAIN MENU", callback_data="home")],
    ])

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    remember_user(update)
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

    if data == "home":
        await q.edit_message_text("🏠 <b>ARSLAN BOT — MAIN MENU</b>\nChoose an option:",
                                  parse_mode=ParseMode.HTML, reply_markup=home_kb(uid))
    elif data == "admin":
        if not admin(uid):
            return await q.answer("Owner only.", show_alert=True)
        await q.edit_message_text("👑 <b>OWNER ADMIN PANEL</b>\nOnly your configured Telegram ID can manage this bot.",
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
        await q.edit_message_text(f"🟢 <b>BOT STATUS: ONLINE</b>\n👥 Users: {users}\n🧰 Tools: {count}",
            parse_mode=ParseMode.HTML, reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🏠 MAIN MENU",callback_data="home")]]))
    elif data.startswith("adm:"):
        if not admin(uid):
            return await q.answer("Owner only.", show_alert=True)
        action=data.split(":")[1]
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
        await q.edit_message_text("🗑 Tool deleted successfully.",reply_markup=admin_kb())

async def add_name(update, context):
    if not admin(update.effective_user.id): return ConversationHandler.END
    context.user_data["draft"]["name"]=update.message.text.strip()
    await update.message.reply_text("Send a short description:")
    return ADD_DESC

async def add_desc(update, context):
    context.user_data["draft"]["desc"]=update.message.text.strip()
    cats=categories()
    rows=[[InlineKeyboardButton(name,callback_data=f"choosecat:{cid}")] for cid,name in cats]
    await update.message.reply_text("Choose a category:",reply_markup=InlineKeyboardMarkup(rows))
    return ADD_URL

async def choose_category(update, context):
    q=update.callback_query
    await q.answer()
    if not admin(q.from_user.id): return ConversationHandler.END
    context.user_data["draft"]["cat"]=int(q.data.split(":")[1])
    await q.message.reply_text("Now send the tool's official URL (must start with https://):")
    return ADD_URL

async def add_url(update, context):
    url=update.message.text.strip()
    if not valid_url(url):
        await update.message.reply_text("Invalid link. Send a URL starting with https://")
        return ADD_URL
    d=context.user_data["draft"]
    with connect() as c:
        c.execute("INSERT INTO tools(category_id,name,description,url) VALUES(?,?,?,?)",
                  (d["cat"],d["name"],d["desc"],url))
    context.user_data.pop("draft",None)
    await update.message.reply_text("✅ Tool added successfully!",reply_markup=admin_kb())
    return ConversationHandler.END

async def edit_name(update, context):
    old=context.user_data["edit_old"]
    context.user_data["edit_new"]=[old[0] if update.message.text.strip()=="-" else update.message.text.strip(),
                                   old[1],old[2],old[3]]
    await update.message.reply_text("Send new description, or - to keep it:")
    return EDIT_DESC

async def edit_desc(update, context):
    val=update.message.text.strip()
    if val!="-": context.user_data["edit_new"][1]=val
    await update.message.reply_text("Send new URL, or - to keep it:")
    return EDIT_URL

async def edit_url(update, context):
    val=update.message.text.strip()
    if val!="-":
        if not valid_url(val):
            await update.message.reply_text("Invalid URL. Send https:// link or - to keep current:")
            return EDIT_URL
        context.user_data["edit_new"][2]=val
    name,desc,url,cat=context.user_data["edit_new"]
    with connect() as c:
        c.execute("UPDATE tools SET name=?,description=?,url=?,category_id=? WHERE id=?",
                  (name,desc,url,cat,context.user_data["edit_id"]))
    context.user_data.pop("edit_new",None)
    await update.message.reply_text("✅ Tool updated successfully!",reply_markup=admin_kb())
    return ConversationHandler.END

async def add_category(update, context):
    if not admin(update.effective_user.id): return ConversationHandler.END
    name=update.message.text.strip()
    try:
        with connect() as c: c.execute("INSERT INTO categories(name) VALUES(?)",(name,))
        await update.message.reply_text("✅ Category added.",reply_markup=admin_kb())
    except sqlite3.IntegrityError:
        await update.message.reply_text("That category already exists.")
    return ConversationHandler.END

async def cancel(update, context):
    context.user_data.pop("draft",None)
    await update.message.reply_text("Cancelled.")
    return ConversationHandler.END

async def tools_cmd(update, context):
    remember_user(update)
    await update.message.reply_text("🧰 Choose a category:",reply_markup=InlineKeyboardMarkup([
        [InlineKeyboardButton("OPEN TOOLS",callback_data="categories:0")],
        [InlineKeyboardButton("MAIN MENU",callback_data="home")]]))

async def admin_cmd(update, context):
    if not admin(update.effective_user.id):
        return await update.message.reply_text("⛔ Owner only.")
    await update.message.reply_text("👑 <b>OWNER ADMIN PANEL</b>",parse_mode=ParseMode.HTML,reply_markup=admin_kb())

def valid_url(url):
    try:
        p=urlparse(url)
        return p.scheme in ("https","http") and bool(p.netloc)
    except Exception:
        return False

def main():
    if not TOKEN or TOKEN == "PASTE_BOT_TOKEN_HERE":
        raise RuntimeError("Set BOT_TOKEN in config.py first.")
    if ADMIN_ID <= 0:
        raise RuntimeError("Set your numeric Telegram ADMIN_ID in config.py.")
    init_db()
    app=Application.builder().token(TOKEN).build()

    conv=ConversationHandler(
        entry_points=[CallbackQueryHandler(home_cb,pattern=r"^adm:(add|category)$"),
                      CallbackQueryHandler(home_cb,pattern=r"^pickedit:\d+$")],
        states={
            ADD_NAME:[MessageHandler(filters.TEXT & ~filters.COMMAND,add_name)],
            ADD_DESC:[MessageHandler(filters.TEXT & ~filters.COMMAND,add_desc)],
            ADD_URL:[CallbackQueryHandler(choose_category,pattern=r"^choosecat:\d+$"),
                     MessageHandler(filters.TEXT & ~filters.COMMAND,add_url)],
            EDIT_NAME:[MessageHandler(filters.TEXT & ~filters.COMMAND,edit_name)],
            EDIT_DESC:[MessageHandler(filters.TEXT & ~filters.COMMAND,edit_desc)],
            EDIT_URL:[MessageHandler(filters.TEXT & ~filters.COMMAND,edit_url)],
            CAT_NAME:[MessageHandler(filters.TEXT & ~filters.COMMAND,add_category)],
        },
        fallbacks=[CommandHandler("cancel",cancel)],
        per_user=True, per_chat=True,
    )
    app.add_handler(CommandHandler("start",start))
    app.add_handler(CommandHandler("myid",myid))
    app.add_handler(CommandHandler("tools",tools_cmd))
    app.add_handler(CommandHandler("admin",admin_cmd))
    app.add_handler(conv)
    app.add_handler(CallbackQueryHandler(home_cb))
    app.run_polling(allowed_updates=Update.ALL_TYPES)

if __name__=="__main__":
    main()
