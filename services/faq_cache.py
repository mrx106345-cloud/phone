#!/usr/bin/env python3
"""
FAQ Instant Tier - sub-400ms answers for common customer questions.

How it works:
1. match_faq() scores caller speech against keyword entries built from env
   (BUSINESS_SERVICES / BUSINESS_FAQ / BUSINESS_HOURS_*). No LLM call.
2. presynthesize_faq_audio() renders each answer with the Piper pool ONCE
   (Amy voice) into static/audio/faq_<id>.wav at startup (background task).
3. instant_answer() returns (answer_text, public_wav_url) on hit, else (None, None).
   Twilio <Play>s the cached WAV inside <Gather> - most callers hear answers
   in ~200-400ms instead of waiting ~4s for Ollama.

Set FAQ_INSTANT=false to disable (falls back to pure LLM path).
"""
import os
import re
import io
import wave
import logging

logger = logging.getLogger("phone_agent.faq")

import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import paths
AUDIO_DIR = paths.audio_dir()


def _human_hours(customer=None):
    try:
        if customer:
            start = int(customer.get("business_hours_start", 9))
            end = int(customer.get("business_hours_end", 18))
        else:
            start = int(os.getenv("BUSINESS_HOURS_START", "9"))
            end = int(os.getenv("BUSINESS_HOURS_END", "18"))
    except ValueError:
        start, end = 9, 18
    if start == 0 and end >= 23:
        return "We're open 24 hours a day."
    return f"Our hours are {start} to {end}."


def _faq_sentence(hint_words, customer=None):
    """Pull the first BUSINESS_FAQ sentence containing any hint word."""
    faq = (customer.get("business_faq") if customer else None) or os.getenv("BUSINESS_FAQ", "")
    for chunk in faq.split("."):
        item = chunk.strip()
        if item and any(w in item.lower() for w in hint_words):
            return item + "."
    return ""


def build_faq_entries(customer=None):
    """Build instant-answer entries from env or customer. Short texts - spoken aloud."""
    services = (customer.get("business_services") if customer else None) or os.getenv("BUSINESS_SERVICES", "customer support, general inquiries")
    entries = [
        {
            "id": "hours",
            "strong": {"hours", "timing", "timings", "open", "close", "closing"},
            "weak": {"time", "when", "late", "early", "today", "sunday", "saturday", "weekend", "holiday"},
            "answer": _human_hours(customer),
        },
        {
            "id": "services",
            "strong": {"services", "offer", "offers", "provide", "provides"},
            "weak": {"service", "sell", "do", "business", "company", "about", "deal", "work"},
            "answer": f"We offer {services}.",
        },
        {
            "id": "location",
            "strong": {"located", "location", "address", "where"},
            "weak": {"reach", "visit", "office", "downtown", "situated", "direction"},
            "answer": _faq_sentence(["locat", "downtown", "address"], customer) or "Please call us for our location details.",
        },
        {
            "id": "phone",
            "strong": {"phone", "number", "contact", "mobile"},
            "weak": {"call", "reach", "telephone", "digits"},
            "answer": _faq_sentence(["phone", "number"], customer) or "Please call our main line for assistance.",
        },
    ]
    return [e for e in entries if e["answer"]]


def match_faq(speech_text, customer=None):
    """Return best FAQ entry or None. Needs 1 strong or 2+ weak keyword hits."""
    if os.getenv("FAQ_INSTANT", "true").lower() != "true":
        return None
    if not speech_text or not speech_text.strip():
        return None
    words = set(re.findall(r"[a-z]+", speech_text.lower()))
    if not words:
        return None
    best, best_score = None, 0
    for entry in build_faq_entries(customer):
        strong_hits = len(words & entry["strong"])
        weak_hits = len(words & entry["weak"])
        if strong_hits >= 1:
            score = 10 + strong_hits * 5 + weak_hits
        elif weak_hits >= 2:
            score = weak_hits
        else:
            continue
        if score > best_score:
            best, best_score = entry, score
    return best


def faq_wav_path(entry_id):
    return os.path.join(AUDIO_DIR, f"faq_{entry_id}.wav")


def faq_audio_url(entry_id):
    """Public URL for Twilio <Play>. None if the WAV isn't synthesized yet."""
    if not os.path.exists(faq_wav_path(entry_id)):
        return None
    server_url = os.getenv("SERVER_URL", "http://localhost:8000").rstrip("/")
    return f"{server_url}/audio/faq_{entry_id}.wav"


def instant_answer(speech_text, customer=None):
    """(answer_text, wav_url) on instant hit, else (None, None). Microseconds."""
    entry = match_faq(speech_text or "", customer)
    if entry is None:
        return None, None
    url = faq_audio_url(entry["id"])
    if url is None:
        return None, None  # audio not ready yet - let the LLM path handle it
    return entry["answer"], url


def _pcm_to_wav_bytes(pcm, framerate=16000):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(framerate)
        w.writeframes(pcm)
    return buf.getvalue()


async def presynthesize_faq_audio(synthesize_fn):
    """Render all FAQ answers to static/audio/*.wav concurrently. Returns count."""
    import asyncio

    os.makedirs(AUDIO_DIR, exist_ok=True)
    entries = build_faq_entries()

    async def _one(entry):
        path = faq_wav_path(entry["id"])
        if os.path.exists(path) and os.path.getsize(path) > 1000:
            return entry["id"], "cached"
        try:
            pcm = await synthesize_fn(entry["answer"])
            if not pcm:
                return entry["id"], "empty"
            with open(path, "wb") as f:
                f.write(_pcm_to_wav_bytes(pcm))
            return entry["id"], "synthesized"
        except Exception as e:
            logger.warning(f"FAQ presynth failed for {entry['id']}: {e}")
            return entry["id"], "failed"

    results = await asyncio.gather(*[_one(e) for e in entries])
    ok = sum(1 for _, s in results if s in ("cached", "synthesized"))
    for eid, status in results:
        logger.info(f"FAQ audio {eid}: {status}")
    return ok
