export type Mode = "offline" | "live";
export type AnalystMode = "offline" | "auto" | "openai" | "ollama" | "openrouter";

export type Source = {
  provider: string;
  url: string;
  record_id?: string;
  retrieval_url?: string | null;
  response_sha256?: string | null;
  retrieved_at: string;
  kind: "official" | "open index" | "synthetic fixture" | "local attachment";
};

export type Factor = { label: string; weight: number };
export type Section = "identity" | "addresses" | "properties" | "businesses" | "licenses" | "finance" | "indexes" | "relationships";

export type Fact = {
  section: Section;
  label: string;
  value: string | number | boolean;
  source: Source;
  weight: number;
  record_key: string;
  factors: Factor[];
  relation?: string | null;
  provenance?: Provenance | null;
};

export type Provenance = {
  reported_value?: string | null;
  hop: 1 | 2 | 3;
  locator: string;
  policy: string;
  lineage: string;
  parent?: string | null;
  observed?: string | null;
  locality_role: string;
  status: "live" | "replay" | "cache";
  expires_at?: string | null;
  export: boolean;
  duplicates?: { record_key: string; source: Source; hop: number; parent?: string | null }[];
};

export type DiscoveryStatus = "corroborated" | "provisional" | "abstained ambiguous" | "abstained no-match";
export type IndexLead = { url: string; title?: string; snippet?: string; published_phones?: string[]; source: Source; provenance: Provenance };
export type ResearchPlan = {
  query: string; subject: string; intent: "person" | "handle" | "keyword" | "locality";
  alternate_surname: string; location_hint: string; note: string; zip_hints: string[]; angles: string[];
  strategist: Exclude<AnalystMode, "auto">;
  locality_choices?: [string, string, string][];
  live_blocked?: boolean;
  model_id?: string;
};
export type DiscoveryPlan = {
  id: string; variants: string[]; city: string; county: string; county_fips: string; zip_code: string; state: string;
  owner_token: string;
  owner_epoch: number;
  chrome_copilot: boolean;
  tavily_query?: string;
  tavily_queries?: string[];
  geography: string; recipients: { provider: string; fields: string }[];
  preview_bounds?: { hops: number; pivots_per_followup: number; requests: number };
  neighborhood?: string;
  county_options?: [string, string][];
  postal_status?: string;
  research?: ResearchPlan | null;
  selected_profile_provider?: string;
  developer_choices?: { provider: string; label: string }[];
};
export type DiscoveryProgress = { stage: string; outgoing: { hop: number; provider: string; url: string;
  state?: "queued" | "dispatched" }[]; leads: IndexLead[]; pivots?: ResearchPivot[]; steering?: SteeringPanel | null };

export type GraphEdge = {
  label: string;
  target: string;
  category: string;
  strength: string;
  evidence: Fact[];
  target_kind?: string | null;
  target_id?: string | null;
};

export type AnalystCitation = { record_key: string; label: string; source: Source };
export type AnalystPivot = { label: string; query: Record<string, string>; citation: AnalystCitation };
export type ResearchPivot = { hop: 2 | 3; label: string; query: Record<string, string>; evidence: Fact };
export type ExecutiveBriefing = {
  strategist: Exclude<AnalystMode, "auto">;
  model_id?: string;
  lines: BriefingLine[];
  follow_ups: ResearchPivot[];
};
export type InvestigativeMove = { label: string; query: Record<string, string>; url?: string | null; fact: Fact };
export type BriefingLine = { text: string; evidence: [Fact] };
export type ParcelPoint = { lat: number; lon: number; evidence: Fact };
export type ContextRecord = { facts: Fact[]; snapshot_unit?: string; point?: ParcelPoint | null };
export type ParcelContext = { parcel: Fact; signals: Fact[]; nearby: ContextRecord[]; address_records: ContextRecord[];
  entity_records: ContextRecord[]; deed_records?: ContextRecord[]; links: InvestigativeMove[]; point?: ParcelPoint | null };
export type ChromeEvidence = { id: string; title: string; source: Source };
export type ChromeStatus = { status: "navigating" | "searching" | "needs_human" | "ready" | "pinned" | "unavailable";
  publisher: string; detail: string; receipt?: ChromeEvidence };
export type SteeringChoice = { category: "city" | "zip" | "middle" | "role"; value: string };
export type SteeringPanel = { strategist: Exclude<AnalystMode, "auto">; model_id?: string;
  questions: { label: string; choices: SteeringChoice[] }[] };
export type TimelineEvent = { date: string; precision: "day" | "month" | "year"; label: string; detail: string; evidence: Fact[] };
export type EvidencePin = { id: string; category: string; label: string; fact: Fact };
export type DeductiveThread = {
  kind: "confirmed" | "address" | "web" | "conflict" | "context"; left: string; right: string; explanation: string; evidence: Fact[];
};
export type DeductiveCase = {
  confidence: DiscoveryStatus;
  narrative: { stage: string; explanation: string; evidence: Fact[] }[];
  timeline: TimelineEvent[];
  pins: EvidencePin[];
  threads: DeductiveThread[];
  next_moves: InvestigativeMove[];
};

export type Candidate = {
  id: string;
  name: string;
  confidence: number;
  records: number;
  facts: Fact[];
  factors: Factor[];
  handles: string[];
  graph: GraphEdge[];
  status?: DiscoveryStatus | null;
  reasons?: string[];
  ai_rank?: number | null;
  ai_signal_badge?: string | null;
  ai_rationale?: string | null;
  ai_citations?: AnalystCitation[];
  next_best_pivots?: AnalystPivot[];
  deduction?: DeductiveCase | null;
  intelligence?: BriefingLine[];
  parcel_context?: ParcelContext[];
};

export type Coverage = {
  provider: string;
  family: string;
  url: string;
  status: "ok" | "cached" | "fixture" | "empty" | "manual" | "blocked" | "unavailable" | "skipped" |
    "rate-limited" | "capped" | "policy disabled" | "terms unreviewed";
  count: number;
  detail: string;
  lookup_url?: string | null;
  portal_in_batch?: boolean;
  receipts?: Coverage[];
};

export type SyncStatus = {
  enabled: boolean; running: boolean; paused: boolean; active_snapshots: number;
  sources: { key: string; label: string; url: string; detail: string; availability: string;
    active_snapshots: number; sync: Record<string, number> }[];
};

export type SearchResult = {
  id: string;
  mode: Mode;
  candidates: Candidate[];
  coverage: Coverage[];
  source_evaluations?: Coverage[];
  status?: DiscoveryStatus | null;
  partial?: "cancelled" | "deadline" | null;
  leads?: IndexLead[];
  analyst?: { requested: AnalystMode; used: AnalystMode; fallback: boolean } | null;
  briefing?: ExecutiveBriefing | null;
  pivots?: ResearchPivot[];
  steering?: SteeringPanel | null;
  local_matches?: ContextRecord[];
  parcel_links?: Record<string, InvestigativeMove[]>;
  chrome_evidence?: ChromeEvidence[];
};
