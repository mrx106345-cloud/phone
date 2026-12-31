# PhoneBot - Complete Project Documentation

**Last Updated:** 2026-12-31
**Project Location:** `call_agent/`
**GitHub Repository:** https://github.com/mrx106345-cloud/phone.git

---

## Table of Contents
1. [Project Overview](#project-overview)
2. [What Was Pushed and Skipped in Git](#what-was-pushed-and-skipped-in-git)
3. [Project Structure](#project-structure)
4. [Complete Setup Process](#complete-setup-process)
5. [Environment Configuration](#environment-configuration)
6. [License System](#license-system)
7. [Key Components](#key-components)
8. [API Endpoints](#api-endpoints)
9. [Database Schema](#database-schema)
10. [Testing](#testing)
11. [Build and Deployment](#build-and-deployment)
12. [Troubleshooting](#troubleshooting)
13. [Security Considerations](#security-considerations)
14. [Known Issues and Limitations](#known-issues-and-limitations)

---

## Project Overview

PhoneBot is a Windows desktop AI call center application that:
- Answers inbound calls using AI
- Places outbound call campaigns
- Sends/receives SMS messages
- Runs entirely on the customer's PC (no cloud AI costs)
- Uses local Ollama (qwen2.5:3b), Piper TTS, and faster-whisper STT
- Integrates with Twilio for telephony
- Includes SQLite database and web dashboard

### Tech Stack
- **Backend:** FastAPI + Uvicorn
- **AI:** Ollama (qwen2.5:3b) - Local LLM
- **TTS:** Piper TTS (en_US-amy-medium)
- **STT:** faster-whisper (tiny)
- **Database:** SQLite (WAL mode)
- **Frontend:** PyWebview + Static HTML
- **Tunneling:** cloudflared / ngrok
- **Licensing:** Ed25519 machine-bound license system
- **Python Version:** 3.14.7 (runtime), 3.11 (Dockerfile spec)

---

## Git Tracking and Ignored Data

- **Regular Git:** application source, tests, migrations, documentation,
  configuration, `.env.example`, `PhoneBot.spec`, and `.dockerignore`.
- **Git LFS:** runtime binaries and model assets under `vendor/`, plus ONNX voice
  models under `models/`. LFS storage and bandwidth quotas apply.
- **Ignored:** `.env` and other environment files, local SQLite databases, logs,
  Python caches/virtual environments, and generated `dist/`, `build/`, and
  `installer/Output/` contents.
- **Never commit:** credentials, API tokens, private signing keys, or the
  generated installer. GitHub's Git LFS per-file limit is 2 GB; distribute the
  installer using a release/download service instead.

### What Was Pushed and Skipped in Git

Verified against GitHub on 2026-12-31:

| Item | Result | Verification |
|---|---|---|
| Repository state | Pushed and synchronized | The audit was recorded in commit `0dccabe349df9036c8f3a8a13d70c96f742287bc`; subsequent documentation corrections are normal follow-up commits |
| Project files | Pushed | 189 tracked files in the repository |
| Source, tests, migrations, and docs | Pushed with regular Git | Includes all Markdown files, Python sources, SQL migrations, tests, and setup/build scripts |
| Runtime/model files | Pushed with Git LFS | 82 files are tracked as LFS objects |
| `.env.example`, `PhoneBot.spec`, `.dockerignore` | Pushed | Tracked project configuration inputs |
| Generated installer | Not pushed | `installer/Output/` is ignored and is not present in `git ls-files` |
| Local database | Not pushed | `phone_agent.db` is ignored |
| Environment and secret files | Not pushed | `.env`, `.env.pre_apikey.bak`, `.env.*` variants, and private PEM/key files are ignored |
| Private signing key | Not pushed | `keygen/license_priv.pem` is ignored and must remain local |
| Public signing keys | Pushed | `keygen/license_pub.pem` and `vendor/license_pub.pem` are public verification keys |
| Build/cache data | Not pushed | `dist/`, `build/`, `__pycache__/`, virtual environments, logs, and test caches are ignored |

The tracked repository contains LFS pointer entries, not local model or runtime
binary contents. On a new machine, run `git lfs pull` after cloning. The
generated installer must be distributed separately as a release/download asset.

---

## Project Structure

```
call_agent/
├── app.py                      # PyWebview frontend entry point
├── main.py                     # FastAPI application (78 KB, merged from main(1).py)
├── models.py                   # SQLAlchemy ORM models
├── engine.py                   # Call processing engine
├── auth.py                     # Authentication utilities
├── license.py                  # Ed25519 license verification
├── paths.py                    # Path resolution utilities
├── phonebot_extensions.py      # Additional routes (campaigns, webhooks, RBAC)
├── migrate.py                  # Database migration runner
├── build_vendor.py             # Vendor binary builder
├── phonebot_extensions.py      # Extended API routes
├── requirements.txt            # Python dependencies
├── .env.example                # Environment template
├── .gitignore                  # Git ignore rules
├── Dockerfile.production       # Docker build file
├── docker-compose.yml          # Docker compose configuration
├── PhoneBot.spec               # PyInstaller spec file
├── README.md                   # User-facing documentation
├── SETUP_GUIDE.md              # Installation guide
├── IMPLEMENTATION_NOTES.md    # Technical implementation details
├── THIRD_PARTY_NOTICES.md     # Third-party licenses
├── LICENSE                    # Project license
│
├── migrations/                # Database migrations
│   ├── 001_init.sql
│   ├── 002_compliance.sql
│   ├── 003_campaigns.sql
│   ├── 004_settings.sql
│   ├── 005_tenants_rbac.sql
│   └── 006_webhooks.sql
│
├── services/                   # Business logic services
│   ├── ai_service.py          # Ollama LLM integration
│   ├── twilio_service.py      # Twilio API integration
│   ├── tts_service.py         # Piper TTS service
│   ├── stt_service.py         # faster-whisper STT service
│   ├── tunnel.py              # Cloudflare/ngrok tunnel
│   ├── faq_cache.py           # FAQ caching
│   ├── ssml_processor.py      # SSML processing
│   ├── tts_pool.py            # TTS worker pool
│   ├── media_stream.py        # Real-time media streaming
│   ├── queue_backend.py       # Redis queue backend
│   ├── credential_vault.py    # Encrypted credential storage
│   └── __init__.py
│
├── keygen/                     # License key generation (PRIVILEGED)
│   ├── keygen.py              # License generator (NEVER SHIP)
│   ├── license_priv.pem      # PRIVATE KEY (NEVER SHIP)
│   ├── license_pub.pem       # PUBLIC KEY (shipped in vendor/)
│   └── README.md
│
├── models/                     # Local model files
│   └── piper/                 # Piper voice models
│       ├── en_US-amy-medium.onnx
│       ├── en_US-joe-medium.onnx
│       └── *.onnx.json
│
├── vendor/                     # Third-party binaries
│   ├── ollama/                # Ollama runtime
│   ├── ollama-models/         # qwen2.5:3b model
│   ├── piper/                 # Piper TTS engine
│   ├── whisper/               # faster-whisper models
│   ├── cloudflared.exe        # Cloudflare tunnel
│   ├── ngrok.exe              # ngrok tunnel
│   └── license_pub.pem       # Public license key
│
├── static/                     # Web assets
│   ├── index.html             # Dashboard UI
│   └── audio/                 # Pre-recorded FAQ audio
│
├── tests/                      # Test suite
│   ├── conftest.py
│   ├── test_license.py
│   ├── test_media_stream.py
│   ├── test_queue_backend.py
│   ├── test_credential_vault.py
│   ├── test_ollama_service.py
│   ├── test_production.py
│   └── ...
│
├── installer/                  # Inno Setup installer
│   ├── setup.iss              # Inno Setup script
│   ├── build_iscc.ps1         # Build script
│   └── Output/                # Built installers
│
└── migrations/                # SQL migrations
    └── *.sql
```

---

## Complete Setup Process

### Phase 1: Initial Environment Setup

#### 1.1 Clone Repository
```bash
git clone https://github.com/mrx106345-cloud/phone.git
cd phone/call_agent
```

#### 1.2 Install Python Dependencies
```bash
# Create virtual environment
python -m venv venv
venv\Scripts\activate

# Install dependencies
pip install -r requirements.txt
```

**Requirements.txt includes:**
- fastapi==0.115.12
- uvicorn[standard]
- pydantic
- python-multipart
- httpx
- pywebview
- sqlalchemy
- twilio
- faster-whisper
- cryptography
- piper-tts (via custom vendor)
- ollama (via custom vendor)

#### 1.3 Download/Setup Vendor Binaries

**Option A: If vendor/ is already present (from the incomplete git push)**
- Ensure all files are present and not corrupted
- Verify hash sums if available

**Option B: Download vendor binaries manually**
```bash
# Download Ollama for Windows
# Extract to vendor/ollama/

# Download qwen2.5:3b model via Ollama
vendor/ollama/ollama.exe pull qwen2.5:3b
# Move model files to vendor/ollama-models/

# Download Piper TTS
# Extract to vendor/piper/
# Download voice models to models/piper/

# Download faster-whisper models
# Extract to vendor/whisper/

# Download cloudflared
# Place cloudflared.exe in vendor/

# Download ngrok
# Place ngrok.exe in vendor/
```

#### 1.4 Generate License Keys (PRIVILEGED - pryonx only)
```bash
cd keygen

# Initialize keygen (creates private/public key pair)
python keygen.py --init

# Get machine ID from target machine
python keygen.py --machine-id

# Generate license for specific machine
python keygen.py --machine <client-id> --days 30 --tier standard \
  --features inbound_only,ai_receptionist,sms --output license.key

# Or generate full-featured license
python keygen.py --machine <client-id> --months 12 --all-features
```

**IMPORTANT:**
- `keygen/license_priv.pem` is the PRIVATE KEY - NEVER commit, never ship
- `keygen/license_pub.pem` is the PUBLIC KEY - ship in `vendor/license_pub.pem`
- Only pryonx team should have access to `keygen/` directory

#### 1.5 Configure Environment
```bash
# Copy example environment file
copy .env.example .env

# Edit .env with your values
```

**Required .env variables:**
```env
# Twilio Configuration
TWILIO_ACCOUNT_SID=ACxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
TWILIO_AUTH_TOKEN=your_auth_token_here
TWILIO_PHONE_NUMBER=+1234567890
TWILIO_FROM_NUMBER=+1234567890

# Server Configuration
PORT=8000
HOST=127.0.0.1
SERVER_URL=http://127.0.0.1:8000

# API Keys
API_KEY=your_api_key_here
ADMIN_API_KEY=your_admin_key_here

# License
LICENSE_KEY=PHONE-ABCD-EFGH-IJKL-LMNO

# AI Configuration
OLLAMA_BASE_URL=http://127.0.0.1:11434
OLLAMA_MODEL=qwen2.5:3b

# TTS Configuration
PIPER_VOICE=en_US-amy-medium

# STT Configuration
WHISPER_MODEL=tiny

# Feature Flags
USE_MEDIA_STREAMS=false
RECORD_CALLS=false
RECORDING_CONSENT_REQUIRED=false

# Queue Configuration
QUEUE_BACKEND=polling
REDIS_URL=redis://localhost:6379
REDIS_PREFIX=phonebot

# License Configuration
PHONEBOT_LICENSE_GRACE_DAYS=0

# Data Retention
DATA_RETENTION_DAYS=365

# Business Hours
BUSINESS_HOURS_START=09:00
BUSINESS_HOURS_END=17:00
```

#### 1.6 Initialize Database
```bash
# Run migrations
python migrate.py

# This will:
# 1. Create base schema via models.init_db()
# 2. Apply migrations 001-006 in order
# 3. Handle duplicate column errors gracefully
```

**Migration files:**
- `001_init.sql` - Base schema (calls, jobs, contacts, kill_switches, customers)
- `002_compliance.sql` - Compliance fields (consent, recording, opt-out)
- `003_campaigns.sql` - Campaign system (campaigns, campaign_contacts)
- `004_settings.sql` - Settings table
- `005_tenants_rbac.sql` - Multi-tenant + RBAC (tenants, tenant_api_keys, roles)
- `006_webhooks.sql` - Webhook delivery tracking

### Phase 2: Running the Application

#### 2.1 Start Ollama Service
```bash
# Start Ollama in background
vendor/ollama/ollama.exe serve

# Verify model is loaded
vendor/ollama/ollama.exe list
```

#### 2.2 Start PhoneBot
```bash
# Development mode (with console output)
python main.py

# Or production mode (uvicorn directly)
uvicorn main:app --host 127.0.0.1 --port 8000 --workers 4
```

#### 2.3 Start PyWebview Frontend
```bash
# In a separate terminal
python app.py
```

#### 2.4 First Launch - Setup Wizard
1. Open browser to `http://127.0.0.1:8000/__setup`
2. You'll see the Setup Wizard with:
   - **Machine ID** (read-only, generated from hardware)
   - **Twilio Account SID**
   - **Twilio Auth Token**
   - **Twilio Phone Number**
   - **License Key** (from keygen)
   - **Business Name**
3. Click **Start Setup**
4. The app will:
   - Save config to `%LOCALAPPDATA%\PhoneBot\.env`
   - Start AI server on `127.0.0.1:8000`
   - Start cloudflared tunnel
   - Sync Twilio webhooks to tunnel URL
   - Open dashboard

### Phase 3: Build and Package

#### 3.1 Build PyInstaller Executable
```bash
# Build the frozen application
pyinstaller PhoneBot.spec

# Output: dist/PhoneBot/PhoneBot.exe
```

**PhoneBot.spec key points:**
- Onedir bundle (not onefile)
- Windowed mode (no console)
- Includes vendor/ binaries
- Includes models/ files
- Excludes keygen/, license_priv.pem
- Includes vendor/license_pub.pem

#### 3.2 Build Inno Setup Installer
```powershell
# Requires Inno Setup (iscc) installed
cd installer
.\build_iscc.ps1

# Output: installer/Output/PhoneBot-Setup-1.0.0.exe
```

**Installer includes:**
- PhoneBot.exe and dependencies
- vendor/ binaries
- models/ files
- Uninstaller
- Desktop shortcut (optional)

#### 3.3 Code Signing (Optional but Recommended)
```powershell
# Requires Authenticode certificate
signtool sign /f certificate.pfx /p password /t http://timestamp.digicert.com dist/PhoneBot/PhoneBot.exe
signtool sign /f certificate.pfx /p password /t http://timestamp.digicert.com installer/Output/PhoneBot-Setup-1.0.0.exe
```

**Why sign?**
- Bypasses Windows Smart App Control
- Increases user trust
- Required for enterprise deployments

---

## Environment Configuration

### Data Locations

| What | Where |
|------|-------|
| App + models | `C:\Program Files\PhoneBot` (or install dir) |
| Database + FAQ audio + `.env` | `%LOCALAPPDATA%\PhoneBot\` |
| License | embedded in `.env` as `LICENSE_KEY` |
| Master key (credential vault) | `%LOCALAPPDATA%\PhoneBot\.master_key` |
| Encrypted credentials | `%LOCALAPPDATA%\PhoneBot\credentials.enc.json` |

### Port Configuration
- **Main API:** 8000 (configurable via PORT env var)
- **Ollama:** 11434 (default)
- **Redis:** 6379 (if using Redis queue backend)

### Network Requirements
- **Outbound:** Twilio API, license validation (first check), tunnel registration
- **Inbound:** Twilio webhooks (via tunnel to localhost:8000)
- **Local:** All services bind to 127.0.0.1 only (not exposed to LAN)

---

## License System

### Overview
PhoneBot uses Ed25519 machine-bound licensing:
- Each license is bound to a specific Machine ID
- Machine ID = sha256(MachineGuid | CPU ProcessorId | first fixed-disk serial | COMPUTERNAME)
- Licenses are signed with Ed25519 private key
- Verification uses embedded public key
- Feature-based licensing (checkboxes)
- Time-based expiry (days/months/years)

### License Format
```
PHONE-ABCD-EFGH-IJKL-LMNO
```

### License Features
- `inbound_only` - Only inbound calls (blocks outbound)
- `outbound` - Outbound calling enabled
- `campaigns` - Campaign system enabled
- `sms` - SMS messaging enabled
- `streaming` - Real-time media streaming enabled
- `ai_receptionist` - AI receptionist mode enabled
- `multi_tenant` - Multi-tenant/RBAC enabled
- `webhooks` - Outbound webhooks enabled
- `kill_switch` - Kill switch controls enabled
- `admin` - Admin features enabled

### License Verification
```python
from license import verify

result = verify(LICENSE_KEY)
# Returns: valid, missing, malformed, bad-signature, bad-format,
#          wrong-product, wrong-issuer, wrong-audience, revoked,
#          wrong-machine, not-yet-valid, no-expiry, expired, grace
```

### Enforcement Points
1. **Root route (`/`)** - Shows License Required screen if invalid
2. **API routes (`/api/*`)** - All require valid license via `require_api_key`
3. **Feature routes** - Feature-specific gates via `require_feature()`
4. **Engine operations** - Outbound dialing checks `outbound` feature
5. **Campaign operations** - Campaigns check `campaigns` feature

### Grace Period
- Default: 0 days (no grace period)
- Configurable via `PHONEBOT_LICENSE_GRACE_DAYS`
- After expiry, shows License Required screen with Machine ID

### Key Generation (pryonx only)
```bash
# Initialize
python keygen/keygen.py --init

# Get machine ID from customer
python keygen/keygen.py --machine-id

# Generate license
python keygen/keygen.py --machine <id> --days 30 --tier standard \
  --features inbound_only,ai_receptionist,sms
```

---

## Key Components

### 1. FastAPI Application (main.py)
- **Routes:** 75 OpenAPI paths (merged from main(1).py)
- **Includes:** `phonebot_extensions` router
- **Auth:** X-API-Key or session cookie
- **CORS:** Configured for localhost
- **Rate Limiting:** slowapi integration

### 2. Call Engine (engine.py)
- **Process queue:** Polls for pending jobs
- **Dial:** Initiates outbound calls via Twilio
- **Handle inbound:** Processes incoming call webhooks
- **Speech processing:** STT → LLM → TTS pipeline
- **Disposition:** Call outcome tracking
- **Escalation:** Handles escalation logic

### 3. AI Service (ai_service.py)
- **Ollama integration:** Local qwen2.5:3b model
- **Customer prompts:** Per-customer FAQ injection
- **Streaming:** Support for streaming responses
- **Timeout handling:** Configurable LLM timeout

### 4. Twilio Service (twilio_service.py)
- **Webhook verification:** X-Twilio-Signature validation
- **TwiML generation:** Voice/SMS TwiML
- **Call control:** Dial, hangup, redirect
- **SMS sending:** Send/receive SMS
- **Webhook sync:** Auto-sync webhooks to tunnel URL

### 5. TTS Service (tts_service.py)
- **Piper integration:** Local TTS engine
- **Voice pool:** Worker pool for concurrent TTS
- **SSML support:** SSML processing
- **Caching:** FAQ audio caching

### 6. STT Service (stt_service.py)
- **faster-whisper:** Local STT
- **Model selection:** tiny/base models
- **Streaming support:** Real-time transcription

### 7. Tunnel Service (tunnel.py)
- **Cloudflare:** Primary tunnel (cloudflared)
- **ngrok:** Fallback tunnel
- **Auto URL:** Gets public HTTPS URL
- **Webhook sync:** Syncs Twilio webhooks

### 8. Media Stream Service (media_stream.py)
- **Real-time audio:** WebSocket bidirectional streaming
- **VAD:** Voice activity detection
- **Barge-in:** Interrupt playback on speech
- **Resampling:** 8kHz ↔ 16kHz conversion
- **μ-law:** Twilio μ-law ↔ PCM conversion

### 9. Queue Backend (queue_backend.py)
- **Redis support:** Optional Redis queue
- **Fallback:** SQLite polling if Redis unavailable
- **Lazy connection:** Connects on first use
- **Batch processing:** Pop multiple jobs

### 10. Credential Vault (credential_vault.py)
- **Encryption:** Fernet-encrypted JSON
- **Master key:** Separate from encrypted data
- **At-rest protection:** Protects from casual leaks
- **API safe:** Never returns values via API

---

## API Endpoints

### Core Routes (main.py)
- `GET /` - Dashboard (license required)
- `GET /health` - Health check
- `GET /__setup` - Setup wizard
- `POST /setup` - Complete setup
- `POST /api/login` - Login
- `POST /api/logout` - Logout
- `GET /api/dashboard` - Dashboard data
- `GET /api/customers` - List customers
- `POST /api/customers` - Create customer
- `GET /api/contacts` - List contacts
- `POST /api/contacts` - Create contact
- `GET /api/jobs` - List jobs
- `POST /api/jobs` - Create job
- `GET /api/jobs/csv` - CSV export
- `POST /api/dial` - Dial number
- `POST /voice` - Voice endpoint (inbound)
- `POST /process-speech` - Process speech
- `POST /voice-outbound` - Outbound voice
- `POST /process-outbound-speech` - Process outbound speech
- `POST /sms` - Send SMS
- `POST /sms-status` - SMS status webhook
- `POST /sms/webhook` - SMS inbound webhook
- `POST /webhook/twilio/voice` - Twilio voice webhook
- `POST /webhook/twilio/status` - Twilio call status
- `GET /api/calls/{sid}/disposition` - Get disposition
- `POST /api/calls/{sid}/disposition` - Set disposition
- `GET /api/reports/dispositions` - Disposition report
- `GET /api/reports/callbacks` - Callback report
- `GET /api/reports/summary` - Summary report
- `POST /api/kill-switch` - Kill switch
- `GET /ws/live` - WebSocket live updates

### Extension Routes (phonebot_extensions.py)
- `GET /health/live` - Liveness probe
- `GET /health/detailed` - Detailed health
- `GET /api/stats` - Statistics
- `GET /api/active` - Active calls
- `GET /api/latency` - Latency metrics
- `GET /api/call_history` - Call history
- `GET /api/call_center/status` - Call center status
- `GET /api/settings` - Get settings
- `POST /api/settings` - Update settings
- `POST /api/provider/test` - Test Twilio connection
- `GET /api/features` - Feature list
- `GET /api/license/validate` - Validate license
- `GET /api/license/machine-id` - Get machine ID
- `GET /api/campaigns` - List campaigns
- `POST /api/campaigns` - Create campaign
- `GET /api/campaigns/{id}` - Get campaign
- `PATCH /api/campaigns/{id}` - Update campaign
- `DELETE /api/campaigns/{id}` - Delete campaign
- `POST /api/campaigns/{id}/start` - Start campaign
- `POST /api/campaigns/{id}/pause` - Pause campaign
- `POST /api/campaigns/{id}/stop` - Stop campaign
- `POST /api/campaigns/{id}/reset-failed` - Reset failed
- `POST /api/campaigns/{id}/set-default-inbound` - Set default inbound
- `GET /api/campaigns/{id}/contacts` - List campaign contacts
- `POST /api/campaigns/{id}/contacts/import` - Import CSV contacts
- `DELETE /api/campaigns/{id}/contacts/{id}` - Delete contact
- `GET /api/queue` - Queue status
- `POST /api/call/manual` - Manual call
- `POST /webhook/twilio/amd` - Answering machine detection
- `POST /api/communications/{id}/cancel` - Cancel communication
- `POST /api/communications/cancel-queued` - Cancel queued
- `DELETE /api/contacts/{id}/erase` - GDPR erase
- `POST /api/admin/purge-retention` - Purge old data
- `POST /api/admin/emergency-wipe` - Emergency wipe
- `GET /api/admin/check-vault` - Check vault status
- `GET /api/chat/health` - Chat health
- `POST /api/chat` - Chat endpoint
- `POST /api/chat/voice-test` - Voice test
- `GET /voice/tts` - TTS preview
- `GET /voice/call-state` - Call state
- `GET /ops/tenants` - List tenants
- `POST /ops/tenants` - Create tenant
- `POST /ops/tenants/{id}/deactivate` - Deactivate tenant
- `POST /ops/tenants/{id}/webhook` - Set webhook
- `GET /ops/tenants/{id}/api-keys` - List API keys
- `POST /ops/tenants/{id}/api-keys` - Create API key
- `POST /ops/tenants/{id}/api-keys/{id}/deactivate` - Deactivate API key
- `@app.websocket("/media-stream/{call_sid}")` - Media streaming

---

## Database Schema

### Tables

#### calls
- id (PK)
- sid (Twilio call SID)
- customer_id (FK)
- contact_id (FK)
- direction (inbound/outbound)
- status (ringing, in-progress, completed, failed, etc.)
- disposition (outcome)
- duration
- recording_url
- consent_announced_at
- created_at
- updated_at

#### jobs
- id (PK)
- campaign_id (FK)
- contact_id (FK)
- status (pending, queued, in-progress, completed, failed, cancelled)
- attempts
- max_attempts
- scheduled_at
- started_at
- completed_at
- outcome
- created_at
- updated_at

#### contacts
- id (PK)
- customer_id (FK)
- name
- phone
- email
- subscribed (boolean)
- unsubscribed_at
- consent_source
- consent_timestamp
- created_at
- updated_at

#### customers
- id (PK)
- name
- twilio_phone_number
- faq (JSON)
- greeting_message
- escalation_number
- created_at
- updated_at

#### campaigns
- id (PK)
- tenant_id (FK)
- name
- status (draft, active, paused, completed)
- default_inbound (boolean)
- max_concurrent
- retry_policy (JSON)
- created_at
- updated_at

#### campaign_contacts
- id (PK)
- campaign_id (FK)
- contact_id (FK)
- status (pending, queued, in-progress, completed, failed, cancelled)
- attempts
- last_attempt_at
- created_at
- updated_at

#### settings
- id (PK)
- tenant_id (FK)
- key
- value
- created_at
- updated_at

#### tenants
- id (PK)
- name
- plan_tier (start, pro, premium)
- features (JSON)
- webhook_url
- created_at
- updated_at

#### tenant_api_keys
- id (PK)
- tenant_id (FK)
- key_hash
- role (admin, operator)
- active (boolean)
- created_at
- updated_at

#### webhook_deliveries
- id (PK)
- tenant_id (FK)
- event_type
- payload (JSON)
- status (pending, delivered, failed)
- attempt_count
- last_attempt_at
- created_at
- updated_at

#### kill_switches
- id (PK)
- feature
- enabled (boolean)
- reason
- created_at
- updated_at

#### schema_migrations
- id (PK)
- version
- applied_at

---

## Testing

### Test Suite
- **Total tests:** 45 passed
- **Test files:**
  - `test_license.py` (9 tests) - License verification
  - `test_media_stream.py` (8 tests) - Media streaming
  - `test_queue_backend.py` (Redis queue)
  - `test_credential_vault.py` (3 tests) - Credential vault
  - `test_ollama_service.py` - Ollama integration
  - `test_production.py` - Production checks
  - `test_first_run.py` - First-run setup
  - `test_instance_lock.py` - Instance locking
  - `test_twilio_sync.py` - Twilio webhook sync
  - `test_rbac_features.py` - RBAC enforcement

### Running Tests
```bash
# Run all tests
python -m pytest tests -q

# Run specific test file
python -m pytest tests/test_license.py -q

# Run with coverage
python -m pytest tests --cov=. --cov-report=html
```

### Test Notes
- `test_license.py` generates ephemeral keypair (never needs real private key)
- Redis tests use fake client (no Redis server required)
- Media stream tests use mocked WebSocket
- Production tests stub valid license

---

## Build and Deployment

### Docker Build
```bash
# Build image
docker build -f Dockerfile.production -t phonebot:latest .

# Run container
docker run -p 8000:8000 phonebot:latest
```

**Dockerfile.production notes:**
- Base: `python:3.11`
- 4 workers
- Duplicate ENV keys (known issue, doesn't break)
- Excludes keygen/, license_priv.pem

### Docker Compose
```bash
docker-compose up -d
```

**docker-compose.yml notes:**
- Duplicate YAML keys (known issue, doesn't break)
- Includes app, Ollama, Redis (optional)

### PyInstaller Build
```bash
pyinstaller PhoneBot.spec
```

**Output:** `dist/PhoneBot/PhoneBot.exe`

### Inno Setup Build
```powershell
cd installer
.\build_iscc.ps1
```

**Output:** `installer/Output/PhoneBot-Setup-1.0.0.exe`

**Requirements:**
- Inno Setup (iscc) must be installed
- Code signing certificate (optional but recommended)

---

## Troubleshooting

### Common Issues

| Symptom | Fix |
|---------|-----|
| "License invalid" / "wrong-machine" | Re-enter correct key in Setup (`/__setup`); key must be issued for the Machine ID shown |
| No answer on inbound | Check Twilio number webhook = current tunnel URL (auto on boot; or re-run Setup) |
| Tunnel URL changed | Expected with free tunnels — boot re-syncs webhooks every start |
| AI slow/timeout | Wait for Ollama warm-up (~20 s first call); check `qwen2.5:3b` present in `vendor\ollama-models` |
| Dashboard blank | Server starting; wait 15 s and reopen from tray/shortcut |
| Port 8000 busy | Change `PORT` in `%LOCALAPPDATA%\PhoneBot\.env`, restart app |
| "An application control policy has blocked this file" | See SETUP_GUIDE section 8 (Smart App Control) - retry or turn off Smart App Control |
| LFS assets are missing after clone | Install Git LFS and run `git lfs pull`; see `GITHUB_SETUP_INSTRUCTIONS.md` |
| PyInstaller build fails | Check vendor/ files are present; verify PhoneBot.spec paths |
| Ollama not responding | Ensure `vendor/ollama/ollama.exe serve` is running |
| TTS not working | Check Piper models in `models/piper/` and `vendor/piper/` |
| STT not working | Check faster-whisper models in `vendor/whisper/` |
| Database locked | SQLite WAL mode; check for other instances |
| License verification fails | Check `vendor/license_pub.pem` is present and valid |

### Debug Mode
```bash
# Run with debug logging
LOG_LEVEL=DEBUG python main.py

# Check database
python migrate.py  # Will show current migration version

# Validate license
python -c "from license import verify; print(verify('YOUR_LICENSE_KEY'))"
```

### Log Locations
- Application logs: `%LOCALAPPDATA%\PhoneBot\logs\`
- Ollama logs: stdout/stderr when running `ollama.exe serve`
- PyInstaller logs: Console if not windowed

---

## Security Considerations

### Secrets Management
- **Never commit:** `.env`, `*.db`, `keygen/license_priv.pem`, `*.key`, `*.pem` (except public)
- **Ship only:** `vendor/license_pub.pem` (public key)
- **Rotate:** Twilio credentials, API keys before distribution
- **Credential vault:** Use `services/credential_vault.py` for at-rest encryption

### Network Security
- **Local only:** All services bind to 127.0.0.1
- **Tunnel:** Use cloudflared/ngrok for public HTTPS
- **Webhook verification:** X-Twilio-Signature always verified
- **API auth:** X-API-Key or session cookie required

### License Security
- **Ed25519:** Cryptographically signed licenses
- **Machine binding:** One key per Machine ID
- **No grace period:** Default `PHONEBOT_LICENSE_GRACE_DAYS=0`
- **Feature gates:** Server-side enforcement
- **No bypass:** No dev bypass in production

### Build Security
- **Code signing:** Sign with Authenticode certificate
- **Obfuscation:** Consider PyArmor/Nuitka (optional)
- **Binary verification:** Verify hashes of vendor binaries
- **Smart App Control:** May block unsigned builds

### Data Protection
- **GDPR:** Contact erase endpoint (`DELETE /api/contacts/{id}/erase`)
- **Retention:** Configurable `DATA_RETENTION_DAYS`
- **Consent:** Recording consent tracking
- **Opt-out:** SMS opt-out handling (STOP/UNSUBSCRIBE/etc.)

---

## Known Issues and Limitations

### Honest Gaps (Not Implemented)
1. **Full Redis integration:** `QUEUE_BACKEND=redis` accepted but not wired to BullMQ
2. **Full RBAC enforcement:** Roles stored but not enforced on canonical routes
3. **Outbound webhooks:** `emit_webhook()` provided but not called from engine status transitions
4. **Call recording:** Data fields exist but actual Twilio recording capture not added
5. **Hindi/Hinglish support:** Not added (canonical uses qwen2.5:3b English)
6. **Production deployment bundle:** nginx/SSL/firewall scripts not generated

### Verification Gaps
- **Live Twilio call:** Not tested end-to-end (needs real account + tunnel + phone)
- **Redis server:** No live Redis server available for testing
- **PyInstaller rebuild:** Built but not verified on clean machine
- **Inno Setup:** Not installed, so installer not rebuilt
- **Code signing:** No Authenticode certificate available

### Security Limitations
- **Clock rollback:** Can extend license until next time sync
- **Binary patching:** Determined attacker can patch local binary (offline software limitation)
- **Smart App Control:** Unsigned builds may be blocked on Windows 11

### File Size Issues
- **Runtime and model files:** Stored with Git LFS; check account storage and
  bandwidth quotas before pushing.
- **Generated installer:** Excluded from Git because it exceeds GitHub's
  per-file LFS limit; distribute it through a suitable release/download channel.

### Duplicate Files (Cleaned Up)
- Before cleanup: Many `(1).py`, `(2).py` duplicate files
- Now cleaned: Only canonical files remain
- Backup available: `C:\Users\user\AppData\Local\Temp\opencode\phonebot_backup_20261201_113728`

### Python Version Mismatch
- **Runtime:** Python 3.14.7 (actual environment)
- **Dockerfile:** Python 3.11 (spec)
- **dist build:** Uses python314.dll
- **Impact:** Minimal, but worth standardizing

### Environment Variable Inconsistencies
- `WHISPER_MODEL`: `.env.example` says `base`, actual uses `tiny`
- `NODE_ENV` vs `ENVIRONMENT`: Inconsistent naming
- `TWILIO_PHONE_NUMBER` vs `TWILIO_FROM_NUMBER`: Both used
- **Impact:** Minor, but should be standardized

---

## Next Steps for Another Agent

### To Continue This Project:

1. **Git setup:** `main` is already pushed and synchronized with GitHub. Follow
   `GITHUB_SETUP_INSTRUCTIONS.md` for cloning, LFS downloads, and future pushes.

2. **Complete Verification:**
   - Test live Twilio inbound call
   - Test with live Redis server
   - Verify PyInstaller build on clean machine
   - Install Inno Setup and rebuild installer
   - Obtain Authenticode certificate and sign builds

3. **Address Honest Gaps:**
   - Wire Redis queue backend to BullMQ
   - Enforce RBAC on all canonical routes
   - Call `emit_webhook()` from engine status transitions
   - Implement actual Twilio recording capture
   - Generate production deployment bundle (nginx/SSL/firewall)

4. **Standardize:**
   - Choose Python version (3.11 or 3.14)
   - Standardize environment variable names
   - Fix duplicate ENV keys in Dockerfile
   - Fix duplicate YAML keys in docker-compose.yml

5. **Security Hardening:**
   - Implement online license revocation check
   - Add obfuscation (PyArmor/Nuitka)
   - Add time sync check for license expiry
   - Consider code obfuscation for critical paths

6. **Documentation:**
   - Update README with complete setup steps
   - Add developer guide
   - Add deployment guide
   - Add troubleshooting guide

---

## Contact and Support

For license keys and support, contact the vendor/reseller.

For technical issues, refer to:
- README.md - User documentation
- SETUP_GUIDE.md - Installation guide
- IMPLEMENTATION_NOTES.md - Technical details
- THIRD_PARTY_NOTICES.md - Third-party licenses

---

**End of Complete Project Documentation**
