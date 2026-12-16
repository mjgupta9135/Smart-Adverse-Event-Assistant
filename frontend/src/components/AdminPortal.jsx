import React, { useEffect, useState, useCallback } from "react";
import { RefreshCw, Users, Briefcase, ShieldCheck, Eye, AlertCircle, CheckCircle2 } from "lucide-react";
import { apiFetch } from "../api";
import CaseDetailWorkspace from "./CaseDetailWorkspace";

export default function AdminPortal({ token, profile }) {
  const [tab, setTab] = useState("cases");
  const [cases, setCases] = useState([]);
  const [users, setUsers] = useState([]);
  const [safetyConfig, setSafetyConfig] = useState(null);
  const [activeCaseId, setActiveCaseId] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  // Inline assignment drafts per case
  const [assignDrafts, setAssignDrafts] = useState({});
  // Inline role drafts per user
  const [roleDrafts, setRoleDrafts] = useState({});

  const loadData = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const [cRes, uRes, sRes] = await Promise.all([
        apiFetch("/api/v1/cases/assigned", { token }),
        apiFetch("/api/v1/auth/admin/users", { token }),
        apiFetch("/api/v1/safety/config", { token }),
      ]);
      const cList = Array.isArray(cRes) ? cRes : [];
      cList.sort((a, b) => String(b.updated_at || "").localeCompare(String(a.updated_at || "")));
      setCases(cList);
      setUsers(Array.isArray(uRes) ? uRes : []);
      setSafetyConfig(sRes);

      const nextAssign = {};
      cList.forEach((c) => {
        nextAssign[c.patient_id] = {
          department: c.department || "Cardiology",
          assigned_doctor_uid: c.assigned_doctor_uid || "",
        };
      });
      setAssignDrafts(nextAssign);

      const nextRoles = {};
      (Array.isArray(uRes) ? uRes : []).forEach((u) => {
        nextRoles[u.uid] = { role: u.role, department: u.department || "" };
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

  async function handleAssign(patientId) {
    setError("");
    setNotice("");
    const draft = assignDrafts[patientId] || {};
    if (!draft.department?.trim()) {
      setError("Department is required to assign a case.");
      return;
    }
    try {
      await apiFetch(`/api/v1/cases/${patientId}/assign`, {
        method: "POST",
        token,
        body: {
          department: draft.department.trim(),
          assigned_doctor_uid: draft.assigned_doctor_uid || null,
        },
      });
      setNotice(`Assigned ${patientId} to ${draft.department}.`);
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
          department: draft.role === "doctor" ? draft.department.trim() : null,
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

      {error && (
        <div className="alert alert-error"><AlertCircle size={18} /> <span>{error}</span></div>
      )}
      {notice && (
        <div className="alert alert-success"><CheckCircle2 size={18} /> <span>{notice}</span></div>
      )}

      <div className="tabs">
        <button className={`tab ${tab === "cases" ? "active" : ""}`} onClick={() => setTab("cases")}>
          <Briefcase size={15} /> All Cases &amp; Assignment ({cases.length})
        </button>
        <button className={`tab ${tab === "users" ? "active" : ""}`} onClick={() => setTab("users")}>
          <Users size={15} /> Users &amp; Roles ({users.length})
        </button>
        <button className={`tab ${tab === "safety" ? "active" : ""}`} onClick={() => setTab("safety")}>
          <ShieldCheck size={15} /> Model Armor Config
        </button>
      </div>

      {loading ? (
        <div className="card"><p className="muted">Loading admin workspace...</p></div>
      ) : tab === "cases" ? (
        <div className="card">
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Patient ID</th>
                  <th>Status</th>
                  <th>Department</th>
                  <th>Assigned Doctor</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                {cases.map((c) => {
                  const d = assignDrafts[c.patient_id] || { department: "", assigned_doctor_uid: "" };
                  return (
                    <tr key={c.patient_id}>
                      <td><strong>{c.patient_id}</strong></td>
                      <td><span className={`badge badge-${c.status}`}>{c.status.replaceAll("_", " ")}</span></td>
                      <td>
                        <input
                          style={{ padding: "6px 8px", borderRadius: 6, border: "1px solid var(--border)", width: 135 }}
                          value={d.department}
                          onChange={(e) =>
                            setAssignDrafts((p) => ({
                              ...p,
                              [c.patient_id]: { ...d, department: e.target.value },
                            }))
                          }
                        />
                      </td>
                      <td>
                        <select
                          style={{ padding: "6px 8px", borderRadius: 6, border: "1px solid var(--border)" }}
                          value={d.assigned_doctor_uid}
                          onChange={(e) =>
                            setAssignDrafts((p) => ({
                              ...p,
                              [c.patient_id]: { ...d, assigned_doctor_uid: e.target.value },
                            }))
                          }
                        >
                          <option value="">-- Department Pool --</option>
                          {doctors.map((doc) => (
                            <option key={doc.uid} value={doc.uid}>
                              {doc.full_name} ({doc.department || "No Dept"})
                            </option>
                          ))}
                        </select>
                      </td>
                      <td>
                        <div className="row-gap">
                          <button className="btn btn-primary btn-sm" onClick={() => handleAssign(c.patient_id)}>
                            Assign
                          </button>
                          <button className="btn btn-secondary btn-sm" onClick={() => setActiveCaseId(c.patient_id)}>
                            <Eye size={14} /> Inspect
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
      ) : tab === "users" ? (
        <div className="card">
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>Name</th>
                  <th>Email</th>
                  <th>Role</th>
                  <th>Department (Doctors)</th>
                  <th>Action</th>
                </tr>
              </thead>
              <tbody>
                {users.map((u) => {
                  const rd = roleDrafts[u.uid] || { role: u.role, department: u.department || "" };
                  return (
                    <tr key={u.uid}>
                      <td><strong>{u.full_name}</strong></td>
                      <td>{u.email}</td>
                      <td>
                        <select
                          style={{ padding: "6px 8px", borderRadius: 6, border: "1px solid var(--border)" }}
                          value={rd.role}
                          onChange={(e) =>
                            setRoleDrafts((p) => ({ ...p, [u.uid]: { ...rd, role: e.target.value } }))
                          }
                        >
                          <option value="patient">patient</option>
                          <option value="doctor">doctor</option>
                          <option value="admin">admin</option>
                        </select>
                      </td>
                      <td>
                        <input
                          disabled={rd.role !== "doctor"}
                          placeholder="e.g. Cardiology"
                          style={{ padding: "6px 8px", borderRadius: 6, border: "1px solid var(--border)", width: 150 }}
                          value={rd.department}
                          onChange={(e) =>
                            setRoleDrafts((p) => ({ ...p, [u.uid]: { ...rd, department: e.target.value } }))
                          }
                        />
                      </td>
                      <td>
                        <button className="btn btn-primary btn-sm" onClick={() => handleUpdateRole(u.uid)}>
                          Save Role
                        </button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      ) : (
        <div className="card">
          <h3 style={{ margin: "0 0 10px" }}>Active Model Armor &amp; Responsible AI Configuration</h3>
          <pre className="code-box">{JSON.stringify(safetyConfig || {}, null, 2)}</pre>
        </div>
      )}
    </div>
  );
}
