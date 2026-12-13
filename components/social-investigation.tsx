"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import { socialShortcuts } from "./social-links.mjs";
import type { Candidate } from "./types";

type Profile = { url: string; platform: string };
type Observation = Profile & { observation_id: string; observed_at: string; expires_at: string; policy: string };

async function socialRequest(entityId: string, data: Record<string, string | boolean>, signal?: AbortSignal) {
  const reply = await fetch("/api/pin-social", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ entity_id: entityId, ...data }), signal,
  });
  const result = await reply.json();
  if (!reply.ok) throw new Error(result.detail || "The social observation could not be loaded.");
  return result;
}

export function SocialInvestigation({ candidate, handle, city }: { candidate: Candidate; handle: string; city: string }) {
  const [pins, setPins] = useState<Observation[]>([]);
  const [url, setUrl] = useState("");
  const [preview, setPreview] = useState<Profile>();
  const [observed, setObserved] = useState(false);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const changes = useRef<BroadcastChannel | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    let generation = 0;
    const refresh = () => {
      const request = ++generation;
      socialRequest(candidate.id, { operation: "list" }, controller.signal).then(rows => {
        if (!controller.signal.aborted && request === generation) setPins(rows);
      }).catch(error => {
        if (!controller.signal.aborted && request === generation) {
          setPins([]);
          setMessage(error.message);
        }
      });
    };
    const channel = new BroadcastChannel("publicscope-social-observations");
    changes.current = channel;
    channel.onmessage = event => { if (event.data === candidate.id) refresh(); };
    window.addEventListener("focus", refresh);
    refresh();
    return () => {
      controller.abort();
      window.removeEventListener("focus", refresh);
      channel.close();
      changes.current = null;
    };
  }, [candidate.id]);

  useEffect(() => {
    if (!pins.length) return;
    const first = Math.min(...pins.map(pin => Date.parse(pin.expires_at)));
    const timer = setTimeout(() => setPins(rows => rows.filter(pin => Date.parse(pin.expires_at) > Date.now())),
      Math.max(0, first - Date.now()));
    return () => clearTimeout(timer);
  }, [pins]);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setMessage("");
    try {
      if (!preview) {
        setPreview(await socialRequest(candidate.id, { operation: "preview", url }));
        return;
      }
      setPins(await socialRequest(candidate.id, { url: preview.url, public_profile_observed: observed }));
      changes.current?.postMessage(candidate.id);
      setUrl("");
      setPreview(undefined);
      setObserved(false);
      setMessage("Public profile observation saved locally.");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "The public profile could not be pinned.");
    } finally {
      setBusy(false);
    }
  }

  async function revoke(observation: Observation) {
    setBusy(true);
    setMessage("");
    try {
      setPins(await socialRequest(candidate.id, { operation: "revoke", observation_id: observation.observation_id }));
      changes.current?.postMessage(candidate.id);
      setMessage("Public profile observation revoked.");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "The observation could not be revoked.");
    } finally {
      setBusy(false);
    }
  }

  if (candidate.facts.some(fact => fact.provenance && !fact.provenance.export)) return null;
  const shortcuts = socialShortcuts(candidate.name.startsWith("@") ? "" : candidate.name,
    handle || candidate.name, city);
  return <div className="social-investigation">
    <details>
      <summary>Social search nodes</summary>
      <ul className="social-matrix">
        {shortcuts.map(link => <li key={link.label}>
          <a href={link.url} target="_blank" rel="noopener noreferrer">{link.label} search shortcut</a>
          <small>{link.terms} · DuckDuckGo</small>
        </li>)}
      </ul>
    </details>
    <details>
      <summary>Pin Verified Public Social URL</summary>
      <form className="social-investigation" onSubmit={submit}>
        <label className="field">Public profile URL
          <input type="url" autoComplete="off" required maxLength={1024} value={url} disabled={busy}
            onChange={event => { setUrl(event.target.value); setPreview(undefined); setObserved(false); }} />
        </label>
        {preview && <>
          <a href={preview.url} target="_blank" rel="noopener noreferrer">{preview.url}</a>
          <label className="social-attestation">
            <input type="checkbox" required checked={observed} onChange={event => setObserved(event.target.checked)} />
            I directly observed this public profile at the displayed URL while signed out.
          </label>
        </>}
        <button className="button secondary" disabled={busy || !!preview && !observed}>
          {preview ? "Pin public profile observation" : "Preview canonical profile URL"}
        </button>
      </form>
    </details>
    {!!pins.length && <section aria-label="Public social observation timeline">
      <h4>Public social observations</h4>
      <ol className="social-matrix">
        {pins.map(pin => <li key={pin.observation_id}>
          <a href={pin.url} target="_blank" rel="noopener noreferrer">{pin.platform} observed profile</a>
          <small>Operator observation · <time dateTime={pin.observed_at}>{pin.observed_at.replace("T", " ").replace("+00:00", " UTC")}</time></small>
          <details><summary>Observation provenance</summary><p>{pin.url}</p><p>{pin.observation_id} · {pin.policy}</p></details>
          <button type="button" className="button subtle" disabled={busy} onClick={() => void revoke(pin)}>
            Revoke {pin.platform} observation
          </button>
        </li>)}
      </ol>
    </section>}
    {message && <p role="status">{message}</p>}
  </div>;
}
