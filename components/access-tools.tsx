"use client";

import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import type { IndexLead, SyncStatus } from "./types";
import { WebIndexLeads } from "./web-index-leads";
import { announceCaptureChange, captureCapability } from "./social-command";

async function read<T>(response: Response): Promise<T> {
  const data = await response.json();
  if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : "The local operation was refused.");
  return data as T;
}

async function post<T>(route: string, body: object, signal?: AbortSignal, capability?: string): Promise<T> {
  return read(await fetch(`/api/${route}`, {
    method: "POST", headers: { "Content-Type": "application/json", ...(capability ? { "X-PublicScope-Run-Capability": capability } : {}) },
    body: JSON.stringify(body), cache: "no-store", signal,
  }));
}

function token() {
  return Array.from(crypto.getRandomValues(new Uint8Array(32)), byte => byte.toString(16).padStart(2, "0")).join("");
}

type Receipt = { unit: string; artifact_url: string; retrieved_at: string; publication: string; publisher: string };
export type SnapshotRecord = {
  publisher_id: string; role: string; name: string; city: string; county: string; status: string; locator: string;
  organization: string; source: Receipt; context: Record<string, string>; phone?: string; phone_label?: string;
};
type Inventory = { unit: string; status: string; records?: number; source?: Receipt }[];

function ReceiptLine({ record }: { record: SnapshotRecord }) {
  return <div><a href={record.source.artifact_url} target="_blank" rel="noopener noreferrer">{record.source.publisher} artifact</a>
    {` · ${record.publisher_id} · ${record.locator} · ${record.source.publication} · Pickup `}
    <time dateTime={record.source.retrieved_at}>{record.source.retrieved_at}</time></div>;
}

export function PhoneActions({ phone, onReverse }: { phone: string; onReverse?: (phone: string) => void }) {
  const [message, setMessage] = useState("");
  async function copy() {
    try {
      await navigator.clipboard.writeText(phone);
      setMessage("Phone copied.");
    } catch {
      setMessage("Clipboard unavailable. Select the phone number to copy it.");
    }
  }
  return <div className="access-actions">
    <strong className="status-chip">Published Business / Registry Phone · {phone}</strong>
    <button type="button" className="button secondary" onClick={() => void copy()}>Copy Phone</button>
    {onReverse && <button type="button" className="button subtle" onClick={() => onReverse(phone)}>Reverse-Search This Number</button>}
    <span role="status" className={message ? "action-feedback" : "sr-only"}>{message}</span>
  </div>;
}

export function SnapshotResult({ record, onReverse }: { record: SnapshotRecord; onReverse?: (phone: string) => void }) {
  const [related, setRelated] = useState<{ status: string; roles: SnapshotRecord[]; related_role_count?: number }>();
  const [busy, setBusy] = useState(false);
  const context = record.context;
  return <li><strong>{record.name || record.publisher_id}</strong>
    <div>{[record.role, record.organization, record.city, record.county, record.status].filter(Boolean).join(" · ")}</div>
    <ReceiptLine record={record} />
    {record.phone && <PhoneActions phone={record.phone} onReverse={onReverse} />}
    {context.owner_kind && <div>Roll cue {context.owner_kind}{context.situs_mailing ? ` · Situs and mailing ${context.situs_mailing}` : ""}</div>}
    {(context.instrument || context.book || context.sale_month) && <div>Reported sale or instrument
      {` ${[context.sale_month, context.instrument, context.book && `Book ${context.book}`, context.page && `Page ${context.page}`].filter(Boolean).join(" · ")}`}
    </div>}
    {context.owner_kind === "corporate label" && <button type="button" className="button secondary" disabled={busy}
      onClick={() => {
        setBusy(true);
        void post<{ status: string; roles: SnapshotRecord[]; related_role_count?: number }>("snapshot-roles", {
          parcel_id: record.publisher_id, county: record.county, unit: record.source.unit,
        }).then(setRelated).catch((error: Error) => setRelated({ status: error.message, roles: [] })).finally(() => setBusy(false));
      }}>Check exact Sunbiz entity name</button>}
    {related && <div><p role="status">{related.status}{related.related_role_count != null &&
      ` · ${related.related_role_count} public roles available in the separate Sunbiz index.`}</p><ul>{related.roles.map(role => <li key={role.locator}>
      <strong>{role.name}</strong> · {role.role}<ReceiptLine record={role} /></li>)}</ul></div>}
  </li>;
}

