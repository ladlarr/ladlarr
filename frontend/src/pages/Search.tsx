import { faClock, faFilter, faMagnifyingGlass, faMagnifyingGlassPlus, faSort } from "@fortawesome/free-solid-svg-icons";
import { FormEvent, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { api, ApiError, Equipment, Facets, Host, Indexer, SearchJob } from "../api";
import { useHealth } from "../App";
import Filters, { FILTER_KEYS, FilterValues, filtersActive } from "../components/Filters";
import RecipeCard, { RecipeLegend } from "../components/RecipeCard";
import RecipeModal from "../components/RecipeModal";
import { Alert, Icon, PageToolbar, TablePager, ToolbarButton, ToolbarMenu, ToolbarSeparator } from "../components/ui";
import { SORTS, useApi, useFilterPanel } from "../hooks";
import { plural } from "../format";

const STATE_LABEL: Record<string, string> = {
  queued: "Waiting", syncing: "Reading sitemap", searching: "Searching", fetching: "Reading recipes", done: "Done",
  error: "Error", blocked: "Blocked by robots.txt",
};

export function filterQuery(values: FilterValues, extra: Record<string, string | number | undefined> = {}): string {
  const p = new URLSearchParams();
  for (const k of FILTER_KEYS) {
    if (!values[k]) continue;
    if (k === "kitchen" && values[k] !== "hide") continue; // flag/off are display-only
    p.set(k, values[k]);
  }
  for (const [k, v] of Object.entries(extra)) if (v !== undefined && v !== "") p.set(k, String(v));
  return p.toString();
}

export default function SearchPage() {
  const [params, setParams] = useSearchParams();
  const query = params.get("q") ?? "";
  const [text, setText] = useState(query);
  const [job, setJob] = useState<SearchJob | null>(null);
  const [jobId, setJobId] = useState<string | null>(null);
  const [error, setError] = useState("");
  const [open, setOpen] = useState<number | null>(null);
  const [page, setPage] = useState(1);
  const [sitePage, setSitePage] = useState(1);
  const [showFilters, toggleFilters] = useFilterPanel();
  const [indexers] = useApi<Indexer[]>("/api/v1/indexer");
  const [hosts] = useApi<Host[]>("/api/v1/host");
  const [equipment] = useApi<Equipment[]>("/api/v1/equipment");
  const { health } = useHealth();
  const started = useRef<string | null>(null);

  const enabled = useMemo(() => (indexers ?? []).filter((i) => i.enabled && i.available), [indexers]);
  const selectedIds = useMemo(() => {
    const raw = params.get("ix");
    return raw ? raw.split(",").map(Number).filter((n) => enabled.some((i) => i.id === n)) : enabled.map((i) => i.id);
  }, [params, enabled]);
  const selected = enabled.filter((i) => selectedIds.includes(i.id));
  const values: FilterValues = useMemo(() => {
    const v: FilterValues = {};
    for (const k of FILTER_KEYS) if (params.get(k)) v[k] = params.get(k)!;
    return v;
  }, [params]);
  const [facets] = useApi<Facets>(selectedIds.length ? `/api/v1/recipe/facets?indexerIds=${selectedIds.join(",")}` : null);

  const setParam = useCallback((key: string, value: string | null) => {
    setParams((p) => {
      const next = new URLSearchParams(p);
      if (value === null || value === "") next.delete(key);
      else next.set(key, value);
      return next;
    }, { replace: true });
    setPage(1);
  }, [setParams]);

  const start = useCallback(async (q: string, ids: number[], pageOnSites = 1) => {
    setError("");
    try {
      const created = await api<SearchJob>("/api/v1/search", { method: "POST", json: { query: q, indexerIds: ids, page: pageOnSites } });
      setJobId(created.id);
      setSitePage(pageOnSites);
      setPage(1);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Search failed");
    }
  }, []);

  // A search in the URL (a shared link, the header search, a reload) starts itself.
  useEffect(() => {
    if (!indexers || !query || started.current === query) return;
    started.current = query;
    setText(query);
    void start(query, selectedIds);
  }, [indexers, query, selectedIds, start]);

  // Poll the job while it runs; re-run the filters whenever they change.
  const fq = filterQuery(values, { page, pageSize: 24 });
  useEffect(() => {
    if (!jobId) return;
    let live = true;
    let timer: number | undefined;
    const tick = async () => {
      try {
        const next = await api<SearchJob>(`/api/v1/search/${jobId}?${fq}`);
        if (!live) return;
        setJob(next);
        if (next.status === "running") timer = window.setTimeout(tick, 1000);
      } catch (e) {
        if (live) setError(e instanceof ApiError ? e.message : "Lost the search");
      }
    };
    void tick();
    return () => {
      live = false;
      window.clearTimeout(timer);
    };
  }, [jobId, fq]);

  const refresh = () => jobId && api<SearchJob>(`/api/v1/search/${jobId}?${fq}`).then(setJob).catch(() => {});

  const submit = (e: FormEvent) => {
    e.preventDefault();
    started.current = text.trim();
    setParam("q", text.trim() || null);
    void start(text.trim(), selectedIds);
  };
  const newest = () => {
    started.current = "";
    setText("");
    setParam("q", null);
    void start("", selectedIds);
  };

  const toggleIndexer = (id: number) => {
    const next = selectedIds.includes(id) ? selectedIds.filter((x) => x !== id) : [...selectedIds, id];
    setParam("ix", next.length === enabled.length ? null : next.join(","));
  };

  const resetFilters = () =>
    setParams((p) => {
      const next = new URLSearchParams();
      for (const k of ["q", "ix", "sort", "kitchen"]) if (p.get(k)) next.set(k, p.get(k)!);
      return next;
    }, { replace: true });

  const running = job?.status === "running";
  const totalPages = job ? Math.max(1, Math.ceil(job.totalRecords / job.pageSize)) : 1;
  const flag = (values.kitchen ?? "flag") !== "off";
  const problems = (health ?? []).filter((h) => h.type !== "ok");
  const sort = values.sort ?? "relevance";

  return (
    <>
      <PageToolbar
        left={
          <>
            <ToolbarButton icon={faMagnifyingGlassPlus} label="More Results" disabled={!job || running}
                           title="Ask the sites for the next page of results"
                           onClick={() => job && start(job.query, selectedIds, sitePage + 1)} />
            <ToolbarSeparator />
            <ToolbarButton icon={faClock} label="Newest Recipes" onClick={newest} />
          </>
        }
        right={
          <>
            <ToolbarMenu icon={faSort} label="Sort" items={SORTS.map((s) => ({ ...s, selected: s.key === sort }))}
                         onSelect={(k) => setParam("sort", k === "relevance" ? null : k)} />
            <ToolbarButton icon={faFilter} label="Filter" active={filtersActive(values)} onClick={toggleFilters}
                           title={showFilters ? "Hide filters" : "Show filters"} />
          </>
        }
      />
      <div className="page-body">
        <form className="search-hero" onSubmit={submit}>
          <span className="addon"><Icon icon={faMagnifyingGlass} /></span>
          <input value={text} onChange={(e) => setText(e.target.value)} placeholder="Search recipes: chicken thighs, miso, sourdough…"
                 aria-label="Search recipes" />
          <button className="btn btn-primary" disabled={running && job?.query === text.trim()}>Search</button>
        </form>
        <div className="site-picks">
          <span className="picks-label">Sites</span>
          {enabled.map((i) => (
            <button key={i.id} type="button" className={`site-pick ${selectedIds.includes(i.id) ? "on" : ""}`}
                    aria-pressed={selectedIds.includes(i.id)} onClick={() => toggleIndexer(i.id)} title={i.description}>
              {i.name}
            </button>
          ))}
        </div>

        {problems.map((h, n) => (
          <Alert key={n} kind={h.type === "error" ? "danger" : "warning"}><strong>{h.source}:</strong> {h.message}</Alert>
        ))}
        {error && <Alert kind="danger">{error}</Alert>}

        <div className={`search-layout ${showFilters ? "" : "no-filters"}`}>
          <div className="filters-wrap">
            <Filters indexers={selected} equipment={equipment ?? []} facets={facets} values={values} set={setParam} reset={resetFilters} />
          </div>
          <section className="results">
            {!jobId && (
              <div className="empty-state">
                <h2>Find a recipe</h2>
                <p>
                  Ladlarr searches {enabled.map((i) => i.name).join(", ") || "your indexers"} and reads each recipe's published data:
                  times, equipment, yield, cuisine and more. Filter by how long it takes or what it needs, then send it to your recipe
                  manager.
                </p>
                <p>Searches read sites slowly on purpose (one page every couple of seconds per site), and every recipe read is kept, so
                  the second search is instant.</p>
                <div className="button-row">
                  <button type="button" className="btn btn-primary" onClick={newest}>Show the newest recipes</button>
                </div>
              </div>
            )}
            {job && (
              <>
                <div className="progress-list">
                  {job.indexers.map((p) => {
                    const done = p.fetched + p.cached + p.notRecipe + p.failed + p.blocked;
                    return (
                      <div key={p.indexerId} className={`prog ${p.state}`} title={p.message}>
                        <span className="pname">{p.name}</span>
                        <span className="pstate">
                          {STATE_LABEL[p.state]}
                          {p.state === "fetching" && ` ${done}/${p.candidates}`}
                          {p.state === "done" && ` · ${plural(p.fetched + p.cached, "recipe")}${p.cached ? ` (${p.cached} already known)` : ""}`}
                          {p.blocked > 0 && ` · ${p.blocked} disallowed`}
                          {p.failed > 0 && ` · ${p.failed} failed`}
                        </span>
                        {p.candidates > 0 && <span className="bar"><span style={{ width: `${(100 * done) / p.candidates}%` }} /></span>}
                      </div>
                    );
                  })}
                </div>
                <div className="result-head">
                  <strong>{plural(job.totalRecords, "recipe")}</strong>
                  {running && " so far"}
                  {job.query && <> for “{job.query}”</>}
                  {job.hiddenSiteResults?.length > 0 && (
                    <span className="hidden-note"
                          title="Site searches match the whole page, including comments and links to other posts. These recipes never mention your search themselves.">
                      {" · "}
                      {job.hiddenSiteResults.map((h) => `${plural(h.count, "result")} from ${h.site}`).join(", ")} hidden: the
                      recipe itself doesn’t mention “{job.query}”
                    </span>
                  )}
                </div>
                {job.totalRecords === 0 && !running && (
                  <div className="empty-state">
                    <h2>Nothing matches{FILTER_KEYS.some((k) => values[k] && k !== "sort") ? " these filters" : ""}</h2>
                    <div className="button-row">
                      {values.maxTotal && !values.includeUnknownTime && (
                        <button type="button" className="btn" onClick={() => setParam("includeUnknownTime", "true")}>
                          Include recipes with no listed time
                        </button>
                      )}
                      {filtersActive(values) && <button type="button" className="btn" onClick={resetFilters}>Clear filters</button>}
                    </div>
                  </div>
                )}
                <div className="poster-grid">
                  {job.records.map((r) => <RecipeCard key={r.id} recipe={r} onOpen={() => setOpen(r.id)} flag={flag} />)}
                  {running && job.records.length < 6 && Array.from({ length: 3 }).map((_, n) => <div key={`s${n}`} className="recipe-card skeleton" />)}
                </div>
                <TablePager page={page} totalPages={totalPages} totalRecords={job.totalRecords} onPage={setPage} />
                {!running && (
                  <div className="button-row" style={{ justifyContent: "center" }}>
                    <button type="button" className="btn" onClick={() => start(job.query, selectedIds, sitePage + 1)}>
                      <Icon icon={faMagnifyingGlassPlus} /> Look for more on the sites
                    </button>
                  </div>
                )}
                {job.records.length > 0 && <RecipeLegend flag={flag} />}
              </>
            )}
          </section>
        </div>
      </div>
      {open !== null && (
        <RecipeModal recipeId={open} hosts={(hosts ?? []).filter((h) => h.enabled)} onClose={() => setOpen(null)} onChanged={refresh} />
      )}
    </>
  );
}
