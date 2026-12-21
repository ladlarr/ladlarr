// Typed client for Ladlarr's REST API (the same API third-party tools use).

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

let onUnauthorized: () => void = () => {};
export function setUnauthorizedHandler(fn: () => void) {
  onUnauthorized = fn;
}

export async function api<T>(path: string, init: RequestInit & { json?: unknown } = {}): Promise<T> {
  const { json, ...rest } = init;
  const res = await fetch(path, {
    credentials: "same-origin",
    ...rest,
    headers: { Accept: "application/json", ...(json !== undefined ? { "Content-Type": "application/json" } : {}), ...rest.headers },
    body: json !== undefined ? JSON.stringify(json) : rest.body,
  });
  const text = await res.text();
  let data: unknown = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = null;
  }
  if (!res.ok) {
    if (res.status === 401 && !path.startsWith("/api/v1/auth/")) onUnauthorized();
    const message = (data as { message?: string } | null)?.message ?? `Request failed (${res.status})`;
    throw new ApiError(res.status, message);
  }
  return data as T;
}

// ------------------------------------------------------------------ types

export interface AuthStatus {
  method: "forms" | "external";
  setupRequired: boolean;
  authenticated: boolean;
  username: string | null;
}

export interface EquipmentUse {
  name: string;
  equipmentId: string | null;
  source: "listed" | "detected";
  optional: boolean;
  altGroup: number | null;
  evidence: string | null;
  owned: boolean | null;
}

export interface ImportState {
  hostId: number;
  hostName: string;
  status: "sent" | "linked" | "failed";
  remoteUrl: string | null;
  error: string | null;
  updatedAt: string;
}

export interface Recipe {
  id: number;
  url: string;
  title: string;
  description: string | null;
  author: string | null;
  imageUrl: string | null;
  site: { indexerId: number | null; name: string };
  prepMinutes: number | null;
  cookMinutes: number | null;
  totalMinutes: number | null;
  timeText: Partial<Record<"prep" | "cook" | "total", string>>;
  yieldText: string | null;
  servings: number | null;
  cuisine: string[];
  category: string[];
  diet: string[];
  rating: number | null;
  ratingCount: number | null;
  extras: Record<string, unknown>;
  publishedAt: string | null;
  paywalled: boolean;
  source: "jsonld" | "scraper";
  fetchedAt: string;
  equipment: EquipmentUse[];
  missingEquipment: string[];
  imports: ImportState[];
  siteFields: { supported: string[]; partial: string[] };
  // detail only
  keywords?: string[];
  nutrition?: Record<string, string> | null;
  ingredients?: string[];
  instructions?: { text: string; section: string | null }[];
  components?: RecipeComponent[];
  ingredientGroups?: { name: string | null; items: string[] }[] | null;
}

export interface Paged<T> {
  page: number;
  pageSize: number;
  totalRecords: number;
  records: T[];
}

export interface IndexerProgress {
  indexerId: number;
  name: string;
  state: "queued" | "syncing" | "searching" | "fetching" | "done" | "error" | "blocked";
  candidates: number;
  fetched: number;
  cached: number;
  notRecipe: number;
  failed: number;
  blocked: number;
  message: string;
}

export interface SearchJob extends Paged<Recipe> {
  id: string;
  query: string;
  status: "running" | "completed";
  found: number;
  indexers: IndexerProgress[];
  /** Recipes a site returned whose own text never mentions the search. */
  hiddenSiteResults: { site: string; count: number }[];
}

export interface IndexerField {
  key: string;
  label: string;
  coverage: "most" | "some";
}

export interface Indexer {
  id: number;
  definition: string;
  name: string;
  enabled: boolean;
  available: boolean;
  description?: string;
  baseUrl?: string;
  rateLimitSeconds: number | null;
  defaultRateLimitSeconds?: number;
  effectiveRateLimitSeconds?: number;
  searchStrategy?: "wordpress" | "catalog";
  catalog?: boolean;
  catalogLinks: number;
  recipesStored: number;
  lastSyncAt: string | null;
  lastError: string | null;
  fields?: IndexerField[];
  notes?: string;
}

export interface HostField {
  name: string;
  label: string;
  type: "url" | "text" | "password" | "tags" | "bool";
  required: boolean;
  default: unknown;
  help: string;
}

export interface HostSchema {
  kind: string;
  name: string;
  capabilities: string[];
  fields: HostField[];
}

export interface Host {
  id: number;
  kind: string;
  kindName: string;
  name: string;
  enabled: boolean;
  settings: Record<string, unknown>;
}

export interface Equipment {
  id: string;
  name: string;
  kind: "appliance" | "cookware" | "bakeware" | "tool";
  basic: boolean;
  owned: boolean;
  recipes: number;
}

export interface HistoryRecord {
  id: number;
  date: string;
  eventType: string;
  level: "info" | "warning" | "error";
  message: string;
  recipeId: number | null;
  recipeTitle: string | null;
  recipeUrl: string | null;
  indexerName: string | null;
  hostName: string | null;
  data: Record<string, unknown>;
}

export interface Health {
  source: string;
  type: "ok" | "warning" | "error";
  message: string;
}

export interface Facets {
  cuisine: { value: string; count: number }[];
  category: { value: string; count: number }[];
  diet: { value: string; count: number }[];
}

export interface TimeHint {
  verb: string | null;
  text: string;
  /** What this adds to the estimate; null when not counted (storage time). */
  minutes: number | null;
}

/** A part of a recipe you could make on its own, or a whole recipe that is a base. */
export interface RecipeComponent {
  id: number;
  key: string;
  name: string;
  kind: "section" | "recipe";
  headings: string[];
  recipe: { id: number; title: string; url: string; imageUrl: string | null; site: { indexerId: number | null; name: string } };
  estMinutes: number | null;
  timeSource: "site" | "estimated" | null;
  times: TimeHint[];
  ingredientsSource: "site" | "detected" | "none";
  ingredientCount: number;
  stepCount: number;
  equipment: EquipmentUse[];
  missingEquipment: string[];
  imports: ImportState[];
  // detail only
  ingredients?: string[];
  steps?: string[];
}

export interface ComponentPage extends Paged<RecipeComponent> {
  index: { components: number; recipes: number; wholeRecipes: number };
}
