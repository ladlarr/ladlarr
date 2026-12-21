import {
  IconDefinition, faArrowsRotate, faBan, faCircleExclamation, faCircleInfo, faFilter, faKitchenSet, faKey, faLink,
  faMagnifyingGlass, faPaperPlane, faPuzzlePiece, faServer, faSitemap, faTriangleExclamation,
} from "@fortawesome/free-solid-svg-icons";
import { useState } from "react";
import { HistoryRecord, Paged } from "../api";
import { Icon, Kind, Label, PageToolbar, TablePager, ToolbarButton, ToolbarMenu } from "../components/ui";
import { useApi } from "../hooks";
import { dateTime } from "../format";

const EVENTS: Record<string, { label: string; icon: IconDefinition; kind: Kind }> = {
  recipeSent: { label: "Sent", icon: faPaperPlane, kind: "success" },
  recipeLinked: { label: "Linked", icon: faLink, kind: "info" },
  sendFailed: { label: "Send failed", icon: faCircleExclamation, kind: "danger" },
  searchCompleted: { label: "Search", icon: faMagnifyingGlass, kind: "default" },
  indexerSynced: { label: "Catalogue", icon: faSitemap, kind: "default" },
  indexerError: { label: "Indexer error", icon: faTriangleExclamation, kind: "danger" },
  robotsBlocked: { label: "robots.txt", icon: faBan, kind: "warning" },
  hostAdded: { label: "Host", icon: faServer, kind: "default" },
  hostUpdated: { label: "Host", icon: faServer, kind: "default" },
  hostDeleted: { label: "Host", icon: faServer, kind: "default" },
  indexerUpdated: { label: "Indexer", icon: faSitemap, kind: "default" },
  kitchenUpdated: { label: "Kitchen", icon: faKitchenSet, kind: "default" },
  apiKeyRegenerated: { label: "API key", icon: faKey, kind: "warning" },
  componentSent: { label: "Part sent", icon: faPaperPlane, kind: "success" },
  componentLinked: { label: "Part linked", icon: faLink, kind: "info" },
  componentSendFailed: { label: "Send failed", icon: faCircleExclamation, kind: "danger" },
  componentsRead: { label: "Parts", icon: faPuzzlePiece, kind: "default" },
};

const FILTERS = [
  { key: "", label: "All" },
  { key: "recipeSent", label: "Sent" },
  { key: "recipeLinked", label: "Linked" },
  { key: "sendFailed", label: "Send failed" },
  { key: "componentSent", label: "Parts sent" },
  { key: "searchCompleted", label: "Searches" },
  { key: "indexerSynced", label: "Catalogue refreshes" },
  { key: "robotsBlocked", label: "Blocked by robots.txt" },
  { key: "indexerError", label: "Indexer errors" },
];

export default function ActivityPage() {
  const [page, setPage] = useState(1);
  const [type, setType] = useState("");
  const [data, reload] = useApi<Paged<HistoryRecord>>(`/api/v1/history?page=${page}&pageSize=50${type ? `&eventType=${type}` : ""}`);
  const totalPages = data ? Math.max(1, Math.ceil(data.totalRecords / data.pageSize)) : 1;

  return (
    <>
      <PageToolbar
        left={<ToolbarButton icon={faArrowsRotate} label="Refresh" onClick={reload} />}
        right={
          <ToolbarMenu icon={faFilter} label="Filter" active={type !== ""} items={FILTERS.map((f) => ({ ...f, selected: f.key === type }))}
                       onSelect={(k) => { setType(k); setPage(1); }} />
        }
      />
      <div className="page-body">
        <div className="table-wrap">
          <table className="table activity">
            <thead>
              <tr><th className="cell-icon" /><th>Event</th><th>Details</th><th>Date</th></tr>
            </thead>
            <tbody>
              {(data?.records ?? []).map((r) => {
                const ev = EVENTS[r.eventType] ?? { label: r.eventType, icon: faCircleInfo, kind: "default" as Kind };
                return (
                  <tr key={r.id}>
                    <td className={`cell-icon ${r.level === "error" ? "text-danger" : r.level === "warning" ? "text-warning" : ""}`}>
                      <Icon icon={ev.icon} title={r.level} />
                    </td>
                    <td className="nowrap"><Label kind={ev.kind}>{ev.label}</Label></td>
                    <td>
                      {r.message}
                      {typeof r.data.remoteUrl === "string" && (
                        <> · <a href={r.data.remoteUrl} target="_blank" rel="noreferrer">open</a></>
                      )}
                      {r.recipeUrl && (
                        <> · <a href={r.recipeUrl} target="_blank" rel="noreferrer">source</a></>
                      )}
                    </td>
                    <td className="cell-date">{dateTime(r.date)}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        {data && data.totalRecords === 0 && (
          <div className="empty-state"><h2>{type ? "No events of this kind" : "Nothing has happened yet"}</h2></div>
        )}
        {data && data.totalRecords > 0 && <TablePager page={page} totalPages={totalPages} totalRecords={data.totalRecords} onPage={setPage} />}
      </div>
    </>
  );
}
