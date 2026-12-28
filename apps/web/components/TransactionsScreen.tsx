"use client";

import { useEffect, useState } from "react";

import { TransactionRow } from "@/components/TransactionRow";
import { fetchTransactions, type InstrumentType, type Transaction } from "@/lib/api";

const FILTERS: { label: string; value: InstrumentType | null }[] = [
  { label: "All", value: null },
  { label: "Credit card", value: "CREDIT_CARD" },
  { label: "Debit card", value: "DEBIT_CARD" },
  { label: "UPI", value: "UPI" },
];

const SEARCH_DELAY_MS = 300;

type Loaded =
  | { kind: "error"; message: string }
  | { kind: "ready"; items: Transaction[]; nextCursor: string | null; loadingMore: boolean };

type State = { kind: "loading" } | Loaded;

function errorMessage(err: unknown): string {
  return err instanceof Error ? err.message : "Something went wrong";
}

export function TransactionsScreen() {
  const [filter, setFilter] = useState<InstrumentType | null>(null);
  const [searchText, setSearchText] = useState("");
  const [query, setQuery] = useState("");
  // Results are tagged with the filter+search they belong to; a mismatch means "loading".
  const [loaded, setLoaded] = useState<{ key: string; data: Loaded } | null>(null);

  const key = `${filter ?? "ALL"}|${query}`;
  const state: State = loaded?.key === key ? loaded.data : { kind: "loading" };

  // Debounce typing into the search box.
  useEffect(() => {
    const id = setTimeout(() => setQuery(searchText.trim()), SEARCH_DELAY_MS);
    return () => clearTimeout(id);
  }, [searchText]);

  useEffect(() => {
    const controller = new AbortController();
    const requestKey = `${filter ?? "ALL"}|${query}`;
    fetchTransactions({ instrument: filter ?? undefined, q: query || undefined }, controller.signal)
      .then((page) =>
        setLoaded({
          key: requestKey,
          data: {
            kind: "ready",
            items: page.items,
            nextCursor: page.next_cursor,
            loadingMore: false,
          },
        }),
      )
      .catch((err: unknown) => {
        if (controller.signal.aborted) return;
        setLoaded({ key: requestKey, data: { kind: "error", message: errorMessage(err) } });
      });
    return () => controller.abort();
  }, [filter, query]);

  async function loadMore() {
    if (state.kind !== "ready" || !state.nextCursor) return;
    setLoaded({ key, data: { ...state, loadingMore: true } });
    try {
      const page = await fetchTransactions({
        instrument: filter ?? undefined,
        q: query || undefined,
        cursor: state.nextCursor,
      });
      setLoaded({
        key,
        data: {
          kind: "ready",
          items: [...state.items, ...page.items],
          nextCursor: page.next_cursor,
          loadingMore: false,
        },
      });
    } catch (err) {
      setLoaded({ key, data: { kind: "error", message: errorMessage(err) } });
    }
  }

  return (
    <>
      <header className="bg-navy px-4 pb-5 pt-6 text-white">
        <h1 className="font-display text-2xl font-semibold">Transactions</h1>
        <p className="mt-1 text-sm text-white/70">Credit card, debit card and UPI in one place</p>
        <label htmlFor="txn-search" className="sr-only">
          Search transactions by merchant or amount
        </label>
        <input
          id="txn-search"
          type="search"
          value={searchText}
          onChange={(e) => setSearchText(e.target.value)}
          placeholder="Search merchant or amount"
          autoComplete="off"
          className="mt-4 min-h-11 w-full rounded-[var(--radius-button)] border border-white/20 bg-white px-3 text-ink placeholder:text-muted focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary-tint"
        />
      </header>

      <div
        role="group"
        aria-label="Filter by payment method"
        className="flex gap-2 overflow-x-auto px-4 py-3"
      >
        {FILTERS.map((f) => {
          const active = filter === f.value;
          return (
            <button
              key={f.label}
              type="button"
              aria-pressed={active}
              onClick={() => setFilter(f.value)}
              className={`min-h-11 shrink-0 rounded-full border px-4 text-sm font-medium focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary ${
                active
                  ? "border-primary bg-primary text-white"
                  : "border-line bg-card text-ink hover:border-primary"
              }`}
            >
              {f.label}
            </button>
          );
        })}
      </div>

      <section aria-label="Transaction list" aria-busy={state.kind === "loading"} className="px-4">
        {state.kind === "loading" && (
          <p className="py-8 text-center text-muted">Loading transactions…</p>
        )}
        {state.kind === "error" && (
          <p role="alert" className="rounded-[var(--radius-card)] bg-warning-tint p-4 text-warning">
            {state.message}. Is the API running? (<code>.\scripts\up.ps1</code>)
          </p>
        )}
        {state.kind === "ready" && state.items.length === 0 && (
          <p className="py-8 text-center text-muted">No transactions match your search.</p>
        )}
        {state.kind === "ready" && state.items.length > 0 && (
          <>
            <ul className="divide-y divide-line overflow-hidden rounded-[var(--radius-card)] border border-line bg-card">
              {state.items.map((t) => (
                <TransactionRow key={t.id} t={t} />
              ))}
            </ul>
            {state.nextCursor && (
              <button
                type="button"
                onClick={loadMore}
                disabled={state.loadingMore}
                className="mx-auto mt-4 flex min-h-11 items-center rounded-[var(--radius-button)] px-4 text-sm font-semibold text-primary hover:bg-primary-tint disabled:opacity-60"
              >
                {state.loadingMore ? "Loading…" : "Show more"}
              </button>
            )}
          </>
        )}
      </section>
    </>
  );
}
