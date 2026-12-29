"""Media Streams audio + session tests (no Twilio, no Whisper/Piper)."""
import asyncio
import base64

import numpy as np

from services.media_stream import (
    MediaStreamSession,
    mulaw_to_pcm8,
    mulaw_to_pcm16k,
    pcm8_to_mulaw,
    pcm16k_to_mulaw8k,
    rms,
)


def _sine_pcm8(ms=20, freq=440, amp=12000):
    n = int(8000 * ms / 1000)
    t = np.arange(n) / 8000.0
    return (amp * np.sin(2 * np.pi * freq * t)).astype(np.int16).tobytes()


def test_mulaw_silence_is_zero():
    assert pcm8_to_mulaw(b"\x00\x00\x00\x00") == b"\xff\xff"
    assert mulaw_to_pcm8(b"\xff\xff") == b"\x00\x00\x00\x00"


def test_mulaw_roundtrip_is_close():
    pcm = _sine_pcm8()
    decoded = mulaw_to_pcm8(pcm8_to_mulaw(pcm))
    a = np.frombuffer(pcm, dtype=np.int16).astype(np.float32)
    b = np.frombuffer(decoded, dtype=np.int16).astype(np.float32)
    err = float(np.sqrt(np.mean((a - b) ** 2)))
    assert err < 1500  # mu-law quantization is coarse but close


def test_resample_lengths():
    pcm16 = _sine_pcm8()  # 160 samples @ 8k
    up = mulaw_to_pcm16k(pcm8_to_mulaw(pcm16))
    assert len(up) == len(pcm16) * 2  # 2x samples, 2 bytes each
    down = pcm16k_to_mulaw8k(up)
    assert len(down) == len(pcm16) // 2  # one mu-law byte per 8 kHz sample


def test_rms_ignores_silence():
    assert rms(b"\x00\x00" * 160) == 0.0
    assert rms(_sine_pcm8()) > 1000


def test_session_vad_stt_llm_tts(monkeypatch):
    sent = []
    calls = {"stt": 0, "llm": 0, "tts": 0}

    async def send(payload):
        sent.append(payload)

    async def stt(pcm16k):
        calls["stt"] += 1
        assert len(pcm16k) > 1000
        return "hello"

    async def llm(history):
        calls["llm"] += 1
        assert history[-1] == {"role": "user", "content": "hello"}
        return "hi there"

    async def tts(text):
        calls["tts"] += 1
        assert text == "hi there"
        return _sine_pcm8(100)

    async def run():
        s = MediaStreamSession("CA1", send, stt, llm, tts)
        await s.handle_event({"event": "start", "start": {"streamSid": "MZ1"}})
        speech = base64.b64encode(pcm8_to_mulaw(_sine_pcm8())).decode()
        silence = base64.b64encode(b"\xff" * 160).decode()
        for _ in range(20):  # 400 ms speech
            await s.handle_event({"event": "media", "media": {"payload": speech}})
        for _ in range(35):  # 700 ms silence -> flush
            await s.handle_event({"event": "media", "media": {"payload": silence}})
        assert s._flush_task is not None
        await s._flush_task
        if s._play_task is not None:
            await s._play_task
        await s.close()

    asyncio.run(run())
    assert calls == {"stt": 1, "llm": 1, "tts": 1}
    assert any(p.get("event") == "media" and p.get("streamSid") == "MZ1" for p in sent)
    assert any(p.get("event") == "mark" for p in sent)


def test_ws_endpoint_rejects_without_streaming_license(monkeypatch):
    """Gate: media stream needs `streaming` + `ai_receptionist`."""
    import main
    import license as lic
    monkeypatch.setattr(lic, "has_feature", lambda name: False)
    monkeypatch.setattr(lic, "ai_receptionist", lambda: True)
    from fastapi.testclient import TestClient
    from starlette.websockets import WebSocketDisconnect

    rejected = False
    with TestClient(main.app) as c:
        try:
            with c.websocket_connect("/media-stream/CA1") as ws:
                ws.receive_text()
        except WebSocketDisconnect:
            rejected = True
    assert rejected


def test_ws_endpoint_start_stop(monkeypatch):
    import main
    import license as lic
    monkeypatch.setattr(lic, "has_feature", lambda name: True)
    monkeypatch.setattr(lic, "ai_receptionist", lambda: True)
    async def _empty_greeting(*a, **k):
        return ""
    monkeypatch.setattr(main, "generate_greeting", _empty_greeting)
    from fastapi.testclient import TestClient
    with TestClient(main.app) as c:
        with c.websocket_connect("/media-stream/CA2") as ws:
            ws.send_json({"event": "start", "start": {"streamSid": "MZ2"}})
            ws.send_json({"event": "stop"})


def test_session_barge_in_sends_clear():
    sent = []

    async def send(payload):
        sent.append(payload)

    async def stt(_):
        return None

    async def llm(_):
        return ""

    async def tts(_):
        return b""

    async def run():
        s = MediaStreamSession("CA2", send, stt, llm, tts)
        await s.start("MZ2")
        s._playing = True  # pretend TTS is playing
        loud = base64.b64encode(pcm8_to_mulaw(_sine_pcm8())).decode()
        await s.on_media(loud)
        await s.on_media(loud)  # 2 frames -> barge-in
        await s.close()

    asyncio.run(run())
    assert any(p.get("event") == "clear" for p in sent)
