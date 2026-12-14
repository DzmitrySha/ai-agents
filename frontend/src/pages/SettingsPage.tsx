import { useCallback, useEffect, useMemo, useState } from "react";
import {
  Accordion,
  Alert,
  Anchor,
  Autocomplete,
  Badge,
  Button,
  Card,
  CloseButton,
  Divider,
  Group,
  Loader,
  NumberInput,
  PasswordInput,
  Select,
  SimpleGrid,
  Stack,
  Switch,
  Table,
  Text,
  TextInput,
} from "@mantine/core";
import { useTranslation } from "react-i18next";
import { Link, useLocation, useNavigate, useParams } from "react-router-dom";
import { apiFetch, jsonBody } from "../api";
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
import { PageBreadcrumbs } from "../components/PageBreadcrumbs";
import {
  SortDirectionButton,
  SortSelect,
  SortableTh,
  type CatalogOrder,
  type CatalogSort,
} from "../components/catalogUi";
import { TrashIcon } from "../components/icons";
import { FIELD_ORDER, NO_AUTOFILL } from "../formAttrs";
import { formatDate } from "../format";
import { notifySuccess } from "../notify";
import { matchesPageSearch } from "../pageSearch";
import {
  LLM_AUTH_TYPES,
  LLM_PROVIDER_PRESETS,
  type EgressSettings,
  type ToolLimits,
  type LLMAuthType,
  type LLMModelsResult,
  type LLMProvider,
  type LLMProvidersState,
} from "../types";
import { useBaselineDirty, useUnsavedGuard } from "../unsavedChanges";

const AUTH_I18N_KEY: Record<LLMAuthType, "bearer" | "custom" | "none"> = {
  bearer: "bearer",
  header: "custom",
  none: "none",
};

const PRESET_I18N_KEY: Record<
  string,
  "openaiCompat" | "lmStudio" | "ollama" | "anthropicGateway" | "opencodeGo"
> = {
  openai: "openaiCompat",
  lmstudio: "lmStudio",
  ollama: "ollama",
  "anthropic-gateway": "anthropicGateway",
  opencode_go: "opencodeGo",
};

type ProviderDraft = {
  name: string;
  baseUrl: string;
  model: string;
  apiKey: string;
  authType: LLMAuthType;
  authHeader: string;
  authPrefix: string;
  modelsUrl: string;
  sessionHeader: string;
};

const EMPTY_DRAFT: ProviderDraft = {
  name: "",
  baseUrl: "",
  model: "",
  apiKey: "",
  authType: "bearer",
  authHeader: "Authorization",
  authPrefix: "Bearer ",
  modelsUrl: "",
  sessionHeader: "",
};

function draftFromProvider(provider: LLMProvider): ProviderDraft {
  return {
    name: provider.name,
    baseUrl: provider.base_url,
    model: provider.model,
    apiKey: "",
    authType: provider.auth_type ?? "bearer",
    authHeader: provider.auth_header ?? "Authorization",
    authPrefix: provider.auth_prefix ?? "Bearer ",
    modelsUrl: provider.models_url ?? "",
    sessionHeader: provider.session_header ?? "",
  };
}

function presetForBaseUrl(baseUrl: string): string | null {
  return (
    LLM_PROVIDER_PRESETS.find((item) => item.base_url && item.base_url === baseUrl.trim())
      ?.value ?? null
  );
}

