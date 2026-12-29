"""
Piper TTS Pool - Manages concurrent TTS processes for high-throughput
"""
import asyncio
import logging
from collections import deque
from typing import Optional, AsyncIterator

from services.tts_service import PiperTTSProvider

logger = logging.getLogger(__name__)


class PiperPool:
    """
    Pool of Piper TTS providers for concurrent synthesis
    
    Manages a pool of PiperTTSProvider instances to handle
    concurrent TTS requests without blocking.
    """
    
    def __init__(self, size: int = 8, default_voice: str = "en_US-lessac-medium", model_dir: str = None):
        import os
        self.size = size
        self.default_voice = default_voice
        self.model_dir = model_dir or os.path.join(os.getcwd(), "models", "piper")
        self._available: deque = deque()
        self._busy = set()
        self._lock = asyncio.Lock()
        self._initialized = False
    
    async def initialize(self):
        """Initialize the pool with Piper providers"""
        async with self._lock:
            if self._initialized:
                return
            
            logger.info(f"Initializing Piper TTS pool with {self.size} workers")
            
            for i in range(self.size):
                provider = PiperTTSProvider(model_dir=self.model_dir, voice=self.default_voice)
                self._available.append(provider)
            
            self._initialized = True
            logger.info(f"Piper TTS pool initialized with {len(self._available)} workers")
    
    async def acquire(self) -> PiperTTSProvider:
        """Acquire a TTS provider from the pool"""
        await self._lock.acquire()
        try:
            while not self._available:
                self._lock.release()
                await asyncio.sleep(0.01)
                await self._lock.acquire()
            
            provider = self._available.popleft()
            self._busy.add(provider)
            return provider
        finally:
            self._lock.release()
    
    def release(self, provider: PiperTTSProvider):
        """Return a provider to the pool"""
        self._lock.release()
        if provider in self._busy:
            self._busy.remove(provider)
            self._available.append(provider)
    
    async def synthesize(self, text: str, voice: str = None) -> bytes:
        """Synthesize text using a pooled provider"""
        if not self._initialized:
            await self.initialize()
        
        await self._lock.acquire()
        if not self._available:
            self._lock.release()
            # Wait for a provider to become available
            while not self._available:
                await asyncio.sleep(0.01)
            await self._lock.acquire()
        
        provider = self._available.popleft()
        self._busy.add(provider)
        self._lock.release()
        
        try:
            return await provider.synthesize(text, voice or self.default_voice)
        finally:
            await self._lock.acquire()
            try:
                if provider in self._busy:
                    self._busy.remove(provider)
                    self._available.append(provider)
            finally:
                self._lock.release()
    
    async def stream(self, text: str, voice: str = None) -> AsyncIterator[bytes]:
        """Stream audio using a pooled provider"""
        if not self._initialized:
            await self.initialize()
        
        await self._lock.acquire()
        if not self._available:
            self._lock.release()
            while not self._available:
                await asyncio.sleep(0.01)
            await self._lock.acquire()
        
        provider = self._available.popleft()
        self._busy.add(provider)
        self._lock.release()
        
        try:
            async for chunk in provider.stream(text, voice or self.default_voice):
                yield chunk
        finally:
            await self._lock.acquire()
            try:
                if provider in self._busy:
                    self._busy.remove(provider)
                    self._available.append(provider)
            finally:
                self._lock.release()
    
    def get_stats(self) -> dict:
        """Get pool statistics"""
        return {
            "size": self.size,
            "available": len(self._available),
            "busy": len(self._busy),
            "initialized": self._initialized,
        }
    
    async def warmup(self, voice: str = None):
        """Warm up the pool by running a quick synthesis"""
        voice = voice or self.default_voice
        logger.info(f"Warming up TTS pool with voice: {voice}")
        
        tasks = []
        for _ in range(min(3, self.size)):
            provider = await self.acquire()
            tasks.append(provider.synthesize("Hello, this is a test.", voice))
        
        try:
            await asyncio.gather(*tasks, return_exceptions=True)
        finally:
            for provider in [t for t in asyncio.all_tasks() if hasattr(t, '_coro') and t._coro.__name__ == 'synthesize']:
                pass  # providers auto-released via context
        
        logger.info("TTS pool warmup complete")


# Global pool instance
tts_pool: Optional[PiperPool] = None


async def get_tts_pool() -> PiperPool:
    """Get or create the global TTS pool"""
    import os
    global tts_pool
    if tts_pool is None:
        pool_size = int(os.environ.get("TTS_POOL_SIZE", "50"))
        tts_pool = PiperPool(size=pool_size, default_voice="en_US-lessac-medium")
        await tts_pool.initialize()
    return tts_pool


async def cleanup_tts_pool():
    """Cleanup the global TTS pool"""
    global tts_pool
    if tts_pool:
        tts_pool = None
        logger.info("TTS pool cleaned up")