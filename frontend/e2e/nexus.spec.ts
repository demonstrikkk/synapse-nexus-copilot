import { expect, test, type Page } from '@playwright/test';

const INVESTIGATION = {
  investigation_id: 'INV-E2E0001',
  query: 'Why is the customer Apex Components delayed?',
  actor: 'maya.lin',
  intent: 'fulfilment_investigation',
  capability_registry_version: 7,
  read_mode: 'strict_synapse',
  status: 'COMPLETED',
  confidence: 0.72,
  confidence_meaning: 'coverage-weighted',
  evidence_coverage: 0.8,
  verified_relationships: { verified: 1, total: 1 },
  freshness: { current: 2, unknown: 0, unknown_sources: [] },
  unresolved_questions: 0,
  answer_reliability: { status: 'UNCALIBRATED', note: 'Not benchmarked.' },
  headline: 'Apex Components is delayed by a stock-out.',
  answer: 'Stock for SKU-ROTOR-01 is 12 against a reorder level of 50.',
  narrative_source: 'deterministic',
  resolution: { dolibarr_customer_id: 2 },
  clarification: null,
  findings: [
    {
      finding_id: 'FND-1',
      finding_type: 'stock_shortage',
      fact_category: 'SOURCE_FACT',
      severity: 'HIGH',
      claim: 'SKU-ROTOR-01 is below its reorder level.',
      evidence_ids: ['EV-1'],
      risk_score: 0.8,
      risk_breakdown: { shortfall: 38 },
    },
  ],
  correlations: [],
  blast_radius: null,
  recommendations: [
    {
      recommendation_id: 'REC-1',
      summary: 'Raise a supplier order for the shortfall.',
      rationale: 'Stock is below the reorder level.',
      risk: 'MEDIUM',
      evidence_ids: ['EV-1'],
    },
  ],
  proposed_actions: [
    {
      action_id: 'ACT-1',
      action_type: 'create_supplier_order',
      target_system: 'dolibarr',
      target_record: '4',
      parameters: { product: 'SKU-ROTOR-01', qty: 38 },
      rationale: 'Cover the deterministic shortfall.',
      requires_approval: true,
    },
  ],
  evidence: [
    {
      evidence_id: 'EV-1',
      investigation_id: 'INV-E2E0001',
      integration_id: 'dolibarr',
      source_system: 'dolibarr',
      record_type: 'Product',
      source_record_id: '1',
      tool: 'dolibarr.list_products',
      retrieved_at: '2026-12-04T10:00:00Z',
      source_updated_at: null,
      content_hash: 'abc',
      freshness: 'CURRENT',
      retrieval_status: 'CURRENT',
      fact_classification: 'SOURCE_FACT',
      provenance: 'synapse_hosted_mcp',
      observed: { ref: 'SKU-ROTOR-01', stock: 12, reorder_level: 50 },
    },
  ],
  steps: [
    {
      step: 1,
      capability: 'dolibarr.list_products',
      arguments: { limit: 100 },
      status: 'SUCCEEDED',
      latency_ms: 12,
      evidence_id: 'EV-1',
    },
  ],
  limitations: [],
  summary_facts: { stock: 12, reorder_level: 50 },
  tool_calls: 1,
  elapsed_ms: 40,
  created_at: '2026-12-04T10:00:00Z',
  model: { enabled: false, provider: 'none', model: '' },
};

const APPROVAL = {
  approval_id: 'APR-E2E1',
  execution_id: 'EXE-E2E1',
  investigation_id: 'INV-E2E0001',
  workflow_name: 'supplier_replenishment',
  requested_by: 'maya.lin',
  approved_by: null,
  approver_role: null,
  summary: 'Create a supplier order for 38 units of SKU-ROTOR-01.',
  planned_actions: [
    {
      action_type: 'create_supplier_order',
      target_system: 'dolibarr',
      target_record: '4',
      parameters: { qty: 38 },
    },
  ],
  action_hash: 'a'.repeat(64),
  approval_signature: 'b'.repeat(64),
  data_version: 'v1',
  idempotency_key: 'idem-e2e-1',
  status: 'PENDING_APPROVAL',
  expires_at: '2026-12-04T12:00:00Z',
  created_at: '2026-12-04T10:00:00Z',
  decided_at: null,
  pre_state: { stock: 12 },
  expected_after: { stock: 50 },
  required_roles: ['operations_manager'],
};

