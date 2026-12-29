"""Local Speech-To-Text using faster-whisper (MIT license, free, CPU-optimized).

Provides WhisperSTTProvider class for transcribing audio (16-bit PCM, 16kHz mono)
using OpenAI's faster-whisper model. Zero external API costs - all models downloaded
from Hugging Face and run locally on your hardware.

Typical usage:
    from services.stt_service import get_stt_pool
    stt = await get_stt_pool()
    text = await stt.transcribe(audio_pcm_bytes)
"""

import asyncio
import logging
import os
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

# ─── Model Configuration ───────────────────────────────────────────────────

# Recommended: "tiny" (fastest, good enough for phone commands) 
#             "base" (recommended balance) 
#             "small" (better accuracy, ~2x slower)
#             "medium" (slow, better accuracy)
#             "large" (very slow, bestest accuracy)
WHISPER_MODEL_SIZE = os.environ.get("WHISPER_MODEL", "base")  # Change via env

WHISPER_COMPUTE_TYPE = os.environ.get("WHISPER_COMPUTE", "int8")  # "int8" or "float16"
WHISPER_DEVICE = os.environ.get("WHISPER_DEVICE", "cpu")  # "cpu" or "cuda"


# ─── WhisperSTTProvider ────────────────────────────────────────────────────

class WhisperSTTProvider:
    """Local STT using faster-whisper. Thread-safe for single-process use.

    Audio format expected: 16-bit PCM, 16kHz mono (matches Piper TTS output).
    """

    def __init__(self, model_size: str = WHISPER_MODEL_SIZE,
                 compute_type: str = WHISPER_COMPUTE_TYPE,
                 device: str = WHISPER_DEVICE):
        self.model_size = model_size
        self.compute_type = compute_type
        self.device = device
        self._model = None
        self._loaded = False

    def _ensure_model(self):
        """Load the Whisper model lazily."""
        if self._loaded:
            return
        try:
            import faster_whisper
            logger.info(f"Loading Whisper model: {self.model_size} ({self.device}, {self.compute_type})")
            self._model = faster_whisper.WhisperModel(
                self.model_size,
                device=self.device,
                compute_type=self.compute_type,
            )
            self._loaded = True
            logger.info("Whisper model loaded successfully")
        except ImportError:
            logger.error("faster-whisper not installed. Run: pip install faster-whisper")
            raise
        except Exception as e:
            logger.error(f"Failed to load Whisper model: {e}")
            raise

    async def transcribe(self, audio_pcm: bytes) -> Optional[str]:
        """Transcribe raw 16-bit PCM audio (16kHz mono) to text.

        Args:
            audio_pcm: Raw 16-bit PCM audio bytes, 16kHz mono.

        Returns:
            Transcribed text, or None if transcription fails.
        """
        self._ensure_model()
        if not self._model:
            return None

        try:
            # Write PCM to temporary WAV file (faster-whisper needs WAV or raw)
            import tempfile
            import soundfile as sf
            import numpy as np

            # Convert raw PCM to float32 array for faster-whisper
            # faster-whisper can take numpy arrays directly
            num_samples = len(audio_pcm) // 2  # 16-bit = 2 bytes per sample
            if num_samples == 0:
                logger.warning("Empty audio provided for transcription")
                return None

            # Parse as int16 array, normalize to float32
            audio_array = np.frombuffer(audio_pcm, dtype=np.int16)
            # Normalize: Whisper expects float32 in range [-1, 1]
            audio_float32 = audio_array.astype(np.float32) / 32768.0

            # Transcribe using faster-whisper
            # language=None auto-detect; set to "en" if you want English-only
            segments, info = self._model.transcribe(
                audio_float32,
                language=None,  # Auto-detect
                without_timestamps=True,
            )

            # Get full text
            text = " ".join([segment.text.strip() for segment in segments])

            # Log language detection
            if info.language:
                logger.info(f"Transcribed language: {info.language}")

            return text if text else None

        except Exception as e:
            logger.error(f"Transcription error: {e}")
            return None

    async def stream_chunks(self, audio_pcm_generator) -> AsyncIterator[str]:
        """Stream transcription chunks (experimental)."""
        # Basic implementation - transcribe accumulated audio
        accumulated = b""
        async for chunk in audio_pcm_generator:
            accumulated += chunk
            if len(accumulated) > 16000:  # ~1 second at 16kHz
                text = await self.transcribe(accumulated)
                if text:
                    yield text
                accumulated = b""
        # Final chunk
        if accumulated:
            text = await self.transcribe(accumulated)
            if text:
                yield text


# ─── Global Pool ────────────────────────────────────────────────────────────

_stt_pool: Optional[WhisperSTTProvider] = None


async def get_stt_pool() -> WhisperSTTProvider:
    """Get or create the global STT pool (single provider for now)."""
    global _stt_pool
    if _stt_pool is None:
        _stt_pool = WhisperSTTProvider(
            model_size=os.environ.get("WHISPER_MODEL", "base"),
            compute_type=os.environ.get("WHISPER_COMPUTE", "int8"),
            device=os.environ.get("WHISPER_DEVICE", "cpu"),
        )
    return _stt_pool


async def cleanup_stt_pool():
    """Cleanup the global STT pool."""
    global _stt_pool
    _stt_pool = None