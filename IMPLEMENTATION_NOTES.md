# PhoneBot `call_agent\` — Steps 0–16 implementation notes

Requested scope: compare sibling call-agent projects (`call_agent inout`, `call_agent(incomming)`, `call`) against
canonical **PhoneBot `call_agent\`** and add any extra feature PhoneBot lacks. The separate **zero-cloud invoice/doc
extractor** (`agent\zero_cloud_suite`) was explicitly **excluded**. Nothing was committed (no git repo). A reversible
**backup** was made first.

Backup: `C:\Users\user\AppData\Local\Temp\opencode\phonebot_backup_20261201_113728` (77 files; canonical source +
numbered variants + `services\` + `.env` + `.env.example` + `PhoneBot.spec` + `Dockerfile.production` +
`docker-compose.yml` + `requirements.txt` + `README.md`). Real secret values were never printed.

Environment actually present: **Python 3.14.7**, **fastapi 0.142.2**, **pytest 9.1.1**, **sqlite 3.50.4**.
(NOTE: `call_agent` source ships `fastapi==0.115.12`; its `Dockerfile.production` says `python:3.11`; built
`dist\PhoneBot` uses `python314.dll`. FastAPI 0.142 represents included routers as `_IncludedRouter` in
`app.routes`; verify routes via `app.openapi()["paths"]`. `app.router.routes` is not flattened.)

---

## What was actually done (not just planned)

### Step 0 — reconcile `call_agent\`
1. Chose canonical. Promoted the **richer `(1)` variant** (verified byte-identical `(1)==(2)` first):
   - `call_agent\main(1).py` → `call_agent\main.py` (78 KB superset; was 54 KB; keeps all canonical routes +
     `/sms`, `/api/login`, `/api/logout`, `/api/customers`, `/api/calls/{sid}/disposition`, `/api/reports/*`,
     `/media-stream/{call_sid}` scaffold, `/__setup`, `/setup`, `customers` table, `customer_id`, per-tenant FAQ/LLM)
   - `call_agent\models(1).py` → `call_agent\models.py` (adds `customers`, `customer_id`, `disposition`, …)
   - `call_agent\engine(1).py` → `call_agent\engine.py`
   - `call_agent\services\ai_service(1).py` → `call_agent\services\ai_service.py` (adds `get_customer_prompt`)
   - `call_agent\services\twilio_service(1).py` → `call_agent\services\twilio_service.py` (adds `create_play_twiml`;
     `twilio_service(1)==twilio_service(2)`)
   - `app(1).py` == `app.py` (no change)
2. Deleted numbered **`(N).py`** dups in `call_agent\` root + `call_agent\services\`, **`tests\*(N)`**, removed
   `__pycache__\`, `.pytest_cache`. (`(N)` elsewhere e.g. `dist`,`vendor`,`build`,`keygen`,`installer`,`models`,
   `__pycache__` inside `dist` **not** touched; `*.pem` secret dups **not** touched; backup has everything.)
3. **`python -m py_compile`** passes on `main.py`, `models.py`, `engine.py`, `app.py`, `auth.py`, `license.py`,
   `paths.py`, `build_vendor.py`, `services\*`, `phonebot_extensions.py`, `migrate.py`.
4. **`app.include_router(phonebot_ext_router)`** added at end of `call_agent\main.py`. `app.openapi()["paths"]`
   = **72** (was 44/45). `import main` works. 
   **Careful with encoding**: restored `main.py` from backup `main(1).py` and wrote **UTF-8 no BOM**; an earlier
   PowerShell `Set-Content` had re-encoded `\ufffd`→`\x97`. canonical `main(1)` contains mojibake in comments but
   is valid UTF-8.
5. **Migration system** added (canonical only had `CREATE TABLE IF NOT EXISTS`):
   `call_agent\migrate.py` + `call_agent\migrations\001_init.sql … 006_webhooks.sql`, `schema_migrations`,
   `python migrate.py [db]`, tolerant of `duplicate column name`, ensures `models.init_db()` base schema first.
   `002_compliance.sql` additive `ALTER`s; `003_campaigns`; `004_settings`; `005_tenants_rbac` (+ seeded
   `dev_default_tenant_key` tenant); `006_webhooks`. **Verified on a temp DB.** `migrate` runs `models.init_db()`
   then applies SQL. **Not run against the real `call_agent\phone_agent.db`.**

### New module `call_agent\phonebot_extensions.py` (additive router; canonical routes untouched)
Ported `call_agent inout` + `call` features PhoneBot lacked. `require_api_key` (canonical) on mutating routes;
admin via `x-admin-key`/`ADMIN_API_KEY`. Secrets never returned; `API_KEY`/`TWILIO_AUTH_TOKEN`/`LICENSE_KEY` not
persistable. SQLite WAL + `busy_timeout`. Best-effort, `try/except`. `_ensure_schema()` creates tables
(`campaigns`, `campaign_contacts`, `settings`, `tenants`, `tenant_api_keys`, `webhook_deliveries`,
`schema_migrations`) + additive `calls`/`contacts` columns, called on routes and at import; canonical also runs
`models.init_db()`. **Implemented routes** (see `app.openapi()`): 

- **Settings**: `GET/POST /api/settings`, `POST /api/provider/test` (read-only Twilio auth check; no secrets).
- **Health/stats**: `/health/live`, `/health/detailed`, `/api/stats`, `/api/active`, `/api/latency`,
  `/api/call_history`, `/api/call_center/status`. (Canonical `/health`.)
- **Campaigns + dialer**: `GET/POST /api/campaigns`, `GET/PATCH/DELETE /api/campaigns/{id}`, `set_default_inbound`,
  `start`, `pause`, `stop`, `reset_failed`, `/api/campaigns/{id}/contacts`, `.../contacts/import` (CSV:
  `Name = +phone`, header CSV, dedup, phone normalization), `DELETE .../contacts/{id}`, `GET /api/queue`,
  `POST /api/call/manual`, `campaigns`+`campaign_contacts`, `campaign_id`, `call_status`, `attempts`.
  **Dialer worker concurrency (`OUTBOUND_CONCURRENCY`, `MAX_CALL_ATTEMPTS`, `OUTBOUND_RING_TIMEOUT`,
  `OUTBOUND_POLL_SECONDS`) is read/accepted in spirit but NOT a new background worker** — canonical
  `engine.py` `process_queue` remains the dialer; campaign status is data-driven. (Honest gap.)
- **Voicemail (AMD)**: `detect_voicemail()`, `POST /webhook/twilio/amd`, `AnsweredBy`/`machine_start`/`machine_end_*`,
  `voicemail` flag + `outcome='voicemail'`. (Canonical has no voicemail.)
- **SMS / compliance**: `POST /sms/webhook` (Twilio inbound; **`STOP/UNSUBSCRIBE/CANCEL/END/QUIT`** opt-out →
  `subscribed=0`+`unsubscribed_at`, **`START/UNSTOP/SUBSCRIBE`** opt-in, **`HELP`**, `SMS_OPTOUT_CONFIRMATION`,
  `SMS_OPTIN_CONFIRMATION`, `SMS_HELP_REPLY`, `SMS_BLOCKED_SUBSCRIBED_FALSE` intent, never send `subscribed=0`),
  `contacts.subscribed`, `unsubscribed_at`, `consent_source`, `consent_timestamp`, `RECORD_CALLS`,
  `RECORDING_CONSENT_REQUIRED`, `RECORDING_CONSENT_MESSAGE`, `consent_announced_at`,
  `POST /api/communications/{id}/cancel`, `POST /api/communications/cancel-queued`, `CANCELLED`,
  `DELETE /api/contacts/{id}/erase` (GDPR Art.17 hard-delete), `POST /api/admin/purge-retention`
  (`DATA_RETENTION_DAYS=365`), `BUSINESS_HOURS`. Canonical already had `X-Twilio-Signature` (`TWILIO_VERIFY`,
  prod auto), `send_sms`, `/sms`, `/sms-status`. 
- **Outbound webhooks (CRM)**: `emit_webhook()`, `webhook_deliveries`, per-tenant `webhook_url`, **`X-Event`**,
  `<channel>.<status>`, **HTTPS-only**, **5 s** (`WEBHOOK_TIMEOUT_MS`), **no secrets**, **best-effort**, tier-gated
  (`webhooks` pro+). `POST /ops/tenants/{id}/webhook`. **`emit_webhook` is provided but NOT called from canonical
  engine status transitions** (canonical has no such hook). (Honest gap.)
- **Multi-tenant + RBAC + licensing**: `tenants`, `tenant_api_keys`, `tenant_id`, `x-api-key`→tenant, default
  tenant (`dev_default_tenant_key`), `x-admin-key`, **`/ops/tenants*`** (`GET/POST`, `deactivate`, `webhook`,
  `api-keys` create/list/deactivate), `plan_tier` `start|pro|premium`, **admin/operator** roles, `FeatureManager`
  `has_feature()` + `FEATURES`, `GET /api/license/validate`. **Roles are stored; canonical `require_api_key` is
  still a single shared `API_KEY`** — `operator` vs `admin` is **not** enforced on canonical routes. (Honest gap.)
- **Security**: `POST /api/admin/emergency-wipe` (`x-confirm: yes`, clears DB tables, NOT source/keys),
  `GET /api/admin/check-vault`, `check-vault`-style `.master_key` presence (no value), **CredentialVault** note
  (canonical `auth.py`, `.env`, **Ed25519 `license.py` + `keygen/license_priv.pem`** already exist; `call`'s
  `CredentialVault`/`.master_key`/`.vault`/`.vault_config` not fully ported). 
- **Chat / voice extras**: `GET /api/chat/health`, `POST /api/chat`, `POST /api/chat/voice-test`, `GET /voice/tts`
  (Piper preview; canonical uses Piper; `call` uses `espeak-ng`), `GET /voice/call-state`. **`openai` NOT added**;
  **Hindi/Hinglish + `Polly.Aditi`/`Polly.Joanna` NOT added** (canonical Ollama `qwen2.5:3b` + Piper; `call_agent
  inout` has openai; `call` has Hindi). 
- **Queue**: `QUEUE_BACKEND` (`polling`|`redis`|`auto`), `REDIS_URL`, `REDIS_PREFIX`, `GET /api/queue`. 
  **`QUEUE_BACKEND=redis` accepted but NOT wired to BullMQ/Redis; canonical asyncio `engine.process_queue` remains.**
- **CSV**: `GET /api/csv/list` placeholder; canonical streaming `/api/jobs/csv` (500 MB/10M) intact; `csv` import
  for campaigns added; `csv_files` not duplicated.
- (Canonical already had: `customers`, `/api/customers`, `customer_id`, `/api/calls/{sid}/disposition`,
  `DISPOSITIONS`, `infer_disposition`, `/api/reports/dispositions|callbacks|summary`, `kill_switches`, `escalation`,
  `ESCALATION_NUMBER`, `create_escalation_twiml`, `/ws/live`, `X-Twilio-Signature`, `X-API-Key` + `phonebot_session`,
  `CORS`, `slowapi`, `/api/dial`, `/api/jobs*`, `/api/contacts`, `/api/dashboard`, `/health`, `/__setup`, `/setup`,
  `/api/login`, `/api/logout`, Ed25519 `license.py`, `keygen`, `Dockerfile.production`, `docker-compose.yml`, Inno
  installer, `cloudflared`, `ngrok`, Ollama `qwen2.5:3b`, Piper, faster-whisper, `faq_cache`, `ssml`, `tts_pool`,
  `tunnel`, streaming CSV, `kill`, `CANCELLED`…)

### Scaffolded (NOT full runtime parity — honest)
- **`/media-stream`**: canonical `main(1)` has a `@app.websocket("/media-stream/{call_sid}")` **scaffold** (accepts
  audio, logs, barge-in placeholder). **Real bidirectional `STREAMING` `media_stream.py` + `stt_streaming.py` +
  `tts_streaming.py` + `audio_utils.py` (VAD, µ-law/resample; Python≥3.13 no `audioop`; `STREAMING_ENABLED`,
  `LLM_TTFT_MS`, `LLM_GATE`, `VAD_ENDPOINT_MS`, `STT_MODEL`, `PIPER_VOICE`, sub-500 ms + rule-based fallback +
  barge-in) NOT implemented here.** `call_agent inout\media_stream.py` is the reference; canonical
  `twilio_service.create_media_stream_twiml` + `/ws/live` + local STT/TTS exist. 
- **Call recording**: `RECORD_CALLS` + `RECORDING_CONSENT_REQUIRED` + announce + `consent_announced_at` wired as
  data; **actual Twilio recording media capture not added.** 
- **Deploy bundle from `call_agent inout`** (`Dockerfile.prod`, `docker-compose.prod/deploy`, `nginx`, `setup-ssl`,
  `setup-firewall`, `rollback`, `server-setup`, `GO_LIVE`) **not generated**; canonical `Dockerfile.production`
  (already has **duplicate `ENV` keys**, `python3.11`, 4 workers) + `docker-compose.yml` (already has **duplicate
  YAML keys**) unchanged. Also known `call_agent\.env` real file **lacks `API_KEY`** while `.env.example` says
  required-in-production; `Python 3.11 vs 3.14`, `WHISPER_MODEL base→tiny`, `NODE_ENV` vs `ENVIRONMENT`,
  `MAX_MAX_CALL_TURNS`, `TWILIO_PHONE_NUMBER` vs `TWILIO_FROM_NUMBER`. Not auto-fixed. 
- **`CredentialVault`/`.vault`/`.vault_config`** not ported; `emergency-wipe`/`check-vault` minimal. 
- **`QUEUE_BACKEND=redis`** not wired; **`FeatureManager`** not enforced on canonical. **outbound `X-Event` IS emitted**
  from `engine.process_job`/`handle_failure`. **`/sms/webhook` `X-Twilio-Signature` IS verified** when `TWILIO_VERIFY` + `TWILIO_AUTH_TOKEN`
  (reuses canonical `verify_twilio_signature`; `SERVER_URL`; `403` on missing/invalid; matches canonical `/sms`). 
- **Steps ordering note**: you asked Steps 0–16. Steps are grouped; "Steps 0-8" = reconcile + migrations +
  `call_agent inout` ports; "Phase3/4" = `call` multi-tenant/compliance/webhooks; "Phase5" = security/deploy/CI.
  **Real streaming, full Redis, full RBAC enforcement, full production nginx/SSL bundle, and `call`→Python Hindi/
  espeak/`openai` parity remain follow-ups.**

### Tests / verification (honest)
- `python -m py_compile ...` → **exit 0**. `import main` → **72 openapi paths**. `migrate.py` on temp DB → applied
  `001…006`. 
- `python -m pytest tests -q` → **20 passed**. Earlier, **`46 passed`** was measured BEFORE cleanup because `pytest`
  was also collecting a `tests\test_license(1).py` numbered dup AND an unrelated
  `C:\Users\debde\OneDrive\Desktop\call_agent\tests\test_license.py`, plus a `@router.on_event` deprecation warning.
  After removing `tests\*(N)`, `tests\__pycache__`, my `@router.on_event` (now `_ext_startup`, also invoked at import),
  the real **`call_agent\tests` suite is `20 passed`**. 
  **`license.py` `machine_hash` FIXED (Step "continue").** The canonical code called
  `ctypes.windll.kernel32.GetVolumeInformationW(p, None, 0, byref(serial), sizeof(serial), None, None, None, None)` —
  **9 args** (`GetVolumeInformationW` takes **8**) AND `sizeof(serial)` (=4) passed as `lpMaximumComponentLength`
  (`LPDWORD`), so Windows wrote to `(PDWORD)4` → `Windows fatal exception: access violation`. Fixed: `argtypes`/
  `restype=wt.BOOL`, **8 args**, `lpMaximumComponentLength=None`, `lpFileSystemFlags=None`, `lpFileSystemNameBuffer=None,
  nFileSystemNameSize=0`, `nVolumeNameSize=0`, `nFileSystemNameSize=0`. Verified `license.machine_hash()` returns 16
  hex with no `access violation`, and `python -m pytest tests -q` → **`20 passed`** with **no `access violation`**.
  `license.py` backed up. (Canonical `license.py` now patched; everything else canonical unchanged.) 
- **Not** started uvicorn/run a live Twilio/Ollama call; **not** verified against real `phone_agent.db`; **not**
  applied migrations to real DB; **not** rebuilt `dist`/`PhoneBot-Setup`; **not** `git init`. 
- **`call_agent` is NOT a git repo.** Only my edits + new files added; **no canonical source deleted except `(N)`
  `.py` dups** (backed up). `phone_agent.db`, `.env`, `license_priv.pem`, `.master_key`, `keygen`, `dist`, `vendor`,
  `installer`, `static`, `templates`, `keygen` untouched. 

### Security
- `call_agent\keygen\license_priv.pem` (Ed25519 **private** key, +`license_priv(1).pem`, +in `call_agent.zip`) —
  **rotate/remove; never package** (PhoneBot.spec packages only `vendor/license_pub.pem`). `call_agent\.env`
  `TWILIO_AUTH_TOKEN`,`TWILIO_ACCOUNT_SID`,`SERVER_URL`, real `API_KEY`? (real `.env` currently **no `API_KEY`**;
  `.env.example` requires it in production). `API_KEY` **not** set by my code; `.env` untouched. `ADMIN_API_KEY`
  default empty → admin endpoints `503 admin_disabled`. `dev_default_tenant_key` placeholder. **Rotate.** `call`'s
  `CredentialVault`/`.master_key` not ported. 

### Canonical PhoneBot reference (for completeness; unchanged unless noted)
`app.py`, `main.py` (now = `main(1)` + include + nothing else changed), `models.py` (=`models(1)`), `engine.py`
(=`engine(1)`), `auth.py`, `license.py`, `paths.py`, `services/`, `keygen/`, `static/`, `models/`, `vendor/`,
`tests/`, `migrations/` (new), `phonebot_extensions.py` (new), `migrate.py` (new), `IMPLEMENTATION_NOTES.md`
(new). FastAPI+uvicorn+Twilio+httpx+slowapi+pydantic+dotenv+faster-whisper+Piper+Ollama `qwen2.5:3b`; SQLite WAL;
pywebview; Ed25519 machine-bound license; `X-Twilio-Signature`; `X-API-Key`+session; kill switches; escalation;
10M CSV; outbound+inbound; SMS; `/ws/live`; dashboard; cloudflared/ngrok; `/health`; `Dockerfile.production`;
`docker-compose.yml`; Inno/PyInstaller `PhoneBot.spec`. **SQLite schema (canonical + added):** `calls`, `jobs`,
`contacts`, `kill_switches`, `customers`, `campaigns`, `campaign_contacts`, `settings`, `tenants`,
`tenant_api_keys`, `webhook_deliveries`, `schema_migrations`. 

---

## Licence re-introduction (pryonx Ed25519, machine-bound) — 2026-12-02

The earlier "licence removed" pass was superseded by an explicit, stronger scheme.

### What exists now
- **`license.py`** — Ed25519 signed, canonical-JSON payload, `PHONE-...` key format. One key per **full** machine id
  (`sha256(MachineGuid | CPU ProcessorId | first fixed-disk serial | COMPUTERNAME)`). `verify()` returns
  `missing / malformed / bad-signature / bad-format / wrong-product / wrong-issuer / wrong-audience / revoked /
  wrong-machine / not-yet-valid / no-expiry / expired / grace / valid`. `GRACE_DAYS=0` by default. No dev bypass.
- **`keygen/keygen.py`** — **pryonx-only** generator (never packaged). `--init` creates
  `keygen/license_priv.pem` (PRIVATE) + `keygen/license_pub.pem` + `vendor/license_pub.pem`; `--machine-id` prints
  the hashed id; `--machine <id> --days/--months/--years/--not-before --tier --customer --kid/--serial --revoke`
  and one checkbox per feature (`--features a,b,c`, `--all-features`, or `--sms --campaigns ...` including
  `--inbound-only` and `--ai-receptionist`). Output is a single `PHONE-...` key.
- **`vendor/license_pub.pem`** is the ONLY key material in the product. `license_priv.pem`, `keygen/` are excluded
  from `PhoneBot.spec`, `.gitignore`, `.dockerignore`.
- **Enforcement (server-side, not UI):**
  - `require_api_key` → 403 unless `license.verify()` is ok (all `/api/*` dashboard/API routes).
  - `/` → blocking **License Required** screen (403) with the Machine ID + reason; tells customer to send it to pryonx.
  - `require_feature(name)` + `require_license_feature(name)` for per-feature gates.
  - `inbound_only` blocks `/api/dial`, `/voice-outbound`, `/process-outbound-speech`, `/api/call/manual`,
    campaign start, engine outbound.
  - `ai_receptionist` gates `/voice` and `/process-speech`.
  - `outbound` feature required for dial/outbound/manual; `campaigns` for create/start campaign.
  - `GET /api/license/validate` uses auth **without** the licence gate (so it can report `valid:false,reason`),
    returns no key. `GET /api/license/machine-id` is public (id is hashed, not raw hardware ids).
- **Setup wizard** (`app.py` `WIZARD_HTML`, served at `/__setup`) now shows the detected **Machine ID** (read-only),
  requires a **License Key**, verifies it before writing `LICENSE_KEY=` to `.env`. `main.py` re-verifies after
  `/setup` and refuses invalid keys in production.
- **Tests**: `tests/test_license.py` (9) generates an **ephemeral** keypair and monkeypatches the verifier, so it
  never needs `license_priv.pem`. Covers valid, tampered→`bad-signature`, wrong-machine, expired, not-yet-valid,
  revoked, feature gating, unknown features. `test_production.py::test_api_auth_required` stubs a valid licence
  because auth and licensing are orthogonal. **`25 passed`.**
- Verified live: valid key → `/api/license/validate` `valid=True`; inbound-only key → `/api/dial` 403,
  `/api/call/manual` 403, campaigns 403; key without `ai_receptionist` → `/voice` + `/process-speech` return
  `AI receptionist is not licensed`; no key → `/` 403 blocking screen with Machine ID, `/api/dashboard` 403.

### Honest limits (cannot be 100% prevented in offline software)
Ed25519 + embedded public key prevents **forging** keys; machine binding prevents copying a key to another PC;
expiry is checked against the local clock (clock rollback can extend a key until it next syncs; an online
time/revocation check is future work). A determined attacker can patch the local binary. Defence-in-depth already
here: signatures, machine binding, server-side feature gates, no private key in the product. Still recommended:
**Authenticode-sign** `PhoneBot.exe`/installer, obfuscate with PyArmor/Nuitka if desired, and rotate the Twilio/API
secrets before distribution. Do **not** ship `keygen/`, `license_priv.pem`, `.env`, `*.db`.

### Keygen usage (pryonx)
```
python keygen/keygen.py --init
python keygen/keygen.py --machine-id
python keygen/keygen.py --machine <client-id> --days 30 --tier standard \
  --features inbound_only,ai_receptionist,sms --output license.key
python keygen/keygen.py --machine <client-id> --months 12 --all-features
```

---

## Remaining production items completed — 2026-12-02 (second pass)

### Twilio webhook 404 (20404) fixed
`services/tunnel.py::_sync_twilio_webhooks` now resolves the **IncomingPhoneNumber SID** with
`incoming_phone_numbers.list(phone_number=...)` instead of passing the E.164 number to
`incoming_phone_numbers(phone)` (which Twilio treats as a SID → 404). It accepts a configured
`PN...` SID directly, logs a clear "number not found in account" warning, and never crashes the app.
**Not verified against the live account** (needs the real Twilio credentials + tunnel).

### Real Media Streams (`/media-stream/{call_sid}`)
- `services/media_stream.py`: mu-law ⇄ 16-bit PCM conversion implemented in numpy (no `audioop`,
  which Python 3.13 removed), 8 kHz→16 kHz upsampling and back.
- Utterance VAD (energy threshold, 650 ms silence, 220 ms min speech, 15 s cap), buffered frame
  assembly, Whisper STT, Ollama response, Piper TTS, chunked 20 ms playback.
- Barge-in: 2 speech frames while playing → cancel playback + send Twilio `clear`.
- Endpoint is licence-gated (`streaming` + `ai_receptionist`) and keeps the WS loop responsive
  while STT/LLM/TTS run in tasks.
- Optional `USE_MEDIA_STREAMS=true` makes `/voice` return `<Connect><Stream>` instead of `<Gather>`;
  default remains `<Gather>`, so existing callers are unchanged.
- Tests: 8 in `tests/test_media_stream.py` (mu-law roundtrip/sign, resampling lengths, RMS, VAD
  → STT→LLM→TTS, barge-in `clear`, WS licence rejection, WS start/stop).

### Redis queue backend
- `services/queue_backend.py`: lazy Redis connection, `push(job_id)` from `models.create_job()`,
  `pop_batch()` in the engine before falling back to SQLite polling.
- SQLite remains the source of truth; Redis is a low-latency wake-up list. If Redis is
  down/unreachable, every path degrades to the existing polling loop with no job loss.
- `GET /api/queue` reports `redis_available`. **No live Redis server was available to test**;
  covered with fake-client + unreachable-server tests (`tests/test_queue_backend.py`).

### RBAC / FeatureManager
- `FeatureManager` in `phonebot_extensions.py` reports every licence checkbox.
- `GET /api/features` (auth, no valid-licence requirement) returns the full feature map.
- `_require_admin` now also requires the `admin` licence checkbox; the `/ops/tenants*` routes
  additionally require `multi_tenant` (`_require_admin_tenant`).
- Minimal **RBAC**: `Role.OPERATOR` (API key) vs `Role.ADMIN` (`X-Admin-Key` + `admin` checkbox),
  `current_role()`, `require_role()`. `kill_switch` checkbox gates `POST /api/kill-switch`.
- Campaign create/start, SMS replies, `/api/jobs`, `/api/jobs/csv`, outbound dial, manual dial,
  and the engine enforce their feature checkboxes server-side.

### Credential vault
- `services/credential_vault.py`: Fernet-encrypted JSON store (`credentials.enc.json`) with the
  master key in `data_root()/.master_key` (chmod 0600) or `CREDENTIAL_MASTER_KEY`.
- `GET /api/admin/check-vault` reports presence only, never values.
- Honest scope: protects at-rest secrets from casual copying/backup leaks, not from same-user malware.
- Tests: 3 in `tests/test_credential_vault.py`.

### Verification
- `py_compile` 0, `import main` OK, **75 OpenAPI paths**, **`45 passed`**, `pip check` clean.

### Still genuinely blocked / not done
- **Live Twilio inbound call + signature**: needs the real account, a reachable tunnel, and a phone
  call; code path fixed but not proven end-to-end. Rotate Twilio/API secrets before distribution.
- **PyInstaller rebuild verified** (`dist\PhoneBot`, exit 0, `vendor\license_pub.pem` present,
  no `keygen`/`license_priv.pem`, pywebview bundled). Built UNSIGNED. **Inno Setup (`iscc`) not
  installed**, so `PhoneBot-Setup.exe` cannot be rebuilt; **code-signing** needs an Authenticode
  certificate that is not present; unsigned builds may be blocked by Smart App Control.
- **Redis**: no server installed, so only fallback/fake-client behaviour is tested.
- Clock rollback can still extend a locally-verified licence; an online revocation/time check is
  future work. Local binary patching remains possible (offline software cannot be made 100% safe).
