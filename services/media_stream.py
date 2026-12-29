"""Twilio Media Streams: 8 kHz mu-law <-> PCM, VAD, STT->LLM->TTS bridge.

Twilio sends base64 G.711 mu-law frames (20 ms = 160 bytes) at 8 kHz mono.
Local STT expects 16-bit PCM at 16 kHz; Piper TTS returns 16-bit PCM at 16 kHz.
No `audioop` (removed in Python 3.13) - numpy is already a dependency.

The handler is transport-agnostic: give it an async `send(dict)` callback
(usually `websocket.send_text(json.dumps(...))`) plus async stt/llm/tts callables.
"""
import os
import json
import time
import base64
import logging
import asyncio

logger = logging.getLogger("phonebot.media_stream")

try:
    import numpy as np
except Exception:  # pragma: no cover - numpy is required by STT anyway
    np = None

BIAS = 0x84
CLIP = 32635
FRAME_BYTES = 160          # 20 ms of 8 kHz mu-law
FRAME_MS = 20
SAMPLE_RATE = 8000

VAD_THRESHOLD = int(os.getenv("STREAM_VAD_THRESHOLD", "650"))
VAD_SILENCE_MS = int(os.getenv("STREAM_VAD_SILENCE_MS", "650"))
VAD_MIN_SPEECH_MS = int(os.getenv("STREAM_VAD_MIN_SPEECH_MS", "220"))
MAX_UTTERANCE_MS = int(os.getenv("STREAM_MAX_UTTERANCE_MS", "15000"))
PLAY_CHUNK = 160
PLAY_INTERVAL = FRAME_MS / 1000.0


def _decode_one(u: int) -> int:
    u = (~u) & 0xFF
    t = ((u & 0x0F) << 3) + BIAS
    t <<= (u & 0x70) >> 4
    return (BIAS - t) if (u & 0x80) else (t - BIAS)


def _encode_one(sample: int) -> int:
    sign = 0x80 if sample < 0 else 0x00
    if sample < 0:
        sample = -sample
    sample = min(sample, CLIP) + BIAS
    exponent = 7
    mask = 0x4000
    while exponent > 0 and not (sample & mask):
        exponent -= 1
        mask >>= 1
    mantissa = (sample >> (exponent + 3)) & 0x0F
    return (~(sign | (exponent << 4) | mantissa)) & 0xFF


_DECODE = np.array([_decode_one(i) for i in range(256)], dtype=np.int16) if np is not None else None


def mulaw_to_pcm8(data: bytes) -> bytes:
    """8 kHz mu-law -> 8 kHz signed 16-bit PCM (little-endian)."""
    if np is None or not data:
        return b""
    u = np.frombuffer(data, dtype=np.uint8)
    return _DECODE[u].astype(np.int16).tobytes()


def pcm8_to_mulaw(data: bytes) -> bytes:
    """8 kHz signed 16-bit PCM -> 8 kHz mu-law."""
    if np is None or not data:
        return b""
    a = np.frombuffer(data, dtype=np.int16).astype(np.int32)
    sign = np.where(a < 0, 0x80, 0x00)
    a = np.abs(a)
    a = np.minimum(a, CLIP) + BIAS
    exponent = np.full_like(a, 7)
    mask = np.full_like(a, 0x4000)
    for _ in range(7):
        shrink = (exponent > 0) & ((a & mask) == 0)
        exponent = np.where(shrink, exponent - 1, exponent)
        mask = np.where(shrink, mask >> 1, mask)
    mantissa = (a >> (exponent + 3)) & 0x0F
    out = (~(sign | (exponent << 4) | mantissa)) & 0xFF
    return out.astype(np.uint8).tobytes()


def mulaw_to_pcm16k(data: bytes) -> bytes:
    """8 kHz mu-law -> 16 kHz 16-bit PCM (linear interpolation)."""
    if np is None or not data:
        return b""
    u = np.frombuffer(data, dtype=np.uint8)
    pcm8 = _DECODE[u].astype(np.float32)
    if pcm8.size == 0:
        return b""
    n = pcm8.size * 2
    old = np.linspace(0.0, 1.0, pcm8.size, endpoint=False)
    new = np.linspace(0.0, 1.0, n, endpoint=False)
    return np.interp(new, old, pcm8).astype(np.int16).tobytes()


def pcm16k_to_mulaw8k(data: bytes) -> bytes:
    """16 kHz 16-bit PCM -> 8 kHz mu-law (drop every other sample)."""
    if np is None or not data:
        return b""
    a = np.frombuffer(data, dtype=np.int16)
    return pcm8_to_mulaw(a[::2].tobytes())


def rms(pcm: bytes) -> float:
    if np is None or not pcm:
        return 0.0
    a = np.frombuffer(pcm, dtype=np.int16).astype(np.float32)
    if a.size == 0:
        return 0.0
    return float(np.sqrt(np.mean(a * a)))


