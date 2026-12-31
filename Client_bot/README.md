# APEX Telegram Bot

## Security

- Keep the repository private while reviewing its contents.
- Never commit `.env`, Telegram bot tokens, SQLite databases, backups, logs, customer exports, or generated PDFs/XLSX files.
- If a real bot token or customer database was ever committed to a public repository, rotate the token with BotFather and treat the exposed database as compromised. Removing a file in a later commit does not erase it from Git history.
- The root `.gitignore` excludes common local secrets and runtime data. Verify the GitHub commit history separately.

## Local setup

1. Use Python 3.11 or newer.
2. Open a terminal in this directory.
3. Create and activate a virtual environment.
4. Install dependencies:

   ```bash
   python -m pip install -r requirements.txt
   ```

5. Copy `.env.example` to `.env`.
6. Set `BOT_TOKEN` and `ADMIN_CHAT_ID` in `.env`. Do not share that file.
7. Create the runtime directories if they do not exist:

   ```bash
   mkdir -p data backups logs
   ```

8. Start the bot:

   ```bash
   python main.py
   ```

## Current repository audit notes

The current Git tree does not contain the `services/` package, while the code imports:

- `services.calendar_svc` from `handlers/lead_flow.py`
- `services.analytics_svc` from `handlers/admin_extra.py`
- `services.messaging_svc` from `handlers/admin_extra.py`

These modules must be restored from the working bot before the application can be considered complete or startup-tested. Do not replace them with empty stubs: their functions are used by live workflows.

## Data handling

The SQLite database is runtime state and must remain outside Git. Back it up using the bot's own backup mechanism and store backups in a private location with restricted access. Test restoration on a copy, never on the only production database.
