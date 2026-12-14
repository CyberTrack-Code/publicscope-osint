"use client";

import { useEffect, useState, type KeyboardEvent } from "react";
import { WebIndexLeads } from "./web-index-leads";
import { ChromeEvidenceList } from "./chrome-evidence";
import { AssistedCapture } from "./access-tools";
import { CopyText, citeFact } from "./workstation-tools";
import type { Candidate, ChromeEvidence, DeductiveCase, DeductiveThread, EvidencePin, ExecutiveBriefing, Fact,
  IndexLead, InvestigativeMove, ResearchPivot } from "./types";

type Inspect = (fact: Fact, control: HTMLElement | SVGElement, related?: Fact[]) => void;

const threadLabels: Record<DeductiveThread["kind"], string> = {
  confirmed: "Confirmed shared ID or instrument",
  address: "Address and timeline overlap",
  web: "Handle or web lead",
  conflict: "Conflict veto",
  context: "Reported context",
};

const confidenceLabels: Record<DeductiveCase["confidence"], string> = {
  corroborated: "Corroborated",
  provisional: "Provisional",
  "abstained ambiguous": "Abstained · ambiguous",
  "abstained no-match": "Abstained · no match",
};

function utc(value: string) {
  return value.replace("T", " ").replace(/(?:Z|\+00:00)$/, " UTC");
}

function Citation({ fact, evidence, inspect }: { fact: Fact; evidence?: Fact[]; inspect: Inspect }) {
  return <button type="button" className="button subtle citation-button" onClick={event =>
    inspect(fact, event.currentTarget, evidence?.filter(item => item !== fact))}>
    <span>{fact.record_key}</span><time dateTime={fact.source.retrieved_at}>{utc(fact.source.retrieved_at)}</time>
  </button>;
}

export function Briefing({ briefing, inspect, follow, leads, chromePins }: {
  briefing: ExecutiveBriefing; inspect: Inspect; follow: (pivot: ResearchPivot) => void; leads: IndexLead[]; chromePins: ChromeEvidence[];
}) {
  function line(item: ExecutiveBriefing["lines"][number], index: number) {
    const [fact] = item.evidence;
    return <li key={index}><button type="button" className="briefing-claim"
      onClick={event => inspect(fact, event.currentTarget)}>{item.text}</button>{" "}
      <a href={fact.source.url} target="_blank" rel="noopener noreferrer">Source</a></li>;
  }
  return <section className="surface discovery-panel briefing" aria-labelledby="briefing-title">
    <h2 id="briefing-title">AI Executive Intelligence Briefing</h2>
    {briefing.model_id && <p className="candidate-note">Advisory model {briefing.model_id}</p>}
    {briefing.lines.length ? <ul className="briefing-lines">{briefing.lines.slice(0, 6).map(line)}</ul> :
      <p>No cited records are available for this briefing.</p>}
    {briefing.lines.length > 6 && <details>
      <summary>More cited observations ({briefing.lines.length - 6})</summary>
      <ul className="briefing-lines">{briefing.lines.slice(6).map(line)}</ul>
    </details>}
    <WebIndexLeads leads={leads} expanded />
    <ChromeEvidenceList pins={chromePins} />
    {!!briefing.follow_ups.length && <div className="briefing-follow">
      <h3>Follow-up questions</h3>
      {briefing.follow_ups.map(pivot => <div className="briefing-pivot" key={pivot.label}>
        <button type="button" className="button secondary" onClick={() => follow(pivot)}>{pivot.label}</button>
        <Citation fact={pivot.evidence} inspect={inspect} />
      </div>)}
    </div>}
  </section>;
}

export function CasePanels({ deduction, identityStatus, inspect, follow }: {
  deduction: DeductiveCase; identityStatus: Candidate["status"]; inspect: Inspect; follow: (move: InvestigativeMove) => void;
}) {
  return <div className="deduction-panels">
    <details className="fact-group">
      <summary><span>Deductive case narrative</span>
        {deduction.confidence !== identityStatus && <span className="resolution-badge">{confidenceLabels[deduction.confidence]}</span>}
      </summary>
      <ol className="deduction-steps">{deduction.narrative.map(step => <li key={step.stage}>
        <strong>{step.stage}</strong><p>{step.explanation}</p>
        <Citation fact={step.evidence[0]} evidence={step.evidence} inspect={inspect} />
      </li>)}</ol>
    </details>
    <details className="fact-group">
      <summary><span>Chronological timeline</span><span className="count">{deduction.timeline.length}</span></summary>
      {deduction.timeline.length ? <ol className="case-timeline">{deduction.timeline.map((event, index) => <li
        key={event.date + event.evidence[0].record_key + index}>
          <time className="timeline-date" dateTime={event.date}>{event.date}</time>
          <div><strong>{event.label}</strong>{event.detail && <p>{event.detail}</p>}
            <Citation fact={event.evidence[0]} evidence={event.evidence} inspect={inspect} />
            {event.evidence[0].provenance?.export !== false && <CopyText text={citeFact(event.evidence[0])}>Copy citation</CopyText>}</div>
        </li>)}</ol> : <p className="candidate-note">The admitted records have no supported event dates.</p>}
    </details>
    {deduction.next_moves.length > 0 && <details className="fact-group">
      <summary><span>Investigative next moves</span><span className="count">{deduction.next_moves.length}</span></summary>
      <ol className="deduction-steps">{deduction.next_moves.map(move => <li key={move.label}>
        {move.url ? <a className="button secondary" target="_blank" rel="noopener noreferrer" href={move.url}>{move.label}</a> :
          <button type="button" className="button secondary" onClick={() => follow(move)}>{move.label}</button>}
        <Citation fact={move.fact} inspect={inspect} />
      </li>)}</ol>
    </details>}
  </div>;
}

