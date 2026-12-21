import { faArrowsRotate, faFilter, faMagnifyingGlass, faSort } from "@fortawesome/free-solid-svg-icons";
import { FormEvent, useCallback, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { Equipment, Facets, Host, Indexer, Paged, Recipe } from "../api";
import Filters, { FILTER_KEYS, FilterValues, filtersActive } from "../components/Filters";
import RecipeCard, { RecipeLegend } from "../components/RecipeCard";
import RecipeModal from "../components/RecipeModal";
import { Icon, PageToolbar, TablePager, ToolbarButton, ToolbarMenu } from "../components/ui";
import { SORTS, useApi, useFilterPanel } from "../hooks";
import { plural } from "../format";
import { filterQuery } from "./Search";

/** Every recipe Ladlarr has read, filtered locally; no site is contacted. */
export default function LibraryPage() {
  const [params, setParams] = useSearchParams();
  const [text, setText] = useState(params.get("q") ?? "");
  const [page, setPage] = useState(1);
  const [open, setOpen] = useState<number | null>(null);
  const [showFilters, toggleFilters] = useFilterPanel();
  const [indexers] = useApi<Indexer[]>("/api/v1/indexer");
  const [hosts] = useApi<Host[]>("/api/v1/host");
  const [equipment] = useApi<Equipment[]>("/api/v1/equipment");
  const [facets] = useApi<Facets>("/api/v1/recipe/facets");
  const values: FilterValues = useMemo(() => {
    const v: FilterValues = {};
    for (const k of FILTER_KEYS) if (params.get(k)) v[k] = params.get(k)!;
    return v;
  }, [params]);
  const q = params.get("q") ?? "";
  const [data, reload] = useApi<Paged<Recipe>>(`/api/v1/recipe?${filterQuery(values, { query: q, page, pageSize: 24 })}`);

  const set = useCallback((key: string, value: string | null) => {
    setParams((p) => {
      const next = new URLSearchParams(p);
      if (value) next.set(key, value);
      else next.delete(key);
      return next;
    }, { replace: true });
    setPage(1);
  }, [setParams]);

  const submit = (e: FormEvent) => {
    e.preventDefault();
    set("q", text.trim() || null);
  };
  const totalPages = data ? Math.max(1, Math.ceil(data.totalRecords / data.pageSize)) : 1;
  const usable = (indexers ?? []).filter((i) => i.available);
  const flag = (values.kitchen ?? "flag") !== "off";
  const sort = values.sort ?? "relevance";
  const sorts = SORTS.map((s) => (s.key === "relevance" ? { ...s, label: "Recently read" } : s));

  return (
    <>
      <PageToolbar
        left={<ToolbarButton icon={faArrowsRotate} label="Refresh" onClick={reload} />}
        right={
          <>
            <ToolbarMenu icon={faSort} label="Sort" items={sorts.map((s) => ({ ...s, selected: s.key === sort }))}
                         onSelect={(k) => set("sort", k === "relevance" ? null : k)} />
            <ToolbarButton icon={faFilter} label="Filter" active={filtersActive(values)} onClick={toggleFilters} />
          </>
        }
      />
      <div className="page-body">
        <form className="search-hero" onSubmit={submit}>
          <span className="addon"><Icon icon={faMagnifyingGlass} /></span>
          <input value={text} onChange={(e) => setText(e.target.value)} placeholder="Filter the recipes Ladlarr has already read…"
                 aria-label="Filter library" />
          <button className="btn btn-primary">Filter</button>
        </form>
        <p className="muted">{data ? plural(data.totalRecords, "recipe") : "…"} in the library. Nothing here contacts a site.</p>
        <div className={`search-layout ${showFilters ? "" : "no-filters"}`}>
          <div className="filters-wrap">
            <Filters indexers={usable} equipment={equipment ?? []} facets={facets} values={values} set={set}
                     reset={() => setParams(q ? { q } : {}, { replace: true })} />
          </div>
          <section className="results">
            {data && data.totalRecords === 0 && (
              <div className="empty-state">
                <h2>{q || filtersActive(values) ? "No recipes match" : "The library is empty"}</h2>
                <p>Every recipe a search reads is kept here.</p>
                <div className="button-row"><Link className="btn btn-primary" to="/search">Search the sites</Link></div>
              </div>
            )}
            <div className="poster-grid">
              {(data?.records ?? []).map((r) => <RecipeCard key={r.id} recipe={r} onOpen={() => setOpen(r.id)} flag={flag} />)}
            </div>
            {data && data.totalRecords > 0 && (
              <>
                <TablePager page={page} totalPages={totalPages} totalRecords={data.totalRecords} onPage={setPage} />
                <RecipeLegend flag={flag} />
              </>
            )}
          </section>
        </div>
      </div>
      {open !== null && (
        <RecipeModal recipeId={open} hosts={(hosts ?? []).filter((h) => h.enabled)} onClose={() => setOpen(null)} onChanged={reload} />
      )}
    </>
  );
}
