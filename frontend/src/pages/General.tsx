import { faArrowsRotate, faBook, faCopy, faEye, faEyeSlash } from "@fortawesome/free-solid-svg-icons";
import { useState } from "react";
import { api } from "../api";
import { useToast } from "../App";
import { FieldSet, FormGroup, Icon, PageToolbar, ToolbarButton } from "../components/ui";
import { useApi } from "../hooks";
import { setThemePref, ThemePref, themePref } from "../theme";

interface HostConfig {
  apiKey: string;
  apiKeyFromEnvironment: boolean;
  authenticationMethod: string;
  userAgent: string;
}
interface Status {
  recipeTtlDays: number;
}

export default function GeneralPage() {
  const [config, reload] = useApi<HostConfig>("/api/v1/config/host");
  const [status] = useApi<Status>("/api/v1/system/status");
  const [show, setShow] = useState(false);
  const [theme, setTheme] = useState<ThemePref>(themePref());
  const toast = useToast();
  const external = config?.authenticationMethod === "external";

  const regenerate = async () => {
    if (!confirm("Regenerate the API key? Anything using the old one stops working.")) return;
    await api("/api/v1/config/host/apikey/regenerate", { method: "POST" });
    toast("New API key generated");
    reload();
  };

  return (
    <>
      <PageToolbar left={<ToolbarButton icon={faBook} label="API Docs" href="/api/docs" title="Interactive API documentation" />} />
      <div className="page-body">
        <FieldSet legend="Security">
          <FormGroup label="Authentication"
                     help={external ? "Your reverse proxy signs people in (LADLARR__AUTH__METHOD=external)." : "Ladlarr's own login page (LADLARR__AUTH__METHOD=forms)."}
                     warning={external ? "Anything that can reach Ladlarr's port is trusted. Make sure it is only reachable through the proxy." : undefined}>
            <input readOnly value={config ? (external ? "External" : "Forms (Login Page)") : ""} aria-label="Authentication" />
          </FormGroup>
          <FormGroup label="API Key" htmlFor="apikey"
                     help={<>Send it as the <code>X-Api-Key</code> header (or <code>?apikey=</code>) to use the REST API at <code>/api/v1</code>.</>}
                     warning={config?.apiKeyFromEnvironment ? "Set by LADLARR__AUTH__APIKEY, so it can't be regenerated here." : undefined}>
            <div className="input-group">
              <input id="apikey" readOnly className="mono" value={config ? (show ? config.apiKey : "•".repeat(32)) : ""} />
              <button type="button" className="btn" onClick={() => setShow((s) => !s)} title={show ? "Hide" : "Show"}>
                <Icon icon={show ? faEyeSlash : faEye} />
              </button>
              <button type="button" className="btn" title="Copy"
                      onClick={() => config && navigator.clipboard.writeText(config.apiKey).then(() => toast("API key copied"))}>
                <Icon icon={faCopy} />
              </button>
              {config && !config.apiKeyFromEnvironment && (
                <button type="button" className="btn btn-danger" onClick={regenerate} title="Regenerate"><Icon icon={faArrowsRotate} /></button>
              )}
            </div>
          </FormGroup>
        </FieldSet>

        <FieldSet legend="UI">
          <FormGroup label="Theme" htmlFor="theme" help="Auto follows your device's light or dark setting. Saved in this browser.">
            <select id="theme" value={theme} onChange={(e) => { const v = e.target.value as ThemePref; setTheme(v); setThemePref(v); }}>
              <option value="auto">Auto</option>
              <option value="dark">Dark</option>
              <option value="light">Light</option>
            </select>
          </FormGroup>
        </FieldSet>

        <FieldSet legend="Fetching">
          <FormGroup label="User Agent" htmlFor="ua" help="Sent with every request to a recipe site. Add a contact with LADLARR__FETCH__CONTACT.">
            <input id="ua" readOnly className="mono" value={config?.userAgent ?? ""} />
          </FormGroup>
          <FormGroup label="Recheck Recipes After">
            <div className="form-static">
              {status?.recipeTtlDays ?? 30} days <span className="muted">(a conditional request, so an unchanged page costs the site almost nothing)</span>
            </div>
          </FormGroup>
        </FieldSet>
      </div>
    </>
  );
}
