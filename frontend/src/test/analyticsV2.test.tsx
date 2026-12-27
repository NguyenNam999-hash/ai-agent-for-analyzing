import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';
import type { RunStatus } from '../api/types';
import { FakeBackend } from './fakeBackend';
import { renderApp } from './renderApp';

const EMAIL = 'v2-analyst@example.com';
const USERNAME = 'v2_analyst';

function setup(initialStatus: RunStatus = 'completed') {
  const backend = new FakeBackend();
  backend.analyticsRunInitialStatus = initialStatus;
  backend.addUser({ email: EMAIL, username: USERNAME });
  backend.seedSession(EMAIL);
  return backend;
}

describe('Analytics v2 stage and provenance UI', () => {
  it('shows quality badges, sanitized events, architecture banner and evidence provenance', async () => {
    const backend = setup('completed');
    const user = userEvent.setup();
    renderApp(backend, '/analytics');

    await screen.findByText('retail_vn_online_retail_ii@1.0.0');
    expect(screen.getByText('Multi-agent analysis')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Run full 6-goal analysis' }));
    expect(await screen.findByRole('heading', { name: 'Product Preferences' })).toBeInTheDocument();
    expect(screen.getByText('Quality checked')).toBeInTheDocument();
    expect(screen.getByText('Validated')).toBeInTheDocument();
    expect(await screen.findByRole('heading', { name: 'Run events' })).toBeInTheDocument();
    expect(await screen.findByText('quality_review')).toBeInTheDocument();
    expect(backend.requests.some((request) => request.path.endsWith('/events'))).toBe(true);

    const evidenceButtons = screen.getAllByRole('button', { name: 'ev_0001' });
    await user.click(evidenceButtons[0]);
    const drawer = await screen.findByRole('dialog', { name: /product_preferences/i });
    expect(within(drawer).getByText('Agent')).toBeInTheDocument();
    expect(within(drawer).getByText('Node')).toBeInTheDocument();
    expect(within(drawer).getAllByText('data_analyst').length).toBeGreaterThanOrEqual(2);

    await user.keyboard('{Escape}');
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    expect(screen.queryByText(/reasoning_content/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/hidden prompt/i)).not.toBeInTheDocument();

    await user.click(screen.getByRole('link', { name: /^Reports/ }));
    await user.click(await screen.findByRole('link', { name: /Analyze purchasing behavior/i }));
    expect(await screen.findByRole('heading', { level: 1, name: 'Six-goal analysis report' })).toBeInTheDocument();
    expect(await screen.findByText('Quality checked')).toBeInTheDocument();
    expect(screen.getByText('Validated')).toBeInTheDocument();
  });

  it('renders the stage timeline with static labels, aria-live and current step', async () => {
    const backend = setup('running');
    backend.analyticsRunInitialAgent = 'evidence_gate';
    backend.analyticsEventsTotalOverride = 120;
    const user = userEvent.setup();
    renderApp(backend, '/analytics');

    await screen.findByText('retail_vn_online_retail_ii@1.0.0');
    await user.click(screen.getByRole('button', { name: 'Run full 6-goal analysis' }));

    const current = await screen.findByText('Current stage: Evidence gate');
    expect(current).toHaveAttribute('aria-live', 'polite');
    expect(await screen.findByText('Evidence 1 · Events 120')).toBeInTheDocument();
    const timeline = screen.getByRole('region', { name: 'Analysis stages' });
    expect(within(timeline).getByText('Data Analyst')).toBeInTheDocument();
    expect(within(timeline).getByText('Insight guard')).toBeInTheDocument();
    expect(within(timeline).getByText('Quality check')).toBeInTheDocument();
    expect(within(timeline).getByText('Validation')).toBeInTheDocument();
    expect(within(timeline).getByText('Rendering')).toBeInTheDocument();
    const currentItem = within(timeline).getByText('Evidence gate').closest('li');
    expect(currentItem).toHaveAttribute('aria-current', 'step');
    expect(within(timeline).getByText('Data Analyst').closest('li')).toHaveClass(
      'stage-timeline__step--done',
    );
    expect(await screen.findByText('node_started')).toBeInTheDocument();
    expect(await screen.findByText('Run events')).toBeInTheDocument();
  });

  it('falls back to Running for an unknown stage', async () => {
    const backend = setup('running');
    backend.analyticsRunInitialAgent = 'mystery_stage';
    const user = userEvent.setup();
    renderApp(backend, '/analytics');

    await screen.findByText('retail_vn_online_retail_ii@1.0.0');
    await user.click(screen.getByRole('button', { name: 'Run full 6-goal analysis' }));

    expect(await screen.findByText('Current stage: Running')).toBeInTheDocument();
    const timeline = screen.getByRole('region', { name: 'Analysis stages' });
    expect(within(timeline).queryByText('mystery_stage')).not.toBeInTheDocument();
    expect(timeline.querySelector('[aria-current="step"]')).toBeNull();
  });

  it('updates the visible stage while polling and keeps cancel working', async () => {
    const backend = setup('running');
    backend.analyticsRunInitialAgent = 'data_analyst';
    const user = userEvent.setup();
    renderApp(backend, '/analytics');

    await screen.findByText('retail_vn_online_retail_ii@1.0.0');
    await user.click(screen.getByRole('button', { name: 'Run full 6-goal analysis' }));
    expect(await screen.findByText('Current stage: Data Analyst')).toBeInTheDocument();

    const runId = [...backend.analyticsRuns.keys()][0];
    expect(runId).toBeTruthy();
    const run = backend.analyticsRuns.get(runId);
    if (run) {
      run.current_agent = 'report_generator';
      run.stage_label = 'Writing report';
    }
    expect(
      await screen.findByText('Current stage: Report', undefined, { timeout: 3500 }),
    ).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Cancel run' }));
    expect(await screen.findByText('Run cancelled')).toBeInTheDocument();
  });

  it('renders v1 runs without v2 stage fields or quality badge', async () => {
    const backend = setup('completed');
    backend.analyticsRunV1Compatibility = true;
    const user = userEvent.setup();
    renderApp(backend, '/analytics');

    await screen.findByText('retail_vn_online_retail_ii@1.0.0');
    await user.click(screen.getByRole('button', { name: 'Run full 6-goal analysis' }));
    expect(await screen.findByRole('heading', { name: 'Product Preferences' })).toBeInTheDocument();
    expect(screen.queryByText('Quality checked')).not.toBeInTheDocument();
    expect(screen.queryByRole('region', { name: 'Analysis stages' })).not.toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: 'Run events' })).not.toBeInTheDocument();

    const evidenceButtons = screen.getAllByRole('button', { name: 'ev_0001' });
    await user.click(evidenceButtons[0]);
    const drawer = await screen.findByRole('dialog', { name: /product_preferences/i });
    const agentTerm = within(drawer).getByText('Agent');
    const agentValue = agentTerm.closest('div')?.querySelector('dd');
    expect(agentValue).toHaveTextContent('—');
  });

  it('renders v1 running runs as generic running state', async () => {
    const backend = setup('running');
    backend.analyticsRunV1Compatibility = true;
    const user = userEvent.setup();
    renderApp(backend, '/analytics');

    await screen.findByText('retail_vn_online_retail_ii@1.0.0');
    await user.click(screen.getByRole('button', { name: 'Run full 6-goal analysis' }));
    expect(await screen.findByText(/agent is inspecting/i)).toBeInTheDocument();
    expect(screen.queryByRole('region', { name: 'Analysis stages' })).not.toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: 'Run events' })).not.toBeInTheDocument();
  });

  it('does not break the run when events are unavailable', async () => {
    const backend = setup('running');
    backend.analyticsEventsError = true;
    const user = userEvent.setup();
    renderApp(backend, '/analytics');

    await screen.findByText('retail_vn_online_retail_ii@1.0.0');
    await user.click(screen.getByRole('button', { name: 'Run full 6-goal analysis' }));
    expect(await screen.findByText('Current stage: Data Analyst')).toBeInTheDocument();
    expect(await screen.findByText('Run events unavailable.')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Cancel run' })).toBeInTheDocument();
  });

  it('shows a sanitized failure state when the run fails', async () => {
    const backend = setup('failed');
    const user = userEvent.setup();
    renderApp(backend, '/analytics');

    await screen.findByText('retail_vn_online_retail_ii@1.0.0');
    await user.click(screen.getByRole('button', { name: 'Run full 6-goal analysis' }));
    expect(await screen.findByText('QUALITY_CHECK_FAILED')).toBeInTheDocument();
    expect(screen.getByText('Quality check blocked this run.')).toBeInTheDocument();
  });
});
