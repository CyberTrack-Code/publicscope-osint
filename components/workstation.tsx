"use client";

import { FormEvent, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { ContextRecords, DossierTools, LiveRecordSources, PublicTopicLinks } from "./dossier-tools";
import { ChromeEvidenceList } from "./chrome-evidence";
import { Briefing, CasePanels } from "./evidence-board";
import { indexShortcuts, officialPortalLinks, publicPhoneDigits } from "./social-links.mjs";
import { formatQueryField } from "./query-format.mjs";
import { readSearchStream } from "./search-stream.mjs";
import { combineEvaluations, isActiveSource, supplementalCoverage, wasSearched } from "./source-coverage.mjs";
import { LocalEvidence } from "./local-evidence";
import { WebIndexLeads } from "./web-index-leads";
import { LicensedSearchSetup, NonprofitLookup, PhoneActions, SnapshotResult, SnapshotWorkspace, useTavilySearch } from "./access-tools";
import type { SnapshotRecord } from "./access-tools";
import { OperatorSocialEvidence, QuickPin, SocialMatrix } from "./social-command";
import { CaseShelf, CopyText, citeFact, deskAction } from "./workstation-tools";
import type { AnalystMode, AnalystPivot, Candidate, ChromeEvidence, ChromeStatus, Coverage, DiscoveryPlan, DiscoveryProgress, DiscoveryStatus,
  Fact, IndexLead, InvestigativeMove, Mode, SearchResult, Section, SteeringChoice, SyncStatus } from "./types";

const GROUPS: [Section, string][] = [
  ["addresses", "Address timeline"],
  ["properties", "Property records"],
  ["businesses", "Businesses and filings"],
  ["licenses", "Licenses and identifiers"],
  ["relationships", "Documented associations"],
  ["finance", "Campaign contributions"],
  ["indexes", "Public profile and docket references"],
  ["identity", "Reported identity and locality"],
];

function hrefFor(value: string) {
  try {
    const url = new URL(value);
    if (url.protocol === "https:" && !url.username && !url.password && !url.port) return url.href;
  } catch {
    return undefined;
  }
}

function sourceLink(value: string, label: string) {
  const href = hrefFor(value);
  return href ? <a href={href} target="_blank" rel="noopener noreferrer">{label}</a> : <span>{label}</span>;
}

function formatTimestamp(value: string) {
  return value.replace("T", " ").replace(/(\+00:00|Z)$/, " UTC");
}

function formatInput(input: HTMLInputElement) {
  const original = input.value;
  const formatted = formatQueryField(input.name, original);
  if (original === formatted) return;
  const start = input.selectionStart;
  const end = input.selectionEnd;
  input.value = formatted;
  if (start !== null && end !== null) input.setSelectionRange(
    formatQueryField(input.name, original.slice(0, start)).length,
    formatQueryField(input.name, original.slice(0, end)).length);
}

function isCurrent(fact: Fact) {
  return !fact.provenance?.expires_at || Date.parse(fact.provenance.expires_at) > Date.now();
}

async function requestError(response: Response) {
  const data = await response.json().catch(() => null);
  return typeof data?.detail === "string" ? data.detail : "The workstation could not complete the request.";
}

function post(operation: string, body: unknown, signal?: AbortSignal, capability?: string) {
  return fetch(`/api/${operation}`, { method: "POST", signal, headers: { "Content-Type": "application/json",
    ...(capability ? { "X-PublicScope-Run-Capability": capability } : {}) },
    body: JSON.stringify(body) });
}

const statuses: Record<DiscoveryStatus, string> = {
  corroborated: "Corroborated", provisional: "Provisional", "abstained ambiguous": "Abstained · ambiguous",
  "abstained no-match": "Abstained · no match",
};
const analystLabels = {
  auto: "Automatic", offline: "Built-In AI Strategist", openai: "OpenAI",
  ollama: "Local Ollama", openrouter: "OpenRouter",
};
const summaryGroups = [
  ["Parcels", row => row.family === "Property"],
  ["Businesses", row => row.family === "Corporations"],
  ["Licenses", row => row.family === "Licenses and identifiers"],
  ["Campaign Filings", row => row.family === "Campaign finance"],
  ["Public Profiles", row => /GitHub|DEV Community|ORCID|Wikipedia|Wikidata|Gravatar/.test(row.provider)],
  ["Web Index", row => row.provider === "Brave Search"],
] satisfies [string, (row: Coverage) => boolean][];

function SummaryStrip({ rows, pending, tavilyHits, tavilyPending }: {
  rows: Coverage[]; pending: boolean; tavilyHits: number; tavilyPending: boolean;
}) {
  return <dl className="summary-strip" aria-label="Search hit counts">{summaryGroups.map(([label, filter]) => {
    const hits = rows.filter(filter);
    const webIndex = label === "Web Index";
    const count = hits.reduce((sum, row) => sum + row.count, 0) + (webIndex ? tavilyHits : 0);
    return <div key={label} className="surface"><dt>{label}</dt>
      <dd>{count || hits.length || !(pending || webIndex && tavilyPending) ? count : "…"}</dd></div>;
  })}</dl>;
}

function Inspector({ fact, related, dismiss }: { fact: Fact; related: Fact[]; dismiss: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const element = dialog.current;
    if (element && !element.open) element.showModal();
    return () => { if (element?.open) element.close(); };
  }, []);
  return (
    <dialog ref={dialog} className="drawer" aria-labelledby="source-title"
      onCancel={event => { event.preventDefault(); dismiss(); }}>
      <div className="drawer-header">
        <div><p className="eyebrow">Evidence inspector</p><h2 id="source-title">Source provenance</h2></div>
        <button type="button" className="button subtle close" aria-label="Close provenance" onClick={dismiss} autoFocus>Close</button>
      </div>
      <section className="inspected-fact">
        <h3>{fact.label}</h3>
        <p>{String(fact.value)}</p>
      </section>
      <dl className="source-fields">
        <div><dt>Registry</dt><dd>{fact.source.provider}</dd></div>
        <div><dt>Evidence type</dt><dd>{fact.source.kind}</dd></div>
        <div><dt>Record ID</dt><dd>{fact.source.record_id || fact.record_key}</dd></div>
        <div><dt>{fact.source.kind === "local attachment" ? "Attached" : "Retrieved"}</dt>
          <dd><time dateTime={fact.source.retrieved_at}>{formatTimestamp(fact.source.retrieved_at)}</time></dd></div>
        <div><dt>Exact source URL</dt><dd>{sourceLink(fact.source.url, fact.source.url)}</dd></div>
        {fact.source.retrieval_url && <div><dt>Retrieval URL</dt><dd>{sourceLink(fact.source.retrieval_url, fact.source.retrieval_url)}</dd></div>}
        {fact.provenance && <>
          <div><dt>Hop and mode</dt><dd>Hop {fact.provenance.hop} · {fact.provenance.status}</dd></div>
          <div><dt>Record field</dt><dd>{fact.provenance.locator}</dd></div>
          {fact.provenance.reported_value && <div><dt>Publisher text</dt><dd>{fact.provenance.reported_value}</dd></div>}
          <div><dt>Observation</dt><dd>{fact.provenance.locality_role}{fact.provenance.observed && ` · ${fact.provenance.observed}`}</dd></div>
          <div><dt>Source lineage</dt><dd>{fact.provenance.lineage}</dd></div>
          {fact.provenance.duplicates?.map(peer => <div key={peer.record_key}><dt>Duplicate observation</dt>
            <dd>{peer.record_key} · Hop {peer.hop} · {formatTimestamp(peer.source.retrieved_at)}
              <br />{sourceLink(peer.source.url, peer.source.url)}
              {peer.source.retrieval_url && <> · {sourceLink(peer.source.retrieval_url, "Retrieval URL")}</>}
              {peer.source.response_sha256 && <><br />{peer.source.response_sha256}</>}
            </dd></div>)}
          <div><dt>Pivot parent</dt><dd>{fact.provenance.parent || "Seed"}</dd></div>
          <div><dt>Provider policy</dt><dd>{fact.provenance.policy}{!fact.provenance.export && " · Local only"}</dd></div>
          <div><dt>Response SHA-256</dt><dd>{fact.source.response_sha256 || "Unavailable"}</dd></div>
        </>}
      </dl>
      {related.length > 0 && <section className="factors"><h3>Additional citations</h3>
        <ul>{related.map(peer => <li key={peer.record_key + peer.label}>
          <span>{peer.label} · {String(peer.value)} · {sourceLink(peer.source.url, peer.source.record_id || peer.record_key)}</span>
          <time dateTime={peer.source.retrieved_at}>{formatTimestamp(peer.source.retrieved_at)}</time>
        </li>)}</ul>
      </section>}
      {fact.source.kind !== "local attachment" && <section className="factors">
        <h3>Match confidence for this record <strong>{fact.weight}%</strong></h3>
        <ul>{fact.factors.map(({ label, weight }) =>
          <li key={label}><span>{label}</span><b>{weight >= 0 ? "+" : ""}{weight} pts</b></li>)}</ul>
      </section>}
    </dialog>
  );
}

function FactButton({ fact, inspect }: { fact: Fact; inspect: (fact: Fact, button: HTMLButtonElement) => void }) {
  return <button type="button" className="fact" onClick={event => inspect(fact, event.currentTarget)}>
    <span><strong>{fact.label}</strong><span className="fact-value">{String(fact.value)}</span></span>
    <span className="fact-arrow" aria-hidden="true">↗</span>
  </button>;
}

type QueryContext = { full_name: string; handle: string; city: string; state: string; county?: string; keyword?: string; zip?: string };

