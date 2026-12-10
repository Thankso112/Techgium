// NOTE: Not included in the Part C zip. Reconstructed from how AuditView / HealthPanel / the tests call it.
import type { AuditEntry, AuditFilter, BranchHealth } from './types';

const has = (haystack: string | undefined, needle: string) =>
  (haystack ?? '').toLowerCase().includes(needle.trim().toLowerCase());

/** Pure client-side filter. Dates compare the yyyy-mm-dd part of the ISO string (time zones are ignored). */
export function filterAudit(rows: AuditEntry[], f: AuditFilter): AuditEntry[] {
  return rows.filter((r) => {
    if (f.decision && r.decision !== f.decision) return false;
    if (f.tier && r.tier !== f.tier) return false;
    if (f.commit && !has(r.commit, f.commit)) return false;
    if (f.actor && !has(r.actor, f.actor)) return false;
    const day = r.at.slice(0, 10);
    if (f.from && day < f.from) return false;
    if (f.to && day > f.to) return false;
    if (f.q && f.q.trim()) {
      const blob = [r.rationale, r.before, r.after, r.commit, r.actor, r.decision, r.tier].join(' ');
      if (!has(blob, f.q)) return false;
    }
    return true;
  });
}

const COLUMNS: (keyof AuditEntry)[] = [
  'id', 'at', 'decision', 'commit', 'tier', 'actor', 'rationale', 'sourceUrl', 'before', 'after',
];

/** RFC 4180 quoting, plus a leading apostrophe on values a spreadsheet could run as a formula. */
function csvCell(value: unknown): string {
  let s = value === undefined || value === null ? '' : String(value);
  if (/^[=+\-@\t\r]/.test(s)) s = `'${s}`;
  return /[",\n\r]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
}

export function toCsv(rows: AuditEntry[]): string {
  const lines = [COLUMNS.join(',')];
  for (const r of rows) lines.push(COLUMNS.map((c) => csvCell(r[c])).join(','));
  return lines.join('\r\n');
}

export function toJson(rows: AuditEntry[]): string {
  return JSON.stringify(rows, null, 2);
}

/** Triggers a browser download. */
export function download(filename: string, mime: string, content: string): void {
  const url = URL.createObjectURL(new Blob([content], { type: `${mime};charset=utf-8` }));
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 0);
}

/**
 * Fallback branch health, used only when the API does not send `score`:
 * 40% coverage + 30% freshness (30 days or more stale = 0) + 30% conflicts (5 or more open = 0).
 * These weights are documented in the Part C README; they are not validated.
 */
export function healthScore(h: Pick<BranchHealth, 'coverage' | 'stalenessDays' | 'openConflicts'>): number {
  const clamp = (n: number) => Math.min(1, Math.max(0, n));
  const coverage = clamp(h.coverage);
  const freshness = clamp(1 - h.stalenessDays / 30);
  const conflicts = clamp(1 - h.openConflicts / 5);
  return Math.round(100 * (0.4 * coverage + 0.3 * freshness + 0.3 * conflicts));
}
