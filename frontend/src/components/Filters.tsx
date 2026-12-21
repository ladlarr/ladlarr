import { faXmark } from "@fortawesome/free-solid-svg-icons";
import { Equipment, Facets, Indexer } from "../api";
import { Checkbox, Icon } from "./ui";

export type FilterValues = Record<string, string>;
export const FILTER_KEYS = [
  "maxTotal", "maxPrep", "maxCook", "includeUnknownTime", "kitchen", "equipment", "excludeEquipment", "cuisine",
  "category", "diet", "minRating", "minServings", "hideSent", "hidePaywalled", "sort",
];

/** True when any filter (not the sort, not the kitchen display mode) is set. */
export const filtersActive = (values: FilterValues) => FILTER_KEYS.some((k) => k !== "sort" && k !== "kitchen" && values[k]);

const TIMES = [10, 15, 20, 30, 45, 60, 90, 120, 180];

/** Which selected sites publish a field, partly publish it, or never do. */
function coverage(indexers: Indexer[], key: string) {
  const most = indexers.filter((i) => i.fields?.some((f) => f.key === key && f.coverage === "most"));
  const some = indexers.filter((i) => i.fields?.some((f) => f.key === key && f.coverage === "some"));
  const none = indexers.filter((i) => !i.fields?.some((f) => f.key === key));
  return { available: most.length + some.length > 0, most, some, none };
}

function CoverageNote({ indexers, field }: { indexers: Indexer[]; field: string }) {
  const c = coverage(indexers, field);
  if (!c.available || (c.none.length === 0 && c.some.length === 0)) return null;
  return (
    <div className="coverage">
      {c.some.length > 0 && <div>Only some recipes on {c.some.map((i) => i.name).join(", ")}</div>}
      {c.none.length > 0 && <div>Not published by {c.none.map((i) => i.name).join(", ")}</div>}
    </div>
  );
}

function list(v: string | undefined): string[] {
  return v ? v.split(",").filter(Boolean) : [];
}

function MultiPick({ label, options, value, onChange, placeholder }: {
  label: string;
  options: { value: string; label: string; hint?: string }[];
  value: string[];
  onChange: (v: string[]) => void;
  placeholder: string;
}) {
  const remaining = options.filter((o) => !value.includes(o.value));
  return (
    <div className="multipick">
      <span className="flabel">{label}</span>
      {value.length > 0 && (
        <div className="labels">
          {value.map((v) => (
            <button key={v} type="button" className="label label-primary" onClick={() => onChange(value.filter((x) => x !== v))}
                    title="Remove">
              {options.find((o) => o.value === v)?.label ?? v} <Icon icon={faXmark} />
            </button>
          ))}
        </div>
      )}
      {remaining.length > 0 && (
        <select value="" onChange={(e) => e.target.value && onChange([...value, e.target.value])} aria-label={label}>
          <option value="">{placeholder}</option>
          {remaining.map((o) => (
            <option key={o.value} value={o.value}>
              {o.label}
              {o.hint ? ` (${o.hint})` : ""}
            </option>
          ))}
        </select>
      )}
    </div>
  );
}

