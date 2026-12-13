"use client";

import Image from "next/image";
import { type FormEvent, useEffect, useState } from "react";
import type { Fact } from "./types";

type Hit = { entity_id: string; fact: Fact };

export function LocalEvidence({ inspect, revision }: {
  inspect: (fact: Fact, control: HTMLElement) => void;
  revision: string;
}) {
  const [hits, setHits] = useState<{ rows: Hit[]; revision: string }>();
  const [pending, setPending] = useState(false);
  const [notice, setNotice] = useState("");
  const [photo, setPhoto] = useState("");
  const [photoIssue, setPhotoIssue] = useState("");

  useEffect(() => () => { if (photo) URL.revokeObjectURL(photo); }, [photo]);

  async function search(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const text = String(new FormData(event.currentTarget).get("text") || "");
    setPending(true);
    setNotice("");
    try {
      const response = await fetch("/api/local-index", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text }) });
      if (!response.ok) throw new Error("The local index could not be searched.");
      setHits({ rows: await response.json() as Hit[], revision });
    } catch (failure) {
      setNotice(failure instanceof Error ? failure.message : "Local search failed.");
    } finally {
      setPending(false);
    }
  }

  async function loadPhoto(file?: File) {
    setPhotoIssue("");
    setPhoto("");
    if (!file) return;
    try {
      const response = await fetch("/api/photo-draft", { method: "POST", headers: { "Content-Type": file.type }, body: file });
      if (!response.ok) {
        const data = await response.json() as { detail?: string };
        throw new Error(data.detail || "The photo could not be opened.");
      }
      setPhoto(URL.createObjectURL(await response.blob()));
    } catch (failure) {
      setPhotoIssue(failure instanceof Error ? failure.message : "The photo could not be opened.");
    }
  }

  return <details className="surface discovery-panel local-library">
    <summary>Saved evidence and photo drafts</summary>
    <form className="search-actions" onSubmit={search}>
      <label className="field">Search saved evidence
        <input name="text" maxLength={280} required />
      </label>
      <button type="submit" className="button secondary" disabled={pending}>Search local index</button>
    </form>
    {notice && <p role="alert">{notice}</p>}
    {hits?.revision === revision && (hits.rows.length ? <ul className="briefing-lines">
      {hits.rows.map(({ entity_id, fact }, index) => <li key={entity_id + index}>
        <button type="button" className="briefing-claim" onClick={event => inspect(fact, event.currentTarget)}>
          {fact.label} · {String(fact.value)}
        </button>
      </li>)}
    </ul> : <p role="status">No matching saved evidence.</p>)}
    <label className="field">Open local photo draft
      <input type="file" accept="image/jpeg,image/png,image/webp" onChange={event => void loadPhoto(event.target.files?.[0])} />
    </label>
    {photoIssue && <p role="alert">{photoIssue}</p>}
    {photo && <Image src={photo} alt="Sanitized local photo draft" width={256} height={256} unoptimized />}
  </details>;
}
