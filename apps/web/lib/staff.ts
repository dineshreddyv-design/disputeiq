"use client";

import { useSyncExternalStore } from "react";

/** Demo sign-in only (no real login in the MVP): the chosen persona lives in this browser. */
export type Persona =
  | { kind: "customer"; memberId?: number }
  | { kind: "staff"; id: string; name: string; role: "ANALYST" | "OPS" };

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

/** Whose accounts the customer screens show. Rahul M. unless another customer signed in. */
const DEFAULT_MEMBER_ID = Number(process.env.NEXT_PUBLIC_DEMO_MEMBER_ID ?? 1);

export function currentMemberId(): number {
  try {
    const p = JSON.parse(read() ?? "null") as Persona | null;
    return p?.kind === "customer" ? (p.memberId ?? DEFAULT_MEMBER_ID) : DEFAULT_MEMBER_ID;
  } catch {
    return DEFAULT_MEMBER_ID;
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
