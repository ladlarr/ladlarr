import { faCheck, faFilter, faMagnifyingGlass, faMagnifyingGlassPlus, faSort } from "@fortawesome/free-solid-svg-icons";
import { FormEvent, useCallback, useEffect, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { api, ApiError, ComponentPage, Equipment, Host, Indexer, SearchJob } from "../api";
import ComponentModal, { ComponentTime } from "../components/ComponentModal";
import { EquipmentLabels } from "../components/RecipeCard";
import RecipeModal from "../components/RecipeModal";
import { Alert, Checkbox, Icon, Label, Legend, PageToolbar, TablePager, ToolbarButton, ToolbarMenu } from "../components/ui";
import { plural } from "../format";
import { useApi, useFilterPanel } from "../hooks";

const KEYS = ["maxMinutes", "includeUnknownTime", "kind", "kitchen", "equipment", "sort"];
const TIMES = [10, 15, 20, 30, 45, 60, 90, 120, 180, 240];
const SORTS = [
  { key: "relevance", label: "Best match" },
  { key: "time", label: "Quickest" },
  { key: "name", label: "Name" },
  { key: "newest", label: "Newest recipe" },
];
const KINDS = [["", "All"], ["section", "Parts"], ["recipe", "Whole recipes"]];

export default function ComponentsPage() {
  const [params, setParams] = useSearchParams();
  const query = params.get("q") ?? "";
  const [text, setText] = useState(query);
  const [page, setPage] = useState(1);
  const [data, setData] = useState<ComponentPage | null>(null);
  const [job, setJob] = useState<SearchJob | null>(null);
  const [error, setError] = useState("");
  const [showFilters, toggleFilters] = useFilterPanel();
  const [recipeOpen, setRecipeOpen] = useState<number | null>(null);
  const [indexers] = useApi<Indexer[]>("/api/v1/indexer");
  const [hosts] = useApi<Host[]>("/api/v1/host");
  const [equipment] = useApi<Equipment[]>("/api/v1/equipment");
  const [tick, setTick] = useState(0);

  const enabled = useMemo(() => (indexers ?? []).filter((i) => i.enabled && i.available), [indexers]);
  const selectedIds = useMemo(() => {
    const raw = params.get("ix");
    return raw ? raw.split(",").map(Number).filter((n) => enabled.some((i) => i.id === n)) : enabled.map((i) => i.id);
  }, [params, enabled]);
  const open = params.get("open") ? Number(params.get("open")) : null;

  const setParam = useCallback((key: string, value: string | null) => {
    setParams((p) => {
      const next = new URLSearchParams(p);
      if (value === null || value === "") next.delete(key);
      else next.set(key, value);
      return next;
    }, { replace: key !== "open" });
    if (key !== "open") setPage(1);
  }, [setParams]);

  const qs = useMemo(() => {
    const p = new URLSearchParams();
    if (query) p.set("query", query);
    for (const k of KEYS) if (params.get(k) && !(k === "kitchen" && params.get(k) !== "hide")) p.set(k, params.get(k)!);
    if (params.get("ix")) p.set("indexerIds", selectedIds.join(","));
    p.set("page", String(page));
    p.set("pageSize", "50");
    return p.toString();
  }, [query, params, selectedIds, page]);

  useEffect(() => {
    let live = true;
    api<ComponentPage>(`/api/v1/component?${qs}`)
      .then((d) => live && (setData(d), setError("")))
      .catch((e: Error) => live && setError(e.message));
    return () => {
      live = false;
    };
  }, [qs, tick]);

  // A site search pulls more recipes into the library; their parts appear as they are read.
  useEffect(() => {
    if (!job || job.status !== "running") return;
    const timer = window.setTimeout(async () => {
      try {
        setJob(await api<SearchJob>(`/api/v1/search/${job.id}?pageSize=1`));
        setTick((t) => t + 1);
      } catch {
        setJob(null);
      }
    }, 1500);
    return () => window.clearTimeout(timer);
  }, [job]);

  const lookOnSites = async (q: string, sitePage = 1) => {
    if (!q) return;
    try {
      setJob(await api<SearchJob>("/api/v1/search", { method: "POST", json: { query: q, indexerIds: selectedIds, page: sitePage } }));
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Search failed");
    }
  };

  const submit = (e: FormEvent) => {
    e.preventDefault();
    const q = text.trim();
    setParam("q", q || null);
    void lookOnSites(q);
  };

  const running = job?.status === "running";
  const kitchen = params.get("kitchen") ?? "flag";
  const flag = kitchen !== "off";
  const sort = params.get("sort") ?? "relevance";
  const active = ["maxMinutes", "kind", "equipment", "ix"].some((k) => params.get(k)) || kitchen === "hide";
  const totalPages = data ? Math.max(1, Math.ceil(data.totalRecords / data.pageSize)) : 1;
  const chosenEq = (params.get("equipment") ?? "").split(",").filter(Boolean);

  return (
    <>
      <PageToolbar
        left={
          <ToolbarButton icon={faMagnifyingGlassPlus} label="Look on the Sites" disabled={!query || running} spinning={running}
                         title="Search the sites for more recipes with this in them" onClick={() => lookOnSites(query)} />
        }
        right={
          <>
            <ToolbarMenu icon={faSort} label="Sort" items={SORTS.map((s) => ({ ...s, selected: s.key === sort }))}
                         onSelect={(k) => setParam("sort", k === "relevance" ? null : k)} />
            <ToolbarButton icon={faFilter} label="Filter" active={active} onClick={toggleFilters} />
          </>
        }
      />
      <div className="page-body">
        <form className="search-hero" onSubmit={submit}>
          <span className="addon"><Icon icon={faMagnifyingGlass} /></span>
          <input value={text} onChange={(e) => setText(e.target.value)} placeholder="Find a part: ragù, pie dough, ganache, brown butter…"
                 aria-label="Search parts" />
          <button className="btn btn-primary" disabled={running}>Search</button>
        </form>
        <p className="muted small page-intro">
          The parts of recipes you could make on their own — the ragù in a lasagna, the dough in a pie — and whole recipes that
          are themselves a base. Searching also asks the sites for more recipes, and their parts are added as they are read.
        </p>
        {error && <Alert kind="danger">{error}</Alert>}

        <div className={`search-layout ${showFilters ? "" : "no-filters"}`}>
          <div className="filters-wrap">
            <div className="filters">
              <h4>
                Show
                {active && (
                  <button type="button" className="link-button small"
                          onClick={() => setParams((p) => { const n = new URLSearchParams(); if (p.get("q")) n.set("q", p.get("q")!); return n; },
                            { replace: true })}>
                    Clear all
                  </button>
                )}
              </h4>
              <div className="segmented" role="radiogroup" aria-label="Kind">
                {KINDS.map(([v, l]) => (
                  <button key={v} type="button" role="radio" aria-checked={(params.get("kind") ?? "") === v}
                          className={`btn ${(params.get("kind") ?? "") === v ? "on" : ""}`} onClick={() => setParam("kind", v || null)}>
                    {l}
                  </button>
                ))}
              </div>

              <h4>Time</h4>
              <label>
                <span className="flabel">Takes</span>
                <select value={params.get("maxMinutes") ?? ""} onChange={(e) => setParam("maxMinutes", e.target.value || null)}>
                  <option value="">Any</option>
                  {TIMES.map((t) => <option key={t} value={t}>{t < 60 ? `${t} min` : `${t / 60} hr${t > 60 ? "s" : ""}`} or less</option>)}
                </select>
              </label>
              <Checkbox checked={params.get("includeUnknownTime") === "true"} onChange={(v) => setParam("includeUnknownTime", v ? "true" : null)}>
                Include parts whose steps give no times
              </Checkbox>
              <div className="coverage">A part's time is the durations written in its steps, added up.</div>

              <h4>Equipment</h4>
              <span className="flabel">My kitchen</span>
              <div className="segmented" role="radiogroup" aria-label="My kitchen">
                {[["off", "Ignore"], ["flag", "Flag"], ["hide", "Hide"]].map(([v, l]) => (
                  <button key={v} type="button" role="radio" aria-checked={kitchen === v} className={`btn ${kitchen === v ? "on" : ""}`}
                          onClick={() => setParam("kitchen", v === "flag" ? null : v)}>
                    {l}
                  </button>
                ))}
              </div>
              <label>
                <span className="flabel">Must use</span>
                <select value="" onChange={(e) => e.target.value && setParam("equipment", [...chosenEq, e.target.value].join(","))}>
                  <option value="">Add equipment…</option>
                  {(equipment ?? []).filter((x) => !chosenEq.includes(x.id)).map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}
                </select>
              </label>
              {chosenEq.length > 0 && (
                <div className="labels">
                  {chosenEq.map((id) => (
                    <button key={id} type="button" className="label label-primary"
                            onClick={() => setParam("equipment", chosenEq.filter((x) => x !== id).join(",") || null)}>
                      {(equipment ?? []).find((x) => x.id === id)?.name ?? id} ×
                    </button>
                  ))}
                </div>
              )}

              <h4>Sites</h4>
              <div className="check-list">
                {enabled.map((i) => (
                  <Checkbox key={i.id} checked={selectedIds.includes(i.id)} onChange={() => {
                    const next = selectedIds.includes(i.id) ? selectedIds.filter((x) => x !== i.id) : [...selectedIds, i.id];
                    setParam("ix", next.length === enabled.length ? null : next.join(","));
                  }}>
                    {i.name}
                  </Checkbox>
                ))}
              </div>
            </div>
          </div>

          <section className="results">
            {job && (
              <div className="progress-list">
                {job.indexers.map((p) => {
                  const done = p.fetched + p.cached + p.notRecipe + p.failed + p.blocked;
                  return (
                    <div key={p.indexerId} className={`prog ${p.state}`} title={p.message}>
                      <span className="pname">{p.name}</span>
                      <span className="pstate">
                        {p.state === "done" ? `Done · ${plural(p.fetched + p.cached, "recipe")} read` : p.state === "fetching"
                          ? `Reading recipes ${done}/${p.candidates}` : p.state}
                      </span>
                      {p.candidates > 0 && <span className="bar"><span style={{ width: `${(100 * done) / p.candidates}%` }} /></span>}
                    </div>
                  );
                })}
              </div>
            )}
            {data && (
              <div className="result-head">
                <strong>{plural(data.totalRecords, "part")}</strong>
                {query && <> for “{query}”</>}
                {running && " so far"}
                <span className="muted"> · {plural(data.index.components, "part")} from {plural(data.index.recipes, "recipe")} in your library</span>
              </div>
            )}
            {data && data.totalRecords === 0 && !running && (
              <div className="empty-state">
                <h2>No parts{query ? ` called “${query}”` : ""} yet</h2>
                <p>
                  Parts come from recipes Ladlarr has read. {query ? "Look on the sites to read more recipes with this in them." :
                    "Search for something to read some recipes."}
                </p>
                {query && (
                  <div className="button-row">
                    <button type="button" className="btn btn-primary" onClick={() => lookOnSites(query)}>Look on the sites</button>
                  </div>
                )}
              </div>
            )}
            {data && data.records.length > 0 && (
              <div className="table-wrap">
                <table className="table component-table">
                  <thead>
                    <tr><th>Part</th><th>From</th><th>Time</th><th className="hide-mobile">Ingredients</th><th className="hide-mobile">Equipment</th><th /></tr>
                  </thead>
                  <tbody>
                    {data.records.map((c) => {
                      const sent = c.imports.find((i) => i.status !== "failed");
                      const lacking = flag && c.missingEquipment.length > 0;
                      return (
                        <tr key={c.id} className={`clickable ${lacking ? "row-danger" : ""}`} onClick={() => setParam("open", String(c.id))}>
                          <td>
                            <button type="button" className="link-button strong" onClick={(e) => { e.stopPropagation(); setParam("open", String(c.id)); }}>
                              {c.name}
                            </button>
                            {c.kind === "recipe" && <> <Label kind="info" outline>Whole recipe</Label></>}
                            {c.headings.length > 0 && c.headings[0].toLowerCase() !== c.name.toLowerCase() && (
                              <div className="muted small">{c.headings.join(" · ")}</div>
                            )}
                          </td>
                          <td>
                            {c.kind === "section" && <div>{c.recipe.title}</div>}
                            <span className="label label-default site-tag">{c.recipe.site.name}</span>
                          </td>
                          <td className="nowrap"><ComponentTime part={c} /></td>
                          <td className="nowrap hide-mobile">
                            {c.ingredientCount > 0 ? plural(c.ingredientCount, "item") : <span className="muted">—</span>}
                            {c.ingredientsSource === "detected" && <div className="muted small" title="Matched from the steps">detected</div>}
                          </td>
                          <td className="hide-mobile"><EquipmentLabels recipe={c} limit={3} /></td>
                          <td className="cell-actions">
                            {sent && <span className="label label-success" title={`In ${sent.hostName}`}><Icon icon={faCheck} /> {sent.hostName}</span>}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
            {data && data.totalRecords > 0 && (
              <>
                <TablePager page={page} totalPages={totalPages} totalRecords={data.totalRecords} onPage={setPage} />
                <Legend items={[
                  { kind: "success", label: "Sent to a recipe host" },
                  ...(flag ? [{ kind: "danger" as const, label: "Needs equipment you don't have" }] : []),
                ]} />
                <p className="muted small">≈ marks a time Ladlarr added up from the steps; times without it are the recipe's own.</p>
              </>
            )}
          </section>
        </div>
      </div>
      {open !== null && recipeOpen === null && (
        <ComponentModal componentId={open} hosts={(hosts ?? []).filter((h) => h.enabled)} onClose={() => setParam("open", null)}
                        onChanged={() => setTick((t) => t + 1)} onOpenRecipe={setRecipeOpen} />
      )}
      {recipeOpen !== null && (
        <RecipeModal recipeId={recipeOpen} hosts={(hosts ?? []).filter((h) => h.enabled)} onClose={() => setRecipeOpen(null)}
                     onChanged={() => setTick((t) => t + 1)} />
      )}
    </>
  );
}
