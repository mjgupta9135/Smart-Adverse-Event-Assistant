const FIREBASE_API_KEY = import.meta.env.VITE_FIREBASE_WEB_API_KEY || "";

function extractErrorMessage(data, fallback) {
  if (!data) return fallback;
  if (typeof data === "string") return data;
  if (typeof data.message === "string") return data.message;
  if (typeof data.detail === "string") return data.detail;
  if (data.detail && typeof data.detail === "object") {
    return data.detail.message || data.detail.error || JSON.stringify(data.detail);
  }
  if (data.error && typeof data.error === "object" && data.error.message) {
    return data.error.message;
  }
  return fallback;
}

export async function firebaseSignIn(email, password) {
  if (!FIREBASE_API_KEY) {
    throw new Error("VITE_FIREBASE_WEB_API_KEY is missing in frontend/.env");
  }
  const res = await fetch(
    `/_firebase/v1/accounts:signInWithPassword?key=${FIREBASE_API_KEY}`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email, password, returnSecureToken: true }),
    }
  );
  const data = await res.json();
  if (!res.ok) {
    throw new Error(extractErrorMessage(data, "Invalid email or password."));
  }
  return { idToken: data.idToken, uid: data.localId, email: data.email };
}

export async function firebaseSignUp(email, password) {
  if (!FIREBASE_API_KEY) {
    throw new Error("VITE_FIREBASE_WEB_API_KEY is missing in frontend/.env");
  }
  const res = await fetch(
    `/_firebase/v1/accounts:signUp?key=${FIREBASE_API_KEY}`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email, password, returnSecureToken: true }),
    }
  );
  const data = await res.json();
  if (!res.ok) {
    throw new Error(extractErrorMessage(data, "Sign up failed."));
  }
  return { idToken: data.idToken, uid: data.localId, email: data.email };
}

export async function apiFetch(path, { method = "GET", token, body, isFormData = false } = {}) {
  const headers = {};
  if (token) headers["Authorization"] = `Bearer ${token}`;
  if (body && !isFormData) headers["Content-Type"] = "application/json";

  const res = await fetch(path, {
    method,
    headers,
    body: body ? (isFormData ? body : JSON.stringify(body)) : undefined,
  });

  const contentType = res.headers.get("content-type") || "";
  const payload = contentType.includes("application/json") ? await res.json() : await res.text();

  if (!res.ok) {
    const err = new Error(extractErrorMessage(payload, `Request failed (${res.status})`));
    err.status = res.status;
    err.payload = payload;
    throw err;
  }
  return payload;
}

export async function fetchDocumentBlobUrl(patientId, storedFilename, token) {
  const res = await fetch(
    `/api/v1/documents/${encodeURIComponent(patientId)}/files/${encodeURIComponent(storedFilename)}`,
    { headers: { Authorization: `Bearer ${token}` } }
  );
  if (!res.ok) {
    throw new Error(`Unable to load file (${res.status})`);
  }
  const blob = await res.blob();
  return { url: URL.createObjectURL(blob), contentType: blob.type || "" };
}

export function resolveStoredFilename(doc) {
  if (!doc) return "";
  if (typeof doc === "string") return doc;
  if (doc.stored_filename) return doc.stored_filename;
  if (doc.gcs_uri) {
    const parts = doc.gcs_uri.split("/");
    return parts[parts.length - 1];
  }
  return doc.filename || doc.name || "";
}
