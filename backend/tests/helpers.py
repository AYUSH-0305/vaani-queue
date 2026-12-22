import io
import random
import wave

RATE = 8000


def make_wav(seconds: float, seed: int = 0) -> bytes:
    """Noise, so each seed has its own content hash."""
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(1)
        out.setframerate(RATE)
        out.writeframes(random.Random(seed).randbytes(int(seconds * RATE)))
    return buffer.getvalue()
