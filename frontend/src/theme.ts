/* Light/dark, like the *arr apps' Settings → UI → Theme. "auto" follows the
 * operating system and keeps following it while the page is open. The same
 * resolution runs from an inline script in index.html before first paint, so
 * a dark-mode user never sees a white flash. */
export type ThemePref = "auto" | "dark" | "light";
const KEY = "ladlarr.theme";
const media = window.matchMedia("(prefers-color-scheme: dark)");

export function themePref(): ThemePref {
  const v = localStorage.getItem(KEY);
  return v === "dark" || v === "light" ? v : "auto";
}

function apply() {
  const pref = themePref();
  const theme = pref === "auto" ? (media.matches ? "dark" : "light") : pref;
  document.documentElement.dataset.theme = theme;
  document.querySelector('meta[name="theme-color"]')?.setAttribute("content", theme === "dark" ? "#2a2a2a" : "#d9482b");
}

export function setThemePref(pref: ThemePref) {
  if (pref === "auto") localStorage.removeItem(KEY);
  else localStorage.setItem(KEY, pref);
  apply();
}

media.addEventListener("change", apply);
apply();
