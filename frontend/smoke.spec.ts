import { test, expect } from '@playwright/test';
test('shell loads and core screens render', async ({ page }) => {
  await page.goto('/');
  for (const n of ['Memory', 'History', 'Governance', 'Privacy', 'Evaluation', 'Audit']) await expect(page.getByRole('link', { name: n })).toBeVisible();
  await page.getByRole('link', { name: 'Audit' }).click(); await expect(page.getByRole('heading', { name: 'Audit log' })).toBeVisible();
  await page.getByRole('link', { name: 'Evaluation' }).click(); await expect(page.getByText('modelled').first()).toBeVisible();
});
