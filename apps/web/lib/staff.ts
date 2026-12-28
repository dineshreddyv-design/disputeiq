"use client";

import { useSyncExternalStore } from "react";

/** Demo sign-in only (no real login in the MVP): the chosen persona lives in this browser. */
export type Persona =
  { kind: "customer" } | { kind: "staff"; id: string; name: string; role: "ANALYST" | "OPS" };

const KEY = "disputeiq.persona";
const listeners = new Set<() => void>();

function read(): string | null {
  try {
    return window.localStorage.getItem(KEY);
  } catch {
    return null;
  }
}

export function setPersona(p: Persona | null) {
  if (p) window.localStorage.setItem(KEY, JSON.stringify(p));
  else window.localStorage.removeItem(KEY);
  listeners.forEach((l) => l());
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  window.addEventListener("storage", listener);
  return () => {
    listeners.delete(listener);
    window.removeEventListener("storage", listener);
  };
}

/** The signed-in persona; `undefined` until the browser has been read (server render). */
export function usePersona(): Persona | null | undefined {
  const raw = useSyncExternalStore(subscribe, read, () => undefined);
  if (raw === undefined) return undefined;
  if (raw === null) return null;
  try {
    return JSON.parse(raw) as Persona;
  } catch {
    return null;
  }
}

export function currentStaffId(): string | null {
  const raw = read();
  if (!raw) return null;
  try {
    const p = JSON.parse(raw) as Persona;
    return p.kind === "staff" ? p.id : null;
  } catch {
    return null;
  }
}
