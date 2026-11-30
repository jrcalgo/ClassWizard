import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}

/** "ITSC 3160" / "itsc_3160" -> "ITSC_3160", the concept-map folder name. */
export function mapKey(code: string): string {
  return code.trim().toUpperCase().replace(/ /g, "_");
}

export function formatDateTime(iso: string | null | undefined): string {
  if (!iso) return "";
  const date = new Date(iso);
  return date.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

export function safeStorageGet(key: string): string | null {
  try {
    return window.localStorage.getItem(key);
  } catch {
    return null;
  }
}

export function safeStorageSet(key: string, value: string): void {
  try {
    window.localStorage.setItem(key, value);
  } catch {
    // Private windows or blocked storage: the preference just won't persist.
  }
}

/** Reload the app from its start screen (used by the logo). */
export function reloadApp(): void {
  window.location.assign("/");
}
