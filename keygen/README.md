# pryonx Licence Generator (SELLER ONLY)

**Never ship this folder.** It contains the Ed25519 **private** signing key
(`license_priv.pem`). The product only embeds `vendor/license_pub.pem`.

## First time

```powershell
python keygen\keygen.py --init
```

Creates:

- `keygen\license_priv.pem` — PRIVATE signing key (**back up securely, never distribute**)
- `keygen\license_pub.pem` — public copy
- `vendor\license_pub.pem` — public key embedded in PhoneBot

If you lose `license_priv.pem`, existing keys can no longer be re-signed; if it leaks,
rotate it (new keypair + rebuild the app with the new public key).

## Get the customer's Machine ID

The customer sees it read-only in the PhoneBot Setup wizard (`/__setup`) and on the
**License Required** screen. It is a SHA-256 hash, not raw hardware identifiers.

To print the current PC's id (pryonx machine only):

```powershell
python keygen\keygen.py --machine-id
```

## Generate a key

```powershell
# 30 days, inbound-only AI receptionist + SMS + campaigns
python keygen\keygen.py --machine <CUSTOMER_MACHINE_ID> --days 30 --tier standard `
  --features inbound_only,ai_receptionist,sms,campaigns --output license.key

# per-month / per-year / start date / revoke / unlimited features
python keygen\keygen.py --machine <ID> --months 12
python keygen\keygen.py --machine <ID> --years 1
python keygen\keygen.py --machine <ID> --not-before 2026-12-10T00:00:00Z
python keygen\keygen.py --machine <ID> --revoke
python keygen\keygen.py --machine <ID> --all-features
```

Each feature is a dedicated checkbox (default **off**):

`inbound_only`, `ai_receptionist`, `outbound`, `sms`, `campaigns`, `voicemail`,
`streaming`, `recording`, `escalation`, `kill_switch`, `faq`, `offline_ai`, `hindi`,
`webhooks`, `multi_tenant`, `disposition_reports`, `customers`, `csv_bulk`,
`dashboard`, `admin`, `setup`, `api`, `cloud_ai_optional`

Use `--features a,b,c` and/or flags such as `--sms --campaigns --inbound-only`.
`inbound_only` blocks outbound calls, manual dial, campaigns and the outbound engine.
`ai_receptionist` controls `/voice` and `/process-speech`.

## Rules

- One key = one Machine ID. If the Machine ID changes, verification returns
  `wrong-machine` and the app refuses protected features.
- Expiry is enforced locally (`GRACE_DAYS=0` by default).
- Payload is canonical JSON signed with Ed25519. Editing `.env`/the key breaks the
  signature (`bad-signature`).
- Do **not** commit `license_priv.pem`, do **not** include `keygen/` in
  `PhoneBot.spec`, `dist`, the installer, Docker images or archives.
