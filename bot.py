import os
import logging
import sqlite3
from datetime import datetime, timezone

from telegram import (
    Update, InlineKeyboardButton, InlineKeyboardMarkup,
    ReplyKeyboardMarkup, KeyboardButton
)
from telegram.ext import (
    Application, CommandHandler, CallbackQueryHandler,
    MessageHandler, ContextTypes, filters
)

# =========================================================
# CONFIG
# Set BOT_TOKEN and ADMIN_IDS in your hosting environment.
# Example:
# BOT_TOKEN = "123456:ABC..."
# ADMIN_IDS = "123456789,987654321"
# =========================================================
BOT_TOKEN = os.getenv("BOT_TOKEN", "PASTE_BOT_TOKEN_HERE")
ADMIN_IDS_RAW = os.getenv("9260949324", "7431977992")
DB_PATH = os.getenv("DB_PATH", "file_store.db")
PAGE_SIZE = 8

logging.basicConfig(
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    level=logging.INFO
)
logger = logging.getLogger("file-store")


def parse_admin_ids(raw: str) -> set[int]:
    result = set()
    for item in raw.split(","):
        item = item.strip()
        if item.isdigit():
            result.add(int(item))
    return result


ADMIN_IDS = parse_admin_ids(ADMIN_IDS_RAW)


def db():
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    return con


def init_db():
    with db() as con:
        con.execute("""
            CREATE TABLE IF NOT EXISTS files (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                file_id TEXT NOT NULL,
                file_type TEXT NOT NULL,
                file_name TEXT,
                file_size INTEGER DEFAULT 0,
                added_by INTEGER NOT NULL,
                added_at TEXT NOT NULL
            )
        """)
        con.execute("""
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                first_name TEXT,
                username TEXT,
                joined_at TEXT NOT NULL
            )
        """)


def is_admin(user_id: int) -> bool:
    return user_id in ADMIN_IDS


def main_keyboard(user_id: int):
    rows = [
        [KeyboardButton("📁 Browse Files"), KeyboardButton("🔎 Search Files")],
        [KeyboardButton("ℹ️ Help")]
    ]
    if is_admin(user_id):
        rows.append([KeyboardButton("🛠 Admin Panel")])
    return ReplyKeyboardMarkup(rows, resize_keyboard=True)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    with db() as con:
        con.execute("""
            INSERT INTO users(user_id, first_name, username, joined_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                first_name=excluded.first_name,
                username=excluded.username
        """, (
            user.id, user.first_name or "", user.username or "",
            datetime.now(timezone.utc).isoformat()
        ))

    msg = (
        "👋 Welcome to the File Store!\n\n"
        "📁 Browse Files — store me available files dekho.\n"
        "🔎 Search Files — file ka naam search karo.\n"
    )
    if is_admin(user.id):
        msg += (
            "\n🛠 Admin: koi bhi document, photo, video ya audio "
            "seedha yahan bhejo. File automatically store me add ho jayegi."
        )
    await update.message.reply_text(msg, reply_markup=main_keyboard(user.id))


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = (
        "📚 File Store Help\n\n"
        "• /start — main menu\n"
        "• /files — files list\n"
        "• /search keyword — file search\n"
        "• /stats — store statistics (admin)\n"
        "• /delete FILE_ID — file delete (admin)\n\n"
        "Admin upload: document/photo/video/audio ko bot chat me direct send karo. "
        "Caption optional hai; caption ko file title banaya jayega."
    )
    await update.message.reply_text(text, reply_markup=main_keyboard(update.effective_user.id))


