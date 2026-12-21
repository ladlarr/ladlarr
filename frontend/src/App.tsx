import {
  IconDefinition, faBars, faCircleCheck, faCircleExclamation, faClock, faGears, faLaptop, faMagnifyingGlass, faRightFromBracket,
  faUser, faUtensils,
} from "@fortawesome/free-solid-svg-icons";
import { createContext, FormEvent, useCallback, useContext, useEffect, useRef, useState } from "react";
import { Link, Navigate, NavLink, Route, Routes, useLocation, useNavigate } from "react-router-dom";
import { api, AuthStatus, Health, setUnauthorizedHandler } from "./api";
import { Icon, Label } from "./components/ui";
import Login from "./pages/Login";
import SearchPage from "./pages/Search";
import LibraryPage from "./pages/Library";
import ComponentsPage from "./pages/Components";
import ActivityPage from "./pages/Activity";
import HostsPage from "./pages/Hosts";
import IndexersPage from "./pages/Indexers";
import KitchenPage from "./pages/Kitchen";
import GeneralPage from "./pages/General";
import StatusPage from "./pages/Status";

type Toast = { id: number; text: string; tone: "ok" | "error" };
const ToastContext = createContext<(text: string, tone?: Toast["tone"]) => void>(() => {});
export const useToast = () => useContext(ToastContext);

/** Health problems, shared so the System badge and the Status page agree. */
const HealthContext = createContext<{ health: Health[] | null; refresh: () => void }>({ health: null, refresh: () => {} });
export const useHealth = () => useContext(HealthContext);

/** A ladle in a circle. The white ring keeps it visible on the brand-coloured
 * light-theme header, the way each *arr's round logo sits in its header. */
export function Logo({ size = 32 }: { size?: number }) {
  return (
    <svg className="logo" width={size} height={size} viewBox="0 0 64 64" aria-hidden="true">
      <circle cx="32" cy="32" r="30" fill="var(--brand)" stroke="#fff" strokeWidth="3" />
      <path d="M44 12 L30 31" stroke="#fff" strokeWidth="5" strokeLinecap="round" />
      <path d="M15 31 h30 a15 15 0 0 1 -30 0z" fill="#fff" />
    </svg>
  );
}

interface NavEntry {
  to: string;
  label: string;
  icon: IconDefinition;
  match: string[];
  children?: { to: string; label: string }[];
}

const NAV: NavEntry[] = [
  {
    to: "/search", label: "Recipes", icon: faUtensils, match: ["/search", "/components", "/library"],
    children: [{ to: "/search", label: "Search" }, { to: "/components", label: "Components" }, { to: "/library", label: "Library" }],
  },
  { to: "/activity", label: "Activity", icon: faClock, match: ["/activity"] },
  {
    to: "/settings/hosts", label: "Settings", icon: faGears, match: ["/settings"],
    children: [
      { to: "/settings/hosts", label: "Recipe Hosts" },
      { to: "/settings/indexers", label: "Indexers" },
      { to: "/settings/kitchen", label: "My Kitchen" },
      { to: "/settings/general", label: "General" },
    ],
  },
  { to: "/system/status", label: "System", icon: faLaptop, match: ["/system"], children: [{ to: "/system/status", label: "Status" }] },
];

function Sidebar({ open, onNavigate, health }: { open: boolean; onNavigate: () => void; health: Health[] | null }) {
  const { pathname } = useLocation();
  const problems = (health ?? []).filter((h) => h.type !== "ok");
  const badge = problems.length ? (
    <Label kind={problems.some((h) => h.type === "error") ? "danger" : "warning"}>{problems.length}</Label>
  ) : null;
  return (
    <nav className={`sidebar ${open ? "open" : ""}`} aria-label="Main">
      {NAV.map((n) => {
        const active = n.match.some((m) => pathname.startsWith(m));
        return (
          <div key={n.label} className={`nav-item ${active ? "active" : ""}`}>
            <Link to={n.to} className={`nav-link ${active && !n.children ? "current" : ""}`} onClick={onNavigate}>
              <span className="nav-icon"><Icon icon={n.icon} /></span>
              {n.label}
              {n.label === "System" && badge && <span className="nav-badge">{badge}</span>}
            </Link>
            {active && n.children?.map((c) => (
              <NavLink key={c.to} to={c.to} className={({ isActive }) => `nav-link nav-child ${isActive ? "current" : ""}`}
                       onClick={onNavigate}>
                {c.label}
              </NavLink>
            ))}
          </div>
        );
      })}
    </nav>
  );
}

