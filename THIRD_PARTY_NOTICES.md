# Third-Party Notices

PhoneBot bundles or depends on the following third-party software:

| Component | Version / notes | License |
|-----------|-----------------|---------|
| Ollama | Windows runtime (ollama-windows-amd64.zip) | MIT |
| qwen2.5:3b (Alibaba) | LLM weights, pre-seeded into OLLAMA_MODELS | Apache-2.0 |
| faster-whisper + CTranslate2 | local STT | MIT (faster-whisper), MIT/BSD (CTranslate2) |
| Systran/faster-whisper-tiny & base models | Hugging Face cache | MIT |
| Piper TTS (rhasspy/piper) + piper-voices (en_US-amy-medium) | local TTS | **GPL-3.0** (piper), voice licenses per piper-voices |
| cloudflared | quick tunnel binary | BSD-3-Clause (Cloudflare) |
| ngrok (optional) | alternate tunnel | ngrok proprietary free tier terms |
| FastAPI / Uvicorn / Starlette | web server | MIT / BSD-3 / BSD-3 |
| Twilio Python helper | Twilio API client | MIT |
| python-dotenv, httpx, pydantic, slowapi | utilities | MIT / BSD / Apache-2.0 / MIT |
| pywebview | desktop window shell | BSD-3-Clause |
| PyInstaller | build-time only (not shipped as a runtime dep of the customer's license) | GPL-2.0 with exception (build tool) |
| cryptography | license signing (Ed25519) | Apache-2.0 OR BSD-3-Clause |
| Inno Setup | installer build tool | Inno Setup freeware license |

## Piper GPL-3.0 notice

This product bundles Piper TTS, which is licensed under the GNU General Public
License v3.0. You may obtain the complete corresponding source code of Piper
(and of this product, to the extent the combination constitutes a derivative
work) from the vendor upon request, or from:
  https://github.com/rhasspy/piper
