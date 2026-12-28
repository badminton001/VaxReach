"use client";

import { useCallback, useEffect, useState } from "react";

import { api, toApiError, type ApiError } from "./api";

/** GETs a path from the backend (through the front end's proxy) and keeps it in state.
 * `path` null means "nothing to load yet". */
export function useApi<T>(path: string | null) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [loading, setLoading] = useState(path !== null);
  const [version, setVersion] = useState(0);

  useEffect(() => {
    if (path === null) return;
    const controller = new AbortController();
    const run = async () => {
      setLoading(true);
      try {
        setData(await api.get<T>(path, controller.signal));
        setError(null);
      } catch (e) {
        const err = toApiError(e);
        if (err.code !== "cancelled") setError(err);
      } finally {
        if (!controller.signal.aborted) setLoading(false);
      }
    };
    void run();
    return () => controller.abort();
  }, [path, version]);

  const reload = useCallback(() => setVersion((v) => v + 1), []);
  return { data, error, loading, reload };
}
