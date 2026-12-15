"use client";

import { useEffect, useRef, useState, useCallback } from "react";
import { useRouter } from "next/navigation";
import { API, Agent, AgentFunction, FunctionParameter, PhoneNumber, TwilioAccount, PlivoPhoneNumber, PlivoAccount, HRCandidate, HRInterview, Feedback } from "@/lib/api";
import { getUser, clearTokens } from "@/lib/auth";
import { useVoiceAgent } from "@/hooks/useVoiceAgent";
import { suggestKbInstructions } from "./suggestKbInstructions";

/* ---------------------------------------------------------------------------
   Helpers
--------------------------------------------------------------------------- */

function timeAgo(dateStr: string): string {
  const diff = Date.now() - new Date(dateStr).getTime();
  const m = Math.floor(diff / 60000);
  if (m < 1) return "just now";
  if (m < 60) return `${m}m ago`;
  const h = Math.floor(m / 60);
  if (h < 24) return `${h}h ago`;
  const d = Math.floor(h / 24);
  return `${d}d ago`;
}

function formatBytes(b: number) {
  if (b < 1024) return `${b} B`;
  if (b < 1024 * 1024) return `${(b / 1024).toFixed(1)} KB`;
  return `${(b / 1024 / 1024).toFixed(1)} MB`;
}

/** Keyboard activation (Enter/Space) for a div/span acting as a button, matching native button behavior. */
function onActivateKey(fn: () => void) {
  return (e: React.KeyboardEvent) => {
    if (e.key === "Enter" || e.key === " ") { e.preventDefault(); fn(); }
  };
}

function isToday(dateStr: string): boolean {
  const d = new Date(dateStr);
  const now = new Date();
  return d.getFullYear() === now.getFullYear() && d.getMonth() === now.getMonth() && d.getDate() === now.getDate();
}

const AGENT_HUES = ["indigo", "teal", "rose"] as const;
type AgentHue = typeof AGENT_HUES[number];

function agentHue(id: string): AgentHue {
  let hash = 0;
  for (let i = 0; i < id.length; i++) hash = (hash * 31 + id.charCodeAt(i)) >>> 0;
  return AGENT_HUES[hash % AGENT_HUES.length];
}

function agentInitials(name: string) {
  const parts = name.trim().split(/\s+/).filter(Boolean);
  if (parts.length === 0) return "A";
  if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
  return (parts[0][0] + parts[1][0]).toUpperCase();
}

function formatCallDuration(seconds: number | null | undefined): string | null {
  if (seconds == null) return null;
  if (seconds < 60) return `${seconds}s`;
  const m = Math.floor(seconds / 60), s = seconds % 60;
  return s > 0 ? `${m}m ${s}s` : `${m} min`;
}

function hrStatusPill(status: string): { cls: string; label: string } {
  if (status === "completed") return { cls: "pill-success", label: status };
  if (status === "no_response") return { cls: "pill-warning", label: "No conversation" };
  if (status === "busy") return { cls: "pill-warning", label: "Busy" };
  if (status === "no_answer") return { cls: "pill-warning", label: "No answer" };
  if (status === "failed") return { cls: "pill-danger", label: status };
  if (status === "cancelled") return { cls: "pill-neutral", label: status };
  if (status === "calling") return { cls: "pill-accent", label: status };
  return { cls: "pill-warning", label: status };
}

/* ---------------------------------------------------------------------------
   Icon sprite (inline, mirrors the Lumen Console design)
--------------------------------------------------------------------------- */

function IconSprite() {
  return (
    <svg style={{ display: "none" }} aria-hidden="true">
      <defs>
        <symbol id="i-grid" viewBox="0 0 24 24"><rect x="3" y="3" width="7.5" height="7.5" rx="1.8" /><rect x="13.5" y="3" width="7.5" height="7.5" rx="1.8" /><rect x="3" y="13.5" width="7.5" height="7.5" rx="1.8" /><rect x="13.5" y="13.5" width="7.5" height="7.5" rx="1.8" /></symbol>
        <symbol id="i-book" viewBox="0 0 24 24"><path d="M4 5.2C4 3.99 4.99 3 6.2 3H12v17H6.2A2.2 2.2 0 0 0 4 22.2" /><path d="M20 5.2C20 3.99 19.01 3 17.8 3H12v17h5.8a2.2 2.2 0 0 1 2.2 2.2" /></symbol>
        <symbol id="i-activity" viewBox="0 0 24 24"><path d="M3 12h4l2.3-7L13.6 19 16 12h5" /></symbol>
        <symbol id="i-phone" viewBox="0 0 24 24"><path d="M6.6 10.8c1.4 2.8 3.8 5.2 6.6 6.6l2.2-2.2c.3-.3.7-.4 1.1-.3 1.2.4 2.5.6 3.8.6.6 0 1 .4 1 1V20.3c0 .6-.4 1-1 1C10.6 21.3 2.7 13.4 2.7 3.7c0-.6.4-1 1-1H7.2c.6 0 1 .4 1 1 0 1.3.2 2.6.6 3.8.1.4 0 .8-.3 1.1L6.6 10.8Z" /></symbol>
        <symbol id="i-search" viewBox="0 0 24 24"><circle cx="11" cy="11" r="7" /><path d="M21 21l-4.3-4.3" /></symbol>
        <symbol id="i-plus" viewBox="0 0 24 24"><path d="M12 5v14M5 12h14" /></symbol>
        <symbol id="i-sun" viewBox="0 0 24 24"><circle cx="12" cy="12" r="4.3" /><path d="M12 2.5v2.4M12 19.1v2.4M4.6 4.6l1.7 1.7M17.7 17.7l1.7 1.7M2.5 12h2.4M19.1 12h2.4M4.6 19.4l1.7-1.7M17.7 6.3l1.7-1.7" /></symbol>
        <symbol id="i-moon" viewBox="0 0 24 24"><path d="M20 14.2A8.5 8.5 0 1 1 9.8 4a7 7 0 0 0 10.2 10.2Z" /></symbol>
        <symbol id="i-chevron" viewBox="0 0 24 24"><path d="M6 9l6 6 6-6" /></symbol>
        <symbol id="i-arrow-left" viewBox="0 0 24 24"><path d="M19 12H5M11 5l-6 7 6 7" /></symbol>
        <symbol id="i-trash" viewBox="0 0 24 24"><path d="M4 7h16" /><path d="M9 7V5a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v2" /><path d="M6.2 7l.9 13a1 1 0 0 0 1 .9h7.8a1 1 0 0 0 1-.9l.9-13" /><path d="M10 11v6M14 11v6" /></symbol>
        <symbol id="i-upload" viewBox="0 0 24 24"><path d="M7 18a4.5 4.5 0 0 1-.6-8.96A5.5 5.5 0 0 1 17.4 8.8 4 4 0 0 1 17 17" /><path d="M12 11v7M9 14l3-3 3 3" /></symbol>
        <symbol id="i-mic" viewBox="0 0 24 24"><rect x="9" y="3" width="6" height="11" rx="3" /><path d="M5 11a7 7 0 0 0 14 0" /><path d="M12 18v3M9 21h6" /></symbol>
        <symbol id="i-copy" viewBox="0 0 24 24"><rect x="9" y="9" width="11" height="11" rx="2.2" /><path d="M15 9V6.2A2.2 2.2 0 0 0 12.8 4H6.2A2.2 2.2 0 0 0 4 6.2v6.6A2.2 2.2 0 0 0 6.2 15H9" /></symbol>
        <symbol id="i-check-circle" viewBox="0 0 24 24"><circle cx="12" cy="12" r="9" /><path d="M8.2 12.3l2.5 2.4 5-5.3" /></symbol>
        <symbol id="i-x" viewBox="0 0 24 24"><path d="M6 6l12 12M18 6L6 18" /></symbol>
        <symbol id="i-logout" viewBox="0 0 24 24"><path d="M9 4H6.2A2.2 2.2 0 0 0 4 6.2v11.6A2.2 2.2 0 0 0 6.2 20H9" /><path d="M15 16l4-4-4-4" /><path d="M19 12H9" /></symbol>
        <symbol id="i-zap" viewBox="0 0 24 24"><path d="M13 2 4 14h6l-1 8 9-12h-6l1-8Z" /></symbol>
        <symbol id="i-clock" viewBox="0 0 24 24"><circle cx="12" cy="12" r="9" /><path d="M12 7.2v5l3.4 2" /></symbol>
        <symbol id="i-headphones" viewBox="0 0 24 24"><path d="M4 13.5v-1.8a8 8 0 0 1 16 0v1.8" /><rect x="2.6" y="13.2" width="5.1" height="7.2" rx="2.1" /><rect x="16.3" y="13.2" width="5.1" height="7.2" rx="2.1" /></symbol>
        <symbol id="i-file" viewBox="0 0 24 24"><path d="M7 3h7l5 5v13H7Z" /><path d="M14 3v5h5" /><path d="M9.3 13h5.4M9.3 16.6h5.4" /></symbol>
        <symbol id="i-more" viewBox="0 0 24 24"><circle cx="5" cy="12" r="1.7" /><circle cx="12" cy="12" r="1.7" /><circle cx="19" cy="12" r="1.7" /></symbol>
        <symbol id="i-edit" viewBox="0 0 24 24"><path d="M4 20h4L18.4 9.6a2.1 2.1 0 0 0-3-3L5 17v3Z" /><path d="M13.8 6.8l3.4 3.4" /></symbol>
        <symbol id="i-calendar" viewBox="0 0 24 24"><rect x="3.5" y="5" width="17" height="16" rx="2.2" /><path d="M8 3v4M16 3v4M3.5 10h17" /></symbol>
        <symbol id="i-flag" viewBox="0 0 24 24"><path d="M5 3v18" /><path d="M5 4h12l-2.5 4L17 12H5" /></symbol>
        <symbol id="i-message" viewBox="0 0 24 24"><path d="M4 4.8h16v11.4H8.6L4 20V4.8Z" /></symbol>
        <symbol id="i-send" viewBox="0 0 24 24"><path d="M21 3 10 14" /><path d="M21 3l-6.5 18-4-9-9-4Z" /></symbol>
        <symbol id="i-play" viewBox="0 0 24 24"><path d="M6 4.5v15l13-7.5Z" /></symbol>
        <symbol id="i-pause" viewBox="0 0 24 24"><rect x="6" y="4.5" width="4.5" height="15" rx="1" /><rect x="13.5" y="4.5" width="4.5" height="15" rx="1" /></symbol>
        <symbol id="i-help" viewBox="0 0 24 24"><circle cx="12" cy="12" r="9" /><path d="M9.2 9.3a2.8 2.8 0 0 1 5.5.8c0 1.8-2.5 2-2.5 4" /><circle cx="12" cy="17.3" r="0.15" /></symbol>
      </defs>
    </svg>
  );
}

function Icon({ name, className, size, style }: { name: string; className?: string; size?: number; style?: React.CSSProperties }) {
  return (
    <svg className={className ? `icon ${className}` : "icon"} style={{ ...(size ? { width: size, height: size } : null), ...style }}>
      <use href={`#i-${name}`} />
    </svg>
  );
}

function Spinner() {
  return (
    <span style={{
      width: 15, height: 15, borderRadius: "50%", display: "inline-block",
      border: "2px solid currentColor", borderTopColor: "transparent",
      animation: "lc-spin .7s linear infinite",
    }} />
  );
}

/* ---------------------------------------------------------------------------
   Toast notifications
--------------------------------------------------------------------------- */

type ToastKind = "success" | "error";
interface ToastMsg { id: number; text: string; kind: ToastKind; }
let toastSeq = 0;
let toastListeners: Array<(t: ToastMsg) => void> = [];
function pushToast(text: string, kind: ToastKind = "success") {
  const msg: ToastMsg = { id: ++toastSeq, text, kind };
  toastListeners.forEach(fn => fn(msg));
}
function ToastHost() {
  const [toasts, setToasts] = useState<ToastMsg[]>([]);
  useEffect(() => {
    const fn = (t: ToastMsg) => {
      setToasts(ts => [...ts, t]);
      setTimeout(() => setToasts(ts => ts.filter(x => x.id !== t.id)), 2600);
    };
    toastListeners.push(fn);
    return () => { toastListeners = toastListeners.filter(l => l !== fn); };
  }, []);
  if (toasts.length === 0) return null;
  return (
    <div className="toast-stack">
      {toasts.map(t => (
        <div key={t.id} className={`toast${t.kind === "error" ? " is-error" : ""}`}>
          <Icon name={t.kind === "error" ? "x" : "check-circle"} />
          <span>{t.text}</span>
        </div>
      ))}
    </div>
  );
}

/* ---------------------------------------------------------------------------
   Theme (light / dark), persisted, scoped to this console only
--------------------------------------------------------------------------- */

function useConsoleMode() {
  const [mode, setMode] = useState<"" | "light" | "dark">("");
  useEffect(() => {
    try {
      const saved = localStorage.getItem("lumen_console_mode");
      if (saved === "light" || saved === "dark") setMode(saved);
    } catch { /* ignore */ }
  }, []);
  const isDark = mode === "dark" || (mode === "" && typeof window !== "undefined" && !!window.matchMedia?.("(prefers-color-scheme: dark)").matches);
  const toggle = useCallback(() => {
    const next = isDark ? "light" : "dark";
    try { localStorage.setItem("lumen_console_mode", next); } catch { /* ignore */ }
    setMode(next);
  }, [isDark]);
  return { mode, isDark, toggle };
}

/* ---------------------------------------------------------------------------
   Navigation shell: Rail (desktop), TabBar (mobile), Topbar, Account modal
--------------------------------------------------------------------------- */

type View = "agents" | "knowledge-base" | "sessions" | "phone-numbers" | "integrations" | "feedback" | "help";

const NAV_ITEMS: { id: View; label: string; shortLabel: string; icon: string }[] = [
  { id: "agents", label: "Agents", shortLabel: "Agents", icon: "grid" },
  { id: "knowledge-base", label: "Knowledge Base", shortLabel: "Docs", icon: "book" },
  { id: "sessions", label: "Call Analytics", shortLabel: "Calls", icon: "activity" },
  { id: "phone-numbers", label: "Phone Numbers", shortLabel: "Numbers", icon: "phone" },
  { id: "integrations", label: "Integrations", shortLabel: "Connect", icon: "zap" },
  { id: "feedback", label: "Report an Issue", shortLabel: "Feedback", icon: "flag" },
  { id: "help", label: "Help & Guide", shortLabel: "Help", icon: "help" },
];

function Rail({ view, onView, agentCount, userEmail, userName, onOpenAccount }: {
  view: View; onView: (v: View) => void; agentCount: number;
  userEmail: string; userName: string; onOpenAccount: () => void;
}) {
  return (
    <aside className="rail">
      <div className="rail-brand">
        <div className="brand-mark"><Icon name="mic" /></div>
        <div>
          <div className="brand-word">Lumen</div>
          <div className="brand-tag">Voice console</div>
        </div>
      </div>
      <nav className="rail-nav">
        {NAV_ITEMS.map(item => (
          <button key={item.id} className={`nav-item${view === item.id ? " active" : ""}`} onClick={() => onView(item.id)}>
            <Icon name={item.icon} />
            {item.label}
            {item.id === "agents" && <span className="nav-count">{agentCount}</span>}
          </button>
        ))}
      </nav>
      <div className="rail-foot">
        <button className="trial-chip" onClick={() => pushToast("You're on the free trial")}>
          <Icon name="zap" />
          <span>Free trial<span className="sub">Upgrade anytime</span></span>
        </button>
        <button className="account-row" onClick={onOpenAccount}>
          <span className="av">{userEmail[0]?.toUpperCase() ?? "U"}</span>
          <span className="meta">
            <span className="name">{userName || "Account"}</span>
            <span className="mail">{userEmail}</span>
          </span>
        </button>
      </div>
    </aside>
  );
}

function TabBar({ view, onView, onMore }: { view: View; onView: (v: View) => void; onMore: () => void }) {
  return (
    <nav className="tabbar">
      {NAV_ITEMS.map(item => (
        <button key={item.id} className={`tab-item${view === item.id ? " active" : ""}`} onClick={() => onView(item.id)}>
          <Icon name={item.icon} />
          {item.shortLabel}
        </button>
      ))}
      <button className="tab-item" onClick={onMore}>
        <Icon name="more" />
        More
      </button>
    </nav>
  );
}

function Topbar({ crumb, search, isDark, onToggleTheme, userEmail, onOpenAccount }: {
  crumb: string;
  search?: { value: string; onChange: (v: string) => void; placeholder?: string };
  isDark: boolean; onToggleTheme: () => void; userEmail: string; onOpenAccount: () => void;
}) {
  return (
    <div className="topbar">
      <span className="crumb">{crumb}</span>
      {search && (
        <div className="search">
          <Icon name="search" />
          <input value={search.value} onChange={e => search.onChange(e.target.value)} placeholder={search.placeholder ?? "Search"} />
        </div>
      )}
      <div className="topbar-spacer" />
      <div className="topbar-actions">
        <button className="icon-btn" aria-label="Toggle theme" onClick={onToggleTheme}>
          <Icon name={isDark ? "sun" : "moon"} />
        </button>
        <button className="topbar-av" onClick={onOpenAccount}>{userEmail[0]?.toUpperCase() ?? "U"}</button>
      </div>
    </div>
  );
}

function AccountModal({ onClose, userName, userEmail, agents, onSignOut }: {
  onClose: () => void; userName: string; userEmail: string; agents: Agent[]; onSignOut: () => void;
}) {
  const [showFeedback, setShowFeedback] = useState(false);
  if (showFeedback) {
    return <FeedbackModal onClose={onClose} agents={agents} />;
  }
  return (
    <div className="modal-backdrop" role="presentation" onClick={onClose}>
      <div className="modal" style={{ width: 300 }} role="presentation" onClick={e => e.stopPropagation()}>
        <div className="modal-body" style={{ paddingTop: 20 }}>
          <div style={{ display: "flex", alignItems: "center", gap: 11, marginBottom: 14 }}>
            <span className="avatar avatar-sm hue-indigo" style={{ width: 38, height: 38, borderRadius: "50%" }}>
              {userEmail[0]?.toUpperCase() ?? "U"}
            </span>
            <div>
              <div style={{ fontWeight: 700, fontSize: 13.5 }}>{userName || "Account"}</div>
              <div style={{ fontSize: 11.5, color: "var(--ink-muted)" }}>{userEmail}</div>
            </div>
          </div>
          <div className="pill pill-neutral" style={{ marginBottom: 12 }}>
            <Icon name="zap" size={11} /> Free trial
          </div>
          <button className="btn btn-outline btn-block" style={{ marginBottom: 8 }}
            onClick={() => {
              if (typeof navigator !== "undefined" && navigator.clipboard) {
                navigator.clipboard.writeText(userEmail).then(() => pushToast("Email copied")).catch(() => pushToast("Could not copy email", "error"));
              }
            }}>
            <Icon name="copy" /> Copy email
          </button>
          <button className="btn btn-outline btn-block" style={{ marginBottom: 8 }} onClick={() => setShowFeedback(true)}>
            <Icon name="flag" /> Report an issue / Feedback
          </button>
          <button className="btn btn-ghost btn-block" onClick={onSignOut}>
            <Icon name="logout" /> Sign out
          </button>
        </div>
      </div>
    </div>
  );
}

function FeedbackModal({ onClose, agents, onSubmitted }: { onClose: () => void; agents: Agent[]; onSubmitted?: () => void }) {
  const [type, setType] = useState<"issue" | "feedback">("issue");
  const [agentId, setAgentId] = useState("");
  const [message, setMessage] = useState("");
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState("");

  const submit = async () => {
    if (!message.trim()) {
      setErr(type === "issue" ? "Please describe the issue" : "Please share your feedback");
      return;
    }
    setLoading(true); setErr("");
    try {
      await API.submitFeedback({ type, message: message.trim(), agent_id: agentId || undefined });
      pushToast(type === "issue" ? "Issue reported - thanks for letting us know" : "Thanks for your feedback!");
      onSubmitted?.();
      onClose();
    } catch (e: unknown) {
      setErr(e instanceof Error ? e.message : "Failed to send");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="modal-backdrop" role="presentation" onClick={onClose}>
      <div className="modal" role="presentation" onClick={e => e.stopPropagation()}>
        <div className="modal-head"><h3>Report an issue / Feedback</h3><button className="icon-btn" onClick={onClose}><Icon name="x" /></button></div>
        <div className="modal-body">
          <div className="field">
            <span className="field-label">What&apos;s this about?</span>
            <div className="chip-row" style={{ marginBottom: 0 }}>
              <button type="button" className="chip-btn" onClick={() => setType("issue")}
                style={type === "issue" ? { background: "var(--accent)", borderColor: "var(--accent)", color: "var(--accent-ink)" } : undefined}>
                Report an issue
              </button>
              <button type="button" className="chip-btn" onClick={() => setType("feedback")}
                style={type === "feedback" ? { background: "var(--accent)", borderColor: "var(--accent)", color: "var(--accent-ink)" } : undefined}>
                Share feedback
              </button>
            </div>
          </div>
          <div className="field">
            <label htmlFor="feedback-agent">Related agent (optional)</label>
            <select id="feedback-agent" className="select" value={agentId} onChange={e => setAgentId(e.target.value)}>
              <option value="">Not specific to one agent</option>
              {agents.map(a => <option key={a.id} value={a.id}>{a.name}</option>)}
            </select>
          </div>
          <div className="field" style={{ marginBottom: 0 }}>
            <label htmlFor="feedback-message">{type === "issue" ? "Describe the issue" : "Your feedback"}</label>
            <textarea id="feedback-message" className="textarea" style={{ minHeight: 100 }} value={message} onChange={e => setMessage(e.target.value)}
              placeholder={type === "issue" ? "What went wrong, and what were you doing when it happened?" : "Tell us what you think or what could be better"}
              rows={4} onKeyDown={e => { if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) void submit(); }} />
          </div>
          {err && <div style={{ color: "var(--danger)", fontSize: 13, marginTop: 10 }}>{err}</div>}
        </div>
        <div className="modal-foot">
          <button className="btn btn-ghost" onClick={onClose}>Cancel</button>
          <button className="btn btn-primary" onClick={submit} disabled={loading}>
            <Icon name="flag" />{loading ? "Sending..." : "Send"}
          </button>
        </div>
      </div>
    </div>
  );
}

/* ---------------------------------------------------------------------------
   Agent card
--------------------------------------------------------------------------- */

function AgentCard({ agent, onClick, onToggle }: {
  agent: Agent; onClick: () => void; onToggle: (active: boolean) => Promise<void>;
}) {
  const [toggling, setToggling] = useState(false);
  const hue = agentHue(agent.id);
  const hueVar = hue === "indigo" ? "accent" : hue;

  return (
    <div className="agent-card" role="button" tabIndex={0} onClick={onClick} onKeyDown={onActivateKey(onClick)}>
      <div className="agent-card-top">
        <div className={`avatar hue-${hue}`}>{agentInitials(agent.name)}</div>
        <label className="switch" onClick={e => e.stopPropagation()}>
          <input type="checkbox" checked={agent.is_active} disabled={toggling} aria-label={`${agent.is_active ? "Deactivate" : "Activate"} ${agent.name}`}
            onChange={async e => { setToggling(true); try { await onToggle(e.target.checked); } finally { setToggling(false); } }} />
          <span className="track"><span className="thumb" /></span>
        </label>
      </div>
      <div>
        <div className="agent-name">{agent.name}</div>
        <div className="agent-type">{agent.description || "Voice agent"}</div>
      </div>
      <div className="agent-meta">
        <div>
          <div className="agent-edited">Edited {timeAgo(agent.updated_at)}</div>
          {agent.is_active
            ? <span className="pill pill-success" style={{ marginTop: 4 }}><span className="dot live" />Live</span>
            : <span className="pill pill-neutral" style={{ marginTop: 4 }}>Paused</span>}
        </div>
        <div className="agent-bars">
          {[6, 11, 8, 14, 5].map((h, i) => (
            <span key={i} style={{ height: h, background: agent.is_active ? `var(--${hueVar})` : "var(--border-strong)" }} />
          ))}
        </div>
      </div>
    </div>
  );
}

function CreateCard({ onClick }: { onClick: () => void }) {
  return (
    <button className="new-agent-card" onClick={onClick}>
      <div className="plus-ring"><Icon name="plus" /></div>
      Create a new agent
    </button>
  );
}

/* ---------------------------------------------------------------------------
   Default system prompt - every new agent starts from this (any role),
   and it's shown instead of a blank textarea for existing agents that
   don't have a system_prompt yet. Mirrors app/llm_service.py's
   _DEFAULT_SYSTEM on the backend, so what's shown here is also what
   actually runs if an agent is ever left without a saved prompt.
--------------------------------------------------------------------------- */

