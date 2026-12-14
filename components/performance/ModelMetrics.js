'use client';

import { useEffect, useState } from 'react';
import { DatabaseZap, RefreshCw } from 'lucide-react';
import Card from '@/components/ui/Card';
import Badge from '@/components/ui/Badge';
import Button from '@/components/ui/Button';
import EmptyState from '@/components/ui/EmptyState';
import { getModelMetrics } from '@/lib/api';

export default function ModelMetrics() {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  const refresh = async () => {
    setLoading(true);
    setError(null);
    try {
      setData(await getModelMetrics('live'));
    } catch (err) {
      setError(err?.message || 'Unable to load backend model status.');
      setData(null);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    let cancelled = false;
    getModelMetrics('live')
      .then((response) => {
        if (!cancelled) setData(response);
      })
      .catch((err) => {
        if (!cancelled) {
          setError(err?.message || 'Unable to load backend model status.');
          setData(null);
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  if (loading) {
    return (
      <Card title="Model Runtime" subtitle="Loading backend runtime metadata">
        <div className="h-40 animate-pulse rounded bg-[#F1F5F9]" />
      </Card>
    );
  }

  if (error) {
    return (
      <EmptyState
        icon={DatabaseZap}
        title="Backend model metadata unavailable"
        description={error}
        actionLabel="Retry"
        onAction={refresh}
      />
    );
  }

  const registry = data?.modelRegistry || {};
  const models = Object.entries(registry);

  return (
    <div className="space-y-5">
      <Card
        title="Model Runtime Status"
        subtitle="Active reconstructed/runtime model versions reported by the backend"
        action={
          <Button variant="secondary" size="xs" onClick={refresh}>
            <RefreshCw className="h-3.5 w-3.5" />
            Refresh
          </Button>
        }
      >
        {models.length === 0 ? (
          <EmptyState
            icon={DatabaseZap}
            title="No runtime model registry returned"
            description="The backend did not provide reconstructed model metadata."
          />
        ) : (
          <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
            {models.map(([modelId, model]) => (
              <div key={modelId} className="rounded-lg border border-[#E2E8F0] bg-white p-4">
                <div className="flex items-center justify-between gap-3">
                  <div className="font-mono text-xs font-semibold text-[#0F172A]">{modelId}</div>
                  <Badge variant="neutral">{model.version}</Badge>
                </div>
                <div className="mt-3 space-y-1 text-[11px] text-[#64748B]">
                  <div>Artifact: <span className="font-mono text-[#334155]">{model.artifact}</span></div>
                  <div>Normalizer: <span className="font-mono text-[#334155]">{model.normalizer_model_version}</span></div>
                  <div>Provenance: <span className="text-[#334155]">{model.provenance}</span></div>
                </div>
              </div>
            ))}
          </div>
        )}
      </Card>
    </div>
  );
}
