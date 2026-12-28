"use client";

import { Activity, ChevronDown, Menu, ShieldAlert, Syringe, X } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { Suspense, useEffect, useRef, useState } from "react";

import { cn } from "@/lib/format";
import type { CapabilityName } from "@/lib/types";
import { useHealth } from "./providers";

const NAV = [
  { href: "/prioritise", label: "Prioritise" },
  { href: "/", label: "Workbench" },
  { href: "/history", label: "History" },
  { href: "/tasks", label: "Follow-ups" },
  { href: "/knowledge", label: "Knowledge base" },
  { href: "/model", label: "Model & data" },
];

const CAPABILITY_LABEL: Record<CapabilityName, string> = {
  prediction: "Prediction",
  knowledge_search: "Knowledge search",
  qa: "Question answering",
  agent: "Agent",
};

/** The links; `pathname` marks the current page. On dynamic routes the path is only
 * known at request time, so the active state renders inside a Suspense boundary. */
function NavLinks({ pathname }: { pathname: string | null }) {
  return (
    <>
      {NAV.map((item) => {
        const active = pathname !== null && (item.href === "/" ? pathname === "/" : pathname.startsWith(item.href));
        return (
          <Link
            key={item.href}
            href={item.href}
            aria-current={active ? "page" : undefined}
            className={cn(
              "rounded-md px-2 py-1.5 text-sm font-medium whitespace-nowrap transition-colors xl:px-2.5",
              active ? "bg-brand-50 text-brand-800" : "text-slate-600 hover:bg-slate-100 hover:text-slate-900",
            )}
          >
            {item.label}
          </Link>
        );
      })}
    </>
  );
}

function ActiveNavLinks() {
  return <NavLinks pathname={usePathname()} />;
}

/** Below the lg breakpoint the six links do not fit in one row next to the status badge:
 * a menu button names the current page and opens the full list. */
