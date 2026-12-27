import type {
  Account,
  AnalyticsDataset,
  EvidenceDetail,
  EvidenceItem,
  GoalKey,
  RenderedReport,
  Role,
  RunDetail,
  RunEvent,
  RunStatus,
  UserSummary,
} from '../api/types';

interface FakeUser {
  id: string;
  email: string;
  username: string;
  password: string;
  role: Role;
  created_at: string;
  generation: number;
}

interface RecordedRequest {
  path: string;
  method: string;
  authorization: string | null;
  credentials: RequestCredentials | undefined;
  body: Record<string, unknown> | undefined;
}

interface AccessGrant {
  email: string;
  generation: number;
}

export interface AddUserOptions {
  email: string;
  username: string;
  password?: string;
  role?: Role;
}

function matchesMetricFilter(value: number | null, raw: string | null): boolean {
  if (!raw || !raw.trim()) return true;
  if (value == null) return false;
  const match = raw.match(/^\s*(>=|<=|=|>|<)\s*(\d+(?:\.\d+)?)\s*$/);
  if (!match) return false;
  const target = Number(match[2]);
  switch (match[1]) {
    case '>':
      return value > target;
    case '>=':
      return value >= target;
    case '<':
      return value < target;
    case '<=':
      return value <= target;
    default:
      return Math.abs(value - target) < 1e-9;
  }
}

function isValidMetricFilter(raw: string | null): boolean {
  return !raw || !raw.trim() || /^\s*(>=|<=|=|>|<)\s*(\d+(?:\.\d+)?)\s*$/.test(raw);
}

