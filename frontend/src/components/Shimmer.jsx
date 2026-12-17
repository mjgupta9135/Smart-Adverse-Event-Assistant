import React from "react";

export function KpiShimmer({ count = 4 }) {
  return (
    <div className="grid-4" style={{ marginBottom: 20 }}>
      {Array.from({ length: count }).map((_, i) => (
        <div key={i} className="card kpi">
          <div className="skeleton skeleton-line" style={{ width: "55%", height: 12, marginBottom: 12 }} />
          <div className="skeleton skeleton-line" style={{ width: "35%", height: 28 }} />
        </div>
      ))}
    </div>
  );
}

export function CaseListShimmer({ count = 3 }) {
  return (
    <div style={{ display: "grid", gap: 14 }}>
      {Array.from({ length: count }).map((_, i) => (
        <div
          key={i}
          style={{
            border: "1px solid var(--border)",
            borderRadius: 10,
            padding: 16,
            background: "#fff",
          }}
        >
          <div className="row-between" style={{ marginBottom: 12 }}>
            <div style={{ display: "flex", gap: 10, alignItems: "center" }}>
              <div className="skeleton skeleton-line" style={{ width: 120, height: 18 }} />
              <div className="skeleton skeleton-pill" />
              <div className="skeleton skeleton-pill" style={{ width: 75 }} />
            </div>
            <div className="skeleton" style={{ width: 100, height: 30, borderRadius: 8 }} />
          </div>
          <div className="skeleton skeleton-line" style={{ width: "42%", height: 12, marginBottom: 14 }} />
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
            {Array.from({ length: 5 }).map((__, j) => (
              <div key={j} className="skeleton skeleton-pill" style={{ width: 88, height: 24 }} />
            ))}
          </div>
        </div>
      ))}
    </div>
  );
}

export function TableShimmer({ rows = 5, cols = 5 }) {
  return (
    <div className="card">
      <div className="skeleton skeleton-line" style={{ width: 180, height: 18, marginBottom: 16 }} />
      <div style={{ display: "grid", gap: 12 }}>
        {Array.from({ length: rows }).map((_, r) => (
          <div
            key={r}
            style={{
              display: "grid",
              gridTemplateColumns: `repeat(${cols}, minmax(0, 1fr))`,
              gap: 12,
              padding: "10px 0",
              borderBottom: "1px solid var(--border)",
            }}
          >
            {Array.from({ length: cols }).map((__, c) => (
              <div key={c} className="skeleton skeleton-line" style={{ width: c === 0 ? "75%" : "60%" }} />
            ))}
          </div>
        ))}
      </div>
    </div>
  );
}

export function DashboardShimmer() {
  return (
    <div style={{ display: "grid", gap: 18 }}>
      <KpiShimmer count={4} />
      <div className="grid-2">
        <div className="card" style={{ display: "grid", gap: 12 }}>
          <div className="skeleton skeleton-line" style={{ width: "45%", height: 18, marginBottom: 4 }} />
          {Array.from({ length: 5 }).map((_, i) => (
            <div key={i} className="skeleton" style={{ height: 48, borderRadius: 8 }} />
          ))}
        </div>
        <div className="card" style={{ display: "grid", gap: 10 }}>
          <div className="skeleton skeleton-line" style={{ width: "40%", height: 18, marginBottom: 4 }} />
          {Array.from({ length: 5 }).map((_, i) => (
            <div key={i} className="skeleton" style={{ height: 52, borderRadius: 8 }} />
          ))}
        </div>
      </div>
    </div>
  );
}

export function WorkspaceShimmer() {
  return (
    <div className="container" style={{ display: "grid", gap: 18 }}>
      <div className="row-between">
        <div className="skeleton" style={{ width: 140, height: 34, borderRadius: 8 }} />
        <div className="skeleton skeleton-pill" style={{ width: 120 }} />
      </div>
      <div className="grid-2">
        <div className="card" style={{ display: "grid", gap: 12 }}>
          <div className="skeleton skeleton-line" style={{ width: "50%", height: 20 }} />
          <div className="skeleton" style={{ height: 160, borderRadius: 8 }} />
          <div className="skeleton skeleton-line" style={{ width: "85%" }} />
          <div className="skeleton skeleton-line" style={{ width: "70%" }} />
        </div>
        <div className="card" style={{ display: "grid", gap: 12 }}>
          <div className="skeleton skeleton-line" style={{ width: "55%", height: 20 }} />
          <div className="skeleton" style={{ height: 110, borderRadius: 8 }} />
          <div className="skeleton" style={{ height: 110, borderRadius: 8 }} />
        </div>
      </div>
    </div>
  );
}
