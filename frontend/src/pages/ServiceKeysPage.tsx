import { useCallback, useEffect, useMemo, useState } from "react";
import {
  Alert,
  Anchor,
  Badge,
  Button,
  Card,
  Code,
  Group,
  Loader,
  MultiSelect,
  SimpleGrid,
  Stack,
  Switch,
  Table,
  Text,
  TextInput,
  Tooltip,
} from "@mantine/core";
import { useTranslation } from "react-i18next";
import type { ComboboxItem, ComboboxLikeRenderOptionInput } from "@mantine/core";
import { KeyLimitsEditor } from "../components/KeyLimitsEditor";
import {
  EMPTY_KEY_LIMITS,
  expiryState,
  keyLimitsBody,
  keyLimitsFrom,
  limitParts,
  type KeyLimitsDraft,
} from "../keyLimits";
import { Link, useLocation, useNavigate, useParams } from "react-router-dom";
import { apiFetch, asItems, buildQuery, jsonBody } from "../api";
import { NO_AUTOFILL } from "../formAttrs";
import { AllowlistMultiSelect } from "../components/AllowlistMultiSelect";
import { TrashIcon } from "../components/icons";
import { useSession } from "../components/AppLayout";
import {
  IconAction,
  PageHeader,
  PageSearch,
  readViewMode,
  saveViewMode,
  ViewToggle,
  type ViewMode,
} from "../components/PageHeader";
import {
  EnabledFilter,
  SortDirectionButton,
  SortSelect,
  SortableTh,
  type CatalogOrder,
  type CatalogSort,
} from "../components/catalogUi";
import { PageBreadcrumbs } from "../components/PageBreadcrumbs";
import { formatDate } from "../format";
import { notifySuccess } from "../notify";
import {
  SERVICE_KEY_SCOPE_PRESETS,
  SERVICE_KEY_SCOPES,
  type Agent,
  type AgentList,
  type KeyAudit,
  type ServiceKey,
  type ServiceKeyCreated,
  type ServiceKeyScopePreset,
  type SkillList,
  type ToolSpec,
} from "../types";
import { useAssistForm } from "../assist";
import { matchesPageSearch } from "../pageSearch";
import { useBaselineDirty, useUnsavedGuard } from "../unsavedChanges";

const SCOPE_PRESET_ORDER: ServiceKeyScopePreset[] = ["consume", "manage", "full"];

type KeyDraft = KeyLimitsDraft & {
  name: string;
  scopes: string[];
  agent_slugs: string[];
  tool_slugs: string[];
  skill_slugs: string[];
};

type CatalogOptions = {
  agents: { value: string; label: string }[];
  tools: { value: string; label: string }[];
  skills: { value: string; label: string }[];
};

function draftFromKey(key: ServiceKey): KeyDraft {
  return {
    ...keyLimitsFrom(key),
    name: key.name,
    scopes: [...key.scopes],
    agent_slugs: [...(key.agent_slugs ?? [])],
    tool_slugs: [...(key.tool_slugs ?? [])],
    skill_slugs: [...(key.skill_slugs ?? [])],
  };
}

const EMPTY_DRAFT: KeyDraft = {
  ...EMPTY_KEY_LIMITS,
  name: "",
  scopes: [...SERVICE_KEY_SCOPE_PRESETS.consume],
  agent_slugs: [],
  tool_slugs: [],
  skill_slugs: [],
};

function scopeI18nKey(scope: string): string {
  return scope.replace(":", "_");
}

function scopesEqual(a: readonly string[], b: readonly string[]): boolean {
  if (a.length !== b.length) return false;
  const set = new Set(a);
  return b.every((scope) => set.has(scope));
}

function activeScopePreset(scopes: readonly string[]): ServiceKeyScopePreset | null {
  for (const id of SCOPE_PRESET_ORDER) {
    if (scopesEqual(scopes, SERVICE_KEY_SCOPE_PRESETS[id])) return id;
  }
  return null;
}

/** Бейдж срока действия ключа: «истёк» / «истекает через N дн.» / ничего. */
function ExpiryBadge({ expiresAt }: { expiresAt: string | null }) {
  const { t } = useTranslation();
  const state = expiryState(expiresAt);
  if (!expiresAt || state.daysLeft === null) return null;
  if (state.expired) {
    return (
      <Badge size="xs" color="red" variant="light">
        {t("keyLimits.expired")}
      </Badge>
    );
  }
  if (state.daysLeft > 7) return null;
  return (
    <Badge size="xs" color="yellow" variant="light">
      {t("keyLimits.expiresIn", { days: state.daysLeft })}
    </Badge>
  );
}

