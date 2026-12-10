import { useId } from 'react';
import { useScope } from '../../hooks/useScope';
import { useTheme } from '../../hooks/useTheme';
import { useConnectionState } from '../../providers/RealtimeProvider';
import type { ConnectionState } from '../../api/realtime';
import { cn } from '../../lib/cn';
import { Button } from '../ui/Button';
import { Icon } from '../ui/Icon';
import { Skeleton } from '../ui/States';

interface SelectFieldProps {
  label: string;
  value: string;
  onChange: (value: string) => void;
  options: { value: string; label: string }[];
  disabled?: boolean;
}

function SelectField({ label, value, onChange, options, disabled }: SelectFieldProps) {
  const id = useId();
  return (
    <div className="flex items-center gap-2">
      <label htmlFor={id} className="text-xs font-medium text-muted">
        {label}
      </label>
      <div className="relative">
        <select
          id={id}
          value={value}
          disabled={disabled}
          onChange={(e) => onChange(e.target.value)}
          className="h-9 max-w-[14rem] appearance-none truncate rounded-md border pl-3 pr-8 text-sm disabled:opacity-60"
        >
          {options.map((o) => (
            <option key={o.value} value={o.value}>
              {o.label}
            </option>
          ))}
        </select>
        <Icon
          name="chevronDown"
          className="pointer-events-none absolute right-2 top-1/2 -translate-y-1/2 text-muted"
        />
      </div>
    </div>
  );
}

const CONNECTION: Record<ConnectionState, { text: string; dot: string; tone: string }> = {
  live: { text: 'Live', dot: 'bg-success', tone: 'text-success' },
  connecting: { text: 'Connecting…', dot: 'bg-warning', tone: 'text-warning' },
  reconnecting: { text: 'Reconnecting…', dot: 'bg-warning', tone: 'text-warning' },
  closed: { text: 'Offline', dot: 'bg-danger', tone: 'text-danger' },
};

function ConnectionPill() {
  const state = useConnectionState();
  const c = CONNECTION[state];
  return (
    <span
      role="status"
      className={cn('inline-flex items-center gap-1.5 rounded-full bg-raised px-2.5 py-1 text-xs font-medium', c.tone)}
    >
      <span aria-hidden="true" className={cn('h-2 w-2 rounded-full', c.dot, state !== 'live' && 'animate-pulse')} />
      <span className="sr-only md:not-sr-only">
        <span className="sr-only">Live updates: </span>
        {c.text}
      </span>
    </span>
  );
}

function ThemeToggle() {
  const { theme, toggle } = useTheme();
  return (
    <Button variant="ghost" onClick={toggle} aria-pressed={theme === 'dark'} aria-label="Dark theme" title="Toggle dark theme">
      <Icon name={theme === 'dark' ? 'moon' : 'sun'} size={18} />
    </Button>
  );
}

export function Topbar() {
  const { sessions, session, branches, branch, setSession, setBranch } = useScope();

  return (
    <header className="sticky top-0 z-30 flex min-h-14 flex-wrap items-center gap-x-4 gap-y-2 border-b border-line bg-surface/95 px-4 py-2 backdrop-blur md:px-6">
      {sessions.isPending ? (
        <Skeleton className="h-9 w-48" />
      ) : sessions.isError ? (
        <Button onClick={() => void sessions.refetch()}>
          <Icon name="alert" /> Couldn’t load sessions. Retry
        </Button>
      ) : (
        <SelectField
          label="Session"
          value={session?.id ?? ''}
          onChange={setSession}
          options={(sessions.data ?? []).map((s) => ({ value: s.id, label: s.name }))}
        />
      )}

      {session &&
        (branches.isPending ? (
          <Skeleton className="h-9 w-44" />
        ) : branches.isError ? (
          <Button onClick={() => void branches.refetch()}>
            <Icon name="alert" /> Couldn’t load branches. Retry
          </Button>
        ) : (
          <SelectField
            label="Branch"
            value={branch?.id ?? ''}
            onChange={setBranch}
            options={(branches.data ?? []).map((b) => ({ value: b.id, label: b.name }))}
          />
        ))}

      <div className="ml-auto flex items-center gap-2">
        <ConnectionPill />
        <ThemeToggle />
      </div>
    </header>
  );
}