async def save_upload(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    message = update.message

    if not is_admin(user.id):
        await message.reply_text("⛔ Sirf admin files upload kar sakta hai.")
        return

    file_id = None
    file_type = None
    file_name = None
    file_size = 0

    if message.document:
        media = message.document
        file_id, file_type = media.file_id, "document"
        file_name = media.file_name
        file_size = media.file_size or 0
    elif message.photo:
        media = message.photo[-1]
        file_id, file_type = media.file_id, "photo"
        file_name = "photo.jpg"
        file_size = media.file_size or 0
    elif message.video:
        media = message.video
        file_id, file_type = media.file_id, "video"
        file_name = media.file_name or "video"
        file_size = media.file_size or 0
    elif message.audio:
        media = message.audio
        file_id, file_type = media.file_id, "audio"
        file_name = media.file_name or media.title or "audio"
        file_size = media.file_size or 0
    elif message.animation:
        media = message.animation
        file_id, file_type = media.file_id, "animation"
        file_name = media.file_name or "animation"
        file_size = media.file_size or 0
    elif message.voice:
        media = message.voice
        file_id, file_type = media.file_id, "voice"
        file_name = "voice.ogg"
        file_size = media.file_size or 0
    else:
        return

    title = (message.caption or "").strip()
    if not title:
        title = file_name or f"{file_type.title()} upload"
    title = title[:180]

    with db() as con:
        cur = con.execute("""
            INSERT INTO files(title, file_id, file_type, file_name, file_size, added_by, added_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (
            title, file_id, file_type, file_name, file_size, user.id,
            datetime.now(timezone.utc).isoformat()
        ))
        file_db_id = cur.lastrowid

    await message.reply_text(
        f"✅ File successfully store me add ho gayi!\n\n"
        f"🆔 File ID: `{file_db_id}`\n"
        f"📄 Name: {title}",
        parse_mode="Markdown"
    )


def files_keyboard(rows, page: int, total: int, prefix: str = "open"):
    buttons = []
    for row in rows:
        title = row["title"]
        if len(title) > 30:
            title = title[:27] + "..."
        buttons.append([InlineKeyboardButton(
            f"📄 {row['id']}. {title}", callback_data=f"{prefix}:{row['id']}"
        )])

    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton("⬅️ Previous", callback_data=f"page:{page-1}"))
    if (page + 1) * PAGE_SIZE < total:
        nav.append(InlineKeyboardButton("Next ➡️", callback_data=f"page:{page+1}"))
    if nav:
        buttons.append(nav)
    return InlineKeyboardMarkup(buttons)


async def show_files(update: Update, context: ContextTypes.DEFAULT_TYPE, page: int = 0):
    offset = page * PAGE_SIZE
    with db() as con:
        total = con.execute("SELECT COUNT(*) FROM files").fetchone()[0]
        rows = con.execute(
            "SELECT id, title FROM files ORDER BY id DESC LIMIT ? OFFSET ?",
            (PAGE_SIZE, offset)
        ).fetchall()

    if not rows:
        text = "📭 Store abhi empty hai." if total == 0 else "Is page par files nahi hain."
        if update.callback_query:
            await update.callback_query.edit_message_text(text)
        else:
            await update.effective_message.reply_text(text)
        return

    text = f"📁 **File Store**\nTotal files: {total}\n\nFile download karne ke liye naam par tap karo:"
    markup = files_keyboard(rows, page, total)
    if update.callback_query:
        await update.callback_query.edit_message_text(text, reply_markup=markup, parse_mode="Markdown")
    else:
        await update.effective_message.reply_text(text, reply_markup=markup, parse_mode="Markdown")


async def files_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await show_files(update, context, 0)


async def search_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        await update.message.reply_text("Use: /search file-name")
        return
    keyword = " ".join(context.args).strip()
    with db() as con:
        rows = con.execute(
            "SELECT id, title FROM files WHERE title LIKE ? OR file_name LIKE ? ORDER BY id DESC LIMIT 30",
            (f"%{keyword}%", f"%{keyword}%")
        ).fetchall()
    if not rows:
        await update.message.reply_text("❌ Is naam se koi file nahi mili.")
        return
    buttons = [[InlineKeyboardButton(
        f"📄 {r['id']}. {r['title'][:45]}", callback_data=f"open:{r['id']}"
    )] for r in rows]
    await update.message.reply_text(
        f"🔎 Search results for: {keyword}",
        reply_markup=InlineKeyboardMarkup(buttons)
    )


async def send_stored_file(query, file_row):
    file_id = file_row["file_id"]
    title = file_row["title"]
    caption = f"📄 {title}\n🆔 File ID: {file_row['id']}"
    kind = file_row["file_type"]

    if kind == "document":
        await query.message.reply_document(file_id, caption=caption)
    elif kind == "photo":
        await query.message.reply_photo(file_id, caption=caption)
    elif kind == "video":
        await query.message.reply_video(file_id, caption=caption)
    elif kind == "audio":
        await query.message.reply_audio(file_id, caption=caption)
    elif kind == "animation":
        await query.message.reply_animation(file_id, caption=caption)
    elif kind == "voice":
        await query.message.reply_voice(file_id, caption=caption)
    else:
        await query.message.reply_text("❌ Ye file type supported nahi hai.")


async def callback_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    data = query.data or ""

    if data.startswith("admin:"):
        if not is_admin(query.from_user.id):
            await query.answer("Admin only.", show_alert=True)
            return
        action = data.split(":", 1)[1]
        if action == "upload":
            await query.message.reply_text(
                "📤 File upload karne ke liye ab isi bot chat me document, photo, video ya audio direct bhejo.\\n"
                "Caption optional hai; caption file ka title banega. Upload hote hi store me add ho jayegi."
            )
        elif action == "files":
            await show_files(update, context, 0)
        elif action == "stats":
            with db() as con:
                total_files = con.execute("SELECT COUNT(*) FROM files").fetchone()[0]
                total_users = con.execute("SELECT COUNT(*) FROM users").fetchone()[0]
                total_size = con.execute("SELECT COALESCE(SUM(file_size),0) FROM files").fetchone()[0]
            await query.message.reply_text(
                f"📊 Store Statistics\\n\\n📁 Files: {total_files}\\n"
                f"👥 Users: {total_users}\\n💾 Uploaded size: {total_size / (1024*1024):.2f} MB"
            )
        elif action == "home":
            await query.message.reply_text("🏠 Main menu ke liye /start bhejo.")
        return

    if data.startswith("page:"):
        try:
            page = max(0, int(data.split(":", 1)[1]))
        except ValueError:
            return
        await show_files(update, context, page)
        return

    if data.startswith("open:"):
        try:
            file_id = int(data.split(":", 1)[1])
        except ValueError:
            await query.message.reply_text("Invalid file ID.")
            return
        with db() as con:
            row = con.execute("SELECT * FROM files WHERE id=?", (file_id,)).fetchone()
        if not row:
            await query.message.reply_text("❌ File store me nahi mili; shayad delete ho chuki hai.")
            return
        await send_stored_file(query, row)


async def admin_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Open the admin panel; this also fixes the undefined admin_command handler."""
    user_id = update.effective_user.id
    if not is_admin(user_id):
        await update.effective_message.reply_text("⛔ Admin only.")
        return

    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton("📤 Upload File", callback_data="admin:upload")],
        [InlineKeyboardButton("📁 Manage / Browse Files", callback_data="admin:files")],
        [InlineKeyboardButton("📊 Store Statistics", callback_data="admin:stats")],
        [InlineKeyboardButton("🏠 Home", callback_data="admin:home")],
    ])
    await update.effective_message.reply_text(
        "🛠️ ADMIN PANEL\\nChoose an action:",
        reply_markup=keyboard
    )


