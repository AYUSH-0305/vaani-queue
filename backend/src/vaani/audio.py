"""Work out what an uploaded file is and how long it plays."""

from dataclasses import dataclass
from pathlib import Path

import av
from av.error import FFmpegError

# FFmpeg demuxer name -> MIME type sent to Sarvam. Formats: docs/sarvam-api-notes.md.
_MIME_BY_FORMAT = {
    "wav": "audio/wav",
    "mp3": "audio/mpeg",
    "aac": "audio/aac",
    "flac": "audio/flac",
    "ogg": "audio/ogg",
    "mov,mp4,m4a,3gp,3g2,mj2": "audio/mp4",
    "aiff": "audio/aiff",
    "amr": "audio/amr",
    "asf": "audio/x-ms-wma",
    "matroska,webm": "audio/webm",
}


class UnsupportedAudioError(Exception):
    """The file cannot be sent to Sarvam. The message is shown to the person uploading."""


@dataclass(frozen=True)
class AudioInfo:
    mime_type: str
    duration_seconds: float


def probe(path: Path, max_seconds: float) -> AudioInfo:
    """Read every packet instead of trusting the header.

    Browser recordings often have no duration in the header, and a wrong duration would send the
    file to the wrong API.
    """
    try:
        with av.open(str(path)) as container:
            mime_type = _MIME_BY_FORMAT.get(container.format.name)
            if mime_type is None:
                raise UnsupportedAudioError(
                    f"Format '{container.format.name}' is not supported. "
                    "Use WAV, MP3, AAC, FLAC, OGG, M4A, AIFF, AMR, WMA or WebM."
                )
            if not container.streams.audio:
                raise UnsupportedAudioError("The file has no audio track.")
            stream = container.streams.audio[0]
            start: float | None = None
            end = 0.0
            for packet in container.demux(stream):
                if packet.pts is None or packet.time_base is None:
                    continue
                begins = float(packet.pts * packet.time_base)
                start = begins if start is None else min(start, begins)
                end = max(end, begins + float((packet.duration or 0) * packet.time_base))
    except FFmpegError as error:
        raise UnsupportedAudioError("The file could not be read as audio.") from error
    if start is None or end <= start:
        raise UnsupportedAudioError("The file contains no audio.")
    duration = end - start
    if duration > max_seconds:
        raise UnsupportedAudioError(
            f"The audio runs {duration / 3600:.1f} hours. "
            f"Sarvam accepts up to {max_seconds / 3600:g} hours per file."
        )
    return AudioInfo(mime_type, duration)
