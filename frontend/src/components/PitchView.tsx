"use client";

import React, { useState } from "react";
import { AlertTriangle, ChevronLeft, ChevronRight, Loader2, Sparkles, Zap } from "lucide-react";
import { FixturePill, ManagerSquad, SquadPlayer } from "@/types/fpl";

interface PitchViewProps {
  squad: ManagerSquad | null;
  loadingSquad: boolean;
  onChangeGameweek: (gw: number) => void;
  onSelectPlayerPrompt: (prompt: string) => void;
}

const CHIP_META: Record<
  string,
  { label: string; description: string; gradient: string }
> = {
  "3xc": {
    label: "Triple Captain Active",
    description: "Your captain earns 3× points this Gameweek!",
    gradient: "from-amber-500/25 via-yellow-500/15 to-amber-500/25 border-amber-400/50 text-amber-200",
  },
  bboost: {
    label: "Bench Boost Active",
    description: "All 15 players in your squad score points this Gameweek!",
    gradient: "from-cyan-500/25 via-sky-500/15 to-cyan-500/25 border-cyan-400/50 text-cyan-200",
  },
  wildcard: {
    label: "Wildcard Active",
    description: "Unlimited free transfers active for this Gameweek!",
    gradient: "from-fuchsia-500/25 via-purple-500/15 to-fuchsia-500/25 border-fuchsia-400/50 text-fuchsia-200",
  },
  freehit: {
    label: "Free Hit Active",
    description: "Temporary one-week squad active — reverts next Gameweek!",
    gradient: "from-emerald-500/25 via-teal-500/15 to-emerald-500/25 border-emerald-400/50 text-emerald-200",
  },
  manager: {
    label: "Assistant Manager Active",
    description: "Your selected Premier League manager scores bonus points!",
    gradient: "from-indigo-500/25 via-violet-500/15 to-indigo-500/25 border-indigo-400/50 text-indigo-200",
  },
};

const CHIP_SHORT_NAME: Record<string, string> = {
  "3xc": "Triple Captain",
  bboost: "Bench Boost",
  wildcard: "Wildcard",
  freehit: "Free Hit",
  manager: "Assistant Manager",
};

const TEAM_COLORS: Record<string, [string, string]> = {
  ARS: ["#EF0107", "#FFFFFF"],
  AVL: ["#670E36", "#95BFE5"],
  BOU: ["#DA291C", "#000000"],
  BRE: ["#E30613", "#FFFFFF"],
  BHA: ["#0057B8", "#FFFFFF"],
  CHE: ["#034694", "#FFFFFF"],
  CRY: ["#1B458F", "#C4122E"],
  EVE: ["#003399", "#FFFFFF"],
  FUL: ["#FFFFFF", "#111111"],
  IPS: ["#0044A9", "#FFFFFF"],
  LEI: ["#003090", "#FDBE11"],
  LIV: ["#C8102E", "#F6EB61"],
  MCI: ["#6CABDD", "#FFFFFF"],
  MUN: ["#DA291C", "#FFFFFF"],
  NEW: ["#111111", "#FFFFFF"],
  NFO: ["#DD0000", "#FFFFFF"],
  SOU: ["#D71920", "#FFFFFF"],
  SUN: ["#EB172B", "#FFFFFF"],
  TOT: ["#FFFFFF", "#132257"],
  WHU: ["#7A263A", "#1BB1E7"],
  WOL: ["#FDB913", "#231F20"],
  BUR: ["#6C1D45", "#99D6EA"],
  LEE: ["#FFFFFF", "#1D428A"],
};

function fdrColor(fdr: number): string {
  if (fdr <= 2) return "bg-emerald-400 text-slate-950";
  if (fdr === 3) return "bg-slate-200 text-slate-950";
  if (fdr === 4) return "bg-orange-500 text-white";
  return "bg-rose-600 text-white";
}

