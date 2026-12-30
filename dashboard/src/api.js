import { useCallback, useEffect, useState } from "react";

// The token may arrive once in the URL fragment (start.bat); fragments are never sent to the server.
const fromHash = new URLSearchParams(location.hash.slice(1)).get("token");
if (fromHash) {
  sessionStorage.setItem("token", fromHash);
  history.replaceState(null, "", location.pathname);
}

export const getToken = () => sessionStorage.getItem("token") || "";
export const setToken = (t) => sessionStorage.setItem("token", t);

export async function api(path, method = "GET", body) {
  const res = await fetch("/api/" + path, {
    method,
    headers: { Authorization: "Bearer " + getToken(), "Content-Type": "application/json" },
    body: body && JSON.stringify(body),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const detail = typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail);
    throw Object.assign(new Error(detail || res.statusText), { status: res.status });
  }
  return data;
}

export function usePoll(path, ms = 3000) {
  const [state, setState] = useState({ data: null, error: null });
  const load = useCallback(
    () => api(path).then((data) => setState({ data, error: null }), (error) => setState((s) => ({ ...s, error }))),
    [path],
  );
  useEffect(() => {
    load();
    if (!ms) return;
    // Don't poll while the RDP window is minimised or the tab is hidden.
    const timer = setInterval(() => document.hidden || load(), ms);
    return () => clearInterval(timer);
  }, [load, ms]);
  return { ...state, reload: load };
}
