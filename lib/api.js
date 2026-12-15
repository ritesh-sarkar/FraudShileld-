/**
 * Backend-only API abstraction for FraudShield.
 *
 * This module does not contain mock business data or local prediction logic.
 */

const API_BASE_URL = (process.env.NEXT_PUBLIC_API_URL || 'http://127.0.0.1:8000').replace(/\/$/, '');
const API_MODE = 'backend';
const WRITE_TOKEN = process.env.NEXT_PUBLIC_FRAUDSHIELD_WRITE_TOKEN || 'fraudshield-demo-local';
const WRITE_HEADERS = { 'X-FraudShield-Demo-Token': WRITE_TOKEN };

async function fetchBackend(path, options = {}) {
  const response = await fetch(`${API_BASE_URL}${path}`, {
    ...options,
    headers: {
      Accept: 'application/json',
      ...(options.body ? { 'Content-Type': 'application/json' } : {}),
      ...(options.headers || {}),
    },
  });
  const text = await response.text();
  let body = null;
  if (text) {
    try {
      body = JSON.parse(text);
    } catch {
      throw new Error(`Backend returned invalid JSON (${response.status})`);
    }
  }
  if (!response.ok) {
    const detail = body?.detail;
    const message =
      typeof detail === 'string'
        ? detail
        : detail?.message || detail?.code || `Backend request failed (${response.status})`;
    throw new Error(message);
  }
  return body;
}

function toFrontendRisk(row) {
  const fusion = Number(row.fusion_risk ?? row.riskScore ?? 0);
  const riskScore = Math.max(0, Math.min(100, Math.round(fusion * 100)));
  const decision = String(row.prototype_decision || '').toUpperCase();
  const riskBand = String(row.risk_band || '').toUpperCase();
  const riskLevel =
    riskBand === 'HIGH'
      ? 'HIGH'
      : riskBand === 'MEDIUM'
        ? 'SUSPICIOUS'
        : riskBand === 'LOW'
          ? 'NORMAL'
          : riskScore >= 85
            ? 'HIGH'
            : riskScore >= 65
              ? 'SUSPICIOUS'
              : 'NORMAL';
  const status = decision === 'HOLD' ? 'Blocked' : decision === 'VERIFY' ? 'Under Review' : 'Approved';
  return { riskScore, riskLevel, status };
}

function mapBackendTransaction(row) {
  const risk = toFrontendRisk(row);
  return {
    id: row.transaction_id,
    senderAccount: row.sender_account_id,
    senderName: row.sender_account_id,
    senderAccountRisk: Number(row.sender_account_risk ?? 0),
    receiverAccount: row.receiver_account_id,
    receiverName: row.receiver_account_id,
    receiverAccountRisk: Number(row.receiver_account_risk ?? 0),
    amount: Number(row.amount || 0),
    currency: 'USD',
    type: 'Synthetic Transfer',
    timestamp: row.timestamp,
    ...risk,
    gnnProbability: risk.riskScore / 100,
    channel: 'Synthetic Simulation',
    location: 'AMLSim synthetic data',
    clusterId: null,
    alertReason: row.top_risk_signals || null,
    modelPredictions: [],
    evidence: [],
    aiExplanation: null,
    actionHistory: [],
  };
}

export function getApiConfig() {
  return {
    apiUrl: API_BASE_URL,
    mode: API_MODE,
    liveBackendConnected: true,
    gnnAdapterContractVersion: 'normalized-v1',
  };
}

export async function getDashboardStats() {
  const overview = await fetchBackend('/api/overview');
  const counts = overview.decision_counts || {};
  return {
    isPrototypeData: true,
    totalTransactions: {
      value: overview.test_transactions ?? null,
      sampleCount: overview.test_transactions ?? null,
      change: 'precomputed fixture',
      trend: 'up',
      periodLabel: 'AMLSim held-out synthetic test data',
    },
    fraudDetected: {
      value: counts.HOLD ?? null,
      change: 'HOLD simulation policy',
      trend: 'up',
      periodLabel: 'synthetic proxy decisions',
    },
    suspiciousTransactions: {
      value: counts.VERIFY ?? null,
      change: 'VERIFY simulation policy',
      trend: 'down',
      periodLabel: 'synthetic proxy decisions',
    },
    amountPrevented: {
      value: overview.amount_on_simulated_hold ?? null,
      change: 'simulated HOLD total',
      trend: 'up',
      periodLabel: 'synthetic held amount · no real funds prevented',
    },
  };
}