export function SettingsPage() {
  const { t } = useTranslation();
  const me = useSession();
  const navigate = useNavigate();
  const canEdit = me.user.is_superadmin;

  const [state, setState] = useState<LLMProvidersState | null>(null);
  const [egress, setEgress] = useState<EgressSettings | null>(null);
  const [egressInput, setEgressInput] = useState("");
  const [egressBusy, setEgressBusy] = useState(false);
  const [limits, setLimits] = useState<ToolLimits | null>(null);
  const [limitsInput, setLimitsInput] = useState<number | string>("");
  const [limitsBusy, setLimitsBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [pageSearch, setPageSearch] = useState("");
  const [sort, setSort] = useState<CatalogSort>("name");
  const [order, setOrder] = useState<CatalogOrder>("asc");
  const [activeFilter, setActiveFilter] = useState<"all" | "active">("all");
  const [view, setView] = useState<ViewMode>(() => readViewMode("llm-providers"));

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [nextState, nextEgress, nextLimits] = await Promise.all([
        apiFetch<LLMProvidersState>("/v1/settings/llm/providers"),
        canEdit ? apiFetch<EgressSettings>("/v1/settings/egress") : Promise.resolve(null),
        canEdit ? apiFetch<ToolLimits>("/v1/settings/limits") : Promise.resolve(null),
      ]);
      setState(nextState);
      setEgress(nextEgress);
      setLimits(nextLimits);
      setLimitsInput(nextLimits?.tool_output_max_chars ?? "");
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  }, [canEdit]);

  useEffect(() => {
    void load();
  }, [load]);

  const saveEgress = async (items: string[]) => {
    setEgressBusy(true);
    setError(null);
    try {
      const next = await apiFetch<EgressSettings>("/v1/settings/egress", {
        method: "PUT",
        body: jsonBody({ items }),
      });
      setEgress(next);
      setEgressInput("");
      notifySuccess(t("egressSettings.saved"));
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setEgressBusy(false);
    }
  };

  const saveLimits = async () => {
    setLimitsBusy(true);
    setError(null);
    try {
      const value = limitsInput === "" ? null : Number(limitsInput);
      const next = await apiFetch<ToolLimits>("/v1/settings/limits", {
        method: "PUT",
        body: jsonBody({ tool_output_max_chars: value }),
      });
      setLimits(next);
      setLimitsInput(next.tool_output_max_chars ?? "");
      notifySuccess(t("toolLimits.saved"));
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setLimitsBusy(false);
    }
  };

  const addEgress = () => {
    const value = egressInput.trim();
    if (!value || (egress?.items ?? []).includes(value)) return;
    void saveEgress([...(egress?.items ?? []), value]);
  };

  const visibleProviders = useMemo(() => {
    let items = state?.items ?? [];
    if (activeFilter === "active") {
      items = items.filter((provider) => provider.id === state?.active_id);
    }
    if (pageSearch.trim()) {
      items = items.filter((provider) =>
        matchesPageSearch(pageSearch, [
          provider.name,
          provider.base_url,
          provider.model,
          provider.id,
        ]),
      );
    }
    return [...items].sort((a, b) => {
      const key = sort === "created" ? "created_at" : sort === "updated" ? "updated_at" : "name";
      const left = key === "name" ? a.name : (a as never)[key];
      const right = key === "name" ? b.name : (b as never)[key];
      const cmp = String(left).localeCompare(String(right));
      return order === "asc" ? cmp : -cmp;
    });
  }, [state, pageSearch, activeFilter, sort, order]);

  const setActive = async (provider: LLMProvider) => {
    setBusy(`active-${provider.id}`);
    setError(null);
        try {
      const active = state?.active_id === provider.id;
      const next = await apiFetch<LLMProvidersState>("/v1/settings/llm/active", {
        method: "PUT",
        body: jsonBody({ provider_id: active ? null : provider.id }),
      });
      setState(next);
      notifySuccess(
        active
          ? t("llmSettings.activeCleared")
          : t("llmSettings.providerActive", { name: provider.name }),
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  };

  const deleteProvider = async (provider: LLMProvider) => {
    const ok = window.confirm(
      `${t("llmSettings.deleteTitle", { name: provider.name })}\n\n${t("llmSettings.deleteBody")}${
        state?.active_id === provider.id ? t("llmSettings.deleteActiveNote") : ""
      }`,
    );
    if (!ok) return;
    setBusy(`delete-${provider.id}`);
    setError(null);
        try {
      await apiFetch<unknown>(`/v1/settings/llm/providers/${provider.id}`, { method: "DELETE" });
      notifySuccess(t("llmSettings.providerDeleted", { name: provider.name }));
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  };

  const editRoute = (provider: LLMProvider) => navigate(`/admin/llm/${provider.id}`);

  const effective = state?.effective;
  const sourceLabel =
    effective?.source === "provider"
      ? t("llmSettings.sourceProvider")
      : effective?.source === "db"
        ? t("llmSettings.sourceLegacy")
        : t("llmSettings.sourceEnv");

  return (
    <Stack gap="md">
      <PageHeader title={t("llmSettings.title")}>
        <PageSearch value={pageSearch} onChange={setPageSearch} />
        <ViewToggle
          value={view}
          onChange={(value) => {
            setView(value);
            saveViewMode("llm-providers", value);
          }}
        />
        {canEdit ? (
          <Button onClick={() => navigate("/admin/llm/new")}>{t("llmSettings.addProvider")}</Button>
        ) : null}
      </PageHeader>

      {error ? (
        <Alert color="red" title={t("common.error")}>
          {error}
        </Alert>
      ) : null}
      {!canEdit ? (
        <Alert color="gray" title={t("common.viewOnly")}>
          {t("llmSettings.viewOnlyBody")}
        </Alert>
      ) : null}

      {effective ? (
        <Card withBorder bg="var(--mantine-color-default-hover)">
          <Stack gap={4}>
            <Group gap="sm">
              <Text fw={600}>{t("llmSettings.effectiveEndpoint")}</Text>
              <Badge variant="light" color={effective.source === "provider" ? "green" : "gray"}>
                {sourceLabel}
              </Badge>
            </Group>
            <Text size="sm">
              {effective.base_url || t("common.emptyDash")} ·{" "}
              {effective.model || t("llmSettings.modelUnset")}
              {effective.api_key_set ? t("llmSettings.keySet") : t("llmSettings.keyMissing")}
            </Text>
            <Text size="xs" c="dimmed">
              {t("llmSettings.effectiveHint")}
            </Text>
          </Stack>
        </Card>
      ) : null}

      <Group gap="sm" wrap="wrap">
        <Select
          size="xs"
          w={170}
          allowDeselect={false}
          value={activeFilter}
          onChange={(value) => {
            if (value) setActiveFilter(value as "all" | "active");
          }}
          data={[
            { value: "all", label: t("common.statusAll") },
            { value: "active", label: t("common.statusActive") },
          ]}
        />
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
        <Text size="xs" c="dimmed">
          {t("llmSettings.activeHint")}
        </Text>
      </Group>

      {loading ? (
        <Group justify="center" py="xl">
          <Loader />
        </Group>
      ) : state && state.items.length === 0 ? (
        <Alert color="gray">{t("llmSettings.empty")}</Alert>
      ) : visibleProviders.length === 0 ? (
        <Alert color="gray">{t("common.emptyPageFilter")}</Alert>
      ) : view === "cards" ? (
        <SimpleGrid cols={{ base: 1, sm: 2, xl: 3 }} spacing="md">
          {visibleProviders.map((provider) => {
            const active = state?.active_id === provider.id;
            return (
              <Card
                key={provider.id}
                withBorder
                style={{ cursor: "pointer" }}
                onClick={() => editRoute(provider)}
              >
                <Stack gap="xs" h="100%">
                  <Group justify="space-between" align="flex-start" wrap="nowrap">
                    <Group gap="xs" style={{ minWidth: 0 }}>
                      <Anchor
                        component={Link}
                        to={`/admin/llm/${provider.id}`}
                        fw={600}
                        lineClamp={1}
                        onClick={(event) => event.stopPropagation()}
                      >
                        {provider.name}
                      </Anchor>
                      {active ? (
                        <Badge color="green" variant="light">
                          {t("llmSettings.activeBadge")}
                        </Badge>
                      ) : null}
                    </Group>
                    <Group
                      gap={0}
                      onClick={(event) => event.stopPropagation()}
                      onMouseDown={(event) => event.stopPropagation()}
                    >
                      <Switch
                        size="sm"
                        checked={active}
                        disabled={!canEdit || busy === `active-${provider.id}`}
                        onChange={() => void setActive(provider)}
                        aria-label={t("llmSettings.makeActive")}
                      />
                    </Group>
                  </Group>
                  <Text size="xs" c="dimmed" lineClamp={2} style={{ wordBreak: "break-all" }}>
                    {provider.base_url}
                  </Text>
                  <Text size="sm">{provider.model || t("llmSettings.modelUnset")}</Text>
                  <Badge size="xs" variant="light" color={provider.api_key_set ? "green" : "gray"}>
                    {provider.api_key_set
                      ? t("llmSettings.keySetShort")
                      : t("llmSettings.keyMissingShort")}
                  </Badge>
                  <Text size="xs" c="dimmed">
                    {provider.updated_at
                      ? t("llmSettings.updatedAt", { date: formatDate(provider.updated_at) })
                      : ""}
                  </Text>
                  <Group
                    justify="flex-end"
                    gap={6}
                    wrap="nowrap"
                    mt="auto"
                    onClick={(e) => e.stopPropagation()}
                    onMouseDown={(e) => e.stopPropagation()}
                  >
                    <IconAction
                      kind="edit"
                      label={t("common.edit")}
                      onClick={() => editRoute(provider)}
                    />
                    {canEdit ? (
                      <IconAction
                        kind="delete"
                        label={t("common.delete")}
                        loading={busy === `delete-${provider.id}`}
                        onClick={() => void deleteProvider(provider)}
                      />
                    ) : null}
                  </Group>
                </Stack>
              </Card>
            );
          })}
        </SimpleGrid>
      ) : (
        <Card withBorder padding={0}>
          <Table.ScrollContainer minWidth={920}>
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
                    label={t("llmSettings.columns.name")}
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
                  <Table.Th style={{ width: "26%" }}>{t("llmSettings.columns.endpoint")}</Table.Th>
                  <Table.Th style={{ width: "18%" }}>{t("llmSettings.columns.model")}</Table.Th>
                  <Table.Th style={{ width: "10%" }}>{t("llmSettings.columns.status")}</Table.Th>
                  <SortableTh
                    field="created"
                    label={t("llmSettings.columns.created")}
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
                  <SortableTh
                    field="updated"
                    label={t("llmSettings.columns.updated")}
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
                  <Table.Th style={{ width: "10%" }} />
                </Table.Tr>
              </Table.Thead>
              <Table.Tbody>
                {visibleProviders.map((provider) => {
                  const active = state?.active_id === provider.id;
                  return (
                    <Table.Tr key={provider.id}>
                      <Table.Td>
                        <Anchor
                          component={Link}
                          to={`/admin/llm/${provider.id}`}
                          size="sm"
                          fw={500}
                        >
                          {provider.name}
                        </Anchor>
                      </Table.Td>
                      <Table.Td>
                        <Text size="xs" style={{ wordBreak: "break-all" }}>
                          {provider.base_url}
                        </Text>
                      </Table.Td>
                      <Table.Td>
                        <Text size="xs">{provider.model || t("llmSettings.modelUnset")}</Text>
                      </Table.Td>
                      <Table.Td>
                        <Group
                          gap={6}
                          wrap="nowrap"
                          onClick={(event) => event.stopPropagation()}
                          onMouseDown={(event) => event.stopPropagation()}
                        >
                          <Switch
                            size="sm"
                            checked={active}
                            disabled={!canEdit || busy === `active-${provider.id}`}
                            onChange={() => void setActive(provider)}
                            aria-label={t("llmSettings.makeActive")}
                          />
                          <Text size="xs" c={active ? "green" : "dimmed"}>
                            {active ? t("common.statusActive") : t("common.emptyDash")}
                          </Text>
                        </Group>
                      </Table.Td>
                      <Table.Td>
                        <Text size="xs">{formatDate(provider.created_at)}</Text>
                      </Table.Td>
                      <Table.Td>
                        <Text size="xs">{formatDate(provider.updated_at)}</Text>
                      </Table.Td>
                      <Table.Td>
                        <Group gap={4} wrap="nowrap">
                          <IconAction
                            kind="edit"
                            label={t("common.edit")}
                            onClick={() => editRoute(provider)}
                          />
                          {canEdit ? (
                            <IconAction
                              kind="delete"
                              label={t("common.delete")}
                              loading={busy === `delete-${provider.id}`}
                              onClick={() => void deleteProvider(provider)}
                            />
                          ) : null}
                        </Group>
                      </Table.Td>
                    </Table.Tr>
                  );
                })}
              </Table.Tbody>
            </Table>
          </Table.ScrollContainer>
        </Card>
      )}

      {canEdit ? (
        <Accordion variant="separated">
          <Accordion.Item value="advanced">
            <Accordion.Control>
              {t("llmSettings.advanced")}
            </Accordion.Control>
            <Accordion.Panel>
              <Stack gap="md">
                <Stack gap={4}>
                  <Group justify="space-between" wrap="nowrap">
                    <Text fw={600}>{t("egressSettings.title")}</Text>
                    <Badge variant="light">{t("egressSettings.superadminOnly")}</Badge>
                  </Group>
                  <Text size="xs" c="dimmed">
                    {t("egressSettings.hint")}
                  </Text>
                  <Group gap="xs" align="flex-end" wrap="nowrap">
                    <TextInput
                      style={{ flex: 1 }}
                      label={t("egressSettings.addLabel")}
                      placeholder={t("egressSettings.placeholder")}
                      value={egressInput}
                      onChange={(event) => setEgressInput(event.currentTarget.value)}
                      onKeyDown={(event) => {
                        if (event.key === "Enter") {
                          event.preventDefault();
                          addEgress();
                        }
                      }}
                    />
                    <Button
                      onClick={addEgress}
                      loading={egressBusy}
                      disabled={!egressInput.trim()}
                    >
                      {t("egressSettings.add")}
                    </Button>
                  </Group>
                  {egress && egress.items.length > 0 ? (
                    <Group gap="xs">
                      {egress.items.map((item) => (
                        <Group key={item} gap={2} wrap="nowrap">
                          <Badge variant="light">{item}</Badge>
                          <CloseButton
                            size="xs"
                            aria-label={t("egressSettings.remove", { item })}
                            disabled={egressBusy}
                            onClick={() =>
                              void saveEgress(
                                egress.items.filter((value) => value !== item),
                              )
                            }
                          />
                        </Group>
                      ))}
                    </Group>
                  ) : (
                    <Text size="xs" c="dimmed">
                      {t("egressSettings.empty")}
                    </Text>
                  )}
                  {egress && egress.env_items.length > 0 ? (
                    <Text size="xs" c="dimmed">
                      {t("egressSettings.envItems", {
                        items: egress.env_items.join(", "),
                      })}
                    </Text>
                  ) : null}
                </Stack>

                <Divider />

                <Stack gap={4}>
                  <Text fw={600}>{t("toolLimits.title")}</Text>
                  <Text size="xs" c="dimmed">
                    {t("toolLimits.hint")}
                  </Text>
                  <Group align="flex-end" gap="sm" wrap="nowrap">
                    <NumberInput
                      style={{ flex: 1 }}
                      min={1000}
                      max={2_000_000}
                      step={1000}
                      allowDecimal={false}
                      label={t("toolLimits.field")}
                      placeholder={t("toolLimits.inheritPlaceholder", {
                        value: limits?.env_tool_output_max_chars ?? "—",
                      })}
                      value={limitsInput}
                      onChange={(value) => setLimitsInput(value)}
                    />
                    <Button onClick={() => void saveLimits()} loading={limitsBusy}>
                      {t("common.save")}
                    </Button>
                  </Group>
                  {limits ? (
                    <Text size="xs" c="dimmed">
                      {t("toolLimits.effective", {
                        value: limits.effective_tool_output_max_chars,
                        env: limits.env_tool_output_max_chars,
                      })}
                    </Text>
                  ) : null}
                  <Text size="xs" c="dimmed">
                    {t("toolLimits.toolsHint")}
                  </Text>
                </Stack>

              </Stack>
            </Accordion.Panel>
          </Accordion.Item>
        </Accordion>
      ) : null}
    </Stack>
  );
}

export function LLMProviderEditorPage() {
  const { t } = useTranslation();
  const me = useSession();
  const navigate = useNavigate();
  const location = useLocation();
  const { id } = useParams<{ id: string }>();
  const isNew = !id || id === "new";
  const canEdit = me.user.is_superadmin;
  const stateNotice = (location.state as { notice?: string } | null)?.notice ?? null;

  const [state, setState] = useState<LLMProvidersState | null>(null);
  const [draft, setDraft] = useState<ProviderDraft>(EMPTY_DRAFT);
  const [preset, setPreset] = useState<string | null>(null);
  const [models, setModels] = useState<string[]>([]);
  const [loading, setLoading] = useState(true);
  const [resolvedId, setResolvedId] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const { dirty, captureBaseline } = useBaselineDirty(draft, canEdit);

  const provider = isNew ? null : state?.items.find((item) => item.id === id) ?? null;

  const load = useCallback(async () => {
    setLoading(true);
    setResolvedId(id ?? null);
    try {
      setState(await apiFetch<LLMProvidersState>("/v1/settings/llm/providers"));
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  }, [id]);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    if (stateNotice) notifySuccess(stateNotice);
  }, [stateNotice]);

  useEffect(() => {
    if (!provider) return;
    const next = draftFromProvider(provider);
    setDraft(next);
    setPreset(presetForBaseUrl(next.baseUrl));
    captureBaseline(next);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [provider?.id, provider?.updated_at, captureBaseline]);

  const authOptions = useMemo(
    () =>
      LLM_AUTH_TYPES.map((item) => ({
        value: item.value,
        label: t(`llmSettings.authTypes.${AUTH_I18N_KEY[item.value]}.short`),
      })),
    [t],
  );

  const presetOptions = useMemo(
    () =>
      LLM_PROVIDER_PRESETS.map((item) => ({
        value: item.value,
        label: t(`llmSettings.presets.${PRESET_I18N_KEY[item.value]}.label`),
      })),
    [t],
  );

  const applyPreset = (value: string | null) => {
    setPreset(value);
    const found = LLM_PROVIDER_PRESETS.find((item) => item.value === value);
    if (!found) return;
    setDraft((prev) => ({
      ...prev,
      baseUrl: found.base_url || prev.baseUrl,
      authType: found.auth_type,
      authHeader: found.auth_header,
      authPrefix: found.auth_prefix,
      modelsUrl: found.models_url ?? "",
      sessionHeader: found.session_header ?? "",
      name:
        prev.name.trim() ||
        presetOptions.find((item) => item.value === value)?.label ||
        prev.name,
    }));
  };

  const loadModels = async () => {
    setBusy("models");
    setError(null);
        try {
      const result = await apiFetch<LLMModelsResult>("/v1/settings/llm/models", {
        method: "POST",
        body: jsonBody({
          base_url: draft.baseUrl.trim() || provider?.base_url,
          api_key: draft.apiKey.trim() || null,
          auth_type: draft.authType,
          auth_header: draft.authHeader.trim() || "Authorization",
          auth_prefix: draft.authPrefix,
          models_url: draft.modelsUrl.trim() || null,
        }),
      });
      setModels(result.models);
      notifySuccess(
        t("llmSettings.modelsFetched", {
          name: draft.name || provider?.name || "",
          count: result.models.length,
        }),
      );
      if (!draft.model.trim() && result.models.length > 0) {
        setDraft((prev) => ({ ...prev, model: result.models[0] }));
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  };

  const patchPayload = () => {
    const sessionHeader = draft.sessionHeader.trim() || null;
    let authHeader = draft.authHeader.trim() || "Authorization";
    let authPrefix = draft.authPrefix;
    // A session header must never replace the token header.
    if (sessionHeader && authHeader.toLowerCase() === sessionHeader.toLowerCase()) {
      authHeader = "Authorization";
      authPrefix = "Bearer ";
    }
    return {
      name: draft.name.trim(),
      base_url: draft.baseUrl.trim(),
      model: draft.model.trim(),
      api_key: draft.apiKey.trim() || null,
      auth_type: draft.authType,
      auth_header: authHeader,
      auth_prefix: authPrefix,
      models_url: draft.modelsUrl.trim() || null,
      session_header: sessionHeader,
    };
  };

  const persistUpdate = async () => {
    if (!id) return;
    const saved = await apiFetch<LLMProvider>(`/v1/settings/llm/providers/${id}`, {
      method: "PATCH",
      body: jsonBody(patchPayload()),
    });
    setDraft((prev) => ({ ...prev, apiKey: "" }));
    captureBaseline({ ...draft, apiKey: "" });
    const next = await apiFetch<LLMProvidersState>("/v1/settings/llm/providers");
    setState(next);
    notifySuccess(t("llmSettings.providerSaved", { name: saved.name }));
  };

  const persistCreate = async () => {
    const created = await apiFetch<LLMProvider>("/v1/settings/llm/providers", {
      method: "POST",
      body: jsonBody(patchPayload()),
    });
    navigate(`/admin/llm/${created.id}`, {
      replace: true,
      state: { notice: t("llmSettings.providerAdded") },
    });
  };

  const save = async () => {
    if (!draft.name.trim() || !draft.baseUrl.trim()) {
      setError(t("llmSettings.nameAndUrlRequired"));
      return;
    }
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

  const toggleActive = async () => {
    if (!provider) return;
    setBusy("active");
    setError(null);
        try {
      const active = state?.active_id === provider.id;
      const next = await apiFetch<LLMProvidersState>("/v1/settings/llm/active", {
        method: "PUT",
        body: jsonBody({ provider_id: active ? null : provider.id }),
      });
      setState(next);
      notifySuccess(
        active
          ? t("llmSettings.activeCleared")
          : t("llmSettings.providerActive", { name: provider.name }),
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  };

  const remove = async () => {
    if (!provider) return;
    const ok = window.confirm(
      `${t("llmSettings.deleteTitle", { name: provider.name })}\n\n${t("llmSettings.deleteBody")}${
        state?.active_id === provider.id ? t("llmSettings.deleteActiveNote") : ""
      }`,
    );
    if (!ok) return;
    setBusy("delete");
    setError(null);
    try {
      await apiFetch<unknown>(`/v1/settings/llm/providers/${provider.id}`, { method: "DELETE" });
      notifySuccess(t("llmSettings.providerDeleted", { name: provider.name }));
      navigate("/admin/llm");
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(null);
    }
  };

  useUnsavedGuard(
    "llm-provider-editor",
    Boolean(canEdit && !isNew && provider && dirty),
    persistUpdate,
  );

  if (!canEdit) {
    return (
      <Alert color="gray" title={t("common.viewOnly")}>
        {t("llmSettings.viewOnlyBody")}
      </Alert>
    );
  }

  const breadcrumbs = (
    <PageBreadcrumbs
      items={[
        { label: t("llmSettings.title"), to: "/admin/llm" },
        { label: isNew ? t("llmSettings.newProvider") : provider?.name ?? id ?? "" },
      ]}
    />
  );

  if (loading || (!isNew && resolvedId !== id)) {
    return (
      <Stack gap="md">
        {breadcrumbs}
        <Group justify="center" py="xl">
          <Loader />
        </Group>
      </Stack>
    );
  }

  if (!isNew && !provider) {
    return (
      <Stack gap="md">
        {breadcrumbs}
        <Alert color="yellow" title={t("llmSettings.providerNotFound")}>
          {error}
        </Alert>
        <Group>
          <Button variant="default" onClick={() => navigate("/admin/llm")}>
            {t("common.backToList")}
          </Button>
        </Group>
      </Stack>
    );
  }

  const active = Boolean(provider && state?.active_id === provider.id);

  return (
    <Stack gap="md">
      {breadcrumbs}
      <Group justify="space-between" align="flex-start" wrap="wrap">
        <Group gap="sm">
          <Text fw={700} size="xl">
            {isNew ? t("llmSettings.newProvider") : provider?.name}
          </Text>
          {active ? (
            <Badge color="green" variant="light">
              {t("llmSettings.activeBadge")}
            </Badge>
          ) : null}
        </Group>
        <Group gap="xs">
          {!isNew && provider ? (
            <Switch
              label={active ? t("llmSettings.activeBadge") : t("llmSettings.makeActive")}
              checked={active}
              disabled={busy === "active"}
              onChange={() => void toggleActive()}
            />
          ) : null}
          <Button variant="default" onClick={() => navigate("/admin/llm")}>
            {t("common.backToList")}
          </Button>
        </Group>
      </Group>

      {error ? (
        <Alert color="red" title={t("common.error")}>
          {error}
        </Alert>
      ) : null}

      <Card withBorder>
        <Stack gap="sm">
          <Select
            {...NO_AUTOFILL}
            label={t("llmSettings.preset")}
            description={t("llmSettings.presetHint")}
            placeholder={t("llmSettings.presetNone")}
            data={presetOptions}
            value={preset}
            onChange={applyPreset}
            clearable
          />

          <SimpleGrid cols={{ base: 1, sm: 2 }}>
            <TextInput
              {...NO_AUTOFILL}
              label={t("llmSettings.providerName")}
              value={draft.name}
              onChange={(event) => setDraft({ ...draft, name: event.currentTarget.value })}
              required
            />
            <TextInput
              {...NO_AUTOFILL}
              label="base_url"
              placeholder="http://host.docker.internal:1234/v1"
              value={draft.baseUrl}
              onChange={(event) => setDraft({ ...draft, baseUrl: event.currentTarget.value })}
              required
            />
          </SimpleGrid>

          <SimpleGrid cols={{ base: 1, sm: 2 }}>
            <TextInput
              {...NO_AUTOFILL}
              label={t("llmSettings.modelsUrl")}
              description={t("llmSettings.modelsUrlHint")}
              placeholder="https://provider.example/v1/models"
              value={draft.modelsUrl}
              onChange={(event) => setDraft({ ...draft, modelsUrl: event.currentTarget.value })}
            />
            <TextInput
              {...NO_AUTOFILL}
              label={t("llmSettings.sessionHeader")}
              description={t("llmSettings.sessionHeaderHint")}
              placeholder="x-opencode-session"
              value={draft.sessionHeader}
              onChange={(event) =>
                setDraft({ ...draft, sessionHeader: event.currentTarget.value })
              }
            />
          </SimpleGrid>

          <Group align="flex-end" gap="sm" wrap="nowrap">
            <Select
              {...NO_AUTOFILL}
              label={t("llmSettings.auth")}
              data={authOptions}
              value={draft.authType}
              onChange={(value) => {
                const nextType = (value as LLMAuthType | null) ?? "bearer";
                setDraft({
                  ...draft,
                  authType: nextType,
                  authHeader:
                    nextType === "bearer" ? "Authorization" : draft.authHeader,
                  authPrefix:
                    nextType === "bearer" ? "Bearer " : draft.authPrefix,
                });
              }}
              allowDeselect={false}
              w={190}
            />
            <PasswordInput
              {...NO_AUTOFILL}
              label={t("llmSettings.apiKey")}
              description={
                draft.authType === "none"
                  ? t("llmSettings.apiKeyUnset")
                  : t("llmSettings.authKeyPreview", {
                      header: draft.authHeader || "Authorization",
                      prefix: draft.authPrefix,
                    })
              }
              leftSection={
                draft.authType === "none" ? undefined : (
                  <Text size="xs" c="dimmed">
                    {draft.authPrefix.trim() || "—"}
                  </Text>
                )
              }
              leftSectionWidth={draft.authType === "none" ? undefined : 64}
              value={draft.apiKey}
              onChange={(event) => setDraft({ ...draft, apiKey: event.currentTarget.value })}
              disabled={draft.authType === "none"}
              autoComplete="new-password"
              style={{ flex: 1, minWidth: 0 }}
            />
          </Group>

          {draft.authType === "header" ? (
            <SimpleGrid cols={{ base: 1, sm: 2 }}>
              <TextInput
                {...NO_AUTOFILL}
                inputWrapperOrder={[...FIELD_ORDER]}
                label={t("llmSettings.authHeader")}
                placeholder="Authorization"
                value={draft.authHeader}
                onChange={(event) => setDraft({ ...draft, authHeader: event.currentTarget.value })}
              />
              <TextInput
                {...NO_AUTOFILL}
                inputWrapperOrder={[...FIELD_ORDER]}
                label={t("llmSettings.authPrefix")}
                description={t("llmSettings.authPrefixHint")}
                value={draft.authPrefix}
                onChange={(event) => setDraft({ ...draft, authPrefix: event.currentTarget.value })}
              />
            </SimpleGrid>
          ) : null}

          <Group align="end" gap="sm">
            <Autocomplete
              {...NO_AUTOFILL}
              label={t("llmSettings.model")}
              description={t("llmSettings.modelHint")}
              placeholder={t("llmSettings.modelPlaceholder")}
              data={models}
              value={draft.model}
              onChange={(value) => setDraft({ ...draft, model: value })}
              style={{ flex: 1 }}
              maxDropdownHeight={260}
              limit={50}
            />
            <Button variant="default" onClick={() => void loadModels()} loading={busy === "models"}>
              {t("llmSettings.fetchModels")}
            </Button>
          </Group>

          <Group justify="space-between" wrap="wrap">
            <Group gap="xs">
              <Button
                onClick={() => void save()}
                loading={busy === "save"}
                disabled={!draft.name.trim() || !draft.baseUrl.trim()}
              >
                {isNew ? t("common.add") : t("common.save")}
              </Button>
              <Button variant="default" onClick={() => navigate("/admin/llm")}>
                {t("common.cancel")}
              </Button>
            </Group>
            {!isNew && provider ? (
              <Button
                color="red"
                variant="light"
                leftSection={<TrashIcon />}
                loading={busy === "delete"}
                onClick={() => void remove()}
              >
                {t("common.delete")}
              </Button>
            ) : null}
          </Group>

          {!isNew && provider?.updated_at ? (
            <Text size="xs" c="dimmed">
              {t("llmSettings.updatedAt", { date: formatDate(provider.updated_at) })}
            </Text>
          ) : null}
        </Stack>
      </Card>
    </Stack>
  );
}
