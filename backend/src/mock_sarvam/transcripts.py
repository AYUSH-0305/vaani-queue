"""Canned text. The mock does not recognise speech: the same audio always returns the same text."""

import hashlib
from typing import Any

_WORDS_PER_SECOND = 2.0

SENTENCES: dict[str, tuple[str, ...]] = {
    "hi-IN": (
        "कल सुबह की गाड़ी समय पर आएगी।",
        "कृपया अपना टिकट संभालकर रखें।",
        "आज बाज़ार में सब्ज़ियाँ सस्ती मिल रही हैं।",
        "बारिश के कारण रास्ता बंद है।",
        "डॉक्टर ने शाम को आने के लिए कहा है।",
    ),
    "ta-IN": (
        "நாளை காலை ரயில் சரியான நேரத்தில் வரும்.",
        "உங்கள் பயணச்சீட்டை பத்திரமாக வைத்திருங்கள்.",
        "இன்று சந்தையில் காய்கறிகள் மலிவாக கிடைக்கின்றன.",
        "மழை காரணமாக சாலை மூடப்பட்டுள்ளது.",
        "மருத்துவர் மாலையில் வரச் சொன்னார்.",
    ),
    "te-IN": (
        "రేపు ఉదయం రైలు సమయానికి వస్తుంది.",
        "దయచేసి మీ టికెట్ జాగ్రత్తగా ఉంచుకోండి.",
        "ఈరోజు మార్కెట్లో కూరగాయలు చౌకగా దొరుకుతున్నాయి.",
        "వర్షం వల్ల రోడ్డు మూసివేశారు.",
        "డాక్టర్ సాయంత్రం రమ్మని చెప్పారు.",
    ),
    "bn-IN": (
        "আগামীকাল সকালের ট্রেন সময়মতো আসবে।",
        "দয়া করে আপনার টিকিট যত্ন করে রাখুন।",
        "আজ বাজারে সবজি সস্তায় পাওয়া যাচ্ছে।",
        "বৃষ্টির কারণে রাস্তা বন্ধ আছে।",
        "ডাক্তার সন্ধ্যায় আসতে বলেছেন।",
    ),
    "en-IN": (
        "The morning train will arrive on time tomorrow.",
        "Please keep your ticket safely.",
        "Vegetables are cheap in the market today.",
        "The road is closed because of the rain.",
        "The doctor asked us to come in the evening.",
    ),
}


def transcript_for(audio_sha256: str, language: str, duration: float) -> tuple[str, str]:
    """Returns (language, text). Languages without canned text fall back to English."""
    seed = int(hashlib.sha256(audio_sha256.encode()).hexdigest(), 16)
    if language == "unknown":
        language = sorted(SENTENCES)[seed % len(SENTENCES)]
    sentences = SENTENCES.get(language, SENTENCES["en-IN"])
    target = max(4, int(duration * _WORDS_PER_SECOND))
    chosen: list[str] = []
    count = 0
    while count < target:
        sentence = sentences[(seed + len(chosen)) % len(sentences)]
        chosen.append(sentence)
        count += len(sentence.split())
    return language, " ".join(chosen)


def word_timings(text: str, duration: float) -> list[dict[str, Any]]:
    words = text.split()
    step = duration / len(words)
    return [
        {"text": word, "start": round(i * step, 3), "end": round((i + 1) * step, 3)}
        for i, word in enumerate(words)
    ]