const CHANGES = [
  {
    event_id: 'SCE-E2E1',
    source_system: 'gitea',
    source_object_type: 'issue',
    source_record_id: '1',
    change_type: 'updated',
    occurred_at: '2026-12-04T10:00:00Z',
    received_at: '2026-12-04T10:00:01Z',
    sequence: 1,
    delivery_id: 'delivery-e2e',
    status: 'ACCEPTED',
    payload: { state: 'open' },
    impact: {},
    refreshed_at: null,
  },
  {
    event_id: 'SCE-E2E2',
    source_system: 'dolibarr',
    source_object_type: 'product',
    source_record_id: '1',
    change_type: 'stock_updated',
    occurred_at: '2026-12-04T09:00:00Z',
    received_at: '2026-12-04T10:00:02Z',
    sequence: 2,
    delivery_id: 'delivery-e2e-2',
    status: 'OUT_OF_ORDER',
    payload: { stock: 9 },
    impact: {},
    refreshed_at: null,
  },
];

const IMPACT = {
  changed: { system: 'gitea', object_type: 'issue', record_id: '1' },
  affected_nodes: [
    { system: 'gitea', object_type: 'issue', record_id: '1' },
    { system: 'dolibarr', object_type: 'product', record_id: '8' },
  ],
  edges: [
    {
      relationship_id: 'REL-1',
      source: 'gitea:1',
      target: 'dolibarr:8',
      type: 'affects',
      verification_status: 'VERIFIED',
    },
  ],
  affected_investigations: ['INV-IMPACT1'],
  verified_edges: 1,
  pending_edges: 0,
  formula: 'impact = relationship edges touching the changed record; no inferred links',
};

