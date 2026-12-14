import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import {
  Alert,
  Badge,
  Button,
  Card,
  Code,
  Group,
  Loader,
  SegmentedControl,
  SimpleGrid,
  Stack,
  Table,
  Text,
} from "@mantine/core";
import { useTranslation } from "react-i18next";
import { apiFetch, buildQuery, errorMessage, jsonBody } from "../api";
import { roleOf, useSession } from "../components/AppLayout";
import {
  IconAction,
  IconLink,
  PageHeader,
  PageSearch,
  readViewMode,
  saveViewMode,
  ViewToggle,
  type ViewMode,
} from "../components/PageHeader";
import { PlusIcon, UploadIcon } from "../components/icons";
import { EntityImportModal } from "../components/EntityImportModal";
import { downloadJson } from "../download";
import {
  ScopeControl,
  SortDirectionButton,
  SortSelect,
  SortableTh,
  StatusFilter,
  StatusBadge,
  VisibilityBadge,
  type CatalogOrder,
  type CatalogSort,
} from "../components/catalogUi";
import { useStoredState } from "../components/useStoredState";
import { formatDate } from "../format";
import { notifySuccess } from "../notify";
import { useAssistForm } from "../assist";
import type { Agent, AgentBundle, AgentList, AgentScope, EntityImportResult } from "../types";
import { matchesPageSearch } from "../pageSearch";
import { ASSIST_AGENT_FIELDS_KEY } from "./agents/agentForm";

function StaleBadges({ agent }: { agent: Agent }) {
  const { t } = useTranslation();
  if (!agent.skills_stale && !agent.tools_stale) return null;
  return (
    <Group gap={4} wrap="wrap">
      {agent.skills_stale ? (
        <Badge size="sm" variant="light" color="orange" title={t("agents.staleSkillsTitle")}>
          {t("agents.staleSkills")}
        </Badge>
      ) : null}
      {agent.tools_stale ? (
        <Badge size="sm" variant="light" color="grape" title={t("agents.staleToolsTitle")}>
          {t("agents.staleTools")}
        </Badge>
      ) : null}
    </Group>
  );
}

function SupervisorBadge({ count }: { count: number }) {
  const { t } = useTranslation();
  if (count === 0) return null;
  return (
    <Badge
      size="sm"
      variant="light"
      color="grape"
      title={t("agents.supervisorHint", { count })}
    >
      {t("agents.supervisorCount", { count })}
    </Badge>
  );
}

function SubAgentOfBadge({ supervisors }: { supervisors: string[] }) {
  const { t } = useTranslation();
  if (supervisors.length === 0) return null;
  return (
    <Badge
      size="sm"
      variant="light"
      color="cyan"
      title={t("agents.subAgentOfHint", { agents: supervisors.join(", ") })}
    >
      {t("agents.subAgentBadge")}
    </Badge>
  );
}