function json(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

function error(status: number, code: string, message: string, fields?: Record<string, string>): Response {
  return json(status, { detail: { code, message, ...(fields ? { fields } : {}) } });
}

function publicUser(user: FakeUser): UserSummary {
  return { id: user.id, email: user.email, username: user.username, role: user.role };
}

/**
 * Stateful in-memory backend used at the fetch boundary in tests.
 * It mirrors the real API contract: rotating refresh cookie, bearer access tokens,
 * generation-based invalidation after password change, and the standard error shape.
 */
export class FakeBackend {
  private usersByEmail = new Map<string, FakeUser>();
  private sessions = new Map<string, { email: string; revoked: boolean }>();
  private accessTokens = new Map<string, AccessGrant>();
  private counter = 0;

  refreshCookie: string | null = null;
  refreshCalls = 0;
  requests: RecordedRequest[] = [];
  refreshHook: (() => Promise<void>) | null = null;
  meTransform: ((account: Account) => Account) | null = null;

  // --- Analytics fixtures/handlers -------------------------------------
  analyticsRunInitialStatus: RunStatus = 'completed';
  analyticsRunInitialAgent: string | null = 'data_analyst';
  analyticsRunV1Compatibility = false;
  analyticsEventsError = false;
  analyticsEventsTotalOverride: number | null = null;
  analyticsRuns = new Map<string, RunDetail>();
  analyticsEvents = new Map<string, RunEvent[]>();
  analyticsEvidence = new Map<string, EvidenceDetail[]>();
  analyticsDataset: AnalyticsDataset = {
    dataset_version: 'retail_vn_online_retail_ii@1.0.0',
    schema_version: '1.0',
    date_from: '2020-12-01',
    date_to: '2022-12-09',
    clean_sales_rows: 1015072,
    clean_invoice_count: 39517,
    clean_revenue_vnd: 591028663200,
    model: { provider: 'opencode-go', id: 'deepseek-v4.1-flash', display_name: 'DeepSeek V4.1 Flash 1214', variant: 'low' },
    architecture: {
      orchestrator: 'langgraph_multi_agent',
      graph_version: 'graph-v2',
      agents: ['data_analyst', 'insight_generator', 'report_generator', 'quality_checker'],
      guardrails_version: 'guardrails-v2',
      agents_version: 'agents-v2',
    },
    six_goals: [
      'product_preferences',
      'seasonal_behavior',
      'customer_segmentation',
      'purchase_trends',
      'anomaly_detection',
      'market_basket',
    ],
  };

  completeAnalyticsRun(runId: string): void {
    const run = this.analyticsRuns.get(runId);
    if (!run) return;
    const legacy = this.analyticsRunV1Compatibility || run.prompt_version === 'prompt-v1';
    run.status = 'completed';
    run.stage = 'completed';
    run.finished_at = '2026-12-25T09:01:00Z';
    run.rendered = this.buildFakeRendered();
    run.report = { schema_version: '1.0' };
    run.usage = legacy
      ? { steps: 3, tool_calls: 7, input_tokens: 42000, cached_input_tokens: 20000, output_tokens: 5200, cost_usd: 0.0112 }
      : {
          steps: 11,
          model_calls: 5,
          tool_calls: 7,
          repairs: 0,
          followups: 0,
          input_tokens: 42000,
          cached_input_tokens: 20000,
          output_tokens: 5200,
          cost_usd: 0.0112,
        };
    run.duration_seconds = 60;
    run.total_tokens = 47200;
    run.cost_usd = 0.0112;
    if (!legacy) {
      run.current_agent = 'finalize';
      run.stage_label = 'Completed';
      run.quality = { verdict: 'pass', score: 92, issue_count: 0 };
      const events = this.analyticsEvents.get(runId) ?? [];
      if (!events.some((event) => event.event_type === 'quality_review')) {
        events.push({
          seq: (events.at(-1)?.seq ?? 0) + 1,
          event_type: 'quality_review',
          node_name: 'quality_checker',
          agent_name: 'quality_checker',
          code: null,
          decision: null,
          severity: null,
          elapsed_ms: 1,
          payload: { verdict: 'pass', score: 92, issue_count: 0 },
          created_at: '2026-12-25T09:01:00Z',
        });
      }
      this.analyticsEvents.set(runId, events);
    }
  }

  private buildFakeRendered(): RenderedReport {
    const cleanFinding = (evidenceId: string, text: string) => ({
      text,
      citations: [{ evidence_id: evidenceId, path: '/data/example', label: `${evidenceId} evidence` }],
    });
    const baseGoal = (summary: string, evidenceId: string) => ({
      status: 'ok' as const,
      summary,
      findings: [cleanFinding(evidenceId, `Evidence-backed finding for ${summary}`)],
      blocks: [
        {
          kind: 'table' as const,
          title: 'Example table',
          columns: ['category', 'revenue_vnd'],
          rows: [['kitchen_dining', 138113222400]],
          evidence_id: evidenceId,
        },
        {
          kind: 'chart' as const,
          chart_type: 'hbar' as const,
          title: 'Example bars',
          labels: ['kitchen_dining', 'other_giftware'],
          series: [{ name: 'revenue_share_pct', values: [23.37, 16.06] }],
          evidence_id: evidenceId,
        },
      ],
      limitations: ['Synthetic benchmark caveat.'],
    });
    const goals = {} as Record<GoalKey, ReturnType<typeof baseGoal>>;
    goals.product_preferences = baseGoal('Kitchen & Dining leads category revenue.', 'ev_0001');
    goals.seasonal_behavior = baseGoal('November is the peak complete month.', 'ev_0002');
    goals.customer_segmentation = baseGoal('High-value customers dominate identified revenue.', 'ev_0003');
    goals.purchase_trends = baseGoal('Jan-Nov revenue rose slightly while invoices fell.', 'ev_0004');
    goals.anomaly_detection = baseGoal('Outlier candidates need review, not fraud labels.', 'ev_0005');
    goals.market_basket = baseGoal('Jumbo bags are the top co-purchased pair.', 'ev_0006');
    return {
      executive_summary: [cleanFinding('ev_0001', 'Clean sales total 591028663200 VND across the benchmark period.')],
      goals,
      limitations: ['Synthetic benchmark derived from Online Retail II; not real Vietnamese consumer data.'],
      methodology_notes: ['Definitions match retail_vn_online_retail_ii@1.0.0.'],
    };
  }

  private analyticsEvidenceItems(runId: string): EvidenceItem[] {
    const items = this.analyticsEvidence.get(runId) ?? [];
    return items;
  }

  private handleAnalytics(
    path: string,
    method: string,
    headers: Headers,
    body?: Record<string, unknown>,
    searchParams?: URLSearchParams,
  ): Response | null {
    if (!path.startsWith('/api/analytics')) return null;
    const user = this.currentUser(headers);
    if (!user) {
      return error(401, 'UNAUTHORIZED', 'Authentication credentials are invalid or expired.');
    }
    if (path === '/api/analytics/dataset' && method === 'GET') {
      return json(200, this.analyticsDataset);
    }
    if (path === '/api/analytics/runs' && method === 'GET') {
      const summaries = [...this.analyticsRuns.values()].map((run) => ({
        run_id: run.run_id,
        mode: run.mode,
        question: run.question,
        language: run.language,
        status: run.status,
        stage: run.stage,
        current_agent: run.current_agent ?? null,
        stage_label: run.stage_label,
        created_by: run.created_by,
        created_at: run.created_at,
        started_at: run.started_at,
        finished_at: run.finished_at,
        error_code: run.error_code,
        duration_seconds:
          run.started_at && run.finished_at
            ? Math.max(0, Math.round((Date.parse(run.finished_at) - Date.parse(run.started_at)) / 1000))
            : null,
        total_tokens: run.usage.input_tokens + run.usage.output_tokens,
        cost_usd: run.usage.cost_usd,
      }));
      const status = searchParams?.get('status') ?? '';
      const createdDate = searchParams?.get('created_date') ?? '';
      const duration = searchParams?.get('duration') ?? null;
      const tokens = searchParams?.get('tokens') ?? null;
      const cost = searchParams?.get('cost') ?? null;
      if (!isValidMetricFilter(duration) || !isValidMetricFilter(tokens) || !isValidMetricFilter(cost)) {
        return error(422, 'INVALID_FILTER', 'Invalid metric filter.');
      }
      const filtered = summaries.filter(
        (item) =>
          (!status || item.status === status) &&
          (!createdDate || item.created_at.slice(0, 10) === createdDate) &&
          matchesMetricFilter(item.duration_seconds, duration) &&
          matchesMetricFilter(item.total_tokens, tokens) &&
          matchesMetricFilter(item.cost_usd, cost),
      );
      const limit = Number(searchParams?.get('limit') ?? 20);
      const offset = Number(searchParams?.get('offset') ?? 0);
      return json(200, {
        items: filtered.slice(offset, offset + limit),
        total: filtered.length,
        limit,
        offset,
      });
    }
    if (path === '/api/analytics/runs' && method === 'POST') {
      const id = `run-${this.counter + 1}`;
      this.counter += 1;
      const now = '2026-12-25T09:00:00Z';
      const legacy = this.analyticsRunV1Compatibility;
      const initialStatus = this.analyticsRunInitialStatus;
      const currentAgent =
        !legacy && initialStatus === 'running' ? this.analyticsRunInitialAgent : null;
      const run: RunDetail = {
        run_id: id,
        mode: body?.mode === 'question' ? 'question' : 'full',
        question: String(body?.question ?? 'Analyze purchasing behavior for all six goals using the retail_vn benchmark.'),
        language: 'en',
        status: initialStatus,
        stage: initialStatus,
        current_agent: currentAgent,
        stage_label:
          initialStatus === 'queued'
            ? 'Queued'
            : initialStatus === 'running'
              ? currentAgent ?? 'Running'
              : initialStatus === 'failed'
                ? 'Failed'
                : initialStatus === 'cancelled'
                  ? 'Cancelled'
                  : 'Completed',
        created_by: user.id,
        created_at: now,
        started_at: now,
        finished_at: null,
        error_code: initialStatus === 'failed' ? 'QUALITY_CHECK_FAILED' : null,
        duration_seconds: null,
        total_tokens: 110,
        cost_usd: 0.0001,
        dataset_version: 'retail_vn_online_retail_ii@1.0.0',
        model: { provider: 'opencode-go', id: 'deepseek-v4.1-flash', variant: 'low' },
        prompt_version: legacy ? 'prompt-v1' : 'prompt-v2.1',
        tools_version: 'tools-v1',
        report_schema_version: '1.0',
        versions: legacy
          ? undefined
          : {
              graph: 'graph-v2',
              agents: 'agents-v2',
              guardrails: 'guardrails-v2',
              prompt: 'prompt-v2.1',
              tools: 'tools-v1',
            },
        quality: null,
        trace_id: null,
        usage: legacy
          ? { steps: 1, tool_calls: 0, input_tokens: 100, cached_input_tokens: 0, output_tokens: 10, cost_usd: 0.0001 }
          : {
              steps: 1,
              model_calls: 1,
              tool_calls: 0,
              repairs: 0,
              followups: 0,
              input_tokens: 100,
              cached_input_tokens: 0,
              output_tokens: 10,
              cost_usd: 0.0001,
            },
        report: null,
        rendered: null,
        evidence_count: 1,
        error:
          initialStatus === 'failed'
            ? { code: 'QUALITY_CHECK_FAILED', message: 'Quality check blocked this run.' }
            : null,
      };
      const evidenceItem: EvidenceDetail = {
        evidence_id: 'ev_0001',
        seq: 1,
        tool_name: 'product_preferences',
        arguments: { limit: 10 },
        status: 'ok',
        error_code: null,
        elapsed_ms: 120,
        row_count: 2,
        truncated: false,
        agent_name: legacy ? undefined : 'data_analyst',
        node_name: legacy ? undefined : 'data_analyst',
        created_at: now,
        sql_hash: 'fakehash',
        payload: { ok: true, evidence_id: 'ev_0001', tool: 'product_preferences', data: { example: 1 }, meta: {} },
      };
      this.analyticsRuns.set(id, run);
      this.analyticsEvidence.set(id, [evidenceItem]);
      this.analyticsEvents.set(
        id,
        legacy
          ? []
          : [
              {
                seq: 1,
                event_type: 'node_started',
                node_name: currentAgent ?? 'input_guard',
                agent_name: currentAgent,
                code: null,
                decision: null,
                severity: null,
                elapsed_ms: null,
                payload: {},
                created_at: now,
              },
            ],
      );
      if (initialStatus === 'completed') {
        this.completeAnalyticsRun(id);
      }
      return json(202, {
        run_id: id,
        status: initialStatus,
        created_at: now,
        graph_version: legacy ? null : 'graph-v2',
      });
    }
    const match = path.match(/^\/api\/analytics\/runs\/([^/]+)(?:\/(.*))?$/);
    if (!match) return null;
    const runId = match[1];
    const rest = match[2] ?? '';
    const run = this.analyticsRuns.get(runId);
    if (!run) return error(404, 'RUN_NOT_FOUND', 'The requested analytics run was not found.');
    if (rest === '' && method === 'GET') return json(200, run);
    if (rest === 'cancel' && method === 'POST') {
      if (run.status !== 'running' && run.status !== 'queued') {
        return error(409, 'RUN_ALREADY_FINISHED', 'This run has already finished.');
      }
      run.status = 'cancelled';
      run.finished_at = '2026-12-25T09:00:30Z';
      return json(200, { run_id: runId, status: run.status });
    }
    if (rest === 'export' && method === 'GET') {
      if (run.status !== 'completed') {
        return error(409, 'RUN_NOT_COMPLETED', 'The analytics run is not completed yet.');
      }
      return new Response('# Purchasing Behavior Analysis\n\nFake export.\n', {
        status: 200,
        headers: { 'Content-Type': 'text/markdown; charset=utf-8' },
      });
    }
    if (rest === 'events' && method === 'GET') {
      if (this.analyticsEventsError) {
        return error(500, 'EVENTS_UNAVAILABLE', 'Run events unavailable.');
      }
      const all = this.analyticsEvents.get(runId) ?? [];
      const requestedLimit = Number(searchParams?.get('limit') ?? 100);
      const requestedOffset = Number(searchParams?.get('offset') ?? 0);
      const limit = Math.min(200, Math.max(1, Number.isFinite(requestedLimit) ? requestedLimit : 100));
      const offset = Math.max(0, Number.isFinite(requestedOffset) ? requestedOffset : 0);
      const newest = [...all].reverse().slice(offset, offset + limit).reverse();
      return json(200, {
        items: newest,
        total: this.analyticsEventsTotalOverride ?? all.length,
        limit,
        offset,
      });
    }
    if (rest === 'evidence' && method === 'GET') {
      return json(200, { items: this.analyticsEvidenceItems(runId) });
    }
    const evidenceMatch = rest.match(/^evidence\/([^/]+)$/);
    if (evidenceMatch && method === 'GET') {
      const found = this.analyticsEvidenceItems(runId).find((item) => item.evidence_id === evidenceMatch[1]);
      if (!found) return error(404, 'EVIDENCE_NOT_FOUND', 'The requested evidence was not found.');
      return json(200, found);
    }
    return error(404, 'NOT_FOUND', 'The requested resource was not found.');
  }

  readonly handle = async (input: RequestInfo | URL, init: RequestInit = {}): Promise<Response> => {
    const rawUrl = typeof input === 'string' ? input : input instanceof URL ? input.toString() : input.url;
    const url = new URL(rawUrl, 'http://localhost');
    const path = url.pathname;
    const method = (init.method ?? 'GET').toUpperCase();
    const headers = new Headers(init.headers);
    const body =
      typeof init.body === 'string' && init.body.length > 0
        ? (JSON.parse(init.body) as Record<string, unknown>)
        : undefined;

    this.requests.push({
      path,
      method,
      authorization: headers.get('authorization'),
      credentials: init.credentials,
      body,
    });

    return this.route(path, method, headers, body, url.searchParams);
  };

  addUser({ email, username, password = 'StrongPassword123!', role = 'manager' }: AddUserOptions): FakeUser {
    const normalized = email.toLowerCase();
    if (this.usersByEmail.has(normalized)) {
      throw new Error(`FakeBackend: duplicate email ${email}`);
    }
    const user: FakeUser = {
      id: `user-${++this.counter}`,
      email: normalized,
      username,
      password,
      role,
      created_at: '2026-01-01T00:00:00Z',
      generation: 0,
    };
    this.usersByEmail.set(normalized, user);
    return user;
  }

  user(email: string): FakeUser {
    const found = this.usersByEmail.get(email.toLowerCase());
    if (!found) throw new Error(`FakeBackend: unknown user ${email}`);
    return found;
  }

  /** Give the browser a valid refresh cookie without an access token (page reload). */
  seedSession(email: string): void {
    const user = this.user(email);
    const token = `refresh-${++this.counter}`;
    this.sessions.set(token, { email: user.email, revoked: false });
    this.refreshCookie = token;
  }

  expireAccessTokens(): void {
    this.accessTokens.clear();
  }

  invalidateRefresh(): void {
    this.sessions.forEach((session) => {
      session.revoked = true;
    });
    this.refreshCookie = null;
  }

  requestsTo(path: string, method?: string): RecordedRequest[] {
    return this.requests.filter(
      (request) => request.path === path && (method === undefined || request.method === method),
    );
  }

  private currentUser(headers: Headers): FakeUser | null {
    const header = headers.get('authorization');
    if (!header?.startsWith('Bearer ')) return null;
    const grant = this.accessTokens.get(header.slice('Bearer '.length));
    if (!grant) return null;
    const user = this.usersByEmail.get(grant.email);
    if (!user || user.generation !== grant.generation) return null;
    return user;
  }

  private issueAccessToken(user: FakeUser): string {
    const token = `access-${++this.counter}`;
    this.accessTokens.set(token, { email: user.email, generation: user.generation });
    return token;
  }

  private issueSession(user: FakeUser): Response {
    const refresh = `refresh-${++this.counter}`;
    this.sessions.set(refresh, { email: user.email, revoked: false });
    this.refreshCookie = refresh;
    return json(200, {
      access_token: this.issueAccessToken(user),
      token_type: 'bearer',
      expires_in: 900,
      user: publicUser(user),
    });
  }

  private route(
    path: string,
    method: string,
    headers: Headers,
    body?: Record<string, unknown>,
    searchParams?: URLSearchParams,
  ): Response | Promise<Response> {
    if (path === '/api/auth/signup' && method === 'POST') {
      const email = String(body?.email ?? '').toLowerCase();
      const username = String(body?.username ?? '').toLowerCase();
      if (this.usersByEmail.has(email)) {
        return error(409, 'EMAIL_TAKEN', 'An account with this email already exists.', {
          email: 'This email is already registered.',
        });
      }
      if ([...this.usersByEmail.values()].some((user) => user.username === username)) {
        return error(409, 'USERNAME_TAKEN', 'This username is already taken.', {
          username: 'This username is already taken.',
        });
      }
      const user = this.addUser({ email, username, password: String(body?.password ?? '') });
      return json(201, { user: publicUser(user) });
    }

    if (path === '/api/auth/login' && method === 'POST') {
      const email = String(body?.email ?? '').toLowerCase();
      const user = this.usersByEmail.get(email);
      if (!user || user.password !== body?.password) {
        return error(401, 'INVALID_CREDENTIALS', 'Invalid email or password.');
      }
      return this.issueSession(user);
    }

    if (path === '/api/auth/refresh' && method === 'POST') {
      return this.handleRefresh();
    }

    if (path === '/api/auth/logout' && method === 'POST') {
      if (this.refreshCookie) {
        const session = this.sessions.get(this.refreshCookie);
        if (session) session.revoked = true;
      }
      this.refreshCookie = null;
      return json(200, { status: 'ok' });
    }

    if (path === '/api/account/me' && method === 'GET') {
      const user = this.currentUser(headers);
      if (!user) {
        return error(401, 'UNAUTHORIZED', 'Authentication credentials are invalid or expired.');
      }
      let account: Account = { ...publicUser(user), created_at: user.created_at };
      if (this.meTransform) account = this.meTransform(account);
      return json(200, account);
    }

    if (path === '/api/auth/change-password' && method === 'POST') {
      const user = this.currentUser(headers);
      if (!user) {
        return error(401, 'UNAUTHORIZED', 'Authentication credentials are invalid or expired.');
      }
      const currentPassword = String(body?.current_password ?? '');
      const newPassword = String(body?.new_password ?? '');
      const confirmPassword = String(body?.confirm_new_password ?? '');
      if (currentPassword !== user.password) {
        return error(400, 'INVALID_CURRENT_PASSWORD', 'Current password is incorrect.', {
          current_password: 'Current password is incorrect.',
        });
      }
      if (newPassword !== confirmPassword) {
        return error(400, 'PASSWORD_MISMATCH', 'New password and confirmation do not match.', {
          confirm_new_password: 'Passwords do not match.',
        });
      }
      user.password = newPassword;
      user.generation += 1;
      for (const [token, grant] of this.accessTokens) {
        if (grant.email === user.email) this.accessTokens.delete(token);
      }
      for (const session of this.sessions.values()) {
        if (session.email === user.email) session.revoked = true;
      }
      this.refreshCookie = null;
      return new Response(null, { status: 204 });
    }

    const analyticsResponse = this.handleAnalytics(path, method, headers, body, searchParams);
    if (analyticsResponse) return analyticsResponse;

    return error(404, 'NOT_FOUND', 'The requested resource was not found.');
  }

  private async handleRefresh(): Promise<Response> {
    this.refreshCalls += 1;
    if (this.refreshHook) {
      await this.refreshHook();
    }
    const token = this.refreshCookie;
    const session = token ? this.sessions.get(token) : undefined;
    if (!token || !session || session.revoked) {
      return error(401, 'INVALID_REFRESH_TOKEN', 'Your session is invalid or has expired. Please sign in again.');
    }
    const user = this.usersByEmail.get(session.email);
    if (!user) {
      return error(401, 'INVALID_REFRESH_TOKEN', 'Your session is invalid or has expired. Please sign in again.');
    }
    // Rotate: revoke the old session, issue a new cookie + access token.
    session.revoked = true;
    return this.issueSession(user);
  }
}
