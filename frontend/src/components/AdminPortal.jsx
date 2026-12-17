import { DashboardShimmer, TableShimmer } from "./Shimmer";
import React, { useEffect, useState, useCallback } from "react";
import {
  LayoutDashboard,
  Briefcase,
  Stethoscope,
  Users,
  RefreshCw,
  Eye,
  AlertCircle,
  CheckCircle2,
  XCircle,
  ArrowRight,
  Filter,
} from "lucide-react";
import { apiFetch } from "../api";
import CaseDetailWorkspace from "./CaseDetailWorkspace";

const DEPARTMENTS = [
  "Cardiology",
  "Dermatology",
  "Neurology",
  "Gastroenterology",
  "Pulmonology",
  "Endocrinology",
  "Nephrology",
  "Oncology",
  "Immunology & Allergy",
  "General Medicine",
];

const STATUS_META = {
  UPLOADED: { label: "Uploaded", color: "#64748b" },
  PROCESSING: { label: "Processing", color: "#2563eb" },
  READY_FOR_REVIEW: { label: "Ready for Review", color: "#d97706" },
  UNDER_REVIEW: { label: "Under Review", color: "#7c3aed" },
  FINALIZED: { label: "Finalized", color: "#15803d" },
};

export default function AdminPortal({ token, profile }) {
  const [tab, setTab] = useState("dashboard");
  const [statusFilter, setStatusFilter] = useState("ALL");
  const [cases, setCases] = useState([]);
  const [users, setUsers] = useState([]);
  const [activeCaseId, setActiveCaseId] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const [assignDrafts, setAssignDrafts] = useState({});
  const [roleDrafts, setRoleDrafts] = useState({});

  const loadData = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const [cRes, uRes] = await Promise.all([
        apiFetch("/api/v1/cases/assigned", { token }),
        apiFetch("/api/v1/auth/admin/users", { token }),
      ]);
      const cList = Array.isArray(cRes) ? cRes : [];
      cList.sort((a, b) => String(b.updated_at || "").localeCompare(String(a.updated_at || "")));
      const uList = Array.isArray(uRes) ? uRes : [];

      setCases(cList);
      setUsers(uList);

      const nextAssign = {};
      cList.forEach((c) => {
        nextAssign[c.patient_id] = {
          department: c.department || "General Medicine",
          assigned_doctor_uid: c.assigned_doctor_uid || "",
        };
      });
      setAssignDrafts(nextAssign);

      const nextRoles = {};
      uList.forEach((u) => {
        nextRoles[u.uid] = { role: u.role, department: u.department || "General Medicine" };
      });
      setRoleDrafts(nextRoles);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }, [token]);

  useEffect(() => {
    if (!activeCaseId) loadData();
  }, [activeCaseId, loadData]);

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

  const doctors = users.filter((u) => u.role === "doctor");
  const pendingDoctors = doctors.filter((d) => d.verification_status === "pending");
  const verifiedDoctors = doctors.filter((d) => d.verification_status !== "pending" && d.verification_status !== "rejected");
  const patients = users.filter((u) => u.role === "patient");

  const statusCounts = {
    UPLOADED: cases.filter((c) => c.status === "UPLOADED").length,
    PROCESSING: cases.filter((c) => c.status === "PROCESSING").length,
    READY_FOR_REVIEW: cases.filter((c) => c.status === "READY_FOR_REVIEW").length,
    UNDER_REVIEW: cases.filter((c) => c.status === "UNDER_REVIEW").length,
    FINALIZED: cases.filter((c) => c.status === "FINALIZED").length,
  };

  const filteredCases = statusFilter === "ALL" ? cases : cases.filter((c) => c.status === statusFilter);

  function jumpToCases(status = "ALL") {
    setStatusFilter(status);
    setTab("cases");
  }

  async function handleAssign(patientId) {
    setError("");
    setNotice("");
    const draft = assignDrafts[patientId] || {};
    try {
      await apiFetch(`/api/v1/cases/${patientId}/assign`, {
        method: "POST",
        token,
        body: {
          department: draft.department || "General Medicine",
          assigned_doctor_uid: draft.assigned_doctor_uid || null,
        },
      });
      setNotice(`Updated assignment for ${patientId}.`);
      await loadData();
    } catch (err) {
      setError(err.message);
    }
  }

  async function handleVerifyDoctor(uid, action, department) {
    setError("");
    setNotice("");
    try {
      await apiFetch(`/api/v1/auth/admin/doctors/${uid}/verify`, {
        method: "POST",
        token,
        body: { action, department },
      });
      setNotice(action === "verify" ? "Doctor verified and activated." : "Doctor request rejected.");
      await loadData();
    } catch (err) {
      setError(err.message);
    }
  }

  async function handleUpdateRole(uid) {
    setError("");
    setNotice("");
    const draft = roleDrafts[uid];
    if (!draft) return;
    try {
      await apiFetch(`/api/v1/auth/admin/users/${uid}/role`, {
        method: "PATCH",
        token,
        body: {
          role: draft.role,
          department: draft.role === "doctor" ? draft.department : null,
        },
      });
      setNotice(`Updated user role to ${draft.role}.`);
      await loadData();
    } catch (err) {
      setError(err.message);
    }
  }

  return (
    <div className="container">
      <div className="row-between" style={{ marginBottom: 18 }}>
        <div>
          <h2 style={{ margin: 0 }}>Admin Operations Portal</h2>
          <div className="muted">Signed in as {profile.full_name} ({profile.email})</div>
        </div>
        <button className="btn btn-secondary btn-sm" onClick={loadData}>
          <RefreshCw size={14} /> Refresh
        </button>
      </div>

      {error && <div className="alert alert-error"><AlertCircle size={18} /> <span>{error}</span></div>}
      {notice && <div className="alert alert-success"><CheckCircle2 size={18} /> <span>{notice}</span></div>}

      <div className="tabs">
        <button className={`tab ${tab === "dashboard" ? "active" : ""}`} onClick={() => setTab("dashboard")}>
          <LayoutDashboard size={15} /> Dashboard
        </button>
        <button className={`tab ${tab === "cases" ? "active" : ""}`} onClick={() => setTab("cases")}>
          <Briefcase size={15} /> All Cases ({cases.length})
        </button>
        <button className={`tab ${tab === "doctors" ? "active" : ""}`} onClick={() => setTab("doctors")}>
          <Stethoscope size={15} /> Doctors ({doctors.length})
          {pendingDoctors.length > 0 && (
            <span className="badge badge-CRITICAL" style={{ marginLeft: 4 }}>{pendingDoctors.length} pending</span>
          )}
        </button>
        <button className={`tab ${tab === "users" ? "active" : ""}`} onClick={() => setTab("users")}>
          <Users size={15} /> Users ({patients.length})
        </button>
      </div>

      {loading ? (
        tab === "dashboard" ? <DashboardShimmer /> : <TableShimmer rows={5} cols={5} />
      ) : tab === "dashboard" ? (
        <div style={{ display: "grid", gap: 18 }}>
          {/* Interactive KPI Cards */}
          <div className="grid-4">
            <div
              className="card kpi"
              style={{ cursor: "pointer" }}
              onClick={() => jumpToCases("ALL")}
              title="View all cases"
            >
              <div className="row-between">
                <div className="kpi-label">Total Cases</div>
                <ArrowRight size={14} className="muted" />
              </div>
              <div className="kpi-val">{cases.length}</div>
            </div>

            <div
              className="card kpi"
              style={{ cursor: "pointer" }}
              onClick={() => setTab("doctors")}
              title="View doctors"
            >
              <div className="row-between">
                <div className="kpi-label">Verified Doctors</div>
                <ArrowRight size={14} className="muted" />
              </div>
              <div className="kpi-val" style={{ color: "#0f766e" }}>{verifiedDoctors.length}</div>
            </div>

            <div
              className="card kpi"
              style={{ cursor: "pointer" }}
              onClick={() => setTab("doctors")}
              title="Review pending verifications"
            >
              <div className="row-between">
                <div className="kpi-label">Pending Verifications</div>
                <ArrowRight size={14} className="muted" />
              </div>
              <div className="kpi-val" style={{ color: pendingDoctors.length ? "#b91c1c" : "#15803d" }}>
                {pendingDoctors.length}
              </div>
            </div>

            <div
              className="card kpi"
              style={{ cursor: "pointer" }}
              onClick={() => setTab("users")}
              title="View registered users"
            >
              <div className="row-between">
                <div className="kpi-label">Registered Patients</div>
                <ArrowRight size={14} className="muted" />
              </div>
              <div className="kpi-val" style={{ color: "#1d4ed8" }}>{patients.length}</div>
            </div>
          </div>

          {/* Interactive Progress Breakdown + Recent Cases */}
          <div className="grid-2">
            <div className="card">
              <div className="row-between" style={{ marginBottom: 14 }}>
                <h3 style={{ margin: 0 }}>Case Progress Breakdown</h3>
                <span className="muted" style={{ fontSize: "0.8rem" }}>Click a stage to filter</span>
              </div>
              <div style={{ display: "grid", gap: 12 }}>
                {Object.entries(statusCounts).map(([st, count]) => {
                  const pct = cases.length ? Math.round((count / cases.length) * 100) : 0;
                  const meta = STATUS_META[st] || { label: st, color: "#0f766e" };
                  return (
                    <div
                      key={st}
                      onClick={() => jumpToCases(st)}
                      style={{
                        cursor: "pointer",
                        padding: "10px 12px",
                        borderRadius: 8,
                        border: "1px solid var(--border)",
                        background: "#f8fafc",
                      }}
                    >
                      <div className="row-between" style={{ marginBottom: 6 }}>
                        <span className={`badge badge-${st}`}>{meta.label}</span>
                        <span style={{ fontWeight: 700, fontSize: "0.9rem" }}>
                          {count} <span className="muted" style={{ fontWeight: 400 }}>({pct}%)</span>
                        </span>
                      </div>
                      <div style={{ height: 7, background: "#e2e8f0", borderRadius: 99, overflow: "hidden" }}>
                        <div style={{ width: `${pct}%`, height: "100%", background: meta.color, transition: "width 0.3s ease" }} />
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>

            <div className="card">
              <div className="row-between" style={{ marginBottom: 14 }}>
                <h3 style={{ margin: 0 }}>Recent Cases</h3>
                <button className="btn btn-ghost btn-sm" onClick={() => jumpToCases("ALL")}>
                  View All <ArrowRight size={14} />
                </button>
              </div>
              {cases.length === 0 ? (
                <p className="muted">No cases submitted yet.</p>
              ) : (
                <div style={{ display: "grid", gap: 10 }}>
                  {cases.slice(0, 6).map((c) => {
                    const doc = verifiedDoctors.find((d) => d.uid === c.assigned_doctor_uid);
                    return (
                      <div
                        key={c.patient_id}
                        className="row-between"
                        style={{
                          padding: "10px 12px",
                          borderRadius: 8,
                          border: "1px solid var(--border)",
                          background: "#fff",
                        }}
                      >
                        <div>
                          <div className="row-gap">
                            <strong>{c.patient_id}</strong>
                            <span className={`badge badge-${c.status}`}>{c.status.replaceAll("_", " ")}</span>
                          </div>
                          <div className="muted" style={{ fontSize: "0.8rem", marginTop: 3 }}>
                            {c.department || "General Medicine"} · {doc ? doc.full_name : "Unassigned"}
                          </div>
                        </div>
                        <button className="btn btn-secondary btn-sm" onClick={() => setActiveCaseId(c.patient_id)}>
                          <Eye size={14} /> Inspect
                        </button>
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          </div>
        </div>
      ) : tab === "cases" ? (
        <div className="card">
          <div className="row-between" style={{ marginBottom: 14, flexWrap: "wrap", gap: 10 }}>
            <div className="row-gap" style={{ flexWrap: "wrap" }}>
              <Filter size={15} className="muted" />
              <button
                className={`btn btn-sm ${statusFilter === "ALL" ? "btn-primary" : "btn-secondary"}`}
                onClick={() => setStatusFilter("ALL")}
              >
                All ({cases.length})
              </button>
              {Object.entries(statusCounts).map(([st, count]) => (
                <button
                  key={st}
                  className={`btn btn-sm ${statusFilter === st ? "btn-primary" : "btn-secondary"}`}
                  onClick={() => setStatusFilter(st)}
                >
                  {STATUS_META[st].label} ({count})
                </button>
              ))}
            </div>
          </div>

          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Patient ID</th>
                  <th>Progress / Status</th>
                  <th>Department</th>
                  <th>Assigned Doctor</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                {filteredCases.map((c) => {
                  const d = assignDrafts[c.patient_id] || { department: "General Medicine", assigned_doctor_uid: "" };
                  return (
                    <tr key={c.patient_id}>
                      <td>
                        <strong>{c.patient_id}</strong>
                        <div className="muted" style={{ fontSize: "0.78rem" }}>
                          {c.updated_at ? new Date(c.updated_at).toLocaleString() : ""}
                        </div>
                      </td>
                      <td><span className={`badge badge-${c.status}`}>{c.status.replaceAll("_", " ")}</span></td>
                      <td>
                        <select
                          style={{ padding: "6px 8px", borderRadius: 6, border: "1px solid var(--border)" }}
                          value={d.department}
                          onChange={(e) =>
                            setAssignDrafts((p) => ({ ...p, [c.patient_id]: { ...d, department: e.target.value } }))
                          }
                        >
                          {DEPARTMENTS.map((dept) => (
                            <option key={dept} value={dept}>{dept}</option>
                          ))}
                        </select>
                      </td>
                      <td>
                        <select
                          style={{ padding: "6px 8px", borderRadius: 6, border: "1px solid var(--border)" }}
                          value={d.assigned_doctor_uid}
                          onChange={(e) =>
                            setAssignDrafts((p) => ({ ...p, [c.patient_id]: { ...d, assigned_doctor_uid: e.target.value } }))
                          }
                        >
                          <option value="">-- Unassigned --</option>
                          {verifiedDoctors.map((doc) => (
                            <option key={doc.uid} value={doc.uid}>
                              {doc.full_name} ({doc.department})
                            </option>
                          ))}
                        </select>
                      </td>
                      <td>
                        <div className="row-gap">
                          <button className="btn btn-primary btn-sm" onClick={() => handleAssign(c.patient_id)}>
                            Save
                          </button>
                          <button className="btn btn-secondary btn-sm" onClick={() => setActiveCaseId(c.patient_id)}>
                            <Eye size={14} /> Details
                          </button>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      ) : tab === "doctors" ? (
        <div style={{ display: "grid", gap: 18 }}>
          {pendingDoctors.length > 0 && (
            <div className="card" style={{ borderColor: "#fecaca" }}>
              <h3 style={{ margin: "0 0 12px", color: "#b91c1c" }}>
                Pending Doctor Verification ({pendingDoctors.length})
              </h3>
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr><th>Name</th><th>Email</th><th>Requested Department</th><th>Action</th></tr>
                  </thead>
                  <tbody>
                    {pendingDoctors.map((doc) => (
                      <tr key={doc.uid}>
                        <td><strong>{doc.full_name}</strong></td>
                        <td>{doc.email}</td>
                        <td>{doc.department || "General Medicine"}</td>
                        <td>
                          <div className="row-gap">
                            <button
                              className="btn btn-primary btn-sm"
                              onClick={() => handleVerifyDoctor(doc.uid, "verify", doc.department)}
                            >
                              <CheckCircle2 size={14} /> Verify
                            </button>
                            <button
                              className="btn btn-danger btn-sm"
                              onClick={() => handleVerifyDoctor(doc.uid, "reject", doc.department)}
                            >
                              <XCircle size={14} /> Reject
                            </button>
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          <div className="card">
            <h3 style={{ margin: "0 0 12px" }}>All Doctors ({doctors.length})</h3>
            <div className="table-wrap">
              <table>
                <thead>
                  <tr><th>Doctor</th><th>Email</th><th>Department</th><th>Status</th><th>Assigned Cases</th></tr>
                </thead>
                <tbody>
                  {doctors.map((doc) => {
                    const assignedCount = cases.filter((c) => c.assigned_doctor_uid === doc.uid).length;
                    const st = doc.verification_status || "verified";
                    return (
                      <tr key={doc.uid}>
                        <td><strong>{doc.full_name}</strong></td>
                        <td>{doc.email}</td>
                        <td>{doc.department || "—"}</td>
                        <td>
                          <span className={`badge ${st === "verified" ? "badge-FINALIZED" : st === "pending" ? "badge-HIGH" : "badge-CRITICAL"}`}>
                            {st.toUpperCase()}
                          </span>
                        </td>
                        <td><strong>{assignedCount}</strong></td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      ) : (
        <div className="card">
          <h3 style={{ margin: "0 0 12px" }}>Registered Patients ({patients.length})</h3>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Name</th>
                  <th>Email</th>
                  <th>Cases Submitted</th>
                </tr>
              </thead>
              <tbody>
                {patients.map((u) => {
                  const caseCount = cases.filter(
                    (c) =>
                      c.patient_uid === u.uid ||
                      c.user_uid === u.uid ||
                      c.owner_uid === u.uid ||
                      c.patient_email === u.email
                  ).length;
                  return (
                    <tr key={u.uid}>
                      <td><strong>{u.full_name}</strong></td>
                      <td>{u.email}</td>
                      <td><span className="badge badge-UPLOADED">{caseCount}</span></td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}
