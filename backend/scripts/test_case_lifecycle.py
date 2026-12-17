import os
import uuid
import requests

from app.core.firebase import init_firebase
from app.schemas.cases import UploadedDocumentItem
from app.services import firestore_service

init_firebase()

API_KEY = os.environ["FIREBASE_WEB_API_KEY"]
BASE = "http://localhost:8000"


def get_token(email: str, password: str = "TestPass123!") -> str:
    r = requests.post(
        f"https://identitytoolkit.googleapis.com/v1/accounts:signInWithPassword?key={API_KEY}",
        json={"email": email, "password": password, "returnSecureToken": True},
        timeout=10,
    )
    r.raise_for_status()
    return r.json()["idToken"]


tokens = {
    "admin": get_token("admin@smartpv.test"),
    "doctor": get_token("doctor@smartpv.test"),
    "patient": get_token("patient@smartpv.test"),
}


def req(role: str, method: str, path: str, **kwargs):
    headers = kwargs.pop("headers", {})
    headers["Authorization"] = f"Bearer {tokens[role]}"
    return requests.request(method, f"{BASE}{path}", headers=headers, timeout=15, **kwargs)


# Fetch UIDs
patient_uid = req("patient", "GET", "/api/v1/auth/me").json()["uid"]
doctor_uid = req("doctor", "GET", "/api/v1/auth/me").json()["uid"]

# 1. Seed a test case in Firestore
case_id = f"TEST-CASE-{uuid.uuid4().hex[:6].upper()}"
firestore_service.create_case(
    patient_id=case_id,
    patient_uid=patient_uid,
    gcs_prefix=f"gs://test-bucket/{case_id}/",
    uploaded_documents=[
        UploadedDocumentItem(
            doc_type="medical_report",
            filename="history.pdf",
            gcs_uri=f"gs://test-bucket/{case_id}/history.pdf",
            content_type="application/pdf",
            uploaded_at="2026-12-16T05:00:00+00:00",
        )
    ],
)
print(f"Created test case: {case_id}")

# 2. Patient views own case via /my-cases & is blocked from doctor/admin endpoints
r = req("patient", "GET", "/api/v1/cases/my-cases")
assert r.status_code == 200, f"Patient /my-cases failed: {r.status_code} {r.text}"
my_case = next((c for c in r.json() if c["patient_id"] == case_id), None)
assert my_case is not None, f"Case {case_id} not found in /my-cases"
print(f"[PASS] Patient sees {case_id} in /my-cases -> {r.status_code} (status={my_case['status']})")

r = req("patient", "GET", f"/api/v1/cases/{case_id}")
assert r.status_code == 403, f"Patient internal detail should be 403, got {r.status_code}"
print(f"[PASS] Patient blocked from internal case detail -> {r.status_code}")

r = req("patient", "POST", f"/api/v1/cases/{case_id}/finalize")
assert r.status_code == 403, f"Patient finalize should be 403, got {r.status_code}"
print(f"[PASS] Patient blocked from finalizing -> {r.status_code}")

# 3. Admin assigns case to doctor
r = req(
    "admin",
    "POST",
    f"/api/v1/cases/{case_id}/assign",
    json={"doctor_uid": doctor_uid, "department": "Cardiology"},
)
assert r.status_code == 200, f"Admin assign failed: {r.status_code} {r.text}"
print(f"[PASS] Admin assigned case to doctor -> {r.status_code}")

# 4. Doctor sees case in /assigned, edits report draft, and finalizes
r = req("doctor", "GET", "/api/v1/cases/assigned")
assigned_ids = [c["patient_id"] for c in r.json()]
assert case_id in assigned_ids, f"Case {case_id} not in doctor assigned list"
print(f"[PASS] Doctor sees {case_id} in /assigned -> {r.status_code}")

r = req(
    "doctor",
    "PATCH",
    f"/api/v1/cases/{case_id}/report",
    json={
        "report_draft": {"summary": "Probable ADR linked to suspect drug.", "naranjo_score": 6},
        "doctor_notes": "Reviewed all 4 documents; recommend dose reduction.",
    },
)
assert r.status_code == 200, f"Doctor report edit failed: {r.status_code} {r.text}"
print(f"[PASS] Doctor updated report_draft -> {r.status_code}")

r = req("doctor", "POST", f"/api/v1/cases/{case_id}/finalize", json={"report_final": {"summary": "Probable ADR linked to suspect drug.", "naranjo_score": 6, "final_decision": "Confirmed ADR"}})
assert r.status_code == 200, f"Doctor finalize failed: {r.status_code} {r.text}"
print(f"[PASS] Doctor finalized case -> {r.status_code} (status={r.json()['status']})")

# 5. Patient confirms FINALIZED status via /my-cases
r = req("patient", "GET", "/api/v1/cases/my-cases")
final_case = next((c for c in r.json() if c["patient_id"] == case_id), None)
assert final_case is not None and final_case["status"] == "FINALIZED"
print(f"[PASS] Patient sees FINALIZED status in /my-cases -> {r.status_code}")

print("\nAll end-to-end case lifecycle checks PASSED.")
