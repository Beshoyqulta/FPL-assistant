"use client";

import React, { useEffect, useState } from "react";
import { ChatPanel } from "@/components/ChatPanel";
import { ManagerBar } from "@/components/ManagerBar";
import { PitchView } from "@/components/PitchView";
import { fetchSquad } from "@/lib/api";
import { ManagerSquad } from "@/types/fpl";

const STORAGE_KEY = "fpl_scout_manager_id";

export default function HomePage() {
  const [squad, setSquad] = useState<ManagerSquad | null>(null);
  const [loadingSquad, setLoadingSquad] = useState(false);
  const [squadError, setSquadError] = useState<string | null>(null);
  const [externalPrompt, setExternalPrompt] = useState<string | null>(null);

  const handleLoadManager = async (managerId: number, event?: number) => {
    setLoadingSquad(true);
    setSquadError(null);
    try {
      const data = await fetchSquad(managerId, event);
      setSquad(data);
      try {
        localStorage.setItem(STORAGE_KEY, String(managerId));
      } catch {
        // ignore storage errors
      }
    } catch (err) {
      setSquadError(
        err instanceof Error ? err.message : "Could not load that FPL team."
      );
    } finally {
      setLoadingSquad(false);
    }
  };

  useEffect(() => {
    try {
      const saved = localStorage.getItem(STORAGE_KEY);
      if (saved && /^\d+$/.test(saved)) {
        handleLoadManager(Number(saved));
      }
    } catch {
      // ignore storage errors
    }
  }, []);

  return (
    <div className="flex min-h-screen flex-col">
      <ManagerBar
        squad={squad}
        loadingSquad={loadingSquad}
        squadError={squadError}
        onLoadManager={handleLoadManager}
        onClearManager={() => {
          setSquad(null);
          setSquadError(null);
          try {
            localStorage.removeItem(STORAGE_KEY);
          } catch {
            // ignore
          }
        }}
      />

      <main className="mx-auto grid w-full max-w-[1600px] flex-1 grid-cols-1 gap-4 p-4 lg:grid-cols-12">
        <section className="h-[calc(100vh-104px)] min-h-[560px] lg:col-span-5">
          <PitchView
            squad={squad}
            loadingSquad={loadingSquad}
            onChangeGameweek={(gw) => {
              if (squad) handleLoadManager(squad.manager_id, gw);
            }}
            onSelectPlayerPrompt={(p) => setExternalPrompt(p)}
          />
        </section>

        <section className="h-[calc(100vh-104px)] min-h-[560px] lg:col-span-7">
          <ChatPanel
            managerId={squad?.manager_id ?? null}
            teamName={squad?.team_name ?? null}
            externalPrompt={externalPrompt}
            onConsumeExternalPrompt={() => setExternalPrompt(null)}
          />
        </section>
      </main>
    </div>
  );
}
