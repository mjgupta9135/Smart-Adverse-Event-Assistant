import React, { useEffect, useState } from "react";
import { ShieldCheck, LogOut } from "lucide-react";
import { apiFetch, firebaseRefreshToken, SESSION_KEY, SESSION_TTL_MS } from "./api";
import HeroPage from "./components/HeroPage";
import AuthPage from "./components/AuthPage";
import PatientPortal from "./components/PatientPortal";
import DoctorPortal from "./components/DoctorPortal";
import AdminPortal from "./components/AdminPortal";

function loadSavedSession() {
  try {
    const saved = localStorage.getItem(SESSION_KEY);
    if (!saved) return null;
    const parsed = JSON.parse(saved);
    if (parsed?.expiresAt && Date.now() > parsed.expiresAt) {
      localStorage.removeItem(SESSION_KEY);
      return null;
    }
    if (parsed?.token && parsed?.profile?.role) return parsed;
  } catch {
    localStorage.removeItem(SESSION_KEY);
  }
  return null;
}

export default function App() {
  const [session, setSession] = useState(() => loadSavedSession());
  const [view, setView] = useState(() => (loadSavedSession() ? "portal" : "hero"));
  const [authRole, setAuthRole] = useState("patient");

  useEffect(() => {
    const saved = loadSavedSession();
    if (!saved) return;

    let cancelled = false;
    async function verifyOrRefresh() {
      try {
        const profile = await apiFetch("/api/v1/auth/me", { token: saved.token });
        if (cancelled) return;
        const updated = { ...saved, profile };
        localStorage.setItem(SESSION_KEY, JSON.stringify(updated));
        setSession(updated);
        setView("portal");
      } catch (err) {
        if (err.status === 401 && saved.refreshToken) {
          try {
            const refreshed = await firebaseRefreshToken(saved.refreshToken);
            const profile = await apiFetch("/api/v1/auth/me", { token: refreshed.idToken });
            if (cancelled) return;
            const updated = {
              ...saved,
              token: refreshed.idToken,
              refreshToken: refreshed.refreshToken,
              profile,
            };
            localStorage.setItem(SESSION_KEY, JSON.stringify(updated));
            setSession(updated);
            setView("portal");
          } catch {
            if (cancelled) return;
            localStorage.removeItem(SESSION_KEY);
            setSession(null);
            setView("hero");
          }
        } else if (err.status === 401) {
          if (cancelled) return;
          localStorage.removeItem(SESSION_KEY);
          setSession(null);
          setView("hero");
        }
      }
    }

    verifyOrRefresh();
    return () => {
      cancelled = true;
    };
  }, []);

  function handleAuthSuccess(nextSession) {
    const withExpiry = {
      ...nextSession,
      expiresAt: Date.now() + SESSION_TTL_MS,
    };
    setSession(withExpiry);
    localStorage.setItem(SESSION_KEY, JSON.stringify(withExpiry));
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
