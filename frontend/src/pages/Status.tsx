import { faArrowsRotate, faCircleCheck, faCircleExclamation, faTriangleExclamation, faWrench } from "@fortawesome/free-solid-svg-icons";
import { Link } from "react-router-dom";
import { useHealth } from "../App";
import { Alert, FieldSet, Icon, PageToolbar, ToolbarButton } from "../components/ui";
import { useApi } from "../hooks";
import { dateTime } from "../format";

interface Status {
  appName: string;
  version: string;
  startTime: number;
  authenticationMethod: string;
  databaseVersion: number;
  isDocker: boolean;
  recipeTtlDays: number;
}

/** Where to go to fix each kind of health problem. */
function fixLink(source: string): string {
  if (source === "Hosts") return "/settings/hosts";
  return "/settings/indexers";
}

export default function StatusPage() {
  const { health, refresh } = useHealth();
  const [status] = useApi<Status>("/api/v1/system/status");
  const problems = (health ?? []).filter((h) => h.type !== "ok");

  return (
    <>
      <PageToolbar left={<ToolbarButton icon={faArrowsRotate} label="Refresh" onClick={refresh} />} />
      <div className="page-body">
        <FieldSet legend="Health">
          {health && problems.length === 0 && (
            <p><span className="text-success"><Icon icon={faCircleCheck} /></span> No issues with your configuration</p>
          )}
          {problems.length > 0 && (
            <>
              <div className="table-wrap">
                <table className="table">
                  <thead>
                    <tr><th className="cell-icon" /><th>Source</th><th>Message</th><th className="cell-actions">Actions</th></tr>
                  </thead>
                  <tbody>
                    {problems.map((h, n) => (
                      <tr key={n}>
                        <td className={`cell-icon ${h.type === "error" ? "text-danger" : "text-warning"}`}>
                          <Icon icon={h.type === "error" ? faCircleExclamation : faTriangleExclamation} title={h.type} />
                        </td>
                        <td className="nowrap">{h.source}</td>
                        <td>{h.message}</td>
                        <td className="cell-actions">
                          <Link className="icon-button" to={fixLink(h.source)} title="Settings"><Icon icon={faWrench} /></Link>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <Alert kind="info">
                Indexer problems usually clear on their own once the site answers again. The wrench opens the settings that fix the
                problem, and <Link to="/activity">Activity</Link> has the full history.
              </Alert>
            </>
          )}
        </FieldSet>

        <FieldSet legend="About">
          <dl className="info-list">
            <dt>Version</dt><dd>{status?.version}</dd>
            <dt>Database Schema</dt><dd>{status?.databaseVersion}</dd>
            <dt>Docker</dt><dd>{status ? (status.isDocker ? "Yes" : "No") : ""}</dd>
            <dt>Authentication</dt><dd>{status ? (status.authenticationMethod === "external" ? "External" : "Forms") : ""}</dd>
            <dt>AppData Directory</dt><dd>/config</dd>
            <dt>Started</dt><dd>{status?.startTime ? dateTime(new Date(status.startTime * 1000).toISOString()) : ""}</dd>
            <dt>Licence</dt><dd>MIT</dd>
          </dl>
        </FieldSet>
      </div>
    </>
  );
}
