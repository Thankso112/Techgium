import { useState } from 'react';
import { insightsApi } from './insightsApi'; import { ErrorBanner, primary } from '../governance/ui'; import { t } from './i18n';
export function CounterfactualReplay({ commits }: { commits: string[] }) {
  const [a, setA] = useState(commits[0] ?? ''); const [b, setB] = useState(commits[1] ?? ''); const [q, setQ] = useState('');
  const [res, setRes] = useState<{ a: string; b: string }>(); const [err, setErr] = useState<Error>(); const [busy, setBusy] = useState(false);
  const ask = async () => { setBusy(true); setErr(undefined); try { setRes(await insightsApi.counterfactual(q, a, b)); } catch (e) { setErr(e as Error); } finally { setBusy(false); } };
  const sel = 'rounded border border-slate-400 bg-white p-1.5 dark:bg-slate-800';
  return (
    <section aria-labelledby="cf"><h2 id="cf" className="mb-3 text-lg font-semibold">{t('cf.title')}</h2>
      <div className="flex flex-wrap gap-2">
        <input aria-label="Question" className={`${sel} min-w-64 flex-1`} placeholder="Ask the same question at two points in time" value={q} onChange={e => setQ(e.target.value)} />
        {[['Commit A', a, setA], ['Commit B', b, setB]].map(([l, v, s]) => <select key={l as string} aria-label={l as string} className={sel} value={v as string} onChange={e => (s as (x: string) => void)(e.target.value)}>{commits.map(c => <option key={c}>{c}</option>)}</select>)}
        <button className={primary} disabled={!q.trim() || busy || a === b} onClick={ask}>{busy ? 'Asking…' : t('cf.ask')}</button></div>
      {a === b && <p className="mt-1 text-sm">Pick two different commits.</p>}{err && <ErrorBanner error={err} retry={ask} />}
      {res && <div className="mt-3 grid gap-3 md:grid-cols-2" aria-live="polite">{([['A', a, res.a], ['B', b, res.b]] as const).map(([k, c, txt]) => (
        <article key={k} className={`rounded border p-3 ${res.a !== res.b ? 'border-amber-600' : 'border-slate-300'}`}><h3 className="mb-1 text-sm font-semibold">{k} · {c}</h3><p>{txt}</p></article>))}</div>}
    </section>);
}
