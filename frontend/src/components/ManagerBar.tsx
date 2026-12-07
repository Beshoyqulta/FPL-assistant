"use client";

import React, { useEffect, useRef, useState } from "react";
import { HelpCircle, Loader2, Search, Trophy, User, Wallet, X } from "lucide-react";
import { searchManagers } from "@/lib/api";
import { ManagerSearchResult, ManagerSquad } from "@/types/fpl";

interface ManagerBarProps {
  squad: ManagerSquad | null;
  loadingSquad: boolean;
  squadError: string | null;
  onLoadManager: (managerId: number) => void;
  onClearManager: () => void;
}

export function ManagerBar({
  squad,
  loadingSquad,
  squadError,
  onLoadManager,
  onClearManager,
}: ManagerBarProps) {
  const [query, setQuery] = useState("");
  const [searching, setSearching] = useState(false);
  const [results, setResults] = useState<ManagerSearchResult[]>([]);
  const [dropdownOpen, setDropdownOpen] = useState(false);
  const [helpOpen, setHelpOpen] = useState(false);
  const [searchMessage, setSearchMessage] = useState<string | null>(null);
  const containerRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const handleOutsideClick = (e: MouseEvent) => {
      if (
        containerRef.current &&
        !containerRef.current.contains(e.target as Node)
      ) {
        setDropdownOpen(false);
        setHelpOpen(false);
      }
    };
    document.addEventListener("mousedown", handleOutsideClick);
    return () => document.removeEventListener("mousedown", handleOutsideClick);
  }, []);

  const handleSearch = async (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = query.trim();
    if (trimmed.length < 2) return;

    setSearching(true);
    setSearchMessage(null);
    setResults([]);
    try {
      const matches = await searchManagers(trimmed);
      if (matches.length === 1) {
        setDropdownOpen(false);
        onLoadManager(matches[0].manager_id);
      } else if (matches.length > 1) {
        setResults(matches);
        setDropdownOpen(true);
      } else {
        setDropdownOpen(true);
        setSearchMessage(
          "FPL doesn't allow searching all 11M teams by name. Paste your FPL Points page link instead (click ? for the 5-second guide) — we'll remember your team automatically!"
        );
      }
    } catch {
      setDropdownOpen(true);
      setSearchMessage(
        "Couldn't search right now. You can paste your FPL Points page link directly."
      );
    } finally {
      setSearching(false);
    }
  };

  return (
    <header className="sticky top-0 z-30 border-b border-white/10 bg-slate-950/80 px-4 py-3 backdrop-blur-xl">
      <div className="mx-auto flex max-w-[1600px] flex-wrap items-center justify-between gap-3">
        {/* Brand */}
        <div className="flex items-center gap-3">
          <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-gradient-to-br from-emerald-400 via-teal-400 to-cyan-400 font-black tracking-tight text-slate-950 shadow-lg shadow-emerald-500/20">
            FPL
          </div>
          <div>
            <h1 className="text-base font-bold tracking-tight text-white">
              FPL Scout
            </h1>
            <p className="text-xs text-slate-400">
              Your Fantasy Premier League Assistant
            </p>
          </div>
        </div>

        {/* Team / Manager Name Search */}
        <div ref={containerRef} className="relative flex-1 max-w-md">
          <form onSubmit={handleSearch} className="flex items-center gap-2">
            <div className="relative flex-1">
              <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
              <input
                type="text"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="Paste your FPL Points link (or Team ID)..."
                className="w-full rounded-xl border border-white/10 bg-slate-900/90 py-2 pl-9 pr-8 text-sm text-white placeholder-slate-400 transition focus:border-emerald-400/70 focus:outline-none focus:ring-2 focus:ring-emerald-400/20"
              />
              {query && (
                <button
                  type="button"
                  onClick={() => {
                    setQuery("");
                    setResults([]);
                    setDropdownOpen(false);
                  }}
                  className="absolute right-2.5 top-1/2 -translate-y-1/2 text-slate-500 hover:text-slate-300"
                >
                  <X className="h-3.5 w-3.5" />
                </button>
              )}
            </div>
            <button
              type="button"
              onClick={() => {
                setHelpOpen((v) => !v);
                setDropdownOpen(false);
              }}
              title="How to find your FPL team link"
              className="inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-xl border border-white/10 bg-slate-900/90 text-slate-400 transition hover:border-emerald-400/50 hover:text-emerald-300"
            >
              <HelpCircle className="h-4 w-4" />
            </button>
            <button
              type="submit"
              disabled={searching || loadingSquad || query.trim().length < 2}
              className="inline-flex items-center gap-1.5 rounded-xl bg-gradient-to-r from-emerald-400 to-teal-400 px-4 py-2 text-sm font-semibold text-slate-950 shadow-md shadow-emerald-500/20 transition hover:brightness-110 disabled:opacity-45"
            >
              {searching || loadingSquad ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                "Load Team"
              )}
            </button>
          </form>

          {/* 5-second helper popover */}
          {helpOpen && (
            <div className="absolute left-0 right-0 top-full z-40 mt-2 rounded-xl border border-white/10 bg-slate-900/95 p-4 text-xs text-slate-200 shadow-2xl backdrop-blur-xl">
              <p className="font-bold text-emerald-300">
                How to link your FPL team (takes 5 seconds)
              </p>
              <ol className="mt-2 list-decimal space-y-1.5 pl-4 text-slate-300">
                <li>
                  Open{" "}
                  <a
                    href="https://fantasy.premierleague.com"
                    target="_blank"
                    rel="noreferrer"
                    className="font-semibold text-cyan-300 underline"
                  >
                    fantasy.premierleague.com
                  </a>{" "}
                  and click the <strong>Points</strong> tab.
                </li>
                <li>
                  Copy the full web address from your browser (e.g.{" "}
                  <span className="rounded bg-slate-800 px-1 py-0.5 text-[11px] text-emerald-200">
                    fantasy.premierleague.com/entry/123456/event/15
                  </span>
                  ).
                </li>
                <li>
                  Paste it in the box above and hit <strong>Load Team</strong> —
                  we&apos;ll remember your team automatically next time!
                </li>
              </ol>
            </div>
          )}

          {/* Search Results Dropdown */}
          {dropdownOpen && (
            <div className="absolute left-0 right-0 top-full z-40 mt-2 overflow-hidden rounded-xl border border-white/10 bg-slate-900/95 shadow-2xl backdrop-blur-xl">
              {results.length > 0 ? (
                <ul className="max-h-72 divide-y divide-white/5 overflow-y-auto">
                  {results.map((item) => (
                    <li key={item.manager_id}>
                      <button
                        type="button"
                        onClick={() => {
                          setDropdownOpen(false);
                          setQuery(item.team_name);
                          onLoadManager(item.manager_id);
                        }}
                        className="flex w-full items-center justify-between px-3.5 py-2.5 text-left transition hover:bg-emerald-500/10"
                      >
                        <div>
                          <p className="text-sm font-semibold text-white">
                            {item.team_name}
                          </p>
                          <p className="inline-flex items-center gap-1 text-xs text-slate-400">
                            <User className="h-3 w-3" />
                            {item.manager_name || "FPL Manager"}
                          </p>
                        </div>
                        {item.overall_rank && (
                          <span className="rounded-full bg-slate-800 px-2.5 py-0.5 text-[11px] font-medium text-emerald-300">
                            Rank #{item.overall_rank.toLocaleString()}
                          </span>
                        )}
                      </button>
                    </li>
                  ))}
                </ul>
              ) : (
                <div className="p-3.5 text-xs text-slate-300">
                  {searchMessage}
                </div>
              )}
            </div>
          )}
        </div>

        {/* Loaded Squad Summary Pills */}
        <div className="flex flex-wrap items-center gap-2 text-xs">
          {squad && (
            <>
              <span className="inline-flex items-center gap-1.5 rounded-full bg-purple-950/80 px-3 py-1.5 font-medium text-purple-100 ring-1 ring-purple-500/40">
                <Trophy className="h-3.5 w-3.5 text-emerald-400" />
                {squad.team_name}
                {squad.current_event ? ` · GW${squad.current_event}` : ""}
              </span>
              <span className="inline-flex items-center gap-1.5 rounded-full bg-slate-900/90 px-3 py-1.5 text-slate-200 ring-1 ring-white/10">
                <Wallet className="h-3.5 w-3.5 text-cyan-400" />£
                {squad.bank_million.toFixed(1)}m in bank · £
                {squad.team_value_million.toFixed(1)}m Team Value ·{" "}
                {squad.free_transfers ?? 1}{" "}
                {(squad.free_transfers ?? 1) === 1
                  ? "Free Transfer"
                  : "Free Transfers"}
              </span>
              <button
                type="button"
                onClick={() => {
                  setQuery("");
                  onClearManager();
                }}
                className="rounded-full border border-white/10 px-2.5 py-1.5 text-xs text-slate-300 transition hover:bg-white/10 hover:text-white"
              >
                Switch Team
              </button>
            </>
          )}
        </div>
      </div>

      {squadError && (
        <div className="mx-auto mt-2.5 max-w-[1600px] rounded-xl bg-rose-950/70 px-3.5 py-2 text-xs text-rose-200 ring-1 ring-rose-500/30">
          {squadError}
        </div>
      )}
    </header>
  );
}