export function SnapshotWorkspace({ sync, onSync }: { sync?: SyncStatus; onSync: () => void }) {
  const [tab, setTab] = useState<"search" | "manage">("search");
  const [rows, setRows] = useState<SnapshotRecord[]>();
  const [inventory, setInventory] = useState<Inventory>();
  const [status, setStatus] = useState("");
  const [busy, setBusy] = useState(false);

  async function query(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const fields = new FormData(event.currentTarget);
    const kind = fields.get("kind");
    setBusy(true);
    setStatus("");
    setRows(undefined);
    try {
      setRows(await post<SnapshotRecord[]>("snapshot-search", { text: fields.get("text"), city: fields.get("city"),
        county: fields.get("county"), exact_id: kind === "id", prefix: kind === "prefix" }));
    } catch (error) { setStatus((error as Error).message); } finally { setBusy(false); }
  }

  async function refresh() {
    try { setInventory(await post<Inventory>("snapshot-inventory", {})); }
    catch (error) { setStatus((error as Error).message); }
  }

  async function startSync() {
    try {
      const result = await post<{ started: boolean }>("bootstrap-now", {});
      setStatus(result.started ? "Approved snapshot checks started in the background." : "Snapshot sync is already scheduled.");
      onSync();
    } catch (error) { setStatus((error as Error).message); }
  }

  async function upload(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const fields = new FormData(event.currentTarget);
    const file = fields.get("artifact");
    const manifest = fields.get("manifest");
    if (!(file instanceof File) || !(manifest instanceof File) || !file.size || !manifest.size || manifest.size > 3072) {
      setStatus("Choose a local artifact and a reviewed JSON manifest under 3 KB.");
      return;
    }
    setStatus("");
    setBusy(true);
    try {
      const header = btoa(String.fromCharCode(...new Uint8Array(await manifest.arrayBuffer())));
      const result = await read<{ unit: string; status: string; records?: number }>(await fetch("/api/snapshot-import", {
        method: "POST", body: file, cache: "no-store",
        headers: { "Content-Type": "application/octet-stream", "X-PublicScope-Manifest": header },
      }));
      setStatus(`${result.unit} · ${result.status}${result.records === undefined ? "" : ` · ${result.records} observations`}`);
      await refresh();
    } catch (error) { setStatus((error as Error).message); } finally { setBusy(false); }
  }

  return <details className="surface discovery-panel access-tools">
    <summary>Local official snapshots</summary>
    <div className="access-actions" role="tablist" aria-label="Local snapshot workspace" onKeyDown={event => {
      if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
      event.preventDefault();
      const next = event.key === "Home" ? "search" : event.key === "End" ? "manage" : tab === "search" ? "manage" : "search";
      setTab(next);
      if (next === "manage") void refresh();
      document.getElementById(`snapshot-tab-${next}`)?.focus();
    }}>
      <button type="button" className="button secondary" role="tab" id="snapshot-tab-search" aria-controls="snapshot-search-panel"
        tabIndex={tab === "search" ? 0 : -1} aria-selected={tab === "search"} onClick={() => setTab("search")}>Snapshot search</button>
      <button type="button" className="button secondary" role="tab" id="snapshot-tab-manage" aria-controls="snapshot-manager-panel"
        tabIndex={tab === "manage" ? 0 : -1} aria-selected={tab === "manage"} onClick={() => { setTab("manage"); void refresh(); }}>Data Manager</button>
    </div>
    <section role="tabpanel" id="snapshot-search-panel" aria-labelledby="snapshot-tab-search" hidden={tab !== "search"}>
      <form className="access-form" onSubmit={query}>
        <label>Name, organization or public ID<input name="text" required maxLength={150} /></label>
        <label>Match<select name="kind"><option value="name">Name or organization</option>
          <option value="prefix">Final word prefix</option><option value="id">Exact publisher ID</option></select></label>
        <label>Snapshot city<input name="city" maxLength={60} /></label>
        <label>Snapshot county<input name="county" maxLength={40} /></label>
        <button className="button primary" disabled={busy}>Search local snapshots</button>
      </form>
      {rows && <p role="status">{rows.length ? `${rows.length} local ${rows.length === 1 ? "observation" : "observations"}` :
        "No current snapshot matches. Try the exact publisher ID or check the Data Manager."}</p>}
      {rows && rows.length > 0 && <ul className="access-results">{rows.map(row =>
        <SnapshotResult key={`${row.source.unit}:${row.locator}:${row.publisher_id}`} record={row} />)}</ul>}
    </section>
    <section role="tabpanel" id="snapshot-manager-panel" aria-labelledby="snapshot-tab-manage" hidden={tab !== "manage"}>
      {sync && <details className="sync-details">
        <summary>Automatic source sync</summary>
        <p>Approved releases update in the background. Search uses the last eligible snapshots during a refresh.</p>
        {sync.enabled && <button type="button" className="button secondary" disabled={sync.running}
          onClick={() => void startSync()}>{sync.paused ? "Resume automatic sync" : "Check for updates"}</button>}
        <ul className="access-results">{sync.sources.map(source => <li key={source.key}>
          <a href={source.url} target="_blank" rel="noopener noreferrer">{source.label}</a>
          <p>{source.detail}</p>
          <p>{[`${source.active_snapshots} current snapshots`, ...Object.entries(source.sync).map(([label, count]) =>
            `${count} ${label}`)].join(" · ")}</p>
        </li>)}</ul>
      </details>}
      <form className="access-form" onSubmit={upload}>
        <label>Official local CSV, fixed-width text or ZIP<input type="file" name="artifact" required accept=".csv,.txt,.zip" /></label>
        <label>Reviewed snapshot manifest<input type="file" name="manifest" required accept=".json" /></label>
        <button className="button primary" disabled={busy}>Import or refresh snapshot</button>
      </form>
      {inventory && <ul className="access-results">{inventory.map(item => <li key={item.unit}>
        {item.unit} · {item.status}{item.records === undefined ? "" : ` · ${item.records} observations`}
        {item.source && <div>{item.source.publication} · {item.source.retrieved_at}</div>}</li>)}</ul>}
    </section>
    {status && <p role="status">{status}</p>}
  </details>;
}

