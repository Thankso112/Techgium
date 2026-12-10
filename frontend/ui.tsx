import { ReactNode, useEffect, useRef } from 'react';
const b = 'rounded-md px-3 py-1.5 text-sm font-medium focus:outline-none focus-visible:ring-2 focus-visible:ring-offset-2 focus-visible:ring-indigo-600 disabled:opacity-50';
export const primary = `${b} bg-indigo-700 text-white hover:bg-indigo-800`;
export const ghost = `${b} border border-slate-400 hover:bg-slate-100 dark:border-slate-500 dark:hover:bg-slate-800`;
export const danger = `${b} bg-red-700 text-white hover:bg-red-800`;
export const Skeleton = ({ n = 3 }: { n?: number }) => (
  <div aria-busy="true" aria-label="Loading">{Array.from({ length: n }, (_, i) => <div key={i} className="mb-2 h-14 animate-pulse rounded bg-slate-200 dark:bg-slate-700" />)}</div>);
export const ErrorBanner = ({ error, retry }: { error: Error; retry: () => void }) => (
  <div role="alert" className="flex items-center justify-between rounded border border-red-700 bg-red-50 p-3 text-red-900 dark:bg-red-950 dark:text-red-100">
    <span>Something went wrong: {error.message}</span><button className={ghost} onClick={retry}>Retry</button></div>);
export const Empty = ({ text }: { text: string }) => <p className="rounded border border-dashed border-slate-400 p-6 text-center text-slate-700 dark:text-slate-300">{text}</p>;
export function Modal({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => { const prev = document.activeElement as HTMLElement | null; ref.current?.focus(); return () => prev?.focus(); }, []);
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4" onClick={onClose}>
      <div ref={ref} tabIndex={-1} role="dialog" aria-modal="true" aria-label={title}
        onClick={e => e.stopPropagation()} onKeyDown={e => e.key === 'Escape' && onClose()}
        className="max-h-[90vh] w-full max-w-2xl overflow-auto rounded-lg bg-white p-5 text-slate-900 shadow-xl dark:bg-slate-900 dark:text-slate-100">
        <h2 className="mb-3 text-lg font-semibold">{title}</h2>{children}</div></div>);
}
