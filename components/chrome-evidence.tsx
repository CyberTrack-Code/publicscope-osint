"use client";

import type { ChromeEvidence } from "./types";

export function ChromeEvidenceList({ pins }: { pins: ChromeEvidence[] }) {
  if (!pins.length) return null;
  return <section className="dossier-panel" aria-label="Chrome Evidence Board pins">
    <h4>Chrome Evidence Board pins</h4>
    <p className="candidate-note">Operator-reviewed public pages for this search carry zero identity weight.</p>
    <ul className="briefing-lines">{pins.map(({ id, title, source }) => <li key={id}>
      <a href={source.url} target="_blank" rel="noopener noreferrer">{title}</a>
      <div>{source.provider} · {source.record_id}</div>
      <time dateTime={source.retrieved_at}>{new Date(source.retrieved_at).toISOString()}</time>
    </li>)}</ul>
  </section>;
}
