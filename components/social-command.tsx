"use client";

import { useEffect, useRef, useState, type FormEvent, type MouseEvent } from "react";
import { discoveryVectors, hubTargets, profileCandidate, publicTags, socialLinks, socialPlatforms } from "./social-links.mjs";
import { titleCaseQuery } from "./query-format.mjs";
import { CopyText, deskAction } from "./workstation-tools";

type Context = { name?: string; handle?: string; city?: string; neighborhood?: string; zip?: string; county?: string; keyword?: string };
type Capture = { id: string; url: string; publisher: string; record_id: string; observed_at: string;
  field?: string; value?: string; publisher_date?: string; hub_url?: string; hub_observed_at?: string };
type Draft = { url: string; hub_url: string; observed_public: true };
type Preview = { preview_token: string; capture: Capture; draft: Draft };
let tab = "";
let lastOpen = -Infinity;
const offlineOwners = new Map<string, string>();
const CAPTURE_CHANGE = "publicscope-capture-change";

export function announceCaptureChange(entityId: string) {
  window.dispatchEvent(new CustomEvent(CAPTURE_CHANGE, { detail: entityId }));
}

function newToken() {
  return Array.from(crypto.getRandomValues(new Uint8Array(32)), byte => byte.toString(16).padStart(2, "0")).join("");
}

export function captureCapability(entityId: string, ownerToken: string) {
  if (ownerToken) return ownerToken;
  if (!offlineOwners.has(entityId)) {
    if (offlineOwners.size >= 64) offlineOwners.delete(offlineOwners.keys().next().value!);
    offlineOwners.set(entityId, newToken());
  }
  return offlineOwners.get(entityId)!;
}

async function captureRecord<T>(entityId: string, ownerToken: string, operation: string, data: object = {}, signal?: AbortSignal) {
  const response = await fetch("/api/capture-record", {
    method: "POST", headers: { "Content-Type": "application/json" }, signal,
    body: JSON.stringify({ operation, entity_id: entityId, owner_token: captureCapability(entityId, ownerToken), ...data }),
  });
  const result = await response.json();
  if (!response.ok) throw new Error(typeof result.detail === "string" ? result.detail : "Review the exact public profile URL.");
  return result as T;
}

function profilePins(rows: Capture[]) {
  return rows.filter(row => profileCandidate(row.url)).sort((a, b) => a.observed_at.localeCompare(b.observed_at));
}

export function OperatorSocialEvidence({ entityId, ownerToken, includeFields = false }: {
  entityId: string; ownerToken: string; includeFields?: boolean;
}) {
  const [pins, setPins] = useState<Capture[]>([]);
  useEffect(() => {
    const controller = new AbortController();
    let request = 0;
    function refresh(event?: Event) {
      if (event instanceof CustomEvent && event.detail !== entityId) return;
      const generation = ++request;
      void captureRecord<Capture[]>(entityId, ownerToken, "list", {}, controller.signal).then(rows => {
        if (!controller.signal.aborted && generation === request) setPins(includeFields ? rows : profilePins(rows));
      }).catch(() => {
        if (!controller.signal.aborted && generation === request) setPins([]);
      });
    }
    refresh();
    window.addEventListener(CAPTURE_CHANGE, refresh);
    window.addEventListener("focus", refresh);
    const expiryCheck = window.setInterval(refresh, 60_000);
    return () => {
      controller.abort();
      window.clearInterval(expiryCheck);
      window.removeEventListener(CAPTURE_CHANGE, refresh);
      window.removeEventListener("focus", refresh);
    };
  }, [entityId, ownerToken, includeFields]);
  if (!pins.length) return null;
  return <section className="social-investigation" aria-label="Cited operator link observations">
    <h4>{includeFields ? "Operator-observed public sources" : "Operator-observed social links"}</h4>
    <ol className="social-matrix">{pins.map(pin => <li key={pin.id}>
      <strong>{pin.publisher} · operator attested</strong>
      {pin.value && <a href={pin.url} target="_blank" rel="noopener noreferrer">{pin.field} · {pin.value}</a>}
      {pin.hub_url && <span>Observed outbound link on <code>{pin.hub_url}</code></span>}
      <a href={pin.url} target="_blank" rel="noopener noreferrer"><code>{pin.url}</code></a>
      <span>{pin.record_id} · <time dateTime={pin.observed_at}>{pin.observed_at}</time></span>
      {pin.publisher_date && <span>Publisher date · {pin.publisher_date}</span>}
      <CopyText text={`${pin.publisher} | ${pin.record_id} | ${pin.url}\nOperator observed ${pin.observed_at}${pin.hub_url ? "\nHub " + pin.hub_url : ""}`}>Copy citation</CopyText>
    </li>)}</ol>
  </section>;
}

