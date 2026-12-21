import { faVial } from "@fortawesome/free-solid-svg-icons";
import { useState } from "react";
import { api, ApiError, Host, HostField, HostSchema } from "../api";
import { useHealth, useToast } from "../App";
import { AddCard, Alert, Card, Checkbox, FieldSet, FormGroup, Label, Modal, PageToolbar, ToolbarButton } from "../components/ui";
import { useApi } from "../hooks";

type Draft = { id?: number; kind: string; name: string; enabled: boolean; settings: Record<string, unknown> };

function FieldInput({ field, value, onChange }: { field: HostField; value: unknown; onChange: (v: unknown) => void }) {
  const id = `host-${field.name}`;
  if (field.type === "bool") {
    return (
      <FormGroup label={field.label} htmlFor={id}>
        <Checkbox id={id} checked={Boolean(value)} onChange={onChange}>{field.help}</Checkbox>
      </FormGroup>
    );
  }
  return (
    <FormGroup label={field.label} htmlFor={id} help={field.help || undefined}>
      <input
        id={id}
        type={field.type === "password" ? "password" : field.type === "url" ? "url" : "text"}
        value={field.type === "tags" ? ((value as string[] | undefined) ?? []).join(", ") : String(value ?? "")}
        onChange={(e) => onChange(field.type === "tags" ? e.target.value.split(",").map((s) => s.trim()).filter(Boolean) : e.target.value)}
        placeholder={field.type === "tags" ? "comma, separated" : field.type === "url" ? "http://mealie:9000" : ""}
        required={field.required}
        autoComplete="off"
      />
    </FormGroup>
  );
}

