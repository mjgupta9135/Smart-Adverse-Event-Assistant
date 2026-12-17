import os

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile

from app.dependencies.auth import require_roles
from app.schemas.safety import SafetyConfigResponse, ScreenTextRequest
from app.services.model_armor_service import (
    SafetyScreenResult,
    screen_image_bytes,
    screen_model_output,
    screen_pdf_bytes,
    screen_user_text,
)
from app.services.speech_service import transcribe_audio_bytes

router = APIRouter(
    prefix="/api/v1/safety",
    tags=["Sprint 7 - Responsible AI & Safety"],
    dependencies=[Depends(require_roles("admin"))],
)


@router.get("/config", response_model=SafetyConfigResponse)
def get_safety_config():
    """Verify active Model Armor configuration without exposing secrets."""
    return SafetyConfigResponse(
        enabled=os.getenv("MODEL_ARMOR_ENABLED", "true").lower() == "true",
        project_id=os.getenv("GCP_PROJECT_ID", "gcp-ai-st"),
        location=os.getenv("MODEL_ARMOR_LOCATION", "us-central1"),
        template_id=os.getenv("MODEL_ARMOR_TEMPLATE_ID", "pv-safety-template"),
        fail_closed=os.getenv("MODEL_ARMOR_FAIL_CLOSED", "true").lower() == "true",
    )


@router.post("/screen-text", response_model=SafetyScreenResult)
def screen_text_endpoint(payload: ScreenTextRequest):
    """Screen clinical input text or Gemini output narratives via Model Armor."""
    if payload.mode == "output":
        return screen_model_output(
            text=payload.text,
            context=payload.context,
            block_on_match=True,
        )
    return screen_user_text(
        text=payload.text,
        context=payload.context,
        block_on_match=True,
    )


@router.post("/screen-pdf", response_model=SafetyScreenResult)
async def screen_pdf_endpoint(
    file: UploadFile = File(...),
    context: str = "manual_pdf_test",
):
    """Screen an uploaded PDF directly using Model Armor ByteDataItem."""
    if not file.filename or not file.filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Only PDF files are accepted by this endpoint.")

    pdf_bytes = await file.read()
    if not pdf_bytes:
        raise HTTPException(status_code=400, detail="Uploaded PDF file is empty.")

    return screen_pdf_bytes(
        pdf_bytes=pdf_bytes,
        context=context,
        block_on_match=True,
    )


@router.post("/screen-audio")
async def screen_audio_endpoint(
    file: UploadFile = File(...),
    context: str = "manual_audio_test",
):
    """Transcribe audio via Cloud STT v2 (chirp_2) and screen via Model Armor."""
    audio_bytes = await file.read()
    if not audio_bytes:
        raise HTTPException(status_code=400, detail="Uploaded audio file is empty.")

    transcript = transcribe_audio_bytes(
        audio_bytes=audio_bytes,
        filename=file.filename or "audio",
    )
    if not transcript:
        return {
            "filename": file.filename,
            "transcript": "",
            "safety": {"is_safe": True, "match_state": "NO_SPEECH_DETECTED"},
        }

    result = screen_user_text(text=transcript, context=context, block_on_match=True)
    return {"filename": file.filename, "transcript": transcript, "safety": result}


@router.post("/screen-image", response_model=SafetyScreenResult)
async def screen_image_endpoint(
    file: UploadFile = File(...),
    context: str = "manual_image_test",
):
    """Screen an uploaded JPEG/PNG/BMP image directly using Model Armor ('us' image template)."""
    image_bytes = await file.read()
    if not image_bytes:
        raise HTTPException(status_code=400, detail="Uploaded image file is empty.")

    return screen_image_bytes(
        image_bytes=image_bytes,
        context=context,
        block_on_match=True,
    )
