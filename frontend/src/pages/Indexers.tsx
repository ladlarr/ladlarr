import {
  faArrowUpRightFromSquare, faArrowsRotate, faCheck, faCircleXmark, faTriangleExclamation, faVial, faWrench,
} from "@fortawesome/free-solid-svg-icons";
import { useState } from "react";
import { api, ApiError, Indexer } from "../api";
import { useHealth, useToast } from "../App";
import {
  Alert, Checkbox, FormGroup, Icon, Label, Legend, Modal, PageToolbar, ToolbarButton, ToolbarSeparator,
} from "../components/ui";
import { useApi } from "../hooks";
import { ago } from "../format";

function Status({ i }: { i: Indexer }) {
  if (!i.available) return <span className="text-danger"><Icon icon={faCircleXmark} title="Definition missing" /></span>;
  if (!i.enabled) return <span className="text-help"><Icon icon={faCircleXmark} title="Disabled" /></span>;
  return (
    <>
      <span className="text-success"><Icon icon={faCheck} title="Enabled" /></span>
      {i.lastError && <span className="text-danger"> <Icon icon={faTriangleExclamation} title={i.lastError} /></span>}
    </>
  );
}

export default function IndexersPage() {
  const [indexers, reload] = useApi<Indexer[]>("/api/v1/indexer");
  const [busy, setBusy] = useState<number | null>(null);
  const [bulk, setBulk] = useState<"test" | "sync" | null>(null);
  const [editing, setEditing] = useState<Indexer | null>(null);
  const [enabled, setEnabled] = useState(true);
  const [rate, setRate] = useState("");
  const [testResult, setTestResult] = useState<{ ok: boolean; message: string } | null>(null);
  const toast = useToast();
  const { refresh: refreshHealth } = useHealth();

  type Result = { ok?: boolean; message?: string; total?: number; added?: number; skipped?: number };
  const run = async (i: Indexer, what: "test" | "sync"): Promise<Result | null> => {
    try {
      return await api<Result>(`/api/v1/indexer/${i.id}/${what}`, { method: "POST" });
    } catch (e) {
      return { ok: false, message: e instanceof ApiError ? e.message : "Failed" };
    }
  };
  const report = (i: Indexer, what: "test" | "sync", res: Result | null) => {
    if (!res) return;
    if (what === "test" || res.ok === false) toast(`${i.name}: ${res.message ?? ""}`, res.ok ? "ok" : "error");
    else toast(`${i.name}: ${res.total?.toLocaleString()} recipe links (${res.added} new)`);
  };

  const action = async (i: Indexer, what: "test" | "sync") => {
    setBusy(i.id);
    report(i, what, await run(i, what));
    setBusy(null);
    reload();
    refreshHealth();
  };

  const all = async (what: "test" | "sync") => {
    setBulk(what);
    const targets = (indexers ?? []).filter((i) => i.enabled && i.available && (what === "test" || i.catalog));
    for (const i of targets) report(i, what, await run(i, what));
    setBulk(null);
    reload();
    refreshHealth();
  };

  const edit = (i: Indexer) => {
    setEditing(i);
    setEnabled(i.enabled);
    setRate(String(i.effectiveRateLimitSeconds ?? ""));
    setTestResult(null);
  };
  const save = async () => {
    if (!editing) return;
    try {
      await api(`/api/v1/indexer/${editing.id}`, {
        method: "PUT", json: { enabled, rateLimitSeconds: rate === "" ? null : Math.max(Number(rate), editing.defaultRateLimitSeconds ?? 0) },
      });
      toast(`${editing.name} saved`);
      setEditing(null);
      reload();
      refreshHealth();
    } catch (e) {
      setTestResult({ ok: false, message: e instanceof ApiError ? e.message : "Save failed" });
    }
  };
  const testEditing = async () => {
    if (!editing) return;
    setBusy(editing.id);
    const r = await run(editing, "test");
    setTestResult({ ok: Boolean(r?.ok), message: r?.message ?? "" });
    setBusy(null);
  };

  const list = indexers ?? [];
  const active = list.filter((i) => i.enabled && i.available);

  return (
    <>
      <PageToolbar left={
        <>
          <ToolbarButton icon={faVial} label="Test All Indexers" spinning={bulk === "test"} disabled={bulk !== null} onClick={() => all("test")} />
          <ToolbarSeparator />
          <ToolbarButton icon={faArrowsRotate} label="Sync Catalogues" spinning={bulk === "sync"} disabled={bulk !== null}
                         title="Re-read each sitemap-based site's list of recipes" onClick={() => all("sync")} />
        </>
      } />
      <div className="page-body">
        <Alert kind="info">
          One indexer per site. Ladlarr checks robots.txt before every request, reads one page at a time per site, and keeps only each
          recipe's structured data. Add sites by dropping a definition file into <code>/config/definitions</code> (see the README).
        </Alert>
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th className="cell-icon" />
                <th>Indexer Name</th>
                <th>Search</th>
                <th className="cell-number">Recipes</th>
                <th>Catalogue</th>
                <th className="cell-number">Rate Limit</th>
                <th>Fields</th>
                <th className="cell-actions" />
              </tr>
            </thead>
            <tbody>
              {list.map((i) => (
                <tr key={i.id} className={`indexer-row ${i.enabled ? "" : "off"}`}>
                  <td className="cell-icon"><Status i={i} /></td>
                  <td className="nowrap">
                    <button type="button" className="link-button" onClick={() => edit(i)}>{i.name}</button>
                  </td>
                  <td>
                    <Label kind={i.searchStrategy === "catalog" ? "default" : "info"}>
                      {i.searchStrategy === "catalog" ? "sitemap" : "site search"}
                    </Label>
                  </td>
                  <td className="cell-number">{i.recipesStored.toLocaleString()}</td>
                  <td className="nowrap">
                    {i.catalog ? <>{i.catalogLinks.toLocaleString()} links <span className="muted">· {ago(i.lastSyncAt)}</span></> : <span className="muted">n/a</span>}
                  </td>
                  <td className="cell-number">{i.effectiveRateLimitSeconds}s</td>
                  <td>
                    <div className="labels">
                      {(i.fields ?? []).map((f) => (
                        <Label key={f.key} kind={f.coverage === "most" ? "info" : "default"}
                               title={f.coverage === "most" ? "Published for most recipes" : "Published for some recipes"}>
                          {f.label}
                        </Label>
                      ))}
                    </div>
                  </td>
                  <td className="cell-actions">
                    <button type="button" className="icon-button" title="Test" disabled={busy === i.id || !i.available}
                            onClick={() => action(i, "test")}>
                      <Icon icon={faVial} spin={busy === i.id} />
                    </button>
                    {i.catalog && (
                      <button type="button" className="icon-button" title="Sync catalogue" disabled={busy === i.id}
                              onClick={() => action(i, "sync")}>
                        <Icon icon={faArrowsRotate} />
                      </button>
                    )}
                    {i.baseUrl && (
                      <a className="icon-button" href={i.baseUrl} target="_blank" rel="noreferrer" title="Open site">
                        <Icon icon={faArrowUpRightFromSquare} />
                      </a>
                    )}
                    <button type="button" className="icon-button" title="Edit" onClick={() => edit(i)}><Icon icon={faWrench} /></button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <div className="legend-row">
          <Legend items={[{ kind: "info", label: "Published for most recipes" }, { kind: "default", label: "Published for some recipes" }]} />
          <dl className="stats">
            <dt>Indexers</dt><dd>{list.length}</dd>
            <dt>Enabled</dt><dd>{active.length}</dd>
          </dl>
          <dl className="stats">
            <dt>Recipes read</dt><dd>{list.reduce((n, i) => n + i.recipesStored, 0).toLocaleString()}</dd>
            <dt>Catalogue links</dt><dd>{list.reduce((n, i) => n + (i.catalogLinks ?? 0), 0).toLocaleString()}</dd>
          </dl>
        </div>
      </div>

      {editing && (
        <Modal title={`Edit Indexer - ${editing.name}`} onClose={() => setEditing(null)}
               footer={
                 <>
                   <button type="button" className="btn" onClick={testEditing} disabled={busy === editing.id || !editing.available}>Test</button>
                   <button type="button" className="btn" onClick={() => setEditing(null)}>Cancel</button>
                   <button type="button" className="btn btn-primary" onClick={save}>Save</button>
                 </>
               }>
          {testResult && <Alert kind={testResult.ok ? "success" : "danger"}>{testResult.message}</Alert>}
          {editing.lastError && !testResult && <Alert kind="danger">Last error: {editing.lastError}</Alert>}
          <FormGroup label="Name"><div className="form-static">{editing.name}</div></FormGroup>
          {editing.description && <FormGroup label="Site"><div className="form-static">{editing.description}</div></FormGroup>}
          {editing.baseUrl && (
            <FormGroup label="URL">
              <div className="form-static"><a href={editing.baseUrl} target="_blank" rel="noreferrer">{editing.baseUrl}</a></div>
            </FormGroup>
          )}
          <FormGroup label="Enable" htmlFor="ix-enabled">
            <Checkbox id="ix-enabled" checked={enabled} onChange={setEnabled} />
          </FormGroup>
          <FormGroup label="Seconds Between Requests" htmlFor="ix-rate"
                     help={`At least ${editing.defaultRateLimitSeconds}s, the polite minimum for this site. Higher is gentler.`}>
            <input id="ix-rate" type="number" min={editing.defaultRateLimitSeconds} step={0.5} value={rate}
                   onChange={(e) => setRate(e.target.value)} />
          </FormGroup>
          <FormGroup label="Search">
            <div className="form-static">
              {editing.searchStrategy === "catalog"
                ? "Matches recipe names from the site's sitemap, then reads each recipe."
                : "Uses the site's own search, then reads each recipe."}
            </div>
          </FormGroup>
          {editing.notes && <FormGroup label="Notes"><div className="form-static">{editing.notes}</div></FormGroup>}
        </Modal>
      )}
    </>
  );
}