async def stats_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        await update.message.reply_text("⛔ Admin only.")
        return
    with db() as con:
        total_files = con.execute("SELECT COUNT(*) FROM files").fetchone()[0]
        total_users = con.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        total_size = con.execute("SELECT COALESCE(SUM(file_size),0) FROM files").fetchone()[0]
    mb = total_size / (1024 * 1024)
    await update.message.reply_text(
        f"📊 **Store Statistics**\n\n"
        f"📁 Files: {total_files}\n"
        f"👥 Users: {total_users}\n"
        f"💾 Total uploaded size: {mb:.2f} MB",
        parse_mode="Markdown"
    )


async def delete_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not is_admin(update.effective_user.id):
        await update.message.reply_text("⛔ Admin only.")
        return
    if not context.args or not context.args[0].isdigit():
        await update.message.reply_text("Use: /delete FILE_ID")
        return
    file_id = int(context.args[0])
    with db() as con:
        cur = con.execute("DELETE FROM files WHERE id=?", (file_id,))
    if cur.rowcount:
        await update.message.reply_text(f"🗑 File #{file_id} store se delete ho gayi.")
    else:
        await update.message.reply_text("❌ File ID nahi mili.")


async def text_router(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = (update.message.text or "").strip()
    user_id = update.effective_user.id

    if text == "📁 Browse Files":
        await show_files(update, context, 0)
    elif text == "🔎 Search Files":
        await update.message.reply_text("Search ke liye bhejo: /search file-name")
    elif text == "ℹ️ Help":
        await help_command(update, context)
    elif text == "📤 Upload Instructions":
        if is_admin(user_id):
            await update.message.reply_text(
                "📤 Bas document, photo, video, audio ya voice file yahan direct send karo.\n"
                "Caption optional hai. Caption file ka title banega.\n"
                "Upload hote hi file automatically store me add ho jayegi."
            )
    elif text == "📊 Store Stats":
        await stats_command(update, context)
    elif text == "🛠 Admin Panel":
        await admin_command(update, context)


def main():
    if not BOT_TOKEN or BOT_TOKEN == "PASTE_BOT_TOKEN_HERE":
        raise SystemExit("ERROR: BOT_TOKEN set karo.")
    if not ADMIN_IDS:
        raise SystemExit("ERROR: ADMIN_IDS me apna numeric Telegram user ID set karo.")

    init_db()
    app = Application.builder().token(BOT_TOKEN).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_command))
    app.add_handler(CommandHandler("admin", admin_command))
    app.add_handler(CommandHandler("files", files_command))
    app.add_handler(CommandHandler("search", search_command))
    app.add_handler(CommandHandler("stats", stats_command))
    app.add_handler(CommandHandler("delete", delete_command))

    upload_filter = (
        filters.Document.ALL | filters.PHOTO | filters.VIDEO |
        filters.AUDIO | filters.ANIMATION | filters.VOICE
    )
    app.add_handler(MessageHandler(upload_filter, save_upload))
    app.add_handler(CallbackQueryHandler(callback_handler))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, text_router))

    logger.info("File Store bot is running...")
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
