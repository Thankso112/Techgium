import { render, screen, waitFor } from '@testing-library/react'; import userEvent from '@testing-library/user-event'; import { describe, expect, it, vi } from 'vitest';
import { axe } from 'vitest-axe'; import { MergeFlow, RollbackFlow, PrivacyCentre } from '../features/governance';
import { AuditView, HealthPanel, filterAudit, toCsv } from '../features/insights';
describe('merge conflict', () => {
  it('blocks completion until each conflict is resolved, and requires a note for "keep both"', async () => {
    const done = vi.fn(); render(<MergeFlow source="travel" target="main" onClose={() => {}} onDone={done} />);
    expect(await screen.findByText('reply_language')).toBeInTheDocument();
    const go = screen.getByRole('button', { name: /complete merge/i }); expect(go).toBeDisabled();
    await userEvent.click(screen.getByRole('button', { name: 'Keep both' })); expect(go).toBeDisabled();
    await userEvent.type(screen.getByLabelText(/note explaining/i), 'Both are valid'); expect(go).toBeEnabled();
    await userEvent.click(go); await waitFor(() => expect(done).toHaveBeenCalled());
  });
});
describe('rollback', () => {
  it('previews changes and needs explicit confirmation', async () => {
    const done = vi.fn(); render(<RollbackFlow commitId="c2" onClose={() => {}} onDone={done} />);
    expect(await screen.findByText('budget')).toBeInTheDocument();
    const btn = screen.getByRole('button', { name: /^roll back$/i }); expect(btn).toBeDisabled();
    await userEvent.click(screen.getByRole('checkbox')); await userEvent.click(btn); await waitFor(() => expect(done).toHaveBeenCalled());
  });
});
describe('purge', () => {
  it('explains "content destroyed, history kept" before purging', async () => {
    render(<PrivacyCentre />); await userEvent.click(await screen.findByRole('checkbox'));
    await userEvent.click(screen.getByRole('button', { name: /purge selected/i })); expect(await screen.findByText(/content destroyed, history kept/i)).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: /destroy content/i })); expect(await screen.findByText('[content destroyed]')).toBeInTheDocument();
  });
});
describe('audit', () => {
  const rows = [{ id: '1', at: '2026-12-01T10:00:00', decision: 'merge', commit: 'c4', tier: 'Keep', actor: 'a', rationale: 'say "hi", ok', before: 'x', after: 'y' }] as any;
  it('filters and exports escaped CSV', () => { expect(filterAudit(rows, { decision: 'purge' })).toHaveLength(0); expect(toCsv(rows)).toContain('"say ""hi"", ok"'); });
});
describe('accessibility (axe)', () => {
  it.each([['AuditView', <AuditView />], ['HealthPanel', <HealthPanel />]])('%s has no violations', async (_n, ui) => {
    const { container } = render(ui); await screen.findAllByRole('heading'); await waitFor(() => expect(container.querySelector('[aria-busy]')).toBeNull());
    expect((await axe(container)).violations).toHaveLength(0);
  });
});