export default function HostsPage() {
  const [hosts, reload] = useApi<Host[]>("/api/v1/host");
  const [schemas] = useApi<HostSchema[]>("/api/v1/host/schema");
  const [draft, setDraft] = useState<Draft | null>(null);
  const [picking, setPicking] = useState(false);
  const [testResult, setTestResult] = useState<{ ok: boolean; message: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [testingAll, setTestingAll] = useState(false);
  const toast = useToast();
  const { refresh: refreshHealth } = useHealth();
  const schema = schemas?.find((s) => s.kind === draft?.kind);

  const newDraft = (s: HostSchema): Draft => ({
    kind: s.kind, name: s.name, enabled: true,
    settings: Object.fromEntries(s.fields.map((f) => [f.name, f.default ?? (f.type === "tags" ? [] : f.type === "bool" ? false : "")])),
  });
  const edit = (h: Host) => {
    setDraft({ id: h.id, kind: h.kind, name: h.name, enabled: h.enabled, settings: { ...h.settings } });
    setTestResult(null);
  };
  const close = () => {
    setDraft(null);
    setTestResult(null);
  };

  const test = async () => {
    if (!draft) return;
    setBusy(true);
    try {
      setTestResult(await api("/api/v1/host/test", { method: "POST", json: draft }));
    } catch (e) {
      setTestResult({ ok: false, message: e instanceof ApiError ? e.message : "Test failed" });
    } finally {
      setBusy(false);
    }
  };

  const testAll = async () => {
    setTestingAll(true);
    for (const h of hosts ?? []) {
      try {
        const r = await api<{ ok: boolean; message: string }>("/api/v1/host/test", {
          method: "POST", json: { id: h.id, kind: h.kind, name: h.name, enabled: h.enabled, settings: h.settings },
        });
        toast(`${h.name}: ${r.message}`, r.ok ? "ok" : "error");
      } catch (e) {
        toast(`${h.name}: ${e instanceof ApiError ? e.message : "test failed"}`, "error");
      }
    }
    setTestingAll(false);
  };

  const save = async () => {
    if (!draft) return;
    setBusy(true);
    try {
      const { id, ...body } = draft;
      await api(id ? `/api/v1/host/${id}` : "/api/v1/host", { method: id ? "PUT" : "POST", json: body });
      toast(`${draft.name} saved`);
      close();
      reload();
      refreshHealth();
    } catch (e) {
      setTestResult({ ok: false, message: e instanceof ApiError ? e.message : "Save failed" });
    } finally {
      setBusy(false);
    }
  };

  const remove = async () => {
    if (!draft?.id) return;
    const h = hosts?.find((x) => x.id === draft.id);
    if (!confirm(`Delete ${draft.name}? Ladlarr forgets which recipes it sent there (the recipes stay in ${h?.kindName ?? "the host"}).`)) return;
    await api(`/api/v1/host/${draft.id}`, { method: "DELETE" });
    toast(`${draft.name} deleted`);
    close();
    reload();
    refreshHealth();
  };

  return (
    <>
      <PageToolbar left={
        <ToolbarButton icon={faVial} label="Test All Hosts" spinning={testingAll} disabled={!hosts?.length} onClick={testAll} />
      } />
      <div className="page-body">
        <FieldSet legend="Recipe Hosts">
          <Alert kind="info">
            Where “Send” puts a recipe. Ladlarr remembers every send, so a recipe never goes to the same host twice, and it checks
            the host for the same source link first.
          </Alert>
          <div className="cards">
            {(hosts ?? []).map((h) => (
              <Card key={h.id} onClick={() => edit(h)}>
                <div className="card-name">{h.name}</div>
                <div className="card-sub">{String(h.settings.public_url || h.settings.url || "")}</div>
                <div className="labels">
                  <Label kind={h.enabled ? "success" : "danger"}>{h.enabled ? "Enabled" : "Disabled"}</Label>
                  {h.kindName !== h.name && <Label kind="default">{h.kindName}</Label>}
                </div>
              </Card>
            ))}
            <AddCard label="Add recipe host" onClick={() => setPicking(true)} />
          </div>
        </FieldSet>
      </div>

      {picking && (
        <Modal title="Add Recipe Host" onClose={() => setPicking(false)} size="large"
               footer={<button type="button" className="btn" onClick={() => setPicking(false)}>Close</button>}>
          <Alert kind="info">Ladlarr sends recipes to these self-hosted recipe managers. Pick one to set it up.</Alert>
          <div className="schema-cards">
            {(schemas ?? []).map((s) => (
              <Card key={s.kind} onClick={() => { setPicking(false); setDraft(newDraft(s)); setTestResult(null); }}>
                <div className="card-name">{s.name}</div>
              </Card>
            ))}
          </div>
        </Modal>
      )}

      {draft && schema && (
        <Modal title={draft.id ? `Edit Recipe Host - ${schema.name}` : `Add Recipe Host - ${schema.name}`} onClose={close}
               footerLeft={draft.id ? <button type="button" className="btn btn-danger" onClick={remove}>Delete</button> : undefined}
               footer={
                 <>
                   <button type="button" className="btn" onClick={test} disabled={busy}>Test</button>
                   <button type="button" className="btn" onClick={close}>Cancel</button>
                   <button type="button" className="btn btn-primary" onClick={save} disabled={busy}>Save</button>
                 </>
               }>
          {testResult && <Alert kind={testResult.ok ? "success" : "danger"}>{testResult.message}</Alert>}
          <FormGroup label="Name" htmlFor="host-name">
            <input id="host-name" value={draft.name} onChange={(e) => setDraft({ ...draft, name: e.target.value })} />
          </FormGroup>
          <FormGroup label="Enable" htmlFor="host-enabled">
            <Checkbox id="host-enabled" checked={draft.enabled} onChange={(v) => setDraft({ ...draft, enabled: v })} />
          </FormGroup>
          {schema.fields.map((f) => (
            <FieldInput key={f.name} field={f} value={draft.settings[f.name]}
                        onChange={(v) => setDraft({ ...draft, settings: { ...draft.settings, [f.name]: v } })} />
          ))}
        </Modal>
      )}
    </>
  );
}
