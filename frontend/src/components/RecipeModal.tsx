import { faArrowUpRightFromSquare, faCheck, faPaperPlane, faRotate, faUtensils } from "@fortawesome/free-solid-svg-icons";
import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api, ApiError, Host, ImportState, Recipe } from "../api";
import { useToast } from "../App";
import { FieldState, fieldState, minutes } from "../format";
import { Rating } from "./RecipeCard";
import { Alert, Icon, Label, Modal } from "./ui";

function Detail({ label, state, note }: { label: string; state: FieldState; note?: string }) {
  return (
    <>
      <dt>{label}</dt>
      <dd className={state.kind === "value" ? "" : "unknown"}>
        {state.kind === "value" ? state.text : state.kind === "missing" ? "Not listed" : "Site doesn't publish this"}
        {note && <div className="note">{note}</div>}
      </dd>
    </>
  );
}

export default function RecipeModal({ recipeId, hosts, onClose, onChanged }: {
  recipeId: number;
  hosts: Host[];
  onClose: () => void;
  onChanged: () => void;
}) {
  const [recipe, setRecipe] = useState<Recipe | null>(null);
  const [error, setError] = useState("");
  const [sending, setSending] = useState<number | null>(null);
  const toast = useToast();

  useEffect(() => {
    setRecipe(null);
    api<Recipe>(`/api/v1/recipe/${recipeId}`).then(setRecipe).catch((e: Error) => setError(e.message));
  }, [recipeId]);

  const send = async (host: Host) => {
    setSending(host.id);
    try {
      const res = await api<ImportState & { created: boolean }>(`/api/v1/recipe/${recipeId}/send`, { method: "POST", json: { hostId: host.id } });
      toast(
        res.status === "linked"
          ? `Already in ${host.name}, so Ladlarr linked to the existing recipe`
          : res.created ? `Sent to ${host.name}` : `Already sent to ${host.name}`,
      );
      setRecipe(await api<Recipe>(`/api/v1/recipe/${recipeId}`));
      onChanged();
    } catch (e) {
      toast(e instanceof ApiError ? e.message : "Send failed", "error");
      setRecipe(await api<Recipe>(`/api/v1/recipe/${recipeId}`));
    } finally {
      setSending(null);
    }
  };

  const f = recipe?.siteFields ?? { supported: [], partial: [] };
  const extras = recipe?.extras ?? {};
  const sections: { name: string | null; steps: string[] }[] = [];
  for (const step of recipe?.instructions ?? []) {
    const last = sections[sections.length - 1];
    if (last && last.name === step.section) last.steps.push(step.text);
    else sections.push({ name: step.section, steps: [step.text] });
  }

  const footer = recipe && (
    <>
      {hosts.map((h) => {
        const done = recipe.imports.find((i) => i.hostId === h.id);
        if (done && done.status !== "failed") {
          return (
            <a key={h.id} className="btn btn-success" href={done.remoteUrl ?? "#"} target="_blank" rel="noreferrer">
              <Icon icon={faCheck} /> {done.status === "linked" ? "Already in" : "In"} {h.name}
            </a>
          );
        }
        return (
          <button key={h.id} type="button" className="btn btn-primary" disabled={sending !== null || !h.enabled} onClick={() => send(h)}>
            <Icon icon={sending === h.id ? faRotate : done ? faRotate : faPaperPlane} spin={sending === h.id} />
            {sending === h.id ? "Sending…" : done ? `Retry ${h.name}` : `Send to ${h.name}`}
          </button>
        );
      })}
      <button type="button" className="btn" onClick={onClose}>Close</button>
    </>
  );

  return (
    <Modal size="extra-large" title={recipe?.title ?? "Recipe"} onClose={onClose} footer={footer ?? undefined}
           footerLeft={recipe && (
             <a className="btn" href={recipe.url} target="_blank" rel="noreferrer">
               <Icon icon={faArrowUpRightFromSquare} /> Open on {recipe.site.name}
             </a>
           )}>
      {error && <Alert kind="danger">{error}</Alert>}
      {!recipe && !error && <div className="muted">Loading…</div>}
      {recipe && (
        <div className="recipe-detail">
          <div>
            {recipe.imageUrl
              ? <img className="hero" src={recipe.imageUrl} alt="" referrerPolicy="no-referrer" />
              : <div className="poster"><div className="noimg"><Icon icon={faUtensils} /></div></div>}
            <dl className="info-list">
              <Detail label="Total time" state={fieldState(f, "total_time", minutes(recipe.totalMinutes))}
                      note={recipe.timeText.total ? `Listed as “${recipe.timeText.total}”, which time filters can't use` : undefined} />
              <Detail label="Prep time" state={fieldState(f, "prep_time", minutes(recipe.prepMinutes))}
                      note={recipe.timeText.prep ? `Listed as “${recipe.timeText.prep}”` : undefined} />
              <Detail label="Cook time" state={fieldState(f, "cook_time", recipe.cookMinutes === 0 ? "No cooking" : minutes(recipe.cookMinutes))}
                      note={recipe.timeText.cook ? `Listed as “${recipe.timeText.cook}”` : undefined} />
              <Detail label="Yield" state={fieldState(f, "yield", recipe.yieldText)} />
              <Detail label="Cuisine" state={fieldState(f, "cuisine", recipe.cuisine.join(", "))} />
              <Detail label="Category" state={fieldState(f, "category", recipe.category.join(", "))} />
              <Detail label="Diet" state={fieldState(f, "diet", recipe.diet.join(", "))} />
              {"difficulty" in extras && <Detail label="Difficulty" state={{ kind: "value", text: `${extras.difficulty} of 3` }} />}
              {Array.isArray(extras.allergens) && (
                <Detail label="Allergens" state={{ kind: "value", text: (extras.allergens as string[]).join(", ") }} />
              )}
              {Array.isArray(extras.tags) && <Detail label="Site tags" state={{ kind: "value", text: (extras.tags as string[]).join(", ") }} />}
            </dl>
          </div>

          <div>
            <div className="recipe-byline">
              {recipe.site.name}
              {recipe.author && recipe.author.toLowerCase() !== recipe.site.name.toLowerCase() && ` · ${recipe.author}`}
              <Rating recipe={recipe} />
            </div>
            {recipe.description && <p className="recipe-desc">{recipe.description}</p>}
            {hosts.length === 0 && <Alert kind="info">Add a recipe host under Settings → Recipe Hosts to send recipes.</Alert>}
            {recipe.imports.filter((i) => i.status === "failed").map((i) => (
              <Alert key={i.hostId} kind="danger">Last send to {i.hostName} failed: {i.error}</Alert>
            ))}
            {recipe.paywalled && (
              <Alert kind="warning">
                {recipe.site.name} marks this recipe as subscription-only, so Ladlarr keeps only its details and link, not its
                ingredients or method. Sending it creates a linked entry.
              </Alert>
            )}

            <h3 className="section-title">Equipment</h3>
            {recipe.equipment.length === 0 ? <p className="muted">None listed or detected.</p> : (
              <div className="table-wrap">
                <table className="table">
                  <tbody>
                    {recipe.equipment.map((e) => {
                      const lacking = recipe.missingEquipment.includes(e.name);
                      return (
                        <tr key={e.name}>
                          <td>
                            <strong className={lacking ? "text-danger" : ""}>{e.name}</strong>
                            {e.source === "detected" && e.evidence && <div className="evidence">“{e.evidence}”</div>}
                          </td>
                          <td className="cell-actions">
                            <Label kind={e.source === "listed" ? "info" : "default"}>{e.source}</Label>
                            {e.optional && <Label kind="default" outline>optional</Label>}
                            {e.altGroup !== null && <Label kind="default" outline>or an alternative</Label>}
                            {e.owned === true && <Label kind="success">you have it</Label>}
                            {lacking && <Label kind="danger">not in your kitchen</Label>}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}

            {(recipe.components?.length ?? 0) > 0 && (
              <>
                <h3 className="section-title">Components <span className="muted small">parts you could make on their own</span></h3>
                <div className="labels">
                  {recipe.components!.map((c) => (
                    <Link key={c.id} className="label label-primary outline" to={`/components?open=${c.id}`} onClick={onClose}>
                      {c.name}{c.estMinutes !== null && ` · ${c.timeSource === "estimated" ? "≈ " : ""}${minutes(c.estMinutes)}`}
                    </Link>
                  ))}
                </div>
              </>
            )}

            {(recipe.ingredients?.length ?? 0) > 0 && (
              <>
                <h3 className="section-title">Ingredients</h3>
                {recipe.ingredientGroups?.some((g) => g.name)
                  ? recipe.ingredientGroups.map((g, n) => (
                    <div key={n}>
                      {g.name && <div className="ingredient-group">{g.name}</div>}
                      <ul className="ingredients">{g.items.map((i, k) => <li key={k}>{i}</li>)}</ul>
                    </div>
                  ))
                  : <ul className="ingredients">{recipe.ingredients!.map((i, n) => <li key={n}>{i}</li>)}</ul>}
              </>
            )}
            {sections.length > 0 && (
              <>
                <h3 className="section-title">Method</h3>
                {sections.map((s, n) => (
                  <div key={n}>
                    {s.name && <div className="step-section">{s.name}</div>}
                    <ol className="steps">{s.steps.map((t, k) => <li key={k}>{t}</li>)}</ol>
                  </div>
                ))}
              </>
            )}
            {recipe.nutrition && (
              <>
                <h3 className="section-title">Nutrition <span className="muted small">as listed by the site</span></h3>
                <dl className="nutrition">
                  {Object.entries(recipe.nutrition).filter(([k]) => k !== "servingSize" || recipe.nutrition![k]).map(([k, v]) => (
                    <div key={k}><dt>{k.replace(/Content$/, "").replace(/([A-Z])/g, " $1").toLowerCase()}</dt><dd>{v}</dd></div>
                  ))}
                </dl>
              </>
            )}
            <p className="read-from">
              Read from the site's {recipe.source === "jsonld" ? "schema.org recipe data" : "page by the fallback scraper"} on{" "}
              {new Date(recipe.fetchedAt).toLocaleDateString()}.
            </p>
          </div>
        </div>
      )}
    </Modal>
  );
}
