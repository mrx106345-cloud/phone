"""
Piper TTS Service - Free, CPU-friendly, natural-sounding TTS
Replaces Twilio's robotic 'say' with natural-sounding speech
"""
import os
import asyncio
import logging
import tempfile
import subprocess
from abc import ABC, abstractmethod
from typing import AsyncIterator, Optional

logger = logging.getLogger(__name__)


def _find_piper() -> str:
    """Find piper executable, checking common install locations."""
    import shutil
    piper_path = shutil.which("piper")
    if piper_path:
        return piper_path
    # Common Windows install locations
    candidates = [
        os.path.expanduser("~\\AppData\\Local\\Packages\\PythonSoftwareFoundation.Python.3.13_qbz5n2kfra8p0\\LocalCache\\local-packages\\Python313\\Scripts\\piper.exe"),
        os.path.expanduser("~\\AppData\\Local\\Python\\pythoncore-3.14-64\\Scripts\\piper.exe"),
        os.path.expanduser("~\\AppData\\Local\\Programs\\Python\\Python313\\Scripts\\piper.exe"),
    ]
    for c in candidates:
        if os.path.exists(c):
            return c
    return "piper"  # fallback to PATH


class TTSProvider(ABC):
    """Abstract base class for TTS providers"""
    
    @abstractmethod
    async def synthesize(self, text: str, voice: str = "en_US-lessac-medium") -> bytes:
        """Synthesize complete audio - returns WAV bytes"""
        pass
    
    @abstractmethod
    async def stream(self, text: str, voice: str = "en_US-lessac-medium") -> AsyncIterator[bytes]:
        """Stream audio chunks - yields raw PCM (16-bit, 16kHz mono)"""
        pass


class PiperTTSProvider(TTSProvider):
    """
    Piper TTS - Fast, free, CPU-friendly neural TTS
    
    Voices available (all free from rhasspy/piper-voices):
    - en_US-lessac-medium (neutral, default)
    - en_US-amy-medium (warm, female)
    - en_US-ryan-medium (professional, male)
    - en_US-kathleen-medium (clear, female)
    - en_US-guy-medium (male)
    - en_US-danny-medium (male)
    
    Latency: ~100-200ms first audio on CPU
    Quality: MOS ~4.2 (very natural)
    """
    
    DEFAULT_VOICE = "en_US-lessac-medium"
    AVAILABLE_VOICES = {
        "en_US-lessac-medium": "neutral",
        "en_US-amy-medium": "warm_female",
        "en_US-ryan-medium": "professional_male",
        "en_US-kristin-medium": "female",
        "en_US-joe-medium": "male",
    }
    
    def __init__(self, model_dir: str = None, voice: str = DEFAULT_VOICE):
        self.model_dir = model_dir or os.path.join(os.getcwd(), "models", "piper")
        self.default_voice = voice
        self._ensure_models()
    
    def _ensure_models(self):
        """Download Piper models if not present"""
        os.makedirs(self.model_dir, exist_ok=True)
        
        model_urls = {
            "en_US-lessac-medium": "https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/lessac/medium/en_US-lessac-medium.onnx",
            "en_US-amy-medium": "https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/amy/medium/en_US-amy-medium.onnx",
            "en_US-ryan-medium": "https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/ryan/medium/en_US-ryan-medium.onnx",
            "en_US-kristin-medium": "https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/kristin/medium/en_US-kristin-medium.onnx",
            "en_US-joe-medium": "https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/joe/medium/en_US-joe-medium.onnx",
        }
        
        # Ensure default voice is always available
        default_path = os.path.join(self.model_dir, f"{self.default_voice}.onnx")
        default_json = os.path.join(self.model_dir, f"{self.default_voice}.onnx.json")
        if not os.path.exists(default_path):
            url = model_urls.get(self.default_voice)
            if url:
                logger.info(f"Downloading required Piper voice: {self.default_voice}")
                try:
                    import urllib.request
                    urllib.request.urlretrieve(url, default_path)
                    logger.info(f"Downloaded {self.default_voice} successfully")
                except Exception as e:
                    logger.error(f"Failed to download required voice {self.default_voice}: {e}")
                    raise
        # Download JSON config if missing
        if not os.path.exists(default_json):
            url = model_urls.get(self.default_voice, "").replace(".onnx", ".onnx.json")
            try:
                import urllib.request
                urllib.request.urlretrieve(url, default_json)
            except Exception as e:
                logger.warning(f"Failed to download JSON config for {self.default_voice}: {e}")
        
        # Download optional voices (non-blocking, log warnings only)
        for name, url in model_urls.items():
            if name == self.default_voice:
                continue
            path = os.path.join(self.model_dir, f"{name}.onnx")
            json_path = os.path.join(self.model_dir, f"{name}.onnx.json")
            if not os.path.exists(path):
                logger.info(f"Downloading optional Piper voice model: {name}")
                try:
                    import urllib.request
                    urllib.request.urlretrieve(url, path)
                    logger.info(f"Downloaded {name} successfully")
                except Exception as e:
                    logger.warning(f"Optional voice {name} unavailable: {e}")
            # Download JSON config if missing
            if not os.path.exists(json_path):
                json_url = url.replace(".onnx", ".onnx.json")
                try:
                    import urllib.request
                    urllib.request.urlretrieve(json_url, json_path)
                except Exception as e:
                    logger.warning(f"Optional JSON config {name} unavailable: {e}")
    
    def _get_model_path(self, voice: str) -> str:
        return os.path.join(self.model_dir, f"{voice}.onnx")
    
    async def synthesize(self, text: str, voice: str = None) -> bytes:
        """Synthesize complete audio - returns raw PCM bytes (16-bit, 16kHz mono)"""
        voice = voice or self.default_voice
        model_path = self._get_model_path(voice)
        
        if not os.path.exists(model_path):
            raise FileNotFoundError(f"Piper model not found: {model_path}")
        
        # Piper CLI outputs raw 16-bit PCM at 16kHz mono
        piper_cmd = _find_piper()
        proc = await asyncio.create_subprocess_exec(
            piper_cmd,
            "--model", model_path,
            "--output-raw",           # Raw 16-bit PCM (no WAV header)
            "--sentence-silence", "0.2",
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        
        stdout, stderr = await proc.communicate(input=text.encode())
        
        if proc.returncode != 0:
            error = stderr.decode() if stderr else "Unknown error"
            logger.error(f"Piper synthesis failed: {error}")
            raise RuntimeError(f"Piper synthesis failed: {error}")
        
        return stdout
    
    async def stream(self, text: str, voice: str = None) -> AsyncIterator[bytes]:
        """Stream audio chunks - yields raw PCM chunks as they're generated"""
        voice = voice or self.default_voice
        model_path = self._get_model_path(voice)
        
        if not os.path.exists(model_path):
            raise FileNotFoundError(f"Piper model not found: {model_path}")
        
        piper_cmd = _find_piper()
        proc = await asyncio.create_subprocess_exec(
            piper_cmd,
            "--model", model_path,
            "--output-raw",
            "--sentence-silence", "0.1",
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        
        try:
            # Write input text
            proc.stdin.write(text.encode())
            await proc.stdin.drain()
            proc.stdin.close()
            
            # Stream output chunks
            async for chunk in proc.stdout:
                if chunk:
                    yield chunk
        finally:
            await proc.wait()


# Backward compatibility alias
TTSProvider = PiperTTSProvider


def get_tts_provider(voice: str = None) -> PiperTTSProvider:
    """Factory function to get TTS provider instance"""
    return PiperTTSProvider(voice=voice or PiperTTSProvider.DEFAULT_VOICE)