import { faArrowUpRightFromSquare, faBookOpen, faCheck, faPaperPlane, faRotate, faUtensils } from "@fortawesome/free-solid-svg-icons";
import { useEffect, useState } from "react";
import { api, ApiError, Host, ImportState, RecipeComponent } from "../api";
import { useToast } from "../App";
import { minutes } from "../format";
import { Alert, Icon, Label, Modal } from "./ui";

export function ComponentTime({ part }: { part: RecipeComponent }) {
  if (part.estMinutes === null) {
    return <span className="time unknown" title="No durations are written in these steps">No times given</span>;
  }
  return (
    <span className="time" title={part.timeSource === "site" ? "The recipe's published total time"
      : "The durations written in these steps, added up by Ladlarr"}>
      {part.timeSource === "estimated" ? "≈ " : ""}{minutes(part.estMinutes)}
    </span>
  );
}

export function TimeHints({ part }: { part: RecipeComponent }) {
  if (part.times.length === 0) return null;
  return (
    <div className="labels time-hints">
      {part.times.map((t, n) => (
        <span key={n} className={`label outline ${t.minutes ? "label-default" : "label-default dashed"}`}
              title={t.minutes ? "Counted in the estimate" : "Not counted: storage or an upper limit"}>
          {t.verb ? `${t.verb} ` : ""}{t.text}
        </span>
      ))}
    </div>
  );
}

const SOURCE_LABEL = {
  site: { text: "from the site's ingredient list", kind: "info" as const },
  detected: { text: "matched from the steps", kind: "default" as const },
  none: { text: "not matched", kind: "default" as const },
};

