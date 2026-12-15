import logging
import os
from typing import Dict

from fastapi import HTTPException
from google.api_core.client_options import ClientOptions
from google.api_core.exceptions import GoogleAPICallError, InvalidArgument
from google.cloud.speech_v2 import SpeechClient
from google.cloud.speech_v2.types import cloud_speech

from app.services.model_armor_service import _get_armor_config

logger = logging.getLogger(__name__)

MAX_AUDIO_BYTES = int(os.getenv("MAX_AUDIO_BYTES", "9500000"))  # 9.5 MB (< 10 MB sync limit)
_stt_clients: Dict[str, SpeechClient] = {}


def _get_speech_client(location: str) -> SpeechClient:
    if location not in _stt_clients:
        endpoint = f"{location}-speech.googleapis.com"
        _stt_clients[location] = SpeechClient(
            client_options=ClientOptions(api_endpoint=endpoint)
        )
    return _stt_clients[location]


def transcribe_audio_bytes(audio_bytes: bytes, filename: str = "audio") -> str:
    """Transcribe short audio (<= 9.5 MB, <= 60s) verbatim via Cloud STT v2 (chirp_2)."""
    enabled, project_id, _, _, fail_closed = _get_armor_config()
    if not enabled or not audio_bytes:
        return ""

    if len(audio_bytes) > MAX_AUDIO_BYTES:
        raise HTTPException(
            status_code=413,
            detail={
                "error": "AUDIO_SIZE_LIMIT_EXCEEDED",
                "message": "Audio exceeds the maximum allowed size of 9.5 MB for security screening.",
                "filename": filename,
                "file_size_bytes": len(audio_bytes),
                "max_size_bytes": MAX_AUDIO_BYTES,
            },
        )

    def _is_supported_audio_bytes(data: bytes) -> bool:
        return (
            data.startswith(b"ID3")
            or (len(data) >= 2 and data[0] == 0xFF and (data[1] & 0xE0) == 0xE0)
            or (data.startswith(b"RIFF") and data[8:12] == b"WAVE")
            or data.startswith(b"fLaC")
            or data.startswith(b"OggS")
            or data.startswith(b"\x1a\x45\xdf\xa3")
            or (len(data) >= 12 and data[4:8] == b"ftyp")
            or data.startswith(b"#!AMR")
            or (data.startswith(b"FORM") and data[8:12] in (b"AIFF", b"AIFC"))
            or data.startswith(b"caff")
        )

    if not _is_supported_audio_bytes(audio_bytes):
        raise HTTPException(
            status_code=400,
            detail={
                "error": "INVALID_AUDIO_FORMAT",
                "message": "Uploaded file is not a valid supported audio recording.",
                "filename": filename,
            },
        )

    location = os.getenv("STT_LOCATION", "us-central1")
    model = os.getenv("STT_MODEL", "chirp_2")

    try:
        client = _get_speech_client(location)
        config = cloud_speech.RecognitionConfig(
            auto_decoding_config=cloud_speech.AutoDetectDecodingConfig(),
            language_codes=["auto"],
            model=model,
            features=cloud_speech.RecognitionFeatures(
                profanity_filter=False,
                enable_automatic_punctuation=True,
            ),
        )
        request = cloud_speech.RecognizeRequest(
            recognizer=f"projects/{project_id}/locations/{location}/recognizers/_",
            config=config,
            content=audio_bytes,
        )
        import time
        from google.api_core.exceptions import DeadlineExceeded, ServiceUnavailable

        response = None
        for attempt in range(2):
            try:
                response = client.recognize(request=request)
                break
            except (ServiceUnavailable, DeadlineExceeded):
                if attempt == 1:
                    raise
                time.sleep(0.5)
        parts = [
            r.alternatives[0].transcript.strip()
            for r in response.results
            if r.alternatives and r.alternatives[0].transcript.strip()
        ]
        transcript = " ".join(parts).strip()
        logger.info(
            "Cloud STT transcribed audio | filename=%s | chars=%d | model=%s",
            filename,
            len(transcript),
            model,
        )
        return transcript
    except InvalidArgument as exc:
        msg = str(exc)
        if any(k in msg.lower() for k in ("duration", "60", "1 minute", "longer than")):
            raise HTTPException(
                status_code=413,
                detail={
                    "error": "AUDIO_DURATION_LIMIT_EXCEEDED",
                    "message": "Audio exceeds the 60-second limit for synchronous security screening.",
                    "filename": filename,
                },
            )
        raise HTTPException(
            status_code=400,
            detail={
                "error": "INVALID_AUDIO_FORMAT",
                "message": f"Audio could not be decoded for security screening: {msg}",
                "filename": filename,
            },
        )
    except (GoogleAPICallError, Exception) as exc:
        logger.exception("Cloud STT failure | filename=%s | error=%s", filename, exc)
        if fail_closed:
            raise HTTPException(
                status_code=503,
                detail="Audio safety transcription unavailable (fail-closed).",
            )
        return ""
