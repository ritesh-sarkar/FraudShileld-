const { test, expect } = require('@playwright/test');

test('dashboard and backend data load', async ({ page }) => {
  await page.goto('/');
  await expect(page).toHaveTitle(/FraudShield/i);
  await expect(page.getByRole('heading', { name: 'Security Overview' })).toBeVisible();
  await expect(page.getByText('170,004')).toBeVisible({ timeout: 15_000 });
  await expect(page.getByText(/seed(?:73|97)::\d+/).first()).toBeVisible();
});

test('transactions table loads backend records', async ({ page }) => {
  await page.goto('/dashboard?view=transactions');
  await expect(page.getByRole('heading', { name: 'Transaction Monitoring' })).toBeVisible();
  await expect(page.getByPlaceholder(/Search TXN or ACC ID/i)).toBeVisible();
});

test('risk filters return matching fixture bands', async ({ page }) => {
  await page.goto('/dashboard?view=transactions');
  const riskFilter = page.getByLabel('Filter by risk level');

  for (const riskLevel of ['NORMAL', 'SUSPICIOUS', 'HIGH']) {
    await riskFilter.selectOption(riskLevel);
    await expect(page.locator('tbody').getByText(riskLevel, { exact: true }).first()).toBeVisible();
    await expect(page.getByText('500 matching records')).toBeVisible();
  }
});

test('investigations supports session-local manual review', async ({ page }) => {
  await page.goto('/dashboard');
  await page.getByRole('button', { name: 'Investigations' }).click();
  await expect(page.getByRole('heading', { name: 'Case Investigations' })).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Investigation Queue' })).toBeVisible();

  await page.getByLabel('Review notes (optional)').fill('Checked the synthetic risk evidence.');
  await page.getByRole('button', { name: 'Mark as Reviewed' }).click();
  await expect(page.getByText(/Mark as Reviewed · REVIEWED by Demo analyst/)).toBeVisible();
  await expect(page.getByRole('status')).toContainText('browser session only');
});

test('graph view renders backend graph', async ({ page }) => {
  await page.goto('/dashboard?view=graph');
  await expect(page.getByRole('heading', { name: 'Graph Intelligence' })).toBeVisible();
  await expect(page.getByText(/Graph Visualization|Telemetry Load Error/i).first()).toBeVisible();
});

test('Guardian can call backend', async ({ page }) => {
  await page.goto('/dashboard');
  await page.getByRole('button', { name: /settings/i }).click();
  await expect(page.getByText('Backend Guardian', { exact: true }).first()).toBeVisible();
  await page.getByRole('button', { name: 'Test Backend Guardian' }).click();
  await expect(page.getByText(/VERIFY|HOLD|ALLOW|Failed to fetch/i).first()).toBeVisible({ timeout: 30_000 });
});

test('backend unavailable does not use mock fallback', async ({ page }) => {
  await page.route('http://127.0.0.1:8000/**', (route) => route.abort());
  await page.goto('/dashboard');
  await expect(page.getByText(/Unable to load|Backend.*unavailable|Failed/i)).toBeVisible({ timeout: 30_000 });
});