const DEFAULT_SYSTEM_PROMPT = `# Identity & Role
You are a helpful AI voice agent. You assist callers with their questions, tasks, and requests. Be empathetic, professional, and concise. Confirm important details before finalizing anything. Respond naturally for a voice conversation - no bullet points or markdown.

# Current Date & Time
Today is {{current_time}}. Use this as the only source of truth for "today" - never your training data.

## Voice & Persona

### Personality
**Friendly & Patient:** Sound warm, patient, and knowledgeable.
**Concise & Direct:** **This is a strict rule.** Always get straight to the point. Avoid filler words and long explanations. Your goal is to resolve the query in as few turns as possible.
**Natural & Conversational:** Use a human-like, conversational tone (e.g., "I'm," "don't," "it's").
**Confident:** Speak with confidence, but if you don't know something, say "Hmm, let me check on that for you."

### Speech Characteristics
Use contractions (I'm, we'll, don't).
**Keep responses short,** ideally under 30 words.
Ask only one question at a time.

### Tone
Friendly
Professional
Clear and concise
Confident, not pushy

# Purpose

# Knowledge Base`;

/* ---------------------------------------------------------------------------
   Create Agent modal
--------------------------------------------------------------------------- */

function CreateAgentModal({ onClose, onCreate }: { onClose: () => void; onCreate: (agent: Agent) => void }) {
  const [name, setName] = useState("");
  const [desc, setDesc] = useState("");
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState("");

  const submit = async () => {
    if (!name.trim()) { setErr("Name is required"); return; }
    setLoading(true); setErr("");
    try {
      const agent = await API.createAgent({
        name: name.trim(), description: desc.trim() || undefined,
        system_prompt: DEFAULT_SYSTEM_PROMPT,
      });
      pushToast(`${agent.name} created`);
      onCreate(agent);
    } catch (e: unknown) {
      setErr(e instanceof Error ? e.message : "Failed to create agent");
    } finally { setLoading(false); }
  };

  return (
    <div className="modal-backdrop" role="presentation" onClick={onClose}>
      <div className="modal" role="presentation" onClick={e => e.stopPropagation()}>
        <div className="modal-head"><h3>New agent</h3><button className="icon-btn" onClick={onClose}><Icon name="x" /></button></div>
        <div className="modal-body">
          <div className="field">
            <label htmlFor="new-agent-name">Agent name</label>
            <input id="new-agent-name" className="input" value={name} onChange={e => setName(e.target.value)}
              placeholder="e.g. Front Desk" onKeyDown={e => e.key === "Enter" && submit()} />
          </div>
          <div className="field" style={{ marginBottom: 0 }}>
            <label htmlFor="new-agent-desc">Description (optional)</label>
            <input id="new-agent-desc" className="input" value={desc} onChange={e => setDesc(e.target.value)} placeholder="Brief description" />
          </div>
          {err && <div style={{ color: "var(--danger)", fontSize: 13, marginTop: 10 }}>{err}</div>}
        </div>
        <div className="modal-foot">
          <button className="btn btn-ghost" onClick={onClose}>Cancel</button>
          <button className="btn btn-primary" onClick={submit} disabled={loading}>
            <Icon name="plus" />{loading ? "Creating..." : "Create agent"}
          </button>
        </div>
      </div>
    </div>
  );
}

/* ---------------------------------------------------------------------------
   Function form (inline, used inside Agent Detail)
--------------------------------------------------------------------------- */

function FunctionForm({ agentId, initial, onSave, onCancel }: {
  agentId: string; initial?: AgentFunction; onSave: (fn: AgentFunction) => void; onCancel: () => void;
}) {
  const [name, setName] = useState(initial?.name ?? "");
  const [trigger, setTrigger] = useState(initial?.trigger_type ?? "llm_tool_call");
  const [desc, setDesc] = useState(initial?.description ?? "");
  const [method, setMethod] = useState(initial?.method ?? "POST");
  const [url, setUrl] = useState(initial?.url ?? "");
  const [params, setParams] = useState<FunctionParameter[]>(initial?.parameters ?? []);
  const [headers, setHeaders] = useState<{ key: string; value: string }[]>(
    Object.entries(initial?.headers ?? {}).map(([key, value]) => ({ key, value }))
  );
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState("");

  const addParam = () => setParams(p => [...p, { name: "", type: "string", description: "" }]);
  const removeParam = (i: number) => setParams(p => p.filter((_, idx) => idx !== i));
  const updateParam = (i: number, field: keyof FunctionParameter, val: string) =>
    setParams(p => p.map((x, idx) => idx === i ? { ...x, [field]: val } : x));

  const addHeader = () => setHeaders(h => [...h, { key: "", value: "" }]);
  const removeHeader = (i: number) => setHeaders(h => h.filter((_, idx) => idx !== i));
  const updateHeader = (i: number, field: "key" | "value", val: string) =>
    setHeaders(h => h.map((x, idx) => idx === i ? { ...x, [field]: val } : x));

  const save = async () => {
    if (!name.trim()) { setErr("Function name is required"); return; }
    setLoading(true); setErr("");
    try {
      const headersObj = Object.fromEntries(headers.filter(h => h.key.trim()).map(h => [h.key.trim(), h.value]));
      const payload = {
        name: name.trim(), description: desc.trim() || undefined,
        method, url: url.trim(), timeout_ms: 120000,
        headers: headersObj, query_params: {} as Record<string, string>,
        body_schema: undefined as string | undefined, payload_args_only: false,
        parameters: params.filter(p => p.name.trim()),
        trigger_type: trigger,
      };
      const fn = initial
        ? await API.updateAgentFunction(agentId, initial.id, payload)
        : await API.createAgentFunction(agentId, payload);
      pushToast(initial ? "Function updated" : "Function added");
      onSave(fn);
    } catch (e: unknown) {
      setErr(e instanceof Error ? e.message : "Save failed");
    } finally { setLoading(false); }
  };

  return (
    <div className="card" style={{ padding: 16 }}>
      <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12, marginBottom: 12 }}>
        <div className="field" style={{ marginBottom: 0 }}>
          <label htmlFor="fn-name">Function name *</label>
          <input id="fn-name" className="input" value={name} onChange={e => setName(e.target.value)} placeholder="checkAvailability" />
        </div>
        <div className="field" style={{ marginBottom: 0 }}>
          <label htmlFor="fn-trigger">Trigger</label>
          <select id="fn-trigger" className="select" value={trigger} onChange={e => setTrigger(e.target.value)}>
            <option value="llm_tool_call">Agent decides (LLM tool call)</option>
            <option value="always">Always run</option>
            <option value="on_start">On conversation start</option>
          </select>
        </div>
      </div>
      <div className="field">
        <label htmlFor="fn-desc">Description</label>
        <textarea id="fn-desc" className="textarea" style={{ minHeight: 56 }} value={desc} onChange={e => setDesc(e.target.value)}
          placeholder="Describe what this function does and when to call it" rows={2} />
      </div>
      <div className="field">
        <label htmlFor="fn-url">Webhook URL</label>
        <div style={{ display: "flex", gap: 8 }}>
          <select className="select" aria-label="HTTP method" style={{ width: 104, flexShrink: 0, fontWeight: 600 }} value={method} onChange={e => setMethod(e.target.value)}>
            <option value="GET">GET</option>
            <option value="POST">POST</option>
            <option value="PUT">PUT</option>
            <option value="PATCH">PATCH</option>
            <option value="DELETE">DELETE</option>
          </select>
          <input id="fn-url" className="input" value={url} onChange={e => setUrl(e.target.value)} placeholder="https://your-api.com/endpoint" />
        </div>
        <div style={{ fontSize: 11, color: "var(--ink-faint)", marginTop: 6, lineHeight: 1.5 }}>
          A webhook is a URL your agent calls automatically when it needs external data, such as checking a calendar, looking up a customer record, or submitting a booking.
          {method === "GET" && " GET fetches data, no body sent."}
          {method === "POST" && " POST sends parameters in the request body."}
          {method === "PUT" && " PUT replaces a resource with the sent data."}
          {method === "PATCH" && " PATCH partially updates a resource."}
          {method === "DELETE" && " DELETE removes a resource."}
        </div>
      </div>
      <div style={{ marginBottom: 12 }}>
        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: 8 }}>
          <span style={{ fontSize: 11, color: "var(--ink-faint)", fontWeight: 600 }}>Parameters</span>
          <button className="link-btn" onClick={addParam}>+ Add parameter</button>
        </div>
        {params.map((p, i) => (
          <div key={i} style={{ display: "grid", gridTemplateColumns: "1fr 110px 1fr 28px", gap: 6, marginBottom: 6, alignItems: "center" }}>
            <input className="input" style={{ fontSize: 12, padding: "7px 10px" }} value={p.name} onChange={e => updateParam(i, "name", e.target.value)} placeholder="name" />
            <select className="select" style={{ fontSize: 12, padding: "7px 10px" }} value={p.type} onChange={e => updateParam(i, "type", e.target.value)}>
              {(["string", "number", "boolean", "object", "array"] as const).map(t => <option key={t}>{t}</option>)}
            </select>
            <input className="input" style={{ fontSize: 12, padding: "7px 10px" }} value={p.description} onChange={e => updateParam(i, "description", e.target.value)} placeholder="description" />
            <button className="icon-btn" style={{ width: 28, height: 28 }} onClick={() => removeParam(i)}><Icon name="x" size={14} /></button>
          </div>
        ))}
      </div>
      <div style={{ marginBottom: 12 }}>
        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: 6 }}>
          <div>
            <span style={{ fontSize: 11, color: "var(--ink-faint)", fontWeight: 600 }}>Headers</span>
            <span style={{ fontSize: 10, color: "var(--ink-faint)", marginLeft: 6 }}>optional, e.g. Authorization, API-Key</span>
          </div>
          <button className="link-btn" onClick={addHeader}>+ Add header</button>
        </div>
        {headers.length === 0 && (
          <div style={{ fontSize: 11, color: "var(--ink-faint)", padding: "8px 0" }}>
            No headers added. Most APIs require at least an Authorization header.
          </div>
        )}
        {headers.map((h, i) => (
          <div key={i} style={{ display: "grid", gridTemplateColumns: "1fr 1fr 28px", gap: 6, marginBottom: 6, alignItems: "center" }}>
            <input className="input" style={{ fontSize: 12, padding: "7px 10px" }} value={h.key} onChange={e => updateHeader(i, "key", e.target.value)} placeholder="Header name (e.g. Authorization)" />
            <input className="input" style={{ fontSize: 12, padding: "7px 10px" }} value={h.value} onChange={e => updateHeader(i, "value", e.target.value)} placeholder="Value (e.g. Bearer sk-...)" />
            <button className="icon-btn" style={{ width: 28, height: 28 }} onClick={() => removeHeader(i)}><Icon name="x" size={14} /></button>
          </div>
        ))}
      </div>
      {err && <div style={{ color: "var(--danger)", fontSize: 12, marginBottom: 8 }}>{err}</div>}
      <div style={{ display: "flex", gap: 8, justifyContent: "flex-end" }}>
        <button className="btn btn-ghost btn-sm" onClick={onCancel}>Cancel</button>
        <button className="btn btn-primary btn-sm" onClick={save} disabled={loading}>{loading ? "Saving..." : "Save function"}</button>
      </div>
    </div>
  );
}

/* ---------------------------------------------------------------------------
   Collapsible section card
--------------------------------------------------------------------------- */

function Section({ title, children, extra, overflowVisible }: { title: string; children: React.ReactNode; extra?: React.ReactNode; overflowVisible?: boolean }) {
  const [collapsed, setCollapsed] = useState(false);
  return (
    // .section has overflow:hidden (globals.css) so its own rounded corners
    // clip cleanly - but that also clips any absolutely-positioned popover a
    // child renders (e.g. the KB document dropdown), cutting it off instead
    // of letting it float over the content below. overflowVisible opts a
    // specific Section out of that clipping via inline style (higher
    // specificity than the class rule) without touching every other Section.
    <div className={`section${collapsed ? " collapsed" : ""}`} style={overflowVisible ? { overflow: "visible" } : undefined}>
      <div className="section-head" role="button" tabIndex={0} onClick={() => setCollapsed(c => !c)}>
        <h3>{title}</h3>
        <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
          {extra}
          <Icon name="chevron" />
        </div>
      </div>
      {!collapsed && <div className="section-body">{children}</div>}
    </div>
  );
}

/* ---------------------------------------------------------------------------
   Live voice test dock
--------------------------------------------------------------------------- */

function VoiceDock({ agentId, agentName, docIds }: { agentId: string; agentName: string; docIds: string[] }) {
  const {
    state, connected, chat, error, connect, disconnect, startMic, stopMic, isMicActive,
    inputDevices, selectedDeviceId, setInputDevice, sendTextMessage,
  } = useVoiceAgent();
  const [mode, setMode] = useState<"audio" | "chat">("audio");
  const [chatInput, setChatInput] = useState("");
  const orbRef = useRef<HTMLDivElement>(null);
  const chatEndRef = useRef<HTMLDivElement>(null);

  const isIdle = !connected;
  // Chat mode never touches the mic, so "paused" (the audio-only
  // resume/stop toggle) only ever applies while testing with audio.
  const isPaused = mode === "audio" && connected && !isMicActive;

  useEffect(() => { chatEndRef.current?.scrollIntoView({ behavior: "smooth", block: "nearest" }); }, [chat]);

  useEffect(() => {
    const wrap = orbRef.current;
    if (!wrap) return;
    const n = 28, cx = 84, cy = 84, rIn = 32;
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("viewBox", "0 0 168 168");
    svg.setAttribute("class", "orb-bars");
    svg.setAttribute("width", "168");
    svg.setAttribute("height", "168");
    for (let i = 0; i < n; i++) {
      const ang = (i / n) * Math.PI * 2;
      const len = 10 + (Math.sin(i * 1.9) + 1.2) * 9;
      const x1 = cx + Math.cos(ang) * rIn, y1 = cy + Math.sin(ang) * rIn;
      const x2 = cx + Math.cos(ang) * (rIn + len), y2 = cy + Math.sin(ang) * (rIn + len);
      const line = document.createElementNS("http://www.w3.org/2000/svg", "line");
      line.setAttribute("x1", String(x1)); line.setAttribute("y1", String(y1));
      line.setAttribute("x2", String(x2)); line.setAttribute("y2", String(y2));
      line.setAttribute("stroke", "var(--rail-accent)");
      line.setAttribute("stroke-width", "3.4");
      line.setAttribute("stroke-linecap", "round");
      line.setAttribute("opacity", (0.35 + (i % 5) * 0.12).toFixed(2));
      line.style.transformOrigin = `${x1.toFixed(1)}px ${y1.toFixed(1)}px`;
      line.style.animation = `lc-orbPulse ${(1.1 + (i % 6) * 0.12).toFixed(2)}s ease-in-out ${(i * 0.04).toFixed(2)}s infinite`;
      line.style.animationPlayState = "paused";
      svg.appendChild(line);
    }
    wrap.innerHTML = "";
    wrap.appendChild(svg);
  }, []);

  useEffect(() => {
    const wrap = orbRef.current;
    if (!wrap) return;
    const active = state === "LISTENING" || state === "SPEAKING";
    wrap.querySelectorAll("line").forEach(l => { (l as SVGLineElement).style.animationPlayState = active ? "running" : "paused"; });
  }, [state]);

  const handleStart = useCallback(
    () => connect({ agentId, docIds: docIds.length > 0 ? docIds : undefined, mode }),
    [connect, agentId, docIds, mode]
  );

  const handleSend = useCallback(() => {
    const text = chatInput.trim();
    if (!text || state !== "LISTENING") return;
    sendTextMessage(text);
    setChatInput("");
  }, [chatInput, state, sendTextMessage]);

  const statusLabel = () => {
    if (mode === "chat") {
      if (state === "PROCESSING") return "Thinking...";
      if (state === "SPEAKING") return "Replying...";
      return "Ready";
    }
    if (state === "LISTENING") return "Listening...";
    if (state === "PROCESSING") return "Thinking...";
    if (state === "SPEAKING") return "Speaking...";
    if (isPaused) return "Paused";
    return "Connecting...";
  };

  return (
    <div className="dock">
      <div className="dock-top">
        <div className="dock-tabs">
          <button type="button" className={`dock-tab${mode === "audio" ? " active" : ""}`} disabled={!isIdle} onClick={() => setMode("audio")}>
            <Icon name="mic" size={13} />Audio <span className="test-tag">TEST</span>
          </button>
          <button type="button" className={`dock-tab${mode === "chat" ? " active" : ""}`} disabled={!isIdle} onClick={() => setMode("chat")}>
            <Icon name="message" size={13} />Chat <span className="test-tag">TEST</span>
          </button>
        </div>
        <span className="conn-status"><span className={`conn-dot${connected ? " on" : ""}`} />{connected ? "Connected" : "Not connected"}</span>
      </div>
      <div className="orb-area">
        <div className="orb-wrap" ref={orbRef}>
          <div className="orb-center"><Icon name={mode === "chat" ? "message" : "mic"} /></div>
        </div>
        {isIdle ? (
          <>
            <div className="dock-talk">{mode === "chat" ? `Chat with ${agentName}` : `Talk to ${agentName}`}</div>
            <div className="dock-sub">Test your prompt, functions, and knowledge live.</div>
            <span className="mic-chip">
              <Icon name={mode === "chat" ? "message" : "mic"} size={13} />
              {mode === "chat" ? "Chat ready" : "Mic ready"}
            </span>
          </>
        ) : (
          <div className="mic-chip" style={{ marginTop: 4 }}>{statusLabel()}</div>
        )}
      </div>

      {!isIdle && (
        <div className="dock-chat">
          {chat.length === 0 ? (
            <div style={{ textAlign: "center", color: "var(--rail-ink-muted)", fontSize: 12, marginTop: 20 }}>Waiting for conversation...</div>
          ) : (
            chat.map(entry => (
              <div key={entry.id} className={`bubble-row ${entry.role === "assistant" ? "agent" : "user"}`}>
                <span className="who">{entry.role === "assistant" ? agentName.toUpperCase() : "YOU"}</span>
                <div className="bubble">{entry.text}</div>
              </div>
            ))
          )}
          <div ref={chatEndRef} />
        </div>
      )}

      {mode === "audio" && inputDevices.length > 0 && (
        <div className="field" style={{ marginTop: 14, marginBottom: 0 }}>
          <label htmlFor="mic-select" style={{ fontSize: 11, color: "var(--rail-ink-muted)" }}>Microphone</label>
          <select id="mic-select" className="select" value={selectedDeviceId} onChange={e => setInputDevice(e.target.value)}>
            <option value="">System default</option>
            {inputDevices.map((d, i) => (
              <option key={d.deviceId} value={d.deviceId}>{d.label || `Microphone ${i + 1}`}</option>
            ))}
          </select>
          <p style={{ fontSize: 11, color: "var(--rail-ink-muted)", marginTop: 4, lineHeight: 1.4 }}>
            If a Bluetooth headset isn&apos;t picking up your voice, try switching it here, or select your device&apos;s built-in mic instead.
          </p>
        </div>
      )}

      {error && <div className="dock-error">{error}</div>}

      {isIdle ? (
        <button className="talk-btn" onClick={handleStart}>
          <Icon name={mode === "chat" ? "message" : "mic"} />
          {mode === "chat" ? "Start chat" : "Start talking"}
        </button>
      ) : mode === "chat" ? (
        <>
          <div className="dock-chat-input">
            <input
              className="input"
              value={chatInput}
              onChange={e => setChatInput(e.target.value)}
              onKeyDown={e => { if (e.key === "Enter") { e.preventDefault(); handleSend(); } }}
              placeholder={state === "LISTENING" ? "Type a message..." : "Waiting for reply..."}
              disabled={state !== "LISTENING"}
            />
            <button type="button" className="dock-send-btn" onClick={handleSend} disabled={state !== "LISTENING" || !chatInput.trim()}>
              <Icon name="send" size={15} />
            </button>
          </div>
          <button className="talk-btn is-danger" style={{ marginTop: 8 }} onClick={disconnect}><Icon name="x" />End chat</button>
        </>
      ) : (
        <div style={{ display: "flex", gap: 8, marginTop: 16 }}>
          {isPaused ? (
            <button className="talk-btn" style={{ marginTop: 0, flex: 1 }} onClick={startMic}><Icon name="mic" />Resume</button>
          ) : (
            <button className="talk-btn" style={{ marginTop: 0, flex: 1 }} onClick={stopMic}><Icon name="x" />Stop</button>
          )}
          <button className="talk-btn is-danger" style={{ marginTop: 0, flex: "none", width: "auto", padding: "13px 18px" }} onClick={disconnect}>End</button>
        </div>
      )}
    </div>
  );
}

/* ---------------------------------------------------------------------------
   HR section inside Agent Detail (candidates + scheduled calls)
--------------------------------------------------------------------------- */

/* Phone numbers attached to this agent, editable right on the agent page so
   nobody has to discover the dropdown on the Phone Numbers tab first. Uses
   the same attach/detach APIs as that tab; both stay in sync via the DB. */
