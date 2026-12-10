export interface Session { authenticated: boolean; csrf: string }

export interface Match {
  recommended?: boolean;
  score: number;
  eligibility: string;
  matching_skills: string[];
  missing_skills: string[];
  reasons: string[];
  risks: string[];
  components: Record<string, number>;
  confidence?: string | number;
  recommended_resume?: string | number | null;
  strategy?: string;
}

export interface Job {
  id: number;
  title: string;
  company: string;
  location: string;
  description: string;
  url: string;
  source: string;
  posted_at?: string | null;
  retrieved_at?: string;
  shortlisted: boolean;
  match?: Match | null;
  fixture?: boolean;
  expired?: boolean;
  requirements?: { reviewed?: boolean; deadline?: string; start_date?: string; duration_months?: number; graduation_year?: number; degree?: string; min_years_experience?: number; location?: string; work_authorization?: string; skills?: string[] };
  salary_min?: number | null;
  salary_max?: number | null;
  currency?: string;
}

export interface TimelineEvent {
  status?: string;
  event?: string;
  note?: string;
  created_at?: string;
  evidence?: string;
}

export interface Application {
  id: number;
  job_id: number;
  job: Job;
  status: string;
  content: {
    cover_letter: string;
    resume_text: string;
    answers: Record<string, unknown> | unknown[];
    requires_information: string[];
    resume_id?: number;
  };
  content_hash: string;
  available_transitions?: string[];
  approval_history?: { id: number; decision: string; content_hash: string; created_at: string }[];
  timeline: TimelineEvent[];
  reference?: string | null;
  created_at: string;
  updated_at: string;
}

export interface Analytics {
  discovered: number;
  eligible: number;
  prepared: number;
  pending: number;
  submitted: number;
  interviews: number;
  offers: number;
  response_rate: number;
  interview_conversion_rate?: number;
  by_status: Record<string, number>;
  by_source: Record<string, number>;
  daily_activity: { date: string; count?: number; applications?: number; prepared?: number; submitted?: number }[];
  source_stats?: Record<string, Performance>;
  role_stats?: Record<string, Performance>;
  company_stats?: Record<string, Performance>;
  resume_stats?: Record<string, Performance>;
  missing_skills?: Record<string, number>;
}

export interface Performance { prepared: number; submitted: number; responses: number; interviews: number }

export interface Profile {
  name: string;
  email: string;
  phone: string;
  location: string;
  summary: string;
  skills: string[];
  roles: string[];
  locations: string[];
  companies: string[];
  industries: string[];
  education: (Record<string, unknown> | string)[];
  experience: (Record<string, unknown> | string)[];
  projects: (Record<string, unknown> | string)[];
  certifications: (Record<string, unknown> | string)[];
  preferences: Record<string, unknown>;
  weights: Record<string, number>;
  verified: boolean;
}

export interface ResumeExtraction { name_candidate?: string; emails?: string[]; phones?: string[]; links?: string[]; skills?: string[]; sections?: Record<string, string[]> }
export interface ResumePreview { title: string; text: string; extraction: ResumeExtraction }
export interface Resume { id: number; title: string; text: string; verified: boolean; version: number; created_at: string; source_resume_id?: number; extraction?: ResumeExtraction }
export interface Recruiter { id: number; name: string; company: string; role: string; contact: string; source: string; notes: string; follow_up_at?: string; interactions?: { id: number; kind: string; message: string; created_at: string }[] }
export interface Interview { id: number; application_id?: number; title: string; scheduled_at?: string; kind: string; notes: string; completed?: string[]; preparation?: Record<string, unknown> }
export interface Email { id: number; sender: string; subject: string; category: string; received_at: string; application_id?: number; reply?: string; body: string; suggested_status?: string; applied?: boolean; recruiter_id?: number; thread_id?: string; next_action?: string; deadline_text?: string }
export interface VerifiedAnswer { id: number; question: string; answer: string; sensitive: boolean }
export interface Integrations {
  platforms: { name: string; status: string; discovery: string | boolean; applications: string | boolean; last_sync?: string; url?: string }[];
  google: { configured: boolean; connected: boolean };
  providers: { name: string; available: boolean; detail: string }[];
}
export interface Template {
  id: string;
  title: string;
  description: string;
  schedulable?: boolean;
  steps: { id: string; title: string; depends_on: string[] }[];
  fields: { key: string; label: string; type: string; required: boolean; default?: unknown; min?: number; max?: number; options?: string[] }[];
}
export interface Run {
  search_country?: string;
  opportunities?: { id: number; title: string; company: string; location: string; application_id?: number; stage?: string }[];
  id: number;
  template_id: string;
  status: string;
  created_at: string;
  started_at?: string;
  finished_at?: string;
  attempt: number;
  error?: string;
  input: Record<string, unknown>;
  result?: unknown;
  logs?: { step: string; level: string; message: string; created_at: string }[];
}
export interface Schedule { id: number; name: string; template_id: string; enabled: boolean; interval_minutes: number; next_run_at: string }
export interface Control { paused: boolean; emergency_stopped: boolean }

let csrf = '';
export const sessionExpired = 'careerpilot-session-expired';

export function rememberSession(session: Session) {
  csrf = session.csrf ?? '';
  return session;
}

function problem(payload: unknown, fallback: string): string {
  if (typeof payload === 'string') return payload;
  if (Array.isArray(payload)) return payload.map((item) => problem(item.msg ?? item, fallback)).join('. ');
  if (payload && typeof payload === 'object' && 'detail' in payload) return problem(payload.detail, fallback);
  return fallback;
}

export async function api<T>(path: string, method = 'GET', body?: unknown): Promise<T> {
  const headers = new Headers({ Accept: 'application/json' });
  const isForm = body instanceof FormData;
  if (body !== undefined && !isForm) headers.set('Content-Type', 'application/json');
  if (method !== 'GET' && csrf) headers.set('X-CSRF-Token', csrf);
  const response = await fetch(`/api${path}`, {
    method,
    headers,
    credentials: 'same-origin',
    body: isForm ? body : body === undefined ? undefined : JSON.stringify(body),
  });
  const payload = await response.json().catch(() => undefined);
  if (response.status === 401 && path !== '/session' && csrf) window.dispatchEvent(new Event(sessionExpired));
  if (!response.ok) throw new Error(problem(payload, `Request failed (${response.status})`));
  return payload as T;
}

export const label = (value: string) =>
  value.replace(/[_-]+/g, ' ').replace(/^\w/, (first) => first.toUpperCase());

export function date(value?: string | null) {
  if (!value) return '—';
  const parsed = new Date(value);
  return Number.isNaN(+parsed) ? value : new Intl.DateTimeFormat(undefined, {
    month: 'short', day: 'numeric', year: 'numeric',
  }).format(parsed);
}

export function pretty(value: unknown): string {
  if (typeof value === 'string') return value;
  return value === null || value === undefined ? '' : JSON.stringify(value, null, 2);
}

export function portalLink(value?: string) {
  if (!value) return undefined;
  try {
    const url = new URL(value);
    return ['http:', 'https:'].includes(url.protocol) ? url.href : undefined;
  } catch {
    return undefined;
  }
}

export const splitList = (value: string) => value.split(',').map((item) => item.trim()).filter(Boolean);

export function timestamp(value: string) {
  return value ? new Date(value).toISOString() : undefined;
}
