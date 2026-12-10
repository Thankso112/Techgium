import { useEffect, useMemo, useState } from 'react';
import { api } from './api';
import type { BudgetItem, Fate } from './types';
export function allocate(items: BudgetItem[], budget: number) {      // pure + reusable
  let used = 0;
  return [...items].sort((a, b) => b.priority - a.priority).map(i => {
    let fate: Fate, why: string;
    if (used + i.tokens <= budget) { used += i.tokens; fate = 'kept'; why = `High priority (${i.priority}) and fits the budget.`; }
    else if (i.summaryTokens && used + i.summaryTokens <= budget) { used += i.summaryTokens; fate = 'summarized'; why = `Full text doesn’t fit; a ${i.summaryTokens}-token summary does.`; }
    else { fate = 'dropped'; why = 'Lower priority and no room left in the budget.'; }
    return { ...i, fate, why };
  }).reduce((o, r) => ({ rows: [...o.rows, r], used }), { rows: [] as (BudgetItem & { fate: Fate; why: string })[], used });
}
const tone: Record<Fate, string> = { kept: 'bg-emerald-100 text-emerald-950', summarized: 'bg-amber-100 text-amber-950', dropped: 'bg-slate-200 text-slate-900 line-through' };
export function TokenBudget({ items, max = 4000 }: { items: BudgetItem[]; max?: number }) {
  const [budget, setBudget] = useState(Math.round(max / 2));
  const { rows, used } = useMemo(() => allocate(items, budget), [items, budget]);
  return (
    <section aria-labelledby="tb"><h2 id="tb" className="mb-2 text-lg font-semibold">Token budget</h2>
      <label className="block text-sm">Budget: <b>{budget}</b> tokens (using {used})
        <input type="range" min={0} max={max} step={50} value={budget} onChange={e => setBudget(+e.target.value)} className="w-full accent-indigo-700 focus-visible:ring-2" aria-valuetext={`${budget} tokens`} /></label>
      <p className="my-2 text-sm" aria-live="polite">{(['kept', 'summarized', 'dropped'] as Fate[]).map(f => `${rows.filter(r => r.fate === f).length} ${f}`).join(' · ')}</p>
      <ul className="space-y-1">{rows.map(r => <li key={r.id} className={`rounded p-2 text-sm ${tone[r.fate]}`}><b className="uppercase">{r.fate}</b> · {r.text} <span className="block text-xs">{r.why}</span></li>)}</ul>
    </section>);
}

type LiveRow = { id: string; text: string; tokens: number; fate: Fate; why: string };
/** Slider driven by the backend's real reconstruction: what is kept, summarised or dropped at this budget, and why. */
export function LiveTokenBudget({ max = 4000 }: { max?: number }) {
  const [query, setQuery] = useState('What should the agent remember about the current task?');
  const [budget, setBudget] = useState(600);
  const [state, setState] = useState<{ rows: LiveRow[]; used: number; route?: string }>();
  const [error, setError] = useState<Error>();
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (!query.trim()) return;
    let live = true; setBusy(true);
    const timer = setTimeout(() => {   // debounce the slider and typing
      api.budget(query.trim(), budget).then(r => { if (live) { setState(r); setError(undefined); } })
        .catch(e => { if (live) setError(e as Error); }).finally(() => { if (live) setBusy(false); });
    }, 350);
    return () => { live = false; clearTimeout(timer); };
  }, [query, budget]);
  const count = (f: Fate) => state?.rows.filter(r => r.fate === f).length ?? 0;
  return (
    <section aria-labelledby="tb"><h2 id="tb" className="mb-2 text-lg font-semibold">Token budget</h2>
      <label className="mb-3 block text-sm">Question the agent is answering
        <input className="mt-1 w-full rounded border border-slate-400 bg-white p-1.5 dark:bg-slate-900" value={query} onChange={e => setQuery(e.target.value)} /></label>
      <label className="block text-sm">Budget: <b>{budget}</b> tokens{state ? <> (using {state.used}{state.route ? `, route: ${state.route.replace('_', ' ')}` : ''})</> : null}
        <input type="range" min={50} max={max} step={50} value={budget} onChange={e => setBudget(+e.target.value)} className="w-full accent-indigo-700 focus-visible:ring-2" aria-valuetext={`${budget} tokens`} /></label>
      {error && <p role="alert" className="my-2 rounded border border-red-700 bg-red-50 p-2 text-sm text-red-900">Couldn’t compute the budget: {error.message}</p>}
      <p className="my-2 text-sm" aria-live="polite" aria-busy={busy}>{busy && !state ? 'Calculating…' : `${count('kept')} kept · ${count('summarized')} summarized · ${count('dropped')} dropped`}</p>
      {state && state.rows.length === 0 && <p className="text-sm">No stored memory matched this question.</p>}
      <ul className="space-y-1">{state?.rows.map(r => <li key={r.id} className={`rounded p-2 text-sm ${tone[r.fate]}`}><b className="uppercase">{r.fate}</b> · {r.text} <span className="block text-xs">{r.why} ({r.tokens} tokens)</span></li>)}</ul>
    </section>);
}
