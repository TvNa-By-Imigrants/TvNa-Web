"""Split a transcript into sentences: stage 4 sends them to Gemini and the review page shows them."""
import re
from typing import List

def split_transcript(text: str) -> List[dict]:
    """Split the transcript into numbered sentences (Khmer and English punctuation)."""
    raw_sentences = [s.strip() for s in re.split(r"([.!?។៕\n]+)", text) if s.strip()]
    combined = []
    i = 0
    while i < len(raw_sentences):
        chunk = raw_sentences[i]
        if i + 1 < len(raw_sentences) and re.match(r"^[.!?។៕\n]+$", raw_sentences[i + 1]):
            chunk += raw_sentences[i + 1].strip()
            i += 1
        if len(chunk) > 1:
            combined.append(chunk)
        i += 1
    return [{"id": idx, "text": s} for idx, s in enumerate(combined or [text.strip()])]
