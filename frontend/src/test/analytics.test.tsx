import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { vn } from '../i18n';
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
    expect(screen.getByRole('columnheader', { name: 'Run time' })).toBeInTheDocument();
    expect(screen.getByRole('columnheader', { name: 'Tokens' })).toBeInTheDocument();
    expect(screen.getByRole('columnheader', { name: 'Cost' })).toBeInTheDocument();
    expect(screen.getByText('1m 0s')).toBeInTheDocument();
    expect(screen.getByText('47,200')).toBeInTheDocument();
    expect(screen.getByText('$0.0112')).toBeInTheDocument();
    await user.click(screen.getByRole('link', { name: /Analyze purchasing behavior/i }));
    expect(await screen.findByRole('heading', { level: 1, name: 'Six-goal analysis report' })).toBeInTheDocument();
    const printSpy = vi.spyOn(window, 'print').mockImplementation(() => {});
    await user.click(screen.getByRole('button', { name: 'Export PDF' }));
    expect(printSpy).toHaveBeenCalledTimes(1);
    printSpy.mockRestore();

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

  it('renders six single-goal buttons, shows goal details in a modal, and starts the goal from its run button', async () => {
    const backend = setup();
    const user = userEvent.setup();
    renderApp(backend, '/analytics');
    await screen.findByText('retail_vn_online_retail_ii@1.0.0');

    for (const label of [
      'Product Preferences',
      'Seasonal Behavior',
      'Customer Segmentation',
      'Purchase Trends',
      'Anomaly Detection',
      'Market Basket Analysis',
    ]) {
      expect(screen.getByRole('button', { name: label })).toBeInTheDocument();
    }

    await user.click(screen.getByRole('button', { name: 'Market Basket Analysis' }));
    const dialog = await screen.findByRole('dialog', { name: 'Market Basket Analysis' });
    expect(within(dialog).getByText(/support, confidence, and lift/i)).toBeInTheDocument();
    expect(backend.requestsTo('/api/analytics/runs', 'POST')).toHaveLength(0);

    await user.click(within(dialog).getByRole('button', { name: 'Run goal' }));
    await waitFor(() => expect(backend.requestsTo('/api/analytics/runs', 'POST')).toHaveLength(1));
    const post = backend.requestsTo('/api/analytics/runs', 'POST')[0];
    expect(post.body).toMatchObject({ mode: 'question', language: 'auto' });
    expect(post.body?.question).toContain('market_basket');
    expect(post.body?.question).toContain('Mark unrelated goals as not_requested');
  });

  it('closes the goal details modal without starting a run', async () => {
    const backend = setup();
    const user = userEvent.setup();
    renderApp(backend, '/analytics');
    await screen.findByText('retail_vn_online_retail_ii@1.0.0');

    await user.click(screen.getByRole('button', { name: 'Product Preferences' }));
    expect(await screen.findByRole('dialog', { name: 'Product Preferences' })).toBeInTheDocument();
    await user.keyboard('{Escape}');
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    expect(backend.requestsTo('/api/analytics/runs', 'POST')).toHaveLength(0);
  });

  it('shows the running step and active goal button while a single-goal run is in progress', async () => {
    const backend = setup('running');
    const user = userEvent.setup();
    renderApp(backend, '/analytics');
    await screen.findByText('retail_vn_online_retail_ii@1.0.0');

    const basketButton = screen.getByRole('button', { name: 'Market Basket Analysis' });
    await user.click(basketButton);
    await user.click(await screen.findByRole('button', { name: 'Run goal' }));

    expect(await screen.findByText(/Running step 1/)).toBeInTheDocument();
    expect(await screen.findByText('Goal run · Market Basket Analysis')).toBeInTheDocument();
    expect(screen.getByTitle('Running time')).toHaveTextContent(/\d/);
    expect(screen.getByTitle('Tokens used')).toHaveTextContent('110 tokens');
    expect(screen.getByTitle('Estimated cost')).toHaveTextContent('$0.0001');
    await waitFor(() => expect(basketButton).toHaveAttribute('aria-busy', 'true'));
    expect(basketButton).toBeDisabled();

    await user.click(screen.getByRole('button', { name: 'Cancel run' }));
    expect(await screen.findByText('Run cancelled')).toBeInTheDocument();
  });

  it('filters report history by created date and metric expressions without a New analysis button', async () => {
    const backend = setup();
    const user = userEvent.setup();
    renderApp(backend, '/analytics');
    await screen.findByText('retail_vn_online_retail_ii@1.0.0');
    await user.click(screen.getByRole('button', { name: 'Run full 6-goal analysis' }));
    await screen.findByRole('heading', { name: 'Product Preferences' });

    await user.click(screen.getByRole('link', { name: /^Reports/ }));
    await screen.findByText(/Analyze purchasing behavior/i);
    expect(screen.queryByRole('link', { name: 'New analysis' })).not.toBeInTheDocument();

    const dateInput = screen.getByLabelText('Created date');
    fireEvent.change(dateInput, { target: { value: '2026-12-25' } });
    await user.click(screen.getByRole('button', { name: 'Search' }));
    expect(await screen.findByText(/Analyze purchasing behavior/i)).toBeInTheDocument();

    fireEvent.change(dateInput, { target: { value: '2026-12-24' } });
    await user.click(screen.getByRole('button', { name: 'Search' }));
    expect(await screen.findByRole('heading', { name: 'No matching reports' })).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Clear' }));
    expect(await screen.findByText(/Analyze purchasing behavior/i)).toBeInTheDocument();

    const runTimeInput = screen.getByLabelText('Run time (s)');
    const tokensInput = screen.getByLabelText('Tokens');
    const costInput = screen.getByLabelText('Cost ($)');
    expect(runTimeInput).toHaveAttribute('type', 'number');
    expect(tokensInput).toHaveAttribute('type', 'number');
    expect(costInput).toHaveAttribute('type', 'number');
    await user.selectOptions(screen.getByLabelText('Run time operator'), '=');
    await user.type(runTimeInput, '60');
    await user.selectOptions(screen.getByLabelText('Tokens operator'), '>=');
    await user.type(tokensInput, '47200');
    await user.selectOptions(screen.getByLabelText('Cost operator'), '<=');
    await user.type(costInput, '0.0112');
    await user.click(screen.getByRole('button', { name: 'Search' }));
    expect(await screen.findByText(/Analyze purchasing behavior/i)).toBeInTheDocument();

    await user.clear(runTimeInput);
    await user.type(runTimeInput, '60');
    await user.selectOptions(screen.getByLabelText('Run time operator'), '>');
    await user.click(screen.getByRole('button', { name: 'Search' }));
    expect(await screen.findByRole('heading', { name: 'No matching reports' })).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Clear' }));
    expect(screen.getByLabelText('Run time operator')).toHaveValue('=');
    expect(screen.getByLabelText('Run time (s)')).toHaveValue(null);
    expect(await screen.findByText(/Analyze purchasing behavior/i)).toBeInTheDocument();
  });

  it('uses Vietnamese analytics workspace strings once filled', async () => {
    const original = { ...vn };
    const vnDraft = vn as Record<string, string>;
    const draft: Record<string, string> = {
      'analytics.page.eyebrow': 'Nhà phân tích AI · sáu mục tiêu mua sắm',
      'analytics.page.description':
        'Đặt câu hỏi hoặc chạy phân tích chuẩn sáu mục tiêu. Mọi con số đều được truy xuất từ bằng chứng trong retail_vn.',
      'analytics.dataset.loaded': 'Bộ dữ liệu đã tải',
      'analytics.dataset.period': 'Khoảng thời gian',
      'analytics.console.eyebrow': 'Phân tích sáu mục tiêu',
      'analytics.console.runFull': 'Chạy phân tích đầy đủ 6 mục tiêu',
      'analytics.console.singleGoalLabel': 'Hoặc chạy một mục tiêu',
      'analytics.console.ask': 'Hỏi câu hỏi',
      'analytics.goal.product_preferences.label': 'Sở thích sản phẩm',
      'analytics.goal.product_preferences.definition':
        'Sản phẩm và danh mục nào thúc đẩy doanh thu, số lượng và sự hiện diện trên hóa đơn?',
      'analytics.goalModal.eyebrow': 'Phân tích một mục tiêu',
      'analytics.goalModal.definitionHeading': 'Định nghĩa mục tiêu',
      'analytics.goalModal.cancel': 'Hủy',
      'analytics.goalModal.run': 'Chạy mục tiêu',
    };
    Object.assign(vn, draft);
    const backend = setup();
    const user = userEvent.setup();
    try {
      renderApp(backend, '/analytics');
      await screen.findByText('retail_vn_online_retail_ii@1.0.0');

      await user.click(screen.getByRole('button', { name: `Account menu for ${USERNAME}` }));
      await user.click(within(screen.getByRole('menu')).getByRole('menuitemradio', { name: 'VN' }));

      expect(screen.getByText('Nhà phân tích AI · sáu mục tiêu mua sắm')).toBeInTheDocument();
      expect(
        screen.getByText(
          'Đặt câu hỏi hoặc chạy phân tích chuẩn sáu mục tiêu. Mọi con số đều được truy xuất từ bằng chứng trong retail_vn.',
        ),
      ).toBeInTheDocument();
      expect(screen.getByText('Bộ dữ liệu đã tải')).toBeInTheDocument();
      expect(screen.getByText('Khoảng thời gian')).toBeInTheDocument();
      expect(screen.getByText('Phân tích sáu mục tiêu')).toBeInTheDocument();
      expect(screen.getByRole('button', { name: 'Chạy phân tích đầy đủ 6 mục tiêu' })).toBeInTheDocument();
      expect(screen.getByText('Hoặc chạy một mục tiêu')).toBeInTheDocument();
      expect(screen.getByRole('button', { name: 'Hỏi câu hỏi' })).toBeInTheDocument();

      await user.click(screen.getByRole('button', { name: 'Sở thích sản phẩm' }));
      const dialog = await screen.findByRole('dialog', { name: 'Sở thích sản phẩm' });
      expect(within(dialog).getByText('Phân tích một mục tiêu')).toBeInTheDocument();
      expect(within(dialog).getByText('Định nghĩa mục tiêu')).toBeInTheDocument();
      expect(
        within(dialog).getByText(
          'Sản phẩm và danh mục nào thúc đẩy doanh thu, số lượng và sự hiện diện trên hóa đơn?',
        ),
      ).toBeInTheDocument();
      expect(within(dialog).getByRole('button', { name: 'Hủy' })).toBeInTheDocument();
      expect(within(dialog).getByRole('button', { name: 'Chạy mục tiêu' })).toBeInTheDocument();
    } finally {
      Object.keys(draft).forEach((key) => {
        delete vnDraft[key];
      });
      Object.assign(vn, original);
    }
  });

  it('disables the question button when the input is empty', async () => {
    const backend = setup();
    renderApp(backend, '/analytics');
    await screen.findByText('retail_vn_online_retail_ii@1.0.0');
    const ask = screen.getByRole('button', { name: 'Ask question' });
    expect(ask).toBeDisabled();
  });
});
