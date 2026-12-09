const BASE = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8004";

// ── Token refresh helper (inline to avoid circular import with auth.ts) ────────
async function _tryRefreshTokens(): Promise<string | null> {
  if (typeof window === "undefined") return null;
  const rt = localStorage.getItem("refresh_token");
  if (!rt) {
    _redirectToSignIn();
    return null;
  }
  try {
    const res = await fetch(`${BASE}/auth/refresh`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ refresh_token: rt }),
    });
    if (!res.ok) {
      _redirectToSignIn();
      return null;
    }
    const data = await res.json();
    localStorage.setItem("access_token", data.access_token);
    localStorage.setItem("refresh_token", data.refresh_token);
    return data.access_token as string;
  } catch {
    return null;
  }
}

function _redirectToSignIn() {
  if (typeof window === "undefined") return;
  localStorage.removeItem("access_token");
  localStorage.removeItem("refresh_token");
  // Only redirect if not already on an auth page
  const path = window.location.pathname;
  if (!path.startsWith("/signin") && !path.startsWith("/signup") && !path.startsWith("/auth")) {
    window.location.replace("/signin");
  }
}

export const API = {
  base: BASE,
  ws: BASE.replace(/^http/, "ws"),

  async request<T>(path: string, init?: RequestInit): Promise<T> {
    const token = typeof window !== "undefined" ? localStorage.getItem("access_token") : null;
    const makeReq = (tok: string | null) =>
      fetch(`${BASE}${path}`, {
        ...init,
        headers: {
          "Content-Type": "application/json",
          ...(tok ? { Authorization: `Bearer ${tok}` } : {}),
          ...init?.headers,
        },
      });

    let res = await makeReq(token);

    // Auto-refresh on 401 and retry once
    if (res.status === 401) {
      const newToken = await _tryRefreshTokens();
      if (newToken) {
        res = await makeReq(newToken);
      } else {
        throw new Error("Session expired. Please sign in again.");
      }
    }

    if (!res.ok) {
      let detail = `Request failed (${res.status})`;
      try {
        const data = await res.json();
        detail = data.detail ?? data.error ?? data.message ?? detail;
      } catch { /* not JSON */ }
      throw new Error(detail);
    }
    if (res.status === 204) return undefined as T;
    const text = await res.text();
    if (!text) return undefined as T;
    return JSON.parse(text) as T;
  },

  async upload<T>(path: string, formData: FormData): Promise<T> {
    const token = typeof window !== "undefined" ? localStorage.getItem("access_token") : null;
    const makeReq = (tok: string | null) =>
      fetch(`${BASE}${path}`, {
        method: "POST",
        headers: tok ? { Authorization: `Bearer ${tok}` } : {},
        body: formData,
      });

    let res = await makeReq(token);

    // Auto-refresh on 401 and retry once
    if (res.status === 401) {
      const newToken = await _tryRefreshTokens();
      if (newToken) {
        res = await makeReq(newToken);
      } else {
        throw new Error("Session expired. Please sign in again.");
      }
    }

    if (!res.ok) {
      let detail = `Upload failed (${res.status})`;
      try {
        const data = await res.json();
        detail = data.detail ?? data.error ?? data.message ?? detail;
      } catch { /* not JSON */ }
      throw new Error(detail);
    }
    return res.json() as Promise<T>;
  },

  // Auth
  signUp: (email: string, password: string, full_name?: string) =>
    API.request<{ access_token?: string; refresh_token?: string; user?: User; message?: string }>(
      "/auth/signup", { method: "POST", body: JSON.stringify({ email, password, full_name }) }
    ),

  signIn: (email: string, password: string) =>
    API.request<{ access_token: string; refresh_token: string; user: User }>(
      "/auth/signin", { method: "POST", body: JSON.stringify({ email, password }) }
    ),

  signOut: () => API.request("/auth/signout", { method: "POST" }),

  guestLogin: (name: string, email: string) =>
    API.request<{ access_token: string; refresh_token: string; user: User }>(
      "/auth/guest", { method: "POST", body: JSON.stringify({ name, email }) }
    ),

  forgotPassword: (email: string) =>
    API.request<{ message: string }>("/auth/forgot-password", { method: "POST", body: JSON.stringify({ email }) }),

  verifyOtp: (email: string, token: string, password: string) =>
    API.request<{ message: string }>("/auth/verify-otp", { method: "POST", body: JSON.stringify({ email, token, password }) }),

  verifySignupOtp: (email: string, token: string) =>
    API.request<{ access_token: string; refresh_token: string; user: User }>(
      "/auth/verify-signup-otp", { method: "POST", body: JSON.stringify({ email, token }) }
    ),

  refresh: (refresh_token: string) =>
    API.request<{ access_token: string; refresh_token: string }>(
      "/auth/refresh", { method: "POST", body: JSON.stringify({ refresh_token }) }
    ),

  me: () => API.request<User>("/api/me"),

  // Conversations (voice sessions)
  conversations: () => API.request<Conversation[]>("/api/conversations"),
  messages: (id: string) => API.request<Message[]>(`/api/conversations/${id}/messages`),
  conversationQA: (id: string) => API.request<ConversationQA>(`/api/conversations/${id}/qa`),

  // Agents
  agents: () => API.request<Agent[]>("/api/agents"),
  createAgent: (data: { name: string; description?: string; system_prompt?: string; barge_in_sensitivity?: number }) =>
    API.request<Agent>("/api/agents", { method: "POST", body: JSON.stringify(data) }),
  getAgent: (id: string) => API.request<Agent>(`/api/agents/${id}`),
  updateAgent: (id: string, data: Partial<Agent>) =>
    API.request<Agent>(`/api/agents/${id}`, { method: "PUT", body: JSON.stringify(data) }),
  deleteAgent: (id: string) =>
    API.request<void>(`/api/agents/${id}`, { method: "DELETE" }),
  duplicateAgent: (id: string) =>
    API.request<Agent>(`/api/agents/${id}/duplicate`, { method: "POST" }),

  // Agent documents
  agentDocuments: (agentId: string) =>
    API.request<{ documents: AgentDocument[]; storage_used_bytes: number; storage_limit_bytes: number }>(
      `/api/agents/${agentId}/documents`
    ),
  uploadDocument: (agentId: string, file: File, scope: "personal" | "global") => {
    const fd = new FormData();
    fd.append("file", file);
    fd.append("scope", scope);
    return API.upload<AgentDocument>(`/api/agents/${agentId}/documents`, fd);
  },
  deleteDocument: (agentId: string, docId: string) =>
    API.request<void>(`/api/agents/${agentId}/documents/${docId}`, { method: "DELETE" }),

  // Agent background ambience
  uploadAgentAmbience: (agentId: string, file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    return API.upload<Agent>(`/api/agents/${agentId}/ambience-upload`, fd);
  },
  deleteAgentAmbience: (agentId: string) =>
    API.request<void>(`/api/agents/${agentId}/ambience-upload`, { method: "DELETE" }),
  async previewAgentAmbience(agentId: string, preset: string): Promise<Blob> {
    const token = typeof window !== "undefined" ? localStorage.getItem("access_token") : null;
    const res = await fetch(`${BASE}/api/agents/${agentId}/ambience-preview?preset=${encodeURIComponent(preset)}`, {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    });
    if (!res.ok) {
      let detail = `Preview failed (${res.status})`;
      try { const d = await res.json(); detail = d.detail ?? detail; } catch { /* not JSON */ }
      throw new Error(detail);
    }
    return res.blob();
  },

  // Agent Functions
  agentFunctions: (agentId: string) =>
    API.request<AgentFunction[]>(`/api/agents/${agentId}/functions`),
  createAgentFunction: (agentId: string, data: Omit<AgentFunction, "id" | "agent_id" | "created_at">) =>
    API.request<AgentFunction>(`/api/agents/${agentId}/functions`, { method: "POST", body: JSON.stringify(data) }),
  updateAgentFunction: (agentId: string, funcId: string, data: Partial<Omit<AgentFunction, "id" | "agent_id" | "created_at">>) =>
    API.request<AgentFunction>(`/api/agents/${agentId}/functions/${funcId}`, { method: "PUT", body: JSON.stringify(data) }),
  deleteAgentFunction: (agentId: string, funcId: string) =>
    API.request<void>(`/api/agents/${agentId}/functions/${funcId}`, { method: "DELETE" }),

  // User Knowledge Base
  userKbDocuments: () =>
    API.request<{ documents: UserDocument[]; storage_used_bytes: number; storage_limit_bytes: number }>("/api/user-kb/documents"),
  uploadUserKbDocument: (file: File, displayName?: string) => {
    const fd = new FormData();
    fd.append("file", file);
    fd.append("display_name", displayName ?? file.name);
    return API.upload<UserDocument>("/api/user-kb/documents", fd);
  },
  deleteUserKbDocument: (docId: string) =>
    API.request<void>(`/api/user-kb/documents/${docId}`, { method: "DELETE" }),

  // KB permissions
  myKbPermission: () => API.request<{ can_upload_global_kb: boolean }>("/api/kb/my-permission"),
  requestKbAccess: (user_email: string) =>
    API.request("/api/kb/request-access", { method: "POST", body: JSON.stringify({ user_email }) }),

  // HR Manager
  hrCandidates: () => API.request<HRCandidate[]>("/api/hr/candidates"),
  createCandidate: (data: Omit<HRCandidate, "id" | "user_id" | "created_at" | "resume_file_name">) =>
    API.request<HRCandidate>("/api/hr/candidates", { method: "POST", body: JSON.stringify(data) }),
  updateCandidate: (id: string, data: Partial<Omit<HRCandidate, "id" | "user_id" | "created_at">>) =>
    API.request<HRCandidate>(`/api/hr/candidates/${id}`, { method: "PUT", body: JSON.stringify(data) }),
  deleteCandidate: (id: string) =>
    API.request<void>(`/api/hr/candidates/${id}`, { method: "DELETE" }),
  uploadCandidateResume: (candidateId: string, file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    return API.upload<HRCandidate>(`/api/hr/candidates/${candidateId}/resume`, fd);
  },
  hrInterviews: () => API.request<HRInterview[]>("/api/hr/interviews"),
  createInterview: (data: { candidate_id: string; agent_id: string; scheduled_at: string; call_lead_minutes: number; specific_questions?: string }) =>
    API.request<HRInterview>("/api/hr/interviews", { method: "POST", body: JSON.stringify(data) }),
  updateInterview: (id: string, data: Partial<{ scheduled_at: string; call_lead_minutes: number; specific_questions: string; agent_id: string; status: string }>) =>
    API.request<HRInterview>(`/api/hr/interviews/${id}`, { method: "PUT", body: JSON.stringify(data) }),
  deleteInterview: (id: string) =>
    API.request<void>(`/api/hr/interviews/${id}`, { method: "DELETE" }),

  // HR Call Campaigns
  campaigns: () => API.request<Campaign[]>("/api/hr/campaigns"),
  createCampaign: (data: {
    agent_id: string; name: string; questions: CampaignQuestion[];
    max_retry_attempts?: number; retry_delay_minutes?: number; failed_retry_delay_minutes?: number;
    call_gap_minutes?: number;
  }) => API.request<Campaign>("/api/hr/campaigns", { method: "POST", body: JSON.stringify(data) }),
  updateCampaign: (id: string, data: Partial<Omit<Campaign, "id" | "user_id" | "created_at">>) =>
    API.request<Campaign>(`/api/hr/campaigns/${id}`, { method: "PUT", body: JSON.stringify(data) }),
  deleteCampaign: (id: string) =>
    API.request<void>(`/api/hr/campaigns/${id}`, { method: "DELETE" }),
  campaignCandidates: (campaignId: string) =>
    API.request<CampaignCandidate[]>(`/api/hr/campaigns/${campaignId}/candidates`),
  addCampaignCandidates: (campaignId: string, candidateIds: string[]) =>
    API.request<CampaignCandidate[]>(`/api/hr/campaigns/${campaignId}/candidates`, {
      method: "POST", body: JSON.stringify({ candidate_ids: candidateIds }),
    }),
  removeCampaignCandidate: (campaignId: string, campaignCandidateId: string) =>
    API.request<void>(`/api/hr/campaigns/${campaignId}/candidates/${campaignCandidateId}`, { method: "DELETE" }),
  campaignAnswers: (campaignCandidateId: string) =>
    API.request<CampaignAnswer[]>(`/api/hr/campaigns/candidates/${campaignCandidateId}/answers`),
  interviewAnswers: (interviewId: string) =>
    API.request<InterviewAnswer[]>(`/api/hr/interviews/${interviewId}/answers`),

  // Twilio Phone Numbers
  phoneNumbers: () => API.request<PhoneNumber[]>("/api/twilio/numbers"),
  addPhoneNumber: (data: { phone_number: string; friendly_name?: string; twilio_account_id?: string }) =>
    API.request<PhoneNumber>("/api/twilio/numbers", { method: "POST", body: JSON.stringify(data) }),
  updatePhoneNumber: (numberId: string, data: { friendly_name?: string; is_active?: boolean; twilio_account_id?: string; direction?: string }) =>
    API.request<PhoneNumber>(`/api/twilio/numbers/${numberId}`, { method: "PUT", body: JSON.stringify(data) }),
  attachPhoneNumber: (numberId: string, agentId: string) =>
    API.request<PhoneNumber>(`/api/twilio/numbers/${numberId}/attach`, { method: "POST", body: JSON.stringify({ agent_id: agentId }) }),
  detachPhoneNumber: (numberId: string) =>
    API.request<PhoneNumber>(`/api/twilio/numbers/${numberId}/attach`, { method: "DELETE" }),
  deletePhoneNumber: (numberId: string) =>
    API.request<void>(`/api/twilio/numbers/${numberId}`, { method: "DELETE" }),

  // Twilio Accounts (multiple connections per user)
  twilioAccounts: () => API.request<TwilioAccount[]>("/api/twilio/accounts"),
  addTwilioAccount: (data: { label?: string; account_sid?: string; auth_token?: string; webhook_base_url?: string; webhook_base_urls?: string[]; is_default?: boolean }) =>
    API.request<TwilioAccount>("/api/twilio/accounts", { method: "POST", body: JSON.stringify(data) }),
  updateTwilioAccount: (accountId: string, data: { label?: string; account_sid?: string; auth_token?: string; webhook_base_url?: string; webhook_base_urls?: string[] }) =>
    API.request<TwilioAccount>(`/api/twilio/accounts/${accountId}`, { method: "PUT", body: JSON.stringify(data) }),
  deleteTwilioAccount: (accountId: string) =>
    API.request<void>(`/api/twilio/accounts/${accountId}`, { method: "DELETE" }),
  setDefaultTwilioAccount: (accountId: string) =>
    API.request<TwilioAccount>(`/api/twilio/accounts/${accountId}/set-default`, { method: "POST" }),

  // Plivo Phone Numbers (mirrors the Twilio section above)
  plivoPhoneNumbers: () => API.request<PlivoPhoneNumber[]>("/api/plivo/numbers"),
  addPlivoPhoneNumber: (data: { phone_number: string; friendly_name?: string; plivo_account_id?: string }) =>
    API.request<PlivoPhoneNumber>("/api/plivo/numbers", { method: "POST", body: JSON.stringify(data) }),
  updatePlivoPhoneNumber: (numberId: string, data: { friendly_name?: string; is_active?: boolean; plivo_account_id?: string; direction?: string }) =>
    API.request<PlivoPhoneNumber>(`/api/plivo/numbers/${numberId}`, { method: "PUT", body: JSON.stringify(data) }),
  attachPlivoPhoneNumber: (numberId: string, agentId: string) =>
    API.request<PlivoPhoneNumber>(`/api/plivo/numbers/${numberId}/attach`, { method: "POST", body: JSON.stringify({ agent_id: agentId }) }),
  detachPlivoPhoneNumber: (numberId: string) =>
    API.request<PlivoPhoneNumber>(`/api/plivo/numbers/${numberId}/attach`, { method: "DELETE" }),
  deletePlivoPhoneNumber: (numberId: string) =>
    API.request<void>(`/api/plivo/numbers/${numberId}`, { method: "DELETE" }),

  // Plivo Accounts (multiple connections per user)
  plivoAccounts: () => API.request<PlivoAccount[]>("/api/plivo/accounts"),
  addPlivoAccount: (data: { label?: string; auth_id?: string; auth_token?: string; webhook_base_url?: string; webhook_base_urls?: string[]; is_default?: boolean }) =>
    API.request<PlivoAccount>("/api/plivo/accounts", { method: "POST", body: JSON.stringify(data) }),
  updatePlivoAccount: (accountId: string, data: { label?: string; auth_id?: string; auth_token?: string; webhook_base_url?: string; webhook_base_urls?: string[] }) =>
    API.request<PlivoAccount>(`/api/plivo/accounts/${accountId}`, { method: "PUT", body: JSON.stringify(data) }),
  deletePlivoAccount: (accountId: string) =>
    API.request<void>(`/api/plivo/accounts/${accountId}`, { method: "DELETE" }),
  setDefaultPlivoAccount: (accountId: string) =>
    API.request<PlivoAccount>(`/api/plivo/accounts/${accountId}/set-default`, { method: "POST" }),

  // Integrations (Google Calendar)
  googleCalendarStatus: () =>
    API.request<{ connected: boolean; email: string | null }>("/api/integrations/google/status"),
  googleCalendarConnect: () =>
    API.request<{ auth_url: string }>("/api/integrations/google/connect"),
  googleCalendarDisconnect: () =>
    API.request<{ connected: boolean }>("/api/integrations/google", { method: "DELETE" }),
  googleCalendarTest: () =>
    API.request<{ ok: boolean; email?: string | null; busy_events_next_24h?: number; error?: string }>(
      "/api/integrations/google/test", { method: "POST" }
    ),
  meetings: () => API.request<Meeting[]>("/api/meetings"),

  // Admin
  isAdmin: () => API.request<{ is_admin: boolean }>("/api/admin/is-admin"),
  adminKbRequests: () => API.request<KbAccessRequest[]>("/api/admin/kb-requests"),
  adminApproveKb: (id: string) => API.request(`/api/admin/kb-requests/${id}/approve`, { method: "POST" }),
  adminRejectKb: (id: string) => API.request(`/api/admin/kb-requests/${id}/reject`, { method: "POST" }),
  adminRevokeKb: (userId: string) => API.request(`/api/admin/users/${userId}/revoke-kb`, { method: "POST" }),
  adminKbUsers: () => API.request<KbPermittedUser[]>("/api/admin/kb-users"),

  // Feedback (user-reported issues + general feedback, admin review)
  submitFeedback: (data: { type: "issue" | "feedback"; message: string; agent_id?: string }) =>
    API.request<Feedback>("/api/feedback", { method: "POST", body: JSON.stringify(data) }),
  myFeedback: () => API.request<Feedback[]>("/api/feedback/mine"),
  adminFeedback: () => API.request<Feedback[]>("/api/admin/feedback"),
  adminResolveFeedback: (id: string) => API.request<Feedback>(`/api/admin/feedback/${id}/resolve`, { method: "POST" }),
  adminReopenFeedback: (id: string) => API.request<Feedback>(`/api/admin/feedback/${id}/reopen`, { method: "POST" }),
};

