/* The building blocks every page is made of, laid out the way the *arr apps
 * (Sonarr, Radarr, Prowlarr…) lay theirs out: a toolbar of icon-over-label
 * buttons, fieldsets with a ruled legend, right-aligned form labels, cards,
 * labels, alerts, modals with a header/body/footer, and a table pager.
 * The look is re-implemented from scratch; no *arr code or CSS is used. */
import {
  IconDefinition, faAngleLeft, faAngleRight, faAnglesLeft, faAnglesRight, faCaretDown, faCheck, faPlus, faXmark,
} from "@fortawesome/free-solid-svg-icons";
import { ReactNode, useEffect, useRef, useState } from "react";

export function Icon({ icon, size, className = "", title, spin }: {
  icon: IconDefinition;
  size?: number;
  className?: string;
  title?: string;
  spin?: boolean;
}) {
  const [w, h, , , path] = icon.icon;
  const style = size ? { height: size, width: (size * w) / h } : undefined;
  return (
    <svg className={`icon ${spin ? "spin" : ""} ${className}`} viewBox={`0 0 ${w} ${h}`} style={style} fill="currentColor"
         role={title ? "img" : undefined} aria-hidden={title ? undefined : true}>
      {title && <title>{title}</title>}
      {(Array.isArray(path) ? path : [path]).map((d, n) => <path key={n} d={d} />)}
    </svg>
  );
}

/* ---------- page toolbar ---------- */

export function PageToolbar({ left, right }: { left?: ReactNode; right?: ReactNode }) {
  return (
    <div className="page-toolbar">
      <div className="toolbar-section">{left}</div>
      <div className="toolbar-section right">{right}</div>
    </div>
  );
}

export function ToolbarButton({ icon, label, onClick, disabled, spinning, active, title, href }: {
  icon: IconDefinition;
  label: string;
  onClick?: () => void;
  disabled?: boolean;
  spinning?: boolean;
  active?: boolean;
  title?: string;
  href?: string;
}) {
  const inner = (
    <>
      <Icon icon={icon} size={21} spin={spinning} />
      <span className="toolbar-label">{label}</span>
    </>
  );
  if (href) {
    return <a className="toolbar-button" href={href} target="_blank" rel="noreferrer" title={title}>{inner}</a>;
  }
  return (
    <button type="button" className={`toolbar-button ${active ? "active" : ""}`} onClick={onClick} disabled={disabled || spinning}
            title={title}>
      {inner}
    </button>
  );
}

export const ToolbarSeparator = () => <div className="toolbar-separator" />;

export interface MenuItem {
  key: string;
  label: string;
  selected?: boolean;
}

