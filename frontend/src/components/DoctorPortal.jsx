import { CaseListShimmer } from "./Shimmer";
import React, { useEffect, useState, useCallback } from "react";
import { RefreshCw, Eye, AlertCircle } from "lucide-react";
import { apiFetch } from "../api";
import CaseDetailWorkspace from "./CaseDetailWorkspace";

export default function DoctorPortal({ token, profile }) {
  const [cases, setCases] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [filter, setFilter] = useState("needs_review");
  const [activeCaseId, setActiveCaseId] = useState(null);

  const loadAssigned = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const data = await apiFetch("/api/v1/cases/assigned", { token });
      const list = Array.isArray(data) ? data : [];
      list.sort((a, b) => String(b.updated_at || "").localeCompare(String(a.updated_at || "")));
      setCases(list);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }, [token]);

  useEffect(() => {
    if (!activeCaseId) loadAssigned();
  }, [activeCaseId, loadAssigned]);

  if (profile.verification_status === "pending" || profile.verification_status === "rejected") {
    return (
      <div className="container">
        <div className="card" style={{ maxWidth: 620, margin: "32px auto", textAlign: "center", padding: 36 }}>
          <h2 style={{ marginTop: 0 }}>
            {profile.verification_status === "rejected"
              ? "Doctor Verification Rejected"
              : "Account Pending Admin Verification"}
          </h2>
          <p className="muted">
            {profile.verification_status === "rejected"
              ? "Your doctor registration was not approved by the administrator. Please contact your hospital admin."
              : `Thank you for registering, ${profile.full_name} (${profile.department || "General Medicine"}). An administrator must verify your credentials before you can access assigned patient cases.`}
          </p>
        </div>
      </div>
    );
  }

  if (activeCaseId) {
    return (
      <CaseDetailWorkspace
        patientId={activeCaseId}
        token={token}
        profile={profile}
        onBack={() => setActiveCaseId(null)}
      />
    );
  }

  const needsReview = cases.filter((c) => c.status === "READY_FOR_REVIEW" || c.status === "UNDER_REVIEW");
  const processing = cases.filter((c) => c.status === "UPLOADED" || c.status === "PROCESSING");
  const finalized = cases.filter((c) => c.status === "FINALIZED");

  const visible =
    filter === "needs_review"
      ? needsReview
      : filter === "processing"
      ? processing
      : filter === "finalized"
      ? finalized
      : cases;

  return (
    <div className="container">
      <div className="row-between" style={{ marginBottom: 18 }}>
        <div>
          <h2 style={{ margin: 0 }}>Doctor Clinical Review Queue</h2>
          <div className="muted">
            {profile.full_name} · Department: <strong>{profile.department || "Unassigned"}</strong>
          </div>
        </div>
        <button className="btn btn-secondary btn-sm" onClick={loadAssigned}>
          <RefreshCw size={14} /> Refresh Queue
        </button>
      </div>

      <div className="grid-4" style={{ marginBottom: 20 }}>
        <div className="card kpi">
          <div className="kpi-label">Needs Review</div>
          <div className="kpi-val" style={{ color: "#b45309" }}>{needsReview.length}</div>
        </div>
        <div className="card kpi">
          <div className="kpi-label">Processing</div>
          <div className="kpi-val" style={{ color: "#1d4ed8" }}>{processing.length}</div>
        </div>
        <div className="card kpi">
          <div className="kpi-label">Finalized</div>
          <div className="kpi-val" style={{ color: "#15803d" }}>{finalized.length}</div>
        </div>
        <div className="card kpi">
          <div className="kpi-label">Total Assigned</div>
          <div className="kpi-val">{cases.length}</div>
        </div>
      </div>

      {error && (
        <div className="alert alert-error">
          <AlertCircle size={18} /> <span>{error}</span>
        </div>
      )}

      <div className="tabs">
        <button className={`tab ${filter === "needs_review" ? "active" : ""}`} onClick={() => setFilter("needs_review")}>
          Needs Review ({needsReview.length})
        </button>
        <button className={`tab ${filter === "all" ? "active" : ""}`} onClick={() => setFilter("all")}>
          All Assigned ({cases.length})
        </button>
        <button className={`tab ${filter === "processing" ? "active" : ""}`} onClick={() => setFilter("processing")}>
          Processing ({processing.length})
        </button>
        <button className={`tab ${filter === "finalized" ? "active" : ""}`} onClick={() => setFilter("finalized")}>
          Finalized ({finalized.length})
        </button>
      </div>

      <div className="card">
        {loading ? (
          <CaseListShimmer count={3} />
        ) : visible.length === 0 ? (
          <p className="muted">No cases in this queue.</p>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Patient ID</th>
                  <th>Status</th>
                  <th>Department</th>
                  <th>Last Updated</th>
                  <th>Action</th>
                </tr>
              </thead>
              <tbody>
                {visible.map((c) => (
                  <tr key={c.patient_id}>
                    <td><strong>{c.patient_id}</strong></td>
                    <td><span className={`badge badge-${c.status}`}>{c.status.replaceAll("_", " ")}</span></td>
                    <td>{c.department || "—"}</td>
                    <td>{c.updated_at ? new Date(c.updated_at).toLocaleString() : "—"}</td>
                    <td>
                      <button className="btn btn-primary btn-sm" onClick={() => setActiveCaseId(c.patient_id)}>
                        <Eye size={14} /> Review &amp; Edit
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
