"use client";

import Image from "next/image";
import { useEffect, useRef, useState, type ChangeEvent, type KeyboardEvent } from "react";
import { indexShortcuts, publicTags, socialLinks } from "./social-links.mjs";
import { EvidenceBoard } from "./evidence-board";
import { SocialInvestigation } from "./social-investigation";
import { OperatorSocialEvidence } from "./social-command";
import { ParcelMap } from "./parcel-map";
import { ChromeEvidenceList } from "./chrome-evidence";
import { WebIndexLeads } from "./web-index-leads";
import { CopyText, citeFact } from "./workstation-tools";
import type { Candidate, ChromeEvidence, ContextRecord, Fact, GraphEdge, IndexLead, InvestigativeMove } from "./types";

type Inspector = (fact: Fact, control: HTMLElement | SVGElement, related?: Fact[]) => void;
type SearchContext = { handle: string; full_name: string; city: string; state: string; keyword?: string };
const tabs = ["Web presence", "Connect the Dots", "Evidence Board", "Reference photo"] as const;
type Tab = typeof tabs[number];

export function PublicTopicLinks({ city, handle, keyword = "" }: { city: string; handle: string; keyword?: string }) {
  const tags = publicTags(city, handle, keyword);
  if (!tags.length) return null;
  return <section className="dossier-panel" aria-label="Public hashtags and video tags">
    <h4>Public Hashtags &amp; Video Tags</h4>
    <ul className="social-matrix">{tags.map(({ tag, links }) => <li key={tag}>
      <strong>#{tag}</strong><div>{links.map(([label, url]) =>
        <a key={label} href={url} target="_blank" rel="noopener noreferrer">{label}<span className="sr-only"> #{tag}</span></a>)}</div>
    </li>)}</ul>
  </section>;
}

function SocialPresence({ candidate, context, inspect }: { candidate: Candidate; context: SearchContext; inspect: Inspector }) {
  const handle = candidate.handles?.[0] || context.handle.replace(/^@/, "");
  const reportedName = candidate.name.startsWith("@") ? "" : candidate.name;
  const name = reportedName || context.full_name;
  const city = context.city || String(candidate.facts.find(fact => fact.label === "Reported city")?.value || "");
  const state = context.state || String(candidate.facts.find(fact => fact.label === "Reported state")?.value || "");
  const observed = candidate.facts.filter(fact => fact.section === "indexes");
  const restricted = candidate.facts.some(fact => fact.provenance && !fact.provenance.export);
  if (restricted) return <div className="dossier-panel"><p>Provider policy keeps this lead local.</p></div>;
  return <div className="dossier-panel">
    <h4>Social and web presence</h4>
    {observed.length > 0 && <ul className="presence-facts">{observed.map((fact, index) =>
      <li key={`${fact.record_key}-${index}`}>
        <button type="button" className="fact" onClick={event => inspect(fact, event.currentTarget)}>
          <span><strong>{fact.label} · {fact.source.provider}</strong><span className="fact-value">{String(fact.value)}</span></span>
        </button>
      </li>)}</ul>}
    <p className="candidate-note">Open links manually to verify a profile. Matching handles can belong to different people.</p>
    {(name || handle) && <details className="index-shortcuts">
      <summary>Preview public index searches</summary>
      <p className="candidate-note">Each publisher receives the terms shown when you open its search.</p>
      <ul className="social-matrix">{indexShortcuts(name || "@" + handle, city).map(shortcut => <li key={shortcut.label}>
        <strong>{shortcut.label}</strong><code>{shortcut.terms}</code>
        <div><a href={shortcut.url} target="_blank" rel="noopener noreferrer" aria-label={`Open ${shortcut.label} index search`}>Open search</a></div>
      </li>)}</ul>
    </details>}
    <ul className="social-matrix">
      {socialLinks(handle, name, city, state, context.keyword).map(row => <li key={row.platform}>
        <strong>{row.platform}</strong>
        <div>
          {row.profile && <a href={row.profile} target="_blank" rel="noopener noreferrer" aria-label={`${row.platform} profile for @${handle}`}>Profile</a>}
          {row.byHandle && <a href={row.byHandle} target="_blank" rel="noopener noreferrer" aria-label={`${row.platform} handle search`}>Handle search</a>}
          {row.byName && <a href={row.byName} target="_blank" rel="noopener noreferrer" aria-label={`${row.platform} name and location search`}>
            {row.platform === "YouTube" ? "Channels" : row.platform === "Reddit" || row.platform === "X" || row.platform === "TikTok" ? "Users" : "Name search"}</a>}
          {row.topic && <a href={row.topic} target="_blank" rel="noopener noreferrer">{row.platform === "YouTube" ? "Public videos" : "Public posts"}</a>}
        </div>
      </li>)}
    </ul>
    <PublicTopicLinks city={city} handle={handle} keyword={context.keyword} />
  </div>;
}

