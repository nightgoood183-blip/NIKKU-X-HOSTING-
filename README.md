# REHAN HOSTING BOT

Telegram hosting bot source package.

## Files

- `DEVSRC.py` — main bot program
- `requirements.txt` — Python dependencies
- `README.md` — setup instructions

## Requirements

- Python 3.10 or newer
- A Telegram bot token created with BotFather
- Your Telegram numeric user ID for the owner/admin configuration

## Setup

1. Upload all three files to the same folder on your Python host.
2. Install dependencies:

   ```bash
   pip install -r requirements.txt
   ```

3. Set the environment variables in your hosting panel:

   - `BOT_TOKEN` — your new Telegram bot token
   - `OWNER_ID` — owner Telegram numeric ID (the current source has an owner ID configured)
   - `ADMIN_ID` — admin Telegram numeric ID (the current source has an admin ID configured)
   - `ZAPUPI_API_KEY` — optional, only if you use the ZapUPI payment integration
   - `PORT` — optional; defaults to `8081`

4. Start the bot:

   ```bash
   python DEVSRC.py
   ```

## Important security note

A Telegram bot token was embedded in the uploaded source file. It has been removed from
this packaged copy and the program now expects `BOT_TOKEN` to be supplied through the
hosting environment. If that old token was real, revoke it in BotFather and generate a
new one before deploying.

Do not post your bot token publicly or commit it to a public repository.

## Notes

- The bot creates its own `upload_bots/` and `inf/` folders at runtime.
- The SQLite database is stored under `inf/bot_data.db`.
- The source file passed a Python syntax check during packaging. Runtime behavior
  still depends on valid Telegram/payment configuration and the hosting environment.