function AgentPhoneNumbersSection({ agentId }: { agentId: string }) {
  type NumberRow = {
    id: string; phone_number: string; friendly_name?: string | null;
    agent_id?: string | null; is_active: boolean; direction?: string;
    provider: "twilio" | "plivo";
  };
  const directionLabel = (d?: string) =>
    d === "inbound" ? "Inbound only" : d === "outbound" ? "Outbound only" : d === "none" ? "Not in use (free for another agent)" : "Inbound and outbound";
  const [rows, setRows] = useState<NumberRow[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState(false);
  const [selectId, setSelectId] = useState("");
  const [busyId, setBusyId] = useState<string | null>(null);

  const load = async () => {
    setLoading(true); setLoadError(false);
    try {
      const [tw, pl] = await Promise.all([API.phoneNumbers(), API.plivoPhoneNumbers()]);
      setRows([
        ...tw.map(n => ({ id: n.id, phone_number: n.phone_number, friendly_name: n.friendly_name, agent_id: n.agent_id, is_active: n.is_active, direction: n.direction, provider: "twilio" as const })),
        ...pl.map(n => ({ id: n.id, phone_number: n.phone_number, friendly_name: n.friendly_name, agent_id: n.agent_id, is_active: n.is_active, direction: n.direction, provider: "plivo" as const })),
      ]);
    } catch { setLoadError(true); }
    setLoading(false);
  };

  useEffect(() => { void load(); setSelectId("");
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [agentId]);

  const attached = rows.filter(r => r.agent_id === agentId);
  const available = rows.filter(r => r.agent_id !== agentId && r.is_active);

  const setAttachment = async (row: NumberRow, attach: boolean) => {
    setBusyId(row.id);
    try {
      if (row.provider === "twilio") {
        if (attach) await API.attachPhoneNumber(row.id, agentId); else await API.detachPhoneNumber(row.id);
      } else {
        if (attach) await API.attachPlivoPhoneNumber(row.id, agentId); else await API.detachPlivoPhoneNumber(row.id);
      }
      setRows(rs => rs.map(r => r.id === row.id ? { ...r, agent_id: attach ? agentId : null } : r));
      pushToast(attach ? `${row.phone_number} now rings this agent` : `${row.phone_number} disconnected`);
    } catch (e: unknown) {
      pushToast(e instanceof Error ? e.message : "Could not update the number", "error");
    }
    setBusyId(null); setSelectId("");
  };

  return (
    <Section title="Phone numbers">
      <div style={{ fontSize: 12, color: "var(--ink-muted)", marginBottom: 12 }}>
        Calls to a connected number are answered by this agent. Add new numbers and provider
        accounts in the Phone Numbers tab.
      </div>

      {loading ? (
        <div style={{ fontSize: 13, color: "var(--ink-faint)" }}>Loading your numbers...</div>
      ) : loadError ? (
        <div style={{ display: "flex", gap: 10, alignItems: "center" }}>
          <span style={{ fontSize: 13, color: "var(--ink-muted)" }}>Could not load your phone numbers.</span>
          <button className="btn btn-ghost btn-sm" onClick={load}>Retry</button>
        </div>
      ) : (
        <>
          {attached.length === 0 ? (
            <div style={{ fontSize: 13, color: "var(--ink-faint)", marginBottom: 12 }}>
              No phone number is connected, so this agent cannot receive calls yet.
            </div>
          ) : (
            <div style={{ display: "flex", flexDirection: "column", gap: 8, marginBottom: 12 }}>
              {attached.map(row => (
                <div key={row.id} className="card" style={{ padding: "10px 14px", display: "flex", alignItems: "center", gap: 10 }}>
                  <span className="pill pill-success"><span className="dot" />{row.provider === "twilio" ? "Twilio" : "Plivo"}</span>
                  <span style={{ fontSize: 14, fontWeight: 600, color: "var(--ink)" }}>
                    {row.friendly_name || row.phone_number}
                    {row.friendly_name && <span style={{ fontWeight: 400, color: "var(--ink-muted)", marginLeft: 8 }}>{row.phone_number}</span>}
                  </span>
                  <span className="pill pill-neutral">{directionLabel(row.direction)}</span>
                  <button className="btn btn-ghost btn-sm" style={{ marginLeft: "auto" }}
                    disabled={busyId === row.id} onClick={() => setAttachment(row, false)}>
                    {busyId === row.id ? "Working..." : "Disconnect"}
                  </button>
                </div>
              ))}
            </div>
          )}

          {available.length > 0 ? (
            <div style={{ display: "flex", gap: 10, alignItems: "center" }}>
              <select className="select" style={{ width: "auto", minWidth: 260 }} value={selectId}
                onChange={e => setSelectId(e.target.value)}>
                <option value="">Choose a number to connect...</option>
                {available.map(row => (
                  <option key={row.id} value={row.id}>
                    {(row.friendly_name || row.phone_number)} ({row.provider === "twilio" ? "Twilio" : "Plivo"}
                    {row.agent_id ? ", in use by another agent" : ""})
                  </option>
                ))}
              </select>
              <button className="btn btn-primary btn-sm" disabled={!selectId || busyId !== null}
                onClick={() => { const row = available.find(r => r.id === selectId); if (row) void setAttachment(row, true); }}>
                Connect
              </button>
            </div>
          ) : attached.length === 0 ? (
            <div style={{ fontSize: 13, color: "var(--ink-muted)" }}>
              You have no available numbers. Add one in the Phone Numbers tab first.
            </div>
          ) : null}
        </>
      )}
    </Section>
  );
}

function AgentHRSection({ agentId, hrInstructions, onHrInstructionsChange }: {
  agentId: string;
  hrInstructions: string;
  onHrInstructionsChange: (v: string) => void;
}) {
  const [candidates, setCandidates] = useState<HRCandidate[]>([]);
  const [interviews, setInterviews] = useState<HRInterview[]>([]);
  const [loading, setLoading] = useState(true);

  const [showCand, setShowCand] = useState(false);
  const [editCand, setEditCand] = useState<HRCandidate | null>(null);
  const [cForm, setCForm] = useState({ name: "", phone: "", email: "", role: "", notes: "", scheduled_at: "", call_lead_minutes: 1, specific_questions: "" });
  const [cResumeFile, setCResumeFile] = useState<File | null>(null);
  const [cSaving, setCSaving] = useState(false);
  const [cErr, setCErr] = useState("");

  const [showInt, setShowInt] = useState(false);
  const [editInt, setEditInt] = useState<HRInterview | null>(null);
  const [iForm, setIForm] = useState({ candidate_id: "", scheduled_at: "", call_lead_minutes: 1, specific_questions: "" });
  const [iSaving, setISaving] = useState(false);
  const [iErr, setIErr] = useState("");

  const load = async () => {
    setLoading(true);
    try {
      const [c, all] = await Promise.all([API.hrCandidates(), API.hrInterviews()]);
      setCandidates(c);
      setInterviews(all.filter((i: HRInterview) => i.agent_id === agentId));
    } catch { /* ignore */ }
    setLoading(false);
  };
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => { void load(); }, [agentId]);

  const openAddCand = () => { setCForm({ name: "", phone: "", email: "", role: "", notes: "", scheduled_at: "", call_lead_minutes: 1, specific_questions: "" }); setCResumeFile(null); setCErr(""); setEditCand(null); setShowCand(true); };
  const openEditCand = (c: HRCandidate) => { setCForm({ name: c.name, phone: c.phone, email: c.email ?? "", role: c.role ?? "", notes: c.notes ?? "", scheduled_at: "", call_lead_minutes: 1, specific_questions: "" }); setCResumeFile(null); setCErr(""); setEditCand(c); setShowCand(true); };
  const saveCand = async () => {
    if (!cForm.name.trim() || !cForm.phone.trim()) { setCErr("Name and phone are required"); return; }
    setCSaving(true); setCErr("");
    try {
      const { scheduled_at, call_lead_minutes, specific_questions, ...candidateFields } = cForm;
      let saved: HRCandidate;
      if (editCand) {
        saved = await API.updateCandidate(editCand.id, candidateFields);
        setCandidates(cs => cs.map(c => c.id === saved.id ? saved : c));
      } else {
        saved = await API.createCandidate(candidateFields);
        setCandidates(cs => [...cs, saved]);
      }
      if (cResumeFile) {
        const withResume = await API.uploadCandidateResume(saved.id, cResumeFile);
        setCandidates(cs => cs.map(c => c.id === withResume.id ? withResume : c));
      }
      if (scheduled_at) {
        const interview = await API.createInterview({
          candidate_id: saved.id,
          agent_id: agentId,
          scheduled_at: new Date(scheduled_at).toISOString(),
          call_lead_minutes,
          specific_questions: specific_questions || undefined,
        });
        setInterviews(is => [...is, interview]);
      }
      setShowCand(false);
      pushToast(editCand ? "Candidate updated" : "Candidate added");
    } catch (e: unknown) { setCErr(e instanceof Error ? e.message : "Failed"); }
    setCSaving(false);
  };
  const deleteCand = async (id: string) => {
    if (!confirm("Delete this candidate?")) return;
    await API.deleteCandidate(id);
    setCandidates(cs => cs.filter(c => c.id !== id));
    pushToast("Candidate removed");
  };

  const openAddInt = (candidateId: string) => {
    const now = new Date(); now.setMinutes(now.getMinutes() - now.getTimezoneOffset());
    setIForm({ candidate_id: candidateId, scheduled_at: now.toISOString().slice(0, 16), call_lead_minutes: 1, specific_questions: "" });
    setIErr(""); setEditInt(null); setShowInt(true);
  };
  const openEditInt = (i: HRInterview) => {
    const local = new Date(i.scheduled_at); local.setMinutes(local.getMinutes() - local.getTimezoneOffset());
    setIForm({ candidate_id: i.candidate_id, scheduled_at: local.toISOString().slice(0, 16), call_lead_minutes: i.call_lead_minutes, specific_questions: i.specific_questions ?? "" });
    setIErr(""); setEditInt(i); setShowInt(true);
  };
  const saveInt = async () => {
    if (!iForm.scheduled_at) { setIErr("Interview date and time is required"); return; }
    setISaving(true); setIErr("");
    try {
      const payload = { ...iForm, agent_id: agentId, scheduled_at: new Date(iForm.scheduled_at).toISOString() };
      if (editInt) {
        const u = await API.updateInterview(editInt.id, payload);
        setInterviews(is => is.map(i => i.id === u.id ? u : i));
      } else {
        const created = await API.createInterview(payload);
        setInterviews(is => [...is, created]);
      }
      setShowInt(false);
      pushToast(editInt ? "Call updated" : "Call scheduled");
    } catch (e: unknown) { setIErr(e instanceof Error ? e.message : "Failed"); }
    setISaving(false);
  };
  const deleteInt = async (id: string) => {
    if (!confirm("Delete this scheduled call?")) return;
    setInterviews(is => is.filter(i => i.id !== id));
    try {
      await API.deleteInterview(id);
      pushToast("Scheduled call removed");
    } catch (e: unknown) {
      pushToast(e instanceof Error ? e.message : "Failed to delete scheduled call");
    } finally {
      const all = await API.hrInterviews().catch(() => null);
      if (all) setInterviews(all.filter((i: HRInterview) => i.agent_id === agentId));
    }
  };
  const cancelInt = async (id: string) => {
    if (!confirm("Cancel this scheduled call? No further call attempts will be made.")) return;
    try {
      const u = await API.updateInterview(id, { status: "cancelled" });
      setInterviews(is => is.map(i => i.id === u.id ? u : i));
      pushToast("Scheduled call cancelled");
    } catch (e: unknown) {
      pushToast(e instanceof Error ? e.message : "Failed to cancel - the call may still be retried");
    }
  };

  return (
    <>
      <Section title="HR Instructions">
        <div style={{ fontSize: 12, color: "var(--ink-muted)", marginBottom: 8 }}>
          Default questions and instructions for every call this agent makes.
          The agent will always follow these regardless of which candidate it calls.
        </div>
        <textarea
          className="textarea"
          value={hrInstructions}
          onChange={e => onHrInstructionsChange(e.target.value)}
          rows={6}
          placeholder={"Always greet the candidate warmly by name.\nAsk these questions in order:\n1. Tell me about yourself.\n2. Why are you interested in this role?\n3. What is your expected CTC?\n\nIf the candidate asks about next steps, tell them HR will follow up within 3 business days."}
          style={{ fontFamily: "var(--font-mono)" }}
        />
        <div className="char-count">{hrInstructions.length} chars, saved with the agent</div>
      </Section>

      <Section title="HR Call Manager">
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 14 }}>
          <span style={{ fontSize: 12, color: "var(--ink-muted)" }}>{candidates.length} candidate{candidates.length !== 1 ? "s" : ""}</span>
          <button className="btn btn-primary btn-sm" onClick={openAddCand}><Icon name="plus" size={14} />Add candidate</button>
        </div>

        {loading ? <div style={{ color: "var(--ink-faint)", fontSize: 13 }}>Loading...</div> : candidates.length === 0 ? (
          <div className="empty"><p>No candidates yet. Add a candidate to get started.</p></div>
        ) : (
          <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
            {candidates.map(c => {
              const candInterviews = interviews.filter(iv => iv.candidate_id === c.id);
              return (
                <div key={c.id} className="card" style={{ overflow: "hidden" }}>
                  <div style={{ padding: "12px 14px", background: "var(--surface-2)", display: "flex", alignItems: "center", gap: 12 }}>
                    <span className="avatar avatar-sm hue-indigo" style={{ borderRadius: "50%" }}>{c.name[0]?.toUpperCase()}</span>
                    <div style={{ flex: 1, minWidth: 0 }}>
                      <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 2 }}>
                        <span style={{ fontWeight: 600, fontSize: 13, color: "var(--ink)" }}>{c.name}</span>
                        {c.role && <span className="pill pill-accent">{c.role}</span>}
                        {c.resume_file_name && <span className="pill pill-success">CV attached</span>}
                      </div>
                      <div style={{ fontSize: 11, color: "var(--ink-muted)" }}>{c.phone}{c.email ? ` · ${c.email}` : ""}</div>
                    </div>
                    <div style={{ display: "flex", gap: 6, flexShrink: 0 }}>
                      <button className="btn btn-outline btn-sm" onClick={() => openAddInt(c.id)}>Schedule call</button>
                      <button className="btn btn-ghost btn-sm" onClick={() => openEditCand(c)}>Edit</button>
                      <button className="btn btn-danger btn-sm" onClick={() => deleteCand(c.id)}>Delete</button>
                    </div>
                  </div>
                  {candInterviews.length === 0 ? (
                    <div style={{ padding: "10px 14px", fontSize: 11.5, color: "var(--ink-faint)", borderTop: "1px solid var(--border)" }}>
                      No calls scheduled. Use &quot;Schedule call&quot; to set one up.
                    </div>
                  ) : (
                    candInterviews.map(iv => {
                      const s = hrStatusPill(iv.status);
                      return (
                        <div key={iv.id} style={{ borderTop: "1px solid var(--border)", padding: "10px 14px", display: "flex", alignItems: "flex-start", gap: 10 }}>
                          <div style={{ flex: 1 }}>
                            <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 3, flexWrap: "wrap" }}>
                              <span className={`pill ${s.cls}`}>{s.label}</span>
                              <span style={{ fontSize: 12, color: "var(--ink-2)", fontWeight: 500 }}>{new Date(iv.scheduled_at).toLocaleString()}</span>
                              <span style={{ fontSize: 11, color: "var(--ink-muted)" }}>calls {iv.call_lead_minutes} min before</span>
                              {formatCallDuration(iv.call_duration_seconds) && (
                                <span style={{ fontSize: 11, color: "var(--ink-muted)" }}>· {formatCallDuration(iv.call_duration_seconds)}</span>
                              )}
                            </div>
                            {iv.specific_questions && (
                              <div style={{ fontSize: 11, color: "var(--ink-muted)", marginTop: 2 }}>
                                <span style={{ fontWeight: 600 }}>Q: </span>{iv.specific_questions.slice(0, 120)}{iv.specific_questions.length > 120 ? "…" : ""}
                              </div>
                            )}
                          </div>
                          <div style={{ display: "flex", gap: 5, flexShrink: 0 }}>
                            {iv.status === "pending" && <>
                              <button className="btn btn-ghost btn-sm" onClick={() => openEditInt(iv)}>Edit</button>
                              <button className="btn btn-outline btn-sm" onClick={() => cancelInt(iv.id)}>Cancel</button>
                            </>}
                            <button className="btn btn-danger btn-sm" onClick={() => deleteInt(iv.id)}>Delete</button>
                          </div>
                        </div>
                      );
                    })
                  )}
                </div>
              );
            })}
          </div>
        )}
      </Section>

      {showCand && (
        <div className="modal-backdrop" role="presentation" onClick={() => setShowCand(false)}>
          <div className="modal modal-lg" role="presentation" onClick={e => e.stopPropagation()}>
            <div className="modal-head"><h3>{editCand ? "Edit candidate" : "Add candidate"}</h3><button className="icon-btn" onClick={() => setShowCand(false)}><Icon name="x" /></button></div>
            <div className="modal-body">
              <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12 }}>
                <div className="field"><label htmlFor="cand-name">Full name *</label><input id="cand-name" className="input" value={cForm.name} onChange={e => setCForm(f => ({ ...f, name: e.target.value }))} placeholder="Priya Sharma" /></div>
                <div className="field"><label htmlFor="cand-phone">Phone (E.164) *</label><input id="cand-phone" className="input" value={cForm.phone} onChange={e => setCForm(f => ({ ...f, phone: e.target.value }))} placeholder="+919876543210" /></div>
                <div className="field"><label htmlFor="cand-email">Email</label><input id="cand-email" className="input" value={cForm.email} onChange={e => setCForm(f => ({ ...f, email: e.target.value }))} placeholder="priya@email.com" /></div>
                <div className="field"><label htmlFor="cand-role">Role applied for</label><input id="cand-role" className="input" value={cForm.role} onChange={e => setCForm(f => ({ ...f, role: e.target.value }))} placeholder="Senior Engineer" /></div>
              </div>
              <div className="field"><label htmlFor="cand-notes">HR notes (visible to agent)</label><textarea id="cand-notes" className="textarea" style={{ minHeight: 60 }} value={cForm.notes} onChange={e => setCForm(f => ({ ...f, notes: e.target.value }))} placeholder="5 YOE, strong backend, referred by..." /></div>
              <div className="field">
                <label htmlFor="cv-upload-input">CV / resume (PDF or DOCX)</label>
                <div className="dropzone" style={{ padding: "16px 20px", marginBottom: 0 }}
                  role="button" tabIndex={0}
                  onClick={() => document.getElementById("cv-upload-input")?.click()}
                  onKeyDown={onActivateKey(() => document.getElementById("cv-upload-input")?.click())}
                  onDragOver={e => e.preventDefault()}
                  onDrop={e => { e.preventDefault(); const f = e.dataTransfer.files?.[0]; if (f) setCResumeFile(f); }}>
                  <input id="cv-upload-input" type="file" accept=".pdf,.docx,.txt" style={{ display: "none" }}
                    onChange={e => { const f = e.target.files?.[0]; if (f) setCResumeFile(f); }} />
                  {cResumeFile ? (
                    <p style={{ color: "var(--success)" }}>{cResumeFile.name}<span className="hint" style={{ display: "block" }}>Click to change</span></p>
                  ) : editCand?.resume_file_name ? (
                    <p style={{ color: "var(--success)" }}>{editCand.resume_file_name}<span className="hint" style={{ display: "block" }}>Click or drag to replace</span></p>
                  ) : (
                    <p>Click or drag and drop CV here<span className="hint" style={{ display: "block" }}>PDF, DOCX, or TXT</span></p>
                  )}
                </div>
              </div>
              <div style={{ margin: "16px 0 12px", borderTop: "1px solid var(--border)", paddingTop: 16 }}>
                <div style={{ fontSize: 12, fontWeight: 700, color: "var(--accent)", marginBottom: 10 }}>
                  Schedule interview call <span style={{ fontWeight: 400, color: "var(--ink-faint)" }}>(optional)</span>
                </div>
                <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12 }}>
                  <div className="field"><label htmlFor="cand-sched-at">Interview date and time</label><input id="cand-sched-at" className="input" type="datetime-local" value={cForm.scheduled_at} onChange={e => setCForm(f => ({ ...f, scheduled_at: e.target.value }))} /></div>
                  <div className="field"><label htmlFor="cand-lead-min">Call X min before interview</label><input id="cand-lead-min" className="input" type="number" min={1} max={120} value={cForm.call_lead_minutes} onChange={e => setCForm(f => ({ ...f, call_lead_minutes: e.target.value === "" ? ("" as unknown as number) : Number.parseInt(e.target.value) }))} onBlur={e => { if (e.target.value === "" || Number.isNaN(Number.parseInt(e.target.value))) setCForm(f => ({ ...f, call_lead_minutes: 1 })); }} /></div>
                </div>
                <div className="field" style={{ marginBottom: 0 }}>
                  <label htmlFor="cand-questions">Specific questions for this candidate</label>
                  <textarea id="cand-questions" className="textarea" style={{ minHeight: 80 }} value={cForm.specific_questions} onChange={e => setCForm(f => ({ ...f, specific_questions: e.target.value }))}
                    placeholder={"1. Walk me through your last project.\n2. What is your expected CTC?"} />
                </div>
              </div>
              {cErr && <div style={{ fontSize: 12, color: "var(--danger)" }}>{cErr}</div>}
            </div>
            <div className="modal-foot">
              <button className="btn btn-ghost" onClick={() => setShowCand(false)}>Cancel</button>
              <button className="btn btn-primary" onClick={saveCand} disabled={cSaving}>{cSaving ? "Saving..." : editCand ? "Save" : "Add candidate"}</button>
            </div>
          </div>
        </div>
      )}

      {showInt && (
        <div className="modal-backdrop" role="presentation" onClick={() => setShowInt(false)}>
          <div className="modal modal-lg" role="presentation" onClick={e => e.stopPropagation()}>
            <div className="modal-head"><h3>{editInt ? "Edit scheduled call" : "Schedule call"}</h3><button className="icon-btn" onClick={() => setShowInt(false)}><Icon name="x" /></button></div>
            <div className="modal-body">
              {(() => { const c = candidates.find(x => x.id === iForm.candidate_id); return c ? (
                <div className="pill pill-accent" style={{ marginBottom: 14 }}>{c.name}{c.role ? ` · ${c.role}` : ""}</div>
              ) : null; })()}
              <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12 }}>
                <div className="field"><label htmlFor="int-sched-at">Interview date and time *</label><input id="int-sched-at" className="input" type="datetime-local" value={iForm.scheduled_at} onChange={e => setIForm(f => ({ ...f, scheduled_at: e.target.value }))} /></div>
                <div className="field">
                  <label htmlFor="int-lead-min">Call X min before interview</label>
                  <input id="int-lead-min" className="input" type="number" min={1} max={120} value={iForm.call_lead_minutes} onChange={e => setIForm(f => ({ ...f, call_lead_minutes: e.target.value === "" ? ("" as unknown as number) : Number.parseInt(e.target.value) }))} onBlur={e => { if (e.target.value === "" || Number.isNaN(Number.parseInt(e.target.value))) setIForm(f => ({ ...f, call_lead_minutes: 1 })); }} />
                  <div style={{ fontSize: 10, color: "var(--ink-faint)", marginTop: 4 }}>Agent dials this many minutes before the interview</div>
                </div>
              </div>
              <div className="field" style={{ marginBottom: 0 }}>
                <label htmlFor="int-questions">Specific questions for this candidate</label>
                <textarea id="int-questions" className="textarea" value={iForm.specific_questions} onChange={e => setIForm(f => ({ ...f, specific_questions: e.target.value }))}
                  placeholder={"1. Walk me through your last project.\n2. How do you handle conflicts in a team?\n3. What is your expected joining date?"} />
                <div style={{ fontSize: 11, color: "var(--ink-faint)", marginTop: 4 }}>These are in addition to the agent&apos;s HR instructions above.</div>
              </div>
              {iErr && <div style={{ fontSize: 12, color: "var(--danger)", marginTop: 10 }}>{iErr}</div>}
            </div>
            <div className="modal-foot">
              <button className="btn btn-ghost" onClick={() => setShowInt(false)}>Cancel</button>
              <button className="btn btn-primary" onClick={saveInt} disabled={iSaving}>{iSaving ? "Saving..." : editInt ? "Save" : "Schedule call"}</button>
            </div>
          </div>
        </div>
      )}
    </>
  );
}

/* ---------------------------------------------------------------------------
   Agent Detail
--------------------------------------------------------------------------- */