export async function getTransactionActivity(range = '24h') {
  const response = await fetchBackend(`/api/activity?range=${encodeURIComponent(range)}`);
  return {
    range,
    isPrototypeData: true,
    series: response.series || [],
  };
}

export async function getRiskDistribution() {
  const overview = await fetchBackend('/api/overview');
  const counts = overview.decision_counts || {};
  const total = overview.test_transactions ?? 0;
  const normal = counts.ALLOW ?? 0;
  const suspicious = counts.VERIFY ?? 0;
  const high = counts.HOLD ?? 0;
  return {
    isPrototypeData: true,
    total,
    buckets: [
      { key: 'NORMAL', name: 'Normal', count: normal, percentage: total ? Math.round((normal / total) * 100) : 0, color: '#16A34A' },
      { key: 'SUSPICIOUS', name: 'Suspicious', count: suspicious, percentage: total ? Math.round((suspicious / total) * 100) : 0, color: '#D97706' },
      { key: 'HIGH', name: 'High', count: high, percentage: total ? Math.round((high / total) * 100) : 0, color: '#DC2626' },
    ],
  };
}

export async function getTransactions(filters = {}) {
  const search = String(filters.search || '').trim();
  const limit = 500;
  const params = new URLSearchParams();
  if (search) params.set('search', search);
  const statusDecision =
    filters.status === 'Blocked'
      ? 'HOLD'
      : filters.status === 'Under Review'
        ? 'VERIFY'
        : filters.status === 'Approved'
          ? 'ALLOW'
          : '';
  const riskDecision =
    filters.riskLevel === 'HIGH'
      ? 'HOLD'
      : filters.riskLevel === 'SUSPICIOUS'
        ? 'VERIFY'
        : filters.riskLevel === 'NORMAL'
          ? 'ALLOW'
          : '';
  const requestedDecision = statusDecision || riskDecision;
  const decisions = requestedDecision ? [requestedDecision] : ['ALLOW', 'VERIFY', 'HOLD'];
  const responses = await Promise.all(
    decisions.map(async (decision) => {
      const requestParams = new URLSearchParams(params);
      requestParams.set('decision', decision);
      requestParams.set('limit', String(limit));
      return fetchBackend(`/api/transactions?${requestParams.toString()}`);
    })
  );
  let filtered = responses.flatMap((response) =>
    (response.items || []).map(mapBackendTransaction)
  );

  if (filters.status && filters.status !== 'ALL') {
    filtered = filtered.filter((tx) => tx.status === filters.status);
  }
  if (filters.riskLevel && filters.riskLevel !== 'ALL') {
    filtered = filtered.filter((tx) => tx.riskLevel === filters.riskLevel);
  }
  if (filters.minAmount !== '') {
    const value = Number(filters.minAmount);
    if (!Number.isNaN(value)) filtered = filtered.filter((tx) => tx.amount >= value);
  }
  if (filters.maxAmount !== '') {
    const value = Number(filters.maxAmount);
    if (!Number.isNaN(value)) filtered = filtered.filter((tx) => tx.amount <= value);
  }

  filtered.sort((a, b) => {
    if (filters.sortBy === 'amount') return filters.sortDir === 'asc' ? a.amount - b.amount : b.amount - a.amount;
    if (filters.sortBy === 'riskScore') return filters.sortDir === 'asc' ? a.riskScore - b.riskScore : b.riskScore - a.riskScore;
    if (filters.sortBy === 'id') return filters.sortDir === 'asc' ? a.id.localeCompare(b.id) : b.id.localeCompare(a.id);
    const left = new Date(a.timestamp).getTime();
    const right = new Date(b.timestamp).getTime();
    return filters.sortDir === 'asc' ? left - right : right - left;
  });

  const page = Math.max(1, Number(filters.page || 1));
  const pageSize = Math.max(1, Number(filters.pageSize || 10));
  const totalCount = filtered.length;
  const totalPages = Math.max(1, Math.ceil(totalCount / pageSize));
  const safePage = Math.min(page, totalPages);
  const start = (safePage - 1) * pageSize;
  return {
    items: filtered.slice(start, start + pageSize),
    allFiltered: filtered,
    totalCount,
    page: safePage,
    pageSize,
    totalPages,
    isPrototypeData: true,
    mode: 'PRECOMPUTED_DEMO',
  };
}