function CandidateCard({ candidate, context, inspect, follow, leads, captureOwner, parcelLinks, summaryModel, chromePins, tavilyPins,
  reversePhone }: {
  candidate: Candidate;
  context: QueryContext;
  leads: IndexLead[];
  captureOwner: string;
  parcelLinks: Record<string, InvestigativeMove[]>;
  summaryModel?: string;
  chromePins: ChromeEvidence[];
  tavilyPins: IndexLead[];
  inspect: (fact: Fact, button: HTMLElement | SVGElement, related?: Fact[]) => void;
  follow: (pivot: Pick<AnalystPivot, "query">) => void;
  reversePhone: (phone: string) => void;
}) {
  const [exportState, setExportState] = useState("");
  const [format, setFormat] = useState<"md" | "json">("md");
  const [exporting, setExporting] = useState(false);
  const [registryPhones, setRegistryPhones] = useState<SnapshotRecord[]>([]);
  useEffect(() => {
    const ids = candidate.facts.filter(fact => ["DBPR license number", "National Provider Identifier"].includes(fact.label));
    if (!ids.length) return;
    const controller = new AbortController();
    void Promise.all(ids.slice(0, 4).map(async fact => {
      const response = await post("snapshot-search", { text: String(fact.value), exact_id: true }, controller.signal);
      if (!response.ok) return [];
      const rows: SnapshotRecord[] = await response.json();
      const publisher = fact.source.provider === "CMS NPI Registry" ? "CMS NPPES" : fact.source.provider;
      return rows.filter(row => row.phone && row.source.publisher === publisher);
    })).then(groups => {
      if (!controller.signal.aborted) setRegistryPhones(groups.flat());
    }).catch(() => {});
    return () => controller.abort();
  }, [candidate.facts]);
  const source = candidate.facts.find(fact => fact.label === "Name as reported") ??
    candidate.facts.find(fact => fact.relation === "public-handle" || ["Issuer", "Parcel ID"].includes(fact.label));
  const current = candidate.facts.filter(fact => fact.label === "Source-reported current residence");
  const currentAddresses = new Set(current.map(fact => String(fact.value).toLocaleLowerCase().trim()));
  const location = source && candidate.facts.filter(fact => fact.record_key === source.record_key &&
    ["Reported city", "Reported state"].includes(fact.label)).map(fact => fact.value).join(", ");
  const trail = new Map(candidate.facts.filter(fact => fact.provenance).reverse().map(fact => [fact.record_key, fact]));
  const canExport = !candidate.status || Boolean(source?.provenance?.export);

  async function exportDossier() {
    setExporting(true);
    setExportState("");
    try {
      const response = await fetch("/api/dossier", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ entity_id: candidate.id, format }),
      });
      if (!response.ok) throw new Error(await requestError(response));
      const name = /filename="(publicscope-[0-9a-f]{32}\.(?:md|json))"/.exec(response.headers.get("content-disposition") || "")?.[1];
      if (!name) throw new Error("The dossier did not include a valid download name.");
      const url = URL.createObjectURL(await response.blob());
      const download = document.createElement("a");
      download.href = url;
      download.download = name;
      download.click();
      setTimeout(() => URL.revokeObjectURL(url), 2000);
      setExportState("Saved locally and downloaded.");
    } catch (error) {
      setExportState(error instanceof Error ? error.message : "Dossier export failed.");
    } finally {
      setExporting(false);
    }
  }

  return <article className="candidate surface" aria-label={candidate.name}>
    <div className="candidate-header">
      <div className="candidate-heading">
        <h3>{source ? <button className="name-fact" onClick={event => inspect(source, event.currentTarget)}>{candidate.name}</button> : candidate.name}</h3>
        <p>{location ? `${location} · ` : ""}{candidate.records} {candidate.records === 1 ? "record" : "linked records"}</p>
        {candidate.status && <span className="resolution-badge">{statuses[candidate.status]}</span>}
      </div>
      <div className="score"><strong>{candidate.confidence}{candidate.status ? "" : "%"}</strong><span>{candidate.status ? "of 100" : "Match"}</span></div>
    </div>
    <LiveRecordSources facts={candidate.facts} />
    <WebIndexLeads leads={leads} expanded />
    {candidate.reasons?.map(reason => <p className="candidate-note" key={reason}>{reason}</p>)}
    {candidate.ai_rank && <section className="analyst-callout" aria-label="AI evidence summary">
      <div className="analyst-badges"><strong>AI Rank #{candidate.ai_rank}</strong><span>{candidate.ai_signal_badge}</span></div>
      <p>{candidate.ai_rationale}</p>
      <div className="analyst-citations">{candidate.ai_citations?.map(item =>
        <span key={item.record_key}>{sourceLink(item.source.url, item.record_key)} · {formatTimestamp(item.source.retrieved_at)}</span>)}</div>
      {!!candidate.next_best_pivots?.length && <>
        <strong>Next Best Pivot</strong>
        <div className="analyst-pivots">{candidate.next_best_pivots.map(pivot =>
          <div key={pivot.label}><button type="button" className="button secondary" onClick={() => follow(pivot)}>{pivot.label}</button>
            <small>{sourceLink(pivot.citation.source.url, pivot.citation.record_key)} · {formatTimestamp(pivot.citation.source.retrieved_at)}</small></div>)}</div>
      </>}
    </section>}
    <div className="confidence-track" aria-hidden="true"><span style={{ width: `${candidate.confidence}%` }} /></div>
    {currentAddresses.size === 1 && <FactButton fact={current[0]} inspect={inspect} />}
    {currentAddresses.size > 1 && <p className="candidate-note">Sources report different current residences. Compare the address records.</p>}
    {!candidate.status && currentAddresses.size === 0 && <p className="candidate-note">No source-reported current residence.</p>}
    <div className="fact-groups">
      {candidate.status && <details className="fact-group">
        <summary><span>Hop-by-hop evidence</span></summary>
        <div className="fact-list">{[...trail.values()].sort((a, b) => a.provenance!.hop - b.provenance!.hop).map(fact =>
          <button key={fact.record_key} type="button" className="fact" onClick={event => inspect(fact, event.currentTarget)}>
            <span><strong>Hop {fact.provenance!.hop} · {fact.source.provider}</strong><span className="fact-value">{fact.record_key}</span></span>
          </button>)}</div>
      </details>}
      {GROUPS.map(([section, title]) => {
        const facts = candidate.facts.filter(fact => fact.section === section);
        return facts.length ? <details key={section} className="fact-group" open={section === "addresses" || undefined}>
          <summary><span>{title}</span><span className="count">{facts.length}</span></summary>
          <div className="fact-list">
            {facts.map((fact, index) => <FactButton key={`${fact.record_key}-${index}`} fact={fact} inspect={inspect} />)}
          </div>
        </details> : null;
      })}
      <details className="fact-group">
        <summary><span>Why this matched / What is missing</span><span className="count">{candidate.factors.length}</span></summary>
        <p className="candidate-note">These points rank the available records. Check an authoritative subject identifier and resolve any conflicting fields before linking records.</p>
        <ul className="candidate-factors">{candidate.factors.map(factor =>
          <li key={factor.label}>{factor.label} <b>{factor.weight >= 0 ? "+" : ""}{factor.weight} pts</b></li>)}</ul>
      </details>
    </div>
    {candidate.deduction && <CasePanels deduction={candidate.deduction} identityStatus={candidate.status} inspect={inspect} follow={follow} />}
    {canExport && source && <div className="command-actions">
      <CopyText text={`${candidate.name}\n${citeFact(source)}`}>Copy summary</CopyText>
      <CopyText text={citeFact(source)}>Copy citation</CopyText>
    </div>}
    {candidate.status && canExport && <QuickPin entityId={candidate.id} ownerToken={captureOwner} />}
    {registryPhones.map(row => <div className="dossier-panel" key={row.source.unit + row.locator}>
      <PhoneActions phone={row.phone!} onReverse={reversePhone} />
      <a href={row.source.artifact_url} target="_blank" rel="noopener noreferrer">{row.source.publisher} · {row.publisher_id}</a>
      {" · "}{row.locator}{" · "}<time dateTime={row.source.retrieved_at}>{row.source.retrieved_at}</time>
    </div>)}
    <DossierTools candidate={candidate} context={context} inspect={inspect} leads={leads} captureOwner={captureOwner}
      parcelLinks={parcelLinks} summaryModel={summaryModel} chromePins={chromePins} tavilyPins={tavilyPins} />
    {canExport && <div className="export-controls">
      <label className="sr-only" htmlFor={`format-${candidate.id}`}>Dossier format for {candidate.name}</label>
      <select id={`format-${candidate.id}`} value={format} onChange={event => setFormat(event.target.value as "md" | "json")}>
        <option value="md">Markdown</option><option value="json">JSON</option>
      </select>
      <button type="button" className="button secondary" disabled={exporting} onClick={exportDossier}>
        {exporting ? "Exporting…" : "Export dossier"}
      </button>
    </div>}
    {exportState && <p className="candidate-note" role="status">{exportState}</p>}
  </article>;
}

