'use client';

import { useCallback, useEffect, useMemo, useState } from 'react';
import { AnimatePresence, motion } from 'motion/react';
import {
  AlertCircle,
  Calculator,
  CheckCircle2,
  RefreshCw,
  RotateCcw,
  Shield,
} from 'lucide-react';
import Sidebar from './Sidebar';
import Topbar from './Topbar';
import OverviewCards from '@/components/dashboard/OverviewCards';
import TransactionChart from '@/components/dashboard/TransactionChart';
import RiskDistribution from '@/components/dashboard/RiskDistribution';
import RecentTransactions from '@/components/dashboard/RecentTransactions';
import FraudAlerts from '@/components/dashboard/FraudAlerts';
import SystemStatus from '@/components/dashboard/SystemStatus';
import TransactionFilters from '@/components/transactions/TransactionFilters';
import TransactionTable from '@/components/transactions/TransactionTable';
import TransactionDetails from '@/components/transactions/TransactionDetails';
import NetworkGraph from '@/components/graph/NetworkGraph';
import ModelMetrics from '@/components/performance/ModelMetrics';
import Modal from '@/components/ui/Modal';
import Badge from '@/components/ui/Badge';
import Button from '@/components/ui/Button';
import Card from '@/components/ui/Card';
import EmptyState from '@/components/ui/EmptyState';
import {
  getApiConfig,
  getDashboardStats,
  getFraudAlerts,
  getGraphData,
  getNotifications,
  getRiskDistribution,
  getSystemStatus,
  getTransactionActivity,
  getTransactions,
  evaluateGuardian,
} from '@/lib/api';
import { NAVIGATION_ITEMS, SIMULATED_ACTIONS } from '@/lib/constants';
import { exportTransactionsToCsv, formatCurrency, formatShortTime } from '@/lib/utils';

const DEFAULT_FILTERS = {
  search: '',
  riskLevel: 'ALL',
  status: 'ALL',
  minAmount: '',
  maxAmount: '',
  dateRange: 'all',
  sortBy: 'timestamp',
  sortDir: 'desc',
  page: 1,
  pageSize: 10,
};