export function ContextRecords({ items, inspect }: { items: ContextRecord[]; inspect: Inspector }) {
  return <ul className="relationship-evidence">{items.map(({ facts }) => <li key={facts[0].record_key}>
    <strong>{facts[0].source.provider} · {facts[0].source.record_id}</strong>
    {facts.map((fact, index) => <button key={index} className="briefing-claim" type="button"
      onClick={event => inspect(fact, event.currentTarget)}>{fact.label} · {String(fact.value)}</button>)}
  </li>)}</ul>;
}

function RollContext({ candidate, inspect, parcelLinks }: {
  candidate: Candidate; inspect: Inspector; parcelLinks: Record<string, InvestigativeMove[]>;
}) {
  return candidate.parcel_context?.map(context => <section key={context.parcel.record_key} className="dossier-panel"
    aria-label={`Parcel context ${context.parcel.value}`}>
    <h4>Same-Street &amp; Subdivision Roll Context</h4>
    <button className="briefing-claim" type="button" onClick={event => inspect(context.parcel, event.currentTarget)}>
      Parcel {String(context.parcel.value)}</button>
    <p className="candidate-note">Nearby parcels are independent roll observations with zero identity weight.</p>
    <ParcelMap inspect={inspect} autoImagery={context.point?.evidence.source.kind === "official" &&
      context.point.evidence.provenance?.status === "live"} lots={[
      ...(context.point ? [{ id: String(context.parcel.value), point: context.point,
        fields: candidate.facts.filter(fact => fact.record_key === context.parcel.record_key) }] : []),
      ...context.nearby.flatMap(record => {
        const id = record.facts.find(fact => fact.label === "Parcel ID")?.value;
        return id && record.point ? [{ id: String(id), point: record.point, fields: record.facts }] : [];
      }),
    ].filter((lot, index, all) => all.findIndex(item => item.id === lot.id) === index)} />
    {context.nearby.length ? <ContextRecords items={context.nearby} inspect={inspect} /> : <p>No nearby roll records are available for this parcel.</p>}
    {!!context.signals.length && <div className="roll-signal">
      <strong>Publisher-reported parcel comparison</strong>
      {context.signals.map(fact => <button key={fact.label} className="briefing-claim" type="button"
        onClick={event => inspect(fact, event.currentTarget)}>{String(fact.value)}</button>)}
      <p className="candidate-note">The parcel signal leaves occupancy and tenancy undetermined.</p>
    </div>}
    {!!context.address_records.length && <><h4>Public records at the same situs</h4>
      <ContextRecords items={context.address_records} inspect={inspect} /></>}
    {!!context.entity_records.length && <><h4>Published filing comparisons</h4>
      <ContextRecords items={context.entity_records} inspect={inspect} /></>}
    {!!context.deed_records?.length && <><h4>Cited roll sale and deed references</h4>
      <ContextRecords items={context.deed_records} inspect={inspect} /></>}
    <div className="evidence-actions">{context.links.map(link => <a key={link.label} href={link.url || undefined}
      target="_blank" rel="noopener noreferrer" className="button secondary">{link.label}</a>)}</div>
    {parcelLinks[context.parcel.record_key]?.map(link => link.url && <details key={link.label}>
      <summary>{link.label}</summary><div className="roll-signal">
        <code>{new URL(link.url).searchParams.get("q")}</code>
        <a href={link.url} target="_blank" rel="noopener noreferrer">Open Google Search</a>
      </div>
    </details>)}
  </section>);
}

function graphLabel(edge: GraphEdge) {
  return `${edge.label}: ${edge.target}`;
}