export function ServiceKeysPage() {
  const { t } = useTranslation();
  const me = useSession();
  const navigate = useNavigate();
  const [keys, setKeys] = useState<ServiceKey[]>([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [pageSearch, setPageSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState<"all" | "enabled" | "disabled">("all");
  const [sort, setSort] = useState<CatalogSort>("name");
  const [order, setOrder] = useState<CatalogOrder>("asc");
  const [view, setView] = useState<ViewMode>(() => readViewMode("service-keys"));

  const filteredKeys = useMemo(() => {
    let items = keys;
    if (statusFilter !== "all") {
      items = items.filter((key) => key.enabled === (statusFilter === "enabled"));
    }
    if (pageSearch.trim()) {
      items = items.filter((key) =>
        matchesPageSearch(pageSearch, [
          key.name,
          key.id,
          ...key.scopes,
          ...(key.agent_slugs ?? []),
          ...(key.tool_slugs ?? []),
          ...(key.skill_slugs ?? []),
        ]),
      );
    }
    return [...items].sort((a, b) => {
      const left = sort === "created" ? a.created_at : a.name;
      const right = sort === "created" ? b.created_at : b.name;
      const cmp = String(left).localeCompare(String(right));
      return order === "asc" ? cmp : -cmp;
    });
  }, [keys, pageSearch, statusFilter, sort, order]);

  useAssistForm(
    "service-keys",
    {
      page_search: pageSearch,
      keys: keys.map((key) => ({
        id: key.id,
        name: key.name,
        scopes: key.scopes,
      })),
    },
    (fields) => {
      const { page_search: _p, ...rest } = fields;
      return Object.keys(rest).length === 0 ? null : t("assist.unexpectedFields");
    },
    (query) => {
      setPageSearch(query);
      return null;
    },
  );

  const load = useCallback(async () => {
    try {
      const data = await apiFetch<ServiceKey[] | { items: ServiceKey[] }>("/api/admin/service-keys");
      setKeys(asItems(data));
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
      setKeys([]);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (me.user.is_superadmin) {
      void load();
    } else {
      setLoading(false);
    }
  }, [load, me.user.is_superadmin]);

  const toggleEnabled = async (key: ServiceKey) => {
    setBusy(key.id);
    setError(null);
    try {
      await apiFetch<ServiceKey>(`/api/admin/service-keys/${encodeURIComponent(key.id)}`, {
        method: "PATCH",
        body: jsonBody({ enabled: !key.enabled }),
      });
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  };

  const handleDelete = async (key: ServiceKey) => {
    const ok = window.confirm(
      `${t("serviceKeys.deleteTitle", { name: key.name })}\n\n${t("serviceKeys.deleteBody")}`,
    );
    if (!ok) return;
    setBusy(`delete-${key.id}`);
    setError(null);
    try {
      await apiFetch<unknown>(`/api/admin/service-keys/${encodeURIComponent(key.id)}`, {
        method: "DELETE",
      });
      notifySuccess(t("serviceKeys.deleted", { name: key.name }));
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  };

  if (!me.user.is_superadmin) {
    return (
      <Alert color="yellow" title={t("serviceKeys.forbiddenTitle")}>
        {t("serviceKeys.forbiddenBody")}
      </Alert>
    );
  }

  const editRoute = (key: ServiceKey) => navigate(`/admin/keys/${encodeURIComponent(key.id)}`);

  return (
    <Stack gap="md">
      <PageHeader title={t("serviceKeys.title")}>
        <PageSearch value={pageSearch} onChange={setPageSearch} />
        <ViewToggle
          value={view}
          onChange={(value) => {
            setView(value);
            saveViewMode("service-keys", value);
          }}
        />
        <Button onClick={() => navigate("/admin/keys/new")}>{t("common.add")}</Button>
      </PageHeader>

      <Group gap="sm" wrap="wrap">
        <EnabledFilter value={statusFilter} onChange={setStatusFilter} />
        <Group gap={4} wrap="nowrap">
          <SortSelect
            sort={sort}
            fields={["name", "created"]}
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

      {error ? (
        <Alert color="red" title={t("common.error")}>
          {error}
        </Alert>
      ) : null}

      {loading ? (
          <Group justify="center" p="xl">
            <Loader size="sm" />
          </Group>
        ) : keys.length === 0 ? (
          <Text p="xl" c="dimmed" size="sm">
            {t("serviceKeys.empty")}
          </Text>
        ) : filteredKeys.length === 0 ? (
          <Text p="xl" c="dimmed" size="sm">
            {t("common.emptyPageFilter")}
          </Text>
        ) : view === "cards" ? (
          <SimpleGrid cols={{ base: 1, md: 2, xl: 3 }} spacing="md">
            {filteredKeys.map((key) => (
              <Card
                key={key.id}
                withBorder
                style={{ cursor: "pointer" }}
                onClick={() => editRoute(key)}
              >
                <Stack gap="xs" h="100%">
                  <Group justify="space-between" align="flex-start" wrap="nowrap">
                    <Anchor
                      component={Link}
                      to={`/admin/keys/${encodeURIComponent(key.id)}`}
                      fw={600}
                      lineClamp={2}
                      onClick={(event) => event.stopPropagation()}
                    >
                      {key.name}
                    </Anchor>
                    <Group
                      gap={0}
                      onClick={(event) => event.stopPropagation()}
                      onMouseDown={(event) => event.stopPropagation()}
                    >
                      <Switch
                        size="sm"
                        checked={key.enabled}
                        disabled={busy === key.id}
                        onChange={() => void toggleEnabled(key)}
                        aria-label={
                          key.enabled ? t("serviceKeys.revoke") : t("serviceKeys.restore")
                        }
                      />
                    </Group>
                  </Group>
                  <Text size="xs" c={key.enabled ? "green" : "red"}>
                    {key.enabled ? t("serviceKeys.active") : t("serviceKeys.revoked")}
                  </Text>
                  <Group gap={4}>
                    {key.scopes.map((scope) => (
                      <Badge key={scope} size="xs" variant="light">
                        {scope}
                      </Badge>
                    ))}
                  </Group>
                  <Text size="xs" c="dimmed">
                    {t("serviceKeys.agentsAllowlist")}: {(key.agent_slugs ?? []).length} ·{" "}
                    {t("serviceKeys.toolsAllowlist")}: {(key.tool_slugs ?? []).length} ·{" "}
                    {t("serviceKeys.skillsAllowlist")}: {(key.skill_slugs ?? []).length}
                  </Text>
                  <Text size="xs">
                    {t("serviceKeys.columns.limits")}:{" "}
                    {limitParts(key).length
                      ? limitParts(key).join(" · ")
                      : t("keyLimits.unlimited")}
                  </Text>
                  <Group gap="xs">
                    <Text size="xs" c="dimmed">
                      {t("serviceKeys.usageToday", {
                        runs: key.usage_today?.runs ?? 0,
                        tokens: key.usage_today?.tokens ?? 0,
                      })}
                    </Text>
                    <ExpiryBadge expiresAt={key.expires_at} />
                  </Group>
                  <Group justify="space-between" align="center" mt="auto" wrap="nowrap">
                    <Text size="xs" c="dimmed">
                      {formatDate(key.created_at)} · {formatDate(key.last_used_at)}
                    </Text>
                    <Group
                      gap={4}
                      wrap="nowrap"
                      onClick={(event) => event.stopPropagation()}
                      onMouseDown={(event) => event.stopPropagation()}
                    >
                      <IconAction
                        kind="edit"
                        label={t("common.edit")}
                        onClick={() => editRoute(key)}
                      />
                      <IconAction
                        kind="delete"
                        label={t("serviceKeys.delete")}
                        loading={busy === `delete-${key.id}`}
                        onClick={() => void handleDelete(key)}
                      />
                    </Group>
                  </Group>
                </Stack>
              </Card>
            ))}
          </SimpleGrid>
        ) : (
          <Table.ScrollContainer minWidth={980}>
            <Table
              striped
              highlightOnHover
              withTableBorder
              verticalSpacing="xs"
              style={{ tableLayout: "fixed", width: "100%" }}
            >
              <Table.Thead>
                <Table.Tr>
                  <SortableTh
                    field="name"
                    label={t("serviceKeys.columns.name")}
                    sort={sort}
                    order={order}
                    onSort={(field) => {
                      if (sort === field) setOrder(order === "asc" ? "desc" : "asc");
                      else {
                        setSort(field);
                        setOrder("asc");
                      }
                    }}
                  />
                  <Table.Th style={{ width: "24%" }}>{t("serviceKeys.columns.scopes")}</Table.Th>
                  <Table.Th style={{ width: "22%" }}>{t("serviceKeys.columns.catalog")}</Table.Th>
                  <Table.Th style={{ width: "18%" }}>{t("serviceKeys.columns.limits")}</Table.Th>
                  <Table.Th style={{ width: "12%" }}>{t("serviceKeys.columns.status")}</Table.Th>
                  <SortableTh
                    field="created"
                    label={t("serviceKeys.columns.created")}
                    sort={sort}
                    order={order}
                    onSort={(field) => {
                      if (sort === field) setOrder(order === "asc" ? "desc" : "asc");
                      else {
                        setSort(field);
                        setOrder("asc");
                      }
                    }}
                  />
                  <Table.Th style={{ width: "10%" }}>{t("serviceKeys.columns.used")}</Table.Th>
                  <Table.Th style={{ width: "10%" }}>{t("serviceKeys.columns.today")}</Table.Th>
                  <Table.Th style={{ width: "6%" }} />
                </Table.Tr>
              </Table.Thead>
              <Table.Tbody>
                {filteredKeys.map((key) => (
                  <Table.Tr key={key.id}>
                    <Table.Td>
                      <Anchor
                        component={Link}
                        to={`/admin/keys/${encodeURIComponent(key.id)}`}
                        size="sm"
                        fw={500}
                        lineClamp={2}
                      >
                        {key.name}
                      </Anchor>
                    </Table.Td>
                    <Table.Td>
                      <Group gap={4} wrap="wrap">
                        {key.scopes.map((scope) => (
                          <Badge key={scope} size="xs" variant="light">
                            {scope}
                          </Badge>
                        ))}
                      </Group>
                    </Table.Td>
                    <Table.Td>
                      <Stack gap={2}>
                        <Text size="xs" c="dimmed">
                          {t("serviceKeys.agentsAllowlist")}: {(key.agent_slugs ?? []).length}
                        </Text>
                        <Text size="xs" c="dimmed">
                          {t("serviceKeys.toolsAllowlist")}: {(key.tool_slugs ?? []).length}
                        </Text>
                        <Text size="xs" c="dimmed">
                          {t("serviceKeys.skillsAllowlist")}: {(key.skill_slugs ?? []).length}
                        </Text>
                      </Stack>
                    </Table.Td>
                    <Table.Td>
                      <Stack gap={2}>
                        <Text size="xs">
                          {limitParts(key).length
                            ? limitParts(key).join(" · ")
                            : t("keyLimits.unlimited")}
                        </Text>
                        <ExpiryBadge expiresAt={key.expires_at} />
                      </Stack>
                    </Table.Td>
                    <Table.Td>
                      <Group gap={8} wrap="nowrap">
                        <Switch
                          size="sm"
                          checked={key.enabled}
                          disabled={busy === key.id}
                          onChange={() => void toggleEnabled(key)}
                          aria-label={
                            key.enabled ? t("serviceKeys.revoke") : t("serviceKeys.restore")
                          }
                        />
                        <Text size="xs" c={key.enabled ? "green" : "red"}>
                          {key.enabled ? t("serviceKeys.active") : t("serviceKeys.revoked")}
                        </Text>
                      </Group>
                    </Table.Td>
                    <Table.Td>
                      <Text size="xs" style={{ whiteSpace: "nowrap" }}>
                        {formatDate(key.created_at)}
                      </Text>
                    </Table.Td>
                    <Table.Td>
                      <Text size="xs" style={{ whiteSpace: "nowrap" }}>
                        {formatDate(key.last_used_at)}
                      </Text>
                    </Table.Td>
                    <Table.Td>
                      <Text size="xs" style={{ whiteSpace: "nowrap" }}>
                        {key.usage_today?.runs ?? 0}
                        {" / "}
                        {key.daily_runs ?? "∞"}
                      </Text>
                    </Table.Td>
                    <Table.Td>
                      <Group gap={4} wrap="nowrap">
                        <IconAction
                          kind="edit"
                          label={t("common.edit")}
                          onClick={() => editRoute(key)}
                        />
                        <IconAction
                          kind="delete"
                          label={t("serviceKeys.delete")}
                          loading={busy === `delete-${key.id}`}
                          onClick={() => void handleDelete(key)}
                        />
                      </Group>
                    </Table.Td>
                  </Table.Tr>
                ))}
              </Table.Tbody>
            </Table>
          </Table.ScrollContainer>
        )}
    </Stack>
  );
}

export function ServiceKeyEditorPage() {
  const { t } = useTranslation();
  const me = useSession();
  const navigate = useNavigate();
  const location = useLocation();
  const { id } = useParams<{ id: string }>();
  const isNew = !id || id === "new";
  const navState = location.state as { createdKey?: string; created?: ServiceKey } | null;
  const [keyData, setKeyData] = useState<ServiceKey | null>(navState?.created ?? null);
  const [draft, setDraft] = useState<KeyDraft>(
    navState?.created ? draftFromKey(navState.created) : EMPTY_DRAFT,
  );
  const [options, setOptions] = useState<CatalogOptions>({ agents: [], tools: [], skills: [] });
  const [loading, setLoading] = useState(!isNew && !navState?.created);
  const [resolvedId, setResolvedId] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [createdKey, setCreatedKey] = useState<string | null>(navState?.createdKey ?? null);
  const [rotatedKeyIssued, setRotatedKeyIssued] = useState(false);
  const [audit, setAudit] = useState<KeyAudit[]>([]);
  const createdFromState = (location.state as { createdKey?: string } | null)?.createdKey ?? null;
  const { dirty, captureBaseline } = useBaselineDirty(draft, true);
  const scopeData = useMemo(
    () =>
      SERVICE_KEY_SCOPES.map((scope) => ({
        value: scope,
        label: scope,
        render: (
          <Stack gap={2} style={{ flex: 1 }}>
            <Text size="sm">
              {t(`serviceKeys.scopeLabels.${scopeI18nKey(scope)}`)}{" "}
              <Text span size="xs" c="dimmed">
                ({scope})
              </Text>
            </Text>
            <Text size="xs" c="dimmed">
              {t(`serviceKeys.scopeHints.${scopeI18nKey(scope)}`)}
            </Text>
          </Stack>
        ),
      })),
    [t],
  );

  const loadOptions = useCallback(async () => {
    try {
      const [agents, tools, skills] = await Promise.all([
        apiFetch<AgentList>(`/v1/agents${buildQuery({ scope: "shared", limit: 200 })}`),
        apiFetch<ToolSpec[]>("/v1/tools"),
        apiFetch<SkillList>("/v1/skills"),
      ]);
      setOptions({
        agents: ((agents.items ?? []) as Agent[])
          .filter((agent) => agent.status === "published" && agent.visibility === "shared")
          .map((agent) => ({ value: agent.slug, label: `${agent.name} (${agent.slug})` })),
        tools: (tools ?? []).map((tool) => ({
          value: tool.name,
          label: `${tool.name}${tool.source ? ` (${tool.source})` : ""}`,
        })),
        skills: (skills.items ?? []).map((skill) => ({
          value: skill.slug,
          label: `${skill.name} (${skill.slug})`,
        })),
      });
    } catch {
      setOptions({ agents: [], tools: [], skills: [] });
    }
  }, []);

  const loadKey = useCallback(async () => {
    if (isNew) {
      setDraft(EMPTY_DRAFT);
      captureBaseline(EMPTY_DRAFT);
      setResolvedId(null);
      setLoading(false);
      return;
    }
    setLoading(true);
    setResolvedId(id ?? null);
    try {
      const data = await apiFetch<ServiceKey[] | { items: ServiceKey[] }>("/api/admin/service-keys");
      const found = asItems(data).find((key) => key.id === id);
      if (!found) {
        setError(t("serviceKeys.notFound"));
        setKeyData(null);
      } else {
        setKeyData(found);
        const next = draftFromKey(found);
        setDraft(next);
        captureBaseline(next);
        setError(null);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  }, [captureBaseline, id, isNew, t]);

  useEffect(() => {
    if (!me.user.is_superadmin) {
      setLoading(false);
      return;
    }
    void loadOptions();
    void loadKey();
  }, [loadKey, loadOptions, me.user.is_superadmin]);

  useEffect(() => {
    setCreatedKey(createdFromState);
  }, [createdFromState]);

  useEffect(() => {
    if (isNew || !keyData) {
      setAudit([]);
      return;
    }
    let alive = true;
    const query = buildQuery({
      target_kind: "service",
      target_id: keyData.id,
      limit: 20,
    });
    void apiFetch<KeyAudit[]>(`/api/admin/key-audit${query}`)
      .then((rows) => {
        if (alive) setAudit(rows ?? []);
      })
      .catch(() => {
        if (alive) setAudit([]);
      });
    return () => {
      alive = false;
    };
  }, [isNew, keyData]);

  const validate = () => {
    if (!draft.name.trim() || draft.scopes.length === 0) {
      throw new Error(t("serviceKeys.nameAndScopeRequired"));
    }
  };

  const persistUpdate = async () => {
    validate();
    if (!id) return;
    const saved = await apiFetch<ServiceKey>(`/api/admin/service-keys/${encodeURIComponent(id)}`, {
      method: "PATCH",
      body: jsonBody({
        name: draft.name.trim(),
        scopes: draft.scopes,
        agent_slugs: draft.agent_slugs,
        tool_slugs: draft.tool_slugs,
        skill_slugs: draft.skill_slugs,
        ...keyLimitsBody(draft),
      }),
    });
    setKeyData(saved);
    const next = draftFromKey(saved);
    setDraft(next);
    captureBaseline(next);
    notifySuccess(t("serviceKeys.saved"));
  };

  const persistCreate = async () => {
    validate();
    const created = await apiFetch<ServiceKeyCreated>("/api/admin/service-keys", {
      method: "POST",
      body: jsonBody({
        name: draft.name.trim(),
        scopes: draft.scopes,
        agent_slugs: draft.agent_slugs,
        tool_slugs: draft.tool_slugs,
        skill_slugs: draft.skill_slugs,
        ...keyLimitsBody(draft),
      }),
    });
    navigate(`/admin/keys/${encodeURIComponent(created.id)}`, {
      replace: true,
      state: { createdKey: created.key, created },
    });
  };

  const handleSave = async () => {
    setBusy("save");
    setError(null);
        try {
      if (isNew) await persistCreate();
      else await persistUpdate();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  };

  const toggleEnabled = async () => {
    if (!keyData) return;
    setBusy("toggle");
    setError(null);
        try {
      const saved = await apiFetch<ServiceKey>(
        `/api/admin/service-keys/${encodeURIComponent(keyData.id)}`,
        { method: "PATCH", body: jsonBody({ enabled: !keyData.enabled }) },
      );
      setKeyData(saved);
      notifySuccess(saved.enabled ? t("serviceKeys.restored") : t("serviceKeys.revokedNotice"));
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  };

  const handleDelete = async () => {
    if (!keyData) return;
    const ok = window.confirm(
      `${t("serviceKeys.deleteTitle", { name: keyData.name })}\n\n${t("serviceKeys.deleteBody")}`,
    );
    if (!ok) return;
    setBusy("delete");
    setError(null);
    try {
      await apiFetch<unknown>(`/api/admin/service-keys/${encodeURIComponent(keyData.id)}`, {
        method: "DELETE",
      });
      notifySuccess(t("serviceKeys.deleted", { name: keyData.name }));
      navigate("/admin/keys");
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  };

  const handleRotate = async () => {
    if (!keyData) return;
    const ok = window.confirm(t("serviceKeys.rotateConfirm", { name: keyData.name }));
    if (!ok) return;
    setBusy("rotate");
    setError(null);
    try {
      const rotated = await apiFetch<ServiceKeyCreated>(
        `/api/admin/service-keys/${encodeURIComponent(keyData.id)}/rotate`,
        { method: "POST" },
      );
      setKeyData(rotated);
      setCreatedKey(rotated.key);
      setRotatedKeyIssued(true);
      navigate(location.pathname, { replace: true, state: null });
      notifySuccess(t("serviceKeys.rotated"));
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  };

  useUnsavedGuard(
    "service-key-editor",
    Boolean(me.user.is_superadmin && !isNew && keyData && dirty),
    persistUpdate,
  );

  if (!me.user.is_superadmin) {
    return (
      <Alert color="yellow" title={t("serviceKeys.forbiddenTitle")}>
        {t("serviceKeys.forbiddenBody")}
      </Alert>
    );
  }

  const breadcrumbs = (
    <PageBreadcrumbs
      items={[
        { label: t("serviceKeys.title"), to: "/admin/keys" },
        { label: isNew ? t("serviceKeys.newKey") : keyData?.name ?? id ?? "" },
      ]}
    />
  );

  if (loading || (!isNew && resolvedId !== id)) {
    return (
      <Stack gap="md">
        {breadcrumbs}
        <Group justify="center" p="xl">
          <Loader size="sm" />
        </Group>
      </Stack>
    );
  }

  if (!isNew && !keyData) {
    return (
      <Stack gap="md">
        {breadcrumbs}
        <Alert color="red" title={t("serviceKeys.notFound")}>
          {error}
        </Alert>
        <Group>
          <Button variant="default" onClick={() => navigate("/admin/keys")}>
            {t("common.backToList")}
          </Button>
        </Group>
      </Stack>
    );
  }

  return (
    <Stack gap="md">
      {breadcrumbs}
      <Group justify="space-between" align="flex-start" wrap="wrap">
        <Group gap="sm">
          <Text fw={700} size="xl">
            {isNew ? t("serviceKeys.newKey") : keyData?.name}
          </Text>
          {!isNew && keyData ? (
            <Badge color={keyData.enabled ? "green" : "red"} variant="light">
              {keyData.enabled ? t("serviceKeys.active") : t("serviceKeys.revoked")}
            </Badge>
          ) : null}
        </Group>
        <Group gap="xs">
          {!isNew && keyData ? (
            <Switch
              label={keyData.enabled ? t("serviceKeys.active") : t("serviceKeys.revoked")}
              checked={keyData.enabled}
              disabled={busy === "toggle"}
              onChange={() => void toggleEnabled()}
            />
          ) : null}
          <Button variant="default" onClick={() => navigate("/admin/keys")}>
            {t("common.backToList")}
          </Button>
        </Group>
      </Group>

      {error ? (
        <Alert color="red" title={t("common.error")}>
          {error}
        </Alert>
      ) : null}

      {createdKey ? (
        <Alert
          color="green"
          title={t(rotatedKeyIssued ? "serviceKeys.rotatedTitle" : "serviceKeys.createdTitle")}
        >
          <Stack gap="xs">
            <Text size="sm">{t("serviceKeys.keyOnce")}</Text>
            <Code block style={{ whiteSpace: "pre-wrap" }}>
              {createdKey}
            </Code>
            <Group>
              <Button
                size="xs"
                variant="default"
                onClick={() => {
                  setCreatedKey(null);
                  setRotatedKeyIssued(false);
                  navigate(location.pathname, { replace: true, state: null });
                }}
              >
                {t("common.hide")}
              </Button>
            </Group>
          </Stack>
        </Alert>
      ) : null}

      {!isNew && keyData && !keyData.enabled ? (
        <Alert color="yellow" title={t("serviceKeys.revoked")}>
          {t("serviceKeys.revokedHint")}
        </Alert>
      ) : null}

      <Card withBorder>
        <Stack gap="md">
          <Group justify="space-between" align="flex-start" wrap="nowrap">
            <Text size="xs" c="dimmed">
              {t("serviceKeys.allowlistHint")}
            </Text>
          </Group>
          <SimpleGrid cols={{ base: 1, md: 2 }} spacing="md">
            <TextInput
              {...NO_AUTOFILL}
              label={t("common.name")}
              value={draft.name}
              onChange={(event) => setDraft({ ...draft, name: event.currentTarget.value })}
              required
            />
            <Stack gap={6}>
              <MultiSelect
                label={t("serviceKeys.scopes")}
                description={t("serviceKeys.scopesHint")}
                data={scopeData}
                value={draft.scopes}
                onChange={(scopes) => setDraft({ ...draft, scopes })}
                size="sm"
                styles={{
                  pillsList: { flexWrap: "wrap", gap: 4, rowGap: 4 },
                  pill: { maxWidth: "none" },
                }}
                renderOption={(item: ComboboxLikeRenderOptionInput<ComboboxItem>) => {
                  const scope = scopeData.find((option) => option.value === item.option.value);
                  return scope?.render ?? item.option.label;
                }}
              />
              <Group gap={4} wrap="wrap">
                <Text size="xs" c="dimmed">
                  {t("serviceKeys.scopePresets.label")}
                </Text>
                {SCOPE_PRESET_ORDER.map((preset) => {
                  const selected = activeScopePreset(draft.scopes) === preset;
                  return (
                    <Tooltip
                      key={preset}
                      label={t(`serviceKeys.scopePresets.${preset}Hint`)}
                      multiline
                      w={280}
                      withArrow
                    >
                      <Button
                        size="compact-xs"
                        variant={selected ? "filled" : "default"}
                        onClick={() =>
                          setDraft({
                            ...draft,
                            scopes: [...SERVICE_KEY_SCOPE_PRESETS[preset]],
                          })
                        }
                      >
                        {t(`serviceKeys.scopePresets.${preset}`)}
                      </Button>
                    </Tooltip>
                  );
                })}
              </Group>
            </Stack>
          </SimpleGrid>
          <Card withBorder padding="sm" bg="var(--mantine-color-default-hover)">
            <Stack gap="sm">
              <Text size="sm" fw={600}>
                {t("serviceKeys.limitsTitle")}
              </Text>
              <KeyLimitsEditor
                value={draft}
                onChange={(next) => setDraft({ ...draft, ...next })}
              />
            </Stack>
          </Card>
          <SimpleGrid cols={{ base: 1, md: 3 }} spacing="md">
            <AllowlistMultiSelect
              size="xs"
              label={t("serviceKeys.agentsAllowlist")}
              data={options.agents}
              value={draft.agent_slugs}
              onChange={(agent_slugs) => setDraft({ ...draft, agent_slugs })}
            />
            <AllowlistMultiSelect
              size="xs"
              label={t("serviceKeys.toolsAllowlist")}
              data={options.tools}
              value={draft.tool_slugs}
              onChange={(tool_slugs) => setDraft({ ...draft, tool_slugs })}
            />
            <AllowlistMultiSelect
              size="xs"
              label={t("serviceKeys.skillsAllowlist")}
              data={options.skills}
              value={draft.skill_slugs}
              onChange={(skill_slugs) => setDraft({ ...draft, skill_slugs })}
            />
          </SimpleGrid>

          <Group justify="space-between" wrap="wrap">
            <Group gap="xs">
              <Button
                onClick={() => void handleSave()}
                loading={busy === "save"}
                disabled={!draft.name.trim() || draft.scopes.length === 0}
              >
                {isNew ? t("serviceKeys.createKey") : t("common.save")}
              </Button>
              <Button variant="default" onClick={() => navigate("/admin/keys")}>
                {t("common.cancel")}
              </Button>
            </Group>
            {!isNew && keyData ? (
              <Group gap="xs" wrap="nowrap">
                <Button
                  color="orange"
                  variant="light"
                  loading={busy === "rotate"}
                  onClick={() => void handleRotate()}
                >
                  {t("serviceKeys.rotateKey")}
                </Button>
                <Button
                  color="red"
                  variant="light"
                  leftSection={<TrashIcon />}
                  loading={busy === "delete"}
                  onClick={() => void handleDelete()}
                >
                  {t("serviceKeys.delete")}
                </Button>
              </Group>
            ) : null}
          </Group>
        </Stack>
      </Card>

      {!isNew && audit.length > 0 ? (
        <Card withBorder>
          <Stack gap="sm">
            <Text fw={600} size="sm">
              {t("keyAudit.title")}
            </Text>
            <Table striped withTableBorder verticalSpacing="xs">
              <Table.Thead>
                <Table.Tr>
                  <Table.Th>{t("keyAudit.columns.when")}</Table.Th>
                  <Table.Th>{t("keyAudit.columns.actor")}</Table.Th>
                  <Table.Th>{t("keyAudit.columns.action")}</Table.Th>
                </Table.Tr>
              </Table.Thead>
              <Table.Tbody>
                {audit.map((entry) => (
                  <Table.Tr key={entry.id}>
                    <Table.Td>
                      <Text size="xs" style={{ whiteSpace: "nowrap" }}>
                        {formatDate(entry.created_at)}
                      </Text>
                    </Table.Td>
                    <Table.Td>
                      <Text size="xs">{entry.actor}</Text>
                    </Table.Td>
                    <Table.Td>
                      <Badge size="xs" variant="light">
                        {t(`keyAudit.actions.${entry.action}`)}
                      </Badge>
                    </Table.Td>
                  </Table.Tr>
                ))}
              </Table.Tbody>
            </Table>
          </Stack>
        </Card>
      ) : null}
    </Stack>
  );
}
