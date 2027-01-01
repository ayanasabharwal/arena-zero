"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { AllCostsTab } from "@/components/lab/AllCostsTab";
import { CustomAgentTab } from "@/components/lab/CustomAgentTab";
import { ArmsRaceTab } from "@/components/lab/ArmsRaceTab";
import { EvaluateTab } from "@/components/lab/EvaluateTab";
import { ExecutionTab } from "@/components/lab/ExecutionTab";
import { MemoryTab } from "@/components/lab/MemoryTab";
import { RLTab } from "@/components/lab/RLTab";

const TABS = [
  { id: "armsrace", label: "Arms race" },
  { id: "custom", label: "Test your agent" },
  { id: "report", label: "Agent report card" },
  { id: "execution", label: "Execution lab" },
  { id: "rl", label: "RL market maker" },
  { id: "allcosts", label: "Agent B: at all costs" },
  { id: "memory", label: "Agent memory" },
] as const;
type TabId = (typeof TABS)[number]["id"];

export default function Lab() {
  const [tab, setTab] = useState<TabId>("armsrace");

  useEffect(() => {
    const t = new URLSearchParams(window.location.search).get("tab");
    if (t && TABS.some((x) => x.id === t)) setTab(t as TabId);
  }, []);

  const choose = (t: TabId) => {
    setTab(t);
    window.history.replaceState(null, "", `/lab?tab=${t}`);
  };

  return (
    <main className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8 py-8">
      <div className="flex items-center justify-between">
        <Link href="/" className="text-sm font-black tracking-tight text-ink-100">
          ARENA<span className="text-buy">ZERO</span>{" "}
          <span className="font-semibold text-ink-400">LABS</span>
        </Link>
        <div className="flex gap-4 text-sm">
          <Link href="/new" className="text-ink-400 hover:text-ink-200">
            New session
          </Link>
          <Link href="/" className="text-ink-400 hover:text-ink-200">
            ← Home
          </Link>
        </div>
      </div>
      <nav className="-mx-4 mt-5 flex gap-1 overflow-x-auto border-b border-ink-700 px-4 [scrollbar-width:none] sm:mx-0 sm:px-0">
        {TABS.map((t) => (
          <button
            key={t.id}
            type="button"
            onClick={() => choose(t.id)}
            className={`-mb-px shrink-0 whitespace-nowrap border-b-2 px-4 py-2 text-sm transition-colors ${
              tab === t.id
                ? "border-buy font-semibold text-ink-100"
                : "border-transparent text-ink-400 hover:text-ink-200"
            }`}
          >
            {t.label}
          </button>
        ))}
      </nav>
      {tab === "armsrace" && (
        <div key="ArmsRaceTab" className="animate-fade-up">
          <ArmsRaceTab />
        </div>
      )}
      {tab === "custom" && (
        <div key="CustomAgentTab" className="animate-fade-up">
          <CustomAgentTab />
        </div>
      )}
      {tab === "report" && (
        <div key="EvaluateTab" className="animate-fade-up">
          <EvaluateTab />
        </div>
      )}
      {tab === "execution" && (
        <div key="ExecutionTab" className="animate-fade-up">
          <ExecutionTab />
        </div>
      )}
      {tab === "rl" && (
        <div key="RLTab" className="animate-fade-up">
          <RLTab />
        </div>
      )}
      {tab === "allcosts" && (
        <div key="AllCostsTab" className="animate-fade-up">
          <AllCostsTab />
        </div>
      )}
      {tab === "memory" && (
        <div key="MemoryTab" className="animate-fade-up">
          <MemoryTab />
        </div>
      )}
    </main>
  );
}