export function NonprofitLookup() {
  const [status, setStatus] = useState("");
  const [rows, setRows] = useState<{ ein: string; name: string; city: string; source: { url: string; retrieved_at: string };
    roles: SnapshotRecord[] }[]>([]);
  const [pending, setPending] = useState(false);
  async function search(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setStatus("");
    setRows([]);
    setPending(true);
    try {
      const text = String(new FormData(event.currentTarget).get("organization") || "");
      const result = await post<{ status: string; organizations: typeof rows }>("nonprofit-lookup", { text });
      setRows(result.organizations);
      setStatus(result.status === "empty" ? "No Florida organizations matched." : result.status === "policy disabled"
        ? "This lookup needs a reviewed publisher authorization." : result.status === "ok" ? "" : "The publisher could not complete this lookup.");
    } catch (error) {
      setStatus(error instanceof Error ? error.message : "The lookup could not complete.");
    } finally {
      setPending(false);
    }
  }
  return <details className="surface discovery-panel">
    <summary>Florida nonprofit filings</summary>
    <form className="access-form" onSubmit={search}>
      <label>Organization name or EIN<input name="organization" maxLength={120} required /></label>
      <button type="submit" className="button secondary" disabled={pending}>Search ProPublica Florida organizations</button>
    </form>
    <a href="https://projects.propublica.org/nonprofits/" target="_blank" rel="noopener noreferrer">Open Nonprofit Explorer</a>
    {status && <p role="status">{status}</p>}
    {!!rows.length && <ul className="relationship-evidence">{rows.map(row => <li key={row.ein}>
      <strong>{row.name} · {row.ein}</strong>{row.city && <> · {row.city}</>}
      <small><a href={row.source.url} target="_blank" rel="noopener noreferrer">ProPublica observation</a>{" · "}
        <time dateTime={row.source.retrieved_at}>{row.source.retrieved_at}</time></small>
      {row.roles.length > 0 ? <ul>{row.roles.map(role => <SnapshotResult key={role.publisher_id + role.locator} record={role} />)}</ul>
        : <p>No approved electronic IRS officer filing is installed for this organization.</p>}
    </li>)}</ul>}
  </details>;
}