async function mockApi(page: Page) {
  await page.route('**/api/**', async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const path = url.pathname;
    const method = request.method();

    const json = (body: unknown, status = 200) =>
      route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(body) });

    if (path === '/api/auth/login') {
      return json({
        access_token: 'e2e-token',
        user: { username: 'maya.lin', display_name: 'Maya Lin', role: 'operations_manager' },
      });
    }
    if (path === '/api/auth/stream-token') {
      return json({ stream_token: 'e2e-stream', expires_in: 60 });
    }
    if (path === '/api/nexus/health') {
      return json({
        mode: 'test',
        dolibarr: { status: 'CONNECTED' },
        gitea: { status: 'CONNECTED' },
        synapse: { status: 'AVAILABLE', mcp: { hosted_ready: true, transport_mode: 'hosted' } },
        llm: { status: 'AVAILABLE', provider: 'test', model: 'test' },
        council: { status: 'DISABLED' },
        missing_live_requirements: [],
        missing_write_requirements: [],
      });
    }
    if (path === '/api/nexus/status') {
      return json({
        mode: 'test',
        dolibarr: { status: 'CONNECTED' },
        gitea: { status: 'CONNECTED' },
        synapse: { status: 'AVAILABLE' },
        llm: { status: 'AVAILABLE', provider: 'test', model: 'test' },
        missing_live_requirements: [],
        missing_write_requirements: [],
        config: {},
        counts: { investigations: 1, pending_approvals: 1, executions: 1, verified_executions: 0 },
        builds: [],
        integration_health: [],
        supported_actions: ['create_supplier_order', 'comment_issue'],
      });
    }
    if (path === '/api/nexus/investigations' && method === 'GET') {
      return json({
        investigations: [
          {
            investigation_id: 'INV-E2E0001',
            query: INVESTIGATION.query,
            intent: INVESTIGATION.intent,
            status: 'COMPLETED',
            headline: INVESTIGATION.headline,
            confidence: 0.72,
            created_at: INVESTIGATION.created_at,
          },
        ],
      });
    }
    if (path === '/api/nexus/investigations/stream') {
      return route.fulfill({
        status: 200,
        headers: { 'content-type': 'text/event-stream', 'cache-control': 'no-cache' },
        body: `data: ${JSON.stringify({ type: 'result', payload: INVESTIGATION })}\n\n`,
      });
    }
    if (path === '/api/nexus/investigations/INV-E2E0001') {
      return json({ investigation: INVESTIGATION, events: [], steps: [], evidence: [] });
    }
    if (path === '/api/nexus/approvals' && method === 'GET') {
      return json({ approvals: [APPROVAL] });
    }
    if (path === '/api/nexus/approvals' && method === 'POST') {
      return json(APPROVAL);
    }
    if (path === '/api/nexus/approvals/APR-E2E1/decide') {
      return json({
        approval: { ...APPROVAL, status: 'APPROVED', approved_by: 'maya.lin' },
        execution: {
          execution_id: 'EXE-E2E1',
          investigation_id: 'INV-E2E0001',
          approval_id: 'APR-E2E1',
          action_type: 'create_supplier_order',
          status: 'VERIFIED',
          steps: [{ step: 'write', status: 'SUCCEEDED' }],
          verification: {
            verified: true,
            checks: [{ check: 'stock >= 50', passed: true, expected: 50, actual: 50 }],
          },
          created_at: '2026-12-04T10:00:00Z',
          updated_at: '2026-12-04T10:00:02Z',
        },
      });
    }
    if (path === '/api/nexus/executions') {
      return json({
        executions: [
          {
            execution_id: 'EXE-E2E1',
            investigation_id: 'INV-E2E0001',
            approval_id: 'APR-E2E1',
            action_type: 'create_supplier_order',
            status: 'VERIFIED',
            steps: [],
            verification: { verified: true, checks: [] },
            created_at: '2026-12-04T10:00:00Z',
            updated_at: '2026-12-04T10:00:02Z',
          },
        ],
        receipts: [{ receipt_id: 'RCP-1', execution_id: 'EXE-E2E1' }],
      });
    }
    if (path === '/api/nexus/exceptions') {
      return json({ exceptions: [], count: 0, notes: [] });
    }
    if (path === '/api/nexus/changes') {
      return json({ events: CHANGES, ordering: 'received_at DESC' });
    }
    if (path === '/api/nexus/relationships') {
      return json({
        summary: { total: 1, verified: 1, pending: 0, rejected: 0 },
        relationships: [
          {
            relationship_id: 'REL-1',
            source_system: 'gitea',
            source_object_type: 'issue',
            source_record_id: '1',
            target_system: 'dolibarr',
            target_object_type: 'product',
            target_record_id: '8',
            relationship_type: 'affects',
            match_method: 'gitea.issue_text+exact_product_ref',
            verification_status: 'VERIFIED',
            evidence: 'Exact product reference SKU-ROTOR-01',
            investigation_id: 'INV-IMPACT1',
            last_verified_at: '2026-12-04T10:00:00Z',
            created_at: '2026-12-04T10:00:00Z',
            updated_at: '2026-12-04T10:00:00Z',
          },
        ],
      });
    }
    if (path.endsWith('/refresh') && path.startsWith('/api/nexus/changes/')) {
      return json({
        event: { ...CHANGES[0], status: 'REFRESHED', refreshed_at: '2026-12-04T10:05:00Z' },
        impact: IMPACT,
      });
    }
    if (path.startsWith('/api/nexus/changes/')) {
      return json({ event: CHANGES[0], impact: IMPACT });
    }
    if (path === '/api/nexus/observability') {
      return json({ investigations: [], tool_calls: [], model_invocations: [], executions: [] });
    }
    if (path === '/api/nexus/integrations') {
      return json({
        integrations: [],
        synapse: {
          available: true,
          executable: 'synapse',
          diagnostics: { available: true },
          mcp: { transport_mode: 'hosted', hosted_ready: true },
        },
        builds: [],
      });
    }
    if (path === '/api/nexus/capabilities/registry') {
      return json({
        active_version: 1,
        version: 1,
        versions: [{ registry_version: 1, adopted_at: '2026-12-04T09:00:00Z' }],
        capabilities: [
          {
            registry_version: 1,
            integration_id: 'dolibarr',
            capability_id: 'dolibarr_stock_risk',
            tool_name: 'stock_risk',
            system: 'dolibarr',
            description: 'Stock deficit view adopted from a hosted build.',
            provenance: 'synapse_hosted_mcp',
            build_id: 'BLD-E2E1',
            enabled: false,
            review_status: 'PENDING_REVIEW',
            reviewed_by: null,
            reviewed_at: null,
          },
        ],
      });
    }
    return json({ detail: `Unhandled E2E route: ${method} ${path}` }, 404);
  });
}

async function signIn(page: Page) {
  await page.goto('/console');
  await expect(page.getByLabel('Operator')).toBeVisible();
  await page.getByLabel('Operator').fill('maya.lin');
  await page.getByLabel('Password').fill('ops-manager-2026');
  await page.getByRole('button', { name: 'Sign in' }).click();
  await expect(page.getByRole('heading', { name: 'New investigation' })).toBeVisible();
}

