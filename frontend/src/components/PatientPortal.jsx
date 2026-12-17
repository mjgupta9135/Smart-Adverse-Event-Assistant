import { CaseListShimmer } from "./Shimmer";
import React, { useEffect, useState, useCallback } from "react";
import {
  LayoutDashboard,
  PlusCircle,
  Upload,
  RefreshCw,
  FileText,
  Image as ImageIcon,
  Mic,
  AlertCircle,
  CheckCircle2,
  ExternalLink,
  Stethoscope,
  Clock,
  ChevronDown,
  ChevronUp,
} from "lucide-react";
import { apiFetch, fetchDocumentBlobUrl, resolveStoredFilename } from "../api";

const STATUS_STEPS = ["UPLOADED", "PROCESSING", "READY_FOR_REVIEW", "UNDER_REVIEW", "FINALIZED"];

const STATUS_HELP = {
  UPLOADED: "Your documents have been received and are queued for automated screening.",
  PROCESSING: "Our system is securely processing your uploaded files for clinician review.",
  READY_FOR_REVIEW: "Your case is ready and waiting for a specialist doctor to review.",
  UNDER_REVIEW: "A doctor is actively reviewing your case. Recommendations will appear here once finalized.",
  FINALIZED: "Your case review is complete. See your doctor's summary and guidance below.",
};

function StatusStepper({ status }) {
  const idx = STATUS_STEPS.indexOf(status);
  return (
    <div className="stepper">
      {STATUS_STEPS.map((st, i) => (
        <span key={st} className={`step-chip ${i < idx ? "done" : i === idx ? "current" : ""}`}>
          {st.replaceAll("_", " ")}
        </span>
      ))}
    </div>
  );
}

