#!/usr/bin/env python3
"""
AI Service - Intelligent phone conversation engine.
Low-latency + crash-proof: circuit breaker, semaphore, cache, short timeout.
"""
import os
import re
import time
import asyncio
import logging
import httpx

logger = logging.getLogger("phone_agent.ai")

MAX_CONTEXT_MESSAGES = 6  # minimal for <1s
_http_client = None
_ai_semaphore = None
_greeting_cache = {}  # business_name -> (ts, text)
_greeting_cache_ttl = 300
_greeting_static = None  # pre-warmed static fallback for <50ms

# Circuit breaker state - tuned for inbound multi-concurrent <1s / 1.5s max
_cb_failures = 0
_cb_open_until = 0
_cb_threshold = int(os.getenv("AI_CB_THRESHOLD", "3"))
_cb_cooldown = int(os.getenv("AI_CB_COOLDOWN", "15"))


def get_ollama_config():
    return (
        os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434"),
        os.getenv("OLLAMA_MODEL", "qwen2.5:3b"),
    )


def get_http_client():
    global _http_client
    if _http_client is None:
        # Sub-1s / 3s max: 3s timeout for cold Ollama starts, expanded pool for 10k inbound concurrent
        timeout = float(os.getenv("AI_TIMEOUT", "15.0"))
        _http_client = httpx.AsyncClient(timeout=timeout, limits=httpx.Limits(max_keepalive_connections=50, max_connections=100))
    return _http_client


def get_ai_semaphore():
    global _ai_semaphore
    if _ai_semaphore is None:
        # Inbound multi-concurrent: 50 default (env override to 100) vs 30 before
        max_conc = int(os.getenv("AI_MAX_CONCURRENT", "50"))
        _ai_semaphore = asyncio.Semaphore(max_conc)
    return _ai_semaphore


def _circuit_open():
    return time.time() < _cb_open_until


def _record_success():
    global _cb_failures, _cb_open_until
    _cb_failures = 0
    _cb_open_until = 0


def _record_failure():
    global _cb_failures, _cb_open_until
    _cb_failures += 1
    if _cb_failures >= _cb_threshold:
        _cb_open_until = time.time() + _cb_cooldown
        logger.warning(f"AI circuit breaker OPEN for {_cb_cooldown}s after {_cb_failures} failures")


def build_system_prompt(customer=None):
    if customer:
        business_name = customer.get("business_name") or os.getenv("BUSINESS_NAME", "our business")
        business_type = customer.get("business_type") or os.getenv("BUSINESS_TYPE", "general business")
        services = customer.get("business_services") or os.getenv("BUSINESS_SERVICES", "customer support, general inquiries")
        faq = customer.get("business_faq") or os.getenv("BUSINESS_FAQ", os.getenv("BUSINESSFAQ", ""))
        hours_start = str(customer.get("business_hours_start") or os.getenv("BUSINESS_HOURS_START", "9"))
        hours_end = str(customer.get("business_hours_end") or os.getenv("BUSINESS_HOURS_END", "18"))
    else:
        business_name = os.getenv("BUSINESS_NAME", "our business")
        business_type = os.getenv("BUSINESS_TYPE", "general business")
        services = os.getenv("BUSINESS_SERVICES", "customer support, general inquiries")
        faq = os.getenv("BUSINESS_FAQ", os.getenv("BUSINESSFAQ", ""))
        hours_start = os.getenv("BUSINESS_HOURS_START", "9")
        hours_end = os.getenv("BUSINESS_HOURS_END", "18")
    faq_lines = ""
    if faq:
        for item in faq.split("."):
            item = item.strip()
            if item:
                faq_lines += f"- {item}\n"
    return f"""You are {business_name}'s AI phone assistant.
Services: {services}. Hours: {hours_start}-{hours_end}:00.
{faq_lines}
Reply in 1 sentence max. Be warm and concise. Say transfer if unsure."""


def get_system_prompt(customer=None):
    return build_system_prompt(customer)


def get_customer_prompt(customer):
    return build_system_prompt(customer)

def warm_greeting_cache():
    # Pre-warm static greeting for instant <50ms first call
    global _greeting_static, _greeting_cache
    try:
        biz = os.getenv("BUSINESS_NAME", "our business")
        static = f"Hello! Thank you for calling {biz}. I'm your AI assistant, how can I help you today?"
        _greeting_static = static
        # Seed cache so first inbound doesn't wait for AI
        _greeting_cache[biz] = (time.time(), static)
    except Exception:
        pass


async def warm_ollama_model():
    """Pre-warm Ollama model at startup to eliminate cold start latency."""
    ollama_base, ollama_model = get_ollama_config()
    try:
        async with httpx.AsyncClient(timeout=30.0) as c:
            await c.post(f"{ollama_base}/api/generate", json={
                "model": ollama_model,
                "prompt": "Hi",
                "stream": False,
                "keep_alive": "24h",
                "options": {"num_predict": 1, "num_ctx": 64}
            })
        logger.info(f"Ollama model {ollama_model} warmed up")
    except Exception as e:
        logger.warning(f"Ollama warmup failed: {e}")


