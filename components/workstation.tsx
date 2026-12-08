"use client";

import { FormEvent, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { DossierTools } from "./dossier-tools";
import type { Candidate, Coverage, Fact, Mode, SearchResult, Section } from "./types";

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
      </div>
      <div className="score"><strong>{candidate.confidence}%</strong><span>Match</span></div>
    </div>
    <div className="confidence-track" aria-hidden="true"><span style={{ width: `${candidate.confidence}%` }} /></div>
    {currentAddresses.size === 1 && <FactButton fact={current[0]} inspect={inspect} />}
    {currentAddresses.size > 1 && <p className="candidate-note">Sources report different current residences. Compare the address records.</p>}
    {currentAddresses.size === 0 && <p className="candidate-note">No source-reported current residence.</p>}
    <div className="fact-groups">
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
        <summary><span>Candidate confidence factors</span><span className="count">{candidate.factors.length}</span></summary>
        <ul className="candidate-factors">{candidate.factors.map(factor =>
          <li key={factor.label}>{factor.label} <b>{factor.weight >= 0 ? "+" : ""}{factor.weight} pts</b></li>)}</ul>
      </details>
    </div>
    <DossierTools candidate={candidate} context={context} inspect={inspect} />
    <div className="export-controls">
      <label className="sr-only" htmlFor={`format-${candidate.id}`}>Dossier format for {candidate.name}</label>
      <select id={`format-${candidate.id}`} value={format} onChange={event => setFormat(event.target.value as "md" | "json")}>
        <option value="md">Markdown</option><option value="json">JSON</option>
      </select>
      <button type="button" className="button secondary" disabled={exporting} onClick={exportDossier}>
        {exporting ? "Exporting…" : "Export dossier"}
      </button>
    </div>
    {exportState && <p className="candidate-note" role="status">{exportState}</p>}
  </article>;
}

function CoveragePanel({ rows }: { rows: Coverage[] }) {
  const available = rows.filter(row => ["ok", "empty", "cached", "fixture"].includes(row.status)).length;
  const labels: Record<Coverage["status"], string> = {
    ok: "Live records", cached: "From cache", fixture: "Offline fixture", empty: "No matches",
    manual: "Direct lookup", blocked: "Automated access blocked", unavailable: "Service unavailable", skipped: "Skipped",
  };
  return <details className="coverage surface">
    <summary><strong>Source coverage</strong><span>{available} of {rows.length} searched</span></summary>
    <ul>{rows.map(row => <li key={row.provider}>
      <div>{sourceLink(row.url, row.provider)}<span>{row.family}</span></div>
      <div><strong className={`coverage-badge coverage-${row.status}`}>{labels[row.status]}
        {["ok", "empty", "cached", "fixture"].includes(row.status) && ` · ${row.count}`}</strong><span>{row.detail}</span></div>
    </li>)}</ul>
  </details>;
}