function Header({ auth, onToggleNav, onLogout }: { auth: AuthStatus; onToggleNav: () => void; onLogout: () => void }) {
  const [text, setText] = useState("");
  const [menu, setMenu] = useState(false);
  const menuRef = useRef<HTMLDivElement>(null);
  const navigate = useNavigate();
  useEffect(() => {
    if (!menu) return;
    const close = (e: MouseEvent) => menuRef.current && !menuRef.current.contains(e.target as Node) && setMenu(false);
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, [menu]);
  const submit = (e: FormEvent) => {
    e.preventDefault();
    const q = text.trim();
    if (!q) return;
    navigate(`/search?q=${encodeURIComponent(q)}`);
    setText("");
  };
  return (
    <header className="page-header">
      <button type="button" className="icon-button nav-toggle" onClick={onToggleNav} aria-label="Menu"><Icon icon={faBars} /></button>
      <Link to="/" className="header-logo" title="Ladlarr"><Logo /></Link>
      <form className="header-search" onSubmit={submit} role="search">
        <Icon icon={faMagnifyingGlass} />
        <input value={text} onChange={(e) => setText(e.target.value)} placeholder="Search" aria-label="Search recipe sites" />
      </form>
      <div className="header-right">
        {auth.method === "forms" && (
          <div className="user-menu" ref={menuRef}>
            <button type="button" className="icon-button" onClick={() => setMenu((m) => !m)} aria-label="Account" title={auth.username ?? ""}>
              <Icon icon={faUser} />
            </button>
            {menu && (
              <div className="menu" role="menu">
                <div className="menu-item muted" role="presentation">Signed in as {auth.username}</div>
                <button type="button" className="menu-item" role="menuitem" onClick={onLogout}>
                  <span className="menu-check"><Icon icon={faRightFromBracket} /></span>Logout
                </button>
              </div>
            )}
          </div>
        )}
      </div>
    </header>
  );
}

export default function App() {
  const [auth, setAuth] = useState<AuthStatus | null>(null);
  const [toasts, setToasts] = useState<Toast[]>([]);
  const [navOpen, setNavOpen] = useState(false);
  const [health, setHealth] = useState<Health[] | null>(null);
  const { pathname } = useLocation();

  const refreshAuth = useCallback(() => {
    api<AuthStatus>("/api/v1/auth/status").then(setAuth).catch(() => setAuth(null));
  }, []);
  const refreshHealth = useCallback(() => {
    api<Health[]>("/api/v1/health").then(setHealth).catch(() => {});
  }, []);

  useEffect(() => {
    refreshAuth();
    setUnauthorizedHandler(() => setAuth((a) => (a ? { ...a, authenticated: false } : a)));
  }, [refreshAuth]);

  const authed = Boolean(auth?.authenticated);
  // Health is cheap; re-read it on every page change and once a minute.
  useEffect(() => {
    if (!authed) return;
    refreshHealth();
    const t = window.setInterval(refreshHealth, 60_000);
    return () => window.clearInterval(t);
  }, [authed, pathname, refreshHealth]);

  const toast = useCallback((text: string, tone: Toast["tone"] = "ok") => {
    const id = Date.now() + Math.random();
    setToasts((t) => [...t, { id, text, tone }]);
    setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), 5000);
  }, []);

  if (auth === null) return <div className="boot">Loading…</div>;
  if (!auth.authenticated) return <Login status={auth} onDone={refreshAuth} />;

  const logout = async () => {
    await api("/api/v1/auth/logout", { method: "POST" });
    refreshAuth();
  };

  return (
    <ToastContext.Provider value={toast}>
      <HealthContext.Provider value={{ health, refresh: refreshHealth }}>
        <Header auth={auth} onToggleNav={() => setNavOpen((o) => !o)} onLogout={logout} />
        <Sidebar open={navOpen} onNavigate={() => setNavOpen(false)} health={health} />
        <main className="main" onClick={() => navOpen && setNavOpen(false)}>
          <Routes>
            <Route path="/" element={<Navigate to="/search" replace />} />
            <Route path="/search" element={<SearchPage />} />
            <Route path="/components" element={<ComponentsPage />} />
            <Route path="/library" element={<LibraryPage />} />
            <Route path="/activity" element={<ActivityPage />} />
            <Route path="/settings" element={<Navigate to="/settings/hosts" replace />} />
            <Route path="/settings/hosts" element={<HostsPage />} />
            <Route path="/settings/indexers" element={<IndexersPage />} />
            <Route path="/settings/kitchen" element={<KitchenPage />} />
            <Route path="/settings/general" element={<GeneralPage />} />
            <Route path="/system" element={<Navigate to="/system/status" replace />} />
            <Route path="/system/status" element={<StatusPage />} />
            <Route path="*" element={<Navigate to="/search" replace />} />
          </Routes>
        </main>
        <div className="messages" role="status" aria-live="polite">
          {toasts.map((t) => (
            <div key={t.id} className={`message ${t.tone}`}>
              <Icon icon={t.tone === "error" ? faCircleExclamation : faCircleCheck} />
              <span>{t.text}</span>
            </div>
          ))}
        </div>
      </HealthContext.Provider>
    </ToastContext.Provider>
  );
}