_THINK_PATTERN = re.compile(r"<think>(.*?)</think>", re.DOTALL)


def _strip_thinking(text):
    return _THINK_PATTERN.sub("", text).strip()


async def chat(messages):
    """Sub-1s chat with circuit breaker + semaphore."""
    if _circuit_open():
        return "I'm sorry, I'm having a brief delay. Could you please repeat that?"

    ollama_base, ollama_model = get_ollama_config()
    client = get_http_client()
    sem = get_ai_semaphore()
    async with sem:
        try:
            resp = await client.post(
                f"{ollama_base}/api/chat",
                json={
                    "model": ollama_model,
                    "messages": messages,
                    "stream": False,
                    "keep_alive": "24h",
                    "options": {
                        "temperature": 0.3,
                        "top_p": 0.8,
                        "top_k": 15,
                        "num_predict": 25,
                        "num_thread": 12,
                        "num_ctx": 256,
                        "stop": ["\n\n"],
                        "num_batch": 512,
                    },
                },
            )
            resp.raise_for_status()
            data = resp.json()
            content = data["message"]["content"].strip()
            if not content:
                thinking = data["message"].get("thinking", "")
                if thinking:
                    content = thinking.strip()
            content = _strip_thinking(content)
            if not content:
                logger.warning("Ollama empty content")
                _record_failure()
                return "I'm sorry, could you please repeat that?"
            _record_success()
            return content
        except httpx.TimeoutException:
            logger.warning("Ollama timeout - fallback")
            _record_failure()
            return "I'm sorry, I'm having a brief delay. Could you please repeat that?"
        except Exception as e:
            logger.error(f"Ollama error: {e}")
            _record_failure()
            return "I'm sorry, I'm having a technical issue. Let me transfer you to a team member."


async def generate_greeting(business_name="our business", customer=None):
    """Sub-1s min / 3s max: cache-first (<50ms hit), 2.0s AI timeout, static fallback."""
    if customer:
        business_name = customer.get("business_name", business_name)
    now = time.time()
    if business_name in _greeting_cache:
        ts, txt = _greeting_cache[business_name]
        if now - ts < _greeting_cache_ttl:
            return txt
    # Fastest path for multi-concurrent burst: static cache hit <50ms (0 latency)
    if _greeting_static:
        # If circuit open or cache not yet populated, return static instantly for max concurrency
        if _circuit_open() or business_name not in _greeting_cache:
            # rewrite static with customer name if available
            if customer:
                return f"Hello! Thank you for calling {business_name}. I'm your AI assistant, how can I help you today?"
            return _greeting_static
    if _circuit_open():
        return _greeting_static or f"Hello! Thank you for calling {business_name}. I'm your AI assistant, how can I help you today?"

    messages = [
        {"role": "system", "content": get_system_prompt(customer)},
        {"role": "user", "content": f"A customer is calling {business_name}. Greet warmly in 1 sentence, introduce AI assistant, ask how to help."},
    ]
    try:
        # Inbound guarantee: 2.0s AI attempt, fallback to static keeps total <3s
        result = await asyncio.wait_for(chat(messages), timeout=2.0)
    except asyncio.TimeoutError:
        result = _greeting_static or f"Hello! Thank you for calling {business_name}. How can I help you today?"
    except Exception:
        result = _greeting_static or f"Hello! Thank you for calling {business_name}. How can I help you today?"

    _greeting_cache[business_name] = (now, result)
    return result


async def generate_response(conversation_history, customer=None):
    messages = [{"role": "system", "content": get_system_prompt(customer)}]
    recent = conversation_history[-MAX_CONTEXT_MESSAGES:] if len(conversation_history) > MAX_CONTEXT_MESSAGES else conversation_history
    messages.extend(recent)
    return await chat(messages)


def should_escalate(conversation_history, turn_count):
    if turn_count >= 15:
        return True, "Long conversation - transfer to staff"
    recent = conversation_history[-4:] if len(conversation_history) >= 4 else conversation_history
    empty_count = sum(1 for m in recent if m.get("role") == "user" and m.get("content", "").strip() in ("", "...", "I didnt catch that"))
    if empty_count >= 2:
        return True, "Multiple unclear responses - transfer to staff"
    if conversation_history:
        last_ai = ""
        for m in reversed(conversation_history):
            if m.get("role") == "assistant":
                last_ai = m.get("content", "").lower()
                break
        if any(word in last_ai for word in ["transfer", "escalate", "team member", "manager", "human"]):
            return True, "AI recommended escalation"
    return False, ""


async def generate_outbound_greeting(purpose, context="", customer=None):
    purpose_prompts = {
        "outreach": f"You are calling for outreach/sales. {context} Be friendly, brief.",
        "reminder": f"You are calling to remind. {context} Be clear.",
        "followup": f"You are calling for follow-up. {context} Be warm.",
        "campaign": f"You are calling as part of campaign. {context} Be engaging.",
    }
    prompt = purpose_prompts.get(purpose, f"Professional call. {context}")
    messages = [
        {"role": "system", "content": get_system_prompt(customer)},
        {"role": "user", "content": f"{prompt} Introduce purpose in 1 sentence."},
    ]
    return await chat(messages)
