# PhoneBot — AI Phone Agent (Desktop)

Windows desktop AI call center: answers inbound calls, places outbound campaigns, and texts — powered by local Ollama (qwen2.5:3b), Piper TTS, and faster-whisper STT. Everything runs on the customer's PC; no cloud AI costs.

## What's included in the installer

- PhoneBot desktop app (pywebview window — no browser needed)
- Ollama runtime + qwen2.5:3b model (~1.8 GB, pre-seeded)
- Piper TTS + Amy voice
- faster-whisper (tiny) speech-to-text
- cloudflared tunnel (auto public HTTPS URL for Twilio webhooks)
- SQLite database + dashboard

## Quick start (customer)

1. Run `PhoneBot-Setup-1.0.0.exe`
2. First launch opens **Setup** — enter:
   - Twilio Account SID / Auth Token / Phone number
   - License key from your vendor
   - Business name
3. Click **Start Setup** — tunnel starts, webhooks sync automatically
4. Dashboard opens; add Customers, upload CSVs, make calls

## Requirements

- Windows 10/11 x64
- ~6 GB free disk (models + app)
- Internet (Twilio + first-time license check)
- A paid Twilio account with a voice-capable number

## Repository contents

- Source code, tests, migrations, setup/build configuration, and documentation
  belong in Git.
- Bundled runtime and model assets in `vendor/` and `models/` use Git LFS. Install
  Git LFS before cloning so these assets are downloaded correctly.
- `.env`, local databases, logs, caches, and generated output in
  `installer/Output/`, `dist/`, and `build/` are excluded from Git.
- `PhoneBot.spec`, `.dockerignore`, and `.env.example` are tracked project inputs.
- Do not commit credentials, private signing keys, or the generated installer.
  See `GITHUB_SETUP_INSTRUCTIONS.md` for migration and push steps.

## Data locations

| What | Where |
|------|-------|
| App + models | `C:\Program Files\PhoneBot` (or install dir) |
| Database + FAQ audio + `.env` | `%LOCALAPPDATA%\PhoneBot\` |
| License | embedded in `.env` as `LICENSE_KEY` |

Uninstalling via Add/Remove Programs keeps `%LOCALAPPDATA%\PhoneBot` (call history preserved).

## Security notes

- Dashboard binds `127.0.0.1` only (not exposed to LAN/internet)
- Twilio webhooks verified via `X-Twilio-Signature`
- API requires `X-API-Key` or browser session cookie
- License is machine-bound (Ed25519), one key per Machine ID, no grace period by default
  (`PHONEBOT_LICENSE_GRACE_DAYS=0`). Changing hardware/Machine ID invalidates the key.
- Optional full-duplex voice (`USE_MEDIA_STREAMS=true`) requires the `streaming` + `ai_receptionist`
  licence checkboxes; default `<Gather>` mode works without it.
- Secrets can be stored encrypted in `credentials.enc.json` (master key in
  `%LOCALAPPDATA%\PhoneBot\.master_key`); values are never returned by the API.
- Builds are unsigned: machines with **Smart App Control ON** (Windows 11) may block
  them until reputation accrues — for customer deliveries, code-sign the installer and
  `PhoneBot.exe` with an Authenticode certificate (see SETUP_GUIDE section 8)

## Third-party licenses

See `THIRD_PARTY_NOTICES.md`. Notably:
- **Piper TTS** is GPL-3.0 — source offer available from the vendor
- Ollama is MIT; qwen2.5 is Apache-2.0; whisper/faster-whisper are MIT

## Support

Contact your vendor/reseller.
