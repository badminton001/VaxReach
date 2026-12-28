"use client";

import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";

import { api, toApiError, type ApiError } from "@/lib/api";
import type { Capability, CapabilityName, Health, ModelInfo, Profile } from "@/lib/types";

// --- backend health and capabilities --------------------------------------------------------

interface HealthState {
  health: Health | null;
  /** Set when /health itself cannot be fetched (backend or front-end server down). */
  error: ApiError | null;
  loading: boolean;
  refresh: () => void;
  capability: (name: CapabilityName) => Capability;
}

const HealthContext = createContext<HealthState | null>(null);
const POLL_MS = 15_000;

function HealthProvider({ children }: { children: ReactNode }) {
  const [health, setHealth] = useState<Health | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [loading, setLoading] = useState(true);

  const refresh = useCallback(async () => {
    try {
      const h = await api.get<Health>("/api/health");
      setHealth(h);
      setError(null);
    } catch (e) {
      setError(toApiError(e));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    // Initial fetch and polling: the effect only schedules work; state changes happen
    // in the async callback.
    const first = setTimeout(refresh, 0);
    const timer = setInterval(refresh, POLL_MS);
    const onFocus = () => void refresh();
    window.addEventListener("focus", onFocus);
    return () => {
      clearTimeout(first);
      clearInterval(timer);
      window.removeEventListener("focus", onFocus);
    };
  }, [refresh]);

  const capability = useCallback(
    (name: CapabilityName): Capability => {
      if (error) return { available: false, reason: error.message };
      if (!health) return { available: false, reason: "Checking the backend…" };
      return health.capabilities?.[name] ?? { available: false, reason: "Not reported by the backend." };
    },
    [health, error],
  );

  const value = useMemo(
    () => ({ health, error, loading, refresh: () => void refresh(), capability }),
    [health, error, loading, refresh, capability],
  );
  return <HealthContext.Provider value={value}>{children}</HealthContext.Provider>;
}

export function useHealth(): HealthState {
  const ctx = useContext(HealthContext);
  if (!ctx) throw new Error("useHealth must be used inside <AppProviders>");
  return ctx;
}

// --- reference data: model information and sample residents --------------------------------

interface ReferenceState {
  modelInfo: ModelInfo | null;
  profiles: Profile[] | null;
  error: ApiError | null;
  loading: boolean;
  reload: () => void;
}

const ReferenceContext = createContext<ReferenceState | null>(null);

function ReferenceProvider({ children }: { children: ReactNode }) {
  const { health } = useHealth();
  const [modelInfo, setModelInfo] = useState<ModelInfo | null>(null);
  const [profiles, setProfiles] = useState<Profile[] | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [loading, setLoading] = useState(true);
  const inFlight = useRef(false);

  const load = useCallback(async () => {
    if (inFlight.current) return;
    inFlight.current = true;
    setLoading(true);
    try {
      const [info, list] = await Promise.all([
        api.get<ModelInfo>("/api/v1/model/info"),
        api.get<Profile[]>("/api/v1/profiles"),
      ]);
      setModelInfo(info);
      setProfiles(list);
      setError(null);
    } catch (e) {
      setError(toApiError(e));
    } finally {
      inFlight.current = false;
      setLoading(false);
    }
  }, []);

  // Load once, and again when the backend comes back after being unreachable.
  const reachable = health !== null;
  useEffect(() => {
    if (modelInfo && profiles) return;
    const t = setTimeout(load, 0);
    return () => clearTimeout(t);
  }, [load, reachable, modelInfo, profiles]);

  const value = useMemo(
    () => ({ modelInfo, profiles, error, loading, reload: () => void load() }),
    [modelInfo, profiles, error, loading, load],
  );
  return <ReferenceContext.Provider value={value}>{children}</ReferenceContext.Provider>;
}

export function useReference(): ReferenceState {
  const ctx = useContext(ReferenceContext);
  if (!ctx) throw new Error("useReference must be used inside <AppProviders>");
  return ctx;
}

export function AppProviders({ children }: { children: ReactNode }) {
  return (
    <HealthProvider>
      <ReferenceProvider>{children}</ReferenceProvider>
    </HealthProvider>
  );
}