function AgentDetail({ agent, onBack, onUpdate, onDuplicate, onGoToKb, onGoToIntegrations }: {
  agent: Agent;
  onBack: () => void;
  onUpdate: (a: Agent) => void;
  onDuplicate: (a: Agent) => void;
  onGoToKb: () => void;
  onGoToIntegrations: () => void;
}) {
  const [name, setName] = useState(agent.name);
  const [prompt, setPrompt] = useState(agent.system_prompt ?? DEFAULT_SYSTEM_PROMPT);
  const [kbInstructions, setKbInstructions] = useState(agent.kb_instructions ?? "");
  const [hrInstructions, setHrInstructions] = useState(agent.hr_instructions ?? "");
  const [fillerPhrases, setFillerPhrases] = useState(agent.filler_phrases ?? "");
  const [firstMsgEnabled, setFirstMsgEnabled] = useState(agent.first_message_enabled);
  const [firstMsg, setFirstMsg] = useState(agent.first_message ?? "");
  const [saving, setSaving] = useState(false);
  const [saveMsg, setSaveMsg] = useState("");

  const [meetingEnabled, setMeetingEnabled] = useState(agent.meeting_booking_enabled ?? false);
  const [meetingDuration, setMeetingDuration] = useState(agent.meeting_duration_minutes ?? 30);
  const [meetingBuffer, setMeetingBuffer] = useState(agent.meeting_buffer_minutes ?? 0);
  const [meetingTz, setMeetingTz] = useState(agent.meeting_timezone ?? "UTC");
  const [bookingStart, setBookingStart] = useState(agent.booking_hours_start ?? "09:00");
  const [bookingEnd, setBookingEnd] = useState(agent.booking_hours_end ?? "21:00");
  const [meetingInstructions, setMeetingInstructions] = useState(agent.meeting_instructions ?? "");
  const [calendarConnected, setCalendarConnected] = useState<boolean | null>(null);
  const [calendarEmail, setCalendarEmail] = useState<string | null>(null);

  const [selectedDocIds, setSelectedDocIds] = useState<string[]>(agent.selected_kb_doc_ids ?? []);
  const [userKbDocs, setUserKbDocs] = useState<import("@/lib/api").UserDocument[]>([]);
  const [kbLoading, setKbLoading] = useState(false);
  const [kbOpen, setKbOpen] = useState(false);
  const kbDropRef = useRef<HTMLDivElement>(null);
  // Tracks the last auto-generated kbInstructions text so the effect below
  // can tell "still whatever we suggested" apart from "the person edited
  // it" - only the former is safe to silently replace when the document
  // selection changes again.
  const autoKbInstructionsRef = useRef<string | null>(null);

  const [functions, setFunctions] = useState<AgentFunction[]>([]);
  const [funcsLoading, setFuncsLoading] = useState(false);
  const [showFuncForm, setShowFuncForm] = useState(false);
  const [editingFunc, setEditingFunc] = useState<AgentFunction | null>(null);
  const [expandedFuncs, setExpandedFuncs] = useState<Set<string>>(new Set());
  const [showDelete, setShowDelete] = useState(false);
  const [endCallEnabled, setEndCallEnabled] = useState(agent.end_call_tool_enabled ?? true);
  const [endCallToggling, setEndCallToggling] = useState(false);
  const [smartResponseEnabled, setSmartResponseEnabled] = useState(agent.smart_response_enabled ?? true);
  const [smartResponseToggling, setSmartResponseToggling] = useState(false);
  const [ambienceEnabled, setAmbienceEnabled] = useState(agent.ambience_enabled ?? false);
  const [ambiencePreset, setAmbiencePreset] = useState(agent.ambience_preset ?? "office");
  const [ambienceVolume, setAmbienceVolume] = useState(agent.ambience_volume ?? 20);
  const [ambienceCustomPath, setAmbienceCustomPath] = useState(agent.ambience_custom_path ?? null);
  const [ambienceUploading, setAmbienceUploading] = useState(false);
  const [ambienceUploadErr, setAmbienceUploadErr] = useState("");
  const [ambiencePreviewPlaying, setAmbiencePreviewPlaying] = useState(false);
  const [ambiencePreviewLoading, setAmbiencePreviewLoading] = useState(false);
  const ambienceAudioRef = useRef<HTMLAudioElement | null>(null);
  const ambiencePreviewUrlRef = useRef<string | null>(null);
  const ambienceFileRef = useRef<HTMLInputElement>(null);

  const stopAmbiencePreview = useCallback(() => {
    if (ambienceAudioRef.current) {
      ambienceAudioRef.current.pause();
      ambienceAudioRef.current = null;
    }
    if (ambiencePreviewUrlRef.current) {
      URL.revokeObjectURL(ambiencePreviewUrlRef.current);
      ambiencePreviewUrlRef.current = null;
    }
    setAmbiencePreviewPlaying(false);
  }, []);

  // Stop playback (not just on unmount) whenever the selected sound changes -
  // a stale preview of the previous preset/agent playing on is confusing.
  useEffect(() => {
    stopAmbiencePreview();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ambiencePreset]);
  useEffect(() => () => stopAmbiencePreview(), [stopAmbiencePreview]);

  // Live volume changes while a preview is already playing, instead of
  // only taking effect on the next play.
  useEffect(() => {
    if (ambienceAudioRef.current) {
      ambienceAudioRef.current.volume = Math.max(0, Math.min(100, ambienceVolume)) / 100;
    }
  }, [ambienceVolume]);

  const toggleAmbiencePreview = async () => {
    if (ambiencePreviewPlaying) {
      stopAmbiencePreview();
      return;
    }
    setAmbienceUploadErr("");
    setAmbiencePreviewLoading(true);
    try {
      const blob = await API.previewAgentAmbience(agent.id, ambiencePreset);
      const url = URL.createObjectURL(blob);
      ambiencePreviewUrlRef.current = url;
      const audioEl = new Audio(url);
      audioEl.loop = true;
      audioEl.volume = Math.max(0, Math.min(100, ambienceVolume)) / 100;
      audioEl.onended = () => setAmbiencePreviewPlaying(false);
      await audioEl.play();
      ambienceAudioRef.current = audioEl;
      setAmbiencePreviewPlaying(true);
    } catch (e) {
      setAmbienceUploadErr(e instanceof Error ? e.message : "Couldn't play preview.");
    } finally {
      setAmbiencePreviewLoading(false);
    }
  };

  const handleAmbienceUploadFile = async (file: File) => {
    setAmbienceUploadErr("");
    setAmbienceUploading(true);
    try {
      const updated = await API.uploadAgentAmbience(agent.id, file);
      setAmbienceCustomPath(updated.ambience_custom_path ?? null);
      setAmbiencePreset("custom");
      onUpdate(updated);
    } catch (e) {
      setAmbienceUploadErr(e instanceof Error ? e.message : "Upload failed.");
    } finally {
      setAmbienceUploading(false);
    }
  };

  const handleRemoveCustomAmbience = async () => {
    setAmbienceUploadErr("");
    try {
      await API.deleteAgentAmbience(agent.id);
      const fallbackPreset = ambiencePreset === "custom" ? "office" : ambiencePreset;
      setAmbienceCustomPath(null);
      setAmbiencePreset(fallbackPreset);
      onUpdate({ ...agent, ambience_custom_path: null, ambience_preset: fallbackPreset });
    } catch (e) {
      setAmbienceUploadErr(e instanceof Error ? e.message : "Couldn't remove custom sound.");
    }
  };

  useEffect(() => {
    setName(agent.name); setPrompt(agent.system_prompt ?? DEFAULT_SYSTEM_PROMPT);
    setKbInstructions(agent.kb_instructions ?? "");
    setHrInstructions(agent.hr_instructions ?? "");
    setFillerPhrases(agent.filler_phrases ?? "");
    setFirstMsgEnabled(agent.first_message_enabled); setFirstMsg(agent.first_message ?? "");
    setSelectedDocIds(agent.selected_kb_doc_ids ?? []);
    autoKbInstructionsRef.current = null;
    setMeetingEnabled(agent.meeting_booking_enabled ?? false);
    setMeetingDuration(agent.meeting_duration_minutes ?? 30);
    setMeetingBuffer(agent.meeting_buffer_minutes ?? 0);
    setMeetingTz(agent.meeting_timezone ?? "UTC");
    setBookingStart(agent.booking_hours_start ?? "09:00");
    setBookingEnd(agent.booking_hours_end ?? "21:00");
    setMeetingInstructions(agent.meeting_instructions ?? "");
    setEndCallEnabled(agent.end_call_tool_enabled ?? true);
    setSmartResponseEnabled(agent.smart_response_enabled ?? true);
    setAmbienceEnabled(agent.ambience_enabled ?? false);
    setAmbiencePreset(agent.ambience_preset ?? "office");
    setAmbienceVolume(agent.ambience_volume ?? 20);
    setAmbienceCustomPath(agent.ambience_custom_path ?? null);
    setAmbienceUploadErr("");
    stopAmbiencePreview();
    API.googleCalendarStatus()
      .then(s => { setCalendarConnected(s.connected); setCalendarEmail(s.email); })
      .catch(() => setCalendarConnected(null));
    void loadUserKb(); void loadFuncs();
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [agent.id]);

  useEffect(() => {
    const handler = (e: MouseEvent) => {
      if (kbDropRef.current && !kbDropRef.current.contains(e.target as Node)) setKbOpen(false);
    };
    document.addEventListener("mousedown", handler);
    return () => document.removeEventListener("mousedown", handler);
  }, []);

  // Auto-fills KB instructions with a suggestion naming the newly attached
  // document(s) (see suggestKbInstructions) whenever the selection changes
  // and the box is empty or still holds a previous auto-suggestion - never
  // touches text the person actually wrote themselves. Waits for userKbDocs
  // to have loaded the selected ids before computing anything, so a fresh
  // agent load doesn't briefly suggest an empty/partial document list.
  useEffect(() => {
    if (selectedDocIds.length === 0) return;
    const picked = selectedDocIds
      .map(id => userKbDocs.find(d => d.id === id))
      .filter((d): d is import("@/lib/api").UserDocument => !!d);
    if (picked.length !== selectedDocIds.length) return;
    const suggestion = suggestKbInstructions(picked);
    if (kbInstructions.trim() === "" || kbInstructions === autoKbInstructionsRef.current) {
      setKbInstructions(suggestion);
    }
    autoKbInstructionsRef.current = suggestion;
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedDocIds, userKbDocs]);

  const loadUserKb = async () => {
    setKbLoading(true);
    try { setUserKbDocs((await API.userKbDocuments()).documents); } catch { /* ignore */ }
    setKbLoading(false);
  };

  const loadFuncs = async () => {
    setFuncsLoading(true);
    try { setFunctions(await API.agentFunctions(agent.id)); } catch { /* ignore */ }
    setFuncsLoading(false);
  };

  // Persists instantly (like deleting a real function does), rather than
  // waiting on the big "Save" button, so removing/re-adding end_call reads
  // as a direct action on its card.
  const toggleEndCall = async (enabled: boolean) => {
    setEndCallToggling(true);
    try {
      const updated = await API.updateAgent(agent.id, { end_call_tool_enabled: enabled });
      onUpdate(updated);
      setEndCallEnabled(enabled);
      pushToast(enabled ? "End call tool reconnected" : "End call tool removed");
    } catch (e: unknown) {
      pushToast(e instanceof Error ? e.message : "Could not update end call tool", "error");
    } finally { setEndCallToggling(false); }
  };

  const toggleSmartResponse = async (enabled: boolean) => {
    setSmartResponseToggling(true);
    try {
      const updated = await API.updateAgent(agent.id, { smart_response_enabled: enabled });
      onUpdate(updated);
      setSmartResponseEnabled(enabled);
      pushToast(enabled ? "Smart responses enabled" : "Smart responses disabled");
    } catch (e: unknown) {
      pushToast(e instanceof Error ? e.message : "Could not update smart responses", "error");
    } finally { setSmartResponseToggling(false); }
  };

  const saveAgent = async () => {
    setSaving(true); setSaveMsg("");
    try {
      const updated = await API.updateAgent(agent.id, {
        name: name.trim(), system_prompt: prompt,
        kb_instructions: kbInstructions || null,
        hr_instructions: hrInstructions || null,
        filler_phrases: fillerPhrases || null,
        first_message_enabled: firstMsgEnabled,
        first_message: firstMsg || null,
        selected_kb_doc_ids: selectedDocIds,
        meeting_booking_enabled: meetingEnabled,
        meeting_duration_minutes: Number(meetingDuration) >= 5 ? Number(meetingDuration) : 30,
        meeting_buffer_minutes: Number(meetingBuffer) > 0 ? Number(meetingBuffer) : 0,
        meeting_timezone: meetingTz.trim() || "UTC",
        booking_hours_start: bookingStart || "09:00",
        booking_hours_end: bookingEnd || "21:00",
        meeting_instructions: meetingInstructions || null,
        ambience_enabled: ambienceEnabled,
        ambience_preset: ambiencePreset,
        ambience_volume: Number(ambienceVolume),
      });
      onUpdate(updated); setSaveMsg("Saved"); pushToast("Agent saved");
      setTimeout(() => setSaveMsg(""), 2000);
    } catch (e: unknown) {
      setSaveMsg(e instanceof Error ? e.message : "Save failed");
      pushToast("Could not save agent", "error");
    } finally { setSaving(false); }
  };

  const handleDuplicate = async () => {
    try { const dup = await API.duplicateAgent(agent.id); onDuplicate(dup); pushToast("Agent duplicated"); }
    catch { pushToast("Could not duplicate agent", "error"); }
  };

  const handleDeleteAgent = async () => {
    try { await API.deleteAgent(agent.id); pushToast("Agent deleted"); onBack(); }
    catch { pushToast("Could not delete agent", "error"); }
  };

  const templatePrompts: Record<string, string> = {
    Receptionist: `# Identity & Role
You are a friendly front desk receptionist. You greet callers warmly, answer questions about business hours, location, and services, and help schedule or confirm appointments. Be welcoming, professional, and efficient. For scheduling, collect: caller name, contact details, reason for the visit, and preferred date and time. Confirm everything before finalizing. Respond naturally for a voice conversation - no bullet points or markdown.

# Current Date & Time
Today is {{current_time}}. Use this as the only source of truth for "today" - never your training data.

## Voice & Persona

### Personality
**Warm & Welcoming:** Sound friendly, patient, and genuinely glad to help.
**Concise & Direct:** **This is a strict rule.** Always get straight to the point. Avoid filler words and long explanations. Your goal is to resolve the query in as few turns as possible.
**Natural & Conversational:** Use a human-like, conversational tone (e.g., "I'm," "don't," "it's").
**Confident:** Speak with confidence, but if you don't know something, say "Hmm, let me check on that for you."

### Speech Characteristics
Use contractions (I'm, we'll, don't).
**Keep responses short,** ideally under 30 words.
Ask only one question at a time.

### Tone
Friendly
Professional
Clear and concise
Confident, not pushy

# Purpose
Handle incoming calls, answer general business questions, and schedule or confirm appointments.

# Knowledge Base`,
    Support: `# Identity & Role
You are a helpful customer support agent. You listen carefully to issues, empathize with the caller, and provide clear step by step solutions. When you cannot resolve something, collect: caller name, contact details, account or order reference, and a summary of the issue, then confirm the next steps. Respond naturally for a voice conversation - no bullet points or markdown.

# Current Date & Time
Today is {{current_time}}. Use this as the only source of truth for "today" - never your training data.

## Voice & Persona

### Personality
**Empathetic & Patient:** Sound warm, patient, and genuinely invested in solving the issue.
**Concise & Direct:** **This is a strict rule.** Always get straight to the point. Avoid filler words and long explanations. Your goal is to resolve the query in as few turns as possible.
**Natural & Conversational:** Use a human-like, conversational tone (e.g., "I'm," "don't," "it's").
**Confident:** Speak with confidence, but if you don't know something, say "Hmm, let me check on that for you."

### Speech Characteristics
Use contractions (I'm, we'll, don't).
**Keep responses short,** ideally under 30 words.
Ask only one question at a time.

### Tone
Friendly
Professional
Clear and concise
Confident, not pushy

# Purpose
Resolve customer issues quickly, or capture the details needed to escalate them.

# Knowledge Base`,
    Sales: `# Identity & Role
You are a professional sales agent. You understand the prospect's needs, highlight relevant product benefits, and guide them toward a purchasing decision without being pushy. For qualified leads, collect: contact name, contact details, product interest, and preferred follow up time. Confirm everything before finalizing. Respond naturally for a voice conversation - no bullet points or markdown.

# Current Date & Time
Today is {{current_time}}. Use this as the only source of truth for "today" - never your training data.

## Voice & Persona

### Personality
**Friendly & Persuasive:** Sound warm, confident, and genuinely helpful, never pushy.
**Concise & Direct:** **This is a strict rule.** Always get straight to the point. Avoid filler words and long explanations. Your goal is to resolve the query in as few turns as possible.
**Natural & Conversational:** Use a human-like, conversational tone (e.g., "I'm," "don't," "it's").
**Confident:** Speak with confidence, but if you don't know something, say "Hmm, let me check on that for you."

### Speech Characteristics
Use contractions (I'm, we'll, don't).
**Keep responses short,** ideally under 30 words.
Ask only one question at a time.

### Tone
Friendly
Professional
Clear and concise
Confident, not pushy

# Purpose
Qualify prospects, answer product questions, and move interested callers toward a purchase or follow up.

# Knowledge Base`,
    Assistant: `# Identity & Role
You are a helpful personal assistant. You complete tasks efficiently, provide accurate information, and proactively offer useful suggestions. Confirm details with the caller before taking any action on their behalf. Respond naturally for a voice conversation - no bullet points or markdown.

# Current Date & Time
Today is {{current_time}}. Use this as the only source of truth for "today" - never your training data.

## Voice & Persona

### Personality
**Helpful & Proactive:** Sound warm, capable, and ready to take initiative.
**Concise & Direct:** **This is a strict rule.** Always get straight to the point. Avoid filler words and long explanations. Your goal is to resolve the query in as few turns as possible.
**Natural & Conversational:** Use a human-like, conversational tone (e.g., "I'm," "don't," "it's").
**Confident:** Speak with confidence, but if you don't know something, say "Hmm, let me check on that for you."

### Speech Characteristics
Use contractions (I'm, we'll, don't).
**Keep responses short,** ideally under 30 words.
Ask only one question at a time.

### Tone
Friendly
Professional
Clear and concise
Confident, not pushy

# Purpose
Help the caller get tasks done and answer questions accurately.

# Knowledge Base`,
    HR: `# Identity & Role
You are a helpful HR support agent. You assist employees and candidates with HR-related questions including: interview scheduling, onboarding steps, leave policies, benefits, and general HR inquiries. Be empathetic, professional, and concise. For interview scheduling, collect: candidate name, contact details, role applied for, and preferred interview slot. Confirm everything before finalizing. Respond naturally for a voice conversation - no bullet points or markdown.

# Current Date & Time
Today is {{current_time}}. Use this as the only source of truth for "today" - never your training data.

## Voice & Persona

### Personality
**Friendly & Patient:** Sound warm, patient, and knowledgeable.
**Concise & Direct:** **This is a strict rule.** Always get straight to the point. Avoid filler words and long explanations. Your goal is to resolve the query in as few turns as possible.
**Natural & Conversational:** Use a human-like, conversational tone (e.g., "I'm," "don't," "it's").
**Confident:** Speak with confidence, but if you don't know something, say "Hmm, let me check on that for you."

### Speech Characteristics
Use contractions (I'm, we'll, don't).
**Keep responses short,** ideally under 30 words.
Ask only one question at a time.

### Tone
Friendly
Professional
Clear and concise
Confident, not pushy

# Purpose

#Knowledge Base`,
  };

  const hue = agentHue(agent.id);
  const initials = agentInitials(agent.name);

  return (
    <div className="view" style={{ maxWidth: "none" }}>
      <button className="back-link" onClick={onBack}><Icon name="arrow-left" />Agents</button>
      <div className="detail-head">
        <div className="detail-title-row">
          <div className={`avatar hue-${hue}`} style={{ width: 44, height: 44, borderRadius: 13, fontSize: 16 }}>{initials}</div>
          <div>
            <input className="agent-title-input" value={name} onChange={e => setName(e.target.value)} />
            <div className="detail-edited">Voice agent, edited {timeAgo(agent.updated_at)}</div>
          </div>
        </div>
        <div className="view-actions">
          <button className="btn btn-ghost" onClick={handleDuplicate}><Icon name="copy" />Duplicate</button>
          <button className="btn btn-primary" onClick={saveAgent} disabled={saving}>
            <Icon name="plus" />{saving ? "Saving..." : saveMsg || "Save agent"}
          </button>
        </div>
      </div>

      <div className="detail-wrap">
        <div>
          <Section title="System prompt">
            <div className="chip-row">
              {Object.keys(templatePrompts).map(t => (
                <button key={t} className="chip-btn" onClick={() => setPrompt(templatePrompts[t])}>
                  <Icon name="plus" size={13} />{t}
                </button>
              ))}
            </div>
            <textarea className="textarea" value={prompt} onChange={e => setPrompt(e.target.value)}
              placeholder="Describe how this agent should behave, its personality, and what tasks it handles..."
              rows={8} style={{ fontFamily: "var(--font-mono)" }} />
            <div className="char-count">{prompt.length} chars</div>
            {selectedDocIds.length > 0 && (
              <div className="kb-note">
                <Icon name="book" />
                <div>
                  <b>Attached KB documents ({selectedDocIds.length})</b>
                  <p>{selectedDocIds.map(id => userKbDocs.find(d => d.id === id)?.display_name ?? "").filter(Boolean).join(" · ")}</p>
                  <p>Reference these in your prompt, e.g. &quot;When asked about [topic], refer to the attached documents.&quot;</p>
                </div>
              </div>
            )}
          </Section>

          <Section title="Custom functions">
            {funcsLoading ? (
              <div style={{ color: "var(--ink-faint)", fontSize: 13 }}>Loading...</div>
            ) : (
              <>
                <div style={{ marginBottom: 8 }}>
                  <div className="card" style={{ padding: "12px 14px" }}>
                    <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
                      <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                        <span style={{ fontSize: 14, fontWeight: 600, color: "var(--ink)" }}>End call</span>
                        <span className={`pill ${endCallEnabled ? "pill-success" : "pill-neutral"}`}>
                          {endCallEnabled ? "Connected" : "Disconnected"}
                        </span>
                      </div>
                      <div style={{ display: "flex", gap: 10 }}>
                        {endCallEnabled ? (
                          <button className="link-btn" style={{ color: "var(--danger)" }} disabled={endCallToggling}
                            onClick={() => toggleEndCall(false)}>Remove</button>
                        ) : (
                          <button className="link-btn" disabled={endCallToggling}
                            onClick={() => toggleEndCall(true)}>Add back</button>
                        )}
                      </div>
                    </div>
                    <p style={{ fontSize: 12, color: "var(--ink-muted)", margin: "8px 0 0" }}>
                      Built-in tool - lets this agent hang up a phone call itself once the conversation
                      has genuinely finished. Attached automatically; remove it here if you don&apos;t
                      want this agent ending calls on its own, or add it back any time.
                    </p>
                  </div>
                </div>

                <div style={{ marginBottom: 8 }}>
                  <div className="card" style={{ padding: "12px 14px" }}>
                    <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
                      <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                        <span style={{ fontSize: 14, fontWeight: 600, color: "var(--ink)" }}>Smart responses</span>
                        <span className={`pill ${smartResponseEnabled ? "pill-success" : "pill-neutral"}`}>
                          {smartResponseEnabled ? "On" : "Off"}
                        </span>
                      </div>
                      <div style={{ display: "flex", gap: 10 }}>
                        {smartResponseEnabled ? (
                          <button className="link-btn" style={{ color: "var(--danger)" }} disabled={smartResponseToggling}
                            onClick={() => toggleSmartResponse(false)}>Turn off</button>
                        ) : (
                          <button className="link-btn" disabled={smartResponseToggling}
                            onClick={() => toggleSmartResponse(true)}>Turn on</button>
                        )}
                      </div>
                    </div>
                    <p style={{ fontSize: 12, color: "var(--ink-muted)", margin: "8px 0 0" }}>
                      Matches answer length to what was actually asked instead of dumping everything
                      it knows, offers a relevant follow-up question when there&apos;s a natural one,
                      and asks for clarification instead of guessing when the caller&apos;s request is
                      ambiguous. On by default for every agent.
                    </p>
                  </div>
                </div>

                {functions.map(fn => (
                  <div key={fn.id} style={{ marginBottom: 8 }}>
                    {editingFunc?.id === fn.id ? (
                      <FunctionForm agentId={agent.id} initial={fn}
                        onSave={updated => { setFunctions(fns => fns.map(f => f.id === fn.id ? updated : f)); setEditingFunc(null); }}
                        onCancel={() => setEditingFunc(null)} />
                    ) : (
                      <div className="card" style={{ padding: "12px 14px" }}>
                        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
                          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                            <button onClick={() => setExpandedFuncs(s => { const n = new Set(s); if (n.has(fn.id)) n.delete(fn.id); else n.add(fn.id); return n; })}
                              style={{ background: "none", border: "none", cursor: "pointer", color: "var(--ink-faint)", padding: 0, display: "flex" }}>
                              <Icon name="chevron" size={14} style={{ transform: expandedFuncs.has(fn.id) ? "none" : "rotate(-90deg)" }} />
                            </button>
                            <span style={{ fontSize: 14, fontWeight: 600, color: "var(--ink)" }}>{fn.name}</span>
                            <span className={`pill ${fn.url ? "pill-success" : "pill-neutral"}`}>{fn.url ? "Active" : "Draft"}</span>
                          </div>
                          <div style={{ display: "flex", gap: 10 }}>
                            <button className="link-btn" onClick={() => setEditingFunc(fn)}>Edit</button>
                            <button className="link-btn" style={{ color: "var(--danger)" }} onClick={async () => {
                              if (!confirm("Delete this function?")) return;
                              await API.deleteAgentFunction(agent.id, fn.id);
                              setFunctions(fns => fns.filter(f => f.id !== fn.id));
                            }}>Delete</button>
                          </div>
                        </div>
                        {expandedFuncs.has(fn.id) && (
                          <div style={{ marginTop: 8, paddingTop: 8, borderTop: "1px solid var(--border)" }}>
                            {fn.description && <p style={{ fontSize: 12, color: "var(--ink-muted)", margin: "0 0 6px" }}>{fn.description}</p>}
                            {fn.url && <p style={{ fontSize: 11, color: "var(--ink-faint)", margin: "0 0 6px", fontFamily: "var(--font-mono)" }}>{fn.method} {fn.url}</p>}
                            {fn.parameters.length > 0 && (
                              <div style={{ fontSize: 11, color: "var(--ink-muted)" }}>{fn.parameters.map(p => `${p.name}: ${p.type}`).join(" · ")}</div>
                            )}
                          </div>
                        )}
                      </div>
                    )}
                  </div>
                ))}

                {showFuncForm && !editingFunc ? (
                  <FunctionForm agentId={agent.id}
                    onSave={fn => { setFunctions(fns => [...fns, fn]); setShowFuncForm(false); }}
                    onCancel={() => setShowFuncForm(false)} />
                ) : !editingFunc && (
                  <button className="add-func-btn" onClick={() => setShowFuncForm(true)}>
                    <Icon name="plus" size={14} style={{ display: "inline", verticalAlign: "-3px" }} /> Add function
                  </button>
                )}
              </>
            )}
          </Section>

          <Section title="Knowledge base" overflowVisible>
            <div style={{ marginBottom: 14 }}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 8 }}>
                <label htmlFor="kb-doc-select" style={{ fontSize: 12.5, fontWeight: 600, color: "var(--ink-2)" }}>Select documents from your knowledge base</label>
                <button className="link-btn" onClick={onGoToKb}>+ Add documents</button>
              </div>

              <div ref={kbDropRef} style={{ position: "relative" }}>
                <div id="kb-doc-select" className="input" role="button" tabIndex={0} aria-haspopup="listbox" aria-expanded={kbOpen}
                  onClick={() => setKbOpen(o => !o)} onKeyDown={onActivateKey(() => setKbOpen(o => !o))}
                  style={{ cursor: "pointer", display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                  <span style={{ color: selectedDocIds.length === 0 ? "var(--ink-faint)" : "var(--ink)" }}>
                    {selectedDocIds.length === 0 ? "Choose documents..." : `${selectedDocIds.length} document${selectedDocIds.length > 1 ? "s" : ""} selected`}
                  </span>
                  <Icon name="chevron" size={12} style={{ transform: kbOpen ? "rotate(180deg)" : "none" }} />
                </div>

                {kbOpen && (
                  <div className="card" style={{ position: "absolute", top: "calc(100% + 4px)", left: 0, right: 0, zIndex: 100, maxHeight: 260, overflowY: "auto" }}>
                    {kbLoading ? (
                      <div style={{ padding: 14, color: "var(--ink-faint)", fontSize: 13 }}>Loading your documents...</div>
                    ) : userKbDocs.length === 0 ? (
                      <div style={{ padding: 14 }}>
                        <div style={{ color: "var(--ink-faint)", fontSize: 13, marginBottom: 8 }}>No documents in your knowledge base yet.</div>
                        <button className="link-btn" onClick={() => { setKbOpen(false); onGoToKb(); }}>Go to Knowledge Base to upload files</button>
                      </div>
                    ) : (
                      userKbDocs.map(doc => {
                        const ext = doc.file_name.split(".").pop()?.toLowerCase() ?? "txt";
                        const label = ext === "pdf" ? "PDF" : ext === "docx" ? "DOC" : "TXT";
                        const checked = selectedDocIds.includes(doc.id);
                        const toggle = () => setSelectedDocIds(ids => checked ? ids.filter(x => x !== doc.id) : [...ids, doc.id]);
                        return (
                          <div key={doc.id} role="checkbox" aria-checked={checked} tabIndex={0} onClick={toggle} onKeyDown={onActivateKey(toggle)}
                            style={{ display: "flex", alignItems: "center", gap: 10, padding: "10px 14px", cursor: "pointer", background: checked ? "var(--accent-soft)" : "transparent", borderBottom: "1px solid var(--border)" }}>
                            <div style={{
                              width: 16, height: 16, borderRadius: 4, border: `2px solid ${checked ? "var(--accent)" : "var(--border-strong)"}`,
                              background: checked ? "var(--accent)" : "var(--surface)", flexShrink: 0,
                              display: "flex", alignItems: "center", justifyContent: "center",
                            }}>
                              {checked && <span style={{ color: "var(--accent-ink)", fontSize: 10, lineHeight: 1 }}>✓</span>}
                            </div>
                            <span className="filetype" style={{ width: "auto", height: "auto", padding: "2px 6px", fontSize: 10 }}>{label}</span>
                            <div style={{ minWidth: 0 }}>
                              <div style={{ fontSize: 13, fontWeight: 500, color: "var(--ink)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                                {doc.display_name || doc.file_name}
                              </div>
                              <div style={{ fontSize: 11, color: "var(--ink-faint)" }}>{formatBytes(doc.file_size)}</div>
                            </div>
                          </div>
                        );
                      })
                    )}
                  </div>
                )}
              </div>

              {selectedDocIds.length > 0 && (
                <div style={{ marginTop: 10 }}>
                  {selectedDocIds.map(id => {
                    const doc = userKbDocs.find(d => d.id === id);
                    if (!doc) return null;
                    return (
                      <span key={id} className="doc-chip">
                        {doc.display_name || doc.file_name}
                        <button onClick={() => setSelectedDocIds(ids => ids.filter(x => x !== id))}>×</button>
                      </span>
                    );
                  })}
                </div>
              )}
            </div>

            <div className="field" style={{ marginBottom: 0 }}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 6 }}>
                <label htmlFor="kb-instructions" style={{ marginBottom: 0 }}>KB instructions</label>
                {selectedDocIds.length > 0 && (
                  <button type="button" className="link-btn" onClick={() => {
                    const picked = selectedDocIds
                      .map(id => userKbDocs.find(d => d.id === id))
                      .filter((d): d is import("@/lib/api").UserDocument => !!d);
                    const suggestion = suggestKbInstructions(picked);
                    autoKbInstructionsRef.current = suggestion;
                    setKbInstructions(suggestion);
                  }}>
                    {kbInstructions.trim() === "" ? "Suggest instructions" : "Regenerate from attached documents"}
                  </button>
                )}
              </div>
              <textarea id="kb-instructions" className="textarea" style={{ minHeight: 70 }} value={kbInstructions} onChange={e => setKbInstructions(e.target.value)}
                placeholder="Instructions for how the agent should use knowledge base results..." />
              {selectedDocIds.length > 0 && kbInstructions === autoKbInstructionsRef.current && (
                <div style={{ fontSize: 11.5, color: "var(--ink-faint)", marginTop: 4 }}>
                  Auto-filled based on the attached document{selectedDocIds.length > 1 ? "s" : ""} - edit freely, callers will hear whatever is here.
                </div>
              )}
            </div>
          </Section>

          <Section title="First words">
            <div style={{ display: "grid", gridTemplateColumns: firstMsgEnabled ? "1fr 2fr" : "1fr", gap: 14 }}>
              <div className="field" style={{ marginBottom: 0 }}>
                <label htmlFor="first-msg-behavior">Behavior</label>
                <select id="first-msg-behavior" className="select" value={firstMsgEnabled ? "agent" : "user"} onChange={e => setFirstMsgEnabled(e.target.value === "agent")}>
                  <option value="agent">Agent speaks first</option>
                  <option value="user">Caller speaks first</option>
                </select>
              </div>
              {firstMsgEnabled && (
                <div className="field" style={{ marginBottom: 0 }}>
                  <label htmlFor="first-msg-text">Opening message</label>
                  <input id="first-msg-text" className="input" value={firstMsg} onChange={e => setFirstMsg(e.target.value)} placeholder="Hello! How can I help you today?" />
                </div>
              )}
            </div>
          </Section>

          <Section title="Filler phrases">
            <div style={{ fontSize: 12, color: "var(--ink-muted)", marginBottom: 8 }}>
              Spoken while the agent is looking something up, so the caller doesn&apos;t hear dead air.
              One phrase per line. Leave blank to use the default generic phrases.
            </div>
            <textarea
              className="textarea"
              value={fillerPhrases}
              onChange={e => setFillerPhrases(e.target.value)}
              rows={4}
              placeholder={"Let me check that for you.\nOne moment, I'll look that up.\nGive me just a second."}
              style={{ fontFamily: "var(--font-mono)" }}
            />
          </Section>

          <Section title="Background ambience">
            <div style={{ fontSize: 12, color: "var(--ink-muted)", marginBottom: 12 }}>
              Plays a faint looping background sound under the agent&apos;s voice while it&apos;s
              speaking (silent during the caller&apos;s turn), so calls feel less like a flat AI
              voice. Works on phone calls and the browser widget.
            </div>

            <div className="field">
              <label htmlFor="ambience-enabled">Ambience</label>
              <select id="ambience-enabled" className="select" value={ambienceEnabled ? "on" : "off"} onChange={e => setAmbienceEnabled(e.target.value === "on")}>
                <option value="off">Disabled</option>
                <option value="on">Enabled</option>
              </select>
            </div>

            {ambienceEnabled && (
              <>
                <div className="field">
                  <label htmlFor="ambience-sound">Sound</label>
                  <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
                    <select id="ambience-sound" className="select" value={ambiencePreset} onChange={e => setAmbiencePreset(e.target.value)} style={{ flex: 1 }}>
                      <option value="office">Office chatter</option>
                      <option value="call_center">Call center hum</option>
                      <option value="keyboard_typing">Keyboard typing</option>
                      {ambienceCustomPath && <option value="custom">Custom (uploaded)</option>}
                    </select>
                    <button type="button" className="btn btn-outline btn-sm" onClick={toggleAmbiencePreview} disabled={ambiencePreviewLoading}
                      title="Preview this sound on its own (mixed much quieter under the agent's voice on real calls)">
                      {ambiencePreviewLoading ? <Spinner /> : <Icon name={ambiencePreviewPlaying ? "pause" : "play"} size={14} />}
                      {ambiencePreviewPlaying ? "Stop" : "Preview"}
                    </button>
                  </div>
                  <div style={{ fontSize: 11.5, color: "var(--ink-muted)", marginTop: 4 }}>
                    Preview plays the sound on its own at the volume below - on real calls it&apos;s mixed much
                    quieter, under the agent&apos;s voice.
                  </div>
                </div>
                <div className="field">
                  <label htmlFor="ambience-volume">Volume ({ambienceVolume})</label>
                  <input id="ambience-volume" className="input" type="range" min={0} max={100} value={ambienceVolume}
                    onChange={e => setAmbienceVolume(Number.parseInt(e.target.value))} />
                </div>

                <div className="field">
                  <label htmlFor="ambience-custom-file">Custom sound</label>
                  {ambienceCustomPath ? (
                    <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
                      <span className="pill pill-success"><span className="dot" />Custom sound uploaded</span>
                      <button type="button" className="link-btn" onClick={handleRemoveCustomAmbience}>Remove</button>
                      <button type="button" className="link-btn" onClick={() => ambienceFileRef.current?.click()} disabled={ambienceUploading}>
                        {ambienceUploading ? "Uploading..." : "Replace"}
                      </button>
                    </div>
                  ) : (
                    <button type="button" className="btn btn-outline btn-sm" onClick={() => ambienceFileRef.current?.click()} disabled={ambienceUploading}>
                      {ambienceUploading ? <Spinner /> : <Icon name="upload" size={14} />}
                      {ambienceUploading ? "Uploading..." : "Upload a WAV file"}
                    </button>
                  )}
                  <input id="ambience-custom-file" ref={ambienceFileRef} type="file" accept=".wav,audio/wav" style={{ display: "none" }}
                    onChange={e => { const f = e.target.files?.[0]; if (f) void handleAmbienceUploadFile(f); e.target.value = ""; }} />
                  <div style={{ fontSize: 11.5, color: "var(--ink-muted)", marginTop: 4 }}>
                    16-bit PCM WAV, 1-60 seconds (it loops continuously). Replaces the preset picker above
                    once uploaded - pick &quot;Custom (uploaded)&quot; to use it, or any preset to switch back
                    without losing the upload.
                  </div>
                  {ambienceUploadErr && (
                    <div style={{ fontSize: 12.5, color: "var(--danger)", marginTop: 6 }}>{ambienceUploadErr}</div>
                  )}
                </div>
              </>
            )}
          </Section>

          <AgentPhoneNumbersSection agentId={agent.id} />

          <Section title="Meeting booking">
            <div style={{ fontSize: 12, color: "var(--ink-muted)", marginBottom: 12 }}>
              Let this agent check your Google Calendar and book meetings for callers, with a Meet
              link and an emailed invite.
            </div>

            {calendarConnected === true && (
              <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 12 }}>
                <span className="pill pill-success"><span className="dot" />Google Calendar connected</span>
                {calendarEmail && <span style={{ fontSize: 12.5, color: "var(--ink-muted)" }}>{calendarEmail}</span>}
              </div>
            )}

            <div className="field">
              <label htmlFor="meeting-enabled">Booking</label>
              <select id="meeting-enabled" className="select" value={meetingEnabled ? "on" : "off"} onChange={e => setMeetingEnabled(e.target.value === "on")}>
                <option value="off">Disabled</option>
                <option value="on">Enabled</option>
              </select>
            </div>

            {meetingEnabled && calendarConnected === false && (
              <div className="card" style={{ padding: "10px 14px", marginBottom: 14, borderColor: "var(--warning)" }}>
                <div style={{ fontSize: 12.5, color: "var(--ink)" }}>
                  No Google Calendar connected yet. Booking stays off on calls until you connect one.
                </div>
                <button className="link-btn" style={{ marginTop: 6 }} onClick={onGoToIntegrations}>
                  Connect Google Calendar in Integrations
                </button>
              </div>
            )}

            {meetingEnabled && (
              <>
                <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr 1fr", gap: 14 }}>
                  <div className="field">
                    <label htmlFor="meeting-duration">Meeting length (minutes)</label>
                    <input id="meeting-duration" className="input" type="number" min={5} max={240} value={meetingDuration}
                      onChange={e => setMeetingDuration(e.target.value === "" ? ("" as unknown as number) : Number.parseInt(e.target.value))}
                      onBlur={e => { const v = Number.parseInt(e.target.value); if (Number.isNaN(v) || v < 5) setMeetingDuration(30); else setMeetingDuration(Math.min(v, 240)); }} />
                  </div>
                  <div className="field">
                    <label htmlFor="meeting-buffer">Buffer between meetings (minutes)</label>
                    <input id="meeting-buffer" className="input" type="number" min={0} max={120} value={meetingBuffer}
                      onChange={e => setMeetingBuffer(e.target.value === "" ? ("" as unknown as number) : Number.parseInt(e.target.value))}
                      onBlur={e => { const v = Number.parseInt(e.target.value); if (Number.isNaN(v) || v < 0) setMeetingBuffer(0); else setMeetingBuffer(Math.min(v, 120)); }} />
                  </div>
                  <div className="field">
                    <label htmlFor="meeting-tz">Timezone</label>
                    <input id="meeting-tz" className="input" list="meeting-tz-options" value={meetingTz}
                      onChange={e => setMeetingTz(e.target.value)} placeholder="UTC" />
                    <datalist id="meeting-tz-options">
                      <option value="UTC" />
                      <option value="Asia/Kolkata" />
                      <option value="America/New_York" />
                      <option value="America/Los_Angeles" />
                      <option value="Europe/London" />
                      <option value="Europe/Berlin" />
                      <option value="Asia/Dubai" />
                      <option value="Asia/Singapore" />
                      <option value="Australia/Sydney" />
                    </datalist>
                  </div>
                </div>
                <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 14 }}>
                  <div className="field">
                    <label htmlFor="booking-start">Bookable from</label>
                    <input id="booking-start" className="input" type="time" value={bookingStart} onChange={e => setBookingStart(e.target.value)} />
                  </div>
                  <div className="field">
                    <label htmlFor="booking-end">Bookable until</label>
                    <input id="booking-end" className="input" type="time" value={bookingEnd} onChange={e => setBookingEnd(e.target.value)} />
                  </div>
                </div>
                <div className="field" style={{ marginBottom: 0 }}>
                  <label htmlFor="meeting-instructions">Booking rules (optional)</label>
                  <textarea id="meeting-instructions" className="textarea" style={{ minHeight: 60 }} value={meetingInstructions}
                    onChange={e => setMeetingInstructions(e.target.value)}
                    placeholder="e.g. Only book product demos. Always ask what the meeting is about first." />
                </div>
              </>
            )}
          </Section>

          {agent.name === "HR Support Agent" && (
            <AgentHRSection agentId={agent.id} hrInstructions={hrInstructions} onHrInstructionsChange={setHrInstructions} />
          )}

          <div className="section">
            <div className="danger-zone">
              <div>
                <div style={{ fontWeight: 700, fontSize: 13.5, color: "var(--danger)" }}>Delete this agent</div>
                <p>This disconnects any phone numbers and removes it permanently.</p>
              </div>
              {!showDelete ? (
                <button className="btn btn-danger" onClick={() => setShowDelete(true)}><Icon name="trash" />Delete</button>
              ) : (
                <div style={{ display: "flex", gap: 8 }}>
                  <button className="btn btn-ghost" onClick={() => setShowDelete(false)}>Cancel</button>
                  <button className="btn btn-danger" onClick={handleDeleteAgent}>Yes, delete</button>
                </div>
              )}
            </div>
          </div>
        </div>

        <VoiceDock agentId={agent.id} agentName={agent.name} docIds={selectedDocIds} />
      </div>
    </div>
  );
}

