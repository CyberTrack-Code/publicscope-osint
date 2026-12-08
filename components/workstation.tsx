"use client";

import { FormEvent, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { DossierTools } from "./dossier-tools";
import type { Candidate, Coverage, DiscoveryPlan, DiscoveryProgress, DiscoveryStatus, Fact, Mode, SearchResult, Section } from "./types";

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

async function requestError(response: Response) {
  const data = await response.json().catch(() => null);
  return typeof data?.detail === "string" ? data.detail : "The workstation could not complete the request.";
}

function post(operation: string, body: unknown, signal?: AbortSignal) {
  return fetch(`/api/${operation}`, { method: "POST", signal, headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body) });
}

const statuses: Record<DiscoveryStatus, string> = {
  corroborated: "Corroborated", provisional: "Provisional", "abstained ambiguous": "Abstained · ambiguous",
  "abstained no-match": "Abstained · no match",
};

function Inspector({ fact, dismiss }: { fact: Fact; dismiss: () => void }) {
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
        <div><dt>Retrieved</dt><dd><time dateTime={fact.source.retrieved_at}>{formatTimestamp(fact.source.retrieved_at)}</time></dd></div>
        <div><dt>Exact source URL</dt><dd>{sourceLink(fact.source.url, fact.source.url)}</dd></div>
        {fact.source.retrieval_url && <div><dt>Retrieval URL</dt><dd>{sourceLink(fact.source.retrieval_url, fact.source.retrieval_url)}</dd></div>}
        {fact.provenance && <>
          <div><dt>Hop and mode</dt><dd>Hop {fact.provenance.hop} · {fact.provenance.status}</dd></div>
          <div><dt>Record field</dt><dd>{fact.provenance.locator}</dd></div>
          <div><dt>Observation</dt><dd>{fact.provenance.locality_role}{fact.provenance.observed && ` · ${fact.provenance.observed}`}</dd></div>
          <div><dt>Source lineage</dt><dd>{fact.provenance.lineage}</dd></div>
          <div><dt>Pivot parent</dt><dd>{fact.provenance.parent || "Seed"}</dd></div>
          <div><dt>Provider policy</dt><dd>{fact.provenance.policy}{!fact.provenance.export && " · Local only"}</dd></div>
          <div><dt>Response SHA-256</dt><dd>{fact.source.response_sha256 || "Unavailable"}</dd></div>
        </>}
      </dl>
      <section className="factors">
        <h3>Match confidence for this record <strong>{fact.weight}%</strong></h3>
        <ul>{fact.factors.map(({ label, weight }) =>
          <li key={label}><span>{label}</span><b>{weight >= 0 ? "+" : ""}{weight} pts</b></li>)}</ul>
      </section>
    </dialog>
  );
}

function FactButton({ fact, inspect }: { fact: Fact; inspect: (fact: Fact, button: HTMLButtonElement) => void }) {
  return <button type="button" className="fact" onClick={event => inspect(fact, event.currentTarget)}>
    <span><strong>{fact.label}</strong><span className="fact-value">{String(fact.value)}</span></span>
    <span className="fact-arrow" aria-hidden="true">↗</span>
  </button>;
}

type QueryContext = { full_name: string; handle: string; city: string; state: string };

