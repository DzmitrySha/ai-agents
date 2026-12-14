import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import {
  Alert,
  Anchor,
  Badge,
  Button,
  Card,
  Group,
  Loader,
  SimpleGrid,
  Stack,
  Switch,
  Table,
  Text,
} from "@mantine/core";
import { useTranslation } from "react-i18next";
import { apiFetch, errorMessage } from "../api";
import {
  IconAction,
  PageHeader,
  PageSearch,
  readViewMode,
  saveViewMode,
  ViewToggle,
  type ViewMode,
} from "../components/PageHeader";
import { PlusIcon } from "../components/icons";
import {
  SortDirectionButton,
  SortSelect,
  SortableTh,
  type CatalogOrder,
  type CatalogSort,
} from "../components/catalogUi";
import { useSession } from "../components/AppLayout";
import { formatDate } from "../format";
import { notifySuccess } from "../notify";
import { matchesPageSearch } from "../pageSearch";
import type { EmbeddingProvider, EmbeddingProvidersState } from "../types";

export function EmbeddingsProvidersPage() {
  const { t } = useTranslation();
  const me = useSession();
  const navigate = useNavigate();
  const canEdit = me.user.is_superadmin;
  const [state, setState] = useState<EmbeddingProvidersState | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [pageSearch, setPageSearch] = useState("");
  const [sort, setSort] = useState<CatalogSort>("name");
  const [order, setOrder] = useState<CatalogOrder>("asc");
  const [activeFilter, setActiveFilter] = useState<"all" | "active">("all");
  const [view, setView] = useState<ViewMode>(() => readViewMode("embedding-providers"));

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setState(await apiFetch<EmbeddingProvidersState>("/v1/settings/embeddings/providers"));
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const visible = useMemo(() => {
    let items = state?.items ?? [];
    if (activeFilter === "active") {
      items = items.filter((item) => item.id === state?.active_id);
    }
    if (pageSearch.trim()) {
      items = items.filter((item) =>
        matchesPageSearch(pageSearch, [item.name, item.base_url, item.model, item.id]),
      );
    }
    return [...items].sort((a, b) => {
      const left = sort === "created" ? a.created_at : sort === "updated" ? a.updated_at : a.name;
      const right = sort === "created" ? b.created_at : sort === "updated" ? b.updated_at : b.name;
      const cmp = String(left ?? "").localeCompare(String(right ?? ""));
      return order === "asc" ? cmp : -cmp;
    });
  }, [state, pageSearch, activeFilter, sort, order]);

  const remove = async (provider: EmbeddingProvider) => {
    if (!window.confirm(t("embeddings.deleteConfirm", { name: provider.name }))) return;
    setBusy(`delete-${provider.id}`);
    try {
      await apiFetch(`/v1/settings/embeddings/providers/${provider.id}`, { method: "DELETE" });
      notifySuccess(t("embeddings.deleted"));
      await load();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(null);
    }
  };

  const setActive = async (provider: EmbeddingProvider) => {
    setBusy(`active-${provider.id}`);
    try {
      const next = await apiFetch<EmbeddingProvidersState>("/v1/settings/embeddings/active", {
        method: "PUT",
        body: JSON.stringify({
          provider_id: state?.active_id === provider.id ? null : provider.id,
        }),
      });
      setState(next);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(null);
    }
  };

  return (
    <Stack gap="md">
      <PageHeader title={t("embeddings.title")} count={state?.items.length ?? 0}>
        <PageSearch value={pageSearch} onChange={setPageSearch} />
        <ViewToggle
          value={view}
          onChange={(next) => {
            setView(next);
            saveViewMode("embedding-providers", next);
          }}
        />
        {canEdit ? (
          <Button onClick={() => navigate("/admin/embeddings/new")} leftSection={<PlusIcon />}>
            {t("embeddings.add")}
          </Button>
        ) : null}
      </PageHeader>
      {error ? <Alert color="red" title={t("common.error")}>{error}</Alert> : null}
      <Group gap="sm" wrap="wrap">
        <SelectActive value={activeFilter} onChange={setActiveFilter} />
        <Group gap={4} wrap="nowrap">
          <SortSelect sort={sort} onChange={(next) => { setSort(next); setOrder("asc"); }} />
          <SortDirectionButton order={order} onToggle={() => setOrder(order === "asc" ? "desc" : "asc")} />
        </Group>
      </Group>

      {loading ? (
        <Group justify="center" py="xl"><Loader /></Group>
      ) : !state || state.items.length === 0 ? (
        <Alert color="gray">{t("embeddings.empty")}</Alert>
      ) : visible.length === 0 ? (
        <Alert color="gray">{t("common.emptyPageFilter")}</Alert>
      ) : view === "cards" ? (
        <SimpleGrid cols={{ base: 1, sm: 2, xl: 3 }} spacing="md">
          {visible.map((provider) => {
            const active = state.active_id === provider.id;
            return (
              <Card
                key={provider.id}
                withBorder
                style={{ cursor: "pointer" }}
                onClick={() => navigate(`/admin/embeddings/${provider.id}`)}
              >
                <Stack gap="xs" h="100%">
                  <Group justify="space-between" align="flex-start" wrap="nowrap">
                    <Group gap="xs" style={{ minWidth: 0 }}>
                      <Anchor
                        component={Link}
                        to={`/admin/embeddings/${provider.id}`}
                        fw={600}
                        lineClamp={1}
                        onClick={(event) => event.stopPropagation()}
                      >
                        {provider.name}
                      </Anchor>
                      {active ? <Badge color="green" variant="light">{t("llmSettings.activeBadge")}</Badge> : null}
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
                    {provider.api_key_set ? t("llmSettings.keySetShort") : t("llmSettings.keyMissingShort")}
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
                    onClick={(event) => event.stopPropagation()}
                  >
                    <IconAction kind="edit" label={t("common.edit")} onClick={() => navigate(`/admin/embeddings/${provider.id}`)} />
                    {canEdit ? (
                      <IconAction
                        kind="delete"
                        label={t("common.delete")}
                        loading={busy === `delete-${provider.id}`}
                        onClick={() => void remove(provider)}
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
          <Table.ScrollContainer minWidth={820}>
            <Table striped highlightOnHover withTableBorder verticalSpacing="xs">
              <Table.Thead>
                <Table.Tr>
                  <SortableTh field="name" label={t("common.name")} sort={sort} order={order} onSort={(field) => {
                    if (sort === field) setOrder(order === "asc" ? "desc" : "asc");
                    else { setSort(field); setOrder("asc"); }
                  }} />
                  <Table.Th>{t("llmSettings.columns.endpoint")}</Table.Th>
                  <Table.Th>{t("llmSettings.columns.model")}</Table.Th>
                  <Table.Th>{t("common.statusActive")}</Table.Th>
                  <SortableTh field="updated" label={t("common.updated")} sort={sort} order={order} onSort={(field) => {
                    if (sort === field) setOrder(order === "asc" ? "desc" : "asc");
                    else { setSort(field); setOrder("asc"); }
                  }} />
                  <Table.Th />
                </Table.Tr>
              </Table.Thead>
              <Table.Tbody>
                {visible.map((provider) => {
                  const active = state.active_id === provider.id;
                  return (
                    <Table.Tr key={provider.id}>
                      <Table.Td>
                        <Anchor component={Link} to={`/admin/embeddings/${provider.id}`} size="sm" fw={500}>
                          {provider.name}
                        </Anchor>
                      </Table.Td>
                      <Table.Td><Text size="xs" style={{ wordBreak: "break-all" }}>{provider.base_url}</Text></Table.Td>
                      <Table.Td><Text size="xs">{provider.model}</Text></Table.Td>
                      <Table.Td><Switch size="sm" checked={active} disabled={!canEdit} onChange={() => void setActive(provider)} /></Table.Td>
                      <Table.Td><Text size="xs">{formatDate(provider.updated_at)}</Text></Table.Td>
                      <Table.Td>
                        <Group gap={4} wrap="nowrap">
                          <IconAction kind="edit" label={t("common.edit")} onClick={() => navigate(`/admin/embeddings/${provider.id}`)} />
                          {canEdit ? (
                            <IconAction kind="delete" label={t("common.delete")} loading={busy === `delete-${provider.id}`} onClick={() => void remove(provider)} />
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
    </Stack>
  );
}

function SelectActive({
  value,
  onChange,
}: {
  value: "all" | "active";
  onChange: (value: "all" | "active") => void;
}) {
  const { t } = useTranslation();
  return (
    <Group gap="xs">
      <Button size="xs" variant={value === "all" ? "light" : "default"} onClick={() => onChange("all")}>
        {t("common.statusAll")}
      </Button>
      <Button size="xs" variant={value === "active" ? "light" : "default"} onClick={() => onChange("active")}>
        {t("common.statusActive")}
      </Button>
    </Group>
  );
}
