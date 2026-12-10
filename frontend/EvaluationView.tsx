import { Bar, BarChart, CartesianGrid, ErrorBar, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { useState } from 'react';
import type { EvaluationData } from './types';
import { Skeleton, ErrorBanner, primary } from '../governance/ui';
import { insightsApi } from './insightsApi'; import { t } from './i18n';
const Modelled = () => <span className="ml-2 rounded bg-amber-200 px-1.5 text-xs font-semibold text-amber-950">{t('eval.modelled')}</span>;
export function EvaluationView() {
  const [data, setData] = useState<EvaluationData>(); const [error, setError] = useState<Error>(); const [loading, setLoading] = useState(false);
  const run = (force = false) => { setLoading(true); setError(undefined); insightsApi.evaluation(force).then(setData).catch(setError).finally(() => setLoading(false)); };
  if (loading) return <section aria-labelledby="ev"><h2 id="ev" className="mb-1 text-lg font-semibold">{t('eval.title')}</h2><p className="mb-3 text-sm" role="status">Running the benchmark on the server. This takes about a minute.</p><Skeleton /></section>;
  if (error) return <ErrorBanner error={error} retry={() => run(true)} />;
  if (!data) return (
    <section aria-labelledby="ev"><h2 id="ev" className="mb-1 text-lg font-semibold">{t('eval.title')}</h2>
      <p className="mb-3 text-sm">Compares ContextForge with baseline memory strategies over 1,000 simulated turns, with 95% confidence intervals. The workload is synthetic, and anything simulated rather than measured is labelled “modelled”. Runs on the server and takes about a minute.</p>
      <button className={primary} onClick={() => run()}>Run benchmark</button></section>);
  return (
    <section aria-labelledby="ev"><h2 id="ev" className="mb-1 text-lg font-semibold">{t('eval.title')}</h2>
      <p className="mb-3 text-sm">Bars show the mean with a 95% confidence interval. Measured on a synthetic 1,000-turn workload; any value marked <Modelled /> is simulated, not measured. <button className="ml-2 underline" onClick={() => run(true)}>Run again</button></p>
      <div className="grid gap-4 md:grid-cols-2">{data.metrics.map(m => (
        <figure key={m.id} className="rounded border border-slate-300 p-3 dark:border-slate-600">
          <figcaption className="mb-1 font-medium">{m.label} ({m.unit}){m.points.some(p => p.modelled) && <Modelled />}</figcaption>
          <div className="h-56" role="img" aria-label={`${m.label}: ${m.points.map(p => `${p.system} ${p.value}${p.modelled ? ' (modelled)' : ''}`).join(', ')}`}>
            <ResponsiveContainer><BarChart data={m.points.map(p => ({ ...p, name: p.modelled ? `${p.system} (modelled)` : p.system, err: [p.value - p.lo, p.hi - p.value] }))}>
              <CartesianGrid strokeDasharray="3 3" /><XAxis dataKey="name" tick={{ fontSize: 11 }} /><YAxis /><Tooltip />
              <Bar dataKey="value" fill="#4338ca"><ErrorBar dataKey="err" stroke="#0f172a" /></Bar></BarChart></ResponsiveContainer></div></figure>))}</div>
      {data.overhead.length > 0 && <>
      <h3 className="mb-1 mt-6 font-semibold">Valuation/audit engine overhead</h3>
      <table className="w-full text-sm"><thead><tr className="text-left"><th>Component</th><th>ms (session total)</th></tr></thead><tbody>
        {data.overhead.map(o => <tr key={o.component} className="border-t border-slate-300"><td>{o.component}{o.modelled && <Modelled />}</td><td>{o.ms}</td></tr>)}
        <tr className="border-t-2 border-slate-500 font-semibold"><td>Total</td><td>{Math.round(data.overhead.reduce((s, o) => s + o.ms, 0) * 100) / 100}</td></tr></tbody></table></>}
      {data.ablation.length > 0 && <>
      <h3 className="mb-1 mt-6 font-semibold">Adaptive stopping vs fixed Top-k{data.ablation.some(a => a.modelled) && <Modelled />}</h3>
      <div className="h-64" role="img" aria-label="Quality by retrieval depth for adaptive stopping versus fixed Top-k">
        <ResponsiveContainer><LineChart data={data.ablation}><CartesianGrid strokeDasharray="3 3" /><XAxis dataKey="k" label={{ value: 'Memories retrieved (k)', position: 'insideBottom', offset: -2 }} /><YAxis /><Tooltip /><Legend />
          <Line dataKey="adaptive" name="Adaptive stopping" stroke="#4338ca" strokeWidth={2} /><Line dataKey="fixedTopK" name="Fixed Top-k" stroke="#b45309" strokeDasharray="5 4" strokeWidth={2} /></LineChart></ResponsiveContainer></div></>}
    </section>);
}