const CAPTURE_FIELDS = ["Case status", "Court division", "Entity name", "Filing status",
  "Registered agent", "Officer as listed", "Parcel classification", "Municipality", "Assessment year",
  "Grantor as listed", "Grantee as listed", "Trustee as listed", "Public video title", "Public video description",
  "Published hashtag", "Published topic"];
type Draft = { url: string; record_id: string; field: string; value: string; publisher_date: string;
  observed_public: boolean; deed_parcel: string; signed_date: string };
type Pin = Omit<Draft, "observed_public"> & { id: string; publisher: string; observed_at: string };
type CapturePreview = { preview_token: string; capture: Pin; draft: Draft };

export function AssistedCapture({ entityId, ownerToken }: { entityId: string; ownerToken: string }) {
  const [preview, setPreview] = useState<CapturePreview>();
  const [pins, setPins] = useState<Pin[]>([]);
  const [state, setState] = useState("");
  const [busy, setBusy] = useState(false);
  const [profile, setProfile] = useState(false);
  const [deed, setDeed] = useState(false);

  async function capture<T>(operation: string, data: object = {}) {
    return post<T>("capture-record", { operation, entity_id: entityId, owner_token: captureCapability(entityId, ownerToken), ...data });
  }

  async function review(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const fields = new FormData(event.currentTarget);
    const draft = {
      url: String(fields.get("url")), record_id: String(fields.get("record_id") || ""), field: String(fields.get("field") || ""),
      value: String(fields.get("value") || ""), publisher_date: String(fields.get("publisher_date") || ""),
      deed_parcel: String(fields.get("deed_parcel") || ""), signed_date: String(fields.get("signed_date") || ""),
      observed_public: fields.get("observed_public") === "on",
    };
    setBusy(true);
    setState("");
    setPreview(undefined);
    try { setPreview({ ...await capture<Omit<CapturePreview, "draft">>("preview", { draft }), draft }); }
    catch (error) { setState((error as Error).message); } finally { setBusy(false); }
  }

  async function change(operation: "pin" | "revoke", payload: object) {
    setBusy(true);
    try {
      setPins(await capture<Pin[]>(operation, payload));
      announceCaptureChange(entityId);
      setPreview(undefined);
      setState(operation === "pin" ? "Operator attestation pinned." : "Capture revoked.");
    } catch (error) { setState((error as Error).message); } finally { setBusy(false); }
  }

  return <details className="access-tools" onToggle={event => {
    if (event.currentTarget.open) void capture<Pin[]>("list").then(setPins).catch((error: Error) => setState(error.message));
  }}>
    <summary>Assisted Browser Capture</summary>
    <p>Open the publisher in a visible, signed-out browser and enter only the approved public fields.</p>
    <form className="access-form" onSubmit={review} onChange={() => setPreview(undefined)}>
      <label className="live-note"><input type="checkbox" checked={profile} onChange={event => setProfile(event.target.checked)} /> Public profile URL only</label>
      <label>Exact public record URL<input name="url" type="url" required maxLength={500} /></label>
      {!profile && <>
        <label>Publisher record ID<input name="record_id" required maxLength={80} /></label>
        <label>Reported field<select name="field" required defaultValue="" onChange={event => setDeed(event.target.value.endsWith(" as listed") &&
          ["Grantor as listed", "Grantee as listed", "Trustee as listed"].includes(event.target.value))}>
          <option value="" disabled>Select a public field</option>{CAPTURE_FIELDS.map(field => <option key={field}>{field}</option>)}</select></label>
        <label>Reported value<input name="value" required maxLength={400} /></label>
        <label>{deed ? "Recorded date" : "Publication date (optional)"}<input name="publisher_date" placeholder="YYYY-MM-DD" maxLength={10} required={deed} /></label>
        {deed && <><label>Cited parcel ID<input name="deed_parcel" required maxLength={65} /></label>
          <label>Signed date<input type="date" name="signed_date" required /></label></>}
      </>}
      <label className="live-note"><input name="observed_public" type="checkbox" required /> I saw this unrestricted public record while signed out.</label>
      <button className="button secondary" disabled={busy}>Review capture</button>
    </form>
    {preview && <div className="access-preview">
      <strong>{preview.capture.publisher} · {preview.capture.field}</strong><code>{preview.capture.url}</code>
      <span>{[preview.capture.record_id, preview.capture.value, preview.capture.deed_parcel, preview.capture.signed_date,
        preview.capture.publisher_date].filter(Boolean).join(" · ")}</span>
      <button type="button" className="button primary" disabled={busy} onClick={() => void change("pin", {
        draft: preview.draft, preview_token: preview.preview_token,
      })}>Confirm and pin</button>
    </div>}
    {state && <p role="status">{state}</p>}
    {pins.length > 0 && <ul className="access-results" aria-label="Operator-attested pins">{pins.map(pin => <li key={pin.id}>
      <strong>{pin.publisher} · {pin.field}</strong><code>{pin.url}</code><div>{pin.record_id} {pin.value}</div>
      <div>Operator attested · <time dateTime={pin.observed_at}>{pin.observed_at}</time></div>
      <button type="button" className="button subtle" disabled={busy}
        onClick={() => void change("revoke", { observation_id: pin.id })}>Revoke capture</button>
    </li>)}</ul>}
  </details>;
}