// ── Types ─────────────────────────────────────────────────────────────────────

export interface User {
  id: string;
  email: string;
  full_name?: string;
  avatar_url?: string;
  role: string;
}

export interface Conversation {
  id: string;
  user_id: string;
  title: string;
  created_at: string;
  agent_id?: string | null;
  sentiment?: "POSITIVE" | "NEGATIVE" | "NEUTRAL" | null;
  dominant_emotion?: string | null;
  sentiment_score?: number | null;
  call_status?: "ringing" | "in_progress" | "completed" | "failed" | "busy" | "no_answer" | null;
  failure_reason?: string | null;
  summary?: string | null;
}

export interface Message {
  role: "user" | "assistant";
  content: string;
  created_at: string;
}

export interface ConversationQA {
  questions: { question: string; answered: boolean; answer: string | null }[];
}

export interface Agent {
  id: string;
  user_id: string;
  name: string;
  description?: string | null;
  system_prompt?: string | null;
  barge_in_sensitivity: number;
  first_message_enabled: boolean;
  first_message?: string | null;
  is_active: boolean;
  kb_instructions?: string | null;
  hr_instructions?: string | null;
  filler_phrases?: string | null;
  selected_kb_doc_ids: string[];
  meeting_booking_enabled?: boolean;
  meeting_duration_minutes?: number;
  meeting_buffer_minutes?: number;
  meeting_timezone?: string;
  booking_hours_start?: string;
  booking_hours_end?: string;
  meeting_instructions?: string | null;
  end_call_tool_enabled?: boolean;
  smart_response_enabled?: boolean;
  ambience_enabled?: boolean;
  ambience_preset?: string;
  ambience_volume?: number;
  ambience_custom_path?: string | null;
  created_at: string;
  updated_at: string;
}

