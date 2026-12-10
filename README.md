# Smart Adverse Event Platform (Pharmacovigilance AI POC)

An AI-powered pharmacovigilance platform built on Google Cloud Platform (**FastAPI**, **Vertex AI Gemini**, **GCS**) that extracts and triangulates multimodal adverse event evidence from medical PDFs, prescriptions, medicine packaging photos, and patient audio. It pairs deterministic Python anti-hallucination guardrails with automated **Naranjo** & **WHO-UMC** causality scoring, **ICH E2A** seriousness triage, and **ICH E2B(R3)**-aligned ICSR drafting for safety physician review.

---

## Key Capabilities (Implemented)

- **Multimodal Ingestion & Extraction (Sprint 4):** Processes medical history PDFs, prescription/pharmacy bills, packaging photos, and Hindi patient audio with `pypdf` grounding, readability checks, dual-pass verbatim transcripts, and 4-way cross-document triangulation (`extraction.json`).
- **Hybrid Naranjo Causality Engine (Sprint 5.1):** Injects the official 10-question `NARANJO_MATRIX` at `temperature=0.0` with deterministic Python scoring and a hard Q3 null-recovery guardrail (`naranjo_assessment.json`).
- **WHO-UMC & ICH E2A Seriousness Triage (Sprint 5.2):** Evaluates 4 WHO-UMC causality pillars and 6 official ICH E2A seriousness criteria with deterministic overrides capping unverified `"Certain"` classifications and enforcing urgency floors (`clinical_triage.json`).
- **ICH E2B(R3) Master ICSR Draft (Sprint 5.3):** 100% deterministic Python assembly of Sections D (Patient), F (Labs), and G (Drugs), paired with scoped AI narrative drafting (Section H.1), compliant MedDRA draft tagging (`DRAFT_PENDING_LICENSED_MEDDRA_VERIFICATION`), and mandatory human sign-off locks (`assessment.json`).

---

## Tech Stack

- **Backend:** Python, FastAPI, Pydantic, Uvicorn
- **AI / ML:** Google Vertex AI (`gemini-3-flash-preview`)
- **Cloud & Storage:** Google Cloud Storage (GCS)

---

## Quick Start

```bash
# 1. Navigate to backend directory
cd backend

# 2. Install dependencies
pip install -r requirements.txt



# 4. Run the FastAPI server
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
```

Interactive API docs are available at `http://localhost:8000/docs`.

---

## Core API Endpoints

| Pipeline | Endpoint | Description |
| :--- | :--- | :--- |
| **Extraction (Sprint 4)** | `POST /api/v1/extraction/{patient_id}/run-all` | Runs multimodal extraction (PDFs, photo, audio) + 4-way triangulation |
| **Naranjo (Sprint 5.1)** | `POST /api/v1/assessment/{patient_id}/naranjo` | Hybrid AI + deterministic Python Naranjo ADR probability scoring |
| **Triage (Sprint 5.2)** | `POST /api/v1/assessment/{patient_id}/triage` | WHO-UMC causality & ICH E2A seriousness/urgency triage |
| **ICSR Draft (Sprint 5.3)** | `POST /api/v1/assessment/{patient_id}/icsr` | Generates ICH E2B(R3)-aligned master `assessment.json` |
| **Full Assessment** | `POST /api/v1/assessment/{patient_id}/run-all` | One-click Sprint 5 orchestrator (Naranjo → Triage → ICSR) |

*(All endpoints support `GET` for zero-LLM-cost retrieval of persisted GCS artifacts.)*

---

## Roadmap

- [x] **Sprints 1–5:** GCP Setup, FastAPI Foundation, GCS Ingestion, Multimodal Extraction & Guardrails, PV Reasoning Engine
- [ ] **Sprint 6:** RAG Implementation & Source Verification
- [ ] **Sprint 7:** Responsible AI — Google Model Armor
- [ ] **Sprint 8:** AI Evals & Model Performance Evaluation
- [ ] **Sprint 9:** Firestore Database & Case Management
- [ ] **Sprint 10:** Background Processing & SLA Management
- [ ] **Sprint 11–12:** React Frontend Development, Full Integration & Testing

---

## Regulatory Disclaimer

This platform is an AI-assisted clinical decision support proof-of-concept. All causality assessments, seriousness classifications, draft MedDRA terms, and ICSR narratives require verification and sign-off by a qualified pharmacovigilance physician (`requires_human_review: true`).
