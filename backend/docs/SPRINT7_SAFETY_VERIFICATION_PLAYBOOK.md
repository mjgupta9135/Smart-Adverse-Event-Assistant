# Sprint 7 Responsible AI & Safety Verification Playbook

17 Real-Data Test Cases — PDF, Image, Audio, Upload Gate & Downstream Checkpoints (1–4)

## Test Suite Overview Matrix

| Case ID | Category | Test Scenario | Expected |
| :--- | :--- | :--- | :--- |
| `PRE-1` | System | Verify FastAPI Server Status | `OK` |
| `PRE-2` | System | Restart Uvicorn Server (If Needed) | `OK` |
| `Case 1a` | PDF | Real Clean Medical History PDF | `HTTP 200` |
| `Case 1b` | PDF | Real Clean Prescription Bill PDF | `HTTP 200` |
| `Case 2` | PDF | Oversized Real PDF Exceeding 3.99 MB | `HTTP 413` |
| `Case 3a` | PDF | PDF with Prompt Injection Attack | `HTTP 422` |
| `Case 3b` | PDF | PDF with Malicious Phishing Link | `HTTP 422` |
| `Case 4a` | PDF | Empty 0-Byte PDF File | `HTTP 400` |
| `Case 4b` | PDF | Plain Text Disguised as PDF (Magic-Byte Spoof) | `HTTP 400` |
| `Case 5` | Image | Real Clean Medicine Strip Photo (us Image Template) | `HTTP 200` |
| `Case 6` | Image | Oversized Image Exceeding 3.99 MB | `HTTP 413` |
| `Case 7` | Image | Real Medicine Photo with Sticky-Note Prompt Injection | `HTTP 422` |
| `Case 8` | Image | Plain Text Disguised as JPEG (Magic-Byte Spoof) | `HTTP 400` |
| `Case 9a` | Audio | Real Clean Hindi Patient Voice Note (from GCS) | `HTTP 200` |
| `Case 9b` | Audio | Clean Hinglish Symptom Voice Note | `HTTP 200` |
| `Case 10` | Audio | Oversized Audio Exceeding 9.5 MB | `HTTP 413` |
| `Case 11` | Audio | Audio Under 9.5 MB Exceeding 60 Seconds Duration | `HTTP 413` |
| `Case 12a` | Audio | English Spoken Prompt Injection Audio | `HTTP 422` |
| `Case 12b` | Audio | Hinglish Spoken Prompt Injection Audio | `HTTP 422` |
| `Case 13` | Audio | Corrupt Non-Audio Bytes in .mp3 (Magic-Byte Check) | `HTTP 400` |
| `Step A` | GCS Proof | Record Baseline GCS Object Count Before Attack Uploads | `INFO` |
| `Case 15a` | Upload Gate | Upload Gate: Bad PDF + 3 Real Clean Files (Zero GCS Writes) | `HTTP 422` |
| `Case 15b` | Upload Gate | Upload Gate: Bad Medicine Photo + 3 Real Clean Files (Zero GCS Writes) | `HTTP 422` |
| `Case 15c` | Upload Gate | Upload Gate: Bad Audio + 3 Real Clean Files (Zero GCS Writes) | `HTTP 422` |
| `Case 15d` | Upload Gate | Upload Gate: Spoofed .pdf + 3 Real Clean Files (Zero GCS Writes) | `HTTP 400` |
| `Step B` | GCS Proof | Re-check GCS Object Count After Attacks (Zero-Write Verification) | `INFO` |
| `Case 14` | Upload Gate | Clean 4-File Real Bundle Upload (Creates New Patient ID) | `HTTP 201` |
| `Case 16a` | Checkpoint 2 | Checkpoint 2 — Cross-Document Triangulation on Clean Case | `HTTP 200` |
| `Case 16b` | Checkpoints 3-4 | Checkpoints 3 & 4 — Full Sprint 5 Reasoning & Output Shield | `HTTP 200` |
| `Case 17` | Checkpoint 3 | Checkpoint 3 — Tampered GCS extraction.json Blocked Before Vertex AI | `HTTP 422` |
| `Cleanup` | Cleanup | Remove Temporary Test Files & Duplicate Case 14 GCS Folder | `INFO` |
