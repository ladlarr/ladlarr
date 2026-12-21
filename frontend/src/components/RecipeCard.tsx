import { faStar, faUtensils } from "@fortawesome/free-solid-svg-icons";
import { Recipe } from "../api";
import { minutes, yieldLabel } from "../format";
import { Icon, Kind, Label, Legend } from "./ui";

export function TimeBadge({ recipe }: { recipe: Recipe }) {
  if (recipe.totalMinutes !== null) return <span className="time">{minutes(recipe.totalMinutes)}</span>;
  if (recipe.timeText.total) return <span className="time unknown" title={`Listed as “${recipe.timeText.total}”`}>Time: see notes</span>;
  const { supported, partial } = recipe.siteFields;
  const siteHasIt = supported.includes("total_time") || partial.includes("total_time");
  return (
    <span className="time unknown" title={siteHasIt ? "This recipe does not list a total time" : `${recipe.site.name} does not publish total times`}>
      {siteHasIt ? "Time not listed" : "No time from site"}
    </span>
  );
}

export function Rating({ recipe }: { recipe: Recipe }) {
  if (recipe.rating === null) return null;
  return (
    <span className="rating" title={`${recipe.rating.toFixed(2)} from ${recipe.ratingCount ?? "?"} ratings`}>
      <Icon icon={faStar} /> {recipe.rating.toFixed(1)}
      {recipe.ratingCount !== null && <span className="muted"> ({recipe.ratingCount})</span>}
    </span>
  );
}

export function EquipmentLabels({ recipe, limit = 5 }: { recipe: Pick<Recipe, "equipment" | "missingEquipment">; limit?: number }) {
  const missing = new Set(recipe.missingEquipment);
  const shown = recipe.equipment.filter((e) => e.equipmentId !== null || e.source === "listed");
  // What the kitchen lacks first, then listed, then detected.
  shown.sort((a, b) => Number(missing.has(b.name)) - Number(missing.has(a.name)) || a.source.localeCompare(b.source) * -1);
  const rest = shown.length - limit;
  if (shown.length === 0) return null;
  return (
    <div className="labels">
      {shown.slice(0, limit).map((e) => {
        const lacking = missing.has(e.name);
        return (
          <span key={e.name}
                className={`label outline ${lacking ? "label-danger" : e.source === "listed" ? "label-info" : "label-default dashed"}`}
                title={`${e.source === "listed" ? "Listed by the site" : "Detected in the recipe text"}${e.optional ? " (optional)" : ""}${
                  lacking ? " — not in your kitchen" : ""
                }${e.evidence && e.source === "detected" ? `\n“${e.evidence}”` : ""}`}>
            {e.name}{e.optional && " (optional)"}
          </span>
        );
      })}
      {rest > 0 && <Label kind="default" outline>+{rest}</Label>}
    </div>
  );
}

/** One colour per recipe under its picture, like the bar under an *arr poster. */
export function recipeStatus(recipe: Recipe, flag: boolean): Kind {
  if (recipe.imports.some((i) => i.status !== "failed")) return "success";
  if (flag && recipe.missingEquipment.length > 0) return "danger";
  if (recipe.paywalled) return "warning";
  return "primary";
}

export function RecipeLegend({ flag }: { flag: boolean }) {
  return (
    <Legend items={[
      { kind: "primary", label: "Ready to send" },
      { kind: "success", label: "Sent to a recipe host" },
      ...(flag ? [{ kind: "danger" as Kind, label: "Needs equipment you don't have" }] : []),
      { kind: "warning", label: "Subscription only (sent as a link)" },
    ]} />
  );
}

export default function RecipeCard({ recipe, onOpen, flag }: { recipe: Recipe; onOpen: () => void; flag: boolean }) {
  const sent = recipe.imports.find((i) => i.status !== "failed");
  return (
    <button type="button" className="recipe-card" onClick={onOpen}>
      <div className="poster">
        {recipe.imageUrl
          ? <img src={recipe.imageUrl} alt="" loading="lazy" referrerPolicy="no-referrer" />
          : <div className="noimg"><Icon icon={faUtensils} /></div>}
        <span className="label label-inverse site-label">{recipe.site.name}</span>
        {sent && <span className="label label-success sent-label">In {sent.hostName}</span>}
        {recipe.paywalled && <span className="label label-warning pay-label">Subscription</span>}
      </div>
      <div className={`status-bar ${recipeStatus(recipe, flag)}`} />
      <div className="recipe-info">
        <h3 className="recipe-title">{recipe.title}</h3>
        <div className="recipe-meta">
          <TimeBadge recipe={recipe} />
          <Rating recipe={recipe} />
          {recipe.yieldText && <span>{yieldLabel(recipe.yieldText)}</span>}
        </div>
        <EquipmentLabels recipe={recipe} />
        {flag && recipe.missingEquipment.length > 0 && <div className="needs">Needs {recipe.missingEquipment.join(", ")}</div>}
      </div>
    </button>
  );
}