function TeamShirt({
  teamCode,
  teamShort,
  isGkp,
}: {
  teamCode?: number;
  teamShort?: string;
  isGkp: boolean;
}) {
  const [imgFailed, setImgFailed] = useState(false);
  const [primary, accent] =
    (teamShort && TEAM_COLORS[teamShort]) || (isGkp ? ["#eab308", "#1e293b"] : ["#10b981", "#ffffff"]);

  if (teamCode && !imgFailed) {
    const suffix = isGkp ? "_1" : "";
    const src = `https://fantasy.premierleague.com/dist/img/shirts/standard/shirt_${teamCode}${suffix}-110.png`;
    return (
      <img
        src={src}
        alt={teamShort || "Kit"}
        onError={() => setImgFailed(true)}
        className="h-12 w-12 object-contain drop-shadow-[0_4px_6px_rgba(0,0,0,0.45)] transition-transform duration-200 group-hover:scale-110"
      />
    );
  }

  return (
    <svg
      viewBox="0 0 64 64"
      className="h-11 w-11 drop-shadow-[0_4px_6px_rgba(0,0,0,0.45)] transition-transform duration-200 group-hover:scale-110"
    >
      <path
        d="M20 10 L26 14 Q32 17 38 14 L44 10 L56 18 L51 30 L45 27 L45 54 L19 54 L19 27 L13 30 L8 18 Z"
        fill={isGkp ? "#facc15" : primary}
        stroke={accent}
        strokeWidth="2.5"
        strokeLinejoin="round"
      />
      <text
        x="32"
        y="39"
        textAnchor="middle"
        fontSize="11"
        fontWeight="800"
        fill={primary === "#FFFFFF" && !isGkp ? "#0f172a" : "#ffffff"}
      >
        {teamShort || "PL"}
      </text>
    </svg>
  );
}

function PlayerCard({
  player,
  isTripleCaptain,
  onClick,
}: {
  player: SquadPlayer;
  isTripleCaptain: boolean;
  onClick: () => void;
}) {
  const hasFlag = player.status && player.status !== "a";
  const nextFix: FixturePill[] = (player.next_fixtures || []).filter(Boolean);
  const isGkp = player.position_short === "GKP";

  return (
    <button
      type="button"
      onClick={onClick}
      title={player.news || `Ask FPL Scout about ${player.full_name}`}
      className="group relative flex w-[108px] flex-col items-center rounded-xl p-1.5 text-center transition duration-200 hover:-translate-y-1"
    >
      {/* Captain / Vice-Captain Badge */}
      {player.is_captain && (
        <span
          className={`absolute right-1 top-0.5 z-10 flex h-5 items-center justify-center rounded-full px-1.5 text-[10px] font-black shadow-md ${
            isTripleCaptain
              ? "bg-gradient-to-r from-amber-300 to-yellow-400 text-slate-950 ring-2 ring-amber-200"
              : "bg-slate-950 text-amber-300 ring-1 ring-amber-400"
          }`}
        >
          {isTripleCaptain ? "3×C" : "C"}
        </span>
      )}
      {player.is_vice_captain && (
        <span className="absolute right-1 top-0.5 z-10 flex h-5 w-5 items-center justify-center rounded-full bg-slate-950 text-[10px] font-black text-cyan-300 ring-1 ring-cyan-400 shadow-md">
          V
        </span>
      )}

      {/* Injury / Doubt Flag */}
      {hasFlag && (
        <span className="absolute left-1 top-0.5 z-10 flex h-5 w-5 items-center justify-center rounded-full bg-rose-500 text-white shadow-md ring-1 ring-white/40">
          <AlertTriangle className="h-3 w-3" />
        </span>
      )}

      {/* Team Shirt */}
      <TeamShirt
        teamCode={player.team_code}
        teamShort={player.team_short_name}
        isGkp={isGkp}
      />

      {/* Name & Stats Plate */}
      <div className="mt-1 w-full overflow-hidden rounded-lg border border-white/15 bg-slate-950/90 shadow-lg backdrop-blur-sm group-hover:border-emerald-400/70">
        <div className="truncate bg-fpl-purple/90 px-1.5 py-0.5 text-[11px] font-bold text-white">
          {player.web_name}
        </div>
        <div className="flex items-center justify-center gap-1.5 px-1 py-0.5 text-[10px] text-slate-300">
          <span
            className={`font-extrabold ${
              player.multiplier >= 2 ? "text-amber-300" : "text-emerald-300"
            }`}
          >
            {player.gw_points ?? player.event_points ?? 0} pts
            {player.multiplier >= 2 ? ` (${player.multiplier}×)` : ""}
          </span>
          <span className="text-slate-600">·</span>
          <span className="text-slate-400">
            £{(player.price_million ?? 0).toFixed(1)}m
          </span>
        </div>
        {nextFix.length > 0 && (
          <div className="flex justify-center gap-0.5 border-t border-white/5 bg-slate-900/90 px-1 py-1">
            {nextFix.slice(0, 3).map((f, idx) => (
              <span
                key={`${f.gw}-${idx}`}
                className={`rounded px-1 py-0.5 text-[8.5px] font-extrabold leading-none ${fdrColor(
                  f.fdr
                )}`}
              >
                {f.opponent}({f.is_home ? "H" : "A"})
              </span>
            ))}
          </div>
        )}
      </div>
    </button>
  );
}