export async function getTransactionById(id) {
  const detail = await fetchBackend(`/api/transactions/${encodeURIComponent(id)}`);
  const transaction = mapBackendTransaction(detail.transaction);
  const risk = toFrontendRisk({
    ...detail.transaction,
    prototype_decision: detail.decision?.decision,
  });
  return {
    ...transaction,
    ...risk,
    gnnProbability: risk.riskScore / 100,
    evidence: (detail.reasons || []).map((reason, index) => ({
      id: `${reason.code || 'reason'}-${index}`,
      factor: reason.label || reason.code,
      category: 'Risk Component',
      severity: reason.score >= 0.85 ? 'CRITICAL' : reason.score >= 0.65 ? 'HIGH' : 'MEDIUM',
      weight: Math.round(Number(reason.score || 0) * 100),
      detail: reason.label || reason.code,
      source: 'backend_precomputed_demo',
    })),
    aiExplanation: {
      summary: 'Precomputed synthetic fixture detail; not a live model prediction.',
      contributingFactors: (detail.reasons || []).map((reason) => reason.label || reason.code),
      recommendedAction: detail.decision?.review_message || 'Simulation-only review.',
      confidence: null,
      modelRef: 'FraudShield backend demo fixture',
    },
  };
}

export async function getFraudAlerts() {
  const response = await fetchBackend('/api/transactions?limit=500');
  return (response.items || [])
    .map(mapBackendTransaction)
    .filter((tx) => tx.status === 'Blocked' || tx.status === 'Under Review')
    .sort((a, b) => b.riskScore - a.riskScore)
    .slice(0, 7)
    .map((tx) => ({
      id: `ALERT-${tx.id.replace(/[^A-Za-z0-9]/g, '').slice(-8)}`,
      transactionId: tx.id,
      severity: tx.riskLevel,
      reason: tx.alertReason || `Precomputed prototype risk score (${tx.riskScore})`,
      timestamp: tx.timestamp,
      riskScore: tx.riskScore,
      amount: tx.amount,
      status: tx.status,
      senderAccount: tx.senderAccount,
      receiverAccount: tx.receiverAccount,
    }));
}