class MediaStreamSession:
    """One Twilio call's bidirectional audio session.

    send(dict)     : async transport send (already JSON-encoded by caller if needed)
    stt(pcm16k)    : async -> str|None
    llm(history)   : async -> str
    tts(text)      : async -> 16 kHz PCM bytes
    """

    def __init__(self, call_sid: str, send, stt, llm, tts, greeting: str = ""):
        self.call_sid = call_sid
        self._send = send
        self._stt = stt
        self._llm = llm
        self._tts = tts
        self.greeting = greeting
        self.stream_sid = None
        self.history = []
        self._buf = bytearray()
        self._speech_ms = 0
        self._silence_ms = 0
        self._active = False
        self._playing = False
        self._play_task = None
        self._flush_task = None
        self._barge_frames = 0
        self._closed = False

    async def send_json(self, payload: dict):
        await self._send(payload)

    async def _send_media(self, mulaw: bytes):
        if not self.stream_sid or not mulaw:
            return
        await self.send_json({
            "event": "media",
            "streamSid": self.stream_sid,
            "media": {"payload": base64.b64encode(mulaw).decode("ascii")},
        })

    async def clear_audio(self):
        if self.stream_sid:
            await self.send_json({"event": "clear", "streamSid": self.stream_sid})

    async def start(self, stream_sid: str):
        self.stream_sid = stream_sid
        if self.greeting:
            asyncio.create_task(self.speak(self.greeting))

    async def speak(self, text: str):
        if not text:
            return
        try:
            pcm = await self._tts(text)
            await self._play(pcm)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.warning(f"TTS/play failed for {self.call_sid}: {e}")

    async def _play(self, pcm16k: bytes):
        mu = pcm16k_to_mulaw8k(pcm16k)
        if not mu:
            return
        self._playing = True
        try:
            for i in range(0, len(mu), PLAY_CHUNK):
                await self._send_media(mu[i:i + PLAY_CHUNK])
                await asyncio.sleep(PLAY_INTERVAL)
            if self.stream_sid:
                await self.send_json({
                    "event": "mark", "streamSid": self.stream_sid,
                    "mark": {"name": f"done-{int(time.time() * 1000)}"},
                })
        except asyncio.CancelledError:
            raise
        finally:
            self._playing = False

    def _cancel_playback(self):
        t = self._play_task
        if t and not t.done():
            t.cancel()
        self._play_task = None

    async def _barge_in(self):
        self._cancel_playback()
        await self.clear_audio()
        self._playing = False

    async def on_media(self, payload_b64: str):
        if self._closed or not payload_b64:
            return
        try:
            raw = base64.b64decode(payload_b64)
        except Exception:
            return
        if not raw:
            return
        level = rms(mulaw_to_pcm8(raw))
        speech = level >= VAD_THRESHOLD

        if speech and self._playing:
            self._barge_frames += 1
            if self._barge_frames >= 2:
                await self._barge_in()
                self._barge_frames = 0
        elif not speech:
            self._barge_frames = 0

        if speech:
            self._active = True
            self._speech_ms += FRAME_MS
            self._silence_ms = 0
            self._buf.extend(raw)
        elif self._active:
            self._silence_ms += FRAME_MS
            self._buf.extend(raw)

        total_ms = self._speech_ms + self._silence_ms
        if self._active and (
            (self._silence_ms >= VAD_SILENCE_MS and self._speech_ms >= VAD_MIN_SPEECH_MS)
            or total_ms >= MAX_UTTERANCE_MS
        ):
            self._schedule_flush()

    def _schedule_flush(self):
        if self._flush_task and not self._flush_task.done():
            return
        raw = bytes(self._buf)
        self._buf.clear()
        self._speech_ms = 0
        self._silence_ms = 0
        self._active = False
        if not raw:
            return
        self._flush_task = asyncio.create_task(self._flush(raw))

    async def _flush(self, raw_mulaw: bytes):
        try:
            pcm16k = mulaw_to_pcm16k(raw_mulaw)
            text = await self._stt(pcm16k)
            if not text or not text.strip():
                return
            text = text.strip()
            logger.info(f"STT {self.call_sid}: {text[:160]}")
            self.history.append({"role": "user", "content": text})
            reply = await self._llm(self.history)
            if not reply:
                return
            reply = reply.strip()
            self.history.append({"role": "assistant", "content": reply})
            logger.info(f"AI {self.call_sid}: {reply[:160]}")
            self._play_task = asyncio.create_task(self.speak(reply))
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.warning(f"Utterance processing failed for {self.call_sid}: {e}")

    async def handle_event(self, data: dict):
        event = data.get("event")
        if event == "start":
            sid = (data.get("start") or {}).get("streamSid") or data.get("streamSid")
            if sid:
                await self.start(sid)
            logger.info(f"Media stream started: {self.call_sid}")
        elif event == "media":
            await self.on_media((data.get("media") or {}).get("payload", ""))
        elif event == "mark":
            logger.debug(f"Mark {self.call_sid}: {(data.get('mark') or {}).get('name')}")
        elif event == "stop":
            await self.close()

    async def close(self):
        self._closed = True
        self._cancel_playback()
        t = self._flush_task
        if t and not t.done():
            t.cancel()
        self._flush_task = None