export function PitchView({
  squad,
  loadingSquad,
  onChangeGameweek,
  onSelectPlayerPrompt,
}: PitchViewProps) {
  if (!squad) {
    return (
      <div className="flex h-full flex-col items-center justify-center rounded-2xl border border-white/10 bg-slate-950/60 p-8 text-center backdrop-blur-sm">
        <div className="flex h-14 w-14 items-center justify-center rounded-2xl bg-emerald-500/15 ring-1 ring-emerald-400/30">
          <Sparkles className="h-7 w-7 text-emerald-400" />
        </div>
        <h2 className="mt-4 text-lg font-bold text-white">Your FPL Pitch</h2>
        <p className="mt-2 max-w-sm text-sm leading-relaxed text-slate-400">
          Search for your <strong>Team Name</strong> or{" "}
          <strong>Manager Name</strong> above to view your Starting XI in their
          Premier League kits, active chips, and upcoming fixture difficulty —
          or start asking questions in the scout chat!
        </p>
      </div>
    );
  }

  const starters = squad.players.filter((p) => p.is_starter);
  const bench = squad.players.filter((p) => !p.is_starter);
  const byPos = (short: string) =>
    starters.filter((p) => p.position_short === short);

  const rows = [
    { label: "GKP", list: byPos("GKP") },
    { label: "DEF", list: byPos("DEF") },
    { label: "MID", list: byPos("MID") },
    { label: "FWD", list: byPos("FWD") },
  ];

  const activeChipInfo = squad.active_chip
    ? CHIP_META[squad.active_chip] || {
        label: `${squad.active_chip.toUpperCase()} Chip Active`,
        description: "You have an active chip in play this Gameweek!",
        gradient:
          "from-emerald-500/25 to-cyan-500/25 border-emerald-400/50 text-emerald-200",
      }
    : null;

  const currentGw = squad.current_event ?? 1;
  const minGw = squad.started_event ?? 1;
  const maxGw = squad.latest_event ?? currentGw;
  const gwOptions = Array.from(
    { length: Math.max(1, maxGw - minGw + 1) },
    (_, i) => minGw + i
  );

  return (
    <div className="flex h-full flex-col overflow-hidden rounded-2xl border border-white/10 bg-slate-950/80 shadow-2xl">
      {/* Squad Header + Gameweek Navigator */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-white/10 bg-slate-950/90 px-4 py-3">
        <div>
          <h2 className="text-sm font-bold text-white">{squad.team_name}</h2>
          <p className="text-xs text-slate-400">
            {squad.manager_name}
            {squad.overall_points != null
              ? ` · Overall ${squad.overall_points.toLocaleString()} pts`
              : ""}
            {squad.overall_rank != null
              ? ` · #${squad.overall_rank.toLocaleString()}`
              : ""}
          </p>
        </div>

        <div className="flex items-center gap-2">
          {/* Gameweek Stepper */}
          <div className="inline-flex items-center rounded-xl border border-white/10 bg-slate-900 p-0.5">
            <button
              type="button"
              disabled={loadingSquad || currentGw <= minGw}
              onClick={() => onChangeGameweek(currentGw - 1)}
              className="rounded-lg p-1.5 text-slate-300 transition hover:bg-white/10 hover:text-white disabled:opacity-30"
              title="Previous Gameweek"
            >
              <ChevronLeft className="h-3.5 w-3.5" />
            </button>

            <div className="relative flex items-center px-1">
              {loadingSquad ? (
                <Loader2 className="mx-2 h-3.5 w-3.5 animate-spin text-emerald-400" />
              ) : (
                <select
                  aria-label="Select Gameweek"
                  value={currentGw}
                  onChange={(e) => onChangeGameweek(Number(e.target.value))}
                  className="cursor-pointer appearance-none bg-transparent px-1.5 py-0.5 text-center text-xs font-bold text-white focus:outline-none"
                >
                  {gwOptions.map((gw) => (
                    <option key={gw} value={gw} className="bg-slate-900 text-white">
                      GW {gw}
                    </option>
                  ))}
                </select>
              )}
            </div>

            <button
              type="button"
              disabled={loadingSquad || currentGw >= maxGw}
              onClick={() => onChangeGameweek(currentGw + 1)}
              className="rounded-lg p-1.5 text-slate-300 transition hover:bg-white/10 hover:text-white disabled:opacity-30"
              title="Next Gameweek"
            >
              <ChevronRight className="h-3.5 w-3.5" />
            </button>
          </div>

          {currentGw < maxGw && (
            <button
              type="button"
              disabled={loadingSquad}
              onClick={() => onChangeGameweek(maxGw)}
              className="rounded-lg bg-white/5 px-2 py-1 text-[11px] font-medium text-cyan-300 transition hover:bg-white/10"
            >
              Latest
            </button>
          )}

          {squad.event_points != null && (
            <div className="flex flex-col items-end rounded-xl bg-emerald-500/15 px-3 py-1 ring-1 ring-emerald-400/40">
              <span className="text-[10px] font-semibold uppercase tracking-wider text-emerald-300">
                GW{currentGw} Pts
              </span>
              <span className="text-sm font-black leading-tight text-white">
                {squad.event_points}
                {squad.transfer_cost ? (
                  <span className="ml-1 text-[10px] font-semibold text-rose-300">
                    (-{squad.transfer_cost})
                  </span>
                ) : null}
              </span>
            </div>
          )}
        </div>
      </div>

      {/* Active Chip Alert Banner */}
      {activeChipInfo && (
        <div
          className={`flex items-center gap-2.5 border-b bg-gradient-to-r px-4 py-2.5 ${activeChipInfo.gradient}`}
        >
          <Zap className="h-4 w-4 shrink-0" />
          <div className="text-xs">
            <span className="font-bold">{activeChipInfo.label}: </span>
            <span className="opacity-90">{activeChipInfo.description}</span>
          </div>
        </div>
      )}

      {/* Pitch Canvas with Subtle Markings */}
      <div className="pitch-surface relative flex flex-1 flex-col justify-evenly gap-2 overflow-y-auto px-2 py-4">
        {/* Decorative stadium markings */}
        <div className="pointer-events-none absolute inset-x-6 top-1/2 h-px bg-white/15" />
        <div className="pointer-events-none absolute left-1/2 top-1/2 h-24 w-24 -translate-x-1/2 -translate-y-1/2 rounded-full border border-white/15" />

        {rows.map((row) => (
          <div
            key={row.label}
            className="relative z-10 flex flex-wrap items-center justify-center gap-2"
          >
            {row.list.map((player) => (
              <PlayerCard
                key={player.id}
                player={player}
                isTripleCaptain={squad.active_chip === "3xc"}
                onClick={() =>
                  onSelectPlayerPrompt(
                    `Analyze ${player.full_name} — form, underlying stats, next 3 fixtures, and whether I should keep, captain, or sell him.`
                  )
                }
              />
            ))}
          </div>
        ))}
      </div>

      {/* Bench + Chips Used Footer */}
      <div className="border-t border-white/10 bg-slate-900/95 px-3 py-3">
        <div className="mb-2 flex items-center justify-between px-1">
          <span className="text-[10px] font-bold uppercase tracking-widest text-slate-400">
            Substitutes
            {squad.active_chip === "bboost" && (
              <span className="ml-1.5 rounded bg-cyan-500/20 px-1.5 py-0.5 text-cyan-300">
                Scoring!
              </span>
            )}
          </span>
          {squad.chips_used && squad.chips_used.length > 0 && (
            <div className="flex flex-wrap items-center gap-1">
              {squad.chips_used.map((c, idx) => (
                <span
                  key={`${c.name}-${idx}`}
                  className="rounded-full bg-white/5 px-2 py-0.5 text-[10px] text-slate-400"
                >
                  {CHIP_SHORT_NAME[c.name] || c.name} (GW{c.event})
                </span>
              ))}
            </div>
          )}
        </div>
        <div className="flex flex-wrap items-center justify-center gap-2">
          {bench.map((player) => (
            <PlayerCard
              key={player.id}
              player={player}
              isTripleCaptain={false}
              onClick={() =>
                onSelectPlayerPrompt(
                  `Should I start ${player.full_name} from my bench this Gameweek given his upcoming fixture?`
                )
              }
            />
          ))}
        </div>
      </div>
    </div>
  );
}
