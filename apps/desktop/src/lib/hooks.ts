import { useCallback, useEffect, useRef, useState } from "react";
import { CommandError } from "./api";

export interface Resource<T> {
  data: T | undefined;
  error: CommandError | undefined;
  loading: boolean;
  reload: () => Promise<void>;
}

/** Runs an async loader on mount and whenever `deps` change; ignores stale responses. */
export function useResource<T>(load: () => Promise<T>, deps: unknown[]): Resource<T> {
  const [data, setData] = useState<T>();
  const [error, setError] = useState<CommandError>();
  const [loading, setLoading] = useState(true);
  const seq = useRef(0);
  const loader = useRef(load);
  loader.current = load;

  const reload = useCallback(async () => {
    const id = ++seq.current;
    setLoading(true);
    try {
      const v = await loader.current();
      if (id === seq.current) {
        setData(v);
        setError(undefined);
      }
    } catch (e) {
      if (id === seq.current) setError(e instanceof CommandError ? e : new CommandError("internal", String(e)));
    } finally {
      if (id === seq.current) setLoading(false);
    }
  }, []);

  useEffect(() => {
    void reload();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);

  return { data, error, loading, reload };
}

export function useHashRoute(): [string[], (path: string) => void] {
  const parse = () => window.location.hash.replace(/^#\/?/, "").split("/").filter(Boolean);
  const [parts, setParts] = useState<string[]>(parse);
  useEffect(() => {
    const on = () => setParts(parse());
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  const navigate = useCallback((path: string) => {
    window.location.hash = path.startsWith("/") ? path : `/${path}`;
  }, []);
  return [parts, navigate];
}
