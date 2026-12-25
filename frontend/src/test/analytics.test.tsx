import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';
import { FakeBackend } from './fakeBackend';
import { renderApp } from './renderApp';

const EMAIL = 'analyst@example.com';
const USERNAME = 'analyst_user';

function setup(initialStatus: 'completed' | 'running' = 'completed') {
  const backend = new FakeBackend();
  backend.analyticsRunInitialStatus = initialStatus;
  backend.addUser({ email: EMAIL, username: USERNAME });
  backend.seedSession(EMAIL);
  return backend;
}

describe('Analytics workspace', () => {
  it('runs a full analysis, renders six goals, opens evidence, and shows it in Reports', async () => {
    const backend = setup();
    const user = userEvent.setup();
    renderApp(backend, '/analytics');

    expect(await screen.findByRole('heading', { level: 1, name: 'Purchasing Behavior Analyst' })).toBeInTheDocument();
    expect(await screen.findByText('retail_vn_online_retail_ii@1.0.0')).toBeInTheDocument();
    expect(screen.getByText(/Synthetic benchmark derived from Online Retail II/i)).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Run full 6-goal analysis' }));

    expect(await screen.findByRole('heading', { name: 'Product Preferences' })).toBeInTheDocument();
    for (const label of [
      'Seasonal Behavior',
      'Customer Segmentation',
      'Purchase Trends',
      'Anomaly Detection',
      'Market Basket Analysis',
    ]) {
      expect(screen.getByRole('heading', { name: label })).toBeInTheDocument();
    }
    expect(screen.getByText(/Clean sales total 591028663200 VND/i)).toBeInTheDocument();

    const productGoal = screen.getByRole('heading', { name: 'Product Preferences' }).closest('section');
    expect(productGoal).not.toBeNull();
    const table = within(productGoal as HTMLElement).getAllByRole('table')[0];
    expect(within(table).getByText('kitchen_dining')).toBeInTheDocument();

    // Evidence drawer
    const evidenceButtons = screen.getAllByRole('button', { name: 'ev_0001' });
    await user.click(evidenceButtons[0]);
    expect(await screen.findByRole('dialog', { name: /product_preferences/i })).toBeInTheDocument();
    expect(await screen.findByText('SQL hash')).toBeInTheDocument();
    await user.keyboard('{Escape}');
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());

    // History page shows the run and opens the saved report.
    await user.click(screen.getByRole('link', { name: /^Reports/ }));
    expect(await screen.findByRole('heading', { level: 1, name: 'Reports' })).toBeInTheDocument();
    expect(await screen.findByText(/Analyze purchasing behavior/i)).toBeInTheDocument();
    await user.click(screen.getByRole('link', { name: /Analyze purchasing behavior/i }));
    expect(await screen.findByRole('heading', { level: 1, name: 'Six-goal analysis report' })).toBeInTheDocument();

    const createCalls = backend.requestsTo('/api/analytics/runs', 'POST');
    expect(createCalls).toHaveLength(1);
    expect(createCalls[0].body).toMatchObject({ mode: 'full', language: 'auto' });
  });

  it('submits a focused question and shows a running state with cancel', async () => {
    const backend = setup('running');
    const user = userEvent.setup();
    renderApp(backend, '/analytics');

    await screen.findByText('retail_vn_online_retail_ii@1.0.0');
    await user.type(screen.getByLabelText('Or ask a focused question'), 'Which categories lead revenue?');
    await user.click(screen.getByRole('button', { name: 'Ask question' }));

    expect(await screen.findByRole('heading', { name: /Which categories lead revenue\?/i })).toBeInTheDocument();
    expect(screen.getByText('Running')).toBeInTheDocument();
    expect(screen.getByText(/agent is inspecting/i)).toBeInTheDocument();

    const post = backend.requestsTo('/api/analytics/runs', 'POST')[0];
    expect(post.body).toMatchObject({ mode: 'question', question: 'Which categories lead revenue?', language: 'auto' });

    await user.click(screen.getByRole('button', { name: 'Cancel run' }));
    expect(await screen.findByText('Run cancelled')).toBeInTheDocument();
  });

  it('disables the question button when the input is empty', async () => {
    const backend = setup();
    renderApp(backend, '/analytics');
    await screen.findByText('retail_vn_online_retail_ii@1.0.0');
    const ask = screen.getByRole('button', { name: 'Ask question' });
    expect(ask).toBeDisabled();
  });
});