/** A toolbar button that opens a list (Sort, Filter). */
export function ToolbarMenu({ icon, label, items, onSelect, active }: {
  icon: IconDefinition;
  label: string;
  items: MenuItem[];
  onSelect: (key: string) => void;
  active?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const close = (e: MouseEvent) => ref.current && !ref.current.contains(e.target as Node) && setOpen(false);
    const esc = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    document.addEventListener("mousedown", close);
    document.addEventListener("keydown", esc);
    return () => {
      document.removeEventListener("mousedown", close);
      document.removeEventListener("keydown", esc);
    };
  }, [open]);
  return (
    <div className="toolbar-menu" ref={ref}>
      <button type="button" className={`toolbar-button ${active ? "active" : ""}`} onClick={() => setOpen((o) => !o)}
              aria-haspopup="menu" aria-expanded={open}>
        <span className="menu-icon">
          <Icon icon={icon} size={21} />
          <Icon icon={faCaretDown} size={12} className="caret" />
        </span>
        <span className="toolbar-label">{label}</span>
      </button>
      {open && (
        <div className="menu" role="menu">
          {items.map((i) => (
            <button key={i.key} type="button" role="menuitemradio" aria-checked={Boolean(i.selected)}
                    className={`menu-item ${i.selected ? "selected" : ""}`} onClick={() => { setOpen(false); onSelect(i.key); }}>
              <span className="menu-check">{i.selected && <Icon icon={faCheck} />}</span>
              {i.label}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

/* ---------- forms ---------- */

export function FieldSet({ legend, children, aside }: { legend: ReactNode; children: ReactNode; aside?: ReactNode }) {
  return (
    <fieldset className="fieldset">
      <legend>
        <span>{legend}</span>
        {aside && <span className="legend-aside">{aside}</span>}
      </legend>
      {children}
    </fieldset>
  );
}

export function FormGroup({ label, children, help, warning, htmlFor }: {
  label: ReactNode;
  children: ReactNode;
  help?: ReactNode;
  warning?: ReactNode;
  htmlFor?: string;
}) {
  return (
    <div className="form-group">
      <label className="form-label" htmlFor={htmlFor}>{label}</label>
      <div className="form-input">
        {children}
        {help && <div className="help-text">{help}</div>}
        {warning && <div className="help-text warning">{warning}</div>}
      </div>
    </div>
  );
}

export function Checkbox({ checked, onChange, children, disabled, id }: {
  checked: boolean;
  onChange: (v: boolean) => void;
  children?: ReactNode;
  disabled?: boolean;
  id?: string;
}) {
  return (
    <label className={`check-input ${disabled ? "disabled" : ""}`}>
      <input id={id} type="checkbox" checked={checked} disabled={disabled} onChange={(e) => onChange(e.target.checked)} />
      <span className={`checkbox ${checked ? "checked" : ""}`} aria-hidden="true">{checked && <Icon icon={faCheck} />}</span>
      {children && <span className="check-text">{children}</span>}
    </label>
  );
}

/* ---------- labels, alerts, cards ---------- */

export type Kind = "default" | "primary" | "info" | "success" | "warning" | "danger" | "inverse";

export function Label({ kind = "default", outline, children, title, large }: {
  kind?: Kind;
  outline?: boolean;
  children: ReactNode;
  title?: string;
  large?: boolean;
}) {
  return <span className={`label label-${kind} ${outline ? "outline" : ""} ${large ? "large" : ""}`} title={title}>{children}</span>;
}

export function Alert({ kind = "info", children }: { kind?: "info" | "success" | "warning" | "danger"; children: ReactNode }) {
  return <div className={`alert alert-${kind}`}>{children}</div>;
}

export function Card({ onClick, children, className = "", title }: {
  onClick?: () => void;
  children: ReactNode;
  className?: string;
  title?: string;
}) {
  return (
    <button type="button" className={`card ${className}`} onClick={onClick} title={title}>
      {children}
    </button>
  );
}

export function AddCard({ onClick, label }: { onClick: () => void; label: string }) {
  return (
    <button type="button" className="card add-card" onClick={onClick} aria-label={label} title={label}>
      <span className="add-center"><Icon icon={faPlus} size={42} /></span>
    </button>
  );
}

/* ---------- modal ---------- */

export function Modal({ title, onClose, children, footer, footerLeft, size = "medium" }: {
  title: ReactNode;
  onClose: () => void;
  children: ReactNode;
  footer?: ReactNode;
  footerLeft?: ReactNode;
  size?: "small" | "medium" | "large" | "extra-large";
}) {
  useEffect(() => {
    const esc = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", esc);
    const prev = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      window.removeEventListener("keydown", esc);
      document.body.style.overflow = prev;
    };
  }, [onClose]);
  return (
    <div className="modal-backdrop" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className={`modal modal-${size}`} role="dialog" aria-modal="true" aria-label={typeof title === "string" ? title : undefined}>
        <div className="modal-header">
          <div className="modal-title">{title}</div>
          <button type="button" className="modal-close" onClick={onClose} aria-label="Close"><Icon icon={faXmark} size={18} /></button>
        </div>
        <div className="modal-body">{children}</div>
        {(footer || footerLeft) && (
          <div className="modal-footer">
            <div className="footer-left">{footerLeft}</div>
            <div className="footer-right">{footer}</div>
          </div>
        )}
      </div>
    </div>
  );
}

/* ---------- table pager ---------- */

export function TablePager({ page, totalPages, totalRecords, onPage }: {
  page: number;
  totalPages: number;
  totalRecords?: number;
  onPage: (page: number) => void;
}) {
  return (
    <div className="table-pager">
      <div />
      <div className="pager-controls">
        {totalPages > 1 && (
          <>
            <button type="button" className="icon-button" disabled={page <= 1} onClick={() => onPage(1)} aria-label="First page">
              <Icon icon={faAnglesLeft} />
            </button>
            <button type="button" className="icon-button" disabled={page <= 1} onClick={() => onPage(page - 1)} aria-label="Previous page">
              <Icon icon={faAngleLeft} />
            </button>
            <span className="pager-page">{page} / {totalPages}</span>
            <button type="button" className="icon-button" disabled={page >= totalPages} onClick={() => onPage(page + 1)}
                    aria-label="Next page">
              <Icon icon={faAngleRight} />
            </button>
            <button type="button" className="icon-button" disabled={page >= totalPages} onClick={() => onPage(totalPages)}
                    aria-label="Last page">
              <Icon icon={faAnglesRight} />
            </button>
          </>
        )}
      </div>
      <div className="pager-records">{totalRecords !== undefined && `Total records: ${totalRecords.toLocaleString()}`}</div>
    </div>
  );
}

/** Coloured swatches explaining a status colour, as at the foot of an *arr index. */
export function Legend({ items }: { items: { kind: Kind; label: string }[] }) {
  return (
    <div className="legend">
      {items.map((i) => (
        <div key={i.label} className="legend-item">
          <span className={`legend-swatch swatch-${i.kind}`} />
          {i.label}
        </div>
      ))}
    </div>
  );
}