export default function Workstation() {
  const [mode, setMode] = useState<Mode>("offline");
  const [result, setResult] = useState<SearchResult>();
  const [context, setContext] = useState<QueryContext>({ full_name: "", handle: "", city: "", state: "" });
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const [selected, setSelected] = useState<Fact>();
  const [solid, setSolid] = useState(false);
  const form = useRef<HTMLFormElement>(null);
  const owner = useRef<HTMLElement | SVGElement>(null);
  const request = useRef<AbortController | null>(null);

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
    const sample = { full_name: "Robert Valefinch", handle: "", city: "Boca Raton", county: "Palm Beach", state: "FL", zip_code: "33432", middle: "M" };
    for (const [key, value] of Object.entries(sample)) (fields.namedItem(key) as HTMLInputElement).value = value;
    (fields.namedItem("full_name") as HTMLInputElement).focus();
    setMode("offline");
  }

  async function search(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (request.current) return;
    const body = new FormData(event.currentTarget);
    const text = (key: string) => String(body.get(key) ?? "").trim();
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
      <form className="search surface" ref={form} onSubmit={search} aria-label="Public records search">
        <fieldset disabled={pending}>
          <legend className="sr-only">Search fields</legend>
          <div className="search-primary">
            <label className="field name-field">Full name
              <input name="full_name" placeholder="First and last name" autoComplete="off" minLength={3} maxLength={100} />
            </label>
            <label className="field handle-field">@Username / Social Handle
              <input name="handle" placeholder="@username" autoComplete="off" maxLength={40} />
            </label>
            <label className="field">City<input name="city" placeholder="City" autoComplete="off" maxLength={64} /></label>
            <label className="field">County<input name="county" placeholder="County" autoComplete="off" maxLength={64} /></label>
            <label className="field">State<input name="state" placeholder="FL" autoComplete="off" maxLength={2} pattern="[A-Za-z]{2}" /></label>
            <label className="field">ZIP<input name="zip_code" placeholder="33432" autoComplete="off" maxLength={5} pattern="[0-9]{5}" inputMode="numeric" /></label>
          </div>
          <details className="advanced">
            <summary>Additional match criteria</summary>
            <div className="advanced-fields">
              <label className="field">Middle initial<input name="middle" autoComplete="off" maxLength={1} /></label>
              <label className="field">Minimum age<input name="age_min" type="number" inputMode="numeric" min="0" max="120" /></label>
              <label className="field">Maximum age<input name="age_max" type="number" inputMode="numeric" min="0" max="120" /></label>
              <label className="field">Company or license keyword<input name="keyword" autoComplete="off" maxLength={100} /></label>
            </div>
          </details>
          <div className="search-footer">
            <fieldset className="mode-picker">
              <legend>Search mode</legend>
              <div>
                <label><input type="radio" name="mode" checked={mode === "offline"} onChange={() => setMode("offline")} /> Offline fixtures</label>
                <label><input type="radio" name="mode" checked={mode === "live"} onChange={() => setMode("live")} /> Live public registries</label>
              </div>
            </fieldset>
            <div className="search-actions">
              <button type="button" className="button subtle" onClick={populateFixture}>Load sample</button>
              <button type="submit" className="button primary"><span className="search-icon" aria-hidden="true" /> Search records</button>
            </div>
          </div>
          {mode === "live" && <p className="live-note">Live mode sends search terms directly to the registries you query.</p>}
        </fieldset>
      </form>

      <section className="results" aria-busy={pending} aria-labelledby="results-title">
        <div className="section-header">
          <h2 id="results-title">Candidates {result && <span>{result.candidates.length}</span>}</h2>
          {result && <span className="mode-label">{result.mode === "offline" ? "Synthetic fixtures" : "Live public records"}</span>}
        </div>
        {error && <div className="empty surface" role="alert"><h3>Search could not complete</h3><p>{error}</p></div>}
        {pending && <div className="empty surface" role="status"><h3>Searching {mode === "offline" ? "local fixtures" : "public registries"}…</h3>
          <button className="button secondary" type="button" onClick={() => request.current?.abort()}>Cancel search</button></div>}
        {!error && !pending && !result && <div className="empty surface">
          <span className="empty-mark" aria-hidden="true"><span className="search-icon" /></span>
          <h3>Ready to search</h3><p>Load the sample to see how one name can lead to several distinct candidates.</p>
        </div>}
        {result && <>
          <p className="results-note" role="status">{result.candidates.length ? "Ranked by match confidence. Scores are heuristic estimates." :
            "No candidates in the records searched. Check coverage for unavailable sources."}</p>
          <CoveragePanel rows={result.coverage} />
          <div className="candidate-grid">{result.candidates.map(candidate =>
            <CandidateCard key={candidate.id} candidate={candidate} context={context} inspect={inspect} />)}</div>
        </>}
      </section>
    </main>
    {selected && <Inspector fact={selected} dismiss={dismiss} />}
  </div>;
}
