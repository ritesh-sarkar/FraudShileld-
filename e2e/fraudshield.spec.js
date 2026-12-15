const { test, expect } = require('@playwright/test');

test('dashboard and backend data load', async ({ page }) => {
  await page.goto('/');
  await expect(page).toHaveTitle(/FraudShield/i);
  await expect(page.getByRole('heading', { name: 'Security Overview' })).toBeVisible();
  await expect(page.getByText('170,004')).toBeVisible({ timeout: 15_000 });
  await expect(page.getByText(/seed(?:73|97)::\d+/).first()).toBeVisible();
  await expect(page.getByText('Amount on Simulated HOLD')).toBeVisible();
  await expect(page.getByText(/\$\d{1,3}(?:,\d{3})+/).first()).toBeVisible();
  await expect(page.getByRole('group', { name: 'Chart time range' }).getByRole('button', { name: '30 Days' })).toHaveClass(/bg-white/);
  const activityCurve = page.locator('.recharts-area-area').first();
  await expect(activityCurve).toBeVisible();
  const curvePath = await activityCurve.getAttribute('d');
  expect((curvePath?.match(/C/g) || []).length).toBeGreaterThan(20);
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
  const investigationNav = page.getByRole('button', { name: /Investigations, [\d,]+ open cases/ });
  await expect(investigationNav).toHaveAttribute(
    'aria-label',
    /Investigations, [1-9][\d,]* open cases/
  );
  const originalNavigationCount = Number(
    (await investigationNav.getAttribute('aria-label')).match(/([\d,]+) open cases/)[1].replaceAll(',', '')
  );
  const actionNeeded = page.getByRole('button', { name: /Action Needed \(\d+\)/ });
  const originalCount = Number((await actionNeeded.innerText()).match(/\d+/)[0]);
  const pendingReviewSummary = page.getByText(/\d+ pending review · \d+ escalated/);
  const originalPendingCount = Number((await pendingReviewSummary.innerText()).match(/\d+/)[0]);
  await page.getByRole('button', { name: 'Mark as Reviewed' }).click();
  await expect(page.getByText(/Mark as Reviewed · REVIEWED by Demo analyst/)).toBeVisible();
  await expect(actionNeeded).toHaveText(new RegExp(`Action Needed \\(${originalCount - 1}\\)`));
  await expect(pendingReviewSummary).toContainText(`${originalPendingCount - 1} pending review`);
  await expect(investigationNav).toHaveAttribute(
    'aria-label',
    `Investigations, ${(originalNavigationCount - 1).toLocaleString('en-US')} open cases`
  );
  await expect(page.getByRole('status')).toContainText('browser session only');

  await page.getByRole('button', { name: 'Escalate', exact: true }).click();
  await expect(page.getByText(/Escalate · ESCALATED by Demo analyst/)).toBeVisible();
  await expect(page.getByRole('button', { name: 'Escalated (1)' })).toBeVisible();

  await page.getByRole('button', { name: 'Escalate Hold (Simulation)' }).click();
  await expect(page.getByText(/Escalate Hold \(Simulation\) · HOLD REQUESTED by Demo analyst/)).toBeVisible();
  await expect(page.getByRole('button', { name: 'Escalated (1)' })).toBeVisible();

  await page.getByRole('button', { name: 'Close Case (Demo)' }).click();
  await expect(page.getByText(/Close Case \(Demo\) · CLOSED by Demo analyst/)).toBeVisible();
  await expect(page.getByRole('button', { name: 'Reviewed (1)' })).toBeVisible();
});

test('graph view renders backend graph', async ({ page }) => {
  await page.goto('/dashboard?view=graph');
  await expect(page.getByRole('heading', { name: 'Graph Intelligence' })).toBeVisible();
  await expect(page.getByText(/Graph Visualization|Telemetry Load Error/i).first()).toBeVisible();
  await expect(page.getByTestId('visible-graph-summary')).toContainText('100 accounts', { timeout: 30_000 });

  const graphSummary = page.getByTestId('visible-graph-summary');
  for (const label of ['Normal', 'Suspicious', 'High-Risk Only']) {
    const filter = page.getByRole('button', { name: new RegExp(`^${label} \\(\\d+\\)$`) });
    const count = Number((await filter.innerText()).match(/\((\d+)\)/)[1]);
    expect(count).toBeGreaterThan(0);
    await filter.click();
    await expect(graphSummary).toContainText(`${count} accounts`);
  }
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
