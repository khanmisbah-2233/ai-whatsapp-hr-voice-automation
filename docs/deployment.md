# Deployment Guide

## Local Windows Deployment

1. Activate virtual environment.
2. Install requirements.
3. Put `credentials.json` in the project root.
4. Confirm `.env` values.
5. Run `python -m hr_voice_bot.cli doctor`.
6. Run `python -m hr_voice_bot.bot`.

## Common Commands

```powershell
python -m hr_voice_bot.cli ingest-text "Aaj Ali web development register hua." --date 2026-04-12
python -m hr_voice_bot.cli query "Web development ke kitne students hain?"
python -m hr_voice_bot.cli add-column "google sheet mein salary ka column add karo"
python -m hr_voice_bot.cli whatsapp-clean
python -m hr_voice_bot.bot
```

## Troubleshooting

- Chrome crash / `DevToolsActivePort`: close automation Chrome windows, then run `python -m hr_voice_bot.cli whatsapp-clean`.
- Google 404: wrong spreadsheet ID or service account is not shared as Editor.
- Whisper `WinError 2`: install requirements; `imageio-ffmpeg` provides FFmpeg automatically.
- Voice download popup: Selenium may need browser fallback when WhatsApp does not expose an audio blob. The files are stored in `data/incoming_audio`.