type PhotoReceipt = { id: string; attached_at: string };

function photoPin(receipt: PhotoReceipt): EvidencePin {
  return {
    id: receipt.id, category: "Reference photo", label: "Local reference photo",
    fact: {
      section: "identity", record_key: receipt.id, label: "Reference photo attachment",
      value: "Operator-supplied photo for manual visual comparison", weight: 0, factors: [],
      source: {
        provider: "Local workstation", kind: "local attachment",
        url: "http://127.0.0.1:4319/api/photo-preview", retrieved_at: receipt.attached_at,
      },
    },
  };
}

function press(event: KeyboardEvent<SVGGElement>, activate: () => void) {
  if (event.key === "Enter" || event.key === " ") {
    event.preventDefault();
    activate();
  }
}

export function EvidenceBoard({ candidate, inspect, captureOwner }: { candidate: Candidate; inspect: Inspect; captureOwner: string }) {
  const [photo, setPhoto] = useState<PhotoReceipt>();
  useEffect(() => {
    const controller = new AbortController();
    void fetch("/api/photo-evidence", {
      method: "POST", headers: { "Content-Type": "application/json" }, signal: controller.signal,
      body: JSON.stringify({ entity_id: candidate.id }),
    }).then(async response => {
      if (response.status !== 200) return;
      const receipt = await response.json() as PhotoReceipt;
      if (!controller.signal.aborted) setPhoto(receipt);
    }).catch(() => undefined);
    return () => controller.abort();
  }, [candidate.id]);
  const pins = [...(candidate.deduction?.pins ?? []), ...(photo ? [photoPin(photo)] : [])];
  const threads = candidate.deduction?.threads ?? [];
  const visible = pins.slice(0, 8);
  const positions = new Map(visible.map((pin, index) => [pin.id, { x: index % 2 ? 355 : 15, y: 16 + Math.floor(index / 2) * 65 }]));
  const boardHeight = Math.max(85, Math.ceil(visible.length / 2) * 65 + 12);
  return <section className="dossier-panel evidence-board" aria-label="Evidence string-board">
    <h4>Evidence string-board</h4>
    {visible.length > 0 && <svg className="board-svg" viewBox={`0 0 600 ${boardHeight}`} role="group" aria-label="Pinned records and deductive threads">
      {threads.map((thread, index) => {
        const a = positions.get(thread.left), b = positions.get(thread.right);
        if (!a || !b) return null;
        const start = a.x < 100 ? a.x + 225 : a.x;
        const end = b.x < 100 ? b.x + 225 : b.x;
        const bend = 270 + index * 8;
        const line = `M ${start} ${a.y + 24} C ${bend} ${a.y + 24}, ${bend} ${b.y + 24}, ${end} ${b.y + 24}`;
        return <g key={index} role="button" tabIndex={0} data-thread={thread.kind}
          aria-label={`Inspect string ${threadLabels[thread.kind]} between ${thread.left} and ${thread.right}`}
          onClick={event => inspect(thread.evidence[0], event.currentTarget, thread.evidence.slice(1))}
          onKeyDown={event => press(event, () => inspect(thread.evidence[0], event.currentTarget, thread.evidence.slice(1)))}>
          <title>{thread.explanation}</title><path d={line} className="board-hit" /><path d={line} className="board-string" />
        </g>;
      })}
      {visible.map(pin => {
        const point = positions.get(pin.id)!;
        return <g key={pin.id} role="button" tabIndex={0} aria-label={`Inspect pinned ${pin.category} ${pin.id}`}
          onClick={event => inspect(pin.fact, event.currentTarget)}
          onKeyDown={event => press(event, () => inspect(pin.fact, event.currentTarget))}>
          <rect x={point.x} y={point.y} width="225" height="48" rx="8" className="board-card" />
          <circle cx={point.x + 15} cy={point.y + 16} r="4" className="board-fastener" />
          <text x={point.x + 27} y={point.y + 20} className="board-label">{pin.category}</text>
          <text x={point.x + 27} y={point.y + 38} className="board-caption">{pin.id.slice(0, 24)}</text>
        </g>;
      })}
    </svg>}
    {!pins.length && <p className="candidate-note">No cited records are available to pin.</p>}
    <ul className="board-pins" aria-label="Pinned evidence">
      {pins.map(pin => <li key={pin.id}><button type="button" className="board-pin"
        onClick={event => inspect(pin.fact, event.currentTarget)}>
        <strong>{pin.category}</strong><span>{pin.label}</span><small>{pin.id}</small>
      </button></li>)}
    </ul>
    {threads.length > 0 && <ul className="board-threads" aria-label="Deductive threads">{threads.map((thread, index) =>
      <li key={index} data-thread={thread.kind}><button type="button" className="board-thread"
        onClick={event => inspect(thread.evidence[0], event.currentTarget, thread.evidence.slice(1))}>
        <strong>{threadLabels[thread.kind]}</strong><span>{thread.explanation}</span>
      </button></li>)}</ul>}
    <AssistedCapture entityId={candidate.id} ownerToken={captureOwner} />
  </section>;
}