function MobileMenu() {
  const pathname = usePathname();
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const current = NAV.find((n) => (n.href === "/" ? pathname === "/" : pathname?.startsWith(n.href)));

  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => {
      if (box.current && !box.current.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDown);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  return (
    <div className="relative min-w-0 flex-1 lg:hidden" ref={box}>
      <button
        type="button"
        aria-expanded={open}
        aria-controls="mobile-nav"
        onClick={() => setOpen((o) => !o)}
        className="flex items-center gap-1.5 rounded-md px-2.5 py-1.5 text-sm font-medium text-slate-700 ring-1 ring-slate-200 hover:bg-slate-50"
      >
        {open ? <X className="size-4" aria-hidden /> : <Menu className="size-4" aria-hidden />}
        <span className="truncate">{current?.label ?? "Menu"}</span>
        <span className="sr-only"> – open the menu</span>
      </button>
      {open && (
        <nav
          id="mobile-nav"
          aria-label="Main"
          className="absolute left-0 mt-2 flex w-56 flex-col gap-0.5 rounded-lg border border-slate-200 bg-white p-1.5 shadow-lg"
          onClick={() => setOpen(false)}
        >
          <NavLinks pathname={pathname} />
        </nav>
      )}
    </div>
  );
}

export function Header() {
  return (
    <header className="sticky top-0 z-30 border-b border-slate-200 bg-white/95 backdrop-blur">
      <div className="flex h-14 items-center gap-4 px-4">
        <Link href="/" className="flex shrink-0 items-center gap-2" aria-label="VaxReach home">
          <span className="flex size-8 items-center justify-center rounded-md bg-brand-700 text-white">
            <Syringe className="size-4.5" aria-hidden />
          </span>
          <span className="leading-tight">
            <span className="block text-sm font-semibold text-slate-900">VaxReach</span>
            <span className="hidden text-xs whitespace-nowrap text-slate-500 sm:block lg:hidden xl:block">Flu vaccination outreach advisor</span>
          </span>
        </Link>
        <nav aria-label="Main" className="-mx-1 hidden min-w-0 flex-1 gap-0.5 overflow-x-auto lg:flex">
          <Suspense fallback={<NavLinks pathname={null} />}>
            <ActiveNavLinks />
          </Suspense>
        </nav>
        <Suspense fallback={<div className="flex-1 lg:hidden" />}>
          <MobileMenu />
        </Suspense>
        <StatusIndicator />
      </div>
      <div className="flex items-center gap-1.5 border-t border-amber-200 bg-amber-50 px-4 py-1 text-xs text-amber-900">
        <ShieldAlert className="size-3.5 shrink-0" aria-hidden />
        <span>
          <strong className="font-semibold">Decision support only, not medical advice.</strong> VaxReach helps plan outreach; whether a
          person can be vaccinated is for a doctor or vaccination provider to decide.
        </span>
      </div>
    </header>
  );
}

function StatusIndicator() {
  const { health, error, loading, capability, refresh } = useHealth();
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => {
      if (box.current && !box.current.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDown);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  const names: CapabilityName[] = ["prediction", "knowledge_search", "qa", "agent"];
  const unavailable = names.filter((n) => !capability(n).available);
  let tone = "bg-emerald-500";
  let text = "All features available";
  let short = "All available"; // between md and xl, where the navigation needs the room
  if (loading && !health) {
    tone = "bg-slate-300";
    text = short = "Checking…";
  } else if (error) {
    tone = "bg-rose-500";
    text = "Backend unreachable";
    short = "Unreachable";
  } else if (health?.status === "degraded") {
    tone = "bg-rose-500";
    text = "Backend degraded";
    short = "Degraded";
  } else if (unavailable.length) {
    tone = "bg-amber-500";
    text = `${unavailable.length} feature(s) unavailable`;
    short = `${unavailable.length} unavailable`;
  }

  return (
    <div className="relative shrink-0" ref={box}>
      <button
        type="button"
        aria-expanded={open}
        aria-haspopup="dialog"
        onClick={() => {
          setOpen((o) => !o);
          refresh();
        }}
        className="flex items-center gap-2 rounded-md px-2 py-1.5 text-xs text-slate-600 ring-1 ring-slate-200 hover:bg-slate-50"
      >
        <span className={cn("size-2 rounded-full", tone)} aria-hidden />
        <span className="sr-only">{text}</span>
        <span className="hidden md:inline xl:hidden" aria-hidden>
          {short}
        </span>
        <span className="hidden xl:inline" aria-hidden>
          {text}
        </span>
        <ChevronDown className="size-3.5" aria-hidden />
      </button>
      {open && (
        <div role="dialog" aria-label="Backend status" className="absolute right-0 mt-2 w-80 rounded-lg border border-slate-200 bg-white p-3 text-sm shadow-lg">
          <div className="flex items-center gap-1.5 font-medium text-slate-800">
            <Activity className="size-4" aria-hidden /> Backend status
            {health && <span className="ml-auto text-xs font-normal text-slate-500">v{health.version}</span>}
          </div>
          {error ? (
            <p className="mt-2 text-xs text-rose-800">
              {error.message} <code className="font-mono">({error.code})</code>
            </p>
          ) : (
            <>
              <h3 className="mt-3 text-xs font-semibold text-slate-600">Features</h3>
              <ul className="mt-1 space-y-1.5">
                {names.map((n) => {
                  const c = capability(n);
                  return (
                    <li key={n} className="text-xs">
                      <div className="flex items-center gap-1.5">
                        <span className={cn("size-1.5 rounded-full", c.available ? "bg-emerald-500" : "bg-amber-500")} aria-hidden />
                        <span className="font-medium text-slate-800">{CAPABILITY_LABEL[n]}</span>
                        <span className="text-slate-500">{c.available ? "available" : "unavailable"}</span>
                        {c.method && <span className="text-slate-500">· {c.method}</span>}
                      </div>
                      {!c.available && c.reason && <p className="mt-0.5 pl-3 text-slate-600">{c.reason}</p>}
                    </li>
                  );
                })}
              </ul>
              {health && (
                <>
                  <h3 className="mt-3 text-xs font-semibold text-slate-600">Checks</h3>
                  <ul className="mt-1 grid grid-cols-2 gap-x-2 gap-y-0.5 text-xs">
                    {Object.entries(health.checks).map(([k, v]) => (
                      <li key={k} className="flex justify-between gap-1">
                        <span className="text-slate-500">{k.replace("_", " ")}</span>
                        <span className={cn("font-medium", ["ok", "ready"].includes(v.status) ? "text-emerald-700" : "text-amber-700")}>
                          {v.status}
                        </span>
                      </li>
                    ))}
                  </ul>
                </>
              )}
            </>
          )}
        </div>
      )}
    </div>
  );
}
