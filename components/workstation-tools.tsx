"use client";

import { useEffect, useRef, useState, type ReactNode } from "react";
import type { Fact } from "./types";

export async function deskAction<T>(operation: string, data: object = {}) {
  const reply = await fetch("/api/workstation-state", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ operation, ...data }),
  });
  const result = await reply.json();
  if (!reply.ok) throw new Error(typeof result.detail === "string" ? result.detail : "The local action was refused.");
  return result as T;
}

type Entry = { query: string; opened_at: string; bookmarked: boolean };
export function CaseShelf({ query, revision, load }: { query: string; revision: number; load: (query: string) => void }) {
  const [entries, setEntries] = useState<Entry[]>([]);
  const [notice, setNotice] = useState("");
  const request = useRef(0);
  useEffect(() => {
    const id = ++request.current;
    void deskAction<Entry[]>("list").then(rows => { if (id === request.current) setEntries(rows); }).catch(() => {});
  }, [revision]);
  async function change(operation: string, text?: string) {
    const id = ++request.current;
    try {
      const rows = await deskAction<Entry[]>(operation, text ? { query: text } : {});
      if (id !== request.current) return;
      setEntries(rows);
      setNotice(operation === "purge" ? "Bookmarks and recent searches cleared." : "Case bookmark saved locally.");
    } catch (error) {
      if (id === request.current) setNotice((error as Error).message);
    }
  }
  return <details className="surface discovery-panel case-shelf">
    <summary>Saved case bookmarks and recent searches</summary>
    <p>Choose an entry to load it for review. Opening an entry does not rerun it.</p>
    <div className="command-actions">
      <button type="button" className="button secondary" disabled={!query} onClick={() => void change("bookmark", query)}>Bookmark current query</button>
      <button type="button" className="button subtle" disabled={!entries.length} onClick={() => void change("purge")}>Clear bookmarks and history</button>
    </div>
    {(["Saved cases", "Recent searches"] as const).map((label, index) => {
      const rows = entries.filter(row => index === 1 || row.bookmarked).slice(0, 8);
      return <section key={label} aria-label={label}>
        <h3>{label}</h3>
        {rows.length ? <ul className="case-shelf-list">{rows.map(row =>
          <li key={row.query}><button type="button" className="button subtle" onClick={() => load(row.query)}>{row.query}</button></li>)}</ul> :
          <p className="candidate-note">{index ? "Run a search to add it to your recent queries." :
            "Bookmark the current query to find it here later."}</p>}
      </section>;
    })}
    <p role="status" className={notice ? "action-feedback" : "sr-only"}>{notice}</p>
  </details>;
}

export function citeFact(fact: Fact) {
  return `${fact.label}: ${fact.value}\n${fact.source.provider} | ${fact.record_key} | ${fact.source.url}\nRetrieved ${fact.source.retrieved_at}`;
}

export function CopyText({ children, text }: { children: ReactNode; text: string }) {
  const [notice, setNotice] = useState("");
  return <span className="copy-control">
    <button type="button" className="button subtle" onClick={async () => {
      try {
        await navigator.clipboard.writeText(text);
        setNotice("Copied");
      } catch {
        setNotice("Clipboard unavailable");
      }
    }}>{children}</button>
    <span role="status" className={notice ? "action-feedback" : "sr-only"}>{notice}</span>
  </span>;
}