async function openSection(page: Page, label: string) {
  const viewport = page.viewportSize();
  if (viewport && viewport.width < 1024) {
    await page.getByRole('button', { name: 'Open navigation' }).click();
    await page.locator('div.fixed.inset-0').getByRole('button', { name: label, exact: false }).first().click();
    return;
  }
  await page.getByRole('button', { name: label, exact: false }).first().click();
}

test.beforeEach(async ({ page }) => {
  await mockApi(page);
});

test('sign in reaches the investigation workbench', async ({ page }) => {
  await signIn(page);
  await expect(page.getByLabel('Investigation query')).toBeVisible();
  await expect(page.getByRole('button', { name: /Run investigation/ })).toBeVisible();
});

test('notification centre reports work that needs review', async ({ page }) => {
  await signIn(page);
  const bell = page.getByRole('button', { name: /notifications/i });
  await expect(bell).toBeVisible();
  await bell.click();

  const menu = page.getByRole('menu', { name: 'Notifications' });
  await expect(menu).toBeVisible();
  await expect(menu.getByText(/capabilit.*awaiting review/i)).toBeVisible();

  await menu.getByRole('menuitem', { name: /capabilit/i }).click();
  await expect(page.getByRole('heading', { name: 'Capability Studio' })).toBeVisible();
  await expect(page.getByText('PENDING_REVIEW')).toBeVisible();
});

test('investigation renders evidence and proposes a governed action', async ({ page }) => {
  await signIn(page);
  await page.getByRole('button', { name: /Run investigation/ }).click();

  await expect(page.getByRole('heading', { name: 'Apex Components is delayed by a stock-out.' })).toBeVisible();
  await expect(page.getByText('SKU-ROTOR-01', { exact: false }).first()).toBeVisible();
  await expect(page.getByText('Raise a supplier order for the shortfall.')).toBeVisible();

  const propose = page.getByRole('button', { name: /Propose|Request approval|Create approval/i }).first();
  if (await propose.count()) {
    await propose.click();
    await expect(page.getByText(/Approval APR-E2E1 created/)).toBeVisible();
  }
});

test('approval can be signed and shows a verified execution', async ({ page }) => {
  await signIn(page);
  await openSection(page, 'Approvals');
  await expect(page.getByText('APR-E2E1')).toBeVisible();
  await page.getByRole('button', { name: 'Approve and execute' }).click();
  await expect(page.getByText(/VERIFIED|verified/i).first()).toBeVisible();
});

test('change timeline exposes ordering, impact and recalculation', async ({ page }) => {
  await signIn(page);
  await openSection(page, 'Change timeline');
  await expect(page.getByRole('heading', { name: 'Change timeline' })).toBeVisible();
  await expect(page.getByText('OUT_OF_ORDER')).toBeVisible();

  await page.getByRole('button', { name: 'Impact' }).first().click();
  await expect(page.getByText('1 verified edges')).toBeVisible();
  await expect(page.getByText('impact = relationship edges touching the changed record')).toBeVisible();

  await page.getByRole('button', { name: 'Recalculate' }).first().click();
  await expect(page.getByText('INV-IMPACT1')).toBeVisible();
});

test('relationship explorer renders explicit verified edges', async ({ page }) => {
  await signIn(page);
  await openSection(page, 'Relationships');
  await expect(page.getByRole('heading', { name: 'Relationship and impact explorer' })).toBeVisible();
  await expect(page.getByText('gitea:issue 1')).toBeVisible();
  await expect(page.getByText('dolibarr:product 8')).toBeVisible();
  await expect(page.getByText('INV-IMPACT1')).toBeVisible();
});

test('keyboard focus reaches the sign-in fields in order', async ({ page }) => {
  await page.goto('/console');
  await expect(page.getByLabel('Operator')).toBeVisible();
  await page.getByLabel('Operator').focus();
  await page.keyboard.press('Tab');
  await expect(page.getByLabel('Password')).toBeFocused();
});

test('mobile navigation opens, navigates and closes with Escape', async ({ page }, testInfo) => {
  test.skip(testInfo.project.name !== 'mobile', 'mobile-only behavior');
  await signIn(page);
  await page.getByRole('button', { name: 'Open navigation' }).click();
  const drawer = page.locator('div.fixed.inset-0');
  await expect(drawer.getByRole('button', { name: 'Change timeline', exact: true })).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(page.locator('div.fixed.inset-0')).toHaveCount(0);
});
