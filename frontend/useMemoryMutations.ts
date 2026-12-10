import { useMutation, useQueryClient } from '@tanstack/react-query';
import { api, ApiError } from '../../api/client';
import { keys } from '../../api/hooks';
import type { MemoryItem, Retention } from '../../api/types';
import { useToast } from '../../components/ui/Toast';

/**
 * Shared cache helpers. Rollback is per item (not a whole-list snapshot) so a
 * failure never clobbers another item's in-flight optimistic change.
 */
function useItemCache(sessionId: string, branchId: string) {
  const qc = useQueryClient();
  const key = keys.memory(sessionId, branchId);

  const patch = (id: string, fn: (item: MemoryItem) => MemoryItem) =>
    qc.setQueryData<MemoryItem[]>(key, (old) => old?.map((i) => (i.id === id ? fn(i) : i)));

  return {
    qc,
    key,
    patch,
    replace: (item: MemoryItem) => patch(item.id, () => item),
    restore: (item: MemoryItem) => patch(item.id, () => ({ ...item, pending: undefined })),
    snapshot: (id: string) => qc.getQueryData<MemoryItem[]>(key)?.find((i) => i.id === id),
  };
}

interface RollbackContext {
  previous?: MemoryItem;
}

/** Optimistic: the control flips immediately; reverts (with a toast) if the server refuses. */
export function useSetRetention(sessionId: string, branchId: string) {
  const { qc, key, patch, replace, restore, snapshot } = useItemCache(sessionId, branchId);
  const toast = useToast();

  return useMutation<MemoryItem, ApiError, { id: string; retention: Retention }, RollbackContext>({
    mutationFn: ({ id, retention }) => api.setRetention(id, retention),
    onMutate: async ({ id, retention }) => {
      await qc.cancelQueries({ queryKey: key });
      const previous = snapshot(id);
      patch(id, (i) => ({ ...i, retention, pending: true }));
      return { previous };
    },
    onError: (err, _vars, ctx) => {
      if (ctx?.previous) restore(ctx.previous);
      else void qc.invalidateQueries({ queryKey: key });
      toast.push({ tone: 'danger', title: 'Retention change was reverted', description: err.message });
    },
    onSuccess: (item) => replace(item),
  });
}

/** Optimistic: shows the edited text at once; reverts and reports if the save fails. */
export function useEditMemory(sessionId: string, branchId: string) {
  const { qc, key, patch, replace, restore, snapshot } = useItemCache(sessionId, branchId);
  const toast = useToast();

  return useMutation<MemoryItem, ApiError, { id: string; content: string; rationale: string }, RollbackContext>({
    mutationFn: ({ id, content, rationale }) => api.editMemory(id, { content, rationale }),
    onMutate: async ({ id, content }) => {
      await qc.cancelQueries({ queryKey: key });
      const previous = snapshot(id);
      patch(id, (i) => ({
        ...i,
        content,
        trust: 'user',
        version: i.version + 1,
        updatedAt: new Date().toISOString(),
        pending: true,
      }));
      return { previous };
    },
    onError: (err, _vars, ctx) => {
      if (ctx?.previous) restore(ctx.previous);
      else void qc.invalidateQueries({ queryKey: key });
      toast.push({ tone: 'danger', title: 'Edit was not saved', description: err.message, duration: 10_000 });
    },
    onSuccess: (item) => replace(item),
  });
}

/**
 * Trim and expand are rewritten server-side, so the result can't be predicted
 * client-side. They show a pending state and swap in the server's text on success.
 */
export function useRewriteMemory(sessionId: string, branchId: string, kind: 'trim' | 'expand') {
  const { replace } = useItemCache(sessionId, branchId);
  const toast = useToast();

  return useMutation<MemoryItem, ApiError, string>({
    mutationFn: (id) => (kind === 'trim' ? api.trimMemory(id) : api.expandMemory(id)),
    onSuccess: (item) => replace(item),
    onError: (err) =>
      toast.push({
        tone: 'danger',
        title: kind === 'trim' ? 'Couldn’t trim this item' : 'Couldn’t expand this item',
        description: err.message,
      }),
  });
}