export interface Meeting {
  id: string;
  user_id: string;
  agent_id: string;
  conversation_id?: string | null;
  google_event_id?: string | null;
  attendee_name?: string | null;
  attendee_email?: string | null;
  topic?: string | null;
  start_time: string;
  end_time: string;
  meet_link?: string | null;
  status: string;
  created_at: string;
}

export interface FunctionParameter {
  name: string;
  type: "string" | "number" | "boolean" | "object" | "array";
  description: string;
}

export interface AgentFunction {
  id: string;
  agent_id: string;
  name: string;
  description?: string | null;
  method: string;
  url: string;
  timeout_ms: number;
  headers: Record<string, string>;
  query_params: Record<string, string>;
  body_schema?: string | null;
  payload_args_only: boolean;
  parameters: FunctionParameter[];
  trigger_type: string;
  created_at: string;
}

export interface UserDocument {
  id: string;
  user_id: string;
  display_name: string;
  file_name: string;
  file_size: number;
  file_type: string;
  created_at: string;
}

export interface AgentDocument {
  id: string;
  agent_id: string;
  user_id: string;
  file_name: string;
  file_size: number;
  file_type: string;
  scope: "personal" | "global";
  created_at: string;
}

export interface KbAccessRequest {
  id: string;
  user_id: string;
  user_email: string;
  status: "pending" | "approved" | "rejected";
  created_at: string;
  resolved_at?: string | null;
  resolved_by?: string | null;
}