function CoveragePanel({ rows, evaluations, offline, runId, openSetup }: {
  rows: Coverage[]; evaluations: Coverage[]; offline: boolean; runId: string; openSetup: () => void;
}) {
  const [opening, setOpening] = useState(false);
  const [feedback, setFeedback] = useState("");
  const portals = officialPortalLinks(evaluations);
  async function openPortals() {
    setOpening(true);
    setFeedback("");
    try {
      const response = await post("official-portals", { run_id: runId });
      if (!response.ok) throw new Error(await requestError(response));
      const outcome = await response.json() as { opened: number; detail?: string };
      setFeedback(outcome.detail || `Opened ${outcome.opened} official portals in Chrome.`);
    } catch {
      setFeedback("Chrome could not open the batch. Individual portal links are available in Coverage & Direct Lookup.");
    } finally {
      setOpening(false);
    }
  }
  const sources = evaluations.length ? evaluations : rows;
  const available = sources.filter(wasSearched).length;
  const active = sources.filter(isActiveSource).length;
  const replayed = sources.filter(row => row.status === "fixture").length;
  const labels: Record<Coverage["status"], string> = {
    ok: "Live hits", cached: "From cache", fixture: "Offline fixture", empty: "No matches",
    manual: "Direct lookup", blocked: "Publisher access blocked", unavailable: "Publisher unavailable", skipped: "Query scope",
    "rate-limited": "Publisher asked us to wait", capped: "Bounded coverage", "policy disabled": "Authorization inactive", "terms unreviewed": "Publisher terms need review",
  };
  function explanation(row: Coverage) {
    if (row.status === "blocked" && /robots|automated|challenge/i.test(row.detail))
      return "This source did not provide usable permission for an automated lookup.";
    if (row.status === "unavailable" && /size limit|byte count/i.test(row.detail))
      return "This publisher file is too large for live search. Import an approved release in Local official snapshots.";
    if (row.status === "unavailable" && /timed? out|deadline/i.test(row.detail))
      return "The publisher did not respond before this search ended.";
    if (row.status === "policy disabled" || row.status === "terms unreviewed")
      return "PublicScope needs the required setup or publisher approval before it can search this source.";
    return row.detail;
  }
  const supplemental: Coverage[] = supplementalCoverage(rows, evaluations);
  return <div>
    {!offline && portals.length > 0 && <div className="coverage-launch">
      <button className="button primary" type="button" disabled={opening} onClick={() => void openPortals()}>
        Open All Official Portals in Chrome
      </button>
      <span>{portals.length} portals</span>
      {feedback && <p role="status">{feedback}</p>}
    </div>}
    <details className="coverage surface">
    <summary><strong>{offline ? "Source coverage" : "Coverage & Direct Lookup"}</strong><span>{offline ? `${replayed} replayed · ${available} searched` :
      evaluations.length ? `${active} of ${sources.length} source groups evaluated & active` :
        `${available} of ${sources.length} searched`}</span></summary>
    {!!evaluations.length && <section className="coverage-evaluations" aria-label="Registered source evaluations">
      <h3>{evaluations.length} source groups evaluated</h3>
      <dl>{evaluations.map(row => <div key={row.provider}>
        <dt>{row.provider}</dt><dd>
          <strong className={`coverage-badge coverage-${row.portal_in_batch && !wasSearched(row) ? "manual" : row.status.replaceAll(" ", "-")}`}>
            {row.portal_in_batch && !wasSearched(row) ? "Ready · 1-Click Portal" : labels[row.status]}
          </strong>
          <span>{row.detail}</span>
          {row.lookup_url && sourceLink(row.lookup_url, "Open official lookup")}
          {!offline && row.provider === "Tavily" && row.status === "policy disabled" &&
            <button type="button" className="button subtle" onClick={openSetup}>Open Tavily settings</button>}
          {row.receipts?.some(receipt => receipt.url !== row.lookup_url) && <details className="source-receipts">
            <summary>Publisher and snapshot details</summary>
            <ul>{row.receipts.filter(receipt => receipt.url !== row.lookup_url).map(receipt =>
              <li key={`${receipt.provider}-${receipt.url}`}>
                {sourceLink(receipt.url, receipt.family === "Local official snapshots" && receipt.status === "manual"
                  ? receipt.detail : receipt.provider)}
                {receipt.status !== "manual" && <span>{labels[receipt.status]} · {receipt.count}</span>}
              </li>)}</ul>
          </details>}
        </dd>
      </div>)}</dl>
    </section>}
    <ul>{supplemental.map(row => <li key={`${row.provider}-${row.url}`}>
      <div>{sourceLink(row.url, row.provider)}<span>{row.family}</span></div>
      <div><strong className={`coverage-badge coverage-${row.status.replaceAll(" ", "-")}`}><span aria-hidden="true">{row.status === "blocked" ? "⊘" : "•"}</span> {labels[row.status]}
        {(["ok", "empty", "cached", "fixture"].includes(row.status) || row.status === "capped" && row.count > 0) &&
          ` · ${row.count}`}</strong><span>{explanation(row)}</span>
        {["blocked", "unavailable", "policy disabled", "terms unreviewed"].includes(row.status) &&
          sourceLink(row.provider === "CMS NPI Registry" ? "https://npiregistry.cms.hhs.gov/search" : row.url, "Open official lookup")}
      </div>
    </li>)}</ul>
  </details></div>;
}

function narrows(candidate: Candidate, choice: SteeringChoice) {
  const facts = candidate.facts;
  if (choice.category === "city" || choice.category === "zip") {
    const label = choice.category === "city" ? "Reported city" : "Reported ZIP";
    return facts.some(fact => fact.label === label && String(fact.value).toLowerCase() === choice.value.toLowerCase());
  }
  if (choice.category === "middle") {
    return facts.some(fact => {
      if (fact.label !== "Name as reported") return false;
      const [left, right] = String(fact.value).toUpperCase().replace(/\./g, "").split(",").map(part => part.trim());
      if (["JR", "SR", "II", "III", "IV"].includes(choice.value)) {
        return right === choice.value || left.split(/\s+/).at(-1) === choice.value;
      }
      const words = (right && !/^(?:JR|SR|II|III|IV)$/.test(right) ? `${right} ${left}` : left).split(/\s+/);
      if (/^(?:JR|SR|II|III|IV)$/.test(words.at(-1) || "")) words.pop();
      return words.slice(1, -1).some(word => word.startsWith(choice.value));
    });
  }
  switch (choice.value) {
    case "Tax roll owners": return facts.some(fact => fact.label === "Owner on tax roll");
    case "Parcels": return facts.some(fact => fact.label === "Parcel ID");
    case "Non-homestead / rental situs leads": return candidate.parcel_context?.some(context => context.signals.length) ?? false;
    case "DBPR licensees": return facts.some(fact => fact.source.provider === "Florida DBPR");
    case "CMS providers": return facts.some(fact => fact.source.provider === "CMS NPI Registry");
    case "Business filings": return facts.some(fact => ["Florida Sunbiz", "SEC EDGAR"].includes(fact.source.provider));
    case "Public profiles": return candidate.handles.length > 0 || facts.some(fact => fact.source.kind === "open index");
    default: return false;
  }
}

