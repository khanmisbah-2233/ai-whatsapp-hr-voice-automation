# AI-Based WhatsApp Voice Automation System for HR Data Management

Professional WhatsApp Business Web bot for HR teams. HR can send Roman Urdu/Urdu voice notes in a WhatsApp group, and the bot can:

- transcribe voice notes with local Whisper
- detect whether the message is data entry, query, update, or new-column request
- save structured HR records into Google Sheets
- add dynamic columns such as Salary, Phone, Status, Joining Date
- update missing information for an existing person
- answer reporting questions from Google Sheets

## Quick Start

```powershell
.\venv\Scripts\activate
pip install -r requirements.txt
python -m hr_voice_bot.cli doctor
python -m hr_voice_bot.bot
```

The bot opens WhatsApp Web with Selenium. Keep that Chrome window open while the bot is running.

## Google Sheet Setup

1. Put your service-account JSON file in the project root as `credentials.json`.
2. Share the Google Sheet with the service account email as `Editor`.
3. Set these in `.env`:

```env
STORAGE_BACKEND=google_sheets
GOOGLE_SPREADSHEET_ID=your_sheet_id
GOOGLE_WORKSHEET_NAME=Sheet1
GOOGLE_CREDENTIALS_PATH=credentials.json
```

Run:

```powershell
python -m hr_voice_bot.cli doctor
```

If it says `Google Sheets connection: OK`, storage is connected.

## WhatsApp Usage

Run:

```powershell
python -m hr_voice_bot.bot
```

Examples:

- `Aaj Bilal web development register hua`
- `Sara data science aur salary 50000`
- `google sheet mein salary ka column add karo`
- `Zain ka supervisor Usman hai`
- `Data Science ke kitne students hain?`
- `Ali kis field mein registered hai?`

## Groq Llama API

This project supports Llama through Groq's OpenAI-compatible Chat Completions API.

Create a Groq API key, then set:

```env
LLM_ENABLED=true
LLM_PROVIDER=groq
GROQ_MODEL=llama-3.3-70b-versatile
GROQ_API_KEY=your_groq_api_key
```

Run:

```powershell
python -m hr_voice_bot.cli doctor
```

When enabled, the flow becomes:

```text
WhatsApp voice -> Whisper text -> Groq Llama JSON action -> Google Sheet action
```

If Groq is unavailable or the key is missing, the bot automatically falls back to the rule-based parser.

## Important Notes

- Selenium uses WhatsApp Web/Business Web, so UI changes can require selector updates.
- For a more enterprise-grade deployment, use the official WhatsApp Business Cloud API instead of browser automation.
- `WHATSAPP_WELCOME_ON_START=false` is default so old chats are not spammed when the bot restarts.
- The bot marks existing incoming messages as seen on startup, so previous voice notes should not be processed again.
