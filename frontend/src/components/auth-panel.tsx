"use client";

import { useCallback, useEffect, useState } from "react";
import { accessToken, api, ApiError, type AuthUser } from "@/lib/api";

export function AuthPanel() {
  const [user, setUser] = useState<AuthUser | null>(null);
  const [mode, setMode] = useState<"login" | "register">("login");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [role, setRole] = useState<"user" | "admin">("user");
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [requests, setRequests] = useState<(AuthUser & { created_at: string })[]>([]);

  const refresh = useCallback(async () => {
    if (!user || user.role !== "admin") return;
    try { setRequests((await api.pendingAdminRequests()).requests); } catch { /* session may have expired */ }
  }, [user]);

  useEffect(() => {
    api.me().then(({ user: current }) => setUser(current)).catch(() => undefined);
  }, []);

  useEffect(() => {
    if (!user || user.role !== "admin") return;
    refresh();
    const token = accessToken();
    if (!token) return;
    const wsUrl = `${apiBase().replace(/^http/, "ws")}/api/auth/notifications`;
    // Token is sent as a WebSocket subprotocol to avoid leaking it in URL/logs.
    const socket = new WebSocket(wsUrl, [`Bearer.${token}`]);
    socket.onmessage = () => refresh();
    const timer = window.setInterval(refresh, 15000); // recover notifications missed during disconnects
    return () => { window.clearInterval(timer); socket.close(); };
  }, [user, refresh]);

  async function submit(e: React.FormEvent) {
    e.preventDefault(); setError(""); setMessage("");
    try {
      if (mode === "register") {
        const result = await api.register({ username, password, role });
        setMessage(result.message);
        if (role === "user") {
          const logged = await api.login({ username, password }); setUser(logged.user);
        }
      } else {
        const logged = await api.login({ username, password }); setUser(logged.user); setMessage(`Signed in as ${logged.user.role}.`);
      }
      setPassword("");
    } catch (e) { setError(e instanceof ApiError ? e.message : String(e)); }
  }

  async function approve(id: number, reject = false) {
    try {
      if (reject) await api.rejectAdmin(id); else await api.approveAdmin(id);
      await refresh();
    } catch (e) { setError(e instanceof ApiError ? e.message : String(e)); }
  }

  if (user) return (
    <div className="flex flex-wrap items-start justify-between gap-3 rounded-xl border border-slate-200 bg-white p-3 shadow-sm">
      <div><p className="text-sm font-semibold text-brand-900">{user.username} <span className="text-xs font-normal text-slate-500">· {user.role}</span></p>
        {user.role === "admin" && <p className="mt-1 text-xs text-slate-500">Admin requests pending: {requests.length}</p>}</div>
      <button className="text-sm text-brand-700 hover:underline" onClick={() => { api.logout(); setUser(null); setRequests([]); }}>Sign out</button>
      {user.role === "admin" && requests.length > 0 && <section className="basis-full border-t border-slate-100 pt-3" aria-label="Admin notification panel">
        <h2 className="mb-2 text-sm font-semibold">Admin Notification Panel</h2>
        <ul className="space-y-2">{requests.map((r) => <li key={r.id} className="flex flex-wrap items-center justify-between gap-2 rounded-lg bg-slate-50 p-2 text-sm">
          <span><b>{r.username}</b> requested admin access <small className="text-slate-500">{r.created_at}</small></span>
          <span className="flex gap-2"><button onClick={() => approve(r.id)} className="rounded bg-emerald-700 px-3 py-1 text-white">Approve</button>
            <button onClick={() => approve(r.id, true)} className="rounded border border-slate-300 px-3 py-1">Reject</button></span>
        </li>)}</ul>
      </section>}
      {error && <p role="alert" className="basis-full text-sm text-rose-700">{error}</p>}
    </div>
  );

  return <form onSubmit={submit} className="grid gap-2 rounded-xl border border-slate-200 bg-white p-3 sm:grid-cols-[1fr_1fr_auto_auto]">
    <input aria-label="Username" autoComplete="username" required minLength={3} maxLength={40} value={username} onChange={(e) => setUsername(e.target.value)} placeholder="Username" className="rounded border border-slate-300 px-3 py-2 text-sm" />
    <input aria-label="Password" type="password" autoComplete={mode === "login" ? "current-password" : "new-password"} required minLength={mode === "login" ? 1 : 12} value={password} onChange={(e) => setPassword(e.target.value)} placeholder={mode === "login" ? "Password" : "Password (12+ characters)"} className="rounded border border-slate-300 px-3 py-2 text-sm" />
    {mode === "register" && <select aria-label="Account role" value={role} onChange={(e) => setRole(e.target.value as "user" | "admin")} className="rounded border border-slate-300 px-3 py-2 text-sm"><option value="user">User</option><option value="admin">Request admin</option></select>}
    <button className="rounded bg-brand-800 px-4 py-2 text-sm font-semibold text-white">{mode === "login" ? "Sign in" : "Create account"}</button>
    <button type="button" className="text-left text-xs text-brand-700 hover:underline" onClick={() => { setMode(mode === "login" ? "register" : "login"); setError(""); setMessage(""); }}>
      {mode === "login" ? "Create account" : "Already registered? Sign in"}
    </button>
    {message && <p role="status" className="text-sm text-emerald-800">{message}</p>}{error && <p role="alert" className="text-sm text-rose-700">{error}</p>}
  </form>;
}

function apiBase() { return process.env.NEXT_PUBLIC_API_BASE_URL || "http://localhost:8000"; }
