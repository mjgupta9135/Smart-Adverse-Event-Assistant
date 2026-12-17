import json
import mimetypes
import os
import sys
import time
import requests

API_KEY = os.environ["FIREBASE_WEB_API_KEY"]
BASE = "http://localhost:8000"

if len(sys.argv) != 5:
    print("Usage: PYTHONPATH=. ./venv/bin/python scripts/test_full_live_pipeline.py <medical_history.pdf> <prescription_bill.pdf> <medicine_photo.png> <audio.wav>")
    sys.exit(1)

medical_path, bill_path, photo_path, audio_path = sys.argv[1:5]


def get_token(email: str, password: str = "TestPass123!") -> str:
    r = requests.post(
        f"https://identitytoolkit.googleapis.com/v1/accounts:signInWithPassword?key={API_KEY}",
        json={"email": email, "password": password, "returnSecureToken": True},
        timeout=15,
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
    return requests.request(method, f"{BASE}{path}", headers=headers, timeout=60, **kwargs)


def open_file(path: str):
    mime = mimetypes.guess_type(path)[0] or "application/octet-stream"
    return (os.path.basename(path), open(path, "rb"), mime)


# 1. Patient uploads all 4 documents
print("\n[1/4] Patient uploading 4 documents...")
files = {
    "medical_history": open_file(medical_path),
    "prescription_or_bill": open_file(bill_path),
    "medicine_photo": open_file(photo_path),
    "audio_description": open_file(audio_path),
}
try:
    upload_resp = req("patient", "POST", "/api/v1/documents/upload", files=files)
finally:
    for _, fobj, _ in files.values():
        fobj.close()

assert upload_resp.status_code in (200, 201), f"Upload failed ({upload_resp.status_code}): {upload_resp.text}"
upload_data = upload_resp.json()
patient_id = upload_data["patient_id"]
print(f"[PASS] Uploaded successfully! patient_id={patient_id}")

# 2. Poll until BackgroundTasks finishes Extraction + Assessment
print("\n[2/4] Waiting for BackgroundTasks AI pipeline (UPLOADED -> PROCESSING -> READY_FOR_REVIEW)...")
last_status = None
for attempt in range(60):  # up to 5 minutes
    r = req("admin", "GET", f"/api/v1/cases/{patient_id}")
    r.raise_for_status()
    case = r.json()
    curr_status = case["status"]
    if curr_status != last_status:
        print(f"  -> Status changed: {curr_status}")
        last_status = curr_status
    if curr_status == "READY_FOR_REVIEW":
        break
    time.sleep(5)
else:
    print("[TIMEOUT] Pipeline did not reach READY_FOR_REVIEW in 5 minutes. Check /tmp/uvicorn.log.")
    sys.exit(1)

# 3. Admin assigns case to doctor
print("\n[3/4] Admin assigning case to doctor@smartpv.test...")
doctor_uid = req("doctor", "GET", "/api/v1/auth/me").json()["uid"]
assign_resp = req(
    "admin",
    "POST",
    f"/api/v1/cases/{patient_id}/assign",
    json={"doctor_uid": doctor_uid, "department": "Cardiology"},
)
assert assign_resp.status_code == 200, f"Assign failed: {assign_resp.status_code} {assign_resp.text}"
print(f"[PASS] Assigned {patient_id} to doctor ({doctor_uid})")

# 4. Doctor views assigned case + AI outputs
print("\n[4/4] Doctor viewing case details...")
doc_list = req("doctor", "GET", "/api/v1/cases/assigned").json()
assert any(c["patient_id"] == patient_id for c in doc_list), "Case missing from doctor /assigned list"

doc_case = req("doctor", "GET", f"/api/v1/cases/{patient_id}").json()
print(f"[PASS] Doctor retrieved full case: status={doc_case['status']}")
print("\n--- Doctor View: Uploaded Documents ---")
for d in doc_case.get("uploaded_documents", []):
    print(f"  - {d['doc_type']}: {d['filename']} ({d['gcs_uri']})")

print("\n--- Doctor View: AI Processed Data (keys) ---")
print(json.dumps(list((doc_case.get("processed_data") or {}).keys()), indent=2))

print("\n--- Doctor View: AI Report Draft (keys) ---")
print(json.dumps(list((doc_case.get("report_draft") or {}).keys()), indent=2))

print("\nFULL LIVE PIPELINE TEST PASSED.")
