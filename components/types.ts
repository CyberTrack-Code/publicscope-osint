export type Mode = "offline" | "live";

export type Source = {
  provider: string;
  url: string;
  retrieval_url?: string | null;
  retrieved_at: string;
  kind: "official" | "open index" | "synthetic fixture";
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
};

export type GraphEdge = {
  label: string;
  target: string;
  category: string;
  strength: string;
  evidence: Fact[];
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
};

export type Coverage = {
  provider: string;
  family: string;
  url: string;
  status: "ok" | "cached" | "fixture" | "empty" | "manual" | "blocked" | "unavailable" | "skipped";
  count: number;
  detail: string;
};

export type SearchResult = {
  id: string;
  mode: Mode;
  candidates: Candidate[];
  coverage: Coverage[];
};
