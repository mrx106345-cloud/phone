"""
SSML Processor for Piper TTS - Adds natural prosody, pauses, and emphasis
Piper supports a subset of SSML via inline tags
"""
import re
import logging
from typing import List, Tuple

logger = logging.getLogger(__name__)


class SSMLProcessor:
    """
    Process text to add natural prosody for Piper TTS
    
    Piper supports a subset of SSML:
    - <break time="Xms"/> - pauses
    - <emphasis level="strong|moderate|reduced">text</emphasis>
    - <prosody rate="fast|slow|medium" pitch="high|low|medium" volume="loud|soft">text</prosody>
    - <say-as interpret-as="digits|characters|date|time">text</say-as>
    """
    
    # Pause patterns - add natural pauses
    PAUSE_PATTERNS = [
        (r'\.\s+', '. <break time="400ms"/> '),      # Period
        (r'\?\s+', '? <break time="500ms"/> '),      # Question
        (r'!\s+', '! <break time="400ms"/> '),       # Exclamation
        (r',\s+', ', <break time="200ms"/> '),       # Comma
        (r';\s+', '; <break time="300ms"/> '),       # Semicolon
        (r':\s+', ': <break time="300ms"/> '),       # Colon
        (r'—\s*', '<break time="300ms"/> '),         # Em dash
        (r'\s+-\s+', ' <break time="200ms"/> '),     # Hyphen
    ]
    
    # Emphasis words - add emphasis for naturalness
    EMPHASIS_WORDS = {
        'strong': ['urgent', 'important', 'critical', 'emergency', 'immediately', 'now'],
        'moderate': ['please', 'thank you', 'sorry', 'sure', 'absolutely', 'certainly', 'definitely', 'exactly', 'perfect', 'great', 'wonderful'],
        'reduced': ['um', 'uh', 'hmm', 'well', 'you know', 'like', 'i mean', 'sort of', 'kind of'],
    }
    
    # Prosody adjustments for natural speech
    PROSODY_RULES = [
        # Slow down for numbers, dates, important info
        (r'\b(\d{3,})\b', r'<prosody rate="slow"><say-as interpret-as="digits">\1</say-as></prosody>'),  # Numbers
        (r'\b(\d{1,2}:\d{2})\b', r'<prosody rate="slow"><say-as interpret-as="time">\1</say-as></prosody>'),  # Time
        (r'\b(\d{1,2}/\d{1,2}/\d{2,4})\b', r'<prosody rate="slow"><say-as interpret-as="date">\1</say-as></prosody>'),  # Date
        
        # Natural speed for questions
        (r'\b(who|what|where|when|why|how)\b', r'<prosody pitch="+2st">\1</prosody>'),
    ]
    
    def __init__(self):
        self._compile_patterns()
    
    def _compile_patterns(self):
        """Pre-compile regex patterns for performance"""
        self._pause_patterns = [(re.compile(pattern, re.IGNORECASE), replacement) 
                                for pattern, replacement in self.PAUSE_PATTERNS]
        
        # Build emphasis patterns
        self._emphasis_patterns = []
        for level, words in self.EMPHASIS_WORDS.items():
            for word in words:
                pattern = re.compile(rf'\b{re.escape(word)}\b', re.IGNORECASE)
                self._emphasis_patterns.append((pattern, level, word))
        
        # Compile prosody patterns
        self._prosody_patterns = [(re.compile(pattern, re.IGNORECASE), replacement) 
                                  for pattern, replacement in self.PROSODY_RULES]
    
    def process(self, text: str, voice: str = "en_US-lessac-medium") -> str:
        """
        Process text to add natural prosody for Piper TTS
        
        Args:
            text: Input text to process
            voice: Voice being used (affects some processing)
            
        Returns:
            Text with SSML tags for natural prosody
        """
        if not text or not text.strip():
            return text
        
        # Apply pause patterns
        for pattern, replacement in self._pause_patterns:
            text = pattern.sub(replacement, text)
        
        # Apply emphasis
        for pattern, level, word in self._emphasis_patterns:
            # Only add emphasis if not already wrapped
            if f'<emphasis level="{level}">' not in text:
                text = pattern.sub(f'<emphasis level="{level}">{word}</emphasis>', text)
        
        # Apply prosody rules
        for pattern, replacement in self._prosody_patterns:
            text = pattern.sub(replacement, text)
        
        # Wrap in speak tag if not already
        if not text.strip().startswith('<speak>'):
            text = f'<speak>{text}</speak>'
        
        return text
    
    def process_for_streaming(self, text: str, voice: str = "en_US-lessac-medium") -> List[Tuple[str, bool]]:
        """
        Split text into chunks for streaming with prosody
        
        Returns list of (chunk, is_final) tuples
        """
        # Split by sentences for streaming
        sentences = re.split(r'(?<=[.!?])\s+', text)
        chunks = []
        
        for i, sentence in enumerate(sentences):
            if not sentence.strip():
                continue
            processed = self.process(sentence.strip(), voice)
            is_final = (i == len(sentences) - 1)
            chunks.append((processed, is_final))
        
        return chunks
    
    def add_natural_fillers(self, text: str, style: str = "natural") -> str:
        """Add natural conversation fillers based on context"""
        if style == "natural":
            # Add occasional natural fillers
            fillers = {
                "Let me check": "Let me check that for you.",
                "I see": "I see, let me help with that.",
                "Okay": "Okay, ",
                "Sure": "Sure thing, ",
                "Absolutely": "Absolutely, ",
            }
            
            for trigger, filler in fillers.items():
                if trigger.lower() in text.lower() and filler not in text:
                    # Add filler naturally at start
                    if text.startswith(trigger):
                        text = filler + text[len(trigger):]
        
        return text


def process_for_piper(text: str, voice: str = "en_US-lessac-medium") -> str:
    """Convenience function to process text for Piper TTS"""
    processor = SSMLProcessor()
    return processor.process(text, voice)


def process_for_streaming(text: str, voice: str = "en_US-lessac-medium") -> List[Tuple[str, bool]]:
    """Convenience function for streaming chunks"""
    processor = SSMLProcessor()
    return processor.process_for_streaming(text, voice)


def add_natural_prosody(text: str) -> str:
    """Add natural pauses and emphasis without full SSML"""
    processor = SSMLProcessor()
    
    # Simple pause insertion
    for pattern, replacement in processor.PAUSE_PATTERNS:
        text = re.sub(pattern, replacement, text, flags=re.IGNORECASE)
    
    return text


# Quick test function
def test_ssml_processor():
    """Test the SSML processor with sample texts"""
    processor = SSMLProcessor()
    
    test_cases = [
        "Hello! Thank you for calling. How can I help you today?",
        "I understand this is frustrating. Let me check that for you right now.",
        "Your appointment is on 12/15/2024 at 2:30 PM. Please arrive 15 minutes early.",
        "The total is $1,234.56. Would you like to pay now?",
        "Let me think... I believe the answer is 42.",
    ]
    
    for text in test_cases:
        processed = processor.process(text)
        print(f"Original: {text}")
        print(f"Processed: {processed}")
        print("---")


if __name__ == "__main__":
    test_ssml_processor()