export async function getGraphData(accountId = null, transactionSnapshot = null) {
  const transactions = Array.isArray(transactionSnapshot)
    ? transactionSnapshot
    : (
        await Promise.all(
          ['ALLOW', 'VERIFY', 'HOLD'].map((decision) =>
            fetchBackend(`/api/transactions?decision=${decision}&limit=500`)
          )
        )
      ).flatMap((response) => (response.items || []).map(mapBackendTransaction));

  if (transactions.length === 0) {
    return {
      label: 'Graph Visualization — Precomputed AMLSim Data',
      isPrototypeData: true,
      focusedAccountId: accountId,
      nodes: [],
      edges: [],
      clusters: [],
    };
  }

  const firstAccounts = await fetchBackend('/api/accounts?limit=500&offset=0');
  const pageOffsets = [];
  for (let offset = 500; offset < firstAccounts.total; offset += 500) {
    pageOffsets.push(offset);
  }
  const accountPages = await Promise.all(
    pageOffsets.map((offset) => fetchBackend(`/api/accounts?limit=500&offset=${offset}`))
  );
  const accountRows = [
    ...(firstAccounts.items || []),
    ...accountPages.flatMap((page) => page.items || []),
  ];

  const transactionStats = new Map();
  const getStats = (id) => {
    if (!transactionStats.has(id)) {
      transactionStats.set(id, {
        transactionCount: 0,
        totalInflow: 0,
        totalOutflow: 0,
        connectedAccounts: new Set(),
      });
    }
    return transactionStats.get(id);
  };
  for (const tx of transactions) {
    const sender = getStats(tx.senderAccount);
    const receiver = getStats(tx.receiverAccount);
    sender.transactionCount += 1;
    sender.totalOutflow += tx.amount;
    sender.connectedAccounts.add(tx.receiverAccount);
    receiver.transactionCount += 1;
    receiver.totalInflow += tx.amount;
    receiver.connectedAccounts.add(tx.senderAccount);
  }

  const accountsByTier = {
    normal: [],
    suspicious: [],
    'high-risk': [],
  };
  for (const account of accountRows) {
    const score = Number(account.account_risk_score || 0);
    const riskTier = score >= 0.85 ? 'high-risk' : score >= 0.65 ? 'suspicious' : 'normal';
    const stats = transactionStats.get(account.account_id);
    accountsByTier[riskTier].push({
      account,
      score,
      riskTier,
      transactionCount: stats?.transactionCount || 0,
    });
  }
  accountsByTier.normal.sort((a, b) => b.transactionCount - a.transactionCount || a.score - b.score);
  accountsByTier.suspicious.sort((a, b) => b.transactionCount - a.transactionCount || a.score - b.score);
  accountsByTier['high-risk'].sort((a, b) => b.transactionCount - a.transactionCount || b.score - a.score);
  const selectedAccounts = [
    ...accountsByTier.normal.slice(0, 34),
    ...accountsByTier.suspicious.slice(0, 33),
    ...accountsByTier['high-risk'].slice(0, 33),
  ];
  if (selectedAccounts.length < 100) {
    const selectedIds = new Set(selectedAccounts.map(({ account }) => account.account_id));
    const remainder = Object.values(accountsByTier)
      .flat()
      .filter(({ account }) => !selectedIds.has(account.account_id))
      .sort((a, b) => b.transactionCount - a.transactionCount);
    selectedAccounts.push(...remainder.slice(0, 100 - selectedAccounts.length));
  }

  const nodes = [];
  for (const [index, entry] of selectedAccounts.entries()) {
    const { account, score, riskTier } = entry;
    const id = account.account_id;
    const stats = transactionStats.get(id);
    const column = index % 5;
    const row = Math.floor(index / 5);
    nodes.push({
      id,
      type: 'accountNode',
      position: { x: 40 + column * 240, y: 40 + row * 150 },
      data: {
        accountId: id,
        label: id,
        accountType: 'Synthetic AMLSim account',
        jurisdiction: 'Synthetic',
        riskTier,
        riskScore: Math.round(score * 100),
        clusterId: null,
        clusterName: 'Precomputed AMLSim graph',
        transactionCount: stats?.transactionCount || 0,
        totalInflow: stats?.totalInflow || 0,
        totalOutflow: stats?.totalOutflow || 0,
        connectedAccounts: Array.from(stats?.connectedAccounts || []),
        isFocused: accountId === id,
      },
    });
  }
  const nodeIds = new Set(nodes.map((node) => node.id));
  const edges = transactions
    .filter((tx) => nodeIds.has(tx.senderAccount) && nodeIds.has(tx.receiverAccount))
    .map((tx) => ({
      id: tx.id,
      source: tx.senderAccount,
      target: tx.receiverAccount,
      data: {
        transactionId: tx.id,
        amount: tx.amount,
        timestamp: tx.timestamp,
        riskScore: tx.riskScore,
        riskLevel: tx.riskLevel,
        status: tx.status,
        type: tx.type,
        edgeTier: tx.riskScore >= 85 ? 'high-risk' : tx.riskScore >= 65 ? 'suspicious' : 'normal',
        clusterId: null,
      },
    }));
  return {
    label: 'Graph Visualization — Precomputed AMLSim Data',
    isPrototypeData: true,
    focusedAccountId: accountId,
    nodes,
    edges,
    clusters: [],
  };
}

export async function getAccounts(search = '', limit = 100, offset = 0) {
  const params = new URLSearchParams();
  if (search) params.set('search', search);
  params.set('limit', String(limit));
  params.set('offset', String(offset));
  return fetchBackend(`/api/accounts?${params.toString()}`);
}

