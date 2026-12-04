import { Fragment, useEffect, useState } from 'react';
import { api } from '../api';
import type {
  CapabilityRegistryList,
  Customer360,
  ExceptionItem,
  IntegrationsResponse,
  Integration,
  Observability,
  Operator,
} from '../types';
import { Icon } from './icons';
import { Badge, EmptyState, JsonBlock, KeyValue, Panel, SectionLabel, StatusPill, statusTone } from './ui';

function ErrorBar({ message }: { message: string }) {
  return (
    <div
      role="alert"
      className="flex items-start gap-2 rounded-sm border border-oxblood-500/35 bg-oxblood-500/[0.08] px-3 py-2 text-[11px] leading-relaxed text-oxblood-300"
    >
      <Icon name="alert" size={12} className="mt-[2px] shrink-0" />
      <span className="break-words">{message}</span>
    </div>
  );
}

export function IntegrationsView({
  data,
  operator,
  onRefresh,
}: {
  data: IntegrationsResponse | null;
  operator: Operator | null;
  onRefresh: () => void;
}) {
  const [busy, setBusy] = useState<string | null>(null);
  const [output, setOutput] = useState<Record<string, unknown> | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [registry, setRegistry] = useState<CapabilityRegistryList | null>(null);
  const [registryVersion, setRegistryVersion] = useState<number | undefined>(undefined);
  const [expandedCapability, setExpandedCapability] = useState<string | null>(null);
  const [capFilter, setCapFilter] = useState<'all' | 'pending' | 'enabled' | 'disabled'>('all');
  const [pendingConfirm, setPendingConfirm] = useState<{
    message: string;
    confirmLabel: string;
    run: () => Promise<void>;
  } | null>(null);

  const loadRegistry = (version: number | undefined = registryVersion) => {
    api
      .capabilityRegistry(version)
      .then(setRegistry)
      .catch((err) => setError(err instanceof Error ? err.message : String(err)));
  };

  useEffect(() => {
    loadRegistry(registryVersion);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [registryVersion]);

  const canReview = operator?.role === 'admin' || operator?.role === 'operations_manager';

  const review = (capabilityId: string, enabled: boolean, version: number) => {
    const prompt = enabled
      ? `Enable ${capabilityId}? It becomes available to adaptive investigations and its output can be cited as evidence.`
      : `Disable ${capabilityId}? Investigations will stop invoking it immediately.`;
    setPendingConfirm({
      message: prompt,
      confirmLabel: enabled ? 'Enable capability' : 'Disable capability',
      run: async () => {
        setBusy(`review:${capabilityId}`);
        setError(null);
        try {
          await api.reviewCapability(capabilityId, enabled, version);
          loadRegistry(version);
        } catch (err) {
          setError(err instanceof Error ? err.message : String(err));
        } finally {
          setBusy(null);
        }
      },
    });
  };

  const callHealth = async (integration: Integration) => {
    setBusy(`health:${integration.integration_id}`);
    setError(null);
    try {
      setOutput(await api.callMcpTool(integration.integration_id, 'health', {}));
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  };

  const refresh = async (integration: Integration) => {
    setBusy(`refresh:${integration.integration_id}`);
    setError(null);
    try {
      setOutput(await api.refreshMcp(integration.integration_id));
      onRefresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  };

  const rebuild = (integration: Integration, local: boolean) => {
    const prompt = local
      ? `Run a local Synapse build for ${integration.display_name}? This calls the real CLI and writes a server file on this machine.`
      : `Upload ${integration.display_name} to the Synapse service and build a hosted MCP server? This uses one MCP server slot on your Synapse account and can take a few minutes.`;
    setPendingConfirm({
      message: prompt,
      confirmLabel: local ? 'Run local build' : 'Build on Synapse',
      run: async () => {
        setBusy(`build:${integration.integration_id}:${local ? 'local' : 'hosted'}`);
        setError(null);
        try {
          const result = await api.discover(integration.integration_id, {
            local,
            mode: 'auto',
            discover: true,
            base_url: integration.adapter_url,
          });
          setOutput(result);
          onRefresh();
        } catch (err) {
          setError(err instanceof Error ? err.message : String(err));
        } finally {
          setBusy(null);
        }
      },
    });
  };

  if (!data) return <EmptyState title="Loading integrations…" />;

  return (
    <div className="space-y-3">
      {error && <ErrorBar message={error} />}
      {pendingConfirm && (
        <div
          role="region"
          aria-label="Confirm action"
          className="flex flex-wrap items-center justify-between gap-3 rounded-sm border border-brass-500/40 bg-brass-500/[0.08] px-3.5 py-2.5 text-[11px] text-brass-100"
        >
          <span className="flex min-w-0 items-start gap-2 leading-relaxed">
            <Icon name="alert" size={13} className="mt-[2px] shrink-0 text-brass-400" />
            <span>{pendingConfirm.message}</span>
          </span>
          <div className="flex shrink-0 items-center gap-2">
            <button
              type="button"
              onClick={() => setPendingConfirm(null)}
              className="btn btn-sm"
            >
              Cancel
            </button>
            <button
              type="button"
              onClick={() => {
                const action = pendingConfirm;
                setPendingConfirm(null);
                void action.run();
              }}
              className="btn btn-primary btn-sm"
            >
              {pendingConfirm.confirmLabel}
            </button>
          </div>
        </div>
      )}

      <Panel
        title="Synapse"
        subtitle="Hosted MCP servers built by the Synapse CLI and served through the official @2ndbrainlabs-ai/synapse-mcp bridge. Quota is read from the account."
        actions={
          <Badge tone={data.synapse.available ? 'good' : 'bad'}>
            {data.synapse.available ? 'available' : 'not found'}
          </Badge>
        }
      >
        <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-4">
          <KeyValue label="Executable" mono>
            {data.synapse.executable || '—'}
          </KeyValue>
          <KeyValue label="MCP transport">
            <Badge tone={data.synapse.mcp?.transport_mode === 'hosted' ? 'good' : 'neutral'}>
              {data.synapse.mcp?.transport_mode ?? 'auto'}
            </Badge>
          </KeyValue>
          <KeyValue label="API key">
            <Badge tone={data.synapse.mcp?.hosted_ready ? 'good' : 'warn'}>
              {data.synapse.mcp?.hosted_ready ? 'present' : 'missing'}
            </Badge>
          </KeyValue>
          <KeyValue label="MCP servers used" mono>
            {data.synapse.quota?.mcp_servers_used !== undefined
              ? `${data.synapse.quota.mcp_servers_used} / ${data.synapse.quota.mcp_servers_limit}`
              : '—'}
          </KeyValue>
        </div>
        <div className="mt-2.5 grid gap-2 sm:grid-cols-2 lg:grid-cols-4">
          <KeyValue label="Lines indexed" mono>
            {data.synapse.quota?.lines_indexed !== undefined
              ? `${data.synapse.quota.lines_indexed} / ${data.synapse.quota.lines_limit}`
              : '—'}
          </KeyValue>
          <KeyValue label="CLI version" mono>
            {String((data.synapse.diagnostics as Record<string, unknown>)?.version || '—')}
          </KeyValue>
          <KeyValue label="Local build model" mono>
            {(() => {
              const diag = data.synapse.diagnostics as Record<string, unknown> | undefined;
              const provider = diag?.provider ? String(diag.provider) : '';
              const model = diag?.model ? String(diag.model) : '';
              return provider && model ? `${provider} · ${model}` : provider || model || '—';
            })()}
          </KeyValue>
          <KeyValue label="CLI readiness">
            <Badge tone={(data.synapse.diagnostics as Record<string, unknown>)?.available ? 'good' : 'warn'}>
              {(data.synapse.diagnostics as Record<string, unknown>)?.available ? 'ready' : 'unavailable'}
            </Badge>
          </KeyValue>
        </div>
        {Boolean(
          (data.synapse.diagnostics as Record<string, unknown>)?.config_text ||
            (data.synapse.diagnostics as Record<string, unknown>)?.model_text
        ) && (
          <details className="group mt-2.5 border-t border-bone-100/[0.08] pt-2">
            <summary className="flex cursor-pointer list-none items-center gap-1.5 text-bone-500 transition-colors hover:text-bone-300">
              <Icon
                name="chevron"
                size={11}
                className="transition-transform duration-200 group-open:rotate-180"
              />
              <span className="label">CLI config &amp; model diagnostics</span>
            </summary>
            <div className="mt-2 grid gap-2 md:grid-cols-2">
              {Boolean((data.synapse.diagnostics as Record<string, unknown>)?.config_text) && (
                <pre className="max-h-48 overflow-auto rounded-sm border border-bone-100/10 bg-ink-950/70 p-2.5 font-mono text-[10px] leading-relaxed text-bone-400">
                  {String((data.synapse.diagnostics as Record<string, unknown>).config_text)}
                </pre>
              )}
              {Boolean((data.synapse.diagnostics as Record<string, unknown>)?.model_text) && (
                <pre className="max-h-48 overflow-auto rounded-sm border border-bone-100/10 bg-ink-950/70 p-2.5 font-mono text-[10px] leading-relaxed text-bone-400">
                  {String((data.synapse.diagnostics as Record<string, unknown>).model_text)}
                </pre>
              )}
            </div>
          </details>
        )}
      </Panel>

      {data.integrations.map((integration) => (
        <Panel
          key={integration.integration_id}
          title={integration.display_name}
          subtitle={<span className="font-mono">{integration.adapter_url}</span>}
          actions={<StatusPill status={integration.health.status} />}
        >
          <div className="grid gap-2.5 sm:grid-cols-2 lg:grid-cols-4">
            <KeyValue label="Read credentials">
              <Badge tone={integration.read_configured ? 'good' : 'bad'}>
                {integration.read_configured ? 'configured' : 'missing'}
              </Badge>
            </KeyValue>
            <KeyValue label="Write credentials">
              <Badge tone={integration.write_configured ? 'good' : 'bad'}>
                {integration.write_configured ? 'configured' : 'missing'}
              </Badge>
            </KeyValue>
            <KeyValue label="Latest build">
              <Badge tone={statusTone(integration.latest_build?.status)}>
                {integration.latest_build?.status ?? 'none'}
              </Badge>
            </KeyValue>
            <KeyValue label="Generated tools">{integration.latest_build?.tool_count ?? 0}</KeyValue>
          </div>

          {integration.latest_build && (
            <div className="mt-2.5 grid gap-2.5 rounded-sm border border-bone-100/[0.08] bg-ink-950/50 p-2.5 sm:grid-cols-2 lg:grid-cols-4">
              <KeyValue label="Build" mono>
                {integration.latest_build.build_id}
              </KeyValue>
              <KeyValue label="Transport">
                <Badge tone={integration.latest_build.transport === 'hosted' ? 'good' : 'neutral'}>
                  {integration.latest_build.transport ?? 'local'}
                </Badge>
              </KeyValue>
              <KeyValue label="Mode / provider" mono>
                {integration.latest_build.mode} · {integration.latest_build.provider}
              </KeyValue>
              <KeyValue label="Model" mono>
                {integration.latest_build.model || '—'}
              </KeyValue>
              <KeyValue label="CLI version" mono>
                {integration.latest_build.cli_version}
              </KeyValue>
              <KeyValue label="Build succeeded">
                <Badge tone={integration.latest_build.build_succeeded ? 'good' : 'bad'}>
                  {integration.latest_build.build_succeeded ? 'yes' : 'no'}
                </Badge>
              </KeyValue>
              <KeyValue label="MCP ready">
                <Badge tone={integration.latest_build.mcp_ready ? 'good' : 'warn'}>
                  {integration.latest_build.mcp_ready ? 'yes' : 'no'}
                </Badge>
              </KeyValue>
              <div className="sm:col-span-2 lg:col-span-3">
                <KeyValue label="Serving server" mono>
                  {integration.mcp?.server || integration.latest_build.generated_path || '—'}
                </KeyValue>
              </div>
              {integration.latest_build.server_id && (
                <div className="sm:col-span-2 lg:col-span-4">
                  <KeyValue label="Synapse server id" mono>
                    {integration.latest_build.server_id}
                  </KeyValue>
                </div>
              )}
              {integration.latest_build.tool_error && (
                <div className="sm:col-span-2 lg:col-span-4">
                  <KeyValue label="Tool-list error" mono>
                    <span className="text-oxblood-300">{integration.latest_build.tool_error}</span>
                  </KeyValue>
                </div>
              )}
            </div>
          )}

          <div className="mt-2.5 flex flex-wrap gap-2">
            <button
              type="button"
              onClick={() => callHealth(integration)}
              disabled={busy !== null}
              className="btn btn-sm"
            >
              {busy === `health:${integration.integration_id}` ? 'Calling…' : 'Call MCP health tool'}
            </button>
            <button
              type="button"
              onClick={() => refresh(integration)}
              disabled={busy !== null || !integration.latest_build}
              className="btn btn-sm"
            >
              {busy === `refresh:${integration.integration_id}` ? 'Refreshing…' : 'Refresh tool list'}
            </button>
            <button
              type="button"
              onClick={() => rebuild(integration, false)}
              disabled={busy !== null || !data.synapse.available || !data.synapse.mcp?.hosted_ready}
              className="btn btn-primary btn-sm"
            >
              {busy === `build:${integration.integration_id}:hosted` ? 'Uploading…' : 'Build on Synapse'}
            </button>
            <button
              type="button"
              onClick={() => rebuild(integration, true)}
              disabled={busy !== null || !data.synapse.available}
              className="btn btn-sm"
            >
              {busy === `build:${integration.integration_id}:local` ? 'Building…' : 'Build locally'}
            </button>
          </div>

          <div className="mt-3">
            <SectionLabel>generated tools</SectionLabel>
            {integration.tools.length === 0 ? (
              <div className="mt-1.5">
                <EmptyState title="No generated tools recorded." hint="Run a local build, then refresh the tool list." />
              </div>
            ) : (
              <div className="mt-1.5 overflow-x-auto rounded-sm border border-bone-100/10">
                <table className="w-full min-w-[620px] text-left text-[11px]">
                  <thead className="border-b border-bone-100/10">
                    <tr className="label">
                      <th className="px-2 py-1.5 font-medium">Tool</th>
                      <th className="px-2 py-1.5 font-medium">Description</th>
                      <th className="px-2 py-1.5 font-medium">Parameters</th>
                    </tr>
                  </thead>
                  <tbody>
                    {integration.tools.map((tool) => (
                      <tr key={tool.name} className="border-b border-bone-100/[0.06] align-top last:border-b-0">
                        <td className="px-2 py-1.5 font-mono text-bone-200">{tool.name}</td>
                        <td className="px-2 py-1.5 text-bone-500">{tool.description}</td>
                        <td className="px-2 py-1.5 font-mono text-[10px] text-bone-500">
                          {Object.keys((tool.input_schema?.properties as Record<string, unknown>) || {}).join(', ') || '—'}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </Panel>
      ))}

      <Panel
        title="Capability Studio"
        subtitle="Versioned tool contracts adopted from real Synapse builds. A newly discovered tool starts disabled until an operator reviews it."
        actions={
          <div className="flex flex-wrap items-center justify-end gap-2">
            {registry && registry.versions.length > 1 && (
              <label className="flex items-center gap-1.5 font-mono text-[9px] uppercase tracking-[0.1em] text-bone-500">
                <span>Registry</span>
                <select
                  value={registry.version}
                  onChange={(event) => setRegistryVersion(Number(event.target.value))}
                  className="rounded-sm border border-bone-100/15 bg-ink-950 px-1.5 py-1 font-mono text-[10px] text-bone-200"
                >
                  {registry.versions.map((version) => (
                    <option key={version.registry_version} value={version.registry_version}>
                      v{version.registry_version}
                      {version.registry_version === registry.active_version ? ' (active)' : ''}
                    </option>
                  ))}
                </select>
              </label>
            )}
            <Badge tone="neutral">
              v{registry?.version ?? '—'} · {registry?.capabilities.length ?? 0} tools
            </Badge>
          </div>
        }
        flush
      >
        {registry && registry.version !== registry.active_version && (
          <div className="flex flex-wrap items-center gap-2 border-b border-brass-500/20 bg-brass-500/[0.06] px-4 py-2 text-[10px] leading-relaxed text-brass-200">
            <Icon name="clock" size={11} />
            Viewing historical registry v{registry.version}. The active registry is v{registry.active_version}; enable or
            disable from the active version.
          </div>
        )}
        {(() => {
          const allCaps = registry?.capabilities ?? [];
          const pendingReview = allCaps.filter((row) => row.review_status === 'PENDING_REVIEW').length;
          const enabledCount = allCaps.filter((row) => row.enabled).length;
          const disabledCount = allCaps.length - enabledCount;
          return (
            <>
              {pendingReview > 0 && (
                <div className="flex flex-wrap items-center gap-2 border-b border-brass-500/20 bg-brass-500/[0.06] px-4 py-2 text-[10px] leading-relaxed text-brass-200">
                  <Icon name="alert" size={11} />
                  {pendingReview} capabilit{pendingReview === 1 ? 'y is' : 'ies are'} awaiting review. They cannot be invoked
                  by an investigation until enabled.
                </div>
              )}
              {allCaps.length > 0 && (
                <div className="flex flex-wrap items-center gap-1.5 border-b border-bone-100/[0.08] px-4 py-2">
                  {(
                    [
                      ['all', `All (${allCaps.length})`],
                      ['pending', `Pending review (${pendingReview})`],
                      ['enabled', `Enabled (${enabledCount})`],
                      ['disabled', `Disabled (${disabledCount})`],
                    ] as const
                  ).map(([key, label]) => (
                    <button
                      key={key}
                      type="button"
                      onClick={() => setCapFilter(key)}
                      className={`rounded-sm border px-2 py-0.5 font-mono text-[10px] transition-colors ${
                        capFilter === key
                          ? 'border-brass-400/50 bg-brass-500/10 text-brass-300'
                          : 'border-bone-100/10 text-bone-400 hover:border-bone-100/25 hover:text-bone-200'
                      }`}
                    >
                      {label}
                    </button>
                  ))}
                </div>
              )}
            </>
          );
        })()}
        {!registry || registry.capabilities.length === 0 ? (
          <div className="p-4">
            <EmptyState
              title="No adopted capabilities recorded."
              hint="Build or refresh an integration to adopt its real tool list."
            />
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[760px] text-left text-[11px]">
              <thead className="border-b border-bone-100/10">
                <tr className="label">
                  <th className="px-4 py-2 font-medium">Capability</th>
                  <th className="px-3 py-2 font-medium">Provenance</th>
                  <th className="px-3 py-2 font-medium">Review</th>
                  <th className="px-3 py-2 font-medium">Enabled</th>
                  <th className="px-4 py-2 text-right font-medium">Action</th>
                </tr>
              </thead>
              <tbody>
                {registry.capabilities
                  .filter((row) => {
                    if (capFilter === 'pending') return row.review_status === 'PENDING_REVIEW';
                    if (capFilter === 'enabled') return row.enabled;
                    if (capFilter === 'disabled') return !row.enabled;
                    return true;
                  })
                  .map((row) => {
                  const expanded = expandedCapability === row.capability_id;
                  const detailId = `capability-detail-${row.capability_id.replace(/[^a-zA-Z0-9_-]/g, '-')}`;
                  return (
                    <Fragment key={`${row.registry_version}:${row.capability_id}`}>
                      <tr className="border-b border-bone-100/[0.06] last:border-b-0">
                        <td className="px-4 py-2">
                          <div className="flex items-start gap-1.5">
                            <button
                              type="button"
                              onClick={() => setExpandedCapability(expanded ? null : row.capability_id)}
                              aria-expanded={expanded}
                              aria-controls={detailId}
                              aria-label={`${expanded ? 'Hide' : 'Show'} details for ${row.capability_id}`}
                              className="mt-0.5 rounded-sm p-0.5 text-bone-500 transition-colors hover:text-bone-200"
                            >
                              <Icon
                                name="chevron"
                                size={12}
                                className={expanded ? 'rotate-180 transition-transform' : 'transition-transform'}
                              />
                            </button>
                            <div className="min-w-0">
                              <div className="font-mono text-bone-200">{row.capability_id}</div>
                              <div className="text-[10px] text-bone-500">{row.description || '—'}</div>
                            </div>
                          </div>
                        </td>
                        <td className="px-3 py-2">
                          <Badge tone={row.provenance.includes('mcp') ? 'good' : 'warn'}>{row.provenance}</Badge>
                        </td>
                        <td className="px-3 py-2">
                          <Badge tone={row.review_status === 'APPROVED' ? 'good' : 'warn'}>{row.review_status}</Badge>
                        </td>
                        <td className="px-3 py-2">
                          <Badge tone={row.enabled ? 'good' : 'neutral'}>{row.enabled ? 'yes' : 'no'}</Badge>
                        </td>
                        <td className="px-4 py-2 text-right">
                          <button
                            type="button"
                            onClick={() => review(row.capability_id, !row.enabled, row.registry_version)}
                            disabled={!canReview || busy !== null || row.registry_version !== registry.active_version}
                            title={
                              row.registry_version !== registry.active_version
                                ? 'Switch to the active registry version to change a capability.'
                                : canReview
                                  ? undefined
                                  : 'Only an administrator or operations manager can review capabilities.'
                            }
                            className="btn btn-sm"
                          >
                            {busy === `review:${row.capability_id}`
                              ? 'Saving…'
                              : row.enabled
                                ? 'Disable'
                                : 'Enable'}
                          </button>
                        </td>
                      </tr>
                      {expanded && (
                        <tr id={detailId} className="border-b border-bone-100/[0.06] bg-ink-950/40 last:border-b-0">
                          <td colSpan={5} className="px-4 py-3">
                            <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-4">
                              <KeyValue label="Tool name" mono>
                                {row.tool_name || '—'}
                              </KeyValue>
                              <KeyValue label="System" mono>
                                {row.system || '—'}
                              </KeyValue>
                              <KeyValue label="Adopted from build" mono>
                                {row.build_id || '—'}
                              </KeyValue>
                              <KeyValue label="Reviewer">
                                {row.reviewed_by ? `${row.reviewed_by} · ${row.reviewed_at ?? ''}` : 'not reviewed'}
                              </KeyValue>
                            </div>
                            <p className="mt-2 text-[10px] leading-relaxed text-bone-500">
                              {row.description || 'No description was recorded for this capability.'}
                            </p>
                          </td>
                        </tr>
                      )}
                    </Fragment>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </Panel>

      {output && (
        <Panel title="Last MCP result" actions={<Badge tone="neutral">raw</Badge>}>
          <JsonBlock value={output} />
        </Panel>
      )}

      <Panel
        title="Build history"
        subtitle="Recorded by the control plane when the CLI actually ran. Failed builds stay in the record."
        flush
      >
        {data.builds.length === 0 ? (
          <div className="p-4">
            <EmptyState title="No builds recorded." />
          </div>
        ) : (
          <div>
            {data.builds.map((build) => (
              <div
                key={build.build_id}
                className="flex flex-wrap items-center gap-2 border-t border-bone-100/[0.06] px-4 py-2 text-[11px] first:border-t-0"
              >
                <StatusPill status={build.status} />
                <span className="font-mono text-bone-300">{build.build_id}</span>
                <span className="text-bone-500">{build.integration_id}</span>
                <span className="font-mono text-[10px] text-bone-500">
                  {build.mode}/{build.provider}
                </span>
                <span className="ml-auto font-mono text-[10px] text-bone-500">
                  {build.tool_count} tools · exit {build.exit_code}
                </span>
              </div>
            ))}
          </div>
        )}
      </Panel>
    </div>
  );
}

export function ObservabilityView({ data }: { data: Observability | null }) {
  if (!data) return <EmptyState title="Loading observability data…" />;
  return (
    <div className="space-y-3">
      <Panel title="Model invocations" subtitle="What the model was asked, and whether its output was accepted." flush>
        {data.model_invocations.length === 0 ? (
          <div className="p-4">
            <EmptyState title="No model invocations recorded." />
          </div>
        ) : (
          <div>
            {data.model_invocations.map((row, index) => (
              <div key={index} className="border-t border-bone-100/[0.06] px-4 py-2 first:border-t-0">
                <div className="flex flex-wrap items-center gap-2 text-[10px]">
                  <Badge tone={row.ok ? 'good' : 'bad'}>{row.ok ? 'accepted' : 'rejected'}</Badge>
                  <span className="font-mono text-bone-300">{String(row.purpose ?? row.prompt_name ?? 'call')}</span>
                  <span className="font-mono text-bone-500">{String(row.model ?? '')}</span>
                  <span className="ml-auto font-mono tabular-nums text-bone-500">{String(row.latency_ms ?? '')} ms</span>
                </div>
                {Boolean(row.error) && <p className="mt-1 font-mono text-[10px] text-oxblood-300">{String(row.error)}</p>}
              </div>
            ))}
          </div>
        )}
      </Panel>

      <Panel title="Failed investigation steps" flush>
        {data.failed_steps.length === 0 ? (
          <div className="p-4">
            <EmptyState title="No failed steps." />
          </div>
        ) : (
          <div>
            {data.failed_steps.map((row, index) => (
              <div
                key={index}
                className="border-t border-bone-100/[0.06] px-4 py-2 font-mono text-[10px] text-bone-400 first:border-t-0"
              >
                {String(row.investigation_id)} · {String(row.capability)} · {String(row.error ?? '')}
              </div>
            ))}
          </div>
        )}
      </Panel>

      <Panel
        title="Recent durable events"
        subtitle="Monotonic per-investigation sequence numbers, replayable by the API."
        flush
      >
        {data.events.length === 0 ? (
          <div className="p-4">
            <EmptyState title="No events." />
          </div>
        ) : (
          <div className="max-h-72 overflow-y-auto">
            {data.events.map((event) => (
              <div
                key={event.event_id}
                className="flex items-center gap-2 border-t border-bone-100/[0.06] px-4 py-1.5 font-mono text-[10px] first:border-t-0"
              >
                <span className="w-8 tabular-nums text-bone-500">{event.sequence}</span>
                <span className="w-40 shrink-0 truncate uppercase tracking-[0.06em] text-brass-400/80">{event.type}</span>
                <span className="truncate text-bone-500">{event.investigation_id}</span>
                <span className="ml-auto text-bone-500">{event.timestamp}</span>
              </div>
            ))}
          </div>
        )}
      </Panel>

      <Panel title="Audit log" flush>
        {data.audit.length === 0 ? (
          <div className="p-4">
            <EmptyState title="No audit rows." />
          </div>
        ) : (
          <div className="max-h-64 overflow-y-auto">
            {data.audit.map((row, index) => (
              <div
                key={index}
                className="flex flex-wrap items-center gap-2 border-t border-bone-100/[0.06] px-4 py-1.5 font-mono text-[10px] text-bone-400 first:border-t-0"
              >
                <span className="text-bone-500">{String(row.timestamp ?? '')}</span>
                <span className="text-bone-200">{String(row.actor ?? '')}</span>
                <span className="text-brass-400/80">{String(row.action ?? '')}</span>
                <span className="text-bone-500">{String(row.target ?? '')}</span>
                <span className="ml-auto">{String(row.outcome ?? '')}</span>
              </div>
            ))}
          </div>
        )}
      </Panel>
    </div>
  );
}

export function CustomerView({ onInvestigate }: { onInvestigate: (query: string) => void }) {
  const [term, setTerm] = useState('Apex');
  const [results, setResults] = useState<Record<string, unknown>[]>([]);
  const [selected, setSelected] = useState<Customer360 | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const search = async () => {
    setLoading(true);
    setError(null);
    try {
      const response = await api.searchCustomers(term);
      setResults(response.customers);
      setSelected(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  };

  const open = async (id: string) => {
    setLoading(true);
    setError(null);
    try {
      setSelected(await api.customer360(id));
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="space-y-3">
      <Panel
        title="Customer 360"
        subtitle="Dolibarr customer, sales orders and stock joined to Gitea support issues through a verified identifier."
      >
        <div className="flex flex-wrap gap-2">
          <label htmlFor="customer-search" className="sr-only">
            Customer name, id, or email
          </label>
          <input
            id="customer-search"
            value={term}
            onChange={(event) => setTerm(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === 'Enter') search();
            }}
            placeholder="Customer name, id, or email"
            className="field min-w-0 flex-1"
          />
          <button type="button" onClick={search} disabled={loading || !term.trim()} className="btn">
            {loading ? 'Searching…' : 'Search'}
          </button>
        </div>
        {error && (
          <div className="mt-2">
            <ErrorBar message={error} />
          </div>
        )}
        {results.length > 0 && (
          <div className="mt-2.5 overflow-hidden rounded-sm border border-bone-100/10">
            {results.map((customer, index) => (
              <button
                key={index}
                type="button"
                onClick={() => open(String(customer.name))}
                className="flex w-full items-center gap-2 border-t border-bone-100/[0.06] px-3 py-1.5 text-left text-[11px] transition-colors duration-150 first:border-t-0 hover:bg-bone-100/[0.04]"
              >
                <span className="font-mono text-bone-400">{String(customer.name ?? '')}</span>
                <span className="text-bone-200">{String(customer.code ?? '')}</span>
                <span className="ml-auto font-mono text-[10px] text-bone-500">{String(customer.email ?? '')}</span>
              </button>
            ))}
          </div>
        )}
      </Panel>

      {selected && (
        <>
          <Panel
            title={String(selected.customer.name ?? selected.customer.code ?? 'Customer')}
            subtitle={<span className="font-mono">{String(selected.customer.code ?? selected.customer.id ?? '')}</span>}
            actions={
              <button
                type="button"
                onClick={() =>
                  onInvestigate(
                    `Give me the full picture on customer ${String(
                      selected.customer.name ?? selected.customer.code ?? ''
                    )}.`
                  )
                }
                className="btn btn-primary btn-sm"
              >
                Investigate
                <Icon name="arrowRight" size={12} />
              </button>
            }
          >
            <div className="grid gap-2.5 sm:grid-cols-2 lg:grid-cols-4">
              <KeyValue label="Town">{String(selected.customer.town ?? '—')}</KeyValue>
              <KeyValue label="Type">
                {selected.customer.is_supplier ? 'Customer + supplier' : 'Customer'}
              </KeyValue>
              <KeyValue label="Email" mono>
                {String(selected.customer.email ?? '—')}
              </KeyValue>
              <KeyValue label="Resolution method" mono>
                {String(selected.resolution.method ?? '—')}
              </KeyValue>
            </div>
            <div className="mt-2.5 flex flex-wrap gap-1.5">
              <Badge tone="neutral">{selected.orders.length} orders</Badge>
              <Badge tone="neutral">{selected.issues.length} issues</Badge>
              <Badge tone={Number(selected.resolution.confidence ?? 0) >= 0.9 ? 'good' : 'warn'}>
                link confidence {String(selected.resolution.confidence ?? '—')}
              </Badge>
            </div>
          </Panel>

          <Panel title="Orders" flush>
            {selected.orders.length === 0 ? (
              <div className="p-4">
                <EmptyState title="No orders." />
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full min-w-[620px] text-left text-[11px]">
                  <thead className="border-b border-bone-100/10">
                    <tr className="label">
                      <th className="px-3 py-2 font-medium">Reference</th>
                      <th className="px-3 py-2 font-medium">Status</th>
                      <th className="px-3 py-2 font-medium">Delivery</th>
                      <th className="px-3 py-2 font-medium">Total</th>
                    </tr>
                  </thead>
                  <tbody>
                    {selected.orders.map((order, index) => (
                      <tr key={index} className="border-b border-bone-100/[0.06] last:border-b-0">
                        <td className="px-3 py-1.5 font-mono text-bone-200">{String(order.ref ?? order.id ?? '')}</td>
                        <td className="px-3 py-1.5 text-bone-400">{String(order.status ?? '')}</td>
                        <td className="px-3 py-1.5 font-mono text-bone-500">{String(order.delivery_date ?? '')}</td>
                        <td className="px-3 py-1.5 font-mono tabular-nums text-bone-400">
                          {String(order.total_ht ?? '')}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Panel>

          <Panel title="Support issues" flush>
            {selected.issues.length === 0 ? (
              <div className="p-4">
                <EmptyState
                  title="No linked issues."
                  hint="No Gitea issue label matched this customer with sufficient confidence."
                />
              </div>
            ) : (
              <div>
                {selected.issues.map((issue, index) => (
                  <div
                    key={index}
                    className="flex flex-wrap items-center gap-2 border-t border-bone-100/[0.06] px-4 py-2 text-[11px] first:border-t-0"
                  >
                    <span className="font-mono text-bone-400">#{String(issue.number)}</span>
                    <span className="min-w-0 flex-1 truncate text-bone-200">{String(issue.title)}</span>
                    <StatusPill status={String(issue.state)} />
                    <Badge tone="neutral">{String(issue.comments ?? 0)} comments</Badge>
                  </div>
                ))}
              </div>
            )}
          </Panel>

          <Panel title="Provenance" subtitle="Where each part of this view came from.">
            <JsonBlock value={selected.provenance} />
          </Panel>
        </>
      )}
    </div>
  );
}

export function ExceptionsView({
  items,
  notes,
  onInvestigate,
}: {
  items: ExceptionItem[];
  notes: string[];
  onInvestigate: (query: string) => void;
}) {
  return (
    <div className="space-y-3">
      {notes.length > 0 && (
        <div className="panel panel-quiet px-3 py-2">
          {notes.map((note) => (
            <p key={note} className="font-mono text-[10px] leading-relaxed text-bone-500">
              {note}
            </p>
          ))}
        </div>
      )}
      <Panel
        title="Exception queue"
        subtitle="Derived live from Dolibarr stock and open sales orders and open Gitea support issues."
        actions={<Badge tone={items.length > 0 ? 'warn' : 'neutral'}>{items.length} open</Badge>}
        flush
      >
        {items.length === 0 ? (
          <div className="p-4">
            <EmptyState
              title="No exceptions detected."
              hint="Either the systems are clear or they are not configured; check the notes above."
            />
          </div>
        ) : (
          <div>
            {items.map((item) => (
              <div
                key={item.exception_id}
                className="flex flex-wrap items-center gap-2 border-t border-bone-100/[0.06] px-4 py-2 text-[11px] first:border-t-0"
              >
                <Badge tone={item.severity === 'HIGH' ? 'bad' : 'warn'}>{item.severity}</Badge>
                <span className="font-mono text-[10px] uppercase tracking-[0.06em] text-bone-500">{item.kind}</span>
                <span className="font-mono text-bone-200">{item.record}</span>
                <span className="min-w-0 flex-1 truncate text-bone-500">{item.detail}</span>
                <button
                  type="button"
                  onClick={() => onInvestigate(`Investigate ${item.source} exception ${item.record}: ${item.detail}`)}
                  className="btn btn-sm"
                >
                  Investigate
                </button>
              </div>
            ))}
          </div>
        )}
      </Panel>
    </div>
  );
}
