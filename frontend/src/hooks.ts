import { useCallback, useEffect, useState } from "react";
import { api } from "./api";

/** Load a GET endpoint; returns [data, reload, error]. */
export function useApi<T>(path: string | null): [T | null, () => void, string] {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState("");
  const [tick, setTick] = useState(0);
  const reload = useCallback(() => setTick((t) => t + 1), []);
  useEffect(() => {
    if (!path) return;
    let live = true;
    api<T>(path)
      .then((d) => {
        if (live) {
          setData(d);
          setError("");
        }
      })
      .catch((e: Error) => live && setError(e.message));
    return () => {
      live = false;
    };
  }, [path, tick]);
  return [data, reload, error];
}

/** Whether the filter panel is open; remembered, and closed by default on a phone. */
export function useFilterPanel(): [boolean, () => void] {
  const [shown, setShown] = useState(() => {
    const saved = localStorage.getItem("ladlarr.filters");
    return saved ? saved === "shown" : window.innerWidth > 768;
  });
  const toggle = useCallback(() => {
    setShown((s) => {
      localStorage.setItem("ladlarr.filters", s ? "hidden" : "shown");
      return !s;
    });
  }, []);
  return [shown, toggle];
}

export const SORTS = [
  { key: "relevance", label: "Best match" },
  { key: "total_time", label: "Quickest" },
  { key: "rating", label: "Top rated" },
  { key: "newest", label: "Newest" },
  { key: "title", label: "Title" },
];