export default function Filters({ indexers, equipment, facets, values, set, reset }: {
  indexers: Indexer[];
  equipment: Equipment[];
  facets: Facets | null;
  values: FilterValues;
  set: (key: string, value: string | null) => void;
  reset: () => void;
}) {
  const timeSelect = (key: string, field: string, label: string) => {
    if (!coverage(indexers, field).available) return null;
    return (
      <label key={key}>
        <span className="flabel">{label}</span>
        <select value={values[key] ?? ""} onChange={(e) => set(key, e.target.value || null)}>
          <option value="">Any</option>
          {TIMES.map((t) => (
            <option key={t} value={t}>
              {t < 60 ? `${t} min` : `${t / 60} hr${t > 60 ? "s" : ""}`} or less
            </option>
          ))}
        </select>
        <CoverageNote indexers={indexers} field={field} />
      </label>
    );
  };
  const anyTime = ["total_time", "prep_time", "cook_time"].some((f) => coverage(indexers, f).available);
  const eqOptions = equipment.map((e) => ({ value: e.id, label: e.name, hint: e.recipes ? `${e.recipes}` : undefined }));
  const facetOptions = (key: keyof Facets) => (facets?.[key] ?? []).map((f) => ({ value: f.value, label: f.value, hint: `${f.count}` }));
  const kitchen = values.kitchen ?? "flag";

  return (
    <div className="filters">
      <h4>
        Time
        {filtersActive(values) && <button type="button" className="link-button small" onClick={reset}>Clear all</button>}
      </h4>
      {!anyTime && <p className="muted small">None of the selected sites publish times.</p>}
      {timeSelect("maxTotal", "total_time", "Ready in")}
      {timeSelect("maxPrep", "prep_time", "Prep time")}
      {timeSelect("maxCook", "cook_time", "Cook time")}
      {anyTime && (
        <Checkbox checked={values.includeUnknownTime === "true"} onChange={(v) => set("includeUnknownTime", v ? "true" : null)}>
          Include recipes with no listed time
        </Checkbox>
      )}

      <h4>Equipment</h4>
      <span className="flabel">My kitchen</span>
      <div className="segmented" role="radiogroup" aria-label="My kitchen">
        {[["off", "Ignore"], ["flag", "Flag"], ["hide", "Hide"]].map(([v, l]) => (
          <button key={v} type="button" role="radio" aria-checked={kitchen === v} className={`btn ${kitchen === v ? "on" : ""}`}
                  onClick={() => set("kitchen", v === "flag" ? null : v)}>
            {l}
          </button>
        ))}
      </div>
      <div className="coverage">Recipes that need equipment you don't have.</div>
      <MultiPick label="Must use" options={eqOptions} value={list(values.equipment)} placeholder="Add equipment…"
                 onChange={(v) => set("equipment", v.join(",") || null)} />
      <MultiPick label="Must not need" options={eqOptions} value={list(values.excludeEquipment)} placeholder="Add equipment…"
                 onChange={(v) => set("excludeEquipment", v.join(",") || null)} />

      {(["cuisine", "category", "diet"] as const).some((k) => coverage(indexers, k).available) && (
        <>
          <h4>Kind of dish</h4>
          {(["cuisine", "category", "diet"] as const).map((k) =>
            coverage(indexers, k).available ? (
              <div key={k}>
                <MultiPick label={k === "diet" ? "Diet (all of)" : k[0].toUpperCase() + k.slice(1) + " (any of)"}
                           options={facetOptions(k)} value={list(values[k])} placeholder={facetOptions(k).length ? "Add…" : "Nothing indexed yet"}
                           onChange={(v) => set(k, v.join(",") || null)} />
                <CoverageNote indexers={indexers} field={k} />
              </div>
            ) : null,
          )}
        </>
      )}

      <h4>More</h4>
      {coverage(indexers, "rating").available && (
        <label>
          <span className="flabel">Rating</span>
          <select value={values.minRating ?? ""} onChange={(e) => set("minRating", e.target.value || null)}>
            <option value="">Any</option>
            {["3.5", "4", "4.5", "4.8"].map((r) => <option key={r} value={r}>★ {r} and up</option>)}
          </select>
          <CoverageNote indexers={indexers} field="rating" />
        </label>
      )}
      {coverage(indexers, "yield").available && (
        <label>
          <span className="flabel">Serves at least</span>
          <select value={values.minServings ?? ""} onChange={(e) => set("minServings", e.target.value || null)}>
            <option value="">Any</option>
            {[2, 4, 6, 8, 12].map((s) => <option key={s} value={s}>{s}</option>)}
          </select>
        </label>
      )}
      <Checkbox checked={values.hideSent === "true"} onChange={(v) => set("hideSent", v ? "true" : null)}>
        Hide recipes already sent
      </Checkbox>
      <Checkbox checked={values.hidePaywalled === "true"} onChange={(v) => set("hidePaywalled", v ? "true" : null)}>
        Hide subscription-only recipes
      </Checkbox>
    </div>
  );
}
