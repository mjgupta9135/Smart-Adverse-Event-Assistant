import React, { useState } from "react";
import { User, Stethoscope, UserCog, AlertCircle, CheckCircle2, ArrowLeft } from "lucide-react";
import { apiFetch, firebaseSignIn, firebaseSignUp } from "../api";

const DEMO_ACCOUNTS = {
  patient: { email: "patient@smartpv.test", password: "TestPass123!" },
  doctor: { email: "doctor@smartpv.test", password: "TestPass123!" },
  admin: { email: "admin@smartpv.test", password: "TestPass123!" },
};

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

export default function AuthPage({ mode, initialRole = "patient", onSwitchMode, onBackHome, onAuthSuccess }) {
  const [role, setRole] = useState(initialRole);
  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [department, setDepartment] = useState("Cardiology");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [info, setInfo] = useState("");

  const isLogin = mode === "login";

  function fillDemo(targetRole) {
    setRole(targetRole);
    setEmail(DEMO_ACCOUNTS[targetRole].email);
    setPassword(DEMO_ACCOUNTS[targetRole].password);
    setError("");
    setInfo("");
  }

  async function handleSubmit(e) {
    e.preventDefault();
    setError("");
    setInfo("");
    setLoading(true);
    try {
      if (isLogin) {
        const fb = await firebaseSignIn(email.trim(), password);
        let profile;
        try {
          profile = await apiFetch("/api/v1/auth/me", { token: fb.idToken });
        } catch (meErr) {
          if (meErr.status === 404) {
            profile = await apiFetch("/api/v1/auth/sync-profile", {
              method: "POST",
              token: fb.idToken,
              body: { full_name: email.split("@")[0], email: email.trim() },
            });
          } else {
            throw meErr;
          }
        }
        if (profile.role !== role) {
          setError(
            `This account is registered as "${profile.role.toUpperCase()}", not "${role.toUpperCase()}". Switch to the ${profile.role.toUpperCase()} tab to continue.`
          );
          setLoading(false);
          return;
        }
        onAuthSuccess({ token: fb.idToken, refreshToken: fb.refreshToken, profile });
      } else {
        if (!fullName.trim()) {
          throw new Error("Please enter your full name.");
        }
        const fb = await firebaseSignUp(email.trim(), password);
        const profile = await apiFetch("/api/v1/auth/sync-profile", {
          method: "POST",
          token: fb.idToken,
          body: {
            full_name: fullName.trim(),
            email: email.trim(),
            requested_role: role,
            requested_department: role === "doctor" ? department : null,
          },
        });
        if (role === "patient") {
          onAuthSuccess({ token: fb.idToken, refreshToken: fb.refreshToken, profile });
        } else if (role === "doctor") {
          setInfo(
            `Doctor account created for ${profile.email} (${department}). Your profile is now pending Admin verification. Once verified by an Admin, you can log in and review assigned cases.`
          );
        } else {
          setInfo(
            `Account created (${profile.email}). New Admin accounts require an existing Admin to grant Admin privileges in the Admin Portal.`
          );
        }
      }
    } catch (err) {
      setError(err.message || "Authentication failed.");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="container">
      <div className="auth-wrap">
        <button className="btn btn-ghost btn-sm" onClick={onBackHome} style={{ marginBottom: 12 }}>
          <ArrowLeft size={15} /> Back to Home
        </button>

        <div className="card">
          <h2 style={{ margin: "0 0 6px" }}>{isLogin ? "Log In to Platform" : "Create an Account"}</h2>
          <p className="muted" style={{ margin: "0 0 18px" }}>
            Select your role to {isLogin ? "access your workspace" : "register your profile"}.
          </p>

          <div className="role-pills">
            <button type="button" className={`role-pill ${role === "patient" ? "active" : ""}`} onClick={() => setRole("patient")}>
              <User size={16} /> Patient
            </button>
            <button type="button" className={`role-pill ${role === "doctor" ? "active" : ""}`} onClick={() => setRole("doctor")}>
              <Stethoscope size={16} /> Doctor
            </button>
            <button type="button" className={`role-pill ${role === "admin" ? "active" : ""}`} onClick={() => setRole("admin")}>
              <UserCog size={16} /> Admin
            </button>
          </div>

          {error && (
            <div className="alert alert-error">
              <AlertCircle size={18} style={{ flexShrink: 0 }} />
              <span>{error}</span>
            </div>
          )}

          {info && (
            <div className="alert alert-success">
              <CheckCircle2 size={18} style={{ flexShrink: 0 }} />
              <span>{info}</span>
            </div>
          )}

          <form onSubmit={handleSubmit}>
            {!isLogin && (
              <div className="field">
                <label>Full Name</label>
                <input
                  type="text"
                  required
                  placeholder="Dr. Aarav Sharma"
                  value={fullName}
                  onChange={(e) => setFullName(e.target.value)}
                />
              </div>
            )}

            <div className="field">
              <label>Email Address</label>
              <input
                type="email"
                required
                placeholder={`${role}@smartpv.test`}
                value={email}
                onChange={(e) => setEmail(e.target.value)}
              />
            </div>

            <div className="field">
              <label>Password</label>
              <input
                type="password"
                required
                minLength={6}
                placeholder="Enter password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
              />
            </div>

            {!isLogin && role === "doctor" && (
              <div className="field">
                <label>Clinical Department</label>
                <select value={department} onChange={(e) => setDepartment(e.target.value)}>
                  {DEPARTMENTS.map((dept) => (
                    <option key={dept} value={dept}>{dept}</option>
                  ))}
                </select>
              </div>
            )}

            <button className="btn btn-primary" style={{ width: "100%", marginTop: 6 }} disabled={loading}>
              {loading ? "Please wait..." : isLogin ? `Log In as ${role.charAt(0).toUpperCase() + role.slice(1)}` : `Sign Up as ${role.charAt(0).toUpperCase() + role.slice(1)}`}
            </button>
          </form>

          {isLogin && (
            <div style={{ marginTop: 18, paddingTop: 14, borderTop: "1px solid var(--border)" }}>
              <div className="muted" style={{ fontSize: "0.8rem", marginBottom: 8 }}>Quick-fill seeded test accounts:</div>
              <div className="row-gap">
                <button type="button" className="btn btn-secondary btn-sm" onClick={() => fillDemo("patient")}>Patient Demo</button>
                <button type="button" className="btn btn-secondary btn-sm" onClick={() => fillDemo("doctor")}>Doctor Demo</button>
                <button type="button" className="btn btn-secondary btn-sm" onClick={() => fillDemo("admin")}>Admin Demo</button>
              </div>
            </div>
          )}

          <div style={{ marginTop: 16, textAlign: "center" }} className="muted">
            {isLogin ? (
              <>
                New here?{" "}
                <button type="button" className="btn btn-ghost btn-sm" onClick={() => onSwitchMode("signup")}>
                  Sign Up
                </button>
              </>
            ) : (
              <>
                Already have an account?{" "}
                <button type="button" className="btn btn-ghost btn-sm" onClick={() => onSwitchMode("login")}>
                  Log In
                </button>
              </>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
