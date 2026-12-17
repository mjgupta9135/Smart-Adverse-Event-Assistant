import { WorkspaceShimmer } from "./Shimmer";
import React, { useEffect, useState, useCallback } from "react";
import {
  ArrowLeft,
  RefreshCw,
  AlertTriangle,
  FileText,
  Activity,
  Edit3,
  CheckCircle2,
  Lock,
  Play,
  AlertCircle,
  ExternalLink,
} from "lucide-react";
import { apiFetch, fetchDocumentBlobUrl, resolveStoredFilename } from "../api";

export default function CaseDetailWorkspace({ patientId, token, profile, onBack }) {
  const [subTab, setSubTab] = useState("overview");
  const [caseData, setCaseData] = useState(null);
  const [artifacts, setArtifacts] = useState({});
  const [docList, setDocList] = useState([]);
  const [mediaPreviews, setMediaPreviews] = useState({});
  const [loading, setLoading] = useState(true);
  const [busyAction, setBusyAction] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  // Editable draft fields
  const [timelineHint, setTimelineHint] = useState("");
  const [clinicalNotes, setClinicalNotes] = useState("");
  const [patientGuidance, setPatientGuidance] = useState("");
  const [recommendedAction, setRecommendedAction] = useState("");
  const [causalityNote, setCausalityNote] = useState("");
  const [rawJsonText, setRawJsonText] = useState("{}");
  const [showRawJson, setShowRawJson] = useState(false);

  const isFinalized = caseData?.status === "FINALIZED";
  const isReadOnly = isFinalized && profile.role !== "admin";

  const hydrateEditor = useCallback((detail, icsrArt) => {
    const base =
      (detail?.report_final && Object.keys(detail.report_final).length ? detail.report_final : null) ||
      (detail?.report_draft && Object.keys(detail.report_draft).length ? detail.report_draft : null) ||
      (icsrArt && typeof icsrArt === "object" ? icsrArt : {});
    setTimelineHint(base.reporting_timeline_hint || "");
    setClinicalNotes(base.clinician_review_notes || "");
    setPatientGuidance(base.patient_facing_guidance || "");
    setRecommendedAction(base.recommended_clinical_action || "");
    setCausalityNote(base.clinician_causality_override || "");
    setRawJsonText(JSON.stringify(base, null, 2));
  }, []);

  const loadAll = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const detail = await apiFetch(`/api/v1/cases/${patientId}`, { token });
      setCaseData(detail);

      const endpoints = [
        ["documents", `/api/v1/documents/${patientId}`],
        ["triangulate", `/api/v1/extraction/${patientId}/triangulate`],
        ["naranjo", `/api/v1/assessment/${patientId}/naranjo`],
        ["triage", `/api/v1/assessment/${patientId}/triage`],
        ["icsr", `/api/v1/assessment/${patientId}/icsr`],
        ["medical_history", `/api/v1/extraction/${patientId}/medical-history`],
        ["prescription_bill", `/api/v1/extraction/${patientId}/prescription-bill`],
        ["medicine_photo", `/api/v1/extraction/${patientId}/medicine-photo`],
        ["audio_description", `/api/v1/extraction/${patientId}/audio-description`],
      ];

      const settled = await Promise.allSettled(endpoints.map(([, ep]) => apiFetch(ep, { token })));
      const loaded = {};
      endpoints.forEach(([key], i) => {
        if (settled[i].status === "fulfilled") loaded[key] = settled[i].value;
      });

      setArtifacts(loaded);
      const docsPayload = loaded.documents;
      const files =
        docsPayload?.files ||
        docsPayload?.documents ||
        docsPayload?.uploaded_documents ||
        detail.uploaded_documents ||
        [];
      setDocList(Array.isArray(files) ? files : []);
      hydrateEditor(detail, loaded.icsr);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }, [patientId, token, hydrateEditor]);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  async function loadMediaPreview(doc) {
    const stored = resolveStoredFilename(doc);
    if (!stored) return;
    try {
      const result = await fetchDocumentBlobUrl(patientId, stored, token);
      setMediaPreviews((prev) => ({ ...prev, [stored]: result }));
    } catch (err) {
      setError(err.message);
    }
  }

  function buildUpdatedReport() {
    let baseObj = {};
    if (showRawJson) {
      try {
        baseObj = JSON.parse(rawJsonText);
      } catch {
        throw new Error("Raw Report JSON is not valid JSON. Please fix syntax before saving.");
      }
    } else {
      try {
        baseObj = JSON.parse(rawJsonText);
      } catch {
        baseObj = {};
      }
    }
    return {
      ...baseObj,
      reporting_timeline_hint: timelineHint || baseObj.reporting_timeline_hint || "EXPEDITED_15_DAY_REVIEW_CANDIDATE",
      clinician_review_notes: clinicalNotes,
      patient_facing_guidance: patientGuidance,
      recommended_clinical_action: recommendedAction,
      clinician_causality_override: causalityNote,
      reviewed_by_email: profile.email,
      reviewed_by_department: profile.department || caseData?.department || null,
    };
  }

  async function handleSaveDraft() {
    setError("");
    setNotice("");
    setBusyAction("saving");
    try {
      const updatedPayload = buildUpdatedReport();
      const updated = await apiFetch(`/api/v1/cases/${patientId}/report`, {
        method: "PATCH",
        token,
        body: { report_draft: updatedPayload },
      });
      setCaseData(updated);
      setRawJsonText(JSON.stringify(updatedPayload, null, 2));
      setNotice("Draft saved. Case status updated to UNDER REVIEW.");
    } catch (err) {
      setError(err.message);
    } finally {
      setBusyAction("");
    }
  }

  async function handleFinalize() {
    if (!window.confirm(`Finalize and lock case ${patientId}? Doctors cannot edit a report after finalization.`)) {
      return;
    }
    setError("");
    setNotice("");
    setBusyAction("finalizing");
    try {
      const finalPayload = {
        ...buildUpdatedReport(),
        clinician_signoff: true,
        signed_off_at: new Date().toISOString(),
      };
      const updated = await apiFetch(`/api/v1/cases/${patientId}/finalize`, {
        method: "POST",
        token,
        body: { report_final: finalPayload },
      });
      setCaseData(updated);
      setRawJsonText(JSON.stringify(finalPayload, null, 2));
      setNotice("Case finalized and signed off successfully.");
    } catch (err) {
      setError(err.message);
    } finally {
      setBusyAction("");
    }
  }

  async function triggerPipeline(kind) {
    setError("");
    setNotice("");
    setBusyAction(kind);
    try {
      const ep =
        kind === "extraction"
          ? `/api/v1/extraction/${patientId}/run-all`
          : `/api/v1/assessment/${patientId}/run-all`;
      await apiFetch(ep, { method: "POST", token });
      setNotice(`${kind === "extraction" ? "Extraction & Triangulation" : "Naranjo, Triage & ICSR Assessment"} completed.`);
      await loadAll();
    } catch (err) {
      setError(err.message);
    } finally {
      setBusyAction("");
    }
  }

  const tri = artifacts.triangulate;
  const cs = tri?.consolidated_summary || {};
  const nar = artifacts.naranjo?.naranjo_assessment;
  const who = artifacts.triage?.who_umc_assessment;
  const icsr = artifacts.icsr;
  const safetyFlags = icsr?.clinical_safety_flags || [];

  return (
    <div className="container">
      <div className="row-between" style={{ marginBottom: 14 }}>
        <button className="btn btn-secondary btn-sm" onClick={onBack}>
          <ArrowLeft size={15} /> Back to Case Queue
        </button>
        <div className="row-gap">
          <button
            className="btn btn-secondary btn-sm"
            disabled={!!busyAction}
            onClick={() => triggerPipeline("extraction")}
          >
            <Play size={14} /> {busyAction === "extraction" ? "Running Extraction..." : "Run Extraction"}
          </button>
          <button
            className="btn btn-secondary btn-sm"
            disabled={!!busyAction}
            onClick={() => triggerPipeline("assessment")}
          >
            <Play size={14} /> {busyAction === "assessment" ? "Running Assessment..." : "Run Assessment"}
          </button>
          <button className="btn btn-secondary btn-sm" onClick={loadAll} disabled={loading}>
            <RefreshCw size={14} /> Refresh
          </button>
        </div>
      </div>

      {error && (
        <div className="alert alert-error">
          <AlertCircle size={18} style={{ flexShrink: 0 }} />
          <span>{error}</span>
        </div>
      )}
      {notice && (
        <div className="alert alert-success">
          <CheckCircle2 size={18} style={{ flexShrink: 0 }} />
          <span>{notice}</span>
        </div>
      )}

      {loading && !caseData ? (
        <div className="card"><WorkspaceShimmer /></div>
      ) : caseData ? (
        <>
          <div className="card" style={{ marginBottom: 18 }}>
            <div className="row-between">
              <div>
                <div className="row-gap">
                  <h2 style={{ margin: 0 }}>{caseData.patient_id}</h2>
                  <span className={`badge badge-${caseData.status}`}>{caseData.status.replaceAll("_", " ")}</span>
                  {caseData.department && <span className="badge badge-UPLOADED">{caseData.department}</span>}
                  {icsr?.reporting_timeline_hint && (
                    <span className="badge badge-HIGH">{icsr.reporting_timeline_hint}</span>
                  )}
                </div>
                <div className="muted" style={{ marginTop: 6 }}>
                  Created: {new Date(caseData.created_at).toLocaleString()} · Updated:{" "}
                  {new Date(caseData.updated_at).toLocaleString()}
                  {caseData.finalized_at ? ` · Finalized: ${new Date(caseData.finalized_at).toLocaleString()}` : ""}
                </div>
              </div>
              {nar && (
                <div style={{ textAlign: "right" }}>
                  <div className="muted" style={{ fontSize: "0.78rem" }}>Naranjo Score</div>
                  <strong style={{ fontSize: "1.35rem", color: "#0f766e" }}>
                    {nar.total_score} ({nar.category})
                  </strong>
                </div>
              )}
            </div>
          </div>

          <div className="tabs">
            <button className={`tab ${subTab === "overview" ? "active" : ""}`} onClick={() => setSubTab("overview")}>
              <AlertTriangle size={15} /> Overview &amp; Flags ({safetyFlags.length})
            </button>
            <button className={`tab ${subTab === "documents" ? "active" : ""}`} onClick={() => setSubTab("documents")}>
              <FileText size={15} /> Source Files ({docList.length})
            </button>
            <button className={`tab ${subTab === "clinical" ? "active" : ""}`} onClick={() => setSubTab("clinical")}>
              <Activity size={15} /> Naranjo, Triage &amp; Extractions
            </button>
            <button className={`tab ${subTab === "edit" ? "active" : ""}`} onClick={() => setSubTab("edit")}>
              <Edit3 size={15} /> Edit &amp; Finalize Report
            </button>
          </div>

          {subTab === "overview" && (
            <div style={{ display: "grid", gap: 18 }}>
              {safetyFlags.length > 0 && (
                <div className="card">
                  <h3 style={{ margin: "0 0 12px", color: "#b91c1c" }}>Clinical Safety Flags</h3>
                  {safetyFlags.map((flag, i) => (
                    <div key={i} className="flag-card">
                      <div className="row-gap" style={{ marginBottom: 6 }}>
                        <span className={`badge badge-${flag.severity || "CRITICAL"}`}>{flag.severity || "CRITICAL"}</span>
                        <strong>{flag.title || flag.flag_code}</strong>
                      </div>
                      {Array.isArray(flag.evidence) && (
                        <ul style={{ margin: "6px 0 0", paddingLeft: 18 }}>
                          {flag.evidence.map((ev, j) => (
                            <li key={j} style={{ fontSize: "0.88rem" }}>{ev}</li>
                          ))}
                        </ul>
                      )}
                    </div>
                  ))}
                </div>
              )}

              <div className="card">
                <h3 style={{ margin: "0 0 12px" }}>Consolidated Clinical Summary</h3>
                {!tri ? (
                  <p className="muted">Triangulation artifact not generated yet. Click "Run Extraction" above.</p>
                ) : (
                  <>
                    <div className="grid-2" style={{ marginBottom: 16 }}>
                      <div><strong>Suspected Drug:</strong> {cs.suspected_drug_brand || "—"}</div>
                      <div><strong>Batch Number:</strong> {cs.batch_number || "—"}</div>
                      <div><strong>Dosage &amp; Duration:</strong> {cs.dosage_and_duration || "—"}</div>
                      <div><strong>Onset Timing:</strong> {cs.onset_timing || "—"}</div>
                      <div><strong>Adverse Events:</strong> {(cs.reported_adverse_events || []).join(", ") || "—"}</div>
                      <div><strong>Known Allergies:</strong> {(cs.known_allergies || []).join(", ") || "—"}</div>
                      <div><strong>Concomitant Meds:</strong> {(cs.concomitant_medications || []).join(", ") || "—"}</div>
                      <div><strong>Dechallenge:</strong> {cs.dechallenge_action || "—"}</div>
                    </div>

                    {Array.isArray(tri.triangulation_checks) && tri.triangulation_checks.length > 0 && (
                      <div className="table-wrap">
                        <table>
                          <thead>
                            <tr>
                              <th>Cross-Check</th>
                              <th>Status</th>
                              <th>Details</th>
                            </tr>
                          </thead>
                          <tbody>
                            {tri.triangulation_checks.map((chk, idx) => (
                              <tr key={idx}>
                                <td><strong>{chk.check_name}</strong></td>
                                <td><span className="badge badge-FINALIZED">{chk.status}</span></td>
                                <td>{chk.details}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    )}
                  </>
                )}
              </div>
            </div>
          )}

          {subTab === "documents" && (
            <div className="card">
              <h3 style={{ margin: "0 0 14px" }}>Patient Uploaded Evidence</h3>
              {docList.length === 0 ? (
                <p className="muted">No documents listed for this case.</p>
              ) : (
                <div className="grid-2">
                  {docList.map((doc, idx) => {
                    const stored = resolveStoredFilename(doc);
                    const preview = mediaPreviews[stored];
                    const isImg = /\.(png|jpe?g|webp)$/i.test(stored) || preview?.contentType?.startsWith("image/");
                    const isAud = /\.(mp3|wav|m4a|ogg)$/i.test(stored) || preview?.contentType?.startsWith("audio/");
                    return (
                      <div key={idx} style={{ border: "1px solid var(--border)", borderRadius: 10, padding: 14 }}>
                        <div className="row-between" style={{ marginBottom: 10 }}>
                          <div>
                            <strong>{doc.doc_type || "Document"}</strong>
                            <div className="muted" style={{ fontSize: "0.82rem" }}>{stored}</div>
                          </div>
                          <button className="btn btn-secondary btn-sm" onClick={() => loadMediaPreview(doc)}>
                            {preview ? "Reload" : "Load Preview"}
                          </button>
                        </div>

                        {preview && (
                          <div style={{ marginTop: 10 }}>
                            {isImg ? (
                              <img src={preview.url} alt={stored} style={{ maxWidth: "100%", borderRadius: 8, border: "1px solid var(--border)" }} />
                            ) : isAud ? (
                              <audio controls src={preview.url} style={{ width: "100%" }} />
                            ) : (
                              <a className="btn btn-primary btn-sm" href={preview.url} target="_blank" rel="noreferrer">
                                <ExternalLink size={14} /> Open PDF in New Tab
                              </a>
                            )}
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          )}

          {subTab === "clinical" && (
            <div style={{ display: "grid", gap: 18 }}>
              <div className="card">
                <h3 style={{ margin: "0 0 10px" }}>Naranjo Causality Assessment</h3>
                {!nar ? (
                  <p className="muted">Naranjo assessment not available yet.</p>
                ) : (
                  <>
                    <div className="alert alert-info">
                      <span>{artifacts.naranjo?.regulatory_disclaimer}</span>
                    </div>
                    <div className="table-wrap">
                      <table>
                        <thead>
                          <tr>
                            <th>#</th>
                            <th>Question</th>
                            <th>Answer</th>
                            <th>Score</th>
                            <th>Evidence Basis</th>
                          </tr>
                        </thead>
                        <tbody>
                          {(nar.items || []).map((it) => (
                            <tr key={it.question_number}>
                              <td>{it.question_number}</td>
                              <td>{it.question_text}</td>
                              <td><strong>{it.answer}</strong></td>
                              <td>{it.score}</td>
                              <td style={{ fontSize: "0.85rem" }}>{it.evidence_basis}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  </>
                )}
              </div>

              <div className="card">
                <h3 style={{ margin: "0 0 10px" }}>WHO-UMC &amp; ICH E2A Triage</h3>
                {!who ? (
                  <p className="muted">Clinical triage not available yet.</p>
                ) : (
                  <div>
                    <p><strong>WHO-UMC Category:</strong> {who.category}</p>
                    {who.criteria_breakdown &&
                      Object.entries(who.criteria_breakdown).map(([k, v]) => (
                        <p key={k} style={{ margin: "6px 0" }}>
                          <strong>{k.replaceAll("_", " ")}:</strong> {String(v)}
                        </p>
                      ))}
                  </div>
                )}
              </div>

              <div className="card">
                <h3 style={{ margin: "0 0 12px" }}>Raw Extraction Artifacts</h3>
                {["medical_history", "prescription_bill", "medicine_photo", "audio_description"].map((k) => (
                  <details key={k} style={{ marginBottom: 10 }}>
                    <summary style={{ cursor: "pointer", fontWeight: 600, padding: "6px 0" }}>
                      {k.replaceAll("_", " ").toUpperCase()} {artifacts[k] ? "✓" : "(not generated)"}
                    </summary>
                    <pre className="code-box">{JSON.stringify(artifacts[k] || {}, null, 2)}</pre>
                  </details>
                ))}
              </div>
            </div>
          )}

          {subTab === "edit" && (
            <div className="card">
              <div className="row-between" style={{ marginBottom: 14 }}>
                <h3 style={{ margin: 0 }}>Clinician Review, Draft Edit &amp; Sign-Off</h3>
                <button className="btn btn-ghost btn-sm" onClick={() => setShowRawJson((v) => !v)}>
                  {showRawJson ? "Hide Raw JSON" : "Edit Raw JSON"}
                </button>
              </div>

              {isReadOnly && (
                <div className="alert alert-success">
                  <Lock size={18} style={{ flexShrink: 0 }} />
                  <span>
                    This report was finalized on {caseData.finalized_at ? new Date(caseData.finalized_at).toLocaleString() : "—"}. Finalized reports are read-only for physicians.
                  </span>
                </div>
              )}

              {icsr?.regulatory_disclaimer && (
                <div className="alert alert-warn">
                  <AlertTriangle size={18} style={{ flexShrink: 0 }} />
                  <span>{icsr.regulatory_disclaimer}</span>
                </div>
              )}

              <div className="grid-2">
                <div className="field">
                  <label>Reporting Timeline Classification</label>
                  <select
                    disabled={isReadOnly}
                    value={timelineHint}
                    onChange={(e) => setTimelineHint(e.target.value)}
                  >
                    <option value="">-- Select Classification --</option>
                    <option value="EXPEDITED_15_DAY_REVIEW_CANDIDATE">EXPEDITED_15_DAY_REVIEW_CANDIDATE</option>
                    <option value="IMMEDIATE_7_DAY_FATAL_OR_LIFE_THREATENING">IMMEDIATE_7_DAY_FATAL_OR_LIFE_THREATENING</option>
                    <option value="PERIODIC_NON_EXPEDITED">PERIODIC_NON_EXPEDITED</option>
                    {timelineHint &&
                      ![
                        "EXPEDITED_15_DAY_REVIEW_CANDIDATE",
                        "IMMEDIATE_7_DAY_FATAL_OR_LIFE_THREATENING",
                        "PERIODIC_NON_EXPEDITED",
                      ].includes(timelineHint) && <option value={timelineHint}>{timelineHint}</option>}
                  </select>
                </div>

                <div className="field">
                  <label>Physician Causality Determination</label>
                  <select
                    disabled={isReadOnly}
                    value={causalityNote}
                    onChange={(e) => setCausalityNote(e.target.value)}
                  >
                    <option value="">Keep AI Assessment ({nar?.category || who?.category || "Draft"})</option>
                    <option value="Certain">Certain</option>
                    <option value="Probable/Likely">Probable / Likely</option>
                    <option value="Possible">Possible</option>
                    <option value="Unlikely">Unlikely</option>
                    <option value="Unassessable">Conditional / Unassessable</option>
                  </select>
                </div>
              </div>

              <div className="field">
                <label>Clinician Review Notes &amp; Case Narrative Addendum</label>
                <textarea
                  disabled={isReadOnly}
                  placeholder="Document clinical verification of allergy history, dechallenge response, and MedDRA/ICSR edits..."
                  value={clinicalNotes}
                  onChange={(e) => setClinicalNotes(e.target.value)}
                />
              </div>

              <div className="field">
                <label>Message to Patient (Visible in Patient Portal After Finalization)</label>
                <textarea
                  disabled={isReadOnly}
                  placeholder="Write clear, plain-language instructions for the patient (e.g., Stop taking AMOXYCLAV-625 immediately and visit your doctor for a non-penicillin alternative)..."
                  value={patientGuidance}
                  onChange={(e) => setPatientGuidance(e.target.value)}
                />
              </div>

              <div className="field">
                <label>Recommended Clinical / Regulatory Action</label>
                <textarea
                  disabled={isReadOnly}
                  placeholder="e.g., Discontinue beta-lactam therapy immediately, update EHR allergy alert, submit expedited 15-day ICSR..."
                  value={recommendedAction}
                  onChange={(e) => setRecommendedAction(e.target.value)}
                />
              </div>

              {showRawJson && (
                <div className="field">
                  <label>Full Report Draft Payload (JSON)</label>
                  <textarea
                    disabled={isReadOnly}
                    style={{ minHeight: 260, fontFamily: "ui-monospace, monospace", fontSize: "0.82rem" }}
                    value={rawJsonText}
                    onChange={(e) => setRawJsonText(e.target.value)}
                  />
                </div>
              )}

              {!isReadOnly && (
                <div className="row-gap" style={{ marginTop: 16 }}>
                  <button
                    className="btn btn-secondary"
                    disabled={!!busyAction}
                    onClick={handleSaveDraft}
                  >
                    <Edit3 size={15} /> {busyAction === "saving" ? "Saving..." : "Save Draft (Under Review)"}
                  </button>
                  <button
                    className="btn btn-primary"
                    disabled={!!busyAction}
                    onClick={handleFinalize}
                  >
                    <CheckCircle2 size={15} /> {busyAction === "finalizing" ? "Finalizing..." : "Finalize & Sign Off Report"}
                  </button>
                </div>
              )}
            </div>
          )}
        </>
      ) : null}
    </div>
  );
}