export default function ComponentModal({ componentId, hosts, onClose, onChanged, onOpenRecipe }: {
  componentId: number;
  hosts: Host[];
  onClose: () => void;
  onChanged: () => void;
  onOpenRecipe: (recipeId: number) => void;
}) {
  const [part, setPart] = useState<RecipeComponent | null>(null);
  const [error, setError] = useState("");
  const [sending, setSending] = useState<number | null>(null);
  const toast = useToast();

  useEffect(() => {
    setPart(null);
    api<RecipeComponent>(`/api/v1/component/${componentId}`).then(setPart).catch((e: Error) => setError(e.message));
  }, [componentId]);

  const send = async (host: Host) => {
    setSending(host.id);
    try {
      const res = await api<ImportState & { created: boolean }>(`/api/v1/component/${componentId}/send`,
        { method: "POST", json: { hostId: host.id } });
      toast(res.status === "linked" ? `Already in ${host.name}, so Ladlarr linked to it`
        : res.created ? `Sent to ${host.name} as its own recipe` : `Already sent to ${host.name}`);
      onChanged();
    } catch (e) {
      toast(e instanceof ApiError ? e.message : "Send failed", "error");
    } finally {
      setPart(await api<RecipeComponent>(`/api/v1/component/${componentId}`).catch(() => part));
      setSending(null);
    }
  };

  const whole = part?.kind === "recipe";
  const footer = part && (
    <>
      {hosts.map((h) => {
        const done = part.imports.find((i) => i.hostId === h.id);
        if (done && done.status !== "failed") {
          return (
            <a key={h.id} className="btn btn-success" href={done.remoteUrl ?? "#"} target="_blank" rel="noreferrer">
              <Icon icon={faCheck} /> {done.status === "linked" ? "Already in" : "In"} {h.name}
            </a>
          );
        }
        return (
          <button key={h.id} type="button" className="btn btn-primary" disabled={sending !== null || !h.enabled} onClick={() => send(h)}
                  title={whole ? "Sends the whole recipe" : `Creates "${part.name} (from ${part.recipe.title})" in ${h.name}`}>
            <Icon icon={sending === h.id || done ? faRotate : faPaperPlane} spin={sending === h.id} />
            {sending === h.id ? "Sending…" : done ? `Retry ${h.name}` : `Send ${whole ? "recipe" : "part"} to ${h.name}`}
          </button>
        );
      })}
      <button type="button" className="btn" onClick={onClose}>Close</button>
    </>
  );

  return (
    <Modal size="large" title={part ? part.name : "Part"} onClose={onClose} footer={footer ?? undefined}
           footerLeft={part && (
             <>
               {!whole && (
                 <button type="button" className="btn" onClick={() => onOpenRecipe(part.recipe.id)}>
                   <Icon icon={faBookOpen} /> Full recipe
                 </button>
               )}
               <a className="btn" href={part.recipe.url} target="_blank" rel="noreferrer">
                 <Icon icon={faArrowUpRightFromSquare} /> Open on {part.recipe.site.name}
               </a>
             </>
           )}>
      {error && <Alert kind="danger">{error}</Alert>}
      {!part && !error && <div className="muted">Loading…</div>}
      {part && (
        <div className="recipe-detail component-detail">
          <div>
            {part.recipe.imageUrl
              ? <img className="hero" src={part.recipe.imageUrl} alt="" referrerPolicy="no-referrer" />
              : <div className="poster"><div className="noimg"><Icon icon={faUtensils} /></div></div>}
            <dl className="info-list">
              <dt>{whole ? "Recipe" : "Part of"}</dt>
              <dd>{whole ? "A whole recipe that is a base" : part.recipe.title}</dd>
              <dt>Site</dt>
              <dd>{part.recipe.site.name}</dd>
              <dt>Time</dt>
              <dd>
                {part.estMinutes === null ? <span className="unknown">No durations in these steps</span> : minutes(part.estMinutes)}
                {part.timeSource && (
                  <div className="note">
                    {part.timeSource === "site" ? "The recipe's published total time."
                      : "Estimated: the durations written in these steps, added up. Hands-on time is not included."}
                  </div>
                )}
              </dd>
              {part.headings.length > 0 && (
                <>
                  <dt>{part.headings.length > 1 ? "Sections" : "Section"}</dt>
                  <dd>{part.headings.join(" · ")}</dd>
                </>
              )}
            </dl>
          </div>

          <div>
            {part.times.length > 0 && (
              <>
                <h3 className="section-title">Times in the steps</h3>
                <TimeHints part={part} />
              </>
            )}
            {hosts.length === 0 && <Alert kind="info">Add a recipe host under Settings → Recipe Hosts to send parts.</Alert>}
            {part.imports.filter((i) => i.status === "failed").map((i) => (
              <Alert key={i.hostId} kind="danger">Last send to {i.hostName} failed: {i.error}</Alert>
            ))}

            <h3 className="section-title">
              Ingredients{" "}
              <Label kind={SOURCE_LABEL[part.ingredientsSource].kind} outline>{SOURCE_LABEL[part.ingredientsSource].text}</Label>
            </h3>
            {part.ingredientsSource === "detected" && (
              <Alert kind="info">
                {part.recipe.site.name} lists one set of ingredients for the whole recipe, so these are the lines this part's steps
                mention. Quantities are the recipe's: a line it divides between parts is shown whole.
              </Alert>
            )}
            {(part.ingredients?.length ?? 0) > 0
              ? <ul className="ingredients">{part.ingredients!.map((i, n) => <li key={n}>{i}</li>)}</ul>
              : <p className="muted">Ladlarr could not tell which ingredients this part uses; see the full recipe.</p>}

            <h3 className="section-title">Method</h3>
            <ol className="steps">{(part.steps ?? []).map((t, n) => <li key={n}>{t}</li>)}</ol>

            {part.equipment.length > 0 && (
              <>
                <h3 className="section-title">Equipment</h3>
                <div className="labels">
                  {part.equipment.map((e) => {
                    const lacking = part.missingEquipment.includes(e.name);
                    return (
                      <span key={e.name} className={`label outline ${lacking ? "label-danger" : "label-default dashed"}`}
                            title={`${e.evidence ? `“${e.evidence}”` : ""}${lacking ? "\nNot in your kitchen" : ""}`}>
                        {e.name}{e.optional && " (optional)"}
                      </span>
                    );
                  })}
                </div>
              </>
            )}
          </div>
        </div>
      )}
    </Modal>
  );
}
