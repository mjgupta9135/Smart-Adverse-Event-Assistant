import React from "react";
import { ShieldCheck, FileText, Stethoscope, UserCog, ArrowRight, Activity, Lock } from "lucide-react";

export default function HeroPage({ onGoLogin, onGoSignup }) {
  return (
    <div className="container">
      <section className="hero">
        <div className="hero-badge">
          <ShieldCheck size={16} /> Responsible AI · Model Armor Protected · ICH E2B(R3) Ready
        </div>
        <h1>Smart Adverse Event Reporting &amp; Clinical Pharmacovigilance</h1>
        <p>
          Submit multimodal adverse drug reaction evidence—medical reports, prescriptions, medicine
          photos, and voice descriptions—screened at intake and synthesized into Naranjo, WHO-UMC,
          and ICH E2B(R3) clinical drafts for physician review and sign-off.
        </p>
        <div className="hero-cta">
          <button className="btn btn-primary" onClick={() => onGoLogin("patient")}>
            Log In <ArrowRight size={16} />
          </button>
          <button
            className="btn btn-secondary"
            style={{ background: "rgba(255,255,255,0.12)", color: "#fff", borderColor: "rgba(255,255,255,0.3)" }}
            onClick={() => onGoSignup("patient")}
          >
            Create Account
          </button>
        </div>
      </section>

      <div className="grid-3" style={{ marginBottom: 24 }}>
        <div className="card">
          <div className="row-gap" style={{ marginBottom: 10 }}>
            <FileText size={22} color="#0f766e" />
            <h3 style={{ margin: 0 }}>Patient Portal</h3>
          </div>
          <p className="muted">
            Upload your 4 case files (Medical History, Prescription/Bill, Medicine Photo, and Audio
            Note) and track review progress in real time from intake to physician finalization.
          </p>
          <div className="row-gap" style={{ marginTop: 14 }}>
            <button className="btn btn-primary btn-sm" onClick={() => onGoLogin("patient")}>
              Patient Login
            </button>
            <button className="btn btn-secondary btn-sm" onClick={() => onGoSignup("patient")}>
              Sign Up
            </button>
          </div>
        </div>

        <div className="card">
          <div className="row-gap" style={{ marginBottom: 10 }}>
            <Stethoscope size={22} color="#1d4ed8" />
            <h3 style={{ margin: 0 }}>Doctor Workspace</h3>
          </div>
          <p className="muted">
            Review assigned cases with cross-document triangulation, allergy flags, Naranjo &amp;
            WHO-UMC causality breakdowns, source media previews, draft editing, and final sign-off.
          </p>
          <div className="row-gap" style={{ marginTop: 14 }}>
            <button className="btn btn-primary btn-sm" onClick={() => onGoLogin("doctor")}>
              Doctor Login
            </button>
            <button className="btn btn-secondary btn-sm" onClick={() => onGoSignup("doctor")}>
              Sign Up
            </button>
          </div>
        </div>

        <div className="card">
          <div className="row-gap" style={{ marginBottom: 10 }}>
            <UserCog size={22} color="#6d28d9" />
            <h3 style={{ margin: 0 }}>Admin Operations</h3>
          </div>
          <p className="muted">
            Oversee all pharmacovigilance cases across departments, assign cases to specialist
            physicians, manage RBAC user roles, and inspect active Model Armor safety controls.
          </p>
          <div className="row-gap" style={{ marginTop: 14 }}>
            <button className="btn btn-primary btn-sm" onClick={() => onGoLogin("admin")}>
              Admin Login
            </button>
            <button className="btn btn-secondary btn-sm" onClick={() => onGoSignup("admin")}>
              Sign Up
            </button>
          </div>
        </div>
      </div>

      <div className="card">
        <div className="grid-3">
          <div className="row-gap" style={{ alignItems: "flex-start" }}>
            <ShieldCheck size={20} color="#0f766e" />
            <div>
              <strong>4-Checkpoint Model Armor</strong>
              <p className="muted" style={{ margin: "4px 0 0" }}>
                Screens PDFs, images, audio transcripts, and downstream JSON payloads before storage or LLM reasoning.
              </p>
            </div>
          </div>
          <div className="row-gap" style={{ alignItems: "flex-start" }}>
            <Activity size={20} color="#0f766e" />
            <div>
              <strong>Cross-Document Triangulation</strong>
              <p className="muted" style={{ margin: "4px 0 0" }}>
                Verifies drug names, batch numbers, allergies, and onset timing across all 4 modalities automatically.
              </p>
            </div>
          </div>
          <div className="row-gap" style={{ alignItems: "flex-start" }}>
            <Lock size={20} color="#0f766e" />
            <div>
              <strong>Role-Based Isolation &amp; Audit Trail</strong>
              <p className="muted" style={{ margin: "4px 0 0" }}>
                Strict patient/doctor/admin RBAC, immutable finalized reports, and Firestore audit logging on every action.
              </p>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