export interface KbPermittedUser {
  user_id: string;
  can_upload_global_kb: boolean;
  granted_at?: string | null;
  granted_by?: string | null;
}

export interface Feedback {
  id: string;
  user_id: string;
  user_email: string;
  agent_id?: string | null;
  agent_name?: string | null;
  type: "issue" | "feedback";
  message: string;
  status: "open" | "resolved";
  created_at: string;
  resolved_at?: string | null;
  resolved_by?: string | null;
}

export interface HRCandidate {
  id: string;
  user_id: string;
  name: string;
  phone: string;
  email?: string | null;
  role?: string | null;
  resume_text?: string | null;
  resume_file_name?: string | null;
  notes?: string | null;
  created_at: string;
}

export interface HRInterview {
  id: string;
  user_id: string;
  candidate_id: string;
  agent_id: string;
  scheduled_at: string;
  call_lead_minutes: number;
  specific_questions?: string | null;
  status: "pending" | "calling" | "completed" | "no_response" | "busy" | "no_answer" | "failed" | "cancelled";
  called_at?: string | null;
  call_sid?: string | null;
  call_duration_seconds?: number | null;
  created_at: string;
  hr_candidates?: { name: string; phone: string; role?: string | null } | null;
}

export interface CampaignQuestion {
  id: string;
  text: string;
}