export async function getAccountById(accountId) {
  return fetchBackend(`/api/accounts/${encodeURIComponent(accountId)}`);
}

export async function submitPrediction(payload) {
  return fetchBackend('/api/predict', {
    method: 'POST',
    body: JSON.stringify(payload),
  });
}

export async function getPredictions(limit = 100) {
  return fetchBackend(`/api/predictions?limit=${encodeURIComponent(limit)}`);
}

export async function getPredictionById(predictionId) {
  return fetchBackend(`/api/predictions/${encodeURIComponent(predictionId)}`);
}

export async function getModelMetrics(mode = 'live') {
  const health = await fetchBackend('/api/health');
  const models = await fetchBackend('/api/models');
  return {
    isDemo: mode !== 'live',
    status: health.status,
    apiUrl: API_BASE_URL,
    message:
      mode === 'live'
        ? 'Backend runtime status; historical/evaluation metrics remain synthetic and separately reported.'
        : 'No current model evaluation metrics are invented by the frontend.',
    modelRegistry: models.runtime_registry?.models || {},
    runtimeValidation: models.runtime_validation || [],
  };
}

export async function getSystemStatus() {
  const health = await fetchBackend('/api/health');
  return {
    isPrototypeData: true,
    services: [
      { id: 'demo-api', name: 'FraudShield API', status: health.status, state: health.status === 'ready' ? 'prototype' : 'integration_pending', detail: health.data_source, updatedAt: 'Live HTTP health' },
      { id: 'precomputed-demo', name: 'Precomputed Demo', status: health.modes?.PRECOMPUTED_DEMO || 'unknown', state: 'precomputed_demo', detail: 'Synthetic fixture-backed routes', updatedAt: 'Live HTTP health' },
      { id: 'replay', name: 'REPLAY Inference', status: health.modes?.REPLAY || 'unknown', state: 'integration_pending', detail: 'Trusted replay context readiness', updatedAt: 'Live HTTP health' },
      { id: 'live', name: 'LIVE Inference', status: health.modes?.LIVE || 'unknown', state: 'integration_pending', detail: 'Controlled synthetic provider', updatedAt: 'Live HTTP health' },
    ],
  };
}

export async function getNotifications() {
  const response = await fetchBackend('/api/notifications?limit=20');
  return response.items || [];
}

export async function evaluateGuardian(payload) {
  return fetchBackend('/api/guardian/evaluate', { method: 'POST', body: JSON.stringify(payload) });
}

export async function initializeLiveContext(payload) {
  return fetchBackend('/api/live/initialize', { method: 'POST', headers: WRITE_HEADERS, body: JSON.stringify(payload) });
}

export async function getLiveStatus() {
  return fetchBackend('/api/live/status');
}

export async function submitLiveTransaction(payload) {
  return fetchBackend('/api/live/submit', { method: 'POST', headers: WRITE_HEADERS, body: JSON.stringify(payload) });
}

export async function resetLiveContext() {
  return fetchBackend('/api/live/reset', { method: 'POST', headers: WRITE_HEADERS });
}

export async function startSimulation(payload) {
  return fetchBackend('/api/simulation/start', { method: 'POST', body: JSON.stringify(payload) });
}

export async function getSimulationStatus() {
  return fetchBackend('/api/simulation/status');
}

export async function getSimulationResults(limit = 100) {
  return fetchBackend(`/api/simulation/results?limit=${encodeURIComponent(limit)}`);
}

export async function getSimulationTransactions(limit = 100) {
  return fetchBackend(`/api/simulation/transactions?limit=${encodeURIComponent(limit)}`);
}

export async function stopSimulation() {
  return fetchBackend('/api/simulation/stop', { method: 'POST' });
}

export async function resetSimulation() {
  return fetchBackend('/api/simulation/reset', { method: 'POST' });
}

export async function updatePredictionReview(predictionId, payload) {
  return fetchBackend(`/api/predictions/${encodeURIComponent(predictionId)}/review`, {
    method: 'POST',
    headers: WRITE_HEADERS,
    body: JSON.stringify(payload),
  });
}
