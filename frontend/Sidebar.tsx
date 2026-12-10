import { useMemo } from 'react';
import { NavLink, useLocation } from 'react-router-dom';
import { useConflicts } from '../../api/hooks';
import { cn } from '../../lib/cn';
import { useScope } from '../../hooks/useScope';
import { Icon, type IconName } from '../ui/Icon';

const NAV: { to: string; label: string; icon: IconName }[] = [
  { to: '/memory', label: 'Memory', icon: 'memory' },
  { to: '/history', label: 'History', icon: 'history' },
  { to: '/governance', label: 'Governance', icon: 'governance' },
  { to: '/privacy', label: 'Privacy', icon: 'privacy' },
  { to: '/evaluation', label: 'Evaluation', icon: 'evaluation' },
  { to: '/audit', label: 'Audit', icon: 'audit' },
];

export function Sidebar() {
  const { search } = useLocation();
  const { sessionId } = useScope();
  const conflicts = useConflicts(sessionId);
  const pending = conflicts.data?.length ?? 0;

  // Keep session/branch when navigating, but drop the open-commit deep link.
  const carried = useMemo(() => {
    const p = new URLSearchParams(search);
    p.delete('commit');
    p.delete('item');
    const s = p.toString();
    return s ? `?${s}` : '';
  }, [search]);

  return (
    <aside className="sticky top-0 flex h-screen w-16 shrink-0 flex-col border-r border-line bg-surface lg:w-60">
      <div className="flex h-14 items-center gap-2.5 px-4">
        <span
          aria-hidden="true"
          className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-accent text-accent-fg"
        >
          <Icon name="history" size={18} />
        </span>
        <span className="sr-only text-base font-semibold tracking-tight lg:not-sr-only">ContextForge</span>
      </div>

      <nav aria-label="Primary" className="flex-1 overflow-y-auto px-2 py-2">
        <ul className="space-y-1">
          {NAV.map((item) => (
            <li key={item.to}>
              <NavLink
                to={{ pathname: item.to, search: carried }}
                title={item.label}
                className={({ isActive }) =>
                  cn(
                    'relative flex min-h-10 items-center justify-center gap-3 rounded-md px-3 text-sm font-medium transition-colors lg:justify-start',
                    isActive ? 'bg-accent-soft text-accent-soft-fg' : 'text-muted hover:bg-raised hover:text-fg',
                  )
                }
              >
                <Icon name={item.icon} size={18} />
                <span className="sr-only lg:not-sr-only">{item.label}</span>
                {item.to === '/governance' && pending > 0 && (
                  <span className="absolute right-1.5 top-1.5 flex min-w-5 items-center justify-center rounded-full bg-warning-soft px-1 text-xs font-semibold text-warning ring-1 ring-warning lg:static lg:ml-auto">
                    <span aria-hidden="true">{pending}</span>
                    <span className="sr-only">{pending} pending conflicts</span>
                  </span>
                )}
              </NavLink>
            </li>
          ))}
        </ul>
      </nav>
    </aside>
  );
}