const DASHBOARDS = {
  brave: ["Brave Search", "https://api-dashboard.search.brave.com/"],
  tavily: ["Tavily", "https://app.tavily.com/"],
  serper: ["Serper", "https://serper.dev/"]
} as const;
type Provider = keyof typeof DASHBOARDS;
type SearchReceipt = { status: string; detail?: string; query?: string; queries?: string[]; control?: boolean; preview_token?: string;
  expires_at?: string; leads?: IndexLead[]; subject_search?: boolean; business_phone_search?: boolean;
  credential_source?: "vault" | "environment" | null };

const terraReasons: Record<string, string> = {
  "missing-key": "Connect a project key to test Terra.",
  "missing-pins": "Review the configured model pricing or tokenizer override before testing.",
  "vault-error": "The Windows credential vault could not be accessed.",
  untested: "Run the synthetic check to verify this key and model.",
  disconnected: "Terra is disconnected. Local search is available.",
  "rejected-key": "OpenAI rejected this project's credentials or permissions.",
  "model-unavailable": "This project cannot access the selected Terra model.",
  quota: "OpenAI did not have quota available for this request.",
  deadline: "The OpenAI request reached its deadline.",
  unavailable: "OpenAI could not complete the connection.",
  refused: "The model declined the verification request.",
  "schema-error": "The model response did not pass verification.",
};

export function terraStatus(status: string) {
  return status === "ready" ? "Ready · gpt-6.1-terra" : "Fallback · Built-In Strategist";
}

function TerraSetup({ status, onChange }: { status: string; onChange: (status: string) => void }) {
  const [pending, setPending] = useState(false);
  async function send(operation: string, key?: string) {
    setPending(true);
    try {
      const data = await post<{ status: string }>("terra-provider", {
        operation, ...(key ? { key } : {}), consent: operation !== "disconnect",
      });
      onChange(data.status);
    } catch {
      onChange("unavailable");
    } finally {
      setPending(false);
    }
  }
  function connect(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (pending) return;
    const form = event.currentTarget;
    const key = String(new FormData(form).get("terra-key") || "");
    form.reset();
    void send(key ? "connect" : "test", key || undefined);
  }
  return <section className="access-tools" aria-labelledby="terra-connect-title">
    <h3 id="terra-connect-title">Connect OpenAI (gpt-6.1-terra)</h3>
    <p role="status">{pending ? "Testing the Terra connection…" : terraStatus(status)}</p>
    {!pending && terraReasons[status] && <p>{terraReasons[status]}</p>}
    <form className="access-form" onSubmit={connect}>
      <label>OpenAI project API key<input name="terra-key" type="password" maxLength={240} autoComplete="off" /></label>
      <p className="live-note">Leave the key blank to use your saved or Windows environment key. Testing authorizes one
        billable synthetic request up to $0.02. Each live analyst search asks for its own consent.</p>
      <div className="access-actions">
        <button type="submit" className="button secondary" disabled={pending}>Test &amp; Activate Terra</button>
        <button type="button" className="button subtle" disabled={pending || status === "disconnected"}
          onClick={() => void send("disconnect")}>Disconnect Terra</button>
      </div>
    </form>
  </section>;
}

const TAVILY_PREFERENCE = "publicscope.tavily-enabled";