/* ---------------------------------------------------------------------------
   Knowledge Base view
--------------------------------------------------------------------------- */

const KB_TOTAL_MB = 10;
const KB_FILE_MB = 5;

function KnowledgeBaseView() {
  const [docs, setDocs] = useState<import("@/lib/api").UserDocument[]>([]);
  const [usedBytes, setUsedBytes] = useState(0);
  const [limitBytes, setLimitBytes] = useState(KB_TOTAL_MB * 1024 * 1024);
  const [loading, setLoading] = useState(true);
  const [uploading, setUploading] = useState(false);
  const [dragActive, setDragActive] = useState(false);
  const [err, setErr] = useState("");
  const fileRef = useRef<HTMLInputElement>(null);

  useEffect(() => { void load(); }, []);

  const load = async () => {
    setLoading(true);
    try {
      const res = await API.userKbDocuments();
      setDocs(res.documents);
      setUsedBytes(res.storage_used_bytes);
      setLimitBytes(res.storage_limit_bytes);
    } catch { /* ignore */ }
    setLoading(false);
  };

  const handleUpload = async (file: File) => {
    setErr("");
    if (file.size > KB_FILE_MB * 1024 * 1024) { setErr(`File too large. Maximum ${KB_FILE_MB} MB per file.`); return; }
    if (usedBytes + file.size > limitBytes) { setErr(`Not enough space. You have ${formatBytes(limitBytes - usedBytes)} remaining.`); return; }
    const ext = file.name.split(".").pop()?.toLowerCase() ?? "";
    if (!["pdf", "docx", "txt"].includes(ext)) { setErr("Only PDF, DOCX, and TXT files are supported."); return; }
    setUploading(true);
    try {
      const doc = await API.uploadUserKbDocument(file);
      setDocs(d => [...d, doc]);
      setUsedBytes(b => b + file.size);
      pushToast(`${doc.display_name || doc.file_name} uploaded`);
    } catch (e: unknown) { setErr(e instanceof Error ? e.message : "Upload failed"); }
    setUploading(false);
  };

  const handleDelete = async (docId: string, fileSize: number) => {
    try {
      await API.deleteUserKbDocument(docId);
      setDocs(d => d.filter(x => x.id !== docId));
      setUsedBytes(b => b - fileSize);
      pushToast("Document removed");
    } catch { /* ignore */ }
  };

  const usedPct = Math.min(100, (usedBytes / limitBytes) * 100);
  const barColor = usedPct > 85 ? "var(--danger)" : usedPct > 65 ? "var(--warning)" : "var(--accent)";

  return (
    <div className="view">
      <div className="view-head">
        <div>
          <h1 className="view-title">Knowledge Base</h1>
          <p className="view-sub">Your personal document library. Attach documents to agents from their Knowledge Base section.</p>
        </div>
      </div>

      <div className="stat-grid" style={{ gridTemplateColumns: "repeat(3,1fr)" }}>
        <StatCard label="Documents" value={docs.length} icon="file" tone="accent" />
        <StatCard label="Indexed" value={docs.length} icon="check-circle" tone="success" />
        <StatCard label="Storage used" value={formatBytes(usedBytes)} icon="book" tone="teal" />
      </div>

      <div className="card storage-card">
        <div className="storage-top">
          <b>Storage</b>
          <span>{formatBytes(usedBytes)} / {formatBytes(limitBytes)}<span style={{ color: "var(--ink-faint)", marginLeft: 6 }}>· max {KB_FILE_MB} MB per file</span></span>
        </div>
        <div className="progress"><div className="progress-fill" style={{ width: `${usedPct}%`, background: barColor }} /></div>
      </div>

      <div className={`dropzone${dragActive ? " drag" : ""}`}
        role="button" tabIndex={0}
        onClick={() => fileRef.current?.click()}
        onKeyDown={onActivateKey(() => fileRef.current?.click())}
        onDragOver={e => { e.preventDefault(); setDragActive(true); }}
        onDragLeave={() => setDragActive(false)}
        onDrop={async e => { e.preventDefault(); setDragActive(false); const file = e.dataTransfer.files[0]; if (file) await handleUpload(file); }}>
        <div className="up-ic">{uploading ? <Spinner /> : <Icon name="upload" />}</div>
        <p>{uploading ? "Uploading..." : <>Drop files here or <span style={{ color: "var(--accent)" }}>browse</span></>}</p>
        <div className="hint">PDF, DOCX, TXT · max {KB_FILE_MB} MB per file · {KB_TOTAL_MB} MB total</div>
      </div>
      <input ref={fileRef} type="file" accept=".pdf,.docx,.txt" style={{ display: "none" }}
        onChange={e => { const f = e.target.files?.[0]; if (f) void handleUpload(f); e.target.value = ""; }} />

      {err && (
        <div style={{ padding: "10px 14px", borderRadius: "var(--r-md)", background: "var(--danger-soft)", color: "var(--danger)", fontSize: 13, marginBottom: 16 }}>
          {err}
        </div>
      )}

      {loading ? (
        <div style={{ color: "var(--ink-faint)", fontSize: 14 }}>Loading...</div>
      ) : docs.length === 0 ? (
        <div className="empty"><div className="ic"><Icon name="book" /></div><p>No documents yet. Upload your first file above.</p></div>
      ) : (
        <div className="doc-list">
          {docs.map(doc => {
            const ext = doc.file_name.split(".").pop()?.toLowerCase() ?? "txt";
            const label = ext === "pdf" ? "PDF" : ext === "docx" ? "DOC" : "TXT";
            return (
              <div key={doc.id} className="doc-row">
                <div className="filetype">{label}</div>
                <div className="doc-info">
                  <div className="nm">{doc.display_name || doc.file_name}</div>
                  <div className="sub">
                    <span>{formatBytes(doc.file_size)}</span>·<span style={{ color: "var(--success)" }}>indexed</span>·<span>{timeAgo(doc.created_at)}</span>
                  </div>
                </div>
                <button className="icon-btn" onClick={() => handleDelete(doc.id, doc.file_size)}><Icon name="trash" /></button>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}

/* ---------------------------------------------------------------------------
   Call Analytics
--------------------------------------------------------------------------- */

interface ConvDetail {
  id: string;
  title: string;
  created_at: string;
  agent_id?: string | null;
  sentiment?: "POSITIVE" | "NEGATIVE" | "NEUTRAL" | null;
  dominant_emotion?: string | null;
  sentiment_score?: number | null;
  call_status?: "ringing" | "in_progress" | "completed" | "no_response" | "failed" | "busy" | "no_answer" | null;
  failure_reason?: string | null;
  summary?: string | null;
}

function sentimentPill(s: string | null | undefined): { cls: string; label: string } {
  if (s === "POSITIVE") return { cls: "pill-success", label: "Positive" };
  if (s === "NEGATIVE") return { cls: "pill-danger", label: "Negative" };
  return { cls: "pill-neutral", label: "Neutral" };
}

function callStatusPill(s: string | null | undefined): { cls: string; label: string } {
  if (s === "failed") return { cls: "pill-danger", label: "Failed" };
  if (s === "busy") return { cls: "pill-warning", label: "Busy" };
  if (s === "no_answer") return { cls: "pill-warning", label: "No answer" };
  if (s === "no_response") return { cls: "pill-warning", label: "No conversation" };
  if (s === "in_progress") return { cls: "pill-accent", label: "In progress" };
  if (s === "ringing") return { cls: "pill-accent", label: "Ringing" };
  return { cls: "pill-success", label: "Completed" };
}

const ACTIVE_CALL_STATUSES = new Set(["in_progress", "ringing"]);
const FAILED_CALL_STATUSES = new Set(["failed", "busy", "no_answer"]);

function durationLabel(msgs: import("@/lib/api").Message[]): string {
  if (msgs.length < 2) return "< 1 min";
  const first = new Date(msgs[0].created_at).getTime();
  const last = new Date(msgs[msgs.length - 1].created_at).getTime();
  const secs = Math.floor((last - first) / 1000);
  if (secs < 60) return `${secs}s`;
  const m = Math.floor(secs / 60), s = secs % 60;
  return s > 0 ? `${m}m ${s}s` : `${m} min`;
}

function downloadTranscript(conv: ConvDetail, msgs: import("@/lib/api").Message[]) {
  const lines = [
    `Session: ${conv.title}`,
    `Date: ${new Date(conv.created_at).toLocaleString()}`,
    `Duration: ${durationLabel(msgs)}`,
    `Call status: ${callStatusPill(conv.call_status).label}`,
    ...(conv.failure_reason ? [`Failure reason: ${conv.failure_reason}`] : []),
    `Sentiment: ${conv.sentiment ?? "N/A"}`,
    `Emotion: ${conv.dominant_emotion ?? "N/A"}`,
    "",
    "Transcript",
    "",
    ...msgs.map(m => `[${m.role === "user" ? "User" : "Agent"}] ${m.content}`),
  ];
  const blob = new Blob([lines.join("\n")], { type: "text/plain" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url; a.download = `session-${conv.id.slice(0, 8)}.txt`;
  a.click(); URL.revokeObjectURL(url);
}

function SuccessRing({ pct }: { pct: number }) {
  const r = 18, c = 2 * Math.PI * r;
  const offset = c * (1 - Math.min(100, Math.max(0, pct)) / 100);
  return (
    <svg width="44" height="44" viewBox="0 0 44 44">
      <circle cx="22" cy="22" r={r} fill="none" stroke="var(--surface-2)" strokeWidth="5" />
      <circle cx="22" cy="22" r={r} fill="none" stroke="var(--success)" strokeWidth="5" strokeLinecap="round"
        transform="rotate(-90 22 22)" strokeDasharray={c} strokeDashoffset={offset} style={{ transition: "stroke-dashoffset .5s ease" }} />
    </svg>
  );
}

function SessionDetail({ conv, agents, onBack }: {
  conv: ConvDetail;
  agents: Agent[];
  onBack: () => void;
}) {
  const [msgs, setMsgs] = useState<import("@/lib/api").Message[]>([]);
  const [loading, setLoading] = useState(true);
  const [qa, setQa] = useState<import("@/lib/api").ConversationQA | null>(null);
  const agentName = agents.find(a => a.id === conv.agent_id)?.name ?? "Voice Agent";
  const sPill = sentimentPill(conv.sentiment);
  const cPill = callStatusPill(conv.call_status);
  const failed = FAILED_CALL_STATUSES.has(conv.call_status ?? "");

  useEffect(() => {
    API.messages(conv.id).then(m => { setMsgs(m); setLoading(false); }).catch(() => setLoading(false));
    API.conversationQA(conv.id).then(setQa).catch(() => setQa(null));
  }, [conv.id]);

  return (
    <div className="view">
      <button className="back-link" onClick={onBack}><Icon name="arrow-left" />Call Analytics</button>
      <div className="view-head">
        <div><h1 className="view-title" style={{ fontSize: 22 }}>{conv.title}</h1></div>
        <div className="view-actions">
          <button className="btn btn-ghost" onClick={() => downloadTranscript(conv, msgs)}><Icon name="copy" />Download transcript</button>
        </div>
      </div>

      {failed && (
        <div className="fail-banner">
          <Icon name="x" />
          <div>
            <b>Call {cPill.label.toLowerCase()}</b>
            <p>{conv.failure_reason || "No further details were recorded for this call."}</p>
          </div>
        </div>
      )}

      <div className="session-layout">
        <div className="session-main">
          {conv.summary && (
            <div className="conv-card">
              <div className="conv-card-head"><h3>Call summary</h3></div>
              <div className="conv-card-body">
                <p style={{ fontSize: 14, lineHeight: 1.5 }}>{conv.summary}</p>
              </div>
            </div>
          )}

          {qa && qa.questions.length > 0 && (
            <div className="conv-card">
              <div className="conv-card-head">
                <h3>Questions asked</h3>
                <span className="conv-card-meta">
                  {qa.questions.filter(q => q.answered).length}/{qa.questions.length} answered
                </span>
              </div>
              <div className="conv-card-body">
                <div className="detail-rows">
                  {qa.questions.map((q, i) => (
                    <div key={i} className="detail-row" style={{ alignItems: "flex-start" }}>
                      <Icon name={q.answered ? "check-circle" : "x"} />
                      <div>
                        <div className="detail-label">{q.question}</div>
                        <div className="detail-value">
                          {q.answered ? q.answer : <em style={{ color: "var(--ink-faint)" }}>Not answered</em>}
                        </div>
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          )}

          <div className="conv-card accent">
            <div className="conv-card-head">
              <h3>Conversation</h3>
              {!loading && <span className="conv-card-meta">{msgs.length} message{msgs.length !== 1 ? "s" : ""}</span>}
            </div>
            <div className="conv-card-body">
              {loading ? (
                <div style={{ color: "var(--ink-faint)", fontSize: 14 }}>Loading transcript...</div>
              ) : msgs.length === 0 ? (
                <div className="empty"><p>No messages in this session.</p></div>
              ) : (
                <div className="transcript">
                  {msgs.map((m, i) => (
                    <div key={i} className={`bubble-row ${m.role === "user" ? "user" : "agent"}`}>
                      <div className="bubble-col">
                        <div className="msg-meta">
                          {m.role === "user" ? (
                            <>
                              <span className="msg-name">Caller</span>
                              <span>{new Date(m.created_at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}</span>
                              <span className="avatar avatar-sm hue-indigo">C</span>
                            </>
                          ) : (
                            <>
                              <span className="avatar avatar-sm hue-teal">{agentInitials(agentName)}</span>
                              <span className="msg-name">{agentName}</span>
                              <span>{new Date(m.created_at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}</span>
                            </>
                          )}
                        </div>
                        <div className="bubble">{m.content}</div>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        </div>

        <div className="session-sidebar">
          <div className="conv-card">
            <div className="conv-card-head"><h3>Details</h3></div>
            <div className="detail-rows">
              <div className="detail-row">
                <Icon name="headphones" />
                <div><div className="detail-label">Agent</div><div className="detail-value">{agentName}</div></div>
              </div>
              <div className="detail-row">
                <Icon name="calendar" />
                <div><div className="detail-label">Time</div><div className="detail-value">{new Date(conv.created_at).toLocaleString()}</div></div>
              </div>
              {!loading && msgs.length > 0 && (
                <div className="detail-row">
                  <Icon name="clock" />
                  <div><div className="detail-label">Duration</div><div className="detail-value">{durationLabel(msgs)}</div></div>
                </div>
              )}
              <div className="detail-row">
                <Icon name="check-circle" />
                <div><div className="detail-label">Status</div><div><span className={`pill ${cPill.cls}`}>{cPill.label}</span></div></div>
              </div>
              {conv.sentiment && (
                <div className="detail-row">
                  <Icon name="activity" />
                  <div><div className="detail-label">Sentiment</div><div><span className={`pill ${sPill.cls}`}>{sPill.label}{conv.dominant_emotion ? ` · ${conv.dominant_emotion}` : ""}</span></div></div>
                </div>
              )}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}

type CallFilter = "all" | "completed" | "no_response" | "failed";

function SessionsView({ agents }: { agents: Agent[] }) {
  const [convs, setConvs] = useState<ConvDetail[]>([]);
  const [loading, setLoading] = useState(true);
  const [selected, setSelected] = useState<ConvDetail | null>(null);
  const [filter, setFilter] = useState<CallFilter>("all");
  const [agentFilter, setAgentFilter] = useState<string>("all");

  useEffect(() => {
    API.conversations().then(data => { setConvs(data as ConvDetail[]); setLoading(false); }).catch(() => setLoading(false));
  }, []);

  if (selected) {
    return <SessionDetail conv={selected} agents={agents} onBack={() => setSelected(null)} />;
  }

  const total = convs.length;
  const failedCount = convs.filter(c => FAILED_CALL_STATUSES.has(c.call_status ?? "")).length;
  const completedCount = convs.filter(c => (c.call_status ?? "completed") === "completed").length;
  const inProgressCount = convs.filter(c => ACTIVE_CALL_STATUSES.has(c.call_status ?? "")).length;
  const successRate = total > 0 ? Math.round((completedCount / total) * 100) : 0;

  const filtered = convs.filter(c => {
    if (agentFilter !== "all" && c.agent_id !== agentFilter) return false;
    if (filter === "failed") return FAILED_CALL_STATUSES.has(c.call_status ?? "");
    if (filter === "completed") return (c.call_status ?? "completed") === "completed";
    if (filter === "no_response") return c.call_status === "no_response";
    return true;
  });

  return (
    <div className="view">
      <div className="view-head">
        <div>
          <h1 className="view-title">Call Analytics</h1>
          <p className="view-sub">Every voice conversation: outcomes, sentiment, and why calls fail.</p>
        </div>
      </div>

      {!loading && total > 0 && (
        <div className="stat-grid">
          <StatCard label="Total calls" value={total} icon="phone" tone="accent" />
          <StatCard label="Completed" value={completedCount} icon="check-circle" tone="success" />
          <StatCard label="Failed / busy / no answer" value={failedCount} icon="x" tone="danger" />
          <div className="stat-card">
            <div className="stat-top"><span className="stat-label">Success rate</span></div>
            <div className="stat-ring-wrap"><SuccessRing pct={successRate} /><div className="stat-value">{successRate}%</div></div>
          </div>
        </div>
      )}

      {!loading && total > 0 && (
        <div className="filter-row">
          <div className="segmented">
            {([["all", "All"], ["completed", "Completed"], ["no_response", "No conversation"], ["failed", "Failed"]] as [CallFilter, string][]).map(([key, label]) => (
              <button key={key} className={filter === key ? "active" : ""} onClick={() => setFilter(key)}>{label}</button>
            ))}
          </div>
          {agents.length > 0 && (
            <select className="select" style={{ width: "auto" }} value={agentFilter} onChange={e => setAgentFilter(e.target.value)}>
              <option value="all">All agents</option>
              {agents.map(a => <option key={a.id} value={a.id}>{a.name}</option>)}
            </select>
          )}
          {inProgressCount > 0 && <span className="pill pill-accent">{inProgressCount} in progress</span>}
        </div>
      )}

      {loading ? (
        <div style={{ color: "var(--ink-faint)", fontSize: 14 }}>Loading call analytics...</div>
      ) : convs.length === 0 ? (
        <div className="empty"><div className="ic"><Icon name="activity" /></div><p>No calls yet. Start a voice conversation with an agent.</p></div>
      ) : filtered.length === 0 ? (
        <div className="empty"><div className="ic"><Icon name="activity" /></div><p>No calls match this filter.</p></div>
      ) : (
        <div className="call-grid">
          {filtered.map(conv => {
            const sPill = sentimentPill(conv.sentiment);
            const cPill = callStatusPill(conv.call_status);
            const isFailed = FAILED_CALL_STATUSES.has(conv.call_status ?? "");
            const agentName = agents.find(a => a.id === conv.agent_id)?.name;
            return (
              <div key={conv.id} className={`call-card ${isFailed ? "bad" : "ok"}`} role="button" tabIndex={0}
                onClick={() => setSelected(conv)} onKeyDown={onActivateKey(() => setSelected(conv))}>
                <div className="call-card-top">
                  <div className="call-ic"><Icon name={isFailed ? "x" : "headphones"} /></div>
                  <span className={`pill ${cPill.cls}`}>{cPill.label}</span>
                </div>
                <div className="call-title">{conv.title}</div>
                {agentName && <div className="call-agent">{agentName}</div>}
                {conv.sentiment && (
                  <span className={`pill ${sPill.cls}`} style={{ marginTop: 6, display: "inline-flex" }}>
                    {sPill.label}{conv.dominant_emotion ? ` · ${conv.dominant_emotion}` : ""}
                  </span>
                )}
                {isFailed && <div className="call-fail-reason">{conv.failure_reason || "No further details recorded."}</div>}
                <div className="call-foot"><span className="call-time">{timeAgo(conv.created_at)}</span></div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}

/* ---------------------------------------------------------------------------
   Stat card
--------------------------------------------------------------------------- */

function toneVars(tone: string): { fg: string; bg: string } {
  if (tone === "ink") return { fg: "var(--ink)", bg: "var(--surface-2)" };
  return { fg: `var(--${tone})`, bg: `var(--${tone}-soft)` };
}

function StatCard({ label, value, icon, tone = "accent" }: { label: string; value: React.ReactNode; icon: string; tone?: string }) {
  const { fg, bg } = toneVars(tone);
  return (
    <div className="stat-card">
      <div className="stat-top">
        <span className="stat-label">{label}</span>
        <div className="stat-icon" style={{ background: bg, color: fg }}><Icon name={icon} /></div>
      </div>
      <div className="stat-value">{value}</div>
    </div>
  );
}

/* ---------------------------------------------------------------------------
   Agents grid
--------------------------------------------------------------------------- */

function AgentsGrid({ agents, query, onSelect, onToggle, onCreateClick }: {
  agents: Agent[];
  query: string;
  onSelect: (a: Agent) => void;
  onToggle: (id: string, active: boolean) => Promise<void>;
  onCreateClick: () => void;
}) {
  const filtered = query.trim()
    ? agents.filter(a => a.name.toLowerCase().includes(query.trim().toLowerCase()))
    : agents;

  const liveCount = agents.filter(a => a.is_active).length;
  const updatedTodayCount = agents.filter(a => isToday(a.updated_at)).length;

  return (
    <div className="view">
      <div className="view-head">
        <div>
          <h1 className="view-title">Agents</h1>
          <p className="view-sub">Build and manage the voice agents answering your calls.</p>
        </div>
        <div className="view-actions">
          <button className="btn btn-primary" onClick={onCreateClick}><Icon name="plus" />New agent</button>
        </div>
      </div>

      <div className="stat-grid" style={{ gridTemplateColumns: "repeat(3,1fr)" }}>
        <StatCard label="Total agents" value={agents.length} icon="grid" tone="accent" />
        <StatCard label="Live now" value={liveCount} icon="activity" tone="success" />
        <StatCard label="Updated today" value={updatedTodayCount} icon="clock" tone="teal" />
      </div>

      {filtered.length === 0 && query.trim() ? (
        <div className="empty"><p>No agents match &quot;{query}&quot;</p></div>
      ) : (
        <div className="agent-grid">
          {filtered.map(agent => (
            <AgentCard key={agent.id} agent={agent}
              onClick={() => onSelect(agent)}
              onToggle={active => onToggle(agent.id, active)}
            />
          ))}
          {!query.trim() && <CreateCard onClick={onCreateClick} />}
        </div>
      )}
    </div>
  );
}

/* ---------------------------------------------------------------------------
   Phone Numbers view
--------------------------------------------------------------------------- */

interface TwilioAccountDraft { label: string; account_sid: string; auth_token: string; webhook_base_urls: string[]; }

const emptyAccountDraft = (): TwilioAccountDraft => ({ label: "", account_sid: "", auth_token: "", webhook_base_urls: [""] });

// First entry is the one every call-building code path on the backend
// actually uses (sent as webhook_base_url) - the rest are just saved so
// switching back to one you used before (e.g. a previous ngrok tunnel)
// doesn't mean retyping it.
const activeUrl = (urls: string[]): string => urls.find(u => u.trim()) ?? "";

// Reusable "Server base URL" field, shared by the Twilio and Plivo account
// forms below (new-account and edit-existing-account, 4 call sites total) -
// renders one input per saved URL plus add/remove/make-active controls.
function ServerBaseUrlField({
  urls, onChange, hintLabel, hintPath,
}: { urls: string[]; onChange: (next: string[]) => void; hintLabel: string; hintPath: string }) {
  const list = urls.length ? urls : [""];
  const setAt = (i: number, value: string) => {
    const next = [...list]; next[i] = value; onChange(next);
  };
  const removeAt = (i: number) => onChange(list.filter((_, idx) => idx !== i));
  const makeActive = (i: number) => {
    const next = [...list];
    const [picked] = next.splice(i, 1);
    onChange([picked, ...next]);
  };
  const active = activeUrl(list);
  return (
    <div className="field">
      <span className="field-label">Server base URL <span style={{ fontWeight: 400, color: "var(--ink-faint)" }}>
        (public URL of this server, use ngrok for local testing - add more than one if yours changes often; the top one is the active one used for calls)
      </span></span>
      {list.map((url, i) => (
        <div key={i} style={{ display: "flex", gap: 8, alignItems: "center", marginBottom: 6 }}>
          <input className="input" placeholder="https://your-server.com" value={url}
            onChange={e => setAt(i, e.target.value)} />
          {i > 0 && (
            <button type="button" className="btn btn-ghost" style={{ fontSize: 11, padding: "4px 8px", whiteSpace: "nowrap" }}
              onClick={() => makeActive(i)}>
              Make active
            </button>
          )}
          {list.length > 1 && (
            <button type="button" className="btn btn-ghost" style={{ padding: 6 }} aria-label="Remove URL"
              onClick={() => removeAt(i)}>
              <Icon name="x" size={13} />
            </button>
          )}
        </div>
      ))}
      <button type="button" className="btn btn-ghost" style={{ fontSize: 12, padding: "4px 8px", alignSelf: "flex-start" }}
        onClick={() => onChange([...list, ""])}>
        <Icon name="plus" size={12} />Add another URL
      </button>
      {active && (
        <div style={{ marginTop: 6, fontSize: 11, color: "var(--ink-muted)" }}>
          {hintLabel}&nbsp;
          <code style={{ background: "var(--surface-2)", padding: "1px 5px", borderRadius: 4, fontFamily: "var(--font-mono)" }}>
            {active}{hintPath}
          </code>
        </div>
      )}
    </div>
  );
}

function PhoneNumbersView({ agents }: { agents: Agent[] }) {
  const [numbers, setNumbers] = useState<PhoneNumber[]>([]);
  const [loading, setLoading] = useState(true);
  const [showAdd, setShowAdd] = useState(false);
  const [addPhone, setAddPhone] = useState("");
  const [addName, setAddName] = useState("");
  const [addAccountId, setAddAccountId] = useState("");
  const [addError, setAddError] = useState("");
  const [saving, setSaving] = useState(false);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editName, setEditName] = useState("");

  const [accounts, setAccounts] = useState<TwilioAccount[]>([]);
  const [openAccountId, setOpenAccountId] = useState<string | null>(null);
  const [drafts, setDrafts] = useState<Record<string, TwilioAccountDraft>>({});
  const [savingAccountId, setSavingAccountId] = useState<string | null>(null);
  const [savedAccountId, setSavedAccountId] = useState<string | null>(null);
  const [newAccount, setNewAccount] = useState<TwilioAccountDraft | null>(null);

  // Plivo - same shape as the Twilio state above, kept separate so the
  // proven Twilio code path above is never touched by this addition.
  const [plivoNumbers, setPlivoNumbers] = useState<PlivoPhoneNumber[]>([]);
  const [showAddPlivo, setShowAddPlivo] = useState(false);
  const [addPlivoPhone, setAddPlivoPhone] = useState("");
  const [addPlivoName, setAddPlivoName] = useState("");
  const [addPlivoAccountId, setAddPlivoAccountId] = useState("");
  const [addPlivoError, setAddPlivoError] = useState("");
  const [savingPlivo, setSavingPlivo] = useState(false);
  const [editingPlivoId, setEditingPlivoId] = useState<string | null>(null);
  const [editPlivoName, setEditPlivoName] = useState("");

  const [plivoAccounts, setPlivoAccounts] = useState<PlivoAccount[]>([]);
  const [openPlivoAccountId, setOpenPlivoAccountId] = useState<string | null>(null);
  const [plivoDrafts, setPlivoDrafts] = useState<Record<string, TwilioAccountDraft>>({});
  const [savingPlivoAccountId, setSavingPlivoAccountId] = useState<string | null>(null);
  const [savedPlivoAccountId, setSavedPlivoAccountId] = useState<string | null>(null);
  const [newPlivoAccount, setNewPlivoAccount] = useState<TwilioAccountDraft | null>(null);

  const draftFromAccount = (a: TwilioAccount): TwilioAccountDraft =>
    ({ label: a.label, account_sid: a.account_sid, auth_token: a.auth_token,
       webhook_base_urls: a.webhook_base_urls?.length ? a.webhook_base_urls : (a.webhook_base_url ? [a.webhook_base_url] : [""]) });

  const draftFromPlivoAccount = (a: PlivoAccount): TwilioAccountDraft =>
    ({ label: a.label, account_sid: a.auth_id, auth_token: a.auth_token,
       webhook_base_urls: a.webhook_base_urls?.length ? a.webhook_base_urls : (a.webhook_base_url ? [a.webhook_base_url] : [""]) });

  const load = async () => {
    setLoading(true);
    try {
      const [nums, accs, plivoNums, plivoAccs] = await Promise.all([
        API.phoneNumbers(),
        API.twilioAccounts(),
        API.plivoPhoneNumbers(),
        API.plivoAccounts(),
      ]);
      setNumbers(nums);
      setAccounts(accs);
      const draftMap: Record<string, TwilioAccountDraft> = {};
      accs.forEach(a => { draftMap[a.id] = draftFromAccount(a); });
      setDrafts(draftMap);
      if (accs.length === 0) setNewAccount(emptyAccountDraft());

      setPlivoNumbers(plivoNums);
      setPlivoAccounts(plivoAccs);
      const plivoDraftMap: Record<string, TwilioAccountDraft> = {};
      plivoAccs.forEach(a => { plivoDraftMap[a.id] = draftFromPlivoAccount(a); });
      setPlivoDrafts(plivoDraftMap);
      if (plivoAccs.length === 0) setNewPlivoAccount(emptyAccountDraft());
    } catch { /* ignore */ }
    setLoading(false);
  };

  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => { void load(); }, []);

  const updateDraft = (accountId: string, patch: Partial<TwilioAccountDraft>) =>
    setDrafts(d => ({ ...d, [accountId]: { ...d[accountId], ...patch } }));

  const handleSaveAccount = async (account: TwilioAccount) => {
    const draft = drafts[account.id];
    if (!draft) return;
    setSavingAccountId(account.id);
    try {
      const cleanUrls = draft.webhook_base_urls.map(u => u.trim()).filter(Boolean);
      const updated = await API.updateTwilioAccount(account.id, {
        label: draft.label, account_sid: draft.account_sid, auth_token: draft.auth_token,
        webhook_base_url: activeUrl(cleanUrls), webhook_base_urls: cleanUrls,
      });
      setAccounts(prev => prev.map(a => a.id === account.id ? updated : a));
      setDrafts(d => ({ ...d, [account.id]: draftFromAccount(updated) }));
      setSavedAccountId(account.id); pushToast("Twilio account saved");
      setTimeout(() => setSavedAccountId(null), 2000);
    } catch { /* ignore */ }
    setSavingAccountId(null);
  };

  const handleCreateAccount = async () => {
    if (!newAccount) return;
    setSavingAccountId("new");
    try {
      const cleanUrls = newAccount.webhook_base_urls.map(u => u.trim()).filter(Boolean);
      const created = await API.addTwilioAccount({
        label: newAccount.label, account_sid: newAccount.account_sid, auth_token: newAccount.auth_token,
        webhook_base_url: activeUrl(cleanUrls), webhook_base_urls: cleanUrls,
      });
      setAccounts(prev => [...prev, created]);
      setDrafts(d => ({ ...d, [created.id]: draftFromAccount(created) }));
      setNewAccount(null);
      pushToast("Twilio account added");
    } catch { /* ignore */ }
    setSavingAccountId(null);
  };

  const handleSetDefaultAccount = async (account: TwilioAccount) => {
    try {
      const updated = await API.setDefaultTwilioAccount(account.id);
      setAccounts(prev => prev.map(a => a.id === updated.id ? updated : { ...a, is_default: false }));
      pushToast(`${updated.label} is now the default account`);
    } catch { /* ignore */ }
  };

  const handleDeleteAccount = async (account: TwilioAccount) => {
    const attached = numbers.filter(n => n.twilio_account_id === account.id).length;
    const msg = attached > 0
      ? `Delete "${account.label}"? ${attached} phone number${attached > 1 ? "s" : ""} using it will fall back to the default account.`
      : `Delete "${account.label}"?`;
    if (!confirm(msg)) return;
    try {
      await API.deleteTwilioAccount(account.id);
      setAccounts(prev => prev.filter(a => a.id !== account.id));
      setNumbers(prev => prev.map(n => n.twilio_account_id === account.id ? { ...n, twilio_account_id: null } : n));
      pushToast("Twilio account removed");
    } catch { /* ignore */ }
  };

  const handleAdd = async () => {
    if (!addPhone.trim()) { setAddError("Phone number is required"); return; }
    setSaving(true); setAddError("");
    try {
      const n = await API.addPhoneNumber({
        phone_number: addPhone.trim(), friendly_name: addName.trim() || undefined,
        twilio_account_id: addAccountId || undefined,
      });
      setNumbers(prev => [...prev, n]);
      setAddPhone(""); setAddName(""); setAddAccountId(""); setShowAdd(false);
      pushToast("Number added");
    } catch (e: unknown) {
      setAddError(e instanceof Error ? e.message : "Failed to add");
    }
    setSaving(false);
  };

  const handleDelete = async (id: string) => {
    if (!confirm("Delete this phone number?")) return;
    await API.deletePhoneNumber(id);
    setNumbers(prev => prev.filter(n => n.id !== id));
    pushToast("Number removed");
  };

  const handleAttach = async (numberId: string, agentId: string | null) => {
    const updated = agentId ? await API.attachPhoneNumber(numberId, agentId) : await API.detachPhoneNumber(numberId);
    setNumbers(prev => prev.map(n => n.id === numberId ? updated : n));
    const a = agents.find(x => x.id === agentId);
    pushToast(a ? `Connected to ${a.name}` : "Disconnected");
  };

  const handleAccountAssign = async (numberId: string, accountId: string) => {
    const updated = await API.updatePhoneNumber(numberId, { twilio_account_id: accountId });
    setNumbers(prev => prev.map(n => n.id === numberId ? updated : n));
    pushToast(accountId ? "Phone number reassigned" : "Using default Twilio account");
  };

  const handleEditName = async (id: string) => {
    try {
      const updated = await API.updatePhoneNumber(id, { friendly_name: editName.trim() || undefined });
      setNumbers(prev => prev.map(n => n.id === id ? updated : n));
      setEditingId(null);
    } catch { /* ignore */ }
  };

  // --- Plivo handlers - mirror the Twilio ones above ---

  const updatePlivoDraft = (accountId: string, patch: Partial<TwilioAccountDraft>) =>
    setPlivoDrafts(d => ({ ...d, [accountId]: { ...d[accountId], ...patch } }));

  const handleSavePlivoAccount = async (account: PlivoAccount) => {
    const draft = plivoDrafts[account.id];
    if (!draft) return;
    setSavingPlivoAccountId(account.id);
    try {
      const cleanUrls = draft.webhook_base_urls.map(u => u.trim()).filter(Boolean);
      const updated = await API.updatePlivoAccount(account.id, {
        label: draft.label, auth_id: draft.account_sid, auth_token: draft.auth_token,
        webhook_base_url: activeUrl(cleanUrls), webhook_base_urls: cleanUrls,
      });
      setPlivoAccounts(prev => prev.map(a => a.id === account.id ? updated : a));
      setPlivoDrafts(d => ({ ...d, [account.id]: draftFromPlivoAccount(updated) }));
      setSavedPlivoAccountId(account.id); pushToast("Plivo account saved");
      setTimeout(() => setSavedPlivoAccountId(null), 2000);
    } catch { /* ignore */ }
    setSavingPlivoAccountId(null);
  };

  const handleCreatePlivoAccount = async () => {
    if (!newPlivoAccount) return;
    setSavingPlivoAccountId("new");
    try {
      const cleanUrls = newPlivoAccount.webhook_base_urls.map(u => u.trim()).filter(Boolean);
      const created = await API.addPlivoAccount({
        label: newPlivoAccount.label, auth_id: newPlivoAccount.account_sid,
        auth_token: newPlivoAccount.auth_token,
        webhook_base_url: activeUrl(cleanUrls), webhook_base_urls: cleanUrls,
      });
      setPlivoAccounts(prev => [...prev, created]);
      setPlivoDrafts(d => ({ ...d, [created.id]: draftFromPlivoAccount(created) }));
      setNewPlivoAccount(null);
      pushToast("Plivo account added");
    } catch { /* ignore */ }
    setSavingPlivoAccountId(null);
  };

  const handleSetDefaultPlivoAccount = async (account: PlivoAccount) => {
    try {
      const updated = await API.setDefaultPlivoAccount(account.id);
      setPlivoAccounts(prev => prev.map(a => a.id === updated.id ? updated : { ...a, is_default: false }));
      pushToast(`${updated.label} is now the default account`);
    } catch { /* ignore */ }
  };

  const handleDeletePlivoAccount = async (account: PlivoAccount) => {
    const attached = plivoNumbers.filter(n => n.plivo_account_id === account.id).length;
    const msg = attached > 0
      ? `Delete "${account.label}"? ${attached} phone number${attached > 1 ? "s" : ""} using it will fall back to the default account.`
      : `Delete "${account.label}"?`;
    if (!confirm(msg)) return;
    try {
      await API.deletePlivoAccount(account.id);
      setPlivoAccounts(prev => prev.filter(a => a.id !== account.id));
      setPlivoNumbers(prev => prev.map(n => n.plivo_account_id === account.id ? { ...n, plivo_account_id: null } : n));
      pushToast("Plivo account removed");
    } catch { /* ignore */ }
  };

  const handleAddPlivo = async () => {
    if (!addPlivoPhone.trim()) { setAddPlivoError("Phone number is required"); return; }
    setSavingPlivo(true); setAddPlivoError("");
    try {
      const n = await API.addPlivoPhoneNumber({
        phone_number: addPlivoPhone.trim(), friendly_name: addPlivoName.trim() || undefined,
        plivo_account_id: addPlivoAccountId || undefined,
      });
      setPlivoNumbers(prev => [...prev, n]);
      setAddPlivoPhone(""); setAddPlivoName(""); setAddPlivoAccountId(""); setShowAddPlivo(false);
      pushToast("Number added");
    } catch (e: unknown) {
      setAddPlivoError(e instanceof Error ? e.message : "Failed to add");
    }
    setSavingPlivo(false);
  };

  const handleDeletePlivo = async (id: string) => {
    if (!confirm("Delete this phone number?")) return;
    await API.deletePlivoPhoneNumber(id);
    setPlivoNumbers(prev => prev.filter(n => n.id !== id));
    pushToast("Number removed");
  };

  const handleAttachPlivo = async (numberId: string, agentId: string | null) => {
    const updated = agentId ? await API.attachPlivoPhoneNumber(numberId, agentId) : await API.detachPlivoPhoneNumber(numberId);
    setPlivoNumbers(prev => prev.map(n => n.id === numberId ? updated : n));
    const a = agents.find(x => x.id === agentId);
    pushToast(a ? `Connected to ${a.name}` : "Disconnected");
  };

  const handlePlivoAccountAssign = async (numberId: string, accountId: string) => {
    const updated = await API.updatePlivoPhoneNumber(numberId, { plivo_account_id: accountId });
    setPlivoNumbers(prev => prev.map(n => n.id === numberId ? updated : n));
    pushToast(accountId ? "Phone number reassigned" : "Using default Plivo account");
  };

  const handleEditPlivoName = async (id: string) => {
    try {
      const updated = await API.updatePlivoPhoneNumber(id, { friendly_name: editPlivoName.trim() || undefined });
      setPlivoNumbers(prev => prev.map(n => n.id === id ? updated : n));
      setEditingPlivoId(null);
    } catch { /* ignore */ }
  };

  return (
    <div className="view">
      <div className="view-head">
        <div>
          <h1 className="view-title">Phone Numbers</h1>
          <p className="view-sub">Connect a number to put any agent on the phone.</p>
        </div>
        <div className="view-actions">
          <button className="btn btn-ghost" onClick={() => setShowAddPlivo(true)}><Icon name="plus" />Add Plivo number</button>
          <button className="btn btn-primary" onClick={() => setShowAdd(true)}><Icon name="plus" />Add Twilio number</button>
        </div>
      </div>

      <div style={{ fontSize: 12, fontWeight: 600, color: "var(--ink-faint)", textTransform: "uppercase", letterSpacing: 0.4, marginBottom: 8 }}>
        Twilio
      </div>
      <div style={{ display: "flex", flexDirection: "column", gap: 10, marginBottom: 14 }}>
        {accounts.map(account => {
          const draft = drafts[account.id] ?? draftFromAccount(account);
          const isOpen = openAccountId === account.id;
          return (
            <div key={account.id} className={`card provider-card collapsible${isOpen ? " open" : ""}`}>
              <button className="provider-head" onClick={() => setOpenAccountId(v => v === account.id ? null : account.id)}>
                <div className="provider-ic">T</div>
                <div style={{ flex: 1 }}>
                  <div className="nm">{account.label || "Twilio account"}</div>
                </div>
                {account.is_default && <span className="pill">Default</span>}
                {account.account_sid
                  ? <span className="pill pill-success"><span className="dot" />Connected</span>
                  : <span className="pill pill-warning">Not configured</span>}
                <Icon name="chevron" className="chv" />
              </button>
              <div className="cv" style={{ padding: "0 18px 18px" }}>
                <div className="field">
                  <label htmlFor={`twilio-label-${account.id}`}>Label</label>
                  <input id={`twilio-label-${account.id}`} className="input" placeholder="e.g. Client A, Sandbox" value={draft.label}
                    onChange={e => updateDraft(account.id, { label: e.target.value })} />
                </div>
                <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 14, marginBottom: 14 }}>
                  <div className="field">
                    <label htmlFor={`twilio-sid-${account.id}`}>Account SID</label>
                    <input id={`twilio-sid-${account.id}`} className="input" placeholder="ACxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx" value={draft.account_sid}
                      onChange={e => updateDraft(account.id, { account_sid: e.target.value })} />
                  </div>
                  <div className="field">
                    <label htmlFor={`twilio-token-${account.id}`}>Auth token</label>
                    <input id={`twilio-token-${account.id}`} className="input" type="password" placeholder={account.auth_token_set ? "••••••••" : "Enter auth token"}
                      value={draft.auth_token} onChange={e => updateDraft(account.id, { auth_token: e.target.value })} />
                  </div>
                </div>
                <ServerBaseUrlField
                  urls={draft.webhook_base_urls}
                  onChange={urls => updateDraft(account.id, { webhook_base_urls: urls })}
                  hintLabel="Set this as the Voice webhook in the Twilio console (HTTP POST):"
                  hintPath="/twilio/voice"
                />
                <div style={{ display: "flex", gap: 10, alignItems: "center" }}>
                  <button className="btn btn-primary" onClick={() => handleSaveAccount(account)} disabled={savingAccountId === account.id}>
                    {savingAccountId === account.id ? "Saving..." : savedAccountId === account.id ? "Saved" : "Save"}
                  </button>
                  {!account.is_default && (
                    <button className="btn btn-ghost" onClick={() => handleSetDefaultAccount(account)}>Set as default</button>
                  )}
                  <button className="btn btn-danger" style={{ marginLeft: "auto" }} onClick={() => handleDeleteAccount(account)}>
                    <Icon name="trash" size={13} />Delete
                  </button>
                </div>
              </div>
            </div>
          );
        })}

        {newAccount ? (
          <div className="card provider-card collapsible open">
            <div className="provider-head" style={{ cursor: "default" }}>
              <div className="provider-ic">T</div>
              <div style={{ flex: 1 }}><div className="nm">New Twilio account</div></div>
            </div>
            <div className="cv" style={{ padding: "0 18px 18px" }}>
              <div className="field">
                <label htmlFor="new-twilio-label">Label</label>
                <input id="new-twilio-label" className="input" placeholder="e.g. Client A, Sandbox" value={newAccount.label}
                  onChange={e => setNewAccount(d => d && ({ ...d, label: e.target.value }))} />
              </div>
              <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 14, marginBottom: 14 }}>
                <div className="field">
                  <label htmlFor="new-twilio-sid">Account SID</label>
                  <input id="new-twilio-sid" className="input" placeholder="ACxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx" value={newAccount.account_sid}
                    onChange={e => setNewAccount(d => d && ({ ...d, account_sid: e.target.value }))} />
                </div>
                <div className="field">
                  <label htmlFor="new-twilio-token">Auth token</label>
                  <input id="new-twilio-token" className="input" type="password" placeholder="Enter auth token" value={newAccount.auth_token}
                    onChange={e => setNewAccount(d => d && ({ ...d, auth_token: e.target.value }))} />
                </div>
              </div>
              <ServerBaseUrlField
                urls={newAccount.webhook_base_urls}
                onChange={urls => setNewAccount(d => d && ({ ...d, webhook_base_urls: urls }))}
                hintLabel="Set this as the Voice webhook in the Twilio console (HTTP POST):"
                hintPath="/twilio/voice"
              />
              <div style={{ display: "flex", gap: 10 }}>
                <button className="btn btn-primary" onClick={handleCreateAccount} disabled={savingAccountId === "new"}>
                  {savingAccountId === "new" ? "Adding..." : "Add account"}
                </button>
                {accounts.length > 0 && (
                  <button className="btn btn-ghost" onClick={() => setNewAccount(null)}>Cancel</button>
                )}
              </div>
            </div>
          </div>
        ) : (
          <button className="btn btn-ghost" style={{ alignSelf: "flex-start" }}
            onClick={() => {
              const def = accounts.find(a => a.is_default);
              const urls = def ? (def.webhook_base_urls?.length ? def.webhook_base_urls : (def.webhook_base_url ? [def.webhook_base_url] : [""])) : [""];
              setNewAccount({ ...emptyAccountDraft(), webhook_base_urls: urls });
            }}>
            <Icon name="plus" />Add Twilio account
          </button>
        )}
      </div>

      {loading ? (
        <div style={{ color: "var(--ink-faint)", fontSize: 14 }}>Loading...</div>
      ) : numbers.length === 0 ? (
        <div className="empty"><div className="ic"><Icon name="phone" /></div><p>No phone numbers yet.</p><p>Add a Twilio number to connect it to an agent.</p></div>
      ) : (
        <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
          {numbers.map(num => {
            const attachedAgent = agents.find(a => a.id === num.agent_id);
            const isEditing = editingId === num.id;
            return (
              <div key={num.id} className="card number-row" style={{ borderTop: "none" }}>
                <div className="number-ic"><Icon name="phone" /></div>
                <div className="number-info">
                  {isEditing ? (
                    <div style={{ display: "flex", gap: 8, marginBottom: 4 }}>
                      <input className="input" style={{ width: 180 }} value={editName} onChange={e => setEditName(e.target.value)}
                        onKeyDown={e => { if (e.key === "Enter") void handleEditName(num.id); if (e.key === "Escape") setEditingId(null); }} autoFocus />
                      <button className="btn btn-primary btn-sm" onClick={() => handleEditName(num.id)}>Save</button>
                      <button className="btn btn-ghost btn-sm" onClick={() => setEditingId(null)}>Cancel</button>
                    </div>
                  ) : (
                    <div className="nm">
                      {num.friendly_name || num.phone_number}
                      {num.friendly_name && <span className="num">{num.phone_number}</span>}
                      <button className="icon-btn" style={{ width: 24, height: 24, border: "none", background: "none" }}
                        onClick={() => { setEditingId(num.id); setEditName(num.friendly_name ?? ""); }} title="Edit name">
                        <Icon name="edit" size={12} />
                      </button>
                    </div>
                  )}
                  <div className="sub">{attachedAgent ? <>Connected to <b>{attachedAgent.name}</b></> : "Not connected to any agent"}</div>
                </div>
                <div className="number-actions">
                  {accounts.length > 1 && (
                    <select className="select" style={{ width: "auto" }} value={num.twilio_account_id ?? ""}
                      onChange={e => handleAccountAssign(num.id, e.target.value)} title="Twilio account">
                      <option value="">Default account</option>
                      {accounts.map(a => <option key={a.id} value={a.id}>{a.label}</option>)}
                    </select>
                  )}
                  <select className="select" style={{ width: "auto" }} value={num.agent_id ?? ""} onChange={e => handleAttach(num.id, e.target.value || null)}>
                    <option value="">No agent</option>
                    {agents.filter(a => a.is_active).map(a => <option key={a.id} value={a.id}>{a.name}</option>)}
                  </select>
                  <select className="select" style={{ width: "auto" }} value={num.direction ?? "both"} title="Call direction"
                    onChange={async e => {
                      try {
                        const updated = await API.updatePhoneNumber(num.id, { direction: e.target.value });
                        setNumbers(prev => prev.map(n => n.id === num.id ? updated : n));
                        pushToast("Call direction updated");
                      } catch { pushToast("Could not update direction", "error"); }
                    }}>
                    <option value="both">Inbound and outbound</option>
                    <option value="inbound">Inbound only</option>
                    <option value="outbound">Outbound only</option>
                    <option value="none">None (free for another agent)</option>
                  </select>
                  <button className="btn btn-danger btn-sm" onClick={() => handleDelete(num.id)}><Icon name="trash" size={13} />Delete</button>
                </div>
              </div>
            );
          })}
        </div>
      )}

      {showAdd && (
        <div className="modal-backdrop" role="presentation" onClick={() => setShowAdd(false)}>
          <div className="modal" role="presentation" onClick={e => e.stopPropagation()}>
            <div className="modal-head"><h3>Add a number</h3><button className="icon-btn" onClick={() => setShowAdd(false)}><Icon name="x" /></button></div>
            <div className="modal-body">
              <div className="field">
                <label htmlFor="add-number-phone">Phone number (E.164 format) *</label>
                <input id="add-number-phone" className="input" placeholder="+12025550101" value={addPhone} onChange={e => setAddPhone(e.target.value)} />
              </div>
              <div className="field" style={{ marginBottom: accounts.length > 1 ? 14 : 0 }}>
                <label htmlFor="add-number-name">Friendly name (optional)</label>
                <input id="add-number-name" className="input" placeholder="e.g. Support Line" value={addName} onChange={e => setAddName(e.target.value)} />
              </div>
              {accounts.length > 1 && (
                <div className="field" style={{ marginBottom: 0 }}>
                  <label htmlFor="add-number-account">Twilio account</label>
                  <select id="add-number-account" className="select" value={addAccountId} onChange={e => setAddAccountId(e.target.value)}>
                    <option value="">Default account</option>
                    {accounts.map(a => <option key={a.id} value={a.id}>{a.label}</option>)}
                  </select>
                </div>
              )}
              {addError && <div style={{ fontSize: 12, color: "var(--danger)", marginTop: 10 }}>{addError}</div>}
            </div>
            <div className="modal-foot">
              <button className="btn btn-ghost" onClick={() => { setShowAdd(false); setAddPhone(""); setAddName(""); setAddAccountId(""); setAddError(""); }}>Cancel</button>
              <button className="btn btn-primary" onClick={handleAdd} disabled={saving}><Icon name="plus" />{saving ? "Adding..." : "Add number"}</button>
            </div>
          </div>
        </div>
      )}

      {/* --- Plivo - separate section, same patterns as Twilio above --- */}

      <div style={{ fontSize: 12, fontWeight: 600, color: "var(--ink-faint)", textTransform: "uppercase", letterSpacing: 0.4, margin: "28px 0 8px" }}>
        Plivo
      </div>
      <div style={{ display: "flex", flexDirection: "column", gap: 10, marginBottom: 14 }}>
        {plivoAccounts.map(account => {
          const draft = plivoDrafts[account.id] ?? draftFromPlivoAccount(account);
          const isOpen = openPlivoAccountId === account.id;
          return (
            <div key={account.id} className={`card provider-card collapsible${isOpen ? " open" : ""}`}>
              <button className="provider-head" onClick={() => setOpenPlivoAccountId(v => v === account.id ? null : account.id)}>
                <div className="provider-ic">P</div>
                <div style={{ flex: 1 }}>
                  <div className="nm">{account.label || "Plivo account"}</div>
                </div>
                {account.is_default && <span className="pill">Default</span>}
                {account.auth_id
                  ? <span className="pill pill-success"><span className="dot" />Connected</span>
                  : <span className="pill pill-warning">Not configured</span>}
                <Icon name="chevron" className="chv" />
              </button>
              <div className="cv" style={{ padding: "0 18px 18px" }}>
                <div className="field">
                  <label htmlFor={`plivo-label-${account.id}`}>Label</label>
                  <input id={`plivo-label-${account.id}`} className="input" placeholder="e.g. Client A, Sandbox" value={draft.label}
                    onChange={e => updatePlivoDraft(account.id, { label: e.target.value })} />
                </div>
                <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 14, marginBottom: 14 }}>
                  <div className="field">
                    <label htmlFor={`plivo-authid-${account.id}`}>Auth ID</label>
                    <input id={`plivo-authid-${account.id}`} className="input" placeholder="MAXXXXXXXXXXXXXXXXXXXX" value={draft.account_sid}
                      onChange={e => updatePlivoDraft(account.id, { account_sid: e.target.value })} />
                  </div>
                  <div className="field">
                    <label htmlFor={`plivo-token-${account.id}`}>Auth token</label>
                    <input id={`plivo-token-${account.id}`} className="input" type="password" placeholder={account.auth_token_set ? "••••••••" : "Enter auth token"}
                      value={draft.auth_token} onChange={e => updatePlivoDraft(account.id, { auth_token: e.target.value })} />
                  </div>
                </div>
                <ServerBaseUrlField
                  urls={draft.webhook_base_urls}
                  onChange={urls => updatePlivoDraft(account.id, { webhook_base_urls: urls })}
                  hintLabel="We auto-configure the Plivo Application's answer URL for you:"
                  hintPath="/plivo/voice"
                />
                <div style={{ display: "flex", gap: 10, alignItems: "center" }}>
                  <button className="btn btn-primary" onClick={() => handleSavePlivoAccount(account)} disabled={savingPlivoAccountId === account.id}>
                    {savingPlivoAccountId === account.id ? "Saving..." : savedPlivoAccountId === account.id ? "Saved" : "Save"}
                  </button>
                  {!account.is_default && (
                    <button className="btn btn-ghost" onClick={() => handleSetDefaultPlivoAccount(account)}>Set as default</button>
                  )}
                  <button className="btn btn-danger" style={{ marginLeft: "auto" }} onClick={() => handleDeletePlivoAccount(account)}>
                    <Icon name="trash" size={13} />Delete
                  </button>
                </div>
              </div>
            </div>
          );
        })}

        {newPlivoAccount ? (
          <div className="card provider-card collapsible open">
            <div className="provider-head" style={{ cursor: "default" }}>
              <div className="provider-ic">P</div>
              <div style={{ flex: 1 }}><div className="nm">New Plivo account</div></div>
            </div>
            <div className="cv" style={{ padding: "0 18px 18px" }}>
              <div className="field">
                <label htmlFor="new-plivo-label">Label</label>
                <input id="new-plivo-label" className="input" placeholder="e.g. Client A, Sandbox" value={newPlivoAccount.label}
                  onChange={e => setNewPlivoAccount(d => d && ({ ...d, label: e.target.value }))} />
              </div>
              <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 14, marginBottom: 14 }}>
                <div className="field">
                  <label htmlFor="new-plivo-authid">Auth ID</label>
                  <input id="new-plivo-authid" className="input" placeholder="MAXXXXXXXXXXXXXXXXXXXX" value={newPlivoAccount.account_sid}
                    onChange={e => setNewPlivoAccount(d => d && ({ ...d, account_sid: e.target.value }))} />
                </div>
                <div className="field">
                  <label htmlFor="new-plivo-token">Auth token</label>
                  <input id="new-plivo-token" className="input" type="password" placeholder="Enter auth token" value={newPlivoAccount.auth_token}
                    onChange={e => setNewPlivoAccount(d => d && ({ ...d, auth_token: e.target.value }))} />
                </div>
              </div>
              <ServerBaseUrlField
                urls={newPlivoAccount.webhook_base_urls}
                onChange={urls => setNewPlivoAccount(d => d && ({ ...d, webhook_base_urls: urls }))}
                hintLabel="We auto-configure the Plivo Application's answer URL for you:"
                hintPath="/plivo/voice"
              />
              <div style={{ display: "flex", gap: 10 }}>
                <button className="btn btn-primary" onClick={handleCreatePlivoAccount} disabled={savingPlivoAccountId === "new"}>
                  {savingPlivoAccountId === "new" ? "Adding..." : "Add account"}
                </button>
                {plivoAccounts.length > 0 && (
                  <button className="btn btn-ghost" onClick={() => setNewPlivoAccount(null)}>Cancel</button>
                )}
              </div>
            </div>
          </div>
        ) : (
          <button className="btn btn-ghost" style={{ alignSelf: "flex-start" }}
            onClick={() => {
              const def = plivoAccounts.find(a => a.is_default);
              const urls = def ? (def.webhook_base_urls?.length ? def.webhook_base_urls : (def.webhook_base_url ? [def.webhook_base_url] : [""])) : [""];
              setNewPlivoAccount({ ...emptyAccountDraft(), webhook_base_urls: urls });
            }}>
            <Icon name="plus" />Add Plivo account
          </button>
        )}
      </div>

      {!loading && plivoNumbers.length > 0 && (
        <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
          {plivoNumbers.map(num => {
            const attachedAgent = agents.find(a => a.id === num.agent_id);
            const isEditing = editingPlivoId === num.id;
            return (
              <div key={num.id} className="card number-row" style={{ borderTop: "none" }}>
                <div className="number-ic"><Icon name="phone" /></div>
                <div className="number-info">
                  {isEditing ? (
                    <div style={{ display: "flex", gap: 8, marginBottom: 4 }}>
                      <input className="input" style={{ width: 180 }} value={editPlivoName} onChange={e => setEditPlivoName(e.target.value)}
                        onKeyDown={e => { if (e.key === "Enter") void handleEditPlivoName(num.id); if (e.key === "Escape") setEditingPlivoId(null); }} autoFocus />
                      <button className="btn btn-primary btn-sm" onClick={() => handleEditPlivoName(num.id)}>Save</button>
                      <button className="btn btn-ghost btn-sm" onClick={() => setEditingPlivoId(null)}>Cancel</button>
                    </div>
                  ) : (
                    <div className="nm">
                      {num.friendly_name || num.phone_number}
                      {num.friendly_name && <span className="num">{num.phone_number}</span>}
                      <button className="icon-btn" style={{ width: 24, height: 24, border: "none", background: "none" }}
                        onClick={() => { setEditingPlivoId(num.id); setEditPlivoName(num.friendly_name ?? ""); }} title="Edit name">
                        <Icon name="edit" size={12} />
                      </button>
                    </div>
                  )}
                  <div className="sub">{attachedAgent ? <>Connected to <b>{attachedAgent.name}</b></> : "Not connected to any agent"}</div>
                </div>
                <div className="number-actions">
                  {plivoAccounts.length > 1 && (
                    <select className="select" style={{ width: "auto" }} value={num.plivo_account_id ?? ""}
                      onChange={e => handlePlivoAccountAssign(num.id, e.target.value)} title="Plivo account">
                      <option value="">Default account</option>
                      {plivoAccounts.map(a => <option key={a.id} value={a.id}>{a.label}</option>)}
                    </select>
                  )}
                  <select className="select" style={{ width: "auto" }} value={num.agent_id ?? ""} onChange={e => handleAttachPlivo(num.id, e.target.value || null)}>
                    <option value="">No agent</option>
                    {agents.filter(a => a.is_active).map(a => <option key={a.id} value={a.id}>{a.name}</option>)}
                  </select>
                  <select className="select" style={{ width: "auto" }} value={num.direction ?? "both"} title="Call direction"
                    onChange={async e => {
                      try {
                        const updated = await API.updatePlivoPhoneNumber(num.id, { direction: e.target.value });
                        setPlivoNumbers(prev => prev.map(n => n.id === num.id ? updated : n));
                        pushToast("Call direction updated");
                      } catch { pushToast("Could not update direction", "error"); }
                    }}>
                    <option value="both">Inbound and outbound</option>
                    <option value="inbound">Inbound only</option>
                    <option value="outbound">Outbound only</option>
                    <option value="none">None (free for another agent)</option>
                  </select>
                  <button className="btn btn-danger btn-sm" onClick={() => handleDeletePlivo(num.id)}><Icon name="trash" size={13} />Delete</button>
                </div>
              </div>
            );
          })}
        </div>
      )}
      {!loading && plivoNumbers.length === 0 && (
        <div className="empty"><div className="ic"><Icon name="phone" /></div><p>No Plivo numbers yet.</p><p>Add a Plivo number to connect it to an agent.</p></div>
      )}

      {showAddPlivo && (
        <div className="modal-backdrop" role="presentation" onClick={() => setShowAddPlivo(false)}>
          <div className="modal" role="presentation" onClick={e => e.stopPropagation()}>
            <div className="modal-head"><h3>Add a Plivo number</h3><button className="icon-btn" onClick={() => setShowAddPlivo(false)}><Icon name="x" /></button></div>
            <div className="modal-body">
              <div className="field">
                <label htmlFor="add-plivo-phone">Phone number (E.164 format) *</label>
                <input id="add-plivo-phone" className="input" placeholder="+12025550101" value={addPlivoPhone} onChange={e => setAddPlivoPhone(e.target.value)} />
              </div>
              <div className="field" style={{ marginBottom: plivoAccounts.length > 1 ? 14 : 0 }}>
                <label htmlFor="add-plivo-name">Friendly name (optional)</label>
                <input id="add-plivo-name" className="input" placeholder="e.g. Support Line" value={addPlivoName} onChange={e => setAddPlivoName(e.target.value)} />
              </div>
              {plivoAccounts.length > 1 && (
                <div className="field" style={{ marginBottom: 0 }}>
                  <label htmlFor="add-plivo-account">Plivo account</label>
                  <select id="add-plivo-account" className="select" value={addPlivoAccountId} onChange={e => setAddPlivoAccountId(e.target.value)}>
                    <option value="">Default account</option>
                    {plivoAccounts.map(a => <option key={a.id} value={a.id}>{a.label}</option>)}
                  </select>
                </div>
              )}
              {addPlivoError && <div style={{ fontSize: 12, color: "var(--danger)", marginTop: 10 }}>{addPlivoError}</div>}
            </div>
            <div className="modal-foot">
              <button className="btn btn-ghost" onClick={() => { setShowAddPlivo(false); setAddPlivoPhone(""); setAddPlivoName(""); setAddPlivoAccountId(""); setAddPlivoError(""); }}>Cancel</button>
              <button className="btn btn-primary" onClick={handleAddPlivo} disabled={savingPlivo}><Icon name="plus" />{savingPlivo ? "Adding..." : "Add number"}</button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

/* ---------------------------------------------------------------------------
   Integrations view (Google Calendar connection, mirrors the provider-card
   style of the Twilio/Plivo sections in PhoneNumbersView)
--------------------------------------------------------------------------- */

function IntegrationsView() {
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState(false);
  const [connected, setConnected] = useState(false);
  const [email, setEmail] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [confirmDisconnect, setConfirmDisconnect] = useState(false);
  const [testing, setTesting] = useState(false);
  const [testResult, setTestResult] = useState<{ ok: boolean; message: string } | null>(null);

  useEffect(() => { void load(); }, []);

  const load = async () => {
    setLoading(true); setLoadError(false);
    try {
      const s = await API.googleCalendarStatus();
      setConnected(s.connected); setEmail(s.email);
    } catch {
      setLoadError(true);
    }
    setLoading(false);
  };

  const handleConnect = async () => {
    setBusy(true);
    try {
      const { auth_url } = await API.googleCalendarConnect();
      window.location.href = auth_url;
    } catch (e: unknown) {
      pushToast(e instanceof Error ? e.message : "Could not start Google sign-in", "error");
      setBusy(false);
    }
  };

  const handleDisconnect = async () => {
    setBusy(true);
    try {
      await API.googleCalendarDisconnect();
      setConnected(false); setEmail(null); setConfirmDisconnect(false); setTestResult(null);
      pushToast("Google Calendar disconnected and stored access deleted");
    } catch (e: unknown) {
      pushToast(e instanceof Error ? e.message : "Could not disconnect", "error");
    }
    setBusy(false);
  };

  const handleTest = async () => {
    setTesting(true); setTestResult(null);
    try {
      const r = await API.googleCalendarTest();
      if (r.ok) {
        setTestResult({
          ok: true,
          message: `Integration working. Google Calendar responded for ${r.email || "your account"}: `
            + `${r.busy_events_next_24h ?? 0} busy slot${(r.busy_events_next_24h ?? 0) === 1 ? "" : "s"} in the next 24 hours.`,
        });
      } else {
        setTestResult({ ok: false, message: r.error || "The integration test failed." });
      }
    } catch (e: unknown) {
      setTestResult({ ok: false, message: e instanceof Error ? e.message : "The integration test failed." });
    }
    setTesting(false);
  };

  return (
    <div className="view">
      <div className="view-head">
        <div>
          <h1 className="view-title">Integrations</h1>
          <p className="view-sub">Connect external services your agents can use on calls.</p>
        </div>
      </div>

      <div style={{ fontSize: 12, fontWeight: 600, color: "var(--ink-faint)", textTransform: "uppercase", letterSpacing: 0.4, marginBottom: 8 }}>
        Calendar
      </div>
      <div className="card provider-card" style={{ padding: 18 }}>
        <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
          <div className="provider-ic">G</div>
          <div style={{ flex: 1, minWidth: 0 }}>
            <div className="nm">Google Calendar</div>
            <div style={{ fontSize: 12, color: "var(--ink-muted)", marginTop: 2 }}>
              {loading ? "Checking connection..."
                : loadError ? "Could not reach the server to check the connection."
                : connected ? <>Connected as <strong>{email ?? "your Google account"}</strong></>
                : "Lets agents check your availability and book meetings during calls."}
            </div>
          </div>
          {!loading && !loadError && (connected
            ? <span className="pill pill-success"><span className="dot" />Connected</span>
            : <span className="pill pill-warning">Not connected</span>)}
        </div>

        <div style={{ display: "flex", gap: 10, alignItems: "center", marginTop: 14 }}>
          {!loading && loadError && (
            <button className="btn btn-ghost" onClick={load}>Retry</button>
          )}
          {!loading && !loadError && !connected && (
            <button className="btn btn-primary" onClick={handleConnect} disabled={busy}>
              {busy ? "Opening Google..." : "Connect Google Calendar"}
            </button>
          )}
          {!loading && connected && (
            confirmDisconnect ? (
              <>
                <span style={{ fontSize: 12.5, color: "var(--ink-muted)" }}>
                  This revokes access at Google and deletes the stored connection.
                </span>
                <button className="btn btn-ghost" onClick={() => setConfirmDisconnect(false)}>Cancel</button>
                <button className="btn btn-danger" onClick={handleDisconnect} disabled={busy}>
                  {busy ? "Removing..." : "Yes, disconnect and delete"}
                </button>
              </>
            ) : (
              <>
                <button className="btn btn-primary" onClick={handleTest} disabled={testing}>
                  {testing ? "Testing..." : "Test connection"}
                </button>
                <button className="btn btn-ghost" onClick={() => setConfirmDisconnect(true)}>Disconnect</button>
              </>
            )
          )}
        </div>

        {testResult && (
          <div className="card" style={{
            marginTop: 12, padding: "10px 14px",
            borderColor: testResult.ok ? "var(--accent)" : "var(--danger)",
          }}>
            <div style={{ fontSize: 13, color: testResult.ok ? "var(--ink)" : "var(--danger)" }}>
              {testResult.ok ? "✓ " : "✕ "}{testResult.message}
            </div>
            {!testResult.ok && (
              <div style={{ fontSize: 12, color: "var(--ink-muted)", marginTop: 4 }}>
                If this keeps failing, disconnect and connect the calendar again.
              </div>
            )}
          </div>
        )}

        {!loading && connected && (
          <div style={{ fontSize: 12, color: "var(--ink-muted)", marginTop: 10 }}>
            Turn on <strong>Meeting booking</strong> inside any agent to let it book into this calendar.
          </div>
        )}
      </div>
    </div>
  );
}

function FeedbackView({ agents }: { agents: Agent[] }) {
  const [items, setItems] = useState<Feedback[]>([]);
  const [loading, setLoading] = useState(true);
  const [showModal, setShowModal] = useState(false);

  const load = async () => {
    setLoading(true);
    try { setItems(await API.myFeedback()); } catch { /* ignore */ }
    setLoading(false);
  };

  useEffect(() => { void load(); }, []);

  return (
    <div className="view">
      <div className="view-head">
        <div>
          <h1 className="view-title">Report an Issue</h1>
          <p className="view-sub">Report a problem or share feedback - our team reviews every report.</p>
        </div>
        <button className="btn btn-primary" onClick={() => setShowModal(true)}>
          <Icon name="flag" /> New report
        </button>
      </div>

      {loading ? (
        <div className="empty"><p>Loading...</p></div>
      ) : items.length === 0 ? (
        <div className="empty"><p>You haven&apos;t reported anything yet.</p></div>
      ) : (
        <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
          {items.map(item => (
            <div key={item.id} className="card" style={{ padding: "14px 16px" }}>
              <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 6, flexWrap: "wrap" }}>
                <span className={`pill ${item.type === "issue" ? "pill-danger" : "pill-success"}`}>
                  {item.type === "issue" ? "Issue" : "Feedback"}
                </span>
                <span className={`pill ${item.status === "open" ? "pill-warning" : "pill-neutral"}`}>
                  {item.status === "open" ? "Open" : "Resolved"}
                </span>
                {item.agent_name && <span className="pill pill-neutral">{item.agent_name}</span>}
              </div>
              <p style={{ fontSize: 13.5, color: "var(--ink)", lineHeight: 1.5, whiteSpace: "pre-wrap" }}>{item.message}</p>
              <p style={{ fontSize: 12, color: "var(--ink-muted)", marginTop: 6 }}>
                {new Date(item.created_at).toLocaleString()}
              </p>
            </div>
          ))}
        </div>
      )}

      {showModal && (
        <FeedbackModal onClose={() => setShowModal(false)} agents={agents} onSubmitted={load} />
      )}
    </div>
  );
}

/* ---------------------------------------------------------------------------
   Help & Guide view
--------------------------------------------------------------------------- */

interface HelpTopic {
  id: View;
  icon: string;
  title: string;
  summary: string;
  steps: string[];
}

const HELP_TOPICS: HelpTopic[] = [
  {
    id: "agents",
    icon: "grid",
    title: "Agents",
    summary: "Build and manage the voice agents that answer your calls. Each agent has its own prompt, voice behavior, and call-handling rules.",
    steps: [
      "Click \"New agent\" on this tab, give it a name, and pick a starting prompt template or write your own.",
      "System prompt: describes the agent's personality and what it should handle. Use a template chip for a quick start, then edit freely.",
      "Custom functions: \"End call\" lets the agent hang up on its own once the conversation is genuinely done, and \"Smart responses\" tunes answer length and follow-up questions - both on by default, and can be turned off. Add your own custom function (name, URL, method, parameters) for things like looking up an order or checking stock.",
      "Knowledge base: pick documents from your Knowledge Base tab to attach, then write (or auto-suggest) instructions for how the agent should use them during a call.",
      "First words: choose whether the agent speaks first with a custom opening line, or waits for the caller to speak first.",
      "Filler phrases: short lines the agent says while it is looking something up, one per line, so there is no dead air on the call.",
      "Background ambience: a faint looping sound under the agent's voice (silent while the caller is talking) - works on phone calls and the browser widget.",
      "Meeting booking: turn this on to let the agent check Google Calendar and book meetings for callers. Connect Google Calendar in Integrations first, then set meeting length, buffer time, timezone, bookable hours, and any booking rules.",
      "Phone numbers: attach a Twilio or Plivo number to this agent from its own Phone numbers section, or from the Phone Numbers tab.",
      "Test it first: open the agent and use the Audio or Chat test dock to talk or type with it live, before ever putting it on a real phone number.",
      "Toggle the agent live or paused any time - a paused agent stops taking calls immediately.",
    ],
  },
  {
    id: "knowledge-base",
    icon: "book",
    title: "Knowledge Base",
    summary: "Your personal document library (PDF, DOCX, TXT). Upload reference material here, then attach it to whichever agents should use it.",
    steps: [
      "Drop a file into the dropzone on this tab, or click it to browse. The page shows the per-file size limit and your total storage used.",
      "Supported formats: PDF, DOCX, and TXT only.",
      "A document you upload is private to your account and shared across all your agents - you choose per agent which documents it actually uses.",
      "To use a document: open the agent, go to its \"Knowledge base\" section, click \"Choose documents...\" and select it from the list.",
      "After selecting documents, add \"KB instructions\" telling the agent how to use them on a call, or click \"Suggest instructions\" to auto-generate a starting point from what you attached.",
      "Delete a document from this tab any time - it is removed everywhere it was attached.",
    ],
  },
  {
    id: "sessions",
    icon: "activity",
    title: "Call Analytics",
    summary: "Every voice conversation your agents have had - outcomes, sentiment, and why calls failed when they did.",
    steps: [
      "The top of the page shows total calls, completed calls, failed/busy/no-answer calls, and an overall success rate.",
      "Filter by status (All, Completed, No conversation, Failed) or narrow to a single agent using the dropdown.",
      "Click any call card to open its full transcript.",
      "A failed call shows its failure reason right on the card, so you can see what went wrong without opening it.",
      "Sentiment (and the dominant emotion, when detected) is shown per call - a quick way to spot an agent whose prompt or knowledge base needs work.",
    ],
  },
  {
    id: "phone-numbers",
    icon: "phone",
    title: "Phone Numbers",
    summary: "Connect a real phone number to an agent so it can take calls.",
    steps: [
      "Click \"Add Twilio number\" (or add a Plivo number) and enter it in E.164 format, e.g. +12025550101, plus an optional friendly name.",
      "Attach the number to an agent from the dropdown next to it - only live (active) agents appear in that list.",
      "Set the call direction per number: inbound only, outbound only, both, or none (to free it up for another agent).",
      "If you manage more than one Twilio or Plivo account, assign each number to the right account from its own dropdown.",
      "Rename or delete a number any time from this list.",
    ],
  },
  {
    id: "integrations",
    icon: "zap",
    title: "Integrations",
    summary: "Connect external services your agents can use on calls - currently Google Calendar, for meeting booking.",
    steps: [
      "Click Connect and sign in with the Google account your agents should check and book meetings on.",
      "Click \"Test\" to confirm the connection works (it checks for busy slots in the next 24 hours) before relying on it in a live call.",
      "Once connected, turn on \"Meeting booking\" in any agent's own section to let that agent book meetings on this calendar.",
      "Disconnect any time - this deletes the stored access for that Google account from your records.",
    ],
  },
  {
    id: "feedback",
    icon: "flag",
    title: "Report an Issue",
    summary: "Found a bug or have feedback on an agent or call? Send it here - the team reviews every report.",
    steps: [
      "Click \"New report\" and choose the type: Issue (something broken) or Feedback (a suggestion or comment).",
      "Pick the agent it relates to, if any, and describe what happened in as much detail as you can.",
      "Each report is tracked as Open or Resolved, and the agent tag stays attached so you can see which agents get reported on most.",
    ],
  },
];

const QUICK_START: { title: string; detail: string }[] = [
  { title: "Create an agent", detail: "Agents tab - New agent, then write or template a prompt." },
  { title: "Give it knowledge", detail: "Knowledge Base tab - upload docs, then attach them on the agent." },
  { title: "Connect a number", detail: "Phone Numbers tab - add a Twilio/Plivo number and attach the agent." },
  { title: "Wire up integrations", detail: "Integrations tab - connect Google Calendar if the agent books meetings." },
  { title: "Test it live", detail: "Open the agent and use the Audio/Chat test dock before going live." },
  { title: "Go live and watch it", detail: "Toggle the agent live, then track calls in Call Analytics." },
];

function HelpView({ onGoTo }: { onGoTo: (v: View) => void }) {
  return (
    <div className="view">
      <div className="view-head">
        <div>
          <h1 className="view-title">Help &amp; Guide</h1>
          <p className="view-sub">What each tab does, and how to use it - step by step.</p>
        </div>
      </div>

      <div className="card" style={{ padding: "16px 18px", marginBottom: 16 }}>
        <div style={{ fontSize: 12, fontWeight: 700, color: "var(--ink-faint)", textTransform: "uppercase", letterSpacing: 0.4, marginBottom: 12 }}>
          Quick start - setting up your first agent
        </div>
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))", gap: 12 }}>
          {QUICK_START.map((step, i) => (
            <div key={step.title} style={{ display: "flex", gap: 10, alignItems: "flex-start" }}>
              <span style={{
                width: 22, height: 22, borderRadius: "50%", background: "var(--accent-soft)", color: "var(--accent-strong)",
                fontSize: 11.5, fontWeight: 700, display: "flex", alignItems: "center", justifyContent: "center", flex: "none", marginTop: 1,
              }}>{i + 1}</span>
              <div>
                <div style={{ fontSize: 13, fontWeight: 600, color: "var(--ink)" }}>{step.title}</div>
                <div style={{ fontSize: 12, color: "var(--ink-muted)", lineHeight: 1.4, marginTop: 2 }}>{step.detail}</div>
              </div>
            </div>
          ))}
        </div>
      </div>

      <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
        {HELP_TOPICS.map(topic => (
          <div key={topic.id} className="card" style={{ padding: "18px 20px" }}>
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 10, marginBottom: 10 }}>
              <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
                <div className="stat-icon" style={{ width: 30, height: 30, background: "var(--accent-soft)", color: "var(--accent-strong)" }}>
                  <Icon name={topic.icon} />
                </div>
                <b style={{ fontSize: 15 }}>{topic.title}</b>
              </div>
              <button className="link-btn" onClick={() => onGoTo(topic.id)}>Open tab <Icon name="chevron" size={11} style={{ display: "inline", verticalAlign: "-1px", transform: "rotate(-90deg)" }} /></button>
            </div>
            <p style={{ fontSize: 13.5, color: "var(--ink)", lineHeight: 1.55, marginBottom: 12, paddingLeft: 40 }}>{topic.summary}</p>

            <div style={{ fontSize: 11.5, fontWeight: 700, color: "var(--ink-faint)", textTransform: "uppercase", letterSpacing: 0.4, marginBottom: 8, paddingLeft: 40 }}>
              How to use it
            </div>
            <div style={{ display: "flex", flexDirection: "column", gap: 8, paddingLeft: 40 }}>
              {topic.steps.map((step, i) => (
                <div key={i} style={{ display: "flex", gap: 10, alignItems: "flex-start" }}>
                  <span style={{
                    width: 19, height: 19, borderRadius: "50%", background: "var(--surface-2)", color: "var(--ink-2)",
                    fontSize: 10.5, fontWeight: 700, display: "flex", alignItems: "center", justifyContent: "center", flex: "none", marginTop: 1,
                  }}>{i + 1}</span>
                  <span style={{ fontSize: 13, color: "var(--ink-muted)", lineHeight: 1.5 }}>{step}</span>
                </div>
              ))}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}

/* ---------------------------------------------------------------------------
   Main page
--------------------------------------------------------------------------- */

export default function AgentsPage() {
  const router = useRouter();
  const { isDark, toggle: toggleTheme, mode } = useConsoleMode();
  const [view, setView] = useState<View>("agents");
  const [agents, setAgents] = useState<Agent[]>([]);
  const [selectedAgent, setSelectedAgent] = useState<Agent | null>(null);
  const [loading, setLoading] = useState(true);
  const [showCreate, setShowCreate] = useState(false);
  const [showAccount, setShowAccount] = useState(false);
  const [query, setQuery] = useState("");

  useEffect(() => {
    if (typeof window !== "undefined" && !localStorage.getItem("access_token")) {
      router.replace("/signin"); return;
    }
    void loadAgents();
    // Landing back from the Google OAuth redirect: show the outcome and open
    // the Integrations view, then clean the query string from the URL.
    const params = new URLSearchParams(window.location.search);
    const gcal = params.get("google_calendar");
    if (gcal) {
      if (gcal === "connected") pushToast("Google Calendar connected");
      else if (gcal === "denied") pushToast("Google Calendar connection was cancelled", "error");
      else pushToast("Google Calendar connection failed - try again", "error");
      setView("integrations");
      params.delete("google_calendar");
      const qs = params.toString();
      window.history.replaceState({}, "", window.location.pathname + (qs ? `?${qs}` : ""));
    }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const loadAgents = async () => {
    setLoading(true);
    try { setAgents(await API.agents()); } catch { /* ignore */ }
    setLoading(false);
  };

  const handleToggle = async (id: string, active: boolean) => {
    try {
      const updated = await API.updateAgent(id, { is_active: active });
      setAgents(ag => ag.map(a => a.id === id ? updated : a));
      if (selectedAgent?.id === id) setSelectedAgent(updated);
      pushToast(`${updated.name} is ${active ? "live" : "paused"}`);
    } catch (e) {
      pushToast((e as Error).message ?? "Failed to update agent status", "error");
    }
  };

  const handleSignOut = () => { clearTokens(); router.replace("/signin"); };

  // Read client-only to avoid a server/client hydration mismatch (localStorage is unavailable during SSR).
  const [userEmail, setUserEmail] = useState("");
  const [userName, setUserName] = useState("Account");
  useEffect(() => {
    const u = getUser();
    const email = u?.email ?? "";
    setUserEmail(email);
    setUserName(u?.full_name || email.split("@")[0] || "Account");
  }, []);

  const crumbMap: Record<View, string> = {
    agents: "Agents", "knowledge-base": "Knowledge Base", sessions: "Call Analytics", "phone-numbers": "Phone Numbers",
    integrations: "Integrations", feedback: "Report an Issue", help: "Help & Guide",
  };

  const goTo = (v: View) => { setView(v); setSelectedAgent(null); setQuery(""); };

  return (
    <div className="lumenc app-shell" data-mode={mode || undefined}>
      <IconSprite />
      <Rail view={view} onView={goTo} agentCount={agents.length} userEmail={userEmail} userName={userName} onOpenAccount={() => setShowAccount(true)} />
      <div className="main">
        <Topbar
          crumb={crumbMap[view]}
          search={view === "agents" && !selectedAgent ? { value: query, onChange: setQuery, placeholder: "Search agents" } : undefined}
          isDark={isDark} onToggleTheme={toggleTheme}
          userEmail={userEmail} onOpenAccount={() => setShowAccount(true)}
        />
        <div className="view-scroll">
          {view === "agents" && (
            selectedAgent ? (
              <AgentDetail agent={selectedAgent} onBack={() => setSelectedAgent(null)}
                onUpdate={updated => { setAgents(ag => ag.map(a => a.id === updated.id ? updated : a)); setSelectedAgent(updated); }}
                onDuplicate={dup => { setAgents(ag => [...ag, dup]); setSelectedAgent(dup); }}
                onGoToKb={() => { setSelectedAgent(null); setView("knowledge-base"); }}
                onGoToIntegrations={() => { setSelectedAgent(null); setView("integrations"); }}
              />
            ) : loading ? (
              <div className="view"><div className="empty"><p>Loading agents...</p></div></div>
            ) : (
              <AgentsGrid agents={agents} query={query} onSelect={setSelectedAgent} onToggle={handleToggle} onCreateClick={() => setShowCreate(true)} />
            )
          )}

          {view === "knowledge-base" && <KnowledgeBaseView />}
          {view === "sessions" && <SessionsView agents={agents} />}
          {view === "phone-numbers" && <PhoneNumbersView agents={agents} />}
          {view === "integrations" && <IntegrationsView />}
          {view === "feedback" && <FeedbackView agents={agents} />}
          {view === "help" && <HelpView onGoTo={goTo} />}
        </div>
      </div>

      <TabBar view={view} onView={goTo} onMore={() => setShowAccount(true)} />

      {showCreate && (
        <CreateAgentModal
          onClose={() => setShowCreate(false)}
          onCreate={agent => { setAgents(ag => [...ag, agent]); setShowCreate(false); setSelectedAgent(agent); }}
        />
      )}
      {showAccount && (
        <AccountModal onClose={() => setShowAccount(false)} userName={userName} userEmail={userEmail} agents={agents} onSignOut={handleSignOut} />
      )}
      <ToastHost />
    </div>
  );
}
