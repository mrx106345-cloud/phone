# PhoneBot — Setup Guide (for the person installing on a customer PC)

## 1. Install
Run the installer, accept defaults. Desktop shortcut is optional.

## 2. First launch (Setup wizard)
On first run a Setup window appears. Fill in:

| Field | Where to get it |
|-------|-----------------|
| Machine ID | Shown read-only in the wizard. Send it to the pryonx team to receive a key. |
| Twilio Account SID | console.twilio.com → Account → SID |
| Twilio Auth Token | console.twilio.com → Account → Token (click to reveal) |
| Twilio Phone Number | console.twilio.com → Phone Numbers → a voice-enabled +E.164 number |
| License Key | From pryonx, bound to the Machine ID above, e.g. `PHONE-ABCD-EFGH-IJKL` |
| Business Name | The customer's trading name |

The License Key must be generated for **this** Machine ID. A key from another PC will be rejected
(`wrong-machine`), and editing `.env` to add features or extend the expiry will fail signature
verification.

Click **Start Setup**. The app:
1. Saves config to `%LOCALAPPDATA%\PhoneBot\.env`
2. Starts the AI server on `127.0.0.1:8000`
3. Starts a cloudflare quick tunnel and gets a public HTTPS URL
4. Points the Twilio number's Voice/SMS webhooks at that URL automatically
5. Opens the dashboard

Wait ~10–20 s for the tunnel line in logs if calls don't connect immediately.

## 3. Add a customer
Dashboard → **Customers** → fill name + Twilio number + FAQ → **Create Customer**.
Incoming calls to that number route to that customer's profile.

## 4. Test
- **Inbound:** call the Twilio number from any phone. You should hear the AI greeting.
- **Outbound:** Dial Pad → enter a number → Call Now.
- **CSV:** Upload panel → `phone,name` CSV → queue calls/SMS.

## 5. Troubleshooting

| Symptom | Fix |
|---------|-----|
| "License invalid" / "wrong-machine" | Re-enter correct key in Setup (`/__setup`); the key must be issued for the Machine ID shown on the License Required screen |
| No answer on inbound | Check Twilio number webhook = current tunnel URL (auto on boot; or re-run Setup) |
| Tunnel URL changed | Expected with free tunnels — boot re-syncs webhooks every start |
| AI slow/timeout | Wait for Ollama warm-up (~20 s first call); check `qwen2.5:3b` present in `vendor\ollama-models` |
| Dashboard blank | Server starting; wait 15 s and reopen from tray/shortcut |
| Port 8000 busy | Change `PORT` in `%LOCALAPPDATA%\PhoneBot\.env`, restart app |
| "An application control policy has blocked this file" | See section 8 (Smart App Control) |

## 6. License expiry
Subscription runs for the period sold (days/months/years) from issue. There is **no grace
period by default** (`PHONEBOT_LICENSE_GRACE_DAYS=0`). After expiry the app shows
**License Required** with the Machine ID — contact pryonx for a renewal key.

## 7. Uninstall
Add/Remove Programs → PhoneBot → Uninstall.
Keeps `%LOCALAPPDATA%\PhoneBot` (database). Delete that folder manually for full removal.

## 8. Smart App Control (Windows 11)

Windows 11 with **Smart App Control ON** (common on fresh installs) blocks unsigned
software with: *"An application control policy has blocked this file"*.

- **First, retry the action** — Windows reputation checks often allow the second attempt.
- **Recommended:** use vendor builds signed with an Authenticode certificate — they pass
  Smart App Control always.
- **Alternative:** turn Smart App Control **Off** (Windows Security → App & browser
  control → Smart App Control). Warning: this is a one-way switch — it cannot be turned
  back on without reinstalling Windows.

Firewall prompts on first launch: allow access (the app's local server binds
`127.0.0.1` only; outbound traffic is Twilio + the tunnel).