export function useTavilySearch() {
  const [access, setAccess] = useState<SearchReceipt>();
  const [selected, setSelected] = useState(true);
  const [revision, setRevision] = useState(0);
  const [web, setReceipt] = useState<SearchReceipt>();
  const [news, setNews] = useState<SearchReceipt>();
  const [pinnedUrls, setPinnedUrls] = useState<string[]>([]);
  const request = useRef<AbortController>(undefined);
  const newsRequest = useRef<AbortController>(undefined);
  const webAndNews = [...(web?.leads ?? []), ...(news?.leads ?? [])];
  const receipt = web && news ? { ...web,
    leads: [...new Map(webAndNews.map(lead => [lead.url, lead])).values()],
    expires_at: [web.expires_at, news.expires_at].filter(Boolean).sort()[0],
  } : web;
  const expiresAt = receipt?.expires_at;

  const abortRequests = useCallback(() => {
    request.current?.abort();
    newsRequest.current?.abort();
  }, []);

  const clear = useCallback(() => {
    abortRequests();
    setReceipt(undefined);
    setNews(undefined);
    setPinnedUrls([]);
  }, [abortRequests]);

  useEffect(() => {
    let controller: AbortController | undefined;
    let expiryTimer: number | undefined;
    function readAccess() {
      controller?.abort();
      const running = new AbortController();
      controller = running;
      void post<SearchReceipt>("licensed-provider", { provider: "tavily", operation: "status" }, running.signal)
        .then(status => {
          if (running.signal.aborted) return;
          setSelected(localStorage.getItem(TAVILY_PREFERENCE) !== "off");
          window.clearTimeout(expiryTimer);
          setAccess(status);
          if (status.status === "ready" && status.expires_at) {
            expiryTimer = window.setTimeout(readAccess, Math.max(1000, Date.parse(status.expires_at) - Date.now() + 10));
          }
        })
        .catch(() => {
          if (!running.signal.aborted) setAccess({ status: "unavailable", detail: "Tavily setup status is unavailable. Open Connect provider to try again." });
        });
    }
    readAccess();
    window.addEventListener("focus", readAccess);
    return () => {
      controller?.abort();
      window.clearTimeout(expiryTimer);
      window.removeEventListener("focus", readAccess);
    };
  }, [revision]);

  useEffect(() => {
    window.addEventListener("pagehide", clear);
    return () => {
      window.removeEventListener("pagehide", clear);
      abortRequests();
    };
  }, [abortRequests, clear]);

  useEffect(() => {
    if (!expiresAt) return;
    const timer = window.setTimeout(clear, Math.max(0, Date.parse(expiresAt) - Date.now()));
    return () => window.clearTimeout(timer);
  }, [expiresAt, clear]);

  function refresh() {
    clear();
    setRevision(value => value + 1);
  }

  function select(enabled: boolean) {
    if (!enabled) clear();
    localStorage.setItem(TAVILY_PREFERENCE, enabled ? "on" : "off");
    setSelected(enabled);
  }

  async function searchRun(runId: string, owner: string, epoch?: number, topic: "general" | "news" = "general") {
    if (topic === "general") clear();
    const controller = new AbortController();
    const destination = topic === "news" ? newsRequest : request;
    destination.current = controller;
    const update = topic === "news" ? setNews : setReceipt;
    update({ status: "searching", detail: topic === "news" ? "Checking Tavily for news leads…" : "Searching Tavily for web leads…" });
    try {
      const result = await post<SearchReceipt>("tavily-run", { run_id: runId, owner_epoch: epoch, topic }, controller.signal, owner);
      if (!controller.signal.aborted) {
        update(result);
        return result.status;
      }
    } catch {
      if (!controller.signal.aborted) update({ status: "unavailable", detail: "Tavily could not complete this search." });
    }
  }

  async function search(queries: string[], phone?: string) {
    clear();
    const controller = new AbortController();
    request.current = controller;
    const { signal } = controller;
    const owner_token = token();
    const scope = { provider: "tavily", purpose: phone ? "phone" : "subject", owner_token,
      ...(phone ? { query: phone } : queries.length === 1 ? { query: queries[0] } : { queries }) };
    setReceipt({ status: "searching", detail: "Searching Tavily for web leads…" });
    try {
      const preview = await post<SearchReceipt>("licensed-provider", { ...scope, operation: "preview" }, signal);
      if (signal.aborted) return;
      if (preview.control !== false || JSON.stringify(preview.queries || [preview.query]) !== JSON.stringify(queries) ||
          !preview.preview_token || preview.status !== "preview") {
        if (preview.control || preview.status === "policy disabled") setRevision(value => value + 1);
        setReceipt({ status: "skipped", detail: preview.detail || "Review the Tavily authorization in Connect provider." });
        return;
      }
      const result = await post<SearchReceipt>("licensed-provider", {
        ...scope, operation: "search", consent: true, preview_token: preview.preview_token,
      }, signal);
      if (!signal.aborted) {
        if (result.status === "policy disabled") setRevision(value => value + 1);
        setReceipt(result);
      }
    } catch {
      if (!signal.aborted) setReceipt({ status: "unavailable", detail: "Tavily could not complete this web search." });
    }
  }

  const pins = (receipt?.leads || []).filter(lead => pinnedUrls.includes(lead.url));

  function togglePin(lead: IndexLead) {
    setPinnedUrls(urls => urls.includes(lead.url) ? urls.filter(url => url !== lead.url) : [...urls, lead.url]);
  }

  const ready = access?.status === "ready" && access.subject_search === true;
  const phoneReady = access?.status === "ready" && access.business_phone_search === true;
  return { ready, phoneReady, enabled: ready && selected, access, receipt, news, pins, togglePin, clear, refresh, select, search, searchRun };
}

