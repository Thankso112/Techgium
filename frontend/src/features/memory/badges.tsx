import type { TrustLevel } from '../../api/types';
import { Badge, type BadgeTone } from '../../components/ui/Badge';
import { Icon, type IconName } from '../../components/ui/Icon';
import { cn } from '../../lib/cn';
import { percent } from '../../lib/format';

function level(value: number): { label: string; tone: BadgeTone; bars: number } {
  if (value >= 0.8) return { label: 'High', tone: 'success', bars: 3 };
  if (value >= 0.6) return { label: 'Medium', tone: 'warning', bars: 2 };
  return { label: 'Low', tone: 'danger', bars: 1 };
}

/** Number + word + bar glyph: never colour alone. */
export function ConfidenceBadge({ value }: { value: number }) {
  const l = level(value);
  return (
    <Badge
      tone={l.tone}
      title={`Model confidence that this memory is accurate: ${percent(value)}`}
      icon={
        <span aria-hidden="true" className="flex items-end gap-px">
          {[0, 1, 2].map((i) => (
            <span
              key={i}
              className={cn('w-1 rounded-sm bg-current', i >= l.bars && 'opacity-30')}
              style={{ height: 5 + i * 3 }}
            />
          ))}
        </span>
      }
    >
      <span className="sr-only">Confidence </span>
      {percent(value)} · {l.label}
    </Badge>
  );
}

const TRUST: Record<TrustLevel, { label: string; tone: BadgeTone; icon: IconName; hint: string }> = {
  verified: { label: 'Verified', tone: 'success', icon: 'shield', hint: 'Checked against an authoritative source' },
  user: { label: 'User-stated', tone: 'info', icon: 'check', hint: 'Stated or confirmed directly by the user' },
  inferred: { label: 'Inferred', tone: 'warning', icon: 'info', hint: 'Deduced by the agent, not confirmed' },
  unverified: { label: 'Unverified', tone: 'danger', icon: 'alert', hint: 'No supporting source yet' },
};

export function TrustBadge({ trust }: { trust: TrustLevel }) {
  const t = TRUST[trust];
  return (
    <Badge tone={t.tone} title={t.hint} icon={<Icon name={t.icon} size={12} />}>
      <span className="sr-only">Trust level: </span>
      {t.label}
    </Badge>
  );
}
