from typing import Any, List, Optional
import base64
import logging
import os
import re
from typing import Any, Dict, List

from fastapi import HTTPException
from google.api_core.client_options import ClientOptions
from google.cloud import modelarmor_v1
from pydantic import BaseModel

logger = logging.getLogger(__name__)

# Deterministic PHI/PII redaction for server logs only (never mutates stored GCS case files)
_LOG_REDACTION_PATTERNS = [
    (re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"), "[REDACTED_EMAIL]"),
    (re.compile(r"\b(?:\+?\d{1,3}[-.\s]?)?(?:\(?\d{3}\)?[-.\s]?)?\d{3}[-.\s]?\d{4}\b"), "[REDACTED_PHONE]"),
    (re.compile(r"\b\d{4}\s?\d{4}\s?\d{4}\b"), "[REDACTED_ID]"),
    (re.compile(r"\b\d{3}-\d{2}-\d{4}\b"), "[REDACTED_SSN]"),
]

# Model Armor ByteDataItem PDF payload limit (~4 MB raw to stay under REST size cap)
MAX_DIRECT_PDF_BYTES = 3_990_000  # Strict 3.99 MB cap (< 4 MB GCP limit)


class SafetyScreenResult(BaseModel):
    is_safe: bool
    match_state: str
    invocation_result: str = "SUCCESS"
    triggered_filters: List[str] = []
    context: str
    template_used: str
    raw_filter_summary: Dict[str, Any] = {}



def extract_text_values(payload: Any) -> str:
    """Recursively extract non-empty string values from nested dicts/lists for clean Model Armor screening."""
    parts: List[str] = []

    def _walk(node: Any) -> None:
        if isinstance(node, str):
            stripped = node.strip()
            if stripped:
                parts.append(stripped)
        elif isinstance(node, dict):
            for val in node.values():
                _walk(val)
        elif isinstance(node, (list, tuple)):
            for item in node:
                _walk(item)

    _walk(payload)
    return "\n".join(parts)



def screen_structured_payload(
    payload: Any,
    context: str,
    block_on_match: bool = True,
) -> SafetyScreenResult:
    """Screen each multi-word text field in a structured payload concurrently to prevent dilution."""
    import time
    from concurrent.futures import ThreadPoolExecutor, as_completed

    seen = set()
    candidates: List[str] = []

    def _collect(node: Any) -> None:
        if isinstance(node, str):
            cleaned = node.strip()
            if len(cleaned) >= 12 and " " in cleaned and cleaned not in seen:
                seen.add(cleaned)
                candidates.append(cleaned)
        elif isinstance(node, dict):
            for val in node.values():
                _collect(val)
        elif isinstance(node, (list, tuple)):
            for item in node:
                _collect(item)

    _collect(payload)
    if not candidates:
        return screen_user_text(text="empty_payload", context=context, block_on_match=block_on_match)

    fail_closed = os.getenv("MODEL_ARMOR_FAIL_CLOSED", "true").lower() == "true"
    last_result: Optional[SafetyScreenResult] = None

    def _screen_with_retry(field_text: str) -> SafetyScreenResult:
        for attempt in range(3):
            try:
                return screen_user_text(text=field_text, context=context, block_on_match=False)
            except HTTPException as exc:
                if exc.status_code == 503 and attempt < 2:
                    time.sleep(0.5 * (2 ** attempt))
                    continue
                raise

    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = {
            pool.submit(_screen_with_retry, field_text): field_text
            for field_text in candidates
        }
        for future in as_completed(futures):
            res = future.result()
            last_result = res
            if res.invocation_result != "SUCCESS" and fail_closed:
                raise HTTPException(
                    status_code=503,
                    detail=f"Safety screening did not complete cleanly ({res.invocation_result}).",
                )
            if not res.is_safe:
                if block_on_match:
                    raise HTTPException(
                        status_code=422,
                        detail={
                            "error": "MODEL_ARMOR_SAFETY_VIOLATION",
                            "message": "Content blocked by Responsible AI security screening.",
                            "context": context,
                            "triggered_filters": res.triggered_filters,
                        },
                    )
                return res

    return last_result  # type: ignore[return-value]


def redact_phi_for_logs(text: str) -> str:
    """Mask common direct identifiers before writing error snippets to logs."""
    if not text:
        return ""
    masked = text
    for pattern, replacement in _LOG_REDACTION_PATTERNS:
        masked = pattern.sub(replacement, masked)
    return masked


def _get_armor_config() -> tuple[bool, str, str, str, bool]:
    enabled = os.getenv("MODEL_ARMOR_ENABLED", "true").lower() == "true"
    project_id = os.getenv("GCP_PROJECT_ID", "gcp-ai-st")
    location = os.getenv("MODEL_ARMOR_LOCATION", "us-central1")
    template_id = os.getenv("MODEL_ARMOR_TEMPLATE_ID", "pv-safety-template")
    fail_closed = os.getenv("MODEL_ARMOR_FAIL_CLOSED", "true").lower() == "true"
    return enabled, project_id, location, template_id, fail_closed


def _get_armor_client(location: str) -> modelarmor_v1.ModelArmorClient:
    """Regional templates require an explicit regional API endpoint."""
    api_endpoint = f"modelarmor.{location}.rep.googleapis.com"
    return modelarmor_v1.ModelArmorClient(
        transport="rest",
        client_options=ClientOptions(api_endpoint=api_endpoint),
    )


def _extract_triggered_filters(response_dict: Dict[str, Any]) -> tuple[List[str], Dict[str, Any]]:
    sanitization = response_dict.get("sanitization_result", {})
    filter_results = sanitization.get("filter_results", {})
    triggered: List[str] = []
    summary: Dict[str, Any] = {}

    for filter_name, filter_payload in filter_results.items():
        if not isinstance(filter_payload, dict):
            continue
        for inner_payload in filter_payload.values():
            if not isinstance(inner_payload, dict):
                continue
            match_state = inner_payload.get("match_state")
            if not match_state and isinstance(inner_payload.get("inspect_result"), dict):
                match_state = inner_payload["inspect_result"].get("match_state")
            if match_state:
                summary[filter_name] = match_state
                if match_state == "MATCH_FOUND":
                    triggered.append(filter_name)

    return triggered, summary


def _evaluate_result(
    response: Any,
    response_cls: Any,
    context: str,
    template_name: str,
    block_on_match: bool,
    fail_closed: bool,
    allow_sdp_in_clinical_input: bool = False,
) -> SafetyScreenResult:
    response_dict = response_cls.to_dict(response, use_integers_for_enums=False)
    sanitization = response_dict.get("sanitization_result", {})
    match_state = sanitization.get("filter_match_state", "FILTER_MATCH_STATE_UNSPECIFIED")
    invocation_result = sanitization.get("invocation_result", "INVOCATION_RESULT_UNSPECIFIED")
    triggered, summary = _extract_triggered_filters(response_dict)

    if invocation_result != "SUCCESS" and fail_closed:
        logger.error(
            "Model Armor incomplete invocation | context=%s | invocation_result=%s | details=%s",
            context,
            invocation_result,
            sanitization,
        )
        raise HTTPException(
            status_code=503,
            detail=f"Safety screening did not complete cleanly ({invocation_result}).",
        )

    # On clinical input, allow Basic SDP matches (audited in logs) while blocking threats
    blocking_filters = [
        f for f in triggered if not (allow_sdp_in_clinical_input and f == "sdp")
    ]
    is_safe = len(blocking_filters) == 0 and (
        match_state != "MATCH_FOUND"
        or (allow_sdp_in_clinical_input and len(triggered) > 0 and set(triggered) == {"sdp"})
    )

    result = SafetyScreenResult(
        is_safe=is_safe,
        match_state=match_state,
        invocation_result=invocation_result,
        triggered_filters=triggered,
        context=context,
        template_used=template_name,
        raw_filter_summary=summary,
    )

    if not is_safe:
        logger.warning(
            "Model Armor BLOCKED | context=%s | match_state=%s | filters=%s",
            context,
            match_state,
            blocking_filters,
        )
        if block_on_match:
            raise HTTPException(
                status_code=422,
                detail={
                    "error": "MODEL_ARMOR_SAFETY_VIOLATION",
                    "message": "Content blocked by Responsible AI security screening.",
                    "context": context,
                    "triggered_filters": blocking_filters,
                },
            )
    elif triggered:
        logger.info(
            "Model Armor AUDIT FLAG (allowed) | context=%s | filters=%s",
            context,
            triggered,
        )

    return result


def screen_user_text(
    text: str,
    context: str = "user_input",
    block_on_match: bool = True,
    allow_sdp_in_clinical_input: bool = True,
) -> SafetyScreenResult:
    """Screen untrusted text (transcripts, extracted notes, case JSON) before LLM calls."""
    enabled, project_id, location, template_id, fail_closed = _get_armor_config()
    template_name = f"projects/{project_id}/locations/{location}/templates/{template_id}"

    if not enabled or not text or not text.strip():
        return SafetyScreenResult(
            is_safe=True,
            match_state="SKIPPED",
            context=context,
            template_used=template_name,
        )

    try:
        client = _get_armor_client(location)
        request = modelarmor_v1.SanitizeUserPromptRequest(
            name=template_name,
            user_prompt_data=modelarmor_v1.DataItem(text=text),
        )
        response = client.sanitize_user_prompt(request=request)
        return _evaluate_result(
            response=response,
            response_cls=modelarmor_v1.SanitizeUserPromptResponse,
            context=context,
            template_name=template_name,
            block_on_match=block_on_match,
            fail_closed=fail_closed,
            allow_sdp_in_clinical_input=allow_sdp_in_clinical_input,
        )
    except HTTPException:
        raise
    except Exception as exc:
        logger.error("Model Armor input screen failed (%s): %s", context, redact_phi_for_logs(str(exc)))
        if fail_closed:
            raise HTTPException(
                status_code=503,
                detail="Safety screening service temporarily unavailable (fail-closed policy).",
            )
        return SafetyScreenResult(
            is_safe=True,
            match_state="FAIL_OPEN_BYPASSED",
            context=context,
            template_used=template_name,
        )


def screen_pdf_bytes(
    pdf_bytes: bytes,
    context: str = "uploaded_pdf",
    block_on_match: bool = True,
) -> SafetyScreenResult:
    """Screen raw uploaded PDF bytes (up to 4 MB); larger PDFs are screened post-extraction."""
    enabled, project_id, location, template_id, fail_closed = _get_armor_config()
    template_name = f"projects/{project_id}/locations/{location}/templates/{template_id}"

    if not enabled or not pdf_bytes:
        return SafetyScreenResult(
            is_safe=True,
            match_state="SKIPPED",
            context=context,
            template_used=template_name,
        )

    if len(pdf_bytes) > MAX_DIRECT_PDF_BYTES:
        logger.warning(
            "Model Armor PDF rejected (size > 3.99 MB) | context=%s | size=%d",
            context,
            len(pdf_bytes),
        )
        raise HTTPException(
            status_code=413,
            detail={
                "error": "PDF_SIZE_LIMIT_EXCEEDED",
                "message": "PDF exceeds the maximum allowed size of 3.99 MB for security screening.",
                "context": context,
                "file_size_bytes": len(pdf_bytes),
                "max_size_bytes": MAX_DIRECT_PDF_BYTES,
            },
        )

    if not pdf_bytes.lstrip().startswith(b"%PDF-"):
        raise HTTPException(
            status_code=400,
            detail={
                "error": "INVALID_PDF_FORMAT",
                "message": "Uploaded file is not a valid PDF document.",
                "context": context,
            },
        )

    from google.api_core.exceptions import InvalidArgument

    try:
        client = _get_armor_client(location)
        request = modelarmor_v1.SanitizeUserPromptRequest(
            name=template_name,
            user_prompt_data=modelarmor_v1.DataItem(
                byte_item=modelarmor_v1.ByteDataItem(
                    byte_data_type=modelarmor_v1.ByteDataItem.ByteItemType.PDF,
                    byte_data=pdf_bytes,
                )
            ),
        )
        response = client.sanitize_user_prompt(request=request)
        return _evaluate_result(
            response=response,
            response_cls=modelarmor_v1.SanitizeUserPromptResponse,
            context=context,
            template_name=template_name,
            block_on_match=block_on_match,
            fail_closed=fail_closed,
            allow_sdp_in_clinical_input=True,
        )
    except HTTPException:
        raise
    except InvalidArgument as exc:
        raise HTTPException(
            status_code=400,
            detail={
                "error": "INVALID_PDF_CONTENT",
                "message": f"PDF could not be parsed for security screening: {exc}",
                "context": context,
            },
        )
    except Exception as exc:
        logger.error("Model Armor PDF screen failed (%s): %s", context, redact_phi_for_logs(str(exc)))
        if fail_closed:
            raise HTTPException(
                status_code=503,
                detail="PDF safety screening service temporarily unavailable (fail-closed policy).",
            )
        return SafetyScreenResult(
            is_safe=True,
            match_state="FAIL_OPEN_BYPASSED",
            context=context,
            template_used=template_name,
        )


def screen_model_output(
    text: str,
    context: str = "model_output",
    block_on_match: bool = True,
) -> SafetyScreenResult:
    """Screen Gemini-generated clinical narratives and triage notes before persistence."""
    enabled, project_id, location, template_id, fail_closed = _get_armor_config()
    template_name = f"projects/{project_id}/locations/{location}/templates/{template_id}"

    if not enabled or not text or not text.strip():
        return SafetyScreenResult(
            is_safe=True,
            match_state="SKIPPED",
            context=context,
            template_used=template_name,
        )

    try:
        client = _get_armor_client(location)
        request = modelarmor_v1.SanitizeModelResponseRequest(
            name=template_name,
            model_response_data=modelarmor_v1.DataItem(text=text),
        )
        response = client.sanitize_model_response(request=request)
        return _evaluate_result(
            response=response,
            response_cls=modelarmor_v1.SanitizeModelResponseResponse,
            context=context,
            template_name=template_name,
            block_on_match=block_on_match,
            fail_closed=fail_closed,
            allow_sdp_in_clinical_input=False,
        )
    except HTTPException:
        raise
    except Exception as exc:
        logger.error("Model Armor output screen failed (%s): %s", context, redact_phi_for_logs(str(exc)))
        if fail_closed:
            raise HTTPException(
                status_code=503,
                detail="Output safety screening service temporarily unavailable (fail-closed policy).",
            )
        return SafetyScreenResult(
            is_safe=True,
            match_state="FAIL_OPEN_BYPASSED",
            context=context,
            template_used=template_name,
        )

MAX_DIRECT_IMAGE_BYTES = 3_990_000  # Strict 3.99 MB cap (< 4 MB Model Armor limit)


def _is_supported_image_bytes(data: bytes) -> bool:
    return (
        data.startswith(b"\xff\xd8\xff")          # JPEG
        or data.startswith(b"\x89PNG\r\n\x1a\n")  # PNG
        or data.startswith(b"BM")                    # BMP
    )


def screen_image_bytes(
    image_bytes: bytes,
    context: str = "uploaded_image",
    block_on_match: bool = True,
) -> SafetyScreenResult:
    """Screen standalone JPEG/PNG/BMP bytes (<= 3.99 MB) via dedicated 'us' Model Armor image template."""
    from google.api_core.exceptions import InvalidArgument

    enabled, project_id, _, _, fail_closed = _get_armor_config()
    img_location = os.getenv("MODEL_ARMOR_IMAGE_LOCATION", "us")
    img_template_id = os.getenv("MODEL_ARMOR_IMAGE_TEMPLATE_ID", "pv-safety-image-template")
    template_name = f"projects/{project_id}/locations/{img_location}/templates/{img_template_id}"

    if not enabled or not image_bytes:
        return SafetyScreenResult(
            is_safe=True,
            match_state="SKIPPED",
            context=context,
            template_used=template_name,
        )

    if len(image_bytes) > MAX_DIRECT_IMAGE_BYTES:
        logger.warning("Model Armor image rejected (size > 3.99 MB) | context=%s | size=%d", context, len(image_bytes))
        raise HTTPException(
            status_code=413,
            detail={
                "error": "IMAGE_SIZE_LIMIT_EXCEEDED",
                "message": "Image exceeds the maximum allowed size of 3.99 MB for security screening.",
                "context": context,
                "file_size_bytes": len(image_bytes),
                "max_size_bytes": MAX_DIRECT_IMAGE_BYTES,
            },
        )

    if not _is_supported_image_bytes(image_bytes):
        raise HTTPException(
            status_code=400,
            detail={
                "error": "UNSUPPORTED_IMAGE_FORMAT",
                "message": "Only JPEG, PNG, and BMP images are supported for security screening.",
                "context": context,
            },
        )

    try:
        client = _get_armor_client(img_location)
        request = modelarmor_v1.SanitizeUserPromptRequest(
            name=template_name,
            user_prompt_data=modelarmor_v1.DataItem(
                byte_item=modelarmor_v1.ByteDataItem(
                    byte_data_type=modelarmor_v1.ByteDataItem.ByteItemType.IMAGE,
                    byte_data=image_bytes,
                )
            ),
        )
        response = client.sanitize_user_prompt(request=request)
        return _evaluate_result(
            response=response,
            response_cls=modelarmor_v1.SanitizeUserPromptResponse,
            context=context,
            template_name=template_name,
            block_on_match=block_on_match,
            fail_closed=fail_closed,
            allow_sdp_in_clinical_input=True,
        )
    except HTTPException:
        raise
    except InvalidArgument as exc:
        raise HTTPException(
            status_code=400,
            detail={
                "error": "INVALID_IMAGE_CONTENT",
                "message": f"Image could not be decoded for security screening: {exc}",
                "context": context,
            },
        )
    except Exception as exc:
        logger.error("Model Armor image screen failed (%s): %s", context, redact_phi_for_logs(str(exc)))
        if fail_closed:
            raise HTTPException(
                status_code=503,
                detail="Image safety screening service temporarily unavailable (fail-closed policy).",
            )
        return SafetyScreenResult(
            is_safe=True,
            match_state="FAIL_OPEN_BYPASSED",
            context=context,
            template_used=template_name,
        )