function CandidateCard({ candidate, context, inspect }: {
  candidate: Candidate;
  context: QueryContext;
  inspect: (fact: Fact, button: HTMLElement | SVGElement) => void;
}) {
  const [exportState, setExportState] = useState("");
  const [format, setFormat] = useState<"md" | "json">("md");
  const [exporting, setExporting] = useState(false);
  const source = candidate.facts.find(fact => fact.label === "Name as reported") ??
    candidate.facts.find(fact => fact.relation === "public-handle");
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
    {candidate.reasons?.map(reason => <p className="candidate-note" key={reason}>{reason}</p>)}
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
        <summary><span>{candidate.status ? "Uncalibrated match factors" : "Candidate confidence factors"}</span><span className="count">{candidate.factors.length}</span></summary>
        <ul className="candidate-factors">{candidate.factors.map(factor =>
          <li key={factor.label}>{factor.label} <b>{factor.weight >= 0 ? "+" : ""}{factor.weight} pts</b></li>)}</ul>
      </details>
    </div>
    <DossierTools candidate={candidate} context={context} inspect={inspect} />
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

function CoveragePanel({ rows }: { rows: Coverage[] }) {
  const available = rows.filter(row => ["ok", "empty", "cached", "fixture"].includes(row.status)).length;
  const labels: Record<Coverage["status"], string> = {
    ok: "Live records", cached: "From cache", fixture: "Offline fixture", empty: "No matches",
    manual: "Direct lookup", blocked: "Automated access blocked", unavailable: "Service unavailable", skipped: "Skipped",
    "rate-limited": "Rate limited", capped: "Bounded coverage", "policy disabled": "Policy disabled", "terms unreviewed": "Terms unreviewed",
  };
  return <details className="coverage surface">
    <summary><strong>Source coverage</strong><span>{available} of {rows.length} searched</span></summary>
    <ul>{rows.map((row, index) => <li key={`${row.provider}-${index}`}>
      <div>{sourceLink(row.url, row.provider)}<span>{row.family}</span></div>
      <div><strong className={`coverage-badge coverage-${row.status.replaceAll(" ", "-")}`}><span aria-hidden="true">{row.status === "blocked" ? "⊘" : "•"}</span> {labels[row.status]}
        {["ok", "empty", "cached", "fixture"].includes(row.status) && ` · ${row.count}`}</strong><span>{row.detail}</span></div>
    </li>)}</ul>
  </details>;
}

export default function Workstation() {
  const [mode, setMode] = useState<Mode>("offline");
  const [sparse, setSparse] = useState(false);
  const [given, setGiven] = useState("");
  const [aliases, setAliases] = useState<Record<string, string[]>>({});
  const [excluded, setExcluded] = useState<string[]>([]);
  const [liveSparse, setLiveSparse] = useState(false);
  const [localities, setLocalities] = useState<string[]>([]);
  const [plan, setPlan] = useState<DiscoveryPlan>();
  const [active, setActive] = useState<string>();
  const [progress, setProgress] = useState<DiscoveryProgress>();
  const [stopping, setStopping] = useState(false);
  const [purgePending, setPurgePending] = useState(false);
  const [purgeMessage, setPurgeMessage] = useState("");
  const [result, setResult] = useState<SearchResult>();
  const [context, setContext] = useState<QueryContext>({ full_name: "", handle: "", city: "", state: "" });
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const [selected, setSelected] = useState<Fact>();
  const [solid, setSolid] = useState(false);
  const form = useRef<HTMLFormElement>(null);
  const owner = useRef<HTMLElement | SVGElement>(null);
  const request = useRef<AbortController | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    void post("discovery-options", {}, controller.signal).then(async response => {
      if (response.ok) {
        const data = await response.json() as { aliases: Record<string, string[]>; live: boolean };
        setAliases(data.aliases);
        setLiveSparse(data.live);
      }
    }).catch(() => undefined);
    return () => controller.abort();
  }, []);

  useEffect(() => {
    if (!active) return;
    const controller = new AbortController();
    const poll = async () => {
      try {
        const response = await post("discovery-status", { run_id: active }, controller.signal);
        if (response.ok && !controller.signal.aborted) setProgress(await response.json() as DiscoveryProgress);
      } catch { /* The run response reports failures. */ }
    };
    const timer = window.setInterval(() => void poll(), 300);
    return () => { controller.abort(); window.clearInterval(timer); };
  }, [active]);

  const discoveryId = result?.status ? result.id : undefined;
  const expiry = result?.candidates.flatMap(candidate => candidate.facts).reduce((soonest, fact) =>
    fact.provenance?.expires_at ? Math.min(soonest, Date.parse(fact.provenance.expires_at)) : soonest, Infinity) ?? Infinity;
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
          setSelected(current => current?.provenance?.expires_at && Date.parse(current.provenance.expires_at) <= Date.now() ? undefined : current);
        }
      } catch { /* Retry on next focus. */ }
    };
    const refresh = () => void check();
    const timer = Number.isFinite(expiry) ? window.setTimeout(refresh, Math.min(2_147_000_000, Math.max(0, expiry - Date.now() + 100))) : undefined;
    window.addEventListener("focus", refresh);
    return () => { controller.abort(); window.clearTimeout(timer); window.removeEventListener("focus", refresh); };
  }, [discoveryId, expiry]);

  function inspect(fact: Fact, button: HTMLElement | SVGElement) {
    owner.current = button;
    setSelected(fact);
  }

  function dismiss() {
    setSelected(undefined);
    requestAnimationFrame(() => owner.current?.focus());
  }

  function populateFixture() {
    const fields = form.current?.elements;
    if (!fields) return;
    setPlan(undefined);
    setLocalities([]);
    if (sparse) {
      setGiven("Bob");
      setExcluded([]);
      for (const [key, value] of Object.entries({ city: "Boca Raton", county: "Palm Beach", state: "FL", zip_code: "33432" })) {
        (fields.namedItem(key) as HTMLInputElement).value = value;
      }
      (fields.namedItem("first_name") as HTMLInputElement).focus();
      setMode("offline");
      return;
    }
    const sample = { full_name: "Robert Valefinch", handle: "", city: "Boca Raton", county: "Palm Beach", state: "FL", zip_code: "33432", middle: "M" };
    for (const [key, value] of Object.entries(sample)) (fields.namedItem(key) as HTMLInputElement).value = value;
    (fields.namedItem("full_name") as HTMLInputElement).focus();
    setMode("offline");
  }

  async function runDiscovery(prepared: DiscoveryPlan) {
    setActive(prepared.id);
    setPlan(undefined);
    setProgress(undefined);
    setStopping(false);
    setPending(true);
    setError("");
    try {
      const response = await post("discovery-run", { run_id: prepared.id });
      if (!response.ok) throw new Error(await requestError(response));
      const data = await response.json() as SearchResult;
      setContext({ full_name: "", handle: "", city: prepared.city, state: "FL" });
      setResult(data);
    } catch (error) {
      setError(error instanceof Error ? error.message : "Discovery failed.");
    } finally {
      setActive(undefined);
      setProgress(undefined);
      setPending(false);
      setStopping(false);
    }
  }

  async function stopDiscovery() {
    if (!active) return;
    setStopping(true);
    try {
      const response = await post("discovery-stop", { run_id: active });
      if (!response.ok) throw new Error(await requestError(response));
    } catch (error) {
      setStopping(false);
      setError(error instanceof Error ? error.message : "The local Stop request failed.");
    }
  }

  async function purge() {
    setPurgePending(true);
    setPurgeMessage("");
    try {
      const response = await post("purge", { confirm: true });
      if (!response.ok) throw new Error(await requestError(response));
      setResult(undefined);
      setSelected(undefined);
      setPlan(undefined);
      setPurgeMessage("Local searches, cache, dossiers and attached photos cleared.");
    } catch (error) {
      setPurgeMessage(error instanceof Error ? error.message : "Purge failed.");
    } finally {
      setPurgePending(false);
    }
  }

  async function search(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (request.current || pending || purgePending) return;
    const body = new FormData(event.currentTarget);
    const text = (key: string) => String(body.get(key) ?? "").trim();
    if (sparse) {
      setPlan(undefined);
      setLocalities([]);
      setResult(undefined);
      setError("");
      setPending(true);
      try {
        const response = await post("discovery-plan", { first_name: given, city: text("city"), county: text("county"),
          state: text("state"), zip_code: text("zip_code"), excluded_aliases: excluded, mode });
        if (!response.ok) {
          const detail = await response.json().catch(() => null);
          if (Array.isArray(detail?.localities)) setLocalities(detail.localities);
          throw new Error(typeof detail?.detail === "string" ? detail.detail : "Sparse discovery could not be prepared.");
        }
        const prepared = await response.json() as DiscoveryPlan;
        if (mode === "live") setPlan(prepared);
        else await runDiscovery(prepared);
      } catch (error) {
        setError(error instanceof Error ? error.message : "Discovery could not start.");
      } finally {
        setPending(false);
      }
      return;
    }
    const submitted = { full_name: text("full_name"), handle: text("handle"), city: text("city"), state: text("state") };
    if (!submitted.full_name && !submitted.handle) {
      setError("Enter a first and last name or a public handle.");
      setResult(undefined);
      return;
    }
    const age = (key: string) => text(key) ? Number(text(key)) : null;
    const controller = new AbortController();
    request.current = controller;
    setPending(true);
    setError("");
    setResult(undefined);
    try {
      const response = await fetch("/api/search", {
        method: "POST", signal: controller.signal, headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          ...submitted, county: text("county"),
          zip_code: text("zip_code"), middle: text("middle"), age_min: age("age_min"), age_max: age("age_max"),
          keyword: text("keyword"), mode,
        }),
      });
      if (!response.ok) throw new Error(await requestError(response));
      setContext(submitted);
      setResult(await response.json() as SearchResult);
    } catch (error) {
      if (!controller.signal.aborted) setError(error instanceof Error ? error.message : "Search failed.");
    } finally {
      if (request.current === controller) {
        request.current = null;
        setPending(false);
      }
    }
  }

  return <div className={solid ? "workstation solid" : "workstation"}>
    <header className="topbar">
      <div className="header-inner">
        <Link className="brand" href="/"><span className="brand-mark" aria-hidden="true"><i /></span>
          <span>PublicScope<span className="brand-version"> OSINT</span></span></Link>
        <button type="button" className="button subtle display-toggle" aria-pressed={solid} onClick={() => setSolid(value => !value)}>
          Solid surfaces
        </button>
      </div>
    </header>

    <main className="workspace">
      <div className="intro">
        <p className="eyebrow"><span className="status-dot" aria-hidden="true" /> LOCAL WORKSTATION</p>
        <h1>Public records search</h1>
        <p>Resolve candidate identities across registries and inspect the source behind every fact.</p>
      </div>
      <form className="search surface" ref={form} onSubmit={search} onChange={() => setPlan(undefined)} aria-label="Public records search">
        <fieldset disabled={pending || purgePending}>
          <legend className="sr-only">Search fields</legend>
          <fieldset className="mode-picker query-picker">
            <legend>Query type</legend>
            <div>
              <label><input type="radio" name="query_type" checked={!sparse} onChange={() => { setSparse(false); setLocalities([]); }} /> Name or handle</label>
              <label><input type="radio" name="query_type" checked={sparse} onChange={() => { setSparse(true); setLocalities([]); if (!liveSparse) setMode("offline"); }} /> First Name + City</label>
            </div>
          </fieldset>
          <div className="search-primary">
            {sparse ? <label className="field name-field">First name
              <input name="first_name" placeholder="First name" autoComplete="off" required maxLength={40}
                value={given} onChange={event => { setGiven(event.target.value); setExcluded([]); }} />
            </label> : <><label className="field name-field">Full name
              <input name="full_name" placeholder="First and last name" autoComplete="off" minLength={3} maxLength={100} />
            </label>
            <label className="field handle-field">@Username / Social Handle
              <input name="handle" placeholder="@username" autoComplete="off" maxLength={40} />
            </label></>}
            <label className="field">City<input name="city" placeholder="City" autoComplete="off" maxLength={64} required={sparse} /></label>
            <label className="field">County<input name="county" placeholder="County" autoComplete="off" maxLength={64} /></label>
            <label className="field">State<input name="state" placeholder="FL" autoComplete="off" maxLength={2} pattern="[A-Za-z]{2}" /></label>
            <label className="field">ZIP<input name="zip_code" placeholder="33432" autoComplete="off" maxLength={5} pattern="[0-9]{5}" inputMode="numeric" /></label>
          </div>
          {sparse ? <div className="sparse-criteria">
            <p className="candidate-note">Florida Census place crosswalk. A ZIP can cross city or county lines.</p>
            {aliases[given.normalize("NFKC").trim().toLowerCase()]?.length > 0 && <fieldset className="mode-picker">
              <legend>Nickname variants</legend><div>{aliases[given.normalize("NFKC").trim().toLowerCase()].map(alias =>
                <label key={alias}><input type="checkbox" checked={!excluded.includes(alias)}
                  onChange={event => setExcluded(event.target.checked ? excluded.filter(value => value !== alias) : [...excluded, alias])} /> {alias}</label>)}</div>
            </fieldset>}
          </div> : <details className="advanced">
            <summary>Additional match criteria</summary>
            <div className="advanced-fields">
              <label className="field">Middle initial<input name="middle" autoComplete="off" maxLength={1} /></label>
              <label className="field">Minimum age<input name="age_min" type="number" inputMode="numeric" min="0" max="120" /></label>
              <label className="field">Maximum age<input name="age_max" type="number" inputMode="numeric" min="0" max="120" /></label>
              <label className="field">Company or license keyword<input name="keyword" autoComplete="off" maxLength={100} /></label>
            </div>
          </details>}
          <div className="search-footer">
            <fieldset className="mode-picker">
              <legend>Search mode</legend>
              <div>
                <label><input type="radio" name="mode" checked={mode === "offline"} onChange={() => setMode("offline")} /> Offline fixtures</label>
                <label><input type="radio" name="mode" disabled={sparse && !liveSparse} checked={mode === "live"} onChange={() => setMode("live")} /> Live public registries</label>
              </div>
            </fieldset>
            <div className="search-actions">
              <button type="button" className="button subtle" onClick={populateFixture}>Load sample</button>
              <button type="submit" className="button primary"><span className="search-icon" aria-hidden="true" /> {sparse && mode === "live" ? "Preview live search" : "Search records"}</button>
            </div>
          </div>
          {mode === "live" && <p className="live-note">Live mode sends search terms directly to the registries you query.</p>}
          {sparse && !liveSparse && <p className="live-note">Sparse live discovery is disabled on this workstation.</p>}
        </fieldset>
      </form>

      {plan && <section className="surface discovery-panel" aria-label="Live query preview">
        <h2>Live query preview</h2>
        <p>{plan.variants.join(", ")} · {plan.city}, {plan.county} County ({plan.county_fips}){plan.zip_code && ` · ${plan.zip_code}`}</p>
        <ul>{plan.recipients.map(item => <li key={item.provider}><strong>{item.provider}</strong> · {item.fields}</li>)}</ul>
        <div className="discovery-actions">
          <button type="button" className="button subtle" onClick={() => setPlan(undefined)}>Back to search</button>
          <button type="button" className="button primary" onClick={() => void runDiscovery(plan)}>Start live discovery</button>
        </div>
      </section>}

      <section className="results" aria-busy={pending} aria-labelledby="results-title">
        <div className="section-header">
          <h2 id="results-title">Candidates {result && <span>{result.candidates.length}</span>}</h2>
          {result && <span className="mode-label">{result.mode === "offline" ? "Synthetic fixtures" : "Live public records"}</span>}
        </div>
        {error && <div className="empty surface" role="alert"><h3>Search could not complete</h3><p>{error}</p>
          {localities.length > 0 && <ul className="localities">{localities.map(place => <li key={place}>{place}</li>)}</ul>}</div>}
        {pending && <div className="empty surface" role="status"><h3>Searching {mode === "offline" ? "local fixtures" : "public registries"}…</h3>
          {progress && <p>{progress.stage}</p>}
          {active ? <button className="button secondary" type="button" disabled={stopping} onClick={() => void stopDiscovery()}>{stopping ? "Stopping…" : "Stop discovery"}</button> :
            !sparse && <button className="button secondary" type="button" onClick={() => request.current?.abort()}>Cancel search</button>}</div>}
        {pending && progress && (progress.outgoing.length > 0 || progress.leads.length > 0) &&
          <section className="surface discovery-panel" aria-label="Outbound requests">
            <h3>Outbound requests</h3><ol>{progress.outgoing.map(item => <li key={item.url}>
              Hop {item.hop} · {item.provider} · {item.state === "queued" ? "Queued" : "Dispatched"}<br /><code>{item.url}</code></li>)}</ol>
            {progress.leads.map(lead => <div key={lead.url}>
              {sourceLink(lead.url, lead.url)}<p className="candidate-note">Index observation · {sourceLink(lead.source.url, lead.source.provider)} · {formatTimestamp(lead.source.retrieved_at)}</p>
            </div>)}
          </section>}
        {!error && !pending && !result && <div className="empty surface">
          <span className="empty-mark" aria-hidden="true"><span className="search-icon" /></span>
          <h3>Ready to search</h3><p>Load the sample to see how one name can lead to several distinct candidates.</p>
        </div>}
        {result && <>
          <p className="results-note" role="status">{result.status ? <><strong>{statuses[result.status]}</strong> · {result.partial ?
            `Partial snapshot (${result.partial}). ` : ""}{result.status === "abstained ambiguous" ? "Add a surname, ZIP or employer to narrow the search." :
              "Corroboration applies to linked records. Match estimates are uncalibrated."}</> : result.candidates.length ?
            "Ranked by match confidence. Scores are heuristic estimates." : "No candidates in the records searched. Check coverage for unavailable sources."}</p>
          <CoveragePanel rows={result.coverage} />
          <div className="candidate-grid">{result.candidates.map(candidate =>
            <CandidateCard key={candidate.id} candidate={candidate} context={context} inspect={inspect} />)}</div>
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
    {selected && <Inspector fact={selected} dismiss={dismiss} />}
  </div>;
}
