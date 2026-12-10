import { useEffect, useId, useRef, useState, type FormEvent, type KeyboardEvent } from 'react';
import { Button } from '../../components/ui/Button';
import { Icon } from '../../components/ui/Icon';

export const MIN_RATIONALE = 8;

export interface EditDraft {
  content: string;
  rationale: string;
}

interface ItemEditorProps {
  title: string;
  originalContent: string;
  initial: EditDraft;
  onSave: (draft: EditDraft) => void;
  onCancel: () => void;
}

/**
 * Inline editor. A rationale is mandatory so every manual change leaves an
 * explanation in the audit trail; validation is announced and focus moves to
 * the first invalid field.
 */
export function ItemEditor({ title, originalContent, initial, onSave, onCancel }: ItemEditorProps) {
  const [content, setContent] = useState(initial.content);
  const [rationale, setRationale] = useState(initial.rationale);
  const [submitted, setSubmitted] = useState(false);

  const contentRef = useRef<HTMLTextAreaElement>(null);
  const rationaleRef = useRef<HTMLTextAreaElement>(null);
  const contentId = useId();
  const rationaleId = useId();
  const contentErrId = `${contentId}-err`;
  const rationaleHintId = `${rationaleId}-hint`;
  const rationaleErrId = `${rationaleId}-err`;

  useEffect(() => {
    contentRef.current?.focus();
  }, []);

  const trimmed = content.trim();
  const contentError = !trimmed
    ? 'Memory text can’t be empty.'
    : trimmed === originalContent.trim()
      ? 'Change the text before saving.'
      : null;
  const rationaleError =
    rationale.trim().length < MIN_RATIONALE
      ? `Add a rationale of at least ${MIN_RATIONALE} characters so reviewers know why this changed.`
      : null;

  const submit = (e?: FormEvent) => {
    e?.preventDefault();
    setSubmitted(true);
    if (contentError) return contentRef.current?.focus();
    if (rationaleError) return rationaleRef.current?.focus();
    onSave({ content: trimmed, rationale: rationale.trim() });
  };

  const onKeyDown = (e: KeyboardEvent<HTMLFormElement>) => {
    if (e.key === 'Escape') {
      e.stopPropagation();
      onCancel();
    } else if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) {
      submit();
    }
  };

  const showContentError = submitted && contentError;
  const showRationaleError = submitted && rationaleError;

  return (
    <form onSubmit={submit} onKeyDown={onKeyDown} noValidate aria-label={`Edit ${title}`} className="space-y-3">
      <div>
        <label htmlFor={contentId} className="mb-1 block text-xs font-semibold">
          Memory text
        </label>
        <textarea
          ref={contentRef}
          id={contentId}
          value={content}
          onChange={(e) => setContent(e.target.value)}
          rows={4}
          aria-invalid={!!showContentError}
          aria-describedby={showContentError ? contentErrId : undefined}
          className="w-full rounded-md border px-3 py-2 text-sm leading-relaxed"
        />
        {showContentError && (
          <p id={contentErrId} role="alert" className="mt-1 text-xs font-medium text-danger">
            {contentError}
          </p>
        )}
      </div>

      <div>
        <label htmlFor={rationaleId} className="mb-1 block text-xs font-semibold">
          Rationale <span className="font-normal text-muted">(required)</span>
        </label>
        <textarea
          ref={rationaleRef}
          id={rationaleId}
          value={rationale}
          onChange={(e) => setRationale(e.target.value)}
          rows={2}
          required
          aria-required="true"
          aria-invalid={!!showRationaleError}
          aria-describedby={showRationaleError ? `${rationaleHintId} ${rationaleErrId}` : rationaleHintId}
          placeholder="Why is this changing? e.g. User corrected this in session 5."
          className="w-full rounded-md border px-3 py-2 text-sm"
        />
        <p id={rationaleHintId} className="mt-1 text-xs text-muted">
          Recorded on the new commit and visible in History and Audit.
        </p>
        {showRationaleError && (
          <p id={rationaleErrId} role="alert" className="mt-1 text-xs font-medium text-danger">
            {rationaleError}
          </p>
        )}
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <Button type="submit" variant="primary">
          <Icon name="check" /> Save edit
        </Button>
        <Button onClick={onCancel}>Cancel</Button>
        <span className="text-xs text-muted">Ctrl/⌘ + Enter to save · Esc to cancel</span>
      </div>
    </form>
  );
}
