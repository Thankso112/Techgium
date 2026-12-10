import { useEffect, useId, useState, type KeyboardEvent } from 'react';
import type { Retention, RetentionMode } from '../../api/types';
import { Icon, type IconName } from '../../components/ui/Icon';
import { cn } from '../../lib/cn';

const DEFAULT_DECAY = 3;

const OPTIONS: { mode: RetentionMode; label: string; icon: IconName; hint: string }[] = [
  { mode: 'default', label: 'Default', icon: 'commit', hint: 'Follow the workspace retention policy' },
  { mode: 'pin', label: 'Pin', icon: 'pin', hint: 'Never decay or archive this item' },
  { mode: 'decay', label: 'Decay', icon: 'clock', hint: 'Archive after N sessions without use' },
  { mode: 'soft_forget', label: 'Soft-forget', icon: 'eyeOff', hint: 'Stop recalling it; keep for audit' },
];

interface RetentionControlProps {
  itemTitle: string;
  value: Retention;
  onChange: (next: Retention) => void;
}

/**
 * Native radios inside a fieldset: arrow keys, grouping and announcements come
 * from the platform. "Decay" reveals a sessions field.
 */
export function RetentionControl({ itemTitle, value, onChange }: RetentionControlProps) {
  const groupName = useId();
  const inputId = useId();
  const current = value.decayAfterSessions ?? DEFAULT_DECAY;
  const [draft, setDraft] = useState(String(current));

  useEffect(() => setDraft(String(current)), [current]);

  const choose = (mode: RetentionMode) => {
    if (mode === value.mode) return;
    onChange(mode === 'decay' ? { mode, decayAfterSessions: current } : { mode });
  };

  const commitDraft = () => {
    const n = Math.round(Number(draft));
    if (!Number.isFinite(n) || n < 1) {
      setDraft(String(current));
      return;
    }
    const clamped = Math.min(99, n);
    setDraft(String(clamped));
    if (clamped !== value.decayAfterSessions) onChange({ mode: 'decay', decayAfterSessions: clamped });
  };

  const onKeyDown = (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key === 'Enter') {
      e.preventDefault();
      commitDraft();
    }
  };

  return (
    <fieldset className="m-0 flex min-w-0 flex-wrap items-center gap-2 border-0 p-0">
      <legend className="sr-only">Retention policy for {itemTitle}</legend>
      <div className="inline-flex flex-wrap rounded-md border border-line-strong bg-surface p-0.5">
        {OPTIONS.map((o) => {
          const selected = value.mode === o.mode;
          return (
            <label
              key={o.mode}
              title={o.hint}
              className={cn(
                'flex min-h-8 cursor-pointer items-center gap-1 rounded px-2 text-xs font-medium transition-colors',
                'has-[:focus-visible]:outline has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-offset-1 has-[:focus-visible]:outline-ring',
                selected ? 'bg-accent text-accent-fg' : 'text-muted hover:bg-raised hover:text-fg',
              )}
            >
              <input
                type="radio"
                name={groupName}
                value={o.mode}
                checked={selected}
                onChange={() => choose(o.mode)}
                className="sr-only"
              />
              <Icon name={o.icon} size={13} />
              {o.label}
            </label>
          );
        })}
      </div>

      {value.mode === 'decay' && (
        <span className="inline-flex items-center gap-1.5 text-xs text-muted">
          <label htmlFor={inputId}>after</label>
          <input
            id={inputId}
            type="number"
            inputMode="numeric"
            min={1}
            max={99}
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            onBlur={commitDraft}
            onKeyDown={onKeyDown}
            className="h-8 w-16 rounded-md border px-2 text-sm"
          />
          <span>sessions</span>
        </span>
      )}
    </fieldset>
  );
}
