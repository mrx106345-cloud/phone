#!/usr/bin/env python3
"""
Twilio Service - Voice and SMS operations wrapper.
Production hardened: lazy env, client re-init, logging, input validation.
Uses Piper TTS + Media Streams for natural voice.
"""
import os
import logging
import base64
from twilio.rest import Client
from twilio.twiml.voice_response import VoiceResponse, Connect, Start, Stream, Say, Gather

logger = logging.getLogger("phone_agent.twilio")

_client = None


def get_twilio_config():
    return (
        os.getenv("TWILIO_ACCOUNT_SID", ""),
        os.getenv("TWILIO_AUTH_TOKEN", ""),
        os.getenv("TWILIO_PHONE_NUMBER", ""),
        os.getenv("SERVER_URL", "http://localhost:8000"),
    )


def get_twilio_numbers():
    """Pool for outbound 1/sec per number sharding (10M: N numbers = N CPS global)."""
    raw = os.getenv("TWILIO_PHONE_NUMBERS", "")
    if raw.strip():
        nums = [n.strip() for n in raw.split(",") if n.strip()]
        if nums:
            return nums
    # Fallback single number
    _, _, single, _ = get_twilio_config()
    return [single] if single else []


import random
_twilio_rr_idx = 0

def get_next_from_number():
    global _twilio_rr_idx
    pool = get_twilio_numbers()
    if not pool:
        return ""
    # Round-robin for even 1/sec per number distribution
    idx = _twilio_rr_idx % len(pool)
    _twilio_rr_idx += 1
    return pool[idx]


def get_client():
    global _client
    sid, token, _, _ = get_twilio_config()
    if _client is None:
        if not sid or not token:
            logger.warning("Twilio client requested but SID/TOKEN not configured")
        _client = Client(sid, token)
    return _client


def reset_client():
    """Force re-init (useful after env reload in tests)."""
    global _client
    _client = None


def make_outbound_call(phone, webhook_url=None):
    """Initiate an outbound call via Twilio. 1/sec per number queue - round-robin pool for 10M scale."""
    _, _, _, server_url = get_twilio_config()
    from_number = get_next_from_number()
    if not from_number:
        # Fallback try single
        _, _, single, _ = get_twilio_config()
        from_number = single
    if not from_number:
        raise RuntimeError("TWILIO_PHONE_NUMBER / TWILIO_PHONE_NUMBERS not configured")
    if not webhook_url:
        webhook_url = f"{server_url.rstrip('/')}/voice-outbound"
    status_callback = f"{server_url.rstrip('/')}/call-status"
    client = get_client()
    logger.info(f"Initiating outbound call to {phone} via {from_number}")
    return client.calls.create(
        to=phone,
        from_=from_number,
        url=webhook_url,
        status_callback=status_callback,
        status_callback_event=["initiated", "ringing", "answered", "completed"],
    )


def send_sms(phone, message):
    """Send an SMS via Twilio. Uses pool round-robin for high-volume SMS."""
    _, _, _, server_url = get_twilio_config()
    from_number = get_next_from_number()
    if not from_number:
        _, _, single, _ = get_twilio_config()
        from_number = single
    if not from_number:
        raise RuntimeError("TWILIO_PHONE_NUMBER / TWILIO_PHONE_NUMBERS not configured")
    if not message or not message.strip():
        raise ValueError("SMS body cannot be empty")
    if len(message) > 1600:
        logger.warning(f"SMS body truncated from {len(message)} to 1600 chars")
        message = message[:1600]
    client = get_client()
    logger.info(f"Sending SMS to {phone}")
    return client.messages.create(
        to=phone,
        from_=from_number,
        body=message,
        status_callback=f"{server_url.rstrip('/')}/sms-status",
    )


def create_greeting_twiml(greeting_text):
    """Create TwiML for answering an incoming call with a greeting using Media Streams."""
    from services.ssml_processor import process_for_piper
    
    # Process text for natural prosody
    processed_text = process_for_piper(greeting_text)
    
    # Use absolute URL for Twilio webhook
    _, _, _, server_url = get_twilio_config()
    action_url = f"{server_url.rstrip('/')}/process-speech"
    
    response = VoiceResponse()
    gather = Gather(
        input="speech",
        timeout=5,
        language="en-US",
        action=action_url,
        method="POST",
        speech_timeout="auto",
    )
    gather.say(processed_text[:1000])
    response.append(gather)
    response.say("I'm sorry, I didn't hear you. Goodbye.")
    response.hangup()
    return str(response)


def create_response_twiml(response_text, action="/process-speech", fallback_redirect=None):
    """Create TwiML with Gather for continuing conversation."""
    from services.ssml_processor import process_for_piper
    
    processed_text = process_for_piper(response_text)
    
    # Use absolute URL for Twilio webhook
    _, _, _, server_url = get_twilio_config()
    if action.startswith("/"):
        action = f"{server_url.rstrip('/')}{action}"
    
    response = VoiceResponse()
    gather = Gather(
        input="speech",
        timeout=5,
        language="en-US",
        action=action,
        method="POST",
        speech_timeout="auto",
    )
    gather.say(processed_text[:1000])
    response.append(gather)
    response.say("I'm sorry, I didn't catch that. Goodbye.")
    response.hangup()
    return str(response)


def create_play_twiml(play_url, action="/process-speech"):
    """Create TwiML that PLAYS a pre-synthesized file (FAQ instant tier, <400ms)
    inside <Gather> so the conversation continues. Falls back to Say+hangup."""
    _, _, _, server_url = get_twilio_config()
    if action.startswith("/"):
        action = f"{server_url.rstrip('/')}{action}"

    response = VoiceResponse()
    gather = Gather(
        input="speech",
        timeout=5,
        language="en-US",
        action=action,
        method="POST",
        speech_timeout="auto",
    )
    gather.play(play_url)
    response.append(gather)
    response.say("I'm sorry, I didn't catch that. Goodbye.")
    response.hangup()
    return str(response)


def create_hangup_twiml(message=None):
    """Create TwiML to say something and hang up."""
    from services.ssml_processor import process_for_piper
    
    response = VoiceResponse()
    if message:
        response.say(process_for_piper(message)[:1000])
    response.hangup()
    return str(response)


def create_escalation_twiml(message, transfer_number):
    """Create TwiML to inform caller and transfer to human."""
    from services.ssml_processor import process_for_piper
    
    response = VoiceResponse()
    response.say(process_for_piper(message)[:1000])
    response.pause(length=2)
    response.say(process_for_piper("Connecting you now. Please hold."))
    response.dial(transfer_number)
    return str(response)


def create_media_stream_twiml(call_sid: str, server_url: str = None) -> str:
    """
    Create TwiML for Twilio Media Streams (WebSocket bidirectional audio).
    
    This enables full streaming: Twilio audio → STT → LLM → TTS → Twilio audio
    """
    from services.twilio_service import get_twilio_config
    
    if server_url is None:
        _, _, _, server_url = get_twilio_config()
    
    ws_url = f"{server_url.rstrip('/')}/media-stream/{call_sid}"
    ws_url = ws_url.replace("http://", "ws://").replace("https://", "wss://")
    
    response = VoiceResponse()
    connect = Connect()
    stream = Stream(
        url=ws_url
    )
    connect.append(stream)
    response.append(connect)
    
    # Fallback to regular TwiML if Media Streams not supported
    response.say("Connecting you to our AI assistant.")
    response.pause(length=1)
    
    return str(response)
