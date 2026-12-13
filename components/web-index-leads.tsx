import type { IndexLead } from "./types";

export function WebIndexLeads({ leads, expanded = false }: { leads: IndexLead[]; expanded?: boolean }) {
  if (!leads.length) return null;
  return <details className="index-shortcuts" open={expanded || undefined}>
    <summary><span className="resolution-badge">Live web leads for this search ({leads.length})</span></summary>
    <p className="candidate-note">Review publisher links before attributing them to a candidate.</p>
    <ul className="social-matrix">{leads.map(lead => <li key={lead.source.provider + lead.url}>
      <a href={lead.url} target="_blank" rel="noopener noreferrer">{lead.title || new URL(lead.url).hostname}</a>
      {lead.snippet && <p>{lead.snippet}</p>}
      <small><a href={lead.source.url} target="_blank" rel="noopener noreferrer">{lead.source.provider}</a>
        {" · "}<time dateTime={lead.source.retrieved_at}>
          {lead.source.retrieved_at.replace("T", " ").replace(/(?:Z|\+00:00)$/, " UTC")}
        </time>
        {lead.source.provider === "GDELT Project" && <>
          {" · "}<a href="https://www.gdeltproject.org/" target="_blank" rel="noopener noreferrer">GDELT attribution</a>
        </>}
      </small>
    </li>)}</ul>
  </details>;
}