export default function DashboardLayout({
  initialView = 'overview',
  initialTransactionId = null,
}) {
  const validInitialView = NAVIGATION_ITEMS.some((n) => n.id === initialView)
    ? initialView
    : 'overview';

  const [activeView, setActiveView] = useState(validInitialView);
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const [monitoringActive, setMonitoringActive] = useState(true);

  // Core transaction ledger is loaded exclusively from the backend.
  const [transactions, setTransactions] = useState([]);

  // Async API view slices
  const [loading, setLoading] = useState(true);
  const [errorMsg, setErrorMsg] = useState(null);
  const [stats, setStats] = useState(null);
  const [chartRange, setChartRange] = useState('24h');
  const [chartSeries, setChartSeries] = useState([]);
  const [chartLoading, setChartLoading] = useState(false);
  const [riskDist, setRiskDist] = useState(null);
  const [alerts, setAlerts] = useState([]);
  const [systemServices, setSystemServices] = useState([]);
  const [graphData, setGraphData] = useState(null);
  const [notifications, setNotifications] = useState([]);

  // Monitoring filters & paginated result
  const [filters, setFilters] = useState(DEFAULT_FILTERS);
  const [tableResult, setTableResult] = useState({
    items: [],
    allFiltered: [],
    totalCount: 0,
    page: 1,
    pageSize: 10,
    totalPages: 1,
  });

  // Investigation drawer & dedicated Investigations workspace state
  const [drawerTxId, setDrawerTxId] = useState(initialTransactionId);
  const [workspaceTxId, setWorkspaceTxId] = useState(initialTransactionId || null);
  const [investigationQueueFilter, setInvestigationQueueFilter] = useState('priority');
  const [manualReviews, setManualReviews] = useState({});
  const [focusedAccountId, setFocusedAccountId] = useState(null);

  // Utility modals & toast
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [profileOpen, setProfileOpen] = useState(false);
  const [systemModalOpen, setSystemModalOpen] = useState(false);
  const [toast, setToast] = useState(null);

  const [guardianApiResult, setGuardianApiResult] = useState(null);
  const [guardianApiError, setGuardianApiError] = useState(null);

  const apiConfig = useMemo(() => getApiConfig(), []);

  const showToast = useCallback((message, tone = 'info') => {
    setToast({ id: Date.now(), message, tone });
  }, []);

  const handleManualReview = useCallback((transactionId, actionId, notes) => {
    const action = SIMULATED_ACTIONS.find((item) => item.id === actionId);
    if (!action) {
      showToast('Unsupported demo review action.', 'critical');
      return;
    }
    const transaction = transactions.find((item) => item.id === transactionId);

    const entry = {
      id: `${transactionId}-${Date.now()}-${action.id}`,
      action: action.label,
      status: action.resultingStatus,
      actor: 'Demo analyst',
      notes: String(notes || '').trim(),
      timestamp: new Date().toISOString(),
    };

    setManualReviews((current) => ({
      ...current,
      [transactionId]: {
        status: action.resultingStatus,
        label: action.label,
        originalStatus: transaction?.status,
        history: [entry, ...(current[transactionId]?.history || [])],
      },
    }));
    showToast(`${action.label} recorded for this browser session only.`, 'success');
  }, [showToast, transactions]);

  useEffect(() => {
    if (!toast) return undefined;
    const timer = setTimeout(() => setToast(null), 4000);
    return () => clearTimeout(timer);
  }, [toast]);

  useEffect(() => {
    let cancelled = false;
    getTransactions({ ...DEFAULT_FILTERS, pageSize: 500 })
      .then((result) => {
        if (!cancelled) setTransactions(result.allFiltered || []);
      })
      .catch((err) => {
        if (!cancelled) setErrorMsg(err?.message || 'Unable to load backend transactions.');
      });
    return () => {
      cancelled = true;
    };
  }, []);

  // Manual refresh helper for retry & refresh buttons
  const loadDashboardData = useCallback(async (txSnapshot, activeRange) => {
    try {
      const [statsRes, activityRes, distRes, alertsRes, sysRes, graphRes, notifRes] =
        await Promise.all([
          getDashboardStats(txSnapshot),
          getTransactionActivity(activeRange),
          getRiskDistribution(txSnapshot),
          getFraudAlerts(txSnapshot),
          getSystemStatus(),
          getGraphData(null, txSnapshot),
          getNotifications(),
        ]);

      setErrorMsg(null);
      setStats(statsRes);
      setChartSeries(activityRes.series);
      setRiskDist(distRes);
      setAlerts(alertsRes);
      setSystemServices(sysRes.services);
      setGraphData(graphRes);
      setNotifications((prev) => (prev.length > 0 ? prev : notifRes));
    } catch (err) {
      setErrorMsg(err?.message || 'Unable to load FraudShield prototype telemetry.');
    } finally {
      setLoading(false);
    }
  }, []);

  // Reactive API refresh when transaction ledger or chart range updates
  useEffect(() => {
    let cancelled = false;
    Promise.all([
      getDashboardStats(transactions),
      getTransactionActivity(chartRange),
      getRiskDistribution(transactions),
      getFraudAlerts(transactions),
      getSystemStatus(),
      getGraphData(null, transactions),
      getNotifications(),
    ])
      .then(([statsRes, activityRes, distRes, alertsRes, sysRes, graphRes, notifRes]) => {
        if (cancelled) return;
        setErrorMsg(null);
        setStats(statsRes);
        setChartSeries(activityRes.series);
        setRiskDist(distRes);
        setAlerts(alertsRes);
        setSystemServices(sysRes.services);
        setGraphData(graphRes);
        setNotifications((prev) => (prev.length > 0 ? prev : notifRes));
      })
      .catch((err) => {
        if (!cancelled) {
          setErrorMsg(err?.message || 'Unable to load FraudShield prototype telemetry.');
        }
      })
      .finally(() => {
        if (!cancelled) {
          setLoading(false);
        }
      });

    return () => {
      cancelled = true;
    };
  }, [transactions, chartRange]);

  // Refresh filtered monitoring table whenever filters or transactions update
  useEffect(() => {
    let active = true;
    getTransactions(filters, transactions).then((res) => {
      if (active) setTableResult(res);
    });
    return () => {
      active = false;
    };
  }, [filters, transactions]);

  const handleChartRangeChange = async (nextRange) => {
    setChartRange(nextRange);
    setChartLoading(true);
    try {
      const res = await getTransactionActivity(nextRange);
      setChartSeries(res.series);
    } finally {
      setChartLoading(false);
    }
  };

  const handleSelectView = (viewId) => {
    setActiveView(viewId);
    if (typeof window !== 'undefined') {
      const url = new URL(window.location.href);
      url.searchParams.set('view', viewId);
      window.history.replaceState({}, '', url.toString());
    }
  };

  const handleOpenTransaction = (txId) => {
    setWorkspaceTxId(txId);
    if (activeView === 'investigations') {
      setDrawerTxId(null);
    } else {
      setDrawerTxId(txId);
    }
  };

  const handleInspectInGraph = (accountId) => {
    setDrawerTxId(null);
    setFocusedAccountId(accountId);
    handleSelectView('graph');
  };

  const handleNavigateFilteredTransactions = (partialFilters) => {
    setFilters((prev) => ({
      ...DEFAULT_FILTERS,
      ...partialFilters,
      page: 1,
      pageSize: prev.pageSize,
    }));
    handleSelectView('transactions');
  };

  const handleResetPrototypeSession = () => {
    getTransactions({ ...DEFAULT_FILTERS, pageSize: 500 })
      .then((result) => {
        setTransactions(result.allFiltered || []);
        setFilters(DEFAULT_FILTERS);
        setSettingsOpen(false);
        showToast('Backend transaction ledger refreshed.', 'info');
      })
      .catch((err) => {
        showToast(err?.message || 'Unable to refresh backend transaction ledger.', 'critical');
      });
  };

  const currentNav = useMemo(
    () => NAVIGATION_ITEMS.find((item) => item.id === activeView) || NAVIGATION_ITEMS[0],
    [activeView]
  );

  const investigationCount = useMemo(() => {
    const holdCount = Number(stats?.fraudDetected?.value || 0);
    const verifyCount = Number(stats?.suspiciousTransactions?.value || 0);
    const actionedCaseCount = Object.values(manualReviews).filter((review) =>
      ['Under Review', 'Blocked', 'Flagged'].includes(review.originalStatus)
    ).length;
    return Math.max(holdCount + verifyCount - actionedCaseCount, 0);
  }, [stats, manualReviews]
  );

  const drawerTransaction = useMemo(
    () => transactions.find((tx) => tx.id === drawerTxId) || null,
    [transactions, drawerTxId]
  );

  const investigationQueue = useMemo(() => {
    return [...transactions]
      .filter((tx) => {
        if (investigationQueueFilter === 'priority') {
          return tx.riskLevel === 'HIGH' || tx.riskLevel === 'SUSPICIOUS';
        }
        if (investigationQueueFilter === 'review') {
          const reviewStatus = manualReviews[tx.id]?.status;
          return (
            (tx.status === 'Under Review' || tx.status === 'Blocked' || tx.status === 'Flagged') &&
            !reviewStatus
          );
        }
        if (investigationQueueFilter === 'escalated') {
          return ['ESCALATED', 'HOLD_REQUESTED'].includes(manualReviews[tx.id]?.status);
        }
        if (investigationQueueFilter === 'completed') {
          return ['REVIEWED', 'CLOSED'].includes(manualReviews[tx.id]?.status);
        }
        return true;
      })
      .sort((a, b) => b.riskScore - a.riskScore);
  }, [transactions, investigationQueueFilter, manualReviews]);

  const workspaceTransaction = useMemo(
    () =>
      transactions.find((tx) => tx.id === workspaceTxId) ||
      investigationQueue[0] ||
      transactions[0] ||
      null,
    [transactions, workspaceTxId, investigationQueue]
  );

  const actionNeededCount = useMemo(
    () =>
      transactions.filter(
        (tx) =>
          ['Under Review', 'Blocked', 'Flagged'].includes(tx.status) &&
          !manualReviews[tx.id]?.status
      ).length,
    [transactions, manualReviews]
  );
  const escalatedCount = useMemo(
    () =>
      Object.values(manualReviews).filter((review) =>
        ['ESCALATED', 'HOLD_REQUESTED'].includes(review.status)
      ).length,
    [manualReviews]
  );
  const completedReviewCount = useMemo(
    () =>
      Object.values(manualReviews).filter((review) =>
        ['REVIEWED', 'CLOSED'].includes(review.status)
      ).length,
    [manualReviews]
  );
  const priorityCount = useMemo(
    () => transactions.filter((tx) => tx.riskLevel === 'HIGH' || tx.riskLevel === 'SUSPICIOUS').length,
    [transactions]
  );

  return (
    <div className="flex min-h-screen bg-[#F8FAFC] text-[#0F172A]">
      <Sidebar
        activeView={activeView}
        onSelectView={handleSelectView}
        collapsed={sidebarCollapsed}
        onToggleCollapse={() => setSidebarCollapsed((c) => !c)}
        mobileOpen={mobileMenuOpen}
        onCloseMobile={() => setMobileMenuOpen(false)}
        investigationCount={investigationCount}
        onOpenSettings={() => setSettingsOpen(true)}
        onOpenProfile={() => setProfileOpen(true)}
        onOpenSystemStatus={() => setSystemModalOpen(true)}
      />

      <div className="flex min-w-0 flex-1 flex-col">
        <Topbar
          currentNav={currentNav}
          transactions={transactions}
          notifications={notifications}
          monitoringActive={monitoringActive}
          onToggleMonitoring={() => {
            setMonitoringActive((prev) => {
              const next = !prev;
              showToast(
                next
                  ? 'Simulated real-time monitoring stream resumed.'
                  : 'Simulated real-time monitoring stream paused.',
                'info'
              );
              return next;
            });
          }}
          onOpenMobileMenu={() => setMobileMenuOpen(true)}
          onSelectTransaction={handleOpenTransaction}
          onSelectAccount={handleInspectInGraph}
          onMarkAllNotificationsRead={() =>
            setNotifications((prev) => prev.map((n) => ({ ...n, read: true })))
          }
          onMarkNotificationRead={(id) =>
            setNotifications((prev) =>
              prev.map((n) => (n.id === id ? { ...n, read: true } : n))
            )
          }
          onOpenProfile={() => setProfileOpen(true)}
        />

        {/* Main Workspace Canvas */}
        <main className="mx-auto w-full max-w-[1440px] flex-1 px-4 py-6 sm:px-6">
          {errorMsg ? (
            <EmptyState
              icon={AlertCircle}
              title="Telemetry Load Error"
              description={errorMsg}
              actionLabel="Retry Prototype Load"
              onAction={() => {
                setLoading(true);
                loadDashboardData(transactions, chartRange);
              }}
            />
          ) : (
            <AnimatePresence mode="wait">
              <motion.div
                key={activeView}
                initial={{ opacity: 0, y: 6 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0 }}
                transition={{ duration: 0.16, ease: [0.16, 1, 0.3, 1] }}
              >
                {/* 1. OVERVIEW DASHBOARD */}
                {activeView === 'overview' && (
                  <div className="space-y-6">
                    <OverviewCards
                      stats={stats}
                      loading={loading}
                      onNavigateFilter={handleNavigateFilteredTransactions}
                    />

                    <div className="grid grid-cols-1 gap-5 xl:grid-cols-12">
                      <div className="xl:col-span-8">
                        <TransactionChart
                          data={chartSeries}
                          range={chartRange}
                          onRangeChange={handleChartRangeChange}
                          loading={loading || chartLoading}
                        />
                      </div>
                      <div className="xl:col-span-4">
                        <RiskDistribution
                          distribution={riskDist}
                          loading={loading}
                          onSelectRisk={(riskLevel) =>
                            handleNavigateFilteredTransactions({ riskLevel })
                          }
                        />
                      </div>
                    </div>

                    <RecentTransactions
                      transactions={transactions}
                      loading={loading}
                      onSelectTransaction={handleOpenTransaction}
                      onViewAll={() => handleSelectView('transactions')}
                    />

                    <div className="grid grid-cols-1 gap-5 xl:grid-cols-12">
                      <div className="xl:col-span-7">
                        <FraudAlerts
                          alerts={alerts}
                          loading={loading}
                          onInvestigate={handleOpenTransaction}
                        />
                      </div>
                      <div className="xl:col-span-5">
                        <SystemStatus services={systemServices} loading={loading} />
                      </div>
                    </div>
                  </div>
                )}

                {/* 2. TRANSACTION MONITORING */}
                {activeView === 'transactions' && (
                  <div className="space-y-5">
                    <TransactionFilters
                      filters={filters}
                      onChange={(patch) => setFilters((prev) => ({ ...prev, ...patch }))}
                      onReset={() => setFilters(DEFAULT_FILTERS)}
                      onExportCsv={() => {
                        exportTransactionsToCsv(tableResult.allFiltered || []);
                        showToast(
                          `Exported ${tableResult.totalCount} prototype records to CSV.`,
                          'success'
                        );
                      }}
                      totalResults={tableResult.totalCount}
                    />

                    <TransactionTable
                      transactions={tableResult.items}
                      totalCount={tableResult.totalCount}
                      page={tableResult.page}
                      pageSize={tableResult.pageSize}
                      totalPages={tableResult.totalPages}
                      sortBy={filters.sortBy}
                      sortDir={filters.sortDir}
                      loading={loading}
                      onSort={(sortBy, sortDir) =>
                        setFilters((prev) => ({ ...prev, sortBy, sortDir, page: 1 }))
                      }
                      onPageChange={(page) => setFilters((prev) => ({ ...prev, page }))}
                      onSelectTransaction={handleOpenTransaction}
                      onResetFilters={() => setFilters(DEFAULT_FILTERS)}
                    />
                  </div>
                )}

                {/* 3. GRAPH INTELLIGENCE */}
                {activeView === 'graph' && (
                  <NetworkGraph
                    graphData={graphData}
                    focusedAccountId={focusedAccountId}
                    onOpenTransaction={(txId) => {
                      setWorkspaceTxId(txId);
                      setDrawerTxId(txId);
                    }}
                  />
                )}

                {/* 4. INVESTIGATIONS WORKSPACE */}
                {activeView === 'investigations' && (
                  <div className="grid grid-cols-1 gap-5 xl:grid-cols-12">
                    {/* Case Queue */}
                    <div className="xl:col-span-4">
                      <Card
                        title="Investigation Queue"
                        subtitle="Select a flagged or reviewed transaction to inspect"
                        noPadding
                        action={
                          <div className="text-right font-mono text-[11px] tabular-nums text-[#64748B]">
                            <div>{investigationQueue.length} cases in view</div>
                            <div>{actionNeededCount} pending review · {escalatedCount} escalated</div>
                          </div>
                        }
                      >
                        <div className="border-b border-[#E2E8F0] px-4 py-3">
                          <div className="grid w-full grid-cols-2 gap-1 rounded-md border border-[#E2E8F0] bg-[#F1F5F9] p-1">
                            {[
                              { id: 'priority', label: `High & Suspicious (${priorityCount})` },
                              { id: 'review', label: `Action Needed (${actionNeededCount})` },
                              { id: 'escalated', label: `Escalated (${escalatedCount})` },
                              { id: 'completed', label: `Reviewed (${completedReviewCount})` },
                              { id: 'all', label: `All (${transactions.length})` },
                            ].map((tab) => (
                              <button
                                key={tab.id}
                                type="button"
                                onClick={() => setInvestigationQueueFilter(tab.id)}
                                className={`rounded px-2 py-1.5 text-xs font-medium whitespace-nowrap cursor-pointer transition-colors ${
                                  investigationQueueFilter === tab.id
                                    ? 'bg-white text-[#0284C7] shadow-xs'
                                    : 'text-[#475569] hover:text-[#0F172A]'
                                }`}
                              >
                                {tab.label}
                              </button>
                            ))}
                          </div>
                        </div>

                        <div className="max-h-[760px] divide-y divide-[#F1F5F9] overflow-y-auto">
                          {investigationQueue.map((tx) => {
                            const selected = workspaceTransaction?.id === tx.id;
                            return (
                              <button
                                key={tx.id}
                                type="button"
                                onClick={() => setWorkspaceTxId(tx.id)}
                                className={`flex w-full flex-col gap-1.5 px-4 py-3.5 text-left transition-colors cursor-pointer ${
                                  selected
                                    ? 'bg-[#F0F9FF] ring-1 ring-inset ring-[#BAE6FD]'
                                    : 'hover:bg-[#F8FAFC]'
                                }`}
                              >
                                <div className="flex items-center justify-between gap-2">
                                  <span className="font-mono text-xs font-semibold text-[#0284C7]">
                                    {tx.id}
                                  </span>
                                  <div className="flex items-center gap-1.5">
                                    <Badge
                                      variant={
                                        tx.riskLevel === 'CRITICAL'
                                          ? 'critical'
                                          : tx.riskLevel === 'HIGH'
                                            ? 'high'
                                            : tx.riskLevel === 'MEDIUM' || tx.riskLevel === 'SUSPICIOUS'
                                              ? 'warning'
                                              : 'success'
                                      }
                                    >
                                      Score {tx.riskScore}
                                    </Badge>
                                  </div>
                                </div>

                                <div className="flex items-center justify-between gap-2 text-xs">
                                  <span className="font-mono text-[#475569] truncate">
                                    {tx.senderAccount} → {tx.receiverAccount}
                                  </span>
                                  <span className="font-mono font-semibold tabular-nums text-[#0F172A] shrink-0">
                                    {formatCurrency(tx.amount, { maximumFractionDigits: 0 })}
                                  </span>
                                </div>

                                <div className="flex items-center justify-between text-[11px] text-[#64748B]">
                                  <span>{manualReviews[tx.id]?.label || tx.status}</span>
                                  <span className="font-mono tabular-nums">
                                    {formatShortTime(tx.timestamp)}
                                  </span>
                                </div>
                              </button>
                            );
                          })}
                        </div>
                      </Card>
                    </div>

                    {/* Full Investigation Panel */}
                    <div className="xl:col-span-8">
                      {workspaceTransaction ? (
                        <TransactionDetails
                          transaction={workspaceTransaction}
                          manualReview={manualReviews[workspaceTransaction.id]}
                          onManualReview={handleManualReview}
                          onInspectInGraph={handleInspectInGraph}
                        />
                      ) : (
                        <EmptyState
                          title="Select a transaction to investigate"
                          description="Pick any transaction from the queue to inspect risk scores, model prediction slots, and evidence."
                        />
                      )}
                    </div>
                  </div>
                )}

                {/* 5. MODEL PERFORMANCE */}
                {activeView === 'performance' && <ModelMetrics />}
              </motion.div>
            </AnimatePresence>
          )}
        </main>
      </div>

      {/* Transaction Investigation Slide-Over Drawer (from Overview / Monitoring / Graph / Search) */}
      <Modal
        isOpen={Boolean(drawerTransaction)}
        onClose={() => setDrawerTxId(null)}
        variant="drawer"
        size="xl"
        title={
          drawerTransaction
            ? `Investigation — ${drawerTransaction.id}`
            : 'Transaction Investigation'
        }
        subtitle={
          drawerTransaction
            ? `${drawerTransaction.senderAccount} → ${drawerTransaction.receiverAccount} · ${formatCurrency(drawerTransaction.amount)}`
            : ''
        }
        headerExtra={
          drawerTransaction && (
            <Button
              variant="secondary"
              size="xs"
              onClick={() => {
                setWorkspaceTxId(drawerTransaction.id);
                setDrawerTxId(null);
                handleSelectView('investigations');
              }}
            >
              Open Full Workspace
            </Button>
          )
        }
      >
        {drawerTransaction && (
          <TransactionDetails
            transaction={drawerTransaction}
            manualReview={manualReviews[drawerTransaction.id]}
            onManualReview={handleManualReview}
            onInspectInGraph={handleInspectInGraph}
          />
        )}
      </Modal>

      {/* Settings & Integration Config Modal */}
      <Modal
        isOpen={settingsOpen}
        onClose={() => setSettingsOpen(false)}
        variant="center"
        size="lg"
        title="Prototype Settings & Backend Integration"
        subtitle="Inspect environment configuration and test demo scoring rules"
      >
        <div className="space-y-5">
          {/* API Integration Config */}
          <div className="rounded-md border border-[#E2E8F0] bg-[#F8FAFC] p-4 space-y-2.5 text-xs">
            <div className="flex items-center justify-between">
              <span className="font-medium text-[#0F172A]">Backend API Endpoint</span>
              <Badge variant={apiConfig.liveBackendConnected ? 'success' : 'warning'}>
                {apiConfig.liveBackendConnected ? 'Backend Adapter Active' : 'Backend Unavailable'}
              </Badge>
            </div>
            <div className="rounded border border-[#E2E8F0] bg-white px-3 py-2 font-mono text-[11px] text-[#0369A1]">
              NEXT_PUBLIC_API_URL={apiConfig.apiUrl}
            </div>
            <p className="text-[11px] leading-relaxed text-[#475569]">
              All dashboard views route through <code className="font-mono font-medium text-[#0F172A]">lib/api.js</code>. Connect a live GNN Edge Classifier backend service without modifying React components.
            </p>
          </div>

          {/* Backend Guardian Calculator */}
          <div className="rounded-md border border-[#E2E8F0] bg-[#F8FAFC] p-4 space-y-3">
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-2 text-xs font-semibold text-[#0F172A]">
                <Calculator className="h-4 w-4 text-[#0284C7]" />
                Backend Guardian
              </div>
              <Badge variant="neutral">SIMULATION_ONLY</Badge>
            </div>
            <div className="flex flex-wrap items-center justify-between gap-3 border-t border-[#E2E8F0] pt-3">
              <Button
                variant="secondary"
                size="sm"
                onClick={async () => {
                  setGuardianApiError(null);
                  setGuardianApiResult(null);
                  try {
                    const response = await evaluateGuardian({
                      xgb_rank_risk: 0.65,
                      edge_rank_risk: 0.65,
                      account_rank_risk: 0.65,
                      anomaly_rank_risk: 0.65,
                    });
                    setGuardianApiResult(response);
                  } catch (error) {
                    setGuardianApiError(error?.message || 'Guardian API request failed.');
                  }
                }}
              >
                Test Backend Guardian
              </Button>
              {guardianApiError ? (
                <span className="text-xs text-[#DC2626]">{guardianApiError}</span>
              ) : guardianApiResult ? (
                <span className="font-mono text-xs font-semibold text-[#0369A1]">
                  {guardianApiResult.guardian.decision} · {guardianApiResult.mode}
                </span>
              ) : (
                <span className="text-xs text-[#64748B]">Backend call uses caller-supplied normalized ranks.</span>
              )}
            </div>
          </div>

          {/* Reset Session */}
          <div className="flex flex-wrap items-center justify-between gap-3 border-t border-[#E2E8F0] pt-4">
            <Button variant="danger" size="sm" onClick={handleResetPrototypeSession}>
              <RotateCcw className="h-3.5 w-3.5" />
              Refresh Backend Ledger
            </Button>
          </div>
        </div>
      </Modal>

      {/* Analyst Profile Modal */}
      <Modal
        isOpen={profileOpen}
        onClose={() => setProfileOpen(false)}
        variant="center"
        size="md"
        title="Analyst Session Profile"
        subtitle="FraudShield SOC Hackathon Prototype"
      >
        <div className="space-y-4 text-xs">
          <div className="flex items-center gap-3.5 rounded-md border border-[#E2E8F0] bg-[#F8FAFC] p-4">
            <div className="flex h-12 w-12 items-center justify-center rounded-md border border-[#BAE6FD] bg-[#F0F9FF] font-mono text-base font-bold text-[#0284C7]">
              EV
            </div>
            <div>
              <div className="text-sm font-semibold text-[#0F172A]">Elena Vance</div>
              <div className="text-xs text-[#64748B]">Lead Financial Crime Analyst · Tier-2 SOC</div>
            </div>
          </div>

          <div className="rounded-md border border-[#E2E8F0] bg-[#F8FAFC] p-4 space-y-2 text-[#475569]">
            <div className="flex items-center gap-2 font-medium text-[#0F172A]">
              <Shield className="h-4 w-4 text-[#0284C7]" />
              Prototype Scope Notice
            </div>
            <p className="leading-relaxed">
              This workspace demonstrates FraudShield’s graph intelligence and risk triage using backend synthetic-data and model workflows. It does not authorize real financial actions.
            </p>
          </div>

          <div className="flex justify-end">
            <Button variant="secondary" size="sm" onClick={() => setProfileOpen(false)}>
              Close
            </Button>
          </div>
        </div>
      </Modal>

      {/* Quick System Status Modal (Accessible from Sidebar from any page) */}
      <Modal
        isOpen={systemModalOpen}
        onClose={() => setSystemModalOpen(false)}
        variant="center"
        size="lg"
        title="FraudShield Architecture Readiness"
        subtitle="Honest component maturity across frontend prototype & pending ML modules"
      >
        <div className="space-y-4">
          <SystemStatus services={systemServices} loading={loading} />
          <div className="flex items-center justify-between gap-2">
            <Button
              variant="secondary"
              size="sm"
              onClick={() => {
                setSystemModalOpen(false);
                handleSelectView('performance');
              }}
            >
              Open Model Performance
            </Button>
            <Button
              variant="ghost"
              size="sm"
              onClick={() => {
                loadDashboardData(transactions, chartRange);
                showToast('Refreshed prototype status checks.', 'info');
              }}
            >
              <RefreshCw className="h-3.5 w-3.5" />
              Refresh Status
            </Button>
          </div>
        </div>
      </Modal>

      {/* Backend Review Action Toast Feedback */}
      {toast && (
        <div
          role="status"
          aria-live="polite"
          className="fixed bottom-5 right-5 z-50 flex max-w-md items-center gap-2.5 rounded-md border border-[#CBD5E1] bg-white px-4 py-3 text-xs text-[#0F172A] shadow-xl"
        >
          <CheckCircle2
            className={`h-4 w-4 shrink-0 ${
              toast.tone === 'critical'
                ? 'text-[#DC2626]'
                : toast.tone === 'success'
                  ? 'text-[#16A34A]'
                  : 'text-[#0284C7]'
            }`}
          />
          <span className="leading-relaxed">{toast.message}</span>
        </div>
      )}
    </div>
  );
}
