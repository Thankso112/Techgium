import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from 'react';
import { cn } from '../../lib/cn';
import { Button } from './Button';
import { Icon, type IconName } from './Icon';

export type ToastTone = 'info' | 'success' | 'warning' | 'danger';

export interface ToastInput {
  /** Reusing an id replaces the existing toast instead of stacking a duplicate. */
  id?: string;
  title: string;
  description?: string;
  tone?: ToastTone;
  /** ms before auto-dismiss. 0 = stays until dismissed. Default 7000. */
  duration?: number;
  action?: { label: string; onClick: () => void };
}

interface ToastItemData extends ToastInput {
  id: string;
}

interface ToastApi {
  push: (toast: ToastInput) => string;
  dismiss: (id: string) => void;
}

const ToastContext = createContext<ToastApi | null>(null);

export function useToast(): ToastApi {
  const ctx = useContext(ToastContext);
  if (!ctx) throw new Error('useToast must be used inside <ToastProvider>');
  return ctx;
}

const MAX_VISIBLE = 4;

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<ToastItemData[]>([]);
  const counter = useRef(0);

  const dismiss = useCallback((id: string) => {
    setToasts((list) => list.filter((t) => t.id !== id));
  }, []);

  const push = useCallback((toast: ToastInput) => {
    const id = toast.id ?? `toast-${++counter.current}`;
    setToasts((list) => [...list.filter((t) => t.id !== id), { ...toast, id }]);
    return id;
  }, []);

  const api = useMemo(() => ({ push, dismiss }), [push, dismiss]);

  return (
    <ToastContext.Provider value={api}>
      {children}
      {/* Polite live region: announced without stealing focus or interrupting. */}
      <div
        aria-live="polite"
        aria-atomic="false"
        aria-relevant="additions"
        aria-label="Notifications"
        role="region"
        className="pointer-events-none fixed bottom-4 right-4 z-[60] flex w-[calc(100%-2rem)] max-w-sm flex-col gap-2"
      >
        {toasts.slice(-MAX_VISIBLE).map((t) => (
          <ToastItem key={t.id} toast={t} onDismiss={dismiss} />
        ))}
      </div>
    </ToastContext.Provider>
  );
}

const toneStyles: Record<ToastTone, { border: string; icon: IconName; iconColor: string }> = {
  info: { border: 'border-l-info', icon: 'info', iconColor: 'text-info' },
  success: { border: 'border-l-success', icon: 'check', iconColor: 'text-success' },
  warning: { border: 'border-l-warning', icon: 'alert', iconColor: 'text-warning' },
  danger: { border: 'border-l-danger', icon: 'alert', iconColor: 'text-danger' },
};

function ToastItem({ toast, onDismiss }: { toast: ToastItemData; onDismiss: (id: string) => void }) {
  const [paused, setPaused] = useState(false);
  const duration = toast.duration ?? 7000;
  const tone = toneStyles[toast.tone ?? 'info'];

  useEffect(() => {
    if (paused || duration === 0) return;
    const timer = setTimeout(() => onDismiss(toast.id), duration);
    return () => clearTimeout(timer);
  }, [paused, duration, toast.id, onDismiss]);

  return (
    <div
      onMouseEnter={() => setPaused(true)}
      onMouseLeave={() => setPaused(false)}
      onFocus={() => setPaused(true)}
      onBlur={() => setPaused(false)}
      className={cn(
        'pointer-events-auto flex animate-toast-in items-start gap-3 rounded-lg border border-l-4 border-line bg-surface p-3 shadow-lg',
        tone.border,
      )}
    >
      <span className={cn('mt-0.5 shrink-0', tone.iconColor)}>
        <Icon name={tone.icon} size={18} />
      </span>
      <div className="min-w-0 flex-1">
        <p className="text-sm font-semibold">{toast.title}</p>
        {toast.description && <p className="mt-0.5 text-sm text-muted">{toast.description}</p>}
        {toast.action && (
          <Button
            variant="secondary"
            className="mt-2"
            onClick={() => {
              toast.action?.onClick();
              onDismiss(toast.id);
            }}
          >
            {toast.action.label}
          </Button>
        )}
      </div>
      <Button variant="ghost" aria-label={`Dismiss: ${toast.title}`} onClick={() => onDismiss(toast.id)}>
        <Icon name="x" />
      </Button>
    </div>
  );
}
