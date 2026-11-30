import { useEffect } from "react";
import { create } from "zustand";

import { safeStorageGet, safeStorageSet } from "@/lib/utils";

export type ThemePreference = "light" | "dark" | "system";
export type ResolvedTheme = "light" | "dark";

export const THEME_STORAGE_KEY = "cw-theme";
const QUERY = "(prefers-color-scheme: dark)";

export function readPreference(): ThemePreference {
  const stored = safeStorageGet(THEME_STORAGE_KEY);
  return stored === "light" || stored === "dark" || stored === "system" ? stored : "system";
}

export function systemPrefersDark(): boolean {
  return typeof window !== "undefined" && typeof window.matchMedia === "function"
    ? window.matchMedia(QUERY).matches
    : false;
}

export function resolveTheme(preference: ThemePreference, prefersDark: boolean): ResolvedTheme {
  if (preference === "system") return prefersDark ? "dark" : "light";
  return preference;
}

export function applyTheme(theme: ResolvedTheme): void {
  const root = document.documentElement;
  root.classList.toggle("dark", theme === "dark");
  root.style.colorScheme = theme;
}

interface ThemeState {
  preference: ThemePreference;
  resolved: ResolvedTheme;
  setPreference: (preference: ThemePreference) => void;
  syncSystem: () => void;
}

export const useThemeStore = create<ThemeState>((set, get) => {
  const preference = readPreference();
  const resolved = resolveTheme(preference, systemPrefersDark());
  // The inline script in index.html normally does this before paint; repeat it
  // so the page and the store can never disagree.
  if (typeof document !== "undefined") applyTheme(resolved);
  return {
    preference,
    resolved,
    setPreference: (next) => {
      safeStorageSet(THEME_STORAGE_KEY, next);
      const resolved = resolveTheme(next, systemPrefersDark());
      applyTheme(resolved);
      set({ preference: next, resolved });
    },
    syncSystem: () => {
      // Re-read the saved preference too: another tab may have changed it.
      const preference = readPreference();
      const resolved = resolveTheme(preference, systemPrefersDark());
      applyTheme(resolved);
      if (preference !== get().preference || resolved !== get().resolved) set({ preference, resolved });
    },
  };
});

/** Mount once: keeps "System default" in step with the OS appearance. */
export function useSystemThemeListener(): void {
  const syncSystem = useThemeStore((s) => s.syncSystem);
  useEffect(() => {
    syncSystem();
    if (typeof window.matchMedia !== "function") return;
    const media = window.matchMedia(QUERY);
    const onStorage = (e: StorageEvent) => e.key === THEME_STORAGE_KEY && syncSystem();
    media.addEventListener("change", syncSystem);
    window.addEventListener("storage", onStorage);
    window.addEventListener("pageshow", syncSystem); // back/forward cache restores
    return () => {
      media.removeEventListener("change", syncSystem);
      window.removeEventListener("storage", onStorage);
      window.removeEventListener("pageshow", syncSystem);
    };
  }, [syncSystem]);
}