export function LiveRecordSources({ facts }: { facts: Fact[] }) {
  const live = facts.filter(fact => fact.provenance?.status === "live");
  const count = new Set(live.map(fact => fact.record_key)).size;
  const sources = new Map(live.map(fact => [fact.source.provider, fact.source]));
  if (!count) return null;
  return <div className="analyst-citations" aria-label="Live record sources">
    <strong className="resolution-badge">{count} live {count === 1 ? "record" : "records"}</strong>
    {[...sources.values()].map(source => <span key={source.provider}>
      <a href={source.url} target="_blank" rel="noopener noreferrer">{source.provider}</a>
      {" · "}<time dateTime={source.retrieved_at}>
        {source.retrieved_at.replace("T", " ").replace(/(?:Z|\+00:00)$/, " UTC")}
      </time>
    </span>)}
  </div>;
}

function RelationshipGraph({ candidate, inspect, leads }: { candidate: Candidate; inspect: Inspector; leads: IndexLead[] }) {
  const edges = candidate.graph || [];
  const preview = edges.slice(0, 9);
  const height = Math.max(85, 19 + preview.length * 42);
  return <div className="dossier-panel">
    <h4>Connect the Dots</h4>
    <LiveRecordSources facts={candidate.facts} />
    <WebIndexLeads leads={leads} expanded />
    {edges.length === 0 ? <p className="candidate-note">This candidate has no source-supported relationships.</p> : <>
      <p className="candidate-note">Select an edge to inspect its reporting record.</p>
      <svg className="relationship-svg" viewBox={`0 0 420 ${height}`} role="group" aria-label="Source-cited relationship graph">
        <circle cx="41" cy={height / 2} r="23" className="graph-center" />
        <text x="41" y={height / 2 + 4} textAnchor="middle" className="graph-subject">Subject</text>
        {preview.map((edge, index) => {
          const y = 25 + index * 42;
          const label = edge.target.length > 31 ? edge.target.slice(0, 30) + "…" : edge.target;
          const open = (event: KeyboardEvent<SVGGElement>) => {
            if (event.key === "Enter" || event.key === " ") {
              event.preventDefault();
              inspect(edge.evidence[0], event.currentTarget, edge.evidence.slice(1));
            }
          };
          return <g key={edge.target_id || index} role="button" tabIndex={0} className="graph-edge" aria-label={`Inspect edge ${graphLabel(edge)}`}
            onClick={event => inspect(edge.evidence[0], event.currentTarget, edge.evidence.slice(1))} onKeyDown={open}>
            <title>{graphLabel(edge)}</title>
            <path d={`M 64 ${height / 2} C 92 ${height / 2} 96 ${y} 140 ${y}`} className="graph-hit" />
            <path d={`M 64 ${height / 2} C 92 ${height / 2} 96 ${y} 140 ${y}`} className="graph-path" />
            <rect x="140" y={y - 15} width="264" height="30" rx="7" className="graph-node" />
            <text x="153" y={y + 4} className="graph-label">{label}</text>
          </g>;
        })}
      </svg>
      <ul className="relationship-evidence">
        {edges.map((edge, index) => <li key={edge.target_id || index}>
          <strong>{graphLabel(edge)}</strong>
          <span className="candidate-note">{edge.category} · {edge.strength}</span>
          <div className="evidence-actions">{edge.evidence.map((fact, evidenceIndex) =>
            <button type="button" className="button subtle" key={evidenceIndex}
              onClick={event => inspect(fact, event.currentTarget)}>
              {fact.source.provider} {edge.evidence.length > 1 ? evidenceIndex + 1 : ""}
            </button>)}</div>
        </li>)}
      </ul>
    </>}
  </div>;
}

async function responseError(response: Response) {
  const data = await response.json().catch(() => null);
  return typeof data?.detail === "string" ? data.detail : "The local photo request failed.";
}

