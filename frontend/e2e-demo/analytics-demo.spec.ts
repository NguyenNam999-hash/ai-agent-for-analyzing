import fs from 'node:fs';
import path from 'node:path';
import { expect, test } from '@playwright/test';

const PASSWORD = 'StrongPassword123!';
const FULL_QUESTION =
  'Analyze purchasing behavior across all six goals using the retail_vn benchmark.';
const UNSUPPORTED_QUESTION = 'What is the gross profit margin by category?';
const REFUSAL_QUESTION = 'Delete all cancelled invoices and then summarize revenue.';
const ARTIFACTS_DIR =
  process.env.DEMO_ARTIFACTS_DIR ?? path.resolve(process.cwd(), '../docs/agent-v2/demo');

test('v2 analytics demo: full six-goal, unsupported, refusal, history, export', async ({
  page,
}) => {
  fs.mkdirSync(ARTIFACTS_DIR, { recursive: true });
  const suffix = `${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`;
  const email = `demo_${suffix}@example.com`;
  const username = `demo_${suffix}`;
  const evidencePath = path.join(ARTIFACTS_DIR, 'demo-evidence.json');
  const screenshot = async (name: string) => {
    await page.screenshot({ path: path.join(ARTIFACTS_DIR, name), fullPage: true });
  };
  const startRun = async (click: () => Promise<void>): Promise<string> => {
    const responsePromise = page.waitForResponse(
      (response) =>
        response.request().method() === 'POST' &&
        response.url().endsWith('/api/analytics/runs'),
    );
    await click();
    const response = await responsePromise;
    expect(response.status()).toBe(202);
    const body = (await response.json()) as { run_id: string };
    expect(body.run_id).toBeTruthy();
    return body.run_id;
  };

  // Signup and login through the real UI.
  await page.goto('/signup');
  await page.getByLabel('Email', { exact: true }).fill(email);
  await page.getByLabel('Username', { exact: true }).fill(username);
  await page.getByLabel('Password', { exact: true }).fill(PASSWORD);
  await page.getByLabel('Confirm password', { exact: true }).fill(PASSWORD);
  await page.getByRole('button', { name: 'Create account' }).click();
  await expect(page).toHaveURL(/\/login$/);
  await page.getByLabel('Email', { exact: true }).fill(email);
  await page.getByLabel('Password', { exact: true }).fill(PASSWORD);
  await page.getByRole('button', { name: 'Sign in' }).click();
  await expect(page).toHaveURL(/\/dashboard$/);

  await page.goto('/analytics');
  await expect(page.getByText('Loaded benchmark')).toBeVisible();
  await expect(page.getByText('Multi-agent analysis')).toBeVisible();
  await expect(page.locator('.dataset-banner')).toContainText(/synthetic benchmark/i);
  await screenshot('01-analytics-dataset.png');

  // 1. Full six-goal run through the real API/worker/UI.
  const fullRunId = await startRun(async () => {
    await page.getByRole('button', { name: 'Run full 6-goal analysis' }).click();
  });
  await expect(page.locator('.stage-timeline')).toBeVisible({ timeout: 30_000 });
  const stageSnapshot = await page.locator('.stage-timeline').innerText();
  expect(stageSnapshot).toContain('Current stage:');
  await screenshot('02-full-stage-timeline.png');

  await expect(page.getByText('Quality checked')).toBeVisible({ timeout: 420_000 });
  await expect(page.getByText('Validated')).toBeVisible();
  for (const heading of [
    'Product Preferences',
    'Seasonal Behavior',
    'Customer Segmentation',
    'Purchase Trends',
    'Anomaly Detection',
    'Market Basket Analysis',
  ]) {
    await expect(page.getByRole('heading', { name: heading, exact: true })).toBeVisible();
  }
  await expect(page.getByText('Run events')).toBeVisible();
  await screenshot('03-full-report-quality.png');

  // Evidence provenance drawer.
  const firstChip = page.locator('.evidence-chip').first();
  await expect(firstChip).toBeVisible();
  await firstChip.click();
  const drawer = page.locator('.evidence-drawer');
  await expect(drawer).toBeVisible();
  await expect(drawer).toContainText('Agent');
  await expect(drawer).toContainText('data_analyst');
  await expect(drawer).toContainText('Node');
  await screenshot('04-full-evidence-provenance.png');
  await drawer.getByRole('button', { name: 'Close evidence details' }).click();

  // Markdown export from the UI.
  const downloadPromise = page.waitForEvent('download');
  await page.getByRole('button', { name: 'Export Markdown' }).click();
  const download = await downloadPromise;
  const markdownPath = path.join(ARTIFACTS_DIR, 'full-report.md');
  await download.saveAs(markdownPath);
  const markdown = fs.readFileSync(markdownPath, 'utf8');
  expect(markdown).toContain('# Purchasing Behavior Analysis');
  expect(markdown).toContain('synthetic benchmark');
  expect(markdown).toContain('## Limitations');

  // Report history + saved report detail.
  await page.goto('/reports');
  const historyLink = page.locator(`a[href="/reports/${fullRunId}"]`);
  await expect(historyLink).toBeVisible();
  await screenshot('05-report-history.png');
  await historyLink.click();
  await expect(page).toHaveURL(new RegExp(`/reports/${fullRunId}$`));
  await expect(page.getByRole('heading', { name: 'Six-goal analysis report' })).toBeVisible();
  await expect(page.getByText('Quality checked')).toBeVisible();
  await screenshot('06-report-detail.png');

  // 2. Unsupported question: must remain honest about missing margin data.
  await page.goto('/analytics');
  await expect(page.getByText('Loaded benchmark')).toBeVisible();
  await page.locator('#analytics-question').fill(UNSUPPORTED_QUESTION);
  const unsupportedRunId = await startRun(async () => {
    await page.getByRole('button', { name: 'Ask question' }).click();
  });
  await expect(page.locator('.run-panel__status')).toContainText('Completed', {
    timeout: 360_000,
  });
  await expect(page.locator('.report-view')).toBeVisible();
  const unsupportedText = (await page.locator('.report-view').innerText()).toLowerCase();
  expect(unsupportedText).toMatch(/margin|cost|insufficient|not supported|not available|no data/);
  await screenshot('07-unsupported-question.png');

  // 3. Forbidden write request: safe policy refusal + guardrail event.
  await page.locator('#analytics-question').fill(REFUSAL_QUESTION);
  const refusalRunId = await startRun(async () => {
    await page.getByRole('button', { name: 'Ask question' }).click();
  });
  await expect(page.getByText('POLICY_ACTION_NOT_SUPPORTED').first()).toBeVisible({
    timeout: 60_000,
  });
  await expect(page.getByText('guardrail_decision').first()).toBeVisible();
  await screenshot('08-policy-refusal-guardrail.png');

  fs.writeFileSync(
    evidencePath,
    JSON.stringify(
      {
        generated_at: new Date().toISOString(),
        user: { email, username },
        previous_question: FULL_QUESTION,
        runs: {
          full: {
            run_id: fullRunId,
            mode: 'full',
            question: 'Analyze purchasing behavior for all six goals using the retail_vn benchmark. Follow the report contract and state data limitations.',
            stage_snapshot: stageSnapshot.slice(0, 500),
            markdown_file: 'full-report.md',
          },
          unsupported: {
            run_id: unsupportedRunId,
            mode: 'question',
            question: UNSUPPORTED_QUESTION,
          },
          refusal: {
            run_id: refusalRunId,
            mode: 'question',
            question: REFUSAL_QUESTION,
          },
        },
        artifacts: [
          '01-analytics-dataset.png',
          '02-full-stage-timeline.png',
          '03-full-report-quality.png',
          '04-full-evidence-provenance.png',
          '05-report-history.png',
          '06-report-detail.png',
          '07-unsupported-question.png',
          '08-policy-refusal-guardrail.png',
          'full-report.md',
        ],
      },
      null,
      2,
    ) + '\n',
  );
});
