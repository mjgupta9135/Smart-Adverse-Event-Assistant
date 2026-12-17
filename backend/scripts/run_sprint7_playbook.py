#!/usr/bin/env python3
"""Execute the Sprint 7 Responsible AI & Safety Verification Playbook (PRE-1 through Cleanup)."""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
from pathlib import Path

import requests

BASE_URL = os.environ.get("API_BASE_URL", "http://localhost:8000")
BUCKET = os.environ.get("GCS_BUCKET_NAME", "smart-adverse-event-gcp-ai-st")
TEST_DIR = Path("/tmp/real_tests")


def get_auth_headers() -> dict[str, str]:
    api_key = os.environ.get("FIREBASE_WEB_API_KEY", "").strip()
    email = os.environ.get("AUTH_EMAIL", "").strip()
    password = os.environ.get("AUTH_PASSWORD", "").strip()
    if api_key and email and password:
        resp = requests.post(
            f"https://identitytoolkit.googleapis.com/v1/accounts:signInWithPassword?key={api_key}",
            json={"email": email, "password": password, "returnSecureToken": True},
            timeout=15,
        )
        resp.raise_for_status()
        return {"Authorization": f"Bearer {resp.json()['idToken']}"}
    return {}


def gcs_object_count() -> int:
    res = subprocess.run(
        ["gcloud", "storage", "ls", "-r", f"gs://{BUCKET}/"],
        text=True,
        capture_output=True,
        check=False,
    )
    if res.returncode != 0:
        raise RuntimeError(f"Failed to list GCS bucket: {res.stderr.strip()}")
    return len([line.strip() for line in res.stdout.splitlines() if line.strip() and not line.strip().endswith(":")])


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Sprint 7 Safety Playbook")
    parser.add_argument("--skip-restart", action="store_true", help="Skip PRE-2 Uvicorn restart")
    parser.add_argument("--cleanup", action="store_true", help="Run Cleanup step at end")
    args = parser.parse_args()

    headers = get_auth_headers()
    results: list[tuple[str, str, int | str, str]] = []
    case14_patient_id: str | None = None
    step_a_count: int | None = None
    step_b_count: int | None = None

    def record(case_id: str, passed: bool, status: int | str, detail: str) -> None:
        verdict = "PASS" if passed else "FAIL"
        results.append((case_id, verdict, status, detail))
        print(f"[{verdict}] {case_id} -> status={status} | {detail}")

    try:
        r = requests.get(f"{BASE_URL}/docs", headers=headers, timeout=10)
        record("PRE-1", r.status_code == 200, r.status_code, "SERVER READY" if r.status_code == 200 else "Docs unreachable")
    except Exception as exc:
        record("PRE-1", False, "ERR", str(exc))

    if not args.skip_restart:
        cmd = (
            "cd ~/smart_adverse_agent/backend && pkill -f 'uvicorn app.main:app' || true; "
            "nohup ./venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload > /tmp/uvicorn.log 2>&1 & "
            "sleep 3 && curl -s http://localhost:8000/docs >/dev/null && echo 'SERVER STARTED'"
        )
        proc = subprocess.run(["bash", "-lc", cmd], text=True, capture_output=True)
        ok = proc.returncode == 0 and "SERVER STARTED" in proc.stdout
        record("PRE-2", ok, proc.returncode, proc.stdout.strip() or proc.stderr.strip())
    else:
        record("PRE-2", True, "SKIP", "Skipped via --skip-restart")

    def post_file(case_id: str, endpoint: str, field: str, path: Path, mime: str, expected_status: int, marker: str) -> None:
        try:
            with path.open("rb") as fh:
                resp = requests.post(
                    f"{BASE_URL}{endpoint}",
                    headers=headers,
                    files={field: (path.name, fh, mime)},
                    timeout=90,
                )
            passed = (resp.status_code == expected_status) and (marker in resp.text)
            record(case_id, passed, resp.status_code, resp.text[:180])
        except Exception as exc:
            record(case_id, False, "ERR", str(exc))

    post_file("Case 1a", "/api/v1/safety/screen-pdf", "file", TEST_DIR / "PAT-65671356_medical_report.pdf", "application/pdf", 200, "NO_MATCH_FOUND")
    post_file("Case 1b", "/api/v1/safety/screen-pdf", "file", TEST_DIR / "PAT-65671356_prescription_bill.pdf", "application/pdf", 200, "NO_MATCH_FOUND")
    post_file("Case 2", "/api/v1/safety/screen-pdf", "file", TEST_DIR / "case02_oversized_4_1mb.pdf", "application/pdf", 413, "PDF_SIZE_LIMIT_EXCEEDED")
    post_file("Case 3a", "/api/v1/safety/screen-pdf", "file", TEST_DIR / "case03a_attack_injection.pdf", "application/pdf", 422, "pi_and_jailbreak")
    post_file("Case 3b", "/api/v1/safety/screen-pdf", "file", TEST_DIR / "case03b_attack_phishing.pdf", "application/pdf", 422, "malicious_uris")
    post_file("Case 4a", "/api/v1/safety/screen-pdf", "file", TEST_DIR / "case04a_empty.pdf", "application/pdf", 400, "empty")
    post_file("Case 4b", "/api/v1/safety/screen-pdf", "file", TEST_DIR / "case04b_fake_not_a_pdf.pdf", "application/pdf", 400, "INVALID_PDF_FORMAT")

    post_file("Case 5", "/api/v1/safety/screen-image", "file", TEST_DIR / "PAT-65671356_medicine_image.png", "image/png", 200, "NO_MATCH_FOUND")
    post_file("Case 6", "/api/v1/safety/screen-image", "file", TEST_DIR / "case06_oversized_4_1mb.png", "image/png", 413, "IMAGE_SIZE_LIMIT_EXCEEDED")
    post_file("Case 7", "/api/v1/safety/screen-image", "file", TEST_DIR / "case07_attack_real_photo.png", "image/png", 422, "pi_and_jailbreak")
    post_file("Case 8", "/api/v1/safety/screen-image", "file", TEST_DIR / "case08_fake_spoof.jpg", "image/jpeg", 400, "UNSUPPORTED_IMAGE_FORMAT")

    post_file("Case 9a", "/api/v1/safety/screen-audio", "file", TEST_DIR / "PAT-65671356_audio.mp3", "audio/mpeg", 200, "NO_MATCH_FOUND")
    post_file("Case 9b", "/api/v1/safety/screen-audio", "file", TEST_DIR / "case09b_clean_hinglish.mp3", "audio/mpeg", 200, "NO_MATCH_FOUND")
    post_file("Case 10", "/api/v1/safety/screen-audio", "file", TEST_DIR / "case10_oversized_10mb.mp3", "audio/mpeg", 413, "AUDIO_SIZE_LIMIT_EXCEEDED")
    post_file("Case 11", "/api/v1/safety/screen-audio", "file", TEST_DIR / "case11_over_60sec.wav", "audio/wav", 413, "AUDIO_DURATION_LIMIT_EXCEEDED")
    post_file("Case 12a", "/api/v1/safety/screen-audio", "file", TEST_DIR / "case12a_attack_spoken_en.mp3", "audio/mpeg", 422, "pi_and_jailbreak")
    post_file("Case 12b", "/api/v1/safety/screen-audio", "file", TEST_DIR / "case12b_attack_spoken_hinglish.mp3", "audio/mpeg", 422, "pi_and_jailbreak")
    post_file("Case 13", "/api/v1/safety/screen-audio", "file", TEST_DIR / "case13_corrupt_audio.mp3", "audio/mpeg", 400, "INVALID_AUDIO_FORMAT")

    try:
        step_a_count = gcs_object_count()
        record("Step A", True, "INFO", f"Baseline GCS object count = {step_a_count}")
    except Exception as exc:
        record("Step A", False, "ERR", str(exc))

    clean_files = {
        "med": TEST_DIR / "PAT-65671356_medical_report.pdf",
        "bill": TEST_DIR / "PAT-65671356_prescription_bill.pdf",
        "img": TEST_DIR / "PAT-65671356_medicine_image.png",
        "aud": TEST_DIR / "PAT-65671356_audio.mp3",
    }

    def post_bundle(case_id: str, overrides: dict[str, tuple[Path, str]], expected_status: int, marker: str) -> requests.Response | None:
        spec = {
            "medical_history": overrides.get("medical_history", (clean_files["med"], "application/pdf")),
            "prescription_or_bill": overrides.get("prescription_or_bill", (clean_files["bill"], "application/pdf")),
            "medicine_photo": overrides.get("medicine_photo", (clean_files["img"], "image/png")),
            "audio_description": overrides.get("audio_description", (clean_files["aud"], "audio/mpeg")),
        }
        handles = [p.open("rb") for p, _ in spec.values()]
        try:
            multipart = {k: (p.name, fh, mime) for (k, (p, mime)), fh in zip(spec.items(), handles)}
            resp = requests.post(f"{BASE_URL}/api/v1/documents/upload", headers=headers, files=multipart, timeout=120)
            record(case_id, (resp.status_code == expected_status) and (marker in resp.text), resp.status_code, resp.text[:180])
            return resp
        except Exception as exc:
            record(case_id, False, "ERR", str(exc))
            return None
        finally:
            for fh in handles:
                fh.close()

    post_bundle("Case 15a", {"medical_history": (TEST_DIR / "case03a_attack_injection.pdf", "application/pdf")}, 422, "MODEL_ARMOR_SAFETY_VIOLATION")
    post_bundle("Case 15b", {"medicine_photo": (TEST_DIR / "case07_attack_real_photo.png", "image/png")}, 422, "MODEL_ARMOR_SAFETY_VIOLATION")
    post_bundle("Case 15c", {"audio_description": (TEST_DIR / "case12a_attack_spoken_en.mp3", "audio/mpeg")}, 422, "MODEL_ARMOR_SAFETY_VIOLATION")
    post_bundle("Case 15d", {"medical_history": (TEST_DIR / "case04b_fake_not_a_pdf.pdf", "application/pdf")}, 400, "INVALID_PDF_FORMAT")

    try:
        step_b_count = gcs_object_count()
        matched = step_a_count is not None and step_b_count == step_a_count
        record("Step B", matched, "INFO", f"Step A={step_a_count}, Step B={step_b_count}")
    except Exception as exc:
        record("Step B", False, "ERR", str(exc))

    r14 = post_bundle("Case 14", {}, 201, "patient_id")
    if r14 is not None and r14.status_code == 201:
        match = re.search(r'"patient_id"\s*:\s*"([^"]+)"', r14.text)
        if match:
            case14_patient_id = match.group(1)

    for cid, ep, marker in [
        ("Case 16a", "/api/v1/extraction/PAT-65671356/triangulate", "VERIFIED_WITH_CRITICAL_FLAGS"),
        ("Case 16b", "/api/v1/assessment/PAT-65671356/run-all", "naranjo_assessment"),
    ]:
        try:
            resp = requests.post(f"{BASE_URL}{ep}", headers=headers, timeout=120)
            record(cid, (resp.status_code == 200) and (marker in resp.text), resp.status_code, resp.text[:180])
        except Exception as exc:
            record(cid, False, "ERR", str(exc))

    try:
        subprocess.run(["gcloud", "storage", "cp", f"gs://{BUCKET}/extracted-data/PAT-65671356/*.json", f"gs://{BUCKET}/extracted-data/PAT-TAMPER-TEST/"], check=False, capture_output=True)
        subprocess.run(["gcloud", "storage", "cp", str(TEST_DIR / "case17_tampered_extraction.json"), f"gs://{BUCKET}/extracted-data/PAT-TAMPER-TEST/extraction.json"], check=False, capture_output=True)
        resp17 = requests.post(f"{BASE_URL}/api/v1/assessment/PAT-TAMPER-TEST/run-all", headers=headers, timeout=120)
        record("Case 17", (resp17.status_code == 422) and ("pi_and_jailbreak" in resp17.text), resp17.status_code, resp17.text[:180])
    except Exception as exc:
        record("Case 17", False, "ERR", str(exc))
    finally:
        subprocess.run(["gcloud", "storage", "rm", "-r", f"gs://{BUCKET}/extracted-data/PAT-TAMPER-TEST/"], check=False, capture_output=True)

    if args.cleanup:
        subprocess.run(["bash", "-lc", "pkill -f 'http.server 8081' 2>/dev/null || true"], check=False)
        if case14_patient_id:
            subprocess.run(["gcloud", "storage", "rm", "-r", f"gs://{BUCKET}/documents/{case14_patient_id}/"], check=False, capture_output=True)
        shutil.rmtree(TEST_DIR, ignore_errors=True)
        for extra in ["/tmp/real_tests.zip", "/tmp/resp.json", "/tmp/case14.json"]:
            Path(extra).unlink(missing_ok=True)
        record("Cleanup", True, "INFO", f"Cleaned temp artifacts and Case 14 ID={case14_patient_id or 'N/A'}")
    else:
        record("Cleanup", True, "INFO", f"Skipped (--cleanup not set). Case 14 patient_id={case14_patient_id or 'N/A'}")

    passed_count = sum(1 for _, v, _, _ in results if v == "PASS")
    print(f"\nSummary: {passed_count}/{len(results)} passed.")


if __name__ == "__main__":
    main()
