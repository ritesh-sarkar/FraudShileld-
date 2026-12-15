'use client';

import { useState } from 'react';
import {
  Code2,
  GitBranch,
  History,
} from 'lucide-react';
import Card from '@/components/ui/Card';
import Badge from '@/components/ui/Badge';
import Button from '@/components/ui/Button';
import RiskAnalysis from '@/components/investigation/RiskAnalysis';
import ModelPredictions from '@/components/investigation/ModelPredictions';
import EvidencePanel from '@/components/investigation/EvidencePanel';
import AIExplanation from '@/components/investigation/AIExplanation';
import { formatCurrency, formatTimestamp } from '@/lib/utils';
import { SIMULATED_ACTIONS } from '@/lib/constants';
function statusVariant(status) {
  if (status === 'Blocked') return 'critical';
  if (status === 'Flagged') return 'high';
  if (status === 'Under Review') return 'warning';
  return 'success';
}

export default function TransactionDetails({
  transaction,
  manualReview,
  onManualReview,
  onInspectInGraph,
  actionBusy = false,
}) {
  const [showSchemaPayload, setShowSchemaPayload] = useState(false);
  const [reviewNotes, setReviewNotes] = useState('');

  if (!transaction) return null;

  const normalized = {
    transactionId: transaction.id,
    prediction: {
      fraudProbability: transaction.gnnProbability ?? null,
      riskScore: transaction.riskScore,
      riskLevel: transaction.riskLevel,
      prediction: transaction.status,
    },
    evidence: transaction.evidence || [],
    model: { name: 'FraudShield backend demo fixture', status: 'PRECOMPUTED_DEMO' },
    modelSuite: [],
    timestamp: transaction.timestamp,
  };

  return (
    <div className="space-y-5">
      {/* Transaction Overview */}
      <Card
        title="Transaction Overview"
        subtitle={`${transaction.channel} · ${transaction.location}`}
        action={
          <div className="flex flex-wrap items-center gap-2">
            <Badge variant={statusVariant(transaction.status)}>{transaction.status}</Badge>
            {onInspectInGraph && (
              <Button
                variant="secondary"
                size="xs"
                onClick={() => onInspectInGraph(transaction.senderAccount)}
              >
                <GitBranch className="h-3.5 w-3.5 text-[#0284C7]" />
                Inspect in Graph
              </Button>
            )}
          </div>
        }
      >
        <div className="grid grid-cols-2 gap-x-5 gap-y-4 sm:grid-cols-3">
          <div>
            <div className="text-[11px] text-[#64748B]">Transaction ID</div>
            <div className="mt-1 font-mono text-sm font-semibold text-[#0284C7]">
              {transaction.id}
            </div>
          </div>
          <div>
            <div className="text-[11px] text-[#64748B]">Amount</div>
            <div className="mt-1 font-mono text-sm font-semibold tabular-nums text-[#0F172A]">
              {formatCurrency(transaction.amount)} {transaction.currency}
            </div>
          </div>
          <div>
            <div className="text-[11px] text-[#64748B]">Transaction Type</div>
            <div className="mt-1 text-xs font-medium text-[#0F172A]">{transaction.type}</div>
          </div>
          <div>
            <div className="text-[11px] text-[#64748B]">Sender Account</div>
            <button
              type="button"
              onClick={() => onInspectInGraph?.(transaction.senderAccount)}
              className="mt-1 text-left font-mono text-xs font-medium text-[#0F172A] hover:text-[#0284C7] cursor-pointer"
            >
              {transaction.senderAccount}
            </button>
            <div className="text-[11px] text-[#64748B] truncate">{transaction.senderName}</div>
          </div>
          <div>
            <div className="text-[11px] text-[#64748B]">Receiver Account</div>
            <button
              type="button"
              onClick={() => onInspectInGraph?.(transaction.receiverAccount)}
              className="mt-1 text-left font-mono text-xs font-medium text-[#0F172A] hover:text-[#0284C7] cursor-pointer"
            >
              {transaction.receiverAccount}
            </button>
            <div className="text-[11px] text-[#64748B] truncate">{transaction.receiverName}</div>
          </div>
          <div>
            <div className="text-[11px] text-[#64748B]">Timestamp</div>
            <div className="mt-1 font-mono text-xs tabular-nums text-[#334155]">
              {formatTimestamp(transaction.timestamp)}
            </div>
          </div>
        </div>
      </Card>

      {/* Backend Persisted Review Actions */}
      <Card
        title="Analyst Review Actions"
        subtitle="Add a session-local manual review annotation"
        action={<Badge variant="warning">SIMULATION ONLY</Badge>}
      >
        <p className="text-xs leading-relaxed text-[#64748B]">
          Review actions are stored in this browser session only. They do not update the backend fixture, change its decision, authorize a payment, or block a real transaction.
        </p>

        {manualReview?.label && (
          <div className="mt-3 rounded-md border border-[#BAE6FD] bg-[#F0F9FF] px-3 py-2 text-xs">
            Current session review status: <strong>{manualReview.label}</strong>
          </div>
        )}

        {manualReview?.history?.length > 0 && (
          <div className="mt-4 border-t border-[#F1F5F9] pt-3">
            <div className="mb-2 flex items-center gap-1.5 text-[11px] font-medium text-[#64748B]">
              <History className="h-3.5 w-3.5" />
              Session Review History
            </div>
            <div className="space-y-1.5">
              {manualReview.history.map((entry) => (
                <div
                  key={entry.id}
                  className="flex flex-wrap items-start justify-between gap-2 rounded border border-[#E2E8F0] bg-[#F8FAFC] px-3 py-2 text-[11px]"
                >
                  <div className="space-y-1">
                    <div className="text-[#0F172A]">
                      {entry.action} · {entry.status.replaceAll('_', ' ')}
                      <span className="text-[#64748B]"> by {entry.actor}</span>
                    </div>
                    {entry.notes && <p className="text-[#475569]">{entry.notes}</p>}
                  </div>
                  <span className="font-mono tabular-nums text-[#64748B]">{formatTimestamp(entry.timestamp)}</span>
                </div>
              ))}
            </div>
          </div>
        )}

        <div className="mt-4 space-y-3 border-t border-[#F1F5F9] pt-3">
          <label htmlFor="manual-review-notes" className="block text-xs font-medium text-[#475569]">
            Review notes (optional)
          </label>
          <textarea
            id="manual-review-notes"
            value={reviewNotes}
            onChange={(event) => setReviewNotes(event.target.value)}
            rows={2}
            maxLength={1000}
            placeholder="Record the reason for your demo review action..."
            className="w-full rounded-md border border-[#CBD5E1] bg-white px-3 py-2 text-xs text-[#0F172A] placeholder:text-[#94A3B8] focus:border-[#0284C7] focus:outline-none"
          />
          <div className="flex flex-wrap gap-2">
            {SIMULATED_ACTIONS.map((action) => (
              <Button
                key={action.id}
                variant={action.variant}
                size="xs"
                disabled={!onManualReview || actionBusy}
                title={action.summary}
                onClick={() => {
                  onManualReview?.(transaction.id, action.id, reviewNotes);
                  setReviewNotes('');
                }}
              >
                {action.label}
              </Button>
            ))}
          </div>
        </div>
      </Card>

      {/* Risk Assessment */}
      <RiskAnalysis transaction={transaction} normalizedPrediction={normalized} />

      {/* Explainable Evidence + Simulated AI Explanation */}
      <EvidencePanel evidence={transaction.evidence} />
      <AIExplanation explanation={transaction.aiExplanation} />

      {/* Multi-Model Predictions */}
      <ModelPredictions models={transaction.modelPredictions} />

      {/* Integration-Ready Normalized Payload Inspector */}
      <Card
        title="Backend Prediction Context"
        subtitle="Data returned by the FraudShield backend; no frontend model is executed"
        action={
          <Button
            variant="secondary"
            size="xs"
            onClick={() => setShowSchemaPayload((prev) => !prev)}
          >
            <Code2 className="h-3.5 w-3.5" />
            {showSchemaPayload ? 'Hide JSON' : 'Inspect JSON'}
          </Button>
        }
      >
        {showSchemaPayload ? (
          <pre className="overflow-x-auto rounded-md border border-[#E2E8F0] bg-[#F8FAFC] p-3.5 font-mono text-[11px] leading-relaxed text-[#0369A1]">
            {JSON.stringify(
              {
                transactionId: normalized.transactionId,
                prediction: normalized.prediction,
                evidence: normalized.evidence.map((e) => ({
                  factor: e.factor,
                  severity: e.severity,
                  weight: e.weight,
                })),
                model: normalized.model,
                timestamp: normalized.timestamp,
              },
              null,
              2
            )}
          </pre>
        ) : (
          <p className="text-xs text-[#64748B]">
            Click <span className="font-medium text-[#0F172A]">Inspect JSON</span> to preview the backend-derived transaction context.
          </p>
        )}
      </Card>
    </div>
  );
}