export function AgentsPage() {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const me = useSession();
  const isReader = roleOf(me) === "user";
  const canWrite = !isReader;
  const isSuperadmin = me.user.is_superadmin;
  // Пользователь видит только опубликованные общие агенты — чужих "своих" у него нет.
  const scopeOptions: { label: string; value: AgentScope }[] = [
    ...(isSuperadmin ? [{ label: t("agents.scopes.all"), value: "all" as AgentScope }] : []),
    { label: t("agents.scopes.shared"), value: "shared" },
    ...(isReader
      ? []
      : [
          { label: t("agents.scopes.owned"), value: "owned" as AgentScope },
          { label: t("agents.scopes.archived"), value: "archived" as AgentScope },
        ]),
  ];
  const defaultScope: AgentScope = isSuperadmin ? "all" : isReader ? "shared" : "owned";
  const [storedScope, setScope] = useStoredState<AgentScope>("ai-agents.scope.agents", defaultScope);
  const scope = scopeOptions.some((option) => option.value === storedScope)
    ? storedScope
    : defaultScope;
  const isArchive = scope === "archived";
  const [view, setView] = useState<ViewMode>(() => readViewMode("agents"));
  const [staleOnly, setStaleOnly] = useState(false);
  const [sort, setSort] = useState<CatalogSort>("name");
  const [order, setOrder] = useState<CatalogOrder>("asc");
  const [statusFilter, setStatusFilter] = useState<"all" | "published" | "draft">("all");
  const [agents, setAgents] = useState<Agent[]>([]);
  const [pageSearch, setPageSearch] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [busyAgent, setBusyAgent] = useState<string | null>(null);
  const [importOpen, setImportOpen] = useState(false);
  const [importBusy, setImportBusy] = useState(false);
  const [importError, setImportError] = useState<string | null>(null);

  const filteredAgents = useMemo(() => {
    if (!pageSearch.trim()) {
      return agents;
    }
    return agents.filter((agent) =>
      matchesPageSearch(pageSearch, [
        agent.name,
        agent.slug,
        agent.description,
        agent.status,
        agent.visibility,
        ...(agent.tools ?? []),
        ...(agent.skills ?? []),
      ]),
    );
  }, [agents, pageSearch]);

  // Список агентов тоже регистрирует форму: advice видит каталог страницы,
  // form → fields в sessionStorage и переход в /agents/new.
  useAssistForm(
    "agent",
    {
      page_search: pageSearch,
      taken_slugs: agents.map((agent) => agent.slug),
      agents: agents.map((agent) => ({
        slug: agent.slug,
        name: agent.name,
        description: agent.description,
        status: agent.status,
        visibility: agent.visibility,
      })),
    },
    (fields) => {
      const { page_search: _p, ...rest } = fields;
      if (Object.keys(rest).length === 0) {
        return null;
      }
      if (!canWrite) {
        return t("agents.assistNeedWrite");
      }
      try {
        sessionStorage.setItem(ASSIST_AGENT_FIELDS_KEY, JSON.stringify(rest));
      } catch {
        return t("agents.assistDraftFailed");
      }
      navigate("/agents/new");
      return null;
    },
    (query) => {
      setPageSearch(query);
      return null;
    },
  );

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await apiFetch<AgentList>(
        `/v1/agents${buildQuery({
          scope,
          limit: 200,
          sort,
          order,
          status: statusFilter,
          ...(staleOnly ? { stale: "any" } : {}),
        })}`,
      );
      const items = [...(data.items ?? [])].sort((a, b) => {
        const score = (agent: Agent) =>
          Number(Boolean(agent.skills_stale)) + Number(Boolean(agent.tools_stale));
        return score(b) - score(a);
      });
      setAgents(items);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
      setAgents([]);
    } finally {
      setLoading(false);
    }
  }, [scope, staleOnly, sort, order, statusFilter]);

  useEffect(() => {
    void load();
  }, [load]);

  const canManageAgent = (agent: Agent) =>
    isSuperadmin || (agent.owner.kind === "user" && agent.owner.id === me.user.id);

  const exportAgent = async (agent: Agent) => {
    setBusyAgent(`export-${agent.id}`);
    setError(null);
    try {
      const bundle = await apiFetch<AgentBundle>(
        `/v1/agents/${encodeURIComponent(agent.slug)}/export`,
      );
      downloadJson(`${agent.slug}.agent.json`, bundle);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusyAgent(null);
    }
  };

  const importAgent = async (data: unknown) => {
    setImportBusy(true);
    setImportError(null);
    try {
      await apiFetch<EntityImportResult>("/v1/agents/import", {
        method: "POST",
        body: jsonBody(data),
      });
      notifySuccess(t("common.importDone"));
      setImportOpen(false);
      await load();
    } catch (err) {
      setImportError(errorMessage(err));
    } finally {
      setImportBusy(false);
    }
  };

  const cloneAgent = async (agent: Agent) => {
    setBusyAgent(`clone-${agent.id}`);
    setError(null);
    try {
      const created = await apiFetch<Agent>(
        `/v1/agents/${encodeURIComponent(agent.slug)}/clone`,
        { method: "POST" },
      );
      notifySuccess(t("agents.cloned", { name: created.name }));
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusyAgent(null);
    }
  };

  const archiveAgent = async (agent: Agent) => {
    if (!window.confirm(t("agents.archiveConfirm", { name: agent.name }))) {
      return;
    }
    setBusyAgent(`archive-${agent.id}`);
    setError(null);
    try {
      await apiFetch<Agent>(`/v1/agents/${encodeURIComponent(agent.slug)}`, {
        method: "DELETE",
      });
      notifySuccess(t("agents.archived", { name: agent.name }));
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusyAgent(null);
    }
  };

  const changeView = (value: ViewMode) => {
    setView(value);
    saveViewMode("agents", value);
  };

  const onSort = (field: CatalogSort) => {
    if (sort === field) {
      setOrder(order === "asc" ? "desc" : "asc");
    } else {
      setSort(field);
      setOrder("asc");
    }
  };

  const runsLink = (agent: Agent) => `/runs?agent_id=${encodeURIComponent(agent.slug)}`;
  const editorLink = (agent: Agent) => `/agents/${encodeURIComponent(agent.slug)}`;

  return (
    <Stack gap="md">
      <PageHeader title={t("agents.title")} count={filteredAgents.length}>
        <PageSearch value={pageSearch} onChange={setPageSearch} />
        <ViewToggle value={view} onChange={changeView} />
        <IconAction
          kind="refresh"
          label={t("common.refresh")}
          onClick={() => void load()}
          loading={loading}
        />
        {isReader ? null : (
          <>
            <Button
              variant="default"
              leftSection={<UploadIcon />}
              onClick={() => {
                setImportError(null);
                setImportOpen(true);
              }}
            >
              {t("common.import")}
            </Button>
            <Button component={Link} to="/agents/new" leftSection={<PlusIcon />}>
              {t("agents.add")}
            </Button>
          </>
        )}
      </PageHeader>

      <Group justify="space-between" align="center" wrap="wrap">
        <Group gap="sm" wrap="wrap">
          <ScopeControl
            value={scope}
            onChange={(value) => setScope(value as AgentScope)}
            options={scopeOptions}
          />
          <StatusFilter value={statusFilter} onChange={setStatusFilter} />
          <Group gap={4} wrap="nowrap">
            <SortSelect
              sort={sort}
              onChange={(nextSort) => {
                setSort(nextSort);
                setOrder("asc");
              }}
            />
            <SortDirectionButton
              order={order}
              onToggle={() => setOrder(order === "asc" ? "desc" : "asc")}
            />
          </Group>
        </Group>
        {isArchive ? null : (
          <SegmentedControl
            value={staleOnly ? "stale" : "all"}
            onChange={(value) => setStaleOnly(value === "stale")}
            data={[
              { label: t("agents.staleFilter.all"), value: "all" },
              { label: t("agents.staleFilter.stale"), value: "stale" },
            ]}
          />
        )}
      </Group>

      {error ? (
        <Alert color="red" title={t("common.loadError")}>
          {error}
        </Alert>
      ) : null}

      {loading ? (
        <Group justify="center" p="xl">
          <Loader size="sm" />
        </Group>
      ) : agents.length === 0 ? (
        <Text p="xl" c="dimmed" size="sm">
          {staleOnly
            ? t("agents.emptyStale")
            : isArchive
              ? t("agents.emptyArchive")
              : t("agents.empty")}
        </Text>
      ) : filteredAgents.length === 0 ? (
        <Text p="xl" c="dimmed" size="sm">
          {t("agents.emptyFilter")}
        </Text>
      ) : view === "table" ? (
        <Card withBorder padding={0}>
          <Table.ScrollContainer minWidth={860}>
            <Table striped highlightOnHover withTableBorder verticalSpacing="sm">
              <Table.Thead>
                <Table.Tr>
                  <SortableTh
                    field="name"
                    label={t("agents.columns.name")}
                    sort={sort}
                    order={order}
                    onSort={onSort}
                  />
                  <Table.Th>{t("agents.columns.tools")}</Table.Th>
                  <Table.Th>{t("agents.columns.visibility")}</Table.Th>
                  <Table.Th>{t("agents.columns.status")}</Table.Th>
                  <SortableTh
                    field="updated"
                    label={t("agents.columns.updated")}
                    sort={sort}
                    order={order}
                    onSort={onSort}
                  />
                  <Table.Th w={110} />
                </Table.Tr>
              </Table.Thead>
              <Table.Tbody>
                {filteredAgents.map((agent) => (
                  <Table.Tr key={agent.id}>
                    <Table.Td>
                      <Text component={Link} to={editorLink(agent)} size="sm" fw={500}>
                        {agent.name}
                      </Text>
                      <Code style={{ fontSize: 11 }}>{agent.slug}</Code>
                    </Table.Td>
                    <Table.Td>
                      <Group gap={4}>
                        {agent.tools.length === 0 ? (
                          <Text size="xs" c="dimmed">
                            {t("common.emptyDash")}
                          </Text>
                        ) : (
                          agent.tools.slice(0, 3).map((tool) => (
                            <Badge key={tool} size="sm" variant="light" color="blue">
                              {tool}
                            </Badge>
                          ))
                        )}
                        {agent.tools.length > 3 ? (
                          <Badge size="sm" variant="light" color="gray">
                            +{agent.tools.length - 3}
                          </Badge>
                        ) : null}
                      </Group>
                    </Table.Td>
                    <Table.Td>
                      <VisibilityBadge visibility={agent.visibility} />
                    </Table.Td>
                    <Table.Td>
                      <Group gap={4} wrap="wrap">
                        <StatusBadge status={agent.status} />
                        <SupervisorBadge count={agent.sub_agents?.length ?? 0} />
                        <SubAgentOfBadge supervisors={agent.sub_agent_of ?? []} />
                        <StaleBadges agent={agent} />
                      </Group>
                    </Table.Td>
                    <Table.Td>
                      <Text size="xs">{formatDate(agent.updated_at)}</Text>
                    </Table.Td>
                    <Table.Td>
                      <Group gap={6} justify="flex-end" wrap="nowrap">
                        <IconLink kind="test" label={t("agents.runs")} to={runsLink(agent)} />
                        <IconAction
                          kind="export"
                          label={t("common.export")}
                          loading={busyAgent === `export-${agent.id}`}
                          onClick={() => void exportAgent(agent)}
                        />
                        {canWrite ? (
                          <IconAction
                            kind="copy"
                            label={t("common.clone")}
                            loading={busyAgent === `clone-${agent.id}`}
                            onClick={() => void cloneAgent(agent)}
                          />
                        ) : null}
                        <IconLink kind="edit" label={t("common.edit")} to={editorLink(agent)} />
                        {canWrite &&
                        canManageAgent(agent) &&
                        agent.status !== "archived" &&
                        !isArchive ? (
                          <IconAction
                            kind="delete"
                            label={t("agentEditor.archive")}
                            loading={busyAgent === `archive-${agent.id}`}
                            onClick={() => void archiveAgent(agent)}
                          />
                        ) : null}
                      </Group>
                    </Table.Td>
                  </Table.Tr>
                ))}
              </Table.Tbody>
            </Table>
          </Table.ScrollContainer>
        </Card>
      ) : (
        <SimpleGrid cols={{ base: 1, sm: 2, xl: 3 }} spacing="md">
          {filteredAgents.map((agent) => (
            <Card key={agent.id} withBorder>
              <Stack gap="xs" h="100%">
                <Group justify="space-between" gap="xs" wrap="nowrap" align="flex-start">
                  <Stack gap={2} style={{ minWidth: 0 }}>
                    <Text component={Link} to={editorLink(agent)} fw={600} lineClamp={1}>
                      {agent.name}
                    </Text>
                    <Code style={{ fontSize: 11 }}>{agent.slug}</Code>
                  </Stack>
                  <Stack gap={4} align="flex-end">
                    <StatusBadge status={agent.status} />
                    <SupervisorBadge count={agent.sub_agents?.length ?? 0} />
                    <SubAgentOfBadge supervisors={agent.sub_agent_of ?? []} />
                    <StaleBadges agent={agent} />
                  </Stack>
                </Group>
                {agent.description ? (
                  <Text size="xs" c="dimmed" lineClamp={2}>
                    {agent.description}
                  </Text>
                ) : null}
                <Group gap={4}>
                  {agent.tools.slice(0, 3).map((tool) => (
                    <Badge key={tool} size="xs" variant="light" color="blue">
                      {tool}
                    </Badge>
                  ))}
                  {agent.tools.length > 3 ? (
                    <Badge size="xs" variant="light" color="gray">
                      +{agent.tools.length - 3}
                    </Badge>
                  ) : null}
                  {agent.tools.length === 0 ? (
                    <Text size="xs" c="dimmed">
                      {t("agents.noTools")}
                    </Text>
                  ) : null}
                </Group>
                <Group justify="space-between" mt="auto" align="center">
                  <Group gap={6}>
                    <VisibilityBadge visibility={agent.visibility} />
                    <Text size="xs" c="dimmed">
                      {formatDate(agent.updated_at)}
                    </Text>
                  </Group>
                  <Group gap={6} wrap="nowrap">
                    <IconLink kind="test" label={t("agents.runs")} to={runsLink(agent)} />
                    <IconAction
                      kind="export"
                      label={t("common.export")}
                      loading={busyAgent === `export-${agent.id}`}
                      onClick={() => void exportAgent(agent)}
                    />
                    {canWrite ? (
                      <IconAction
                        kind="copy"
                        label={t("common.clone")}
                        loading={busyAgent === `clone-${agent.id}`}
                        onClick={() => void cloneAgent(agent)}
                      />
                    ) : null}
                    <IconLink kind="edit" label={t("common.edit")} to={editorLink(agent)} />
                    {canWrite &&
                    canManageAgent(agent) &&
                    agent.status !== "archived" &&
                    !isArchive ? (
                      <IconAction
                        kind="delete"
                        label={t("agentEditor.archive")}
                        loading={busyAgent === `archive-${agent.id}`}
                        onClick={() => void archiveAgent(agent)}
                      />
                    ) : null}
                  </Group>
                </Group>
              </Stack>
            </Card>
          ))}
        </SimpleGrid>
      )}

      <EntityImportModal
        opened={importOpen}
        title={t("common.importTitle")}
        hint={t("common.importHint")}
        busy={importBusy}
        error={importError}
        onClose={() => setImportOpen(false)}
        onSubmit={(data) => void importAgent(data)}
      />
    </Stack>
  );
}
