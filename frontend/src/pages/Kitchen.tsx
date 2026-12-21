import { faEraser, faFloppyDisk, faSquareCheck } from "@fortawesome/free-solid-svg-icons";
import { useEffect, useState } from "react";
import { api, Equipment } from "../api";
import { useToast } from "../App";
import { Alert, Checkbox, FieldSet, PageToolbar, ToolbarButton, ToolbarSeparator } from "../components/ui";
import { useApi } from "../hooks";

const KINDS: [Equipment["kind"], string][] = [["appliance", "Appliances"], ["cookware", "Cookware"], ["bakeware", "Bakeware"], ["tool", "Tools"]];

export default function KitchenPage() {
  const [equipment, reload] = useApi<Equipment[]>("/api/v1/equipment");
  const [owned, setOwned] = useState<Set<string>>(new Set());
  const [dirty, setDirty] = useState(false);
  const [saving, setSaving] = useState(false);
  const toast = useToast();

  useEffect(() => {
    if (equipment) setOwned(new Set(equipment.filter((e) => e.owned).map((e) => e.id)));
  }, [equipment]);

  const set = (next: Set<string>) => {
    setOwned(next);
    setDirty(true);
  };
  const toggle = (id: string) => {
    const next = new Set(owned);
    if (next.has(id)) next.delete(id);
    else next.add(id);
    set(next);
  };

  const save = async () => {
    setSaving(true);
    try {
      await api("/api/v1/kitchen", { method: "PUT", json: { equipmentIds: [...owned] } });
      toast("Kitchen saved");
      setDirty(false);
      reload();
    } finally {
      setSaving(false);
    }
  };

  return (
    <>
      <PageToolbar left={
        <>
          <ToolbarButton icon={faFloppyDisk} label={dirty ? "Save Changes" : "No Changes"} disabled={!dirty} spinning={saving} onClick={save} />
          <ToolbarSeparator />
          <ToolbarButton icon={faSquareCheck} label="Just the Basics" title="Tick only the everyday basics"
                         onClick={() => set(new Set((equipment ?? []).filter((e) => e.basic).map((e) => e.id)))} />
          <ToolbarButton icon={faEraser} label="Clear All" onClick={() => set(new Set())} />
        </>
      } />
      <div className="page-body">
        <Alert kind="info">
          Tick what you own. Search can then flag or hide recipes that need anything else. A recipe that offers alternatives (“a food
          processor or blender”) only needs one of them, and optional equipment never counts.
        </Alert>
        {KINDS.map(([kind, label]) => {
          const items = (equipment ?? []).filter((e) => e.kind === kind);
          return (
            <FieldSet key={kind} legend={label} aside={`${items.filter((e) => owned.has(e.id)).length} of ${items.length}`}>
              <div className="kitchen-grid">
                {items.map((e) => (
                  <Checkbox key={e.id} checked={owned.has(e.id)} onChange={() => toggle(e.id)}>
                    {e.name}
                    {e.recipes > 0 && <span className="muted small count" title={`Used by ${e.recipes} recipes Ladlarr has read`}>{e.recipes}</span>}
                  </Checkbox>
                ))}
              </div>
            </FieldSet>
          );
        })}
      </div>
    </>
  );
}