function ReferencePhoto({ candidate, inspect }: { candidate: Candidate; inspect: Inspector }) {
  const [photoUrl, setPhotoUrl] = useState("");
  const [avatarUrl, setAvatarUrl] = useState("");
  const [exif, setExif] = useState("");
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const generation = useRef(0);
  const avatars = candidate.facts.filter(fact => fact.relation === "public-avatar" &&
    fact.source.kind === "open index" && ["GitHub public profiles", "Gravatar"].includes(fact.source.provider));
  const [avatarSource, setAvatarSource] = useState(avatars[0]?.source.provider || "");
  const selected = avatars.find(fact => fact.source.provider === avatarSource);

  useEffect(() => {
    const controller = new AbortController();
    async function restorePhoto() {
      const current = generation.current;
      try {
        const response = await fetch("/api/photo-preview", {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ entity_id: candidate.id }), signal: controller.signal,
        });
        if (response.status !== 200) return;
        const blob = await response.blob();
        if (controller.signal.aborted || generation.current !== current) return;
        setPhotoUrl(URL.createObjectURL(blob));
        setExif(response.headers.get("X-PublicScope-Photo-EXIF") || "");
      } catch { /* An empty preview stays usable for a new attachment. */ }
    }
    void restorePhoto();
    return () => controller.abort();
  }, [candidate.id]);

  useEffect(() => () => { if (photoUrl) URL.revokeObjectURL(photoUrl); }, [photoUrl]);
  useEffect(() => () => { if (avatarUrl) URL.revokeObjectURL(avatarUrl); }, [avatarUrl]);

  async function upload(event: ChangeEvent<HTMLInputElement>) {
    const file = event.currentTarget.files?.[0];
    event.currentTarget.value = "";
    if (!file) return;
    generation.current += 1;
    setBusy(true);
    setMessage("");
    try {
      const response = await fetch("/api/photo", {
        method: "POST", headers: { "Content-Type": file.type, "X-PublicScope-Entity": candidate.id }, body: file,
      });
      if (!response.ok) throw new Error(await responseError(response));
      const preview = await fetch("/api/photo-preview", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ entity_id: candidate.id }),
      });
      if (preview.status === 204) throw new Error("The attachment is no longer available.");
      if (!preview.ok) throw new Error(await responseError(preview));
      setPhotoUrl(URL.createObjectURL(await preview.blob()));
      setExif(preview.headers.get("X-PublicScope-Photo-EXIF") || "");
      setMessage("Reference photo saved locally.");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Could not save this reference photo.");
    } finally {
      setBusy(false);
    }
  }

  async function loadAvatar() {
    if (!selected) return;
    setBusy(true);
    setMessage("");
    setAvatarUrl("");
    try {
      const response = await fetch("/api/avatar", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ entity_id: candidate.id, provider: selected.source.provider }),
      });
      if (!response.ok) throw new Error(await responseError(response));
      setAvatarUrl(URL.createObjectURL(await response.blob()));
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Could not load this public avatar.");
    } finally {
      setBusy(false);
    }
  }

  return <div className="dossier-panel">
    <h4>Reference Photo &amp; Visual Comparison</h4>
    <p className="candidate-note">Compare the images visually. Photo appearance does not establish identity.</p>
    <div className="photo-controls">
      <label className="field">Attach local photo
        <input type="file" accept="image/jpeg,image/png,image/webp" disabled={busy} onChange={upload} />
      </label>
      {selected && <div className="avatar-actions">
        <label className="field">Avatar source
          <select value={avatarSource} disabled={busy} onChange={event => {setAvatarSource(event.target.value); setAvatarUrl("");}}>
            {[...new Set(avatars.map(fact => fact.source.provider))].map(provider => <option key={provider}>{provider}</option>)}
          </select>
        </label>
        <button type="button" className="button secondary" disabled={busy} onClick={loadAvatar}>Load public avatar</button>
        <button type="button" className="button subtle" onClick={event => inspect(selected, event.currentTarget)}>Avatar source evidence</button>
      </div>}
    </div>
    <div className="photo-comparison">
      <figure>{photoUrl ? <Image src={photoUrl} alt="Local reference photo" width={240} height={240} unoptimized /> :
        <div className="photo-placeholder">No photo attached</div>}
        <figcaption>Local reference {exif && <span>{exif === "removed" ? "EXIF removed" : "No EXIF found"}</span>}</figcaption>
      </figure>
      <figure>{avatarUrl ? <Image src={avatarUrl} alt="Publisher-reported public avatar" width={240} height={240} unoptimized /> :
        <div className="photo-placeholder">{selected ? "Avatar available on request" : "No eligible public avatar"}</div>}
        <figcaption>{avatarSource || "Public avatar"}</figcaption>
      </figure>
    </div>
    {message && <p className="candidate-note" role="status">{message}</p>}
  </div>;
}

