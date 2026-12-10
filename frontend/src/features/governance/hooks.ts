import { useCallback, useEffect, useState } from 'react';
import { onServerEvent } from '../../api/realtime';
export function useAsync<T>(fn: () => Promise<T>, deps: unknown[] = []) {
  const [data, setData] = useState<T>(); const [error, setError] = useState<Error>(); const [loading, setLoading] = useState(true);
  const load = useCallback(() => { setLoading(true); setError(undefined); fn().then(setData).catch(setError).finally(() => setLoading(false)); }, deps); // eslint-disable-line
  useEffect(load, [load]);
  return { data, setData, error, loading, reload: load };
}

/** Refetch a list when the backend announces a change (all events if `events` is omitted). */
export function useReloadOnServerEvent(reload: () => void, events?: string[]) {
  useEffect(() => onServerEvent((name) => { if (!events || events.includes(name)) reload(); }), [reload]); // eslint-disable-line
}