function useApprovedOpen() {
  const [message, setMessage] = useState("");
  async function open(event: MouseEvent<HTMLAnchorElement>) {
    event.preventDefault();
    if (performance.now() - lastOpen < 5000) {
      setMessage("Wait five seconds before opening another link.");
      return;
    }
    lastOpen = performance.now();
    const url = event.currentTarget.href;
    const target = window.open("about:blank", "_blank");
    if (!target) { setMessage("Allow a new tab to open this reviewed link."); return; }
    target.opener = null;
    try {
      tab ||= crypto.randomUUID().replaceAll("-", "");
      await deskAction("social-open", { tab });
      target.location.replace(url);
      setMessage("");
    } catch (error) {
      target.close();
      setMessage((error as Error).message);
    }
  }
  return { message, open };
}

export function SocialMatrix({ context }: { context: Context }) {
  const [platform, setPlatform] = useState("Instagram");
  const [name, setName] = useState("");
  const [explicit, setExplicit] = useState("");
  const [city, setCity] = useState("");
  const [neighborhood, setNeighborhood] = useState("");
  const [zip, setZip] = useState("");
  const [county, setCounty] = useState("");
  const [keyword, setKeyword] = useState("");
  const [topic, setTopic] = useState("");
  const [areaCode, setAreaCode] = useState("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [signedOut, setSignedOut] = useState(false);
  const { message, open } = useApprovedOpen();
  const matrix = discoveryVectors({
    name: name || context.name, handle: explicit || context.handle, city: city || context.city,
    neighborhood: neighborhood || context.neighborhood, zip: zip || context.zip,
    county: county || context.county, keyword: keyword || context.keyword, areaCode, from, to,
  }, platform);
  const topicText = topic || context.keyword || "";
  const topicLinks = socialLinks(explicit || context.handle || "", name || context.name || "", city || context.city || "", "", topicText)
    .filter(link => link.topic);
  const tags = publicTags(city || context.city, explicit || context.handle, topicText);
  return <section className="surface discovery-panel" aria-label="Social Intelligence Matrix">
    <h2>Social Intelligence Matrix</h2>
    <p>Review native platform and public-index searches before opening a link in a signed-out browser. Profile guesses need independent verification.</p>
    <div className="matrix-fields">
      <label className="field">Platform<select value={platform} onChange={event => setPlatform(event.target.value)}>
        {socialPlatforms.map(label => <option key={label}>{label}</option>)}
      </select></label>
      <label className="field">Public name<input maxLength={100} value={name} placeholder={context.name || "Full name"} onChange={event => setName(titleCaseQuery(event.target.value))} /></label>
      <label className="field">Handle<input maxLength={64} value={explicit} placeholder={context.handle || "@username"} onChange={event => setExplicit(event.target.value.toLowerCase())} /></label>
      <label className="field">City<input maxLength={64} value={city} placeholder={context.city || "Boca Raton"} onChange={event => setCity(titleCaseQuery(event.target.value))} /></label>
      <label className="field">Neighborhood<input maxLength={64} value={neighborhood} placeholder={context.neighborhood || "West Boca"} onChange={event => setNeighborhood(event.target.value)} /></label>
      <label className="field">ZIP<input maxLength={5} inputMode="numeric" value={zip} placeholder={context.zip || "33498"} onChange={event => setZip(event.target.value)} /></label>
      <label className="field">County<input maxLength={64} value={county} placeholder={context.county || "Palm Beach"} onChange={event => setCounty(event.target.value)} /></label>
      <label className="field">Employer, LLC or license<input maxLength={100} value={keyword} placeholder={context.keyword || "Public filing name"} onChange={event => setKeyword(event.target.value)} /></label>
      <label className="field">Public video or post topic<input maxLength={100} value={topic} placeholder={context.keyword || "Topic"} onChange={event => setTopic(titleCaseQuery(event.target.value))} /></label>
      <label className="field">Area-code suffix<input maxLength={3} inputMode="numeric" value={areaCode} placeholder="561" onChange={event => setAreaCode(event.target.value)} /></label>
      <label className="field">From date<input type="date" value={from} onChange={event => setFrom(event.target.value)} /></label>
      <label className="field">Through date<input type="date" value={to} onChange={event => setTo(event.target.value)} /></label>
    </div>
    <label className="social-attestation"><input type="checkbox" checked={signedOut} onChange={event => setSignedOut(event.target.checked)} />
      I am using a signed-out browser for these public links.</label>
    <ul className="social-matrix">{matrix.vectors.map(vector => <li key={vector.label}>
      <strong>{vector.label}</strong>
      {vector.url ? <><code>{vector.url}</code>{signedOut && <a href={vector.url} onClick={open}
        rel="noopener noreferrer" target="_blank">Open {vector.label.toLowerCase()} search</a>}</> : <small>Add the applicable search details.</small>}
    </li>)}</ul>
    {!!matrix.direct.length && <details><summary>Direct profile guesses ({matrix.direct.length})</summary>
      <ul className="social-matrix">{matrix.direct.map(link => <li key={link.url}>
        <code>{link.url}</code>{signedOut && <a href={link.url} onClick={open} rel="noopener noreferrer" target="_blank">Check @{link.handle}</a>}
      </li>)}</ul>
    </details>}
    {signedOut && !!topicLinks.length && <div className="evidence-actions">{topicLinks.map(link =>
      <a key={link.platform} href={link.topic} onClick={open} rel="noopener noreferrer" target="_blank">
        {link.platform === "YouTube" ? "YouTube public videos" : "Reddit public posts"}
      </a>)}</div>}
    {signedOut && !!tags.length && <ul className="social-matrix" aria-label="Public hashtags and video tags">{tags.map(({ tag, links }) =>
      <li key={tag}><strong>#{tag}</strong><div>{links.map(([label, url]) => <a key={label} href={url} onClick={open}
        rel="noopener noreferrer" target="_blank">{label}<span className="sr-only"> #{tag}</span></a>)}</div></li>)}</ul>}
    {message && <p role="status">{message}</p>}
  </section>;
}

export function QuickPin({ entityId, ownerToken }: { entityId: string; ownerToken: string }) {
  const [url, setUrl] = useState("");
  const [hub, setHub] = useState("");
  const [pasted, setPasted] = useState("");
  const [selectedHub, setSelectedHub] = useState("");
  const [observed, setObserved] = useState(false);
  const [preview, setPreview] = useState<Preview>();
  const [pins, setPins] = useState<Capture[]>([]);
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const { message, open } = useApprovedOpen();
  const targets = hubTargets(hub, pasted);
  async function capture<T>(operation: string, data: object = {}) {
    return captureRecord<T>(entityId, ownerToken, operation, data);
  }
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setNotice("");
    setBusy(true);
    try {
      if (!preview) {
        if (!observed || !profileCandidate(url)) throw new Error("Enter an approved exact public profile URL and confirm your observation.");
        const draft = { url, hub_url: selectedHub, observed_public: true } as const;
        setPreview({ ...await capture<Omit<Preview, "draft">>("preview", { draft }), draft });
      } else {
        const rows = await capture<Capture[]>("pin", { draft: preview.draft, preview_token: preview.preview_token });
        setPins(profilePins(rows));
        window.dispatchEvent(new CustomEvent(CAPTURE_CHANGE, { detail: entityId }));
        setPreview(undefined);
        setObserved(false);
        setUrl("");
        setSelectedHub("");
        setNotice("Operator-attested public profile saved locally.");
      }
    } catch (error) { setNotice((error as Error).message); }
    finally { setBusy(false); }
  }
  function select(target: string, source = "") {
    setUrl(target);
    setSelectedHub(source);
    setObserved(false);
    setPreview(undefined);
  }
  return <details className="fact-group" onToggle={event => {
    if (event.currentTarget.open) void capture<Capture[]>("list").then(rows =>
      setPins(profilePins(rows))).catch((error: Error) => setNotice(error.message));
  }}>
    <summary>Quick-Pin Public Social URL</summary>
    <p>Save an observation after viewing the exact public profile while signed out. The observation carries no identity weight.</p>
    <form className="social-investigation" onSubmit={submit}>
      <label className="field">Exact public profile URL<input ref={input} type="url" required maxLength={500} value={url}
        onChange={event => select(event.target.value)} /></label>
      {selectedHub && <p>Observed outbound link from <code>{selectedHub}</code></p>}
      <label className="social-attestation"><input type="checkbox" checked={observed} onChange={event => {
        setObserved(event.target.checked); setPreview(undefined);
      }} /> I directly observed this target while signed out{selectedHub ? " and saw its link on the stated hub" : ""}.</label>
      {preview && <p>Confirm this exact URL <code>{preview.capture.url}</code></p>}
      <button className="button secondary" disabled={busy || !observed}>{preview ? "Save attestation" : "Review public profile"}</button>
    </form>
    <details className="bio-link-drawer">
      <summary>Bio-Link Pivot Drawer</summary>
      <p>Inspect the hub yourself, then paste up to 25 visible profile links. Pasting never opens a site.</p>
      <label className="field">Public hub URL<input type="url" value={hub} maxLength={500} onChange={event => setHub(event.target.value)} /></label>
      <label className="field">Visible profile links, one per line<textarea value={pasted} maxLength={12525}
        onChange={event => setPasted(event.target.value)} /></label>
      {pasted && targets.error && <p role="status">{targets.error}</p>}
      {pasted && !targets.error && <p>{targets.items.length} eligible · {targets.rejected} unsupported · {targets.overflow} beyond the limit</p>}
      <ul className="social-matrix">{targets.items.map(target => <li key={target.key}>
        <strong>{target.platform}</strong><code>{target.url}</code>
        <a href={target.url} rel="noopener noreferrer" target="_blank" onClick={open}>Open for signed-out verification</a>
        <button type="button" className="button subtle" onClick={() => { select(target.url, hub); input.current?.focus(); }}>Review as hub attestation</button>
      </li>)}</ul>
    </details>
    {notice && <p role="status">{notice}</p>}
    {message && <p role="status">{message}</p>}
    {!!pins.length && <ol className="case-timeline" aria-label="Operator social timeline">{pins.map(pin => <li key={pin.id}>
      <time dateTime={pin.observed_at}>{pin.observed_at}</time><strong>{pin.publisher} · operator attested</strong>
      <code>{pin.url}</code>{pin.hub_url && <p>Hub <code>{pin.hub_url}</code> · {pin.hub_observed_at}</p>}
      <CopyText text={`${pin.publisher} | ${pin.record_id} | ${pin.url}\nOperator observed ${pin.observed_at}${pin.hub_url ? "\nHub " + pin.hub_url : ""}`}>Copy citation</CopyText>
      <button type="button" className="button subtle" onClick={() =>
        void capture<Capture[]>("revoke", { observation_id: pin.id }).then(rows => {
          setPins(profilePins(rows));
          window.dispatchEvent(new CustomEvent(CAPTURE_CHANGE, { detail: entityId }));
        }).catch((error: Error) => setNotice(error.message))}>Revoke observation</button>
    </li>)}</ol>}
  </details>;
}