export function DossierTools({ candidate, context, inspect, leads, captureOwner, parcelLinks, summaryModel, chromePins, tavilyPins }: {
  candidate: Candidate; context: SearchContext; inspect: Inspector; leads: IndexLead[]; captureOwner: string;
  parcelLinks: Record<string, InvestigativeMove[]>; summaryModel?: string;
  chromePins: ChromeEvidence[];
  tavilyPins: IndexLead[];
}) {
  const [tab, setTab] = useState<Tab>();
  const base = `dossier-${candidate.id}`;
  return <div className="dossier-tools">
    <RollContext candidate={candidate} inspect={inspect} parcelLinks={parcelLinks} />
    <div role="tablist" aria-label="Candidate dossier tools" className="dossier-tabs">
      {tabs.map((label, index) => <button type="button" role="tab" id={`${base}-tab-${index}`}
        aria-controls={`${base}-panel-${index}`} aria-selected={tab === label}
        tabIndex={tab === label || !tab && index === 0 ? 0 : -1}
        onKeyDown={event => {
          const increment = event.key === "ArrowLeft" ? -1 : event.key === "ArrowRight" ? 1 : 0;
          if (!increment && event.key !== "Home" && event.key !== "End") return;
          event.preventDefault();
          const next = event.key === "Home" ? 0 : event.key === "End" ? tabs.length - 1 :
            (index + increment + tabs.length) % tabs.length;
          setTab(tabs[next]);
          document.getElementById(`${base}-tab-${next}`)?.focus();
        }}
        key={label} onClick={() => setTab(label)}>{label}</button>)}
    </div>
    {tabs.map((label, index) => <section key={label} role="tabpanel" hidden={tab !== label}
      id={`${base}-panel-${index}`} aria-labelledby={`${base}-tab-${index}`}>
      {tab === label && (index === 0 ? <SocialPresence candidate={candidate} context={context} inspect={inspect} /> :
        index === 1 ? <><section className="dossier-panel" aria-label="AI Intelligence Summary">
          <h4>AI Intelligence Summary</h4>
          {summaryModel && <p className="candidate-note">Highlights prioritized by {summaryModel}.</p>}
          {candidate.intelligence?.length ? <ul className="briefing-lines">{candidate.intelligence.map(({ text, evidence: [fact] }, i) =>
            <li key={i}><a href={fact.source.url} target="_blank" rel="noopener noreferrer">{text}</a>
              <button className="briefing-claim" type="button" onClick={event => inspect(fact, event.currentTarget)}>
                {fact.source.record_id} · {new Date(fact.source.retrieved_at).toISOString()}
              </button></li>)}</ul> : <p>Open the candidate’s record groups to review individual citations.</p>}
          {!!candidate.intelligence?.length && candidate.intelligence.every(item => item.evidence.every(fact =>
            fact.provenance?.export !== false)) && <CopyText text={candidate.intelligence.map(item =>
            `${item.text}\n${item.evidence.map(citeFact).join("\n")}`).join("\n\n")}>Copy intelligence summary</CopyText>}
          {candidate.status && <OperatorSocialEvidence entityId={candidate.id} ownerToken={captureOwner} includeFields />}
          <ChromeEvidenceList pins={chromePins} />
        </section><RelationshipGraph candidate={candidate} inspect={inspect} leads={leads} /></> :
        index === 2 ? <EvidenceBoard candidate={candidate} inspect={inspect} captureOwner={captureOwner} /> : <ReferencePhoto candidate={candidate} inspect={inspect} />)}
      {tab === label && (index === 1 || index === 2) &&
        <><SocialInvestigation candidate={candidate} handle={context.handle} city={context.city ||
          String(candidate.facts.find(fact => fact.label === "Reported city")?.value || "")} />
        {index === 2 && candidate.status && <OperatorSocialEvidence entityId={candidate.id} ownerToken={captureOwner} />}
        {index === 2 && <ChromeEvidenceList pins={chromePins} />}
        <WebIndexLeads leads={tavilyPins} expanded label="Pinned Tavily web leads" /></>}
    </section>)}
  </div>;
}