export default function Workstation() {
  const [mode, setMode] = useState<Mode>("live");
  const tavily = useTavilySearch();
  const tavilyRun = useRef("");
  const [analystMode, setAnalystMode] = useState<AnalystMode>("auto");
  const [terra, setTerra] = useState("missing-key");
  const [sync, setSync] = useState<SyncStatus>();
  const [syncRevision, setSyncRevision] = useState(0);
  const [synthesisStatus, setSynthesisStatus] = useState("");
  const [synthesisLead, setSynthesisLead] = useState<IndexLead>();
  const [phoneResult, setPhoneResult] = useState<{ digits: string; rows: SnapshotRecord[] }>();
  const [phoneCommand, setPhoneCommand] = useState(false);
  const [given, setGiven] = useState("");
  const [full, setFull] = useState("");
  const [aliases, setAliases] = useState<Record<string, string[]>>({});
  const [countyDirectory, setCountyDirectory] = useState<{ fips: string; county: string; appraiser: string; clerk: string }[]>([]);
  const [directoryCounty, setDirectoryCounty] = useState("");
  const [excluded, setExcluded] = useState<string[]>([]);
  const [localities, setLocalities] = useState<string[]>([]);
  const [plan, setPlan] = useState<DiscoveryPlan>();
  const [interpretation, setInterpretation] = useState<DiscoveryPlan>();
  const [active, setActive] = useState<string>();
  const [watching, setWatching] = useState(false);
  const [progress, setProgress] = useState<DiscoveryProgress>();
  const [scopeNote, setScopeNote] = useState("");
  const [streamCoverage, setStreamCoverage] = useState<Coverage[]>([]);
  const [leads, setLeads] = useState<IndexLead[]>([]);
  const [captureOwner, setCaptureOwner] = useState("");
  const [accessEpoch, setAccessEpoch] = useState(0);
  const [stopping, setStopping] = useState(false);
  const [purgePending, setPurgePending] = useState(false);
  const [purgeMessage, setPurgeMessage] = useState("");
  const [result, setResult] = useState<SearchResult>();
  const [narrowing, setNarrowing] = useState<SteeringChoice[]>([]);
  const [chromeStatus, setChromeStatus] = useState<ChromeStatus>();
  const [chromePins, setChromePins] = useState<ChromeEvidence[]>([]);
  const [chromeControl, setChromeControl] = useState<{ id: string; token: string; epoch: number }>();
  const [chromeError, setChromeError] = useState("");
  const [chromeBusy, setChromeBusy] = useState(false);
  const [context, setContext] = useState<QueryContext>({ full_name: "", handle: "", city: "", state: "" });
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const [selected, setSelected] = useState<Fact>();
  const [related, setRelated] = useState<Fact[]>([]);
  const [solid, setSolid] = useState(false);
  const [view, setView] = useState<"records" | "social" | "timeline">("records");
  const [historyRevision, setHistoryRevision] = useState(0);
  const [historyQuery, setHistoryQuery] = useState("");
  const [transferCode, setTransferCode] = useState("");
  const [claimCode, setClaimCode] = useState("");
  const form = useRef<HTMLFormElement>(null);
  const owner = useRef<HTMLElement | SVGElement>(null);
  const running = useRef(false);
  const runOwner = useRef<string | undefined>(undefined);
  const runOwnerEpoch = useRef(0);
  const resettingRun = useRef("");
  const submitted = useRef<Record<string, string>>({});
  const aliasName = (given || (full.includes(",") ? full.split(",")[1]?.trim() : full.trim())?.split(/\s+/)[0] || "")
    .normalize("NFKC").trim().toLowerCase();

  useEffect(() => {
    const controller = new AbortController();
    void post("discovery-options", {}, controller.signal).then(async response => {
      if (response.ok) {
        const data = await response.json() as {
          aliases: Record<string, string[]>; terra_status?: string;
          counties?: typeof countyDirectory;
        };
        setAliases(data.aliases);
        setCountyDirectory(data.counties || []);
        setTerra(data.terra_status ?? "missing-key");
      }
    }).catch(() => undefined);
    return () => controller.abort();
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    let timer: number;
    async function refresh() {
      let delay = 30_000;
      try {
        const response = await post("bootstrap-status", {}, controller.signal);
        if (!response.ok) throw new Error("Source sync status unavailable");
        const status = await response.json() as SyncStatus;
        if (!controller.signal.aborted) setSync(status);
        if (status.running) delay = 2000;
      } catch {
        if (!controller.signal.aborted) setSync(undefined);
      }
      if (!controller.signal.aborted) timer = window.setTimeout(refresh, delay);
    }
    void refresh();
    return () => { controller.abort(); window.clearTimeout(timer); };
  }, [syncRevision]);

  const discoveryId = result?.status ? result.id : undefined;
  const chromeReady = !!chromeStatus && chromeStatus.status !== "unavailable";
  useEffect(() => {
    if (!chromeControl || !chromeReady) return;
    const controller = new AbortController();
    const timer = window.setInterval(async () => {
      try {
        const response = await post("chrome-copilot/status", { run_id: chromeControl.id, owner_epoch: chromeControl.epoch },
          controller.signal, chromeControl.token);
        if (controller.signal.aborted) return;
        if (response.ok) {
          const data = await response.json() as { state: ChromeStatus; pins: ChromeEvidence[] };
          if (!controller.signal.aborted) { setChromeStatus(data.state); setChromePins(data.pins); }
        } else if (response.status === 404 || response.status === 403) {
          setChromeControl(undefined);
          setChromeStatus(undefined);
        }
      } catch { /* Retry at the next interval. */ }
    }, 1200);
    return () => { controller.abort(); window.clearInterval(timer); };
  }, [chromeControl, chromeReady]);

  async function chromeAction(action: "resume" | "pin") {
    if (!chromeControl || chromeBusy) return;
    setChromeBusy(true);
    setChromeError("");
    try {
      const response = await post(`chrome-copilot/${action}`, { run_id: chromeControl.id, owner_epoch: chromeControl.epoch,
        ...(action === "pin" ? { receipt_id: chromeStatus?.receipt?.id } : {}) }, undefined, chromeControl.token);
      if (!response.ok) throw new Error(await requestError(response));
      const data = await response.json() as { state: ChromeStatus; pins: ChromeEvidence[] };
      setChromeStatus(data.state);
      setChromePins(data.pins);
    } catch (error) {
      setChromeError(error instanceof Error ? error.message : "Chrome action failed.");
    } finally { setChromeBusy(false); }
  }
  const allFacts = [...(result?.candidates.flatMap(candidate => [...candidate.facts,
    ...(candidate.parcel_context || []).flatMap(parcel => [
      ...parcel.signals, ...[...parcel.nearby, ...parcel.address_records, ...parcel.entity_records,
        ...(parcel.deed_records || [])].flatMap(item => item.facts),
    ]),
  ]) || []), ...(result?.local_matches || []).flatMap(item => item.facts)];
  const expiry = allFacts.reduce((soonest, fact) => fact.provenance?.expires_at ?
    Math.min(soonest, Date.parse(fact.provenance.expires_at)) : soonest, Infinity);
  useEffect(() => {
    if (!discoveryId) return;
    const controller = new AbortController();
    const check = async () => {
      try {
        const response = await post("discovery-read", { run_id: discoveryId }, controller.signal);
        if (!response.ok && response.status !== 404) return;
        const refreshed = response.ok ? await response.json() as SearchResult : undefined;
        if (!controller.signal.aborted) {
          setResult(current => current?.id === discoveryId ? refreshed : current);
          setSelected(current => current && isCurrent(current) ? current : undefined);
          setRelated(current => current.filter(isCurrent));
        }
      } catch { /* Retry on next focus. */ }
    };
    const refresh = () => void check();
    const timer = Number.isFinite(expiry) ? window.setTimeout(refresh, Math.min(2_147_000_000, Math.max(0, expiry - Date.now() + 100))) : undefined;
    window.addEventListener("focus", refresh);
    return () => { controller.abort(); window.clearTimeout(timer); window.removeEventListener("focus", refresh); };
  }, [discoveryId, expiry]);

  function inspect(fact: Fact, button: HTMLElement | SVGElement, citations: Fact[] = []) {
    if (!isCurrent(fact)) return;
    owner.current = button;
    setSelected(fact);
    setRelated(citations.filter(isCurrent));
  }

  function dismiss() {
    setSelected(undefined);
    requestAnimationFrame(() => owner.current?.focus());
  }

  function populateFixture() {
    if (!form.current) return;
    form.current.reset();
    setPhoneCommand(false);
    setGiven("Bob");
    setFull("");
    setExcluded([]);
    setPlan(undefined);
    setInterpretation(undefined);
    setLocalities([]);
    (form.current.elements.namedItem("city") as HTMLInputElement).value = "Boca Raton";
    (form.current.elements.namedItem("state") as HTMLInputElement).value = "FL";
    (form.current.elements.namedItem("zip_code") as HTMLInputElement).value = "33432";
    (form.current.elements.namedItem("first_name") as HTMLInputElement).focus();
    setMode("offline");
  }

  function loadExample(value: string) {
    if (!form.current) return;
    form.current.reset();
    setPhoneCommand(Boolean(publicPhoneDigits(value)));
    setGiven("");
    setFull("");
    setExcluded([]);
    setPlan(undefined);
    setInterpretation(undefined);
    const command = form.current.elements.namedItem("query") as HTMLInputElement;
    command.value = formatQueryField("query", value);
    command.focus();
  }

  async function runDiscovery(prepared: Pick<DiscoveryPlan, "id"> & Partial<Pick<DiscoveryPlan, "owner_token" | "owner_epoch">>,
    { chromeCopilot = false, tavilyQueries = [] as string[] } = {}) {
    tavily.clear();
    setSynthesisLead(undefined);
    setSynthesisStatus("");
    tavilyRun.current = tavilyQueries.length ? prepared.id : "";
    resettingRun.current = "";
    setActive(prepared.id);
    runOwner.current = prepared.owner_token;
    runOwnerEpoch.current = prepared.owner_epoch ?? 0;
    setCaptureOwner(prepared.owner_token || "");
    setChromeControl(prepared.owner_token ? { id: prepared.id, token: prepared.owner_token, epoch: prepared.owner_epoch ?? 0 } : undefined);
    setChromeStatus(undefined);
    setChromePins([]);
    setChromeError("");
    setAccessEpoch(epoch => epoch + 1);
    setWatching(!prepared.owner_token);
    setPlan(undefined);
    setProgress(undefined);
    setStreamCoverage([]);
    setLeads([]);
    setStopping(false);
    setTransferCode("");
    setPending(true);
    setNarrowing([]);
    setError("");
    try {
      let cursor = 0;
      let terminal = false;
      let webSearch: Promise<string | undefined> | undefined;
      function onEvent(event: string, data: unknown, sequence?: number) {
        if (resettingRun.current === prepared.id) return;
        if (sequence !== undefined && sequence <= cursor && event !== "snapshot") return;
        cursor = Math.max(cursor, sequence ?? 0);
        if (event === "progress") {
          const update = data as DiscoveryProgress;
          setProgress(update);
          setLeads(update.leads);
        } else if (event === "snapshot") {
          const update = data as { progress: DiscoveryProgress; coverage: Coverage[]; chrome?: ChromeStatus };
          setProgress(update.progress);
          setStreamCoverage(update.coverage);
          setLeads([]);
          if (update.chrome) setChromeStatus(update.chrome);
        } else if (event === "coverage") setStreamCoverage(rows => [...rows, data as Coverage]);
        else if (event === "chrome_status" || event === "chrome_needs_human") setChromeStatus(data as ChromeStatus);
        else if (event === "result") {
          terminal = true;
          const snapshot = data as SearchResult;
          setResult(snapshot);
          setLeads(snapshot.leads ?? []);
          const gdelt = snapshot.source_evaluations?.find(row => row.provider === "GDELT news");
          if (!snapshot.partial && gdelt && !wasSearched(gdelt)
              && ["blocked", "unavailable", "rate-limited", "capped"].includes(gdelt.status)) {
            void webSearch?.then(status => {
              if (prepared.owner_token && tavilyRun.current === prepared.id && (status === "ok" || status === "empty")) {
                tavilyRun.current = "";
                return tavily.searchRun(prepared.id, prepared.owner_token, prepared.owner_epoch, "news");
              }
            });
          }
        }
        else if (event === "error") { terminal = true; throw new Error((data as { detail: string }).detail); }
      }
      for (let attempt = 0; attempt < 3; attempt++) {
        const body = { run_id: prepared.id, cursor, owner_epoch: prepared.owner_epoch, chrome_copilot: chromeCopilot };
        let response;
        try {
          response = await post("search-stream", body, undefined, prepared.owner_token);
        } catch (failure) {
          if (attempt === 2) throw failure;
          continue;
        }
        if (resettingRun.current === prepared.id) break;
        if (response.status === 204) {
          const snapshot = await post("discovery-read", { run_id: prepared.id });
          if (!snapshot.ok) throw new Error(await requestError(snapshot));
          const restored = await snapshot.json() as SearchResult;
          if (resettingRun.current !== prepared.id) {
            setResult(restored);
            setLeads(restored.leads ?? []);
          }
          break;
        }
        if (!response.ok) throw new Error(await requestError(response));
        if (tavilyRun.current === prepared.id && prepared.owner_token && !webSearch) {
          webSearch = tavily.searchRun(prepared.id, prepared.owner_token, prepared.owner_epoch);
        }
        try {
          await readSearchStream(response, onEvent);
          break;
        } catch (failure) {
          if (terminal || attempt === 2) throw failure;
        }
      }
    } catch (error) {
      if (resettingRun.current !== prepared.id) {
        setError(error instanceof Error ? error.message : "Discovery failed.");
      }
    } finally {
      setActive(undefined);
      setProgress(undefined);
      setPending(false);
      setStopping(false);
      setWatching(false);
      runOwner.current = undefined;
      running.current = false;
    }
  }

  async function stopDiscovery() {
    setAccessEpoch(epoch => epoch + 1);
    if (!active || !runOwner.current) return;
    tavilyRun.current = "";
    tavily.clear();
    setStopping(true);
    try {
      const response = await post("discovery-stop", { run_id: active, owner_epoch: runOwnerEpoch.current }, undefined, runOwner.current);
      if (!response.ok) throw new Error(await requestError(response));
    } catch (error) {
      setStopping(false);
      setError(error instanceof Error ? error.message : "The local Stop request failed.");
    }
  }

  async function offerTransfer() {
    if (!active || !runOwner.current) return;
    tavilyRun.current = "";
    tavily.clear();
    const response = await post("discovery-transfer", { run_id: active, owner_epoch: runOwnerEpoch.current }, undefined, runOwner.current);
    if (response.ok) setTransferCode((await response.json() as { code: string }).code);
    else setError(await requestError(response));
  }

  async function claimTransfer(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (running.current) return;
    running.current = true;
    try {
      const status = await post("active-discovery", {});
      if (!status.ok) throw new Error(await requestError(status));
      const { run_id } = await status.json() as { run_id: string | null };
      if (!run_id) throw new Error("There is no active run to transfer.");
      const owner_token = Array.from(crypto.getRandomValues(new Uint8Array(32)), byte => byte.toString(16).padStart(2, "0")).join("");
      const code = claimCode.trim();
      const prepare = await post("discovery-transfer", { run_id, code, phase: "prepare" }, undefined, owner_token);
      if (!prepare.ok) throw new Error(await requestError(prepare));
      const expected = await prepare.json() as { owner_epoch: number };
      const commit = () => post("discovery-transfer", { run_id, code, phase: "commit", ...expected }, undefined, owner_token);
      let response = await commit().catch(() => undefined);
      if (!response || response.status === 502 || response.status === 503) response = await commit();
      if (!response.ok) throw new Error(await requestError(response));
      const { owner_epoch } = await response.json() as { owner_epoch: number };
      setClaimCode("");
      await runDiscovery({ id: run_id, owner_token, owner_epoch });
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "The transfer could not be completed.");
    } finally {
      running.current = false;
    }
  }

  async function resetDiscovery() {
    const owner = runOwner.current;
    if (!active || !owner || !window.confirm("Discard this search and its local copies?")) return;
    tavilyRun.current = "";
    tavily.clear();
    const body = { run_id: active, owner_epoch: runOwnerEpoch.current };
    setStopping(true);
    try {
      const challenge = await post("discovery-reset", body, undefined, owner);
      if (!challenge.ok) throw new Error(await requestError(challenge));
      const { nonce } = await challenge.json() as { nonce: string };
      resettingRun.current = active;
      const response = await post("discovery-reset", { ...body, nonce }, undefined, owner);
      if (!response.ok) throw new Error(await requestError(response));
      setResult(undefined);
      setSelected(undefined);
      setProgress(undefined);
      setLeads([]);
      setCaptureOwner("");
      setAccessEpoch(epoch => epoch + 1);
      setTransferCode("");
    } catch (failure) {
      resettingRun.current = "";
      setError(failure instanceof Error ? failure.message : "The local reset failed.");
    } finally {
      setStopping(false);
    }
  }

  async function watchDiscovery() {
    if (running.current) return;
    running.current = true;
    setError("");
    try {
      const response = await post("active-discovery", {});
      if (!response.ok) throw new Error(await requestError(response));
      const { run_id } = await response.json() as { run_id: string | null };
      if (!run_id) throw new Error("There is no active discovery to watch.");
      setResult(undefined);
      await runDiscovery({ id: run_id });
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "Could not watch this run.");
    } finally {
      running.current = false;
    }
  }

  async function purge() {
    tavily.clear();
    setPurgePending(true);
    setPurgeMessage("");
    try {
      const response = await post("purge", { confirm: true });
      if (!response.ok) throw new Error(await requestError(response));
      setResult(undefined);
      setSelected(undefined);
      setPlan(undefined);
      setLeads([]);
      setPurgeMessage("Local searches, cache, dossiers and attached photos cleared.");
      setSyncRevision(revision => revision + 1);
    } catch (error) {
      setPurgeMessage(error instanceof Error ? error.message : "Purge failed.");
    } finally {
      setPurgePending(false);
    }
  }

  async function submit(criteria: Record<string, string>, deselected: string[] = [],
    { forceResearch = false, chromeCopilot = false } = {}) {
    if (running.current || purgePending) return;
    if (publicPhoneDigits(criteria.query || criteria.keyword || criteria.full_name)) {
      await reversePhone(criteria.query || criteria.keyword || criteria.full_name);
      return;
    }
    setPhoneResult(undefined);
    tavily.clear();
    criteria = Object.fromEntries(Object.entries(criteria).map(([field, value]) => [field, formatQueryField(field, value)]));
    setCaptureOwner("");
    setChromeControl(undefined);
    setChromeStatus(undefined);
    setChromePins([]);
    setAccessEpoch(epoch => epoch + 1);
    running.current = true;
    const { age_min, age_max, confirm_public_research, confirm_model_cost, ...fields } = criteria;
    submitted.current = { ...fields, age_min, age_max, confirm_public_research };
    const costConsent = form.current?.elements.namedItem("confirm_model_cost");
    if (costConsent instanceof HTMLInputElement) costConsent.checked = false;
    const recent = (criteria.query || [criteria.full_name || [criteria.first_name, criteria.last_name].filter(Boolean).join(" "),
      criteria.handle, criteria.city, criteria.county, criteria.zip_code, criteria.keyword].filter(Boolean).join(" ")).trim();
    if (recent) void deskAction("recent", { query: recent }).then(() => {
      setHistoryQuery(recent);
      setHistoryRevision(value => value + 1);
    }).catch(() => {});
    setPending(true);
    setPlan(undefined);
    setInterpretation(undefined);
    setLocalities([]);
    setError("");
    setResult(undefined);
    setLeads([]);
    setStreamCoverage([]);
    setScopeNote("");
    if (fields.city?.includes(",") && !fields.county && !fields.state && !fields.zip_code) {
      fields.locality = fields.city;
      delete fields.city;
    } else if (fields.city && /^\d{5}$/.test(fields.city) && !fields.zip_code) {
      fields.zip_code = fields.city;
      delete fields.city;
    } else if (fields.city?.toLowerCase().endsWith(" county") && !fields.county) {
      fields.county = fields.city;
      delete fields.city;
    }
    try {
      const { query, ...filters } = fields;
      const research = !!query || forceResearch;
      const response = await post(research ? "research-plan" : "smart-plan", {
        ...Object.fromEntries(Object.entries(filters).filter(([, value]) => value)),
        ...(research ? { query: query || "" } : {}),
        age_min: age_min ? Number(age_min) : null, age_max: age_max ? Number(age_max) : null,
        excluded_aliases: deselected, mode, analyst_mode: analystMode,
        chrome_copilot: mode === "live" && chromeCopilot,
        allow_remote_analyst: analystMode === "openrouter" ||
          (analystMode === "auto" || analystMode === "openai") && terra === "ready" && confirm_model_cost === "on",
        confirm_public_research: confirm_public_research === "on",
        fec_evaluation: mode === "live" && confirm_public_research === "on",
      });
      if (!response.ok) {
        const data = await response.json().catch(() => null);
        if (Array.isArray(data?.localities)) setLocalities(data.localities);
        throw new Error(typeof data?.detail === "string" ? data.detail : "The search could not be prepared.");
      }
      const prepared = await response.json() as DiscoveryPlan;
      if (prepared.county_fips) setDirectoryCounty(prepared.county_fips);
      if (prepared.research || prepared.developer_choices?.length) setInterpretation(prepared);
      if (prepared.neighborhood) setScopeNote(prepared.city ?
        `${prepared.neighborhood} uses ${prepared.city} for search context.` :
        `${prepared.neighborhood} is postal context for ZIP ${prepared.zip_code}.`);
      const subject = prepared.research?.subject;
      setContext({ full_name: prepared.research?.intent === "person" ? subject || "" :
        fields.full_name || [fields.first_name, fields.last_name].filter(Boolean).join(" "),
        handle: prepared.research?.intent === "handle" ? subject || "" : fields.handle || "",
        keyword: prepared.research?.intent === "keyword" ? subject : fields.keyword,
        city: prepared.city, county: prepared.county, state: prepared.state, zip: prepared.zip_code });
      if (mode === "live") setPlan(prepared);
      else await runDiscovery(prepared);
    } catch (error) {
      setError(error instanceof Error ? error.message : "Search failed.");
    } finally {
      running.current = false;
      setPending(false);
    }
  }

  function submitSearch(searchForm: HTMLFormElement, chromeCopilot = false) {
    const criteria = Object.fromEntries(Array.from(new FormData(searchForm), ([key, value]) => [key, String(value).trim()]));
    delete criteria.mode;
    void submit(criteria, excluded, { chromeCopilot });
  }

  function search(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    submitSearch(event.currentTarget);
  }

  function openChromeCopilot() {
    const searchForm = form.current;
    if (searchForm?.reportValidity()) submitSearch(searchForm, true);
  }

  function follow(pivot: Pick<AnalystPivot, "query">) {
    if (!form.current || running.current) return;
    form.current.reset();
    setExcluded([]);
    setGiven(formatQueryField("first_name", pivot.query.first_name || ""));
    setFull(formatQueryField("full_name", pivot.query.full_name || ""));
    for (const [key, value] of Object.entries(pivot.query)) {
      const input = form.current.elements.namedItem(key);
      if (input instanceof HTMLInputElement && key !== "first_name" && key !== "full_name") input.value = formatQueryField(key, value);
    }
    form.current.scrollIntoView({ block: "start" });
    void submit(pivot.query, [], { forceResearch: !!interpretation?.research });
  }

  const shortcuts = indexShortcuts(context.full_name || context.handle || context.keyword || "", context.city, context.county);
  const tavilyQueries = tavily.enabled ? plan?.tavily_queries ?? (plan?.tavily_query ? [plan.tavily_query] : []) : [];
  const steering = result?.steering || progress?.steering;
  const visibleCandidates = result?.candidates.filter(candidate => narrowing.every(choice => narrows(candidate, choice))) || [];
  const pinnedBrowserPages = [...new Map([...(result?.chrome_evidence || []), ...chromePins].map(pin => [pin.id, pin])).values()];
  const openAISelected = analystMode === "auto" || analystMode === "openai";
  const providerStatus = analystMode === "ollama" ? "Local Ollama selected" : analystMode === "openrouter" ? "OpenRouter selected" :
    openAISelected && terra === "ready" ?
      "Analyst: gpt-6.1-terra Live" : "Analyst: $0 Built-In Strategist";

  async function reversePhone(value: string) {
    const digits = publicPhoneDigits(value);
    if (!digits || running.current || purgePending) return;
    running.current = true;
    setError("");
    setPending(true);
    setPhoneResult(undefined);
    setPlan(undefined);
    setInterpretation(undefined);
    tavily.clear();
    try {
      const receipt = await post("snapshot-search", { text: digits, phone: true });
      if (!receipt.ok) throw new Error(await requestError(receipt));
      setPhoneResult({ digits, rows: await receipt.json() });
    } catch {
      setError("The local registry phone lookup could not complete.");
    } finally {
      running.current = false;
      setPending(false);
    }
  }
  const phoneQuery = phoneResult && `"${phoneResult.digits.slice(0, 3)}-${phoneResult.digits.slice(3, 6)}-${phoneResult.digits.slice(6)}" OR "(${phoneResult.digits.slice(0, 3)}) ${phoneResult.digits.slice(3, 6)}-${phoneResult.digits.slice(6)}"`;

  async function synthesizeLead() {
    if (!synthesisLead) return;
    const lead = synthesisLead;
    setSynthesisLead(undefined);
    if (!tavily.pins.some(pin => pin.url === lead.url)) tavily.togglePin(lead);
    setSynthesisStatus("Checking Terra…");
    const options = [{ category: "public index lead", label: "Open the pinned publisher" }];
    if (result?.candidates.length) options.push({ category: "official record", label: "Review cited registry records" });
    if (result?.candidates.some(candidate => candidate.deduction?.timeline.length)) {
      options.push({ category: "dated observation", label: "Check the cited timeline" });
    }
    try {
      const response = await fetch("/api/terra-provider", { method: "POST",
        headers: { "Content-Type": "application/json" }, body: JSON.stringify({
          operation: "synthesize", consent: true, options: options.map(option => option.category),
        }) });
      if (!response.ok) throw new Error("Terra unavailable");
      const answer: { status: string; order?: number[] } = await response.json();
      const ranking = answer.order?.map(index => options[index]?.label);
      setSynthesisStatus(answer.status === "ready" && ranking?.length === options.length && ranking.every(Boolean)
        ? `Terra review order: ${ranking.join(" · ")}.` : "Lead pinned. Terra could not verify the synthesis.");
    } catch {
      setSynthesisStatus("Lead pinned. Terra could not complete the synthesis.");
    }
  }

  return <div className={solid ? "workstation solid" : "workstation"}>
    <header className="topbar">
      <div className="header-inner">
        <Link className="brand" href="/"><span className="brand-mark" aria-hidden="true"><i /></span>
          <span>PublicScope<span className="brand-version"> OSINT</span></span></Link>
        {sync && <p className="status-chip sync-pill" role="status">
          {sync.sources.length} registered sources · {sync.paused ? "Auto-sync paused" : sync.running ? "Auto-sync running" :
            sync.active_snapshots ? `${sync.active_snapshots} local ${sync.active_snapshots === 1 ? "snapshot" : "snapshots"}` : "Awaiting public releases"}
        </p>}
        <label className="analyst-selector">AI Analyst Mode
          <select value={analystMode} disabled={pending} onChange={event => {
            setAnalystMode(event.target.value as AnalystMode);
            setPlan(undefined);
          }}>
            {Object.entries(analystLabels).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </select>
        </label>
        <button type="button" className="button subtle display-toggle" aria-pressed={solid} onClick={() => setSolid(value => !value)}>
          <span className="sr-only">Solid surfaces. </span>High-Contrast Solid Mode
        </button>
      </div>
    </header>

    <main className="workspace">
      <section className="search-hero" aria-labelledby="search-title">
      <div className="intro">
        <p className="eyebrow"><span className="status-dot" aria-hidden="true" /> LOCAL WORKSTATION</p>
        <h1 id="search-title">Public records search</h1>
        <p>Search property rolls, professional licenses, business filings and public profiles. Inspect the source behind each result.</p>
      </div>
      <form className="search surface" ref={form} onSubmit={search} onChange={() => setPlan(undefined)}
        onChangeCapture={event => {
          if (event.target instanceof HTMLInputElement && event.target.type === "text" &&
              !(event.nativeEvent instanceof InputEvent && event.nativeEvent.isComposing)) formatInput(event.target);
        }} onCompositionEnd={event => {
          if (event.target instanceof HTMLInputElement) formatInput(event.target);
        }} aria-label="Public records search">
        <fieldset disabled={pending || purgePending}>
          <legend className="sr-only">Search fields</legend>
          <div className="command">
            <label className="field command-field">Ask or Search Anything
              <input name="query" autoComplete="off" maxLength={280} placeholder="Alex In Boynton Beach"
                onChange={event => {
                  setPhoneCommand(Boolean(publicPhoneDigits(event.target.value)));
                  setInterpretation(undefined);
                }} />
            </label>
            <p className="strategist-status">{providerStatus}</p>
            <div className="command-actions" aria-label="Quick-start examples">
              {["Alex in Boynton", "33498 West Boca", "Miami LLC", "@handle"].map(example =>
                <button key={example} type="button" className="button subtle" onClick={() => loadExample(example)}>{example}</button>)}
            </div>
          </div>
          {interpretation?.research && <section className="query-interpretation" aria-label="AI query interpretation" aria-live="polite">
            <h2>AI query interpretation</h2>
            <ul className="research-chips">
              {interpretation.research.subject && <li>{interpretation.research.subject}</li>}
              {(interpretation.city || interpretation.county || interpretation.state) && <li>{[interpretation.city,
                interpretation.county ? `${interpretation.county} County` : "", interpretation.state].filter(Boolean).join(", ")}</li>}
              {interpretation.county_fips && <li>County FIPS {interpretation.county_fips}</li>}
              {interpretation.zip_code && <li>ZIP {interpretation.zip_code}</li>}
              {interpretation.variants.length > 1 && <li>Names {interpretation.variants.join(", ")}</li>}
              {interpretation.research.alternate_surname && <li>Surname search for {interpretation.research.alternate_surname}</li>}
            </ul>
            {interpretation.research.note && <p>{interpretation.research.note}</p>}
            {!!interpretation.research.locality_choices?.length && <div className="discovery-actions">
              {interpretation.research.locality_choices.map(([city, county, label]) =>
                <button type="button" className="button secondary" key={county}
                  onClick={() => void submit({ ...submitted.current, locality: "", city, county }, excluded, { forceResearch: true })}>
                  Use {city}, {label} County
                </button>)}
            </div>}
            <details>
              <summary>Research plan</summary>
              <ol>{interpretation.research.angles.map(angle => <li key={angle}>{angle}</li>)}</ol>
              {!!interpretation.research.zip_hints.length && <p>ZIP search hints {interpretation.research.zip_hints.slice(0, 20).join(", ")}</p>}
            </details>
          </section>}
          {!!interpretation?.developer_choices?.length && !interpretation.selected_profile_provider &&
            <div className="discovery-actions" aria-label="Optional profile publishers">
              {interpretation.developer_choices.map(choice =>
                <button type="button" className="button secondary" key={choice.provider} onClick={() => {
                  const input = form.current?.elements.namedItem("handle") as HTMLInputElement | null;
                  const entered = input?.value.trim() || (interpretation.research?.intent === "handle" ? interpretation.research.subject : "") || submitted.current.handle;
                  if (!entered) { input?.focus(); setError("Enter the exact publisher handle or ORCID iD first."); return; }
                  void submit({ ...submitted.current, handle: entered, handle_provider: choice.provider }, excluded,
                    { forceResearch: !!interpretation.research });
                }}>Search {choice.label}</button>)}
            </div>}
          <div className="search-primary">
            <label className="field name-field">First name
              <input name="first_name" placeholder="First name" autoComplete="off" maxLength={40}
                value={given} onChange={event => { setGiven(event.target.value); setExcluded([]); }} />
            </label>
            <label className="field">Last name<input name="last_name" placeholder="Last name" autoComplete="off" maxLength={64} /></label>
            <label className="field handle-field">@Username / Social Handle
              <input name="handle" placeholder="@username" autoComplete="off" maxLength={40} />
            </label>
            <label className="field">City<input name="city" placeholder="City or City, State" autoComplete="off" maxLength={64} /></label>
            <label className="field">County<input name="county" placeholder="County or FIPS" autoComplete="off" maxLength={64} /></label>
            <label className="field">State<input name="state" placeholder="FL" autoComplete="off" maxLength={2} pattern="[A-Za-z]{2}" /></label>
            <label className="field">ZIP<input name="zip_code" placeholder="33432" autoComplete="off" maxLength={5} pattern="[0-9]{5}" inputMode="numeric" /></label>
            <label className="field keyword-field">Company, license or parcel
              <input name="keyword" placeholder="Keyword or identifier" autoComplete="off" maxLength={100} />
            </label>
          </div>
          {!!aliases[aliasName]?.length && <div className="sparse-criteria"><fieldset className="mode-picker">
            <legend>Nickname variants</legend><div>{aliases[aliasName].map(alias =>
              <label key={alias}><input type="checkbox" checked={!excluded.includes(alias)}
                onChange={event => setExcluded(event.target.checked ? excluded.filter(value => value !== alias) : [...excluded, alias])} /> {alias}</label>)}</div>
          </fieldset></div>}
          <details className="advanced" open={full ? true : undefined}>
            <summary>Additional match criteria</summary>
            <div className="advanced-fields">
              <label className="field">Full name<input name="full_name" placeholder="First, middle and last" autoComplete="off" maxLength={100}
                value={full} onChange={event => { setFull(event.target.value); setExcluded([]); }} /></label>
              <label className="field">Middle initial<input name="middle" autoComplete="off" maxLength={1} /></label>
              <label className="field">Minimum age<input name="age_min" type="number" inputMode="numeric" min="0" max="120" /></label>
              <label className="field">Maximum age<input name="age_max" type="number" inputMode="numeric" min="0" max="120" /></label>
            </div>
          </details>
          <div className="search-footer">
            <fieldset className="mode-picker">
              <legend>Search mode</legend>
              <div>
                <label><input type="radio" name="mode" checked={mode === "offline"} onChange={() => setMode("offline")} /> Offline fixtures</label>
                <label><input type="radio" name="mode" checked={mode === "live"} onChange={() => setMode("live")} /> Live public registries + open web</label>
              </div>
            </fieldset>
            <div className="search-actions">
              <button type="button" className="button subtle" onClick={populateFixture}>Load sample</button>
              <button type="submit" className="button primary"><span className="search-icon" aria-hidden="true" />
                {phoneCommand ? "Search registry phone" : mode === "live" ? "Preview live search" : "Search records"}</button>
              {mode === "live" && <button type="button" className="button secondary" onClick={openChromeCopilot}>Open in Chrome Co-Pilot</button>}
            </div>
          </div>
          {openAISelected && terra === "ready" && !phoneCommand && <label className="social-attestation">
            <input name="confirm_model_cost" type="checkbox" /> Allow one optional OpenAI advisory call per search, up to $0.02. Only anonymous options leave this workstation.
          </label>}
          {mode === "live" && <div className="social-investigation">
            <p className="live-note">Live mode sends search terms to the approved registries in the preview.</p>
            <label className="live-note social-attestation">
              <input type="checkbox" name="confirm_public_research" required={!phoneCommand} aria-describedby="fec-scope" />
              I confirm a lawful purpose and an adult subject for this live search.
            </label>
            <p id="fec-scope" className="candidate-note">This confirmation includes noncommercial, non-solicitation use of eligible OpenFEC contributor records.</p>
          </div>}
          {analystMode === "openrouter" && <p className="live-note">OpenRouter receives anonymous signal categories for this search. Record links, names and photos stay on this workstation.</p>}
        </fieldset>
        {mode === "live" && <div className="social-investigation">
          <label className="live-note social-attestation">
            <input type="checkbox" checked={tavily.enabled} disabled={!tavily.ready}
              onChange={event => {
                if (!event.target.checked) tavilyRun.current = "";
                tavily.select(event.target.checked);
              }} />
            Include live web leads from Tavily
          </label>
          {!tavily.ready && <div className="access-actions">
            <p className="live-note">{tavily.access?.detail || "Checking Tavily access…"}</p>
            <button type="button" className="button subtle" onClick={() => document.getElementById("connect-provider")?.click()}>
              Review Tavily setup</button>
          </div>}
        </div>}
      </form>
      </section>
      <CaseShelf query={historyQuery} revision={historyRevision} load={loadExample} />
      {!!countyDirectory.length && <details className="surface discovery-panel">
        <summary>Official Florida public records</summary>
        <div className="social-investigation">
          <label className="field">County directory
            <select value={directoryCounty} onChange={event => setDirectoryCounty(event.target.value)}>
              <option value="">Choose a Florida county</option>
              {countyDirectory.map(county => <option value={county.fips} key={county.fips}>{county.county}</option>)}
            </select>
          </label>
          {countyDirectory.filter(county => county.fips === directoryCounty).map(county =>
            <div key={county.fips} className="discovery-actions">
              <a className="button secondary" href={county.appraiser} target="_blank" rel="noopener noreferrer">
                {county.county} Property Appraiser
              </a>
              <a className="button secondary" href={county.clerk} target="_blank" rel="noopener noreferrer">
                {county.county} Clerk Official Records
              </a>
            </div>)}
          <div className="discovery-actions">
            <a className="button subtle" href="https://dos.fl.gov/sunbiz/search/" target="_blank" rel="noopener noreferrer">Sunbiz records</a>
            <a className="button subtle" href="https://www2.myfloridalicense.com/instant-public-records/" target="_blank" rel="noopener noreferrer">DBPR license records</a>
            <a className="button subtle" href="https://www.fdacs.gov/Business-Services/Private-Security" target="_blank" rel="noopener noreferrer">FDACS security licensing</a>
          </div>
        </div>
      </details>}
      <LocalEvidence inspect={inspect} revision={`${result?.id ?? ""}|${purgePending}|${purgeMessage}`} />

      {plan && <section className="surface discovery-panel" aria-label="Live query preview">
        <h2>Live query preview</h2>
        {plan.neighborhood && <p>{plan.neighborhood}{plan.city ? ` uses ${plan.city} for search context.` : " is postal context. No municipality is inferred."}</p>}
        {plan.postal_status === "fallback" && <p>ZIP coverage is unverified. The search can continue with the ZIP and the selected county or Florida scope.</p>}
        {!!plan.county_options?.length && !plan.county_fips && <div className="command-actions">
          {plan.county_options.map(([fips, name]) => <button type="button" key={fips} className="button secondary"
            onClick={() => void submit({ ...submitted.current, county: fips, zip_code: plan.zip_code }, excluded)}>Use {name} County</button>)}
        </div>}
        <p>{[plan.variants.join(", ") || context.full_name || context.handle, plan.city,
          plan.county ? plan.county + " County" + (plan.county_fips ? " (" + plan.county_fips + ")" : "") : "",
          plan.state, plan.zip_code].filter(Boolean).join(" · ")}</p>
        <ul>{plan.recipients.map(item => <li key={item.provider}><strong>{item.provider}</strong> · {item.fields}</li>)}</ul>
        {plan.recipients.some(item => /property|parcel/i.test(item.provider)) &&
          <p>Parcel maps with published geometry may load Esri satellite tiles. Google Earth opens from the parcel panel.</p>}
        {!!tavilyQueries.length && <p><strong>Tavily receives</strong> {tavilyQueries.map(query =>
          <code key={query}>{query}</code>)}. If GDELT is unavailable, Tavily can check the same terms for news.</p>}
        <p>If an official live parcel supplies a map point, its explorer loads Esri imagery for that area.</p>
        {plan.preview_bounds && <p>Up to {plan.preview_bounds.hops} hops and {plan.preview_bounds.requests} requests.
          Follow-up hops can use up to {plan.preview_bounds.pivots_per_followup} cited pivots each.</p>}
        <div className="discovery-actions">
          <button type="button" className="button subtle" onClick={() => setPlan(undefined)}>Back to search</button>
          <button type="button" className="button primary" disabled={plan.research?.live_blocked}
            onClick={() => {
              if (running.current) return;
              running.current = true;
              void runDiscovery(plan, { chromeCopilot: plan.chrome_copilot, tavilyQueries });
            }}>Start live discovery</button>
        </div>
      </section>}

      <section className="results" aria-labelledby="results-title">
        <SnapshotWorkspace sync={sync} onSync={() => setSyncRevision(revision => revision + 1)} />
        <NonprofitLookup />
        <LicensedSearchSetup key={accessEpoch} setup={tavily.access} onTavilyChange={tavily.refresh} terra={terra}
          onTerraChange={status => {
            setTerra(status);
            if (status === "ready") setAnalystMode("auto");
          }} />
        {phoneResult && <section className="surface discovery-panel" aria-label="Published registry phone matches">
          <h2>Published registry phone matches</h2>
          {phoneResult.rows.length ? <ul className="relationship-evidence">{phoneResult.rows.map(row =>
            <SnapshotResult key={row.source.unit + row.locator} record={row} />)}</ul> :
            <p role="status">No matching published business number in the active local registry snapshots.</p>}
          {phoneResult.rows.length > 0 && tavily.phoneReady && <div className="access-actions">
            <code>{phoneQuery}</code>
            <button type="button" className="button secondary"
              onClick={() => { if (phoneQuery) void tavily.search([phoneQuery], phoneResult.digits); }}>Send this registry phone to Tavily</button>
          </div>}
        </section>}
        {tavily.receipt && <section className="surface discovery-panel" aria-labelledby="tavily-leads-title">
          <div className="panel-heading"><h2 id="tavily-leads-title">Tavily live web leads</h2>
            {["ok", "empty", "partial"].includes(tavily.receipt.status) && <span className="status-chip">Tavily Live</span>}
          </div>
          <p role="status">{tavily.receipt.status === "empty" ? "Tavily returned no web leads for this query." :
            tavily.receipt.detail || tavily.receipt.status}</p>
          {tavily.news && <p role="status">{tavily.news.status === "ok" ? "Tavily news fallback returned leads." :
            tavily.news.status === "empty" ? "Tavily news fallback returned no leads." : tavily.news.detail}</p>}
          <WebIndexLeads leads={tavily.receipt.leads || []} expanded pins={tavily.pins} onPin={tavily.togglePin}
            onSynthesize={setSynthesisLead} />
          {synthesisLead && <div className="access-actions">
            <span>Allow a billable Terra request using an anonymous lead category?</span>
            <button type="button" className="button secondary" onClick={() => void synthesizeLead()}>Confirm Terra synthesis</button>
            <button type="button" className="button subtle" onClick={() => setSynthesisLead(undefined)}>Cancel</button>
          </div>}
          {synthesisStatus && <p role="status">{synthesisStatus}</p>}
        </section>}
        <nav className="command-actions" aria-label="Investigation views">
          <button type="button" className="button secondary" aria-pressed={view === "records"} onClick={() => setView("records")}>Evidence Board</button>
          <button type="button" className="button secondary" aria-pressed={view === "social"} onClick={() => setView("social")}>Social Matrix</button>
          <button type="button" className="button secondary" aria-pressed={view === "timeline"} onClick={() => setView("timeline")}>Timeline</button>
        </nav>
        {view === "records" && tavily.pins.length > 0 && <section className="surface discovery-panel" aria-label="Evidence Board web leads">
          <WebIndexLeads leads={tavily.pins} expanded label="Pinned Tavily web leads" />
        </section>}
        {view === "social" && <SocialMatrix context={{ ...context, name: context.full_name, zip: context.zip,
          neighborhood: (interpretation || plan)?.neighborhood }} />}
        {view === "timeline" && <section className="surface discovery-panel" aria-label="Chronological Timeline">
          <h2>Chronological Timeline</h2>
          <p>Compare dated observations across the current results.</p>
          <ol className="case-timeline">{(result?.candidates || []).flatMap(candidate => (candidate.deduction?.timeline || [])
            .map((event, index) => ({ ...event, key: candidate.id + index, candidate: candidate.name })))
            .sort((left, right) => left.date.localeCompare(right.date)).map(event => <li key={event.key}>
              <time dateTime={event.date}>{event.date}</time><strong>{event.candidate} · {event.label}</strong>
              {event.evidence[0] && event.evidence[0].provenance?.export !== false &&
                <CopyText text={citeFact(event.evidence[0])}>Copy citation</CopyText>}
            </li>)}</ol>
          {(result?.candidates || []).slice(0, 8).filter(candidate => candidate.status).map(candidate =>
            <OperatorSocialEvidence key={candidate.id} entityId={candidate.id} ownerToken={captureOwner} />)}
        </section>}
        <div className="section-header">
          <h2 id="results-title">Candidates {result && <span>{visibleCandidates.length}</span>}</h2>
          {result && <span className="mode-label">{result.mode === "offline" ? "Synthetic fixtures" : "Live public records"}</span>}
          {!pending && !result && <button type="button" className="button subtle" onClick={() => void watchDiscovery()}>
            Watch active search
          </button>}
        </div>
        {!pending && <details className="surface discovery-panel"><summary>Take over a search from another tab</summary>
          <form className="command-actions" onSubmit={claimTransfer}>
            <label className="field">One-use transfer code<input autoComplete="off" pattern="[a-f0-9]{32}" maxLength={32}
              required value={claimCode} onChange={event => setClaimCode(event.target.value)} /></label>
            <button type="submit" className="button secondary">Take over search</button>
          </form>
        </details>}
        {error && <div className="empty surface" role="alert"><h3>Search could not complete</h3><p>{error}</p>
          {localities.length > 0 && <ul className="localities">{localities.map(place => <li key={place}>{place}</li>)}</ul>}</div>}
        {(pending || result) && <SummaryStrip rows={result?.coverage ?? streamCoverage} pending={pending}
          tavilyHits={tavily.receipt?.leads?.length ?? 0} tavilyPending={tavily.receipt?.status === "searching"} />}
        {pending && <div className="stream-status surface" role="status">
          <h3>{phoneCommand ? "Checking published registry phones…" :
            `Searching ${mode === "offline" ? "local fixtures" : "public registries"}…`}</h3>
          <div className="search-skeleton" aria-hidden="true"><span /><span /><span /></div>
          {progress && <p>{progress.stage}</p>}
          {streamCoverage.length > 0 && <p>{streamCoverage.at(-1)?.provider} · {streamCoverage.at(-1)?.count} hits · {streamCoverage.at(-1)?.status}</p>}
          {watching && <p>Read-only view</p>}
          {active && !watching && <button className="button secondary" type="button" disabled={stopping} onClick={() => void stopDiscovery()}>
            {stopping ? "Stopping…" : "Stop discovery"}</button>}
          {active && !watching && <button className="button subtle" type="button" onClick={() => void offerTransfer()}>
            Create tab transfer code</button>}
          {active && !watching && <button className="button subtle" type="button" disabled={stopping}
            onClick={() => void resetDiscovery()}>Discard this search</button>}
          {transferCode && <p>Copy this code into the other tab within one minute. <code>{transferCode}</code></p>}
        </div>}
        {chromeStatus && <section className="surface copilot" aria-label="Live Chrome Co-Pilot">
          <h3>Live Chrome Co-Pilot</h3>
          <p role="status">{chromeStatus.detail}</p>
          {chromeStatus.receipt && <p>{sourceLink(chromeStatus.receipt.source.url, chromeStatus.receipt.title)}</p>}
          {chromeControl && chromeReady && <div className="copilot-options">
            {["needs_human", "ready", "pinned"].includes(chromeStatus.status) && <button type="button"
              className={chromeStatus.status === "needs_human" ? "button primary" : "button secondary"} disabled={chromeBusy}
              onClick={() => void chromeAction("resume")}>
              {chromeStatus.status === "needs_human" ? "Take Control in Chrome → Click Resume When Ready" : "Resume Chrome review"}</button>}
            {chromeStatus.status === "ready" && chromeStatus.receipt && <button type="button" className="button primary"
              disabled={chromeBusy} onClick={() => void chromeAction("pin")}>Pin to Evidence Board &amp; Update Terra Summary</button>}
          </div>}
          {chromeError && <p role="alert">{chromeError}</p>}
          {!!shortcuts.length && <details className="index-shortcuts">
            <summary>Open other native searches</summary>
            <ul className="social-matrix">{shortcuts.map(link => <li key={link.label}>
              {sourceLink(link.url, link.label)}{link.terms && <code>{link.terms}</code>}
            </li>)}</ul>
          </details>}
          <ChromeEvidenceList pins={pinnedBrowserPages} />
        </section>}
        {(pending && active || !!steering?.questions.length) && <section className="surface copilot" aria-label="Terra Co-Pilot: Optional Narrow-Down">
          <h3>Terra Co-Pilot: Optional Narrow-Down</h3>
          {!steering ? <p>Waiting for the first set of source results.</p> : <>
            <p className="candidate-note">{steering.model_id || "Built-in strategist"} · {pending ?
              "Selected filters apply as soon as results arrive." : "Selections filter the current candidates."}</p>
            {steering.questions.map(question => <div className="roll-signal" key={question.label}>
              <strong>{question.label}</strong><div className="copilot-options">
                {question.choices.map(choice => {
                  const selected = narrowing.some(item => item.category === choice.category && item.value === choice.value);
                  return <button type="button" className="button secondary" aria-pressed={selected} key={choice.value}
                    onClick={() => setNarrowing(items => [...items.filter(item => item.category !== choice.category),
                      ...(selected ? [] : [choice])])}>{choice.value}</button>;
                })}
              </div>
            </div>)}
            {!!narrowing.length && <button type="button" className="button subtle" onClick={() => setNarrowing([])}>Clear filters</button>}
          </>}
        </section>}
        {pending && progress && progress.outgoing.length > 0 &&
          <details className="surface discovery-panel" aria-label="Outbound requests">
            <summary>Outbound requests</summary><ol>{progress.outgoing.map((item, index) => <li key={`${item.url}-${index}`}>
              Hop {item.hop} · {item.provider} · {item.state === "queued" ? "Queued" : "Dispatched"}<br /><code>{item.url}</code></li>)}</ol>
          </details>}
        {(pending ? !!progress?.pivots?.length : !!result?.pivots?.length) && <details className="surface discovery-panel">
          <summary>Autonomous follow-ups</summary>
          <ul className="briefing-lines">{(pending ? progress?.pivots : result?.pivots)?.map(pivot =>
            <li key={pivot.hop + pivot.label}><button className="briefing-claim" type="button"
              onClick={event => inspect(pivot.evidence, event.currentTarget)}>Hop {pivot.hop} · {pivot.label}</button></li>)}</ul>
        </details>}
        {!error && !pending && !result && <div className="empty surface">
          <span className="empty-mark" aria-hidden="true"><span className="search-icon" /></span>
          <h3>Ready to search</h3><p>Load the sample to see how one name can lead to several distinct candidates.</p>
        </div>}
        {result && <>
          {result.briefing && <Briefing briefing={result.briefing} inspect={inspect} follow={follow} leads={leads}
            chromePins={pinnedBrowserPages} />}
          {scopeNote && <p className="results-note">{scopeNote}</p>}
          <p className="results-note" role="status">{result.status ? <><strong>{statuses[result.status]}</strong> · {result.partial ?
            `Partial snapshot (${result.partial}). ` : ""}{result.status === "abstained ambiguous" ? "Add a surname, ZIP or employer to narrow the search." :
              "Corroboration applies to linked records. Match estimates are uncalibrated."}</> : result.candidates.length ?
            "Ranked by match confidence. Scores are heuristic estimates." : "No candidates in the records searched. Check source coverage or try a more specific search."}</p>
          {result.analyst && <p className="results-note">Analyst used {analystLabels[result.analyst.used]}
            {result.analyst.fallback && " · " + analystLabels[result.analyst.requested] + " unavailable for this run"}.</p>}
          <CoveragePanel key={result.id} runId={result.id} rows={result.coverage} offline={result.mode === "offline"}
            openSetup={() => document.getElementById("connect-provider")?.click()}
            evaluations={combineEvaluations(result.source_evaluations ?? [], phoneResult ? undefined : tavily.receipt)} />
          {!!result.local_matches?.length && <details className="surface discovery-panel">
            <summary>Local official snapshot matches ({result.local_matches.length})</summary>
            <ContextRecords items={result.local_matches} inspect={inspect} />
          </details>}
          <PublicTopicLinks city={context.city} handle={context.handle} keyword={context.keyword} />
          {!!shortcuts.length && <details className="surface discovery-panel index-shortcuts">
            <summary>Preview public index searches</summary>
            <p className="candidate-note">Each publisher receives the terms shown when you open its search.</p>
            <ul className="social-matrix">{shortcuts.map(shortcut => <li key={shortcut.label}><strong>{shortcut.label}</strong>
              <code>{shortcut.terms}</code>{sourceLink(shortcut.url, "Open " + shortcut.label + " index search")}</li>)}</ul>
          </details>}
          {!result.briefing && !!leads.length && <section className="surface discovery-panel" aria-label="Live web index leads">
            <WebIndexLeads leads={leads} expanded />
          </section>}
          {!!narrowing.length && !visibleCandidates.length && <p className="candidate-note" role="status">No candidates match the selected filters.</p>}
          <div className="candidate-grid">{visibleCandidates.sort((a, b) =>
            (a.ai_rank ?? Infinity) - (b.ai_rank ?? Infinity) || b.confidence - a.confidence).map(candidate =>
            <CandidateCard key={candidate.id} candidate={candidate} context={context} inspect={inspect} follow={follow} leads={leads}
              captureOwner={captureOwner} parcelLinks={result.parcel_links || {}} summaryModel={result.briefing?.model_id}
              chromePins={pinnedBrowserPages} tavilyPins={tavily.pins} reversePhone={phone => void reversePhone(phone)} />)}</div>
        </>}
      </section>
      <details className="surface discovery-panel purge-panel">
        <summary>Local data</summary>
        <p>Clearing local data removes saved searches, cache, dossier copies and attached reference photos.</p>
        <button type="button" className="button subtle" disabled={pending || purgePending} onClick={() => void purge()}>
          {purgePending ? "Clearing…" : "Clear all local data"}
        </button>
        {purgeMessage && <p role="status">{purgeMessage}</p>}
      </details>
    </main>
    {selected && <Inspector fact={selected} related={related} dismiss={dismiss} />}
  </div>;
}
