import React, { useEffect, useState } from "react";
import { ShieldCheck, LogOut } from "lucide-react";
import { apiFetch } from "./api";
import HeroPage from "./components/HeroPage";
import AuthPage from "./components/AuthPage";
import PatientPortal from "./components/PatientPortal";
import DoctorPortal from "./components/DoctorPortal";
import AdminPortal from "./components/AdminPortal";

const SESSION_KEY = "smart_pv_session_v1";

export default function App() {
  const [view, setView] = useState("hero"); // hero | login | signup | portal
  const [authRole, setAuthRole] = useState("patient");
  const [session, setSession] = useState(null);

  useEffect(() => {
    const saved = localStorage.getItem(SESSION_KEY);
    if (!saved) return;
    try {
      const parsed = JSON.parse(saved);
      if (!parsed?.token) return;
      apiFetch("/api/v1/auth/me", { token: parsed.token })
        .then((profile) => {
          setSession({ token: parsed.token, profile });
          setView("portal");
        })
        .catch(() => localStorage.removeItem(SESSION_KEY));
    } catch {
      localStorage.removeItem(SESSION_KEY);
    }
  }, []);

  function handleAuthSuccess(nextSession) {
    setSession(nextSession);
    localStorage.setItem(SESSION_KEY, JSON.stringify(nextSession));
    setView("portal");
  }

  function handleLogout() {
    localStorage.removeItem(SESSION_KEY);
    setSession(null);
    setView("hero");
  }

  return (
    <>
      <header className="topbar">
        <div className="brand" onClick={() => setView(session ? "portal" : "hero")}>
          <div className="brand-icon"><ShieldCheck size={19} /></div>
          <span>Smart Adverse Event Platform</span>
        </div>

        <div className="nav-actions">
          {session ? (
            <>
              <span className="badge badge-role">{session.profile.role}</span>
              <span className="muted" style={{ fontSize: "0.85rem" }}>{session.profile.email}</span>
              <button className="btn btn-secondary btn-sm" onClick={handleLogout}>
                <LogOut size={14} /> Log Out
              </button>
            </>
          ) : (
            <>
              <button
                className="btn btn-secondary btn-sm"
                onClick={() => { setAuthRole("patient"); setView("login"); }}
              >
                Log In
              </button>
              <button
                className="btn btn-primary btn-sm"
                onClick={() => { setAuthRole("patient"); setView("signup"); }}
              >
                Sign Up
              </button>
            </>
          )}
        </div>
      </header>

      {view === "hero" && (
        <HeroPage
          onGoLogin={(r) => { setAuthRole(r); setView("login"); }}
          onGoSignup={(r) => { setAuthRole(r); setView("signup"); }}
        />
      )}

      {(view === "login" || view === "signup") && (
        <AuthPage
          mode={view}
          initialRole={authRole}
          onSwitchMode={(m) => setView(m)}
          onBackHome={() => setView("hero")}
          onAuthSuccess={handleAuthSuccess}
        />
      )}

      {view === "portal" && session && (
        session.profile.role === "patient" ? (
          <PatientPortal token={session.token} profile={session.profile} />
        ) : session.profile.role === "doctor" ? (
          <DoctorPortal token={session.token} profile={session.profile} />
        ) : (
          <AdminPortal token={session.token} profile={session.profile} />
        )
      )}
    </>
  );
}