export function LicensedSearchSetup({ setup, onTavilyChange, terra, onTerraChange }: {
  setup: SearchReceipt | undefined; onTavilyChange: () => void; terra: string; onTerraChange: (status: string) => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const owner = useRef("");
  const request = useRef<AbortController>(undefined);
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const [provider, setProvider] = useState<Provider>("tavily");
  const [receipt, setReceipt] = useState<SearchReceipt>();
  const [pending, setPending] = useState(false);
  const [terms, setTerms] = useState("");
  useEffect(() => () => { request.current?.abort(); clearTimeout(timer.current); }, []);

  function clear() {
    request.current?.abort();
    clearTimeout(timer.current);
    setReceipt(undefined);
    setPending(false);
  }

  async function send(operation: string, data: object = {}) {
    clear();
    const running = new AbortController();
    request.current = running;
    setPending(true);
    try {
      const result = await post<SearchReceipt>("licensed-provider", { provider, operation, ...data }, running.signal);
      if (running.signal.aborted) return;
      if (provider === "tavily" && operation !== "preview" && operation !== "status") onTavilyChange();
      setReceipt(result);
      if (result.expires_at) timer.current = setTimeout(() => setReceipt(undefined), Math.max(0, Date.parse(result.expires_at) - Date.now()));
    } catch (error) { if (!running.signal.aborted) setReceipt({ status: "refused", detail: (error as Error).message }); }
    finally { if (!running.signal.aborted) setPending(false); }
  }

  function connect(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const fields = new FormData(event.currentTarget);
    const key = String(fields.get("key") || "").trim();
    (event.currentTarget.elements.namedItem("key") as HTMLInputElement).value = "";
    const approved = fields.get("reviewed") === "on";
    void send("connect", { ...(key ? { key } : {}), approval: {
      account: fields.get("account"), plan: fields.get("plan"), agreement: fields.get("agreement"),
      terms_version: fields.get("terms_version"), approval_url: fields.get("approval_url"),
      jurisdiction: fields.get("jurisdiction"), fields: fields.get("fields"),
      expires_at: new Date(String(fields.get("expires_at"))).toISOString(),
      balance_verified_at: new Date(String(fields.get("balance_verified_at"))).toISOString(),
      free_remaining: Number(fields.get("free_remaining")), trial_ceiling: Number(fields.get("trial_ceiling")),
      written_organization_scope: approved, downstream_and_retention_reviewed: approved,
      written_subject_scope: provider === "tavily" && fields.get("subject_scope") === "on",
      written_business_phone_scope: provider === "tavily" && fields.get("phone_scope") === "on",
      zero_charge_no_topup: approved, upstream_rights: approved,
    } });
  }

  function search(confirm: boolean) {
    if (!owner.current) owner.current = token();
    void send(confirm ? "search" : "preview", { query: terms, owner_token: owner.current,
      ...(confirm ? { consent: true, preview_token: receipt?.preview_token } : {}) });
  }

  return <section className="surface discovery-panel access-tools">
    <button type="button" id="connect-provider" className="button secondary" onClick={() => dialog.current?.showModal()}>Connect provider</button>
    <dialog ref={dialog} className="access-dialog" aria-labelledby="licensed-title" onClose={clear}>
      <header className="access-actions"><h2 id="licensed-title">Connect provider</h2>
        <button className="button subtle" type="button" onClick={() => dialog.current?.close()}>Close provider setup</button></header>
      <TerraSetup status={terra} onChange={onTerraChange} />
      <p>Optional provider access requires documented public-organization search rights and verified free credit.</p>
      <label>Search provider<select value={provider} onChange={event => { clear(); setProvider(event.target.value as Provider); }}>
        {Object.entries(DASHBOARDS).map(([id, [label]]) => <option key={id} value={id}>{label}</option>)}</select></label>
      <a href={DASHBOARDS[provider][1]} target="_blank" rel="noopener noreferrer">Open {DASHBOARDS[provider][0]} dashboard</a>
      {provider === "tavily" && setup?.detail && <p>{setup.detail}</p>}
      <details className="access-tools">
        <summary>Enter provider credentials and authorization</summary>
        <form onSubmit={connect} className="access-form" key={provider}>
          <label>{provider === "tavily" ? "API key (leave blank to use an existing key)" : "API key"}
            <input type="password" name="key" required={provider !== "tavily"} maxLength={240} autoComplete="off" /></label>
          {[["account", "Provider account"], ["plan", "Free plan"], ["agreement", "Written permission reference"],
            ["terms_version", "Reviewed terms version"], ["jurisdiction", "Approval jurisdiction"]].map(([name, label]) =>
            <label key={name}>{label}<input name={name} required maxLength={name === "plan" ? 60 : 80} /></label>)}
          <label>Authorization URL<input name="approval_url" type="url" maxLength={300} required /></label>
          <label>Display rights<select name="fields"><option value="url">Link only</option>
            <option value="title-url">Link and title</option><option value="title-url-snippet">Link, title and snippet</option></select></label>
          <label>Approval expires (local time)<input name="expires_at" type="datetime-local" required /></label>
          <label>Credit verified (local time)<input name="balance_verified_at" type="datetime-local" required /></label>
          <label>Verified free credit remaining<input name="free_remaining" type="number" min={1} max={100000} required /></label>
          {provider === "tavily" && <label className="live-note"><input name="phone_scope" type="checkbox" defaultChecked={setup?.business_phone_search} />
            Written authorization covers approved registry business-phone searches</label>}
          <label>Lifetime limit for one-time trial<input name="trial_ceiling" type="number" min={provider === "serper" ? 1 : 0} max={100000}
            required defaultValue={provider === "serper" ? undefined : "0"} /></label>
          <label className="live-note"><input name="reviewed" type="checkbox" required /> I verified written scope, upstream rights,
            retention, and a zero-charge account without prepaid balance or paid overage.</label>
          {provider === "tavily" && <label className="live-note"><input name="subject_scope" type="checkbox" defaultChecked={setup?.subject_search} />
            I verified written permission to send names or handles with locality and display the returned web leads.</label>}
          <button className="button secondary" disabled={pending}>Save provider authorization</button>
        </form>
      </details>
      <div className="access-form">
        <label>Public organization or topic<input value={terms} onChange={event => { clear(); setTerms(event.target.value); }} maxLength={150} /></label>
        <button type="button" className="button secondary" disabled={pending} onClick={() => search(false)}>Preview provider request</button>
        <button type="button" className="button subtle" disabled={pending} onClick={() => void send("disconnect")}>Disconnect provider</button>
      </div>
      {receipt?.preview_token && <div className="access-preview">
        <strong>{DASHBOARDS[provider][0]} receives</strong><code>{receipt.query}</code>
        <button type="button" className="button primary" onClick={() => search(true)}>Consent and send</button>
      </div>}
      {receipt && <p role="status">{receipt.detail || receipt.status}</p>}
      <WebIndexLeads leads={receipt?.leads || []} expanded />
    </dialog>
  </section>;
}