export default function PatientPortal({ token, profile }) {
  const [tab, setTab] = useState("dashboard");
  const [cases, setCases] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [selectedCase, setSelectedCase] = useState(null);

  // New Case 4-file upload state
  const [files, setFiles] = useState({
    medical_history: null,
    prescription_or_bill: null,
    medicine_photo: null,
    audio_description: null,
  });
  const [uploading, setUploading] = useState(false);
  const [uploadErr, setUploadErr] = useState("");
  const [uploadSuccess, setUploadSuccess] = useState("");

  const loadCases = useCallback(async (silent = false) => {
    if (!silent) setLoading(true);
    setError("");
    try {
      const data = await apiFetch("/api/v1/cases/my-cases", { token });
      const list = Array.isArray(data) ? data : [];
      list.sort((a, b) => String(b.created_at || "").localeCompare(String(a.created_at || "")));
      setCases(list);
    } catch (err) {
      setError(err.message);
    } finally {
      if (!silent) setLoading(false);
    }
  }, [token]);

  useEffect(() => {
    loadCases();
  }, [loadCases]);

  // Auto-poll every 8s while any case is still processing
  useEffect(() => {
    const hasActive = cases.some((c) => c.status === "UPLOADED" || c.status === "PROCESSING");
    if (!hasActive || tab !== "dashboard") return;
    const timer = setInterval(() => loadCases(true), 8000);
    return () => clearInterval(timer);
  }, [cases, tab, loadCases]);

  async function openFile(patientId, doc) {
    try {
      const stored = resolveStoredFilename(doc);
      const { url } = await fetchDocumentBlobUrl(patientId, stored, token);
      window.open(url, "_blank", "noopener,noreferrer");
    } catch (err) {
      setError(err.message);
    }
  }

  async function handleUpload(e) {
    e.preventDefault();
    setUploadErr("");
    setUploadSuccess("");
    const missing = Object.entries(files).filter(([, f]) => !f).map(([k]) => k);
    if (missing.length > 0) {
      setUploadErr(`Please attach all 4 required files. Missing: ${missing.join(", ")}`);
      return;
    }

    setUploading(true);
    try {
      const form = new FormData();
      form.append("medical_history", files.medical_history);
      form.append("prescription_or_bill", files.prescription_or_bill);
      form.append("medicine_photo", files.medicine_photo);
      form.append("audio_description", files.audio_description);

      const res = await apiFetch("/api/v1/documents/upload", {
        method: "POST",
        token,
        body: form,
        isFormData: true,
      });

      setUploadSuccess(`Case ${res.patient_id} uploaded and cleared Model Armor safety screening! AI analysis is now running.`);
      setFiles({ medical_history: null, prescription_or_bill: null, medicine_photo: null, audio_description: null });
      await loadCases(true);
      setTimeout(() => setTab("dashboard"), 1200);
    } catch (err) {
      setUploadErr(err.message || "Upload rejected by safety or validation checks.");
    } finally {
      setUploading(false);
    }
  }

  const processingCount = cases.filter((c) => c.status === "UPLOADED" || c.status === "PROCESSING").length;
  const reviewCount = cases.filter((c) => c.status === "READY_FOR_REVIEW" || c.status === "UNDER_REVIEW").length;
  const finalizedCount = cases.filter((c) => c.status === "FINALIZED").length;

  return (
    <div className="container">
      <div className="row-between" style={{ marginBottom: 18 }}>
        <div>
          <h2 style={{ margin: 0 }}>Patient Portal</h2>
          <div className="muted">Welcome, {profile.full_name} ({profile.email})</div>
        </div>
        <button className="btn btn-primary" onClick={() => { setTab("new-case"); setUploadErr(""); setUploadSuccess(""); }}>
          <PlusCircle size={16} /> Submit New Case
        </button>
      </div>

      <div className="tabs">
        <button className={`tab ${tab === "dashboard" ? "active" : ""}`} onClick={() => setTab("dashboard")}>
          <LayoutDashboard size={16} /> Dashboard ({cases.length})
        </button>
        <button className={`tab ${tab === "new-case" ? "active" : ""}`} onClick={() => setTab("new-case")}>
          <Upload size={16} /> New Case Upload
        </button>
      </div>

      {tab === "dashboard" && (
        <>
          <div className="grid-4" style={{ marginBottom: 20 }}>
            <div className="card kpi">
              <div className="kpi-label">Total Submitted</div>
              <div className="kpi-val">{cases.length}</div>
            </div>
            <div className="card kpi">
              <div className="kpi-label">AI Processing</div>
              <div className="kpi-val" style={{ color: "#1d4ed8" }}>{processingCount}</div>
            </div>
            <div className="card kpi">
              <div className="kpi-label">Clinician Review</div>
              <div className="kpi-val" style={{ color: "#b45309" }}>{reviewCount}</div>
            </div>
            <div className="card kpi">
              <div className="kpi-label">Finalized</div>
              <div className="kpi-val" style={{ color: "#15803d" }}>{finalizedCount}</div>
            </div>
          </div>

          {error && (
            <div className="alert alert-error">
              <AlertCircle size={18} /> <span>{error}</span>
            </div>
          )}

          <div className="card">
            <div className="row-between" style={{ marginBottom: 14 }}>
              <h3 style={{ margin: 0 }}>My Reported Cases</h3>
              <button className="btn btn-secondary btn-sm" onClick={() => loadCases()}>
                <RefreshCw size={14} /> Refresh
              </button>
            </div>

            {loading ? (
              <CaseListShimmer count={3} />
            ) : cases.length === 0 ? (
              <div style={{ textAlign: "center", padding: "32px 12px" }}>
                <p className="muted">You have not submitted any adverse event cases yet.</p>
                <button className="btn btn-primary" onClick={() => setTab("new-case")}>
                  <PlusCircle size={16} /> Submit Your First Case
                </button>
              </div>
            ) : (
              <div style={{ display: "grid", gap: 14 }}>
                {cases.map((c) => {
                  const isOpen = selectedCase === c.patient_id;
                  const summary = c.doctor_summary;
                  return (
                    <div
                      key={c.patient_id}
                      style={{
                        border: isOpen ? "1.5px solid var(--primary)" : "1px solid var(--border)",
                        borderRadius: 10,
                        padding: 16,
                        background: "#fff",
                        transition: "border-color 0.15s ease",
                      }}
                    >
                      <div
                        className="row-between"
                        style={{ cursor: "pointer" }}
                        onClick={() => setSelectedCase(isOpen ? null : c.patient_id)}
                      >
                        <div>
                          <div className="row-gap">
                            <strong style={{ fontSize: "1.02rem" }}>{c.patient_id}</strong>
                            <span className={`badge badge-${c.status}`}>{c.status.replaceAll("_", " ")}</span>
                            {c.department && <span className="badge badge-UPLOADED">{c.department}</span>}
                          </div>
                          <div className="muted" style={{ fontSize: "0.82rem", marginTop: 4 }}>
                            Submitted: {c.created_at ? new Date(c.created_at).toLocaleString() : "—"}
                            {c.finalized_at ? ` · Finalized: ${new Date(c.finalized_at).toLocaleString()}` : ""}
                          </div>
                        </div>
                        <button
                          type="button"
                          className="btn btn-secondary btn-sm"
                          onClick={(e) => {
                            e.stopPropagation();
                            setSelectedCase(isOpen ? null : c.patient_id);
                          }}
                        >
                          {isOpen ? (
                            <>Hide Details <ChevronUp size={14} /></>
                          ) : (
                            <>View Details <ChevronDown size={14} /></>
                          )}
                        </button>
                      </div>

                      <StatusStepper status={c.status} />

                      {isOpen && (
                        <div style={{ marginTop: 16, paddingTop: 14, borderTop: "1px solid var(--border)", display: "grid", gap: 14 }}>
                          {c.status === "FINALIZED" ? (
                            <div style={{ display: "grid", gap: 12 }}>
                              {/* 1. Did this medicine cause the reaction? */}
                              <div
                                style={{
                                  background: "#f0fdf4",
                                  border: "1px solid #bbf7d0",
                                  borderRadius: 10,
                                  padding: 16,
                                }}
                              >
                                <div className="row-between" style={{ marginBottom: 10 }}>
                                  <div className="row-gap" style={{ color: "#15803d" }}>
                                    <Stethoscope size={18} />
                                    <strong>Is This Reaction From Your Medicine?</strong>
                                  </div>
                                  {summary?.reaction_likelihood && (
                                    <span className="badge badge-FINALIZED">{summary.reaction_likelihood}</span>
                                  )}
                                </div>

                                <div style={{ fontSize: "0.93rem", color: "#0f172a", marginBottom: 8 }}>
                                  {summary?.reaction_explanation ||
                                    "Your doctor has reviewed your case and finalized your guidance below."}
                                </div>

                                <div className="grid-2" style={{ gap: 10, marginTop: 10, fontSize: "0.87rem" }}>
                                  {summary?.suspected_medicine && (
                                    <div>
                                      <span className="muted">Medicine Reviewed: </span>
                                      <strong>{summary.suspected_medicine}</strong>
                                    </div>
                                  )}
                                  {Array.isArray(summary?.reported_symptoms) && summary.reported_symptoms.length > 0 && (
                                    <div>
                                      <span className="muted">Symptoms Reported: </span>
                                      <strong>{summary.reported_symptoms.join(", ")}</strong>
                                    </div>
                                  )}
                                </div>
                              </div>

                              {/* 2. Allergy / Safety Alert if present */}
                              {summary?.allergy_alert && (
                                <div className="alert alert-error" style={{ marginBottom: 0 }}>
                                  <AlertCircle size={18} style={{ flexShrink: 0, marginTop: 2 }} />
                                  <div>
                                    <strong>Important Allergy Warning</strong>
                                    <div style={{ marginTop: 3 }}>{summary.allergy_alert}</div>
                                  </div>
                                </div>
                              )}

                              {/* 3. What You Should Do Next (Detailed Steps) */}
                              <div
                                style={{
                                  background: "#ffffff",
                                  border: "1px solid var(--border)",
                                  borderRadius: 10,
                                  padding: 16,
                                }}
                              >
                                <strong style={{ display: "block", marginBottom: 8, color: "#0f172a" }}>
                                  What You Should Do Next
                                </strong>
                                {summary?.doctor_message && (
                                  <div
                                    style={{
                                      background: "#f8fafc",
                                      borderLeft: "3px solid var(--primary)",
                                      padding: "10px 12px",
                                      borderRadius: 6,
                                      marginBottom: 12,
                                      fontSize: "0.92rem",
                                    }}
                                  >
                                    <strong>Message from your Doctor ({summary.department || "Clinical Team"}):</strong>
                                    <div style={{ marginTop: 4 }}>{summary.doctor_message}</div>
                                  </div>
                                )}
                                <ol style={{ margin: 0, paddingLeft: 20, display: "grid", gap: 6, fontSize: "0.92rem" }}>
                                  {(summary?.what_to_do_next || []).map((step, i) => (
                                    <li key={i}>{step}</li>
                                  ))}
                                </ol>
                              </div>

                              {/* 4. Emergency Warning Signs */}
                              {Array.isArray(summary?.emergency_signs) && summary.emergency_signs.length > 0 && (
                                <div className="alert alert-warn" style={{ marginBottom: 0 }}>
                                  <AlertCircle size={18} style={{ flexShrink: 0, marginTop: 2 }} />
                                  <div>
                                    <strong>Seek Emergency Medical Care Immediately If You Notice:</strong>
                                    <ul style={{ margin: "6px 0 0", paddingLeft: 18, fontSize: "0.88rem" }}>
                                      {summary.emergency_signs.map((sign, i) => (
                                        <li key={i}>{sign}</li>
                                      ))}
                                    </ul>
                                  </div>
                                </div>
                              )}
                            </div>
                          ) : (
                            <div className="alert alert-info" style={{ marginBottom: 0 }}>
                              <Clock size={18} style={{ flexShrink: 0 }} />
                              <span>{STATUS_HELP[c.status] || "Your case is currently being processed."}</span>
                            </div>
                          )}

                          <div>
                            <div className="muted" style={{ fontSize: "0.83rem", marginBottom: 8, fontWeight: 600 }}>
                              Your Uploaded Evidence Files ({(c.uploaded_documents || []).length}):
                            </div>
                            <div className="row-gap">
                              {(c.uploaded_documents || []).map((doc, idx) => (
                                <button
                                  key={idx}
                                  className="btn btn-secondary btn-sm"
                                  onClick={() => openFile(c.patient_id, doc)}
                                >
                                  <ExternalLink size={13} /> {doc.doc_type}: {doc.filename}
                                </button>
                              ))}
                            </div>
                          </div>
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        </>
      )}

      {tab === "new-case" && (
        <div className="card">
          <h3 style={{ margin: "0 0 6px" }}>Submit New Adverse Event Case</h3>
          <p className="muted" style={{ margin: "0 0 18px" }}>
            Attach all 4 required documents below. Every file is screened by Model Armor before storage.
          </p>

          {uploadErr && (
            <div className="alert alert-error">
              <AlertCircle size={18} style={{ flexShrink: 0 }} />
              <span>{uploadErr}</span>
            </div>
          )}
          {uploadSuccess && (
            <div className="alert alert-success">
              <CheckCircle2 size={18} style={{ flexShrink: 0 }} />
              <span>{uploadSuccess}</span>
            </div>
          )}

          <form onSubmit={handleUpload}>
            <div className="grid-2" style={{ marginBottom: 18 }}>
              <div className={`upload-slot ${files.medical_history ? "selected" : ""}`}>
                <h4><FileText size={17} color="#0f766e" /> 1. Medical History Report (PDF)</h4>
                <p>Clinical summary, known allergies, prior conditions (PDF, max 3.99 MB).</p>
                <input
                  type="file"
                  accept="application/pdf,.pdf"
                  onChange={(e) => setFiles((prev) => ({ ...prev, medical_history: e.target.files?.[0] || null }))}
                />
                {files.medical_history && (
                  <div className="muted" style={{ marginTop: 6 }}>
                    Selected: <strong>{files.medical_history.name}</strong> ({(files.medical_history.size / 1024).toFixed(1)} KB)
                  </div>
                )}
              </div>

              <div className={`upload-slot ${files.prescription_or_bill ? "selected" : ""}`}>
                <h4><FileText size={17} color="#1d4ed8" /> 2. Prescription or Pharmacy Bill (PDF)</h4>
                <p>Doctor prescription or pharmacy invoice with batch/dosage (PDF, max 3.99 MB).</p>
                <input
                  type="file"
                  accept="application/pdf,.pdf"
                  onChange={(e) => setFiles((prev) => ({ ...prev, prescription_or_bill: e.target.files?.[0] || null }))}
                />
                {files.prescription_or_bill && (
                  <div className="muted" style={{ marginTop: 6 }}>
                    Selected: <strong>{files.prescription_or_bill.name}</strong> ({(files.prescription_or_bill.size / 1024).toFixed(1)} KB)
                  </div>
                )}
              </div>

              <div className={`upload-slot ${files.medicine_photo ? "selected" : ""}`}>
                <h4><ImageIcon size={17} color="#7c3aed" /> 3. Medicine Strip / Bottle Photo</h4>
                <p>Clear photo showing brand name, dosage, and batch code (PNG/JPG, max 3.99 MB).</p>
                <input
                  type="file"
                  accept="image/png,image/jpeg,image/webp,.png,.jpg,.jpeg,.webp"
                  onChange={(e) => setFiles((prev) => ({ ...prev, medicine_photo: e.target.files?.[0] || null }))}
                />
                {files.medicine_photo && (
                  <div className="muted" style={{ marginTop: 6 }}>
                    Selected: <strong>{files.medicine_photo.name}</strong> ({(files.medicine_photo.size / 1024).toFixed(1)} KB)
                  </div>
                )}
              </div>

              <div className={`upload-slot ${files.audio_description ? "selected" : ""}`}>
                <h4><Mic size={17} color="#b45309" /> 4. Patient Audio Description</h4>
                <p>Voice recording describing symptoms &amp; timing (MP3/WAV/M4A, max 9.5 MB, &le; 60s).</p>
                <input
                  type="file"
                  accept="audio/*,.mp3,.wav,.m4a,.ogg"
                  onChange={(e) => setFiles((prev) => ({ ...prev, audio_description: e.target.files?.[0] || null }))}
                />
                {files.audio_description && (
                  <div className="muted" style={{ marginTop: 6 }}>
                    Selected: <strong>{files.audio_description.name}</strong> ({(files.audio_description.size / 1024).toFixed(1)} KB)
                  </div>
                )}
              </div>
            </div>

            <div className="row-between">
              <span className="muted">All 4 files are required to initiate automated clinical triangulation.</span>
              <button className="btn btn-primary" type="submit" disabled={uploading}>
                <Upload size={16} /> {uploading ? "Screening & Uploading..." : "Submit Case Bundle"}
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
}