export interface Campaign {
  id: string;
  user_id: string;
  agent_id: string;
  name: string;
  questions: CampaignQuestion[];
  status: "draft" | "running" | "paused" | "completed";
  active_candidate_id?: string | null;
  last_call_ended_at?: string | null;
  max_retry_attempts: number;
  retry_delay_minutes: number;
  failed_retry_delay_minutes: number;
  call_gap_minutes: number;
  created_at: string;
}

export interface CampaignCandidate {
  id: string;
  campaign_id: string;
  candidate_id: string;
  status: "queued" | "calling" | "completed" | "busy" | "no_answer" | "failed" | "exhausted";
  attempt_count: number;
  last_attempt_at?: string | null;
  call_sid?: string | null;
  created_at: string;
  hr_candidates?: { name: string; phone: string; role?: string | null; email?: string | null } | null;
}

export interface CampaignAnswer {
  id: string;
  campaign_candidate_id: string;
  question_id: string;
  question_text: string;
  answer_text: string;
  recorded_at: string;
}

export interface InterviewAnswer {
  id: string;
  interview_id: string;
  question_id: string;
  question_text: string;
  answer_text: string;
  recorded_at: string;
}

export interface PhoneNumber {
  id: string;
  user_id: string;
  phone_number: string;
  friendly_name?: string | null;
  agent_id?: string | null;
  twilio_account_id?: string | null;
  is_active: boolean;
  direction?: string;
  created_at: string;
}

export interface TwilioAccount {
  id: string;
  user_id: string;
  label: string;
  account_sid: string;
  auth_token: string;
  auth_token_set?: boolean;
  webhook_base_url: string;
  webhook_base_urls?: string[];
  is_default: boolean;
  created_at?: string;
  updated_at?: string;
}

export interface PlivoPhoneNumber {
  id: string;
  user_id: string;
  phone_number: string;
  friendly_name?: string | null;
  agent_id?: string | null;
  plivo_account_id?: string | null;
  is_active: boolean;
  direction?: string;
  created_at: string;
}

export interface PlivoAccount {
  id: string;
  user_id: string;
  label: string;
  auth_id: string;
  auth_token: string;
  auth_token_set?: boolean;
  webhook_base_url: string;
  webhook_base_urls?: string[];
  is_default: boolean;
  created_at?: string;
  updated_at?: string;
}
