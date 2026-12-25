ARSLAN BOT — ASAN SETUP

A) Zaroori security:
Agar aap ne bot token pehle kisi chat ya public jagah par share kiya tha,
BotFather mein /revoke se purana token band karein aur naya token lein.
Token kisi ko na bhejein.

B) Setup:
1. ZIP extract karein.
2. Python 3.10+ install karein.
3. Is folder mein terminal khol kar chalayein:
   pip install -r requirements.txt
4. config_example.py ki copy bana kar uska naam config.py rakhein.
5. Telegram par /myid chalane ke liye bot pehle run karna zaroori nahi:
   apni numeric ID kisi trusted ID checker se lein, ya bot run hone ke baad /myid bhejein.
6. config.py mein BOT_TOKEN aur ADMIN_ID bhar dein.
7. Run:
   python bot.py
8. Bot ko Telegram mein /start bhejein. Owner account se /admin kholein.

ADMIN BUTTONS:
- ADD TOOL: name, description, category aur official URL bhejein.
- EDIT TOOL: list se tool select karein, fields update karein.
- DELETE TOOL: list se tool select karein.
- ADD CATEGORY: nayi category banayein.
- VIEW ALL TOOLS: IDs aur categories dekhein.

Default categories aur links:
Video Editing, AI Tools, YouTube Tools, Photo Editing, PDF & Productivity.
CapCut ka official website link included hai. Pro subscription ke liye official
CapCut app/site use karein; cracked APKs ya fake premium links add na karein.

Note:
Bot ko 24/7 chalane ke liye baad mein hosting/VPS ki zaroorat hogi.
This code is a local starter project; it does not deploy itself.
