import type { IndexLead } from "./types";

export function WebIndexLeads({ leads, expanded = false, label = "Live web leads for this search", pins = [], onPin, onSynthesize }: {
  leads: IndexLead[]; expanded?: boolean; label?: string; pins?: IndexLead[]; onPin?: (lead: IndexLead) => void;
  onSynthesize?: (lead: IndexLead) => void;
}) {
  if (!leads.length) return null;
  return <details className="index-shortcuts" open={expanded || undefined}>
    <summary><span className="resolution-badge">{label} ({leads.length})</span></summary>
    <p className="candidate-note">Review publisher links before attributing them to a candidate.</p>
    <ul className="social-matrix">{leads.map(lead => <li key={lead.source.provider + lead.url}>
      <a href={lead.url} target="_blank" rel="noopener noreferrer">{lead.title || new URL(lead.url).hostname}</a>
      {lead.snippet && <p>{lead.snippet}</p>}
      {lead.published_phones?.map(phone => <p key={phone}>Published Business / Registry Phone · {phone}</p>)}
      <small><a href={lead.source.url} target="_blank" rel="noopener noreferrer">{lead.source.provider}</a>
        {" · "}<time dateTime={lead.source.retrieved_at}>
          {lead.source.retrieved_at.replace("T", " ").replace(/(?:Z|\+00:00)$/, " UTC")}
        </time>
        {lead.source.provider === "GDELT Project" && <>
          {" · "}<a href="https://www.gdeltproject.org/" target="_blank" rel="noopener noreferrer">GDELT attribution</a>
        </>}
      </small>
      {(onPin || onSynthesize) && <div className="evidence-actions">
        {onPin && <>
          <button type="button" className="button secondary" aria-pressed={pins.some(pin => pin.url === lead.url)}
            onClick={() => onPin(lead)}>Pin to Evidence Board</button>
          {pins.some(pin => pin.url === lead.url) && <span role="status" className="action-feedback">Pinned</span>}
        </>}
        {onSynthesize && <button type="button" className="button secondary"
          onClick={() => onSynthesize(lead)}>Pin &amp; Re-Synthesize with Terra</button>}
      </div>}
    </li>)}</ul>
  </details>;
}
