/** Таблица квот: лимит, расход за сутки, остаток, RPM, параллельность, срок. */

import { Badge, Card, Stack, Table, Text } from "@mantine/core";
import { useTranslation } from "react-i18next";
import type { StatsQuota } from "../../types";

function limitText(value: number | null): string {
  return value === null || value === undefined ? "∞" : String(value);
}

function expiryBadge(expiresAt: string | null): { label: string; color: string } | null {
  if (!expiresAt) return null;
  const msLeft = new Date(expiresAt).getTime() - Date.now();
  if (Number.isNaN(msLeft)) return null;
  if (msLeft <= 0) return { label: "expired", color: "red" };
  const days = Math.ceil(msLeft / 86_400_000);
  if (days > 7) return null;
  return { label: `${days}d`, color: "yellow" };
}

export function QuotaTable({ data }: { data: StatsQuota | null }) {
  const { t } = useTranslation();
  const items = data?.items ?? [];
  return (
    <Card withBorder>
      <Stack gap="xs">
        <Text fw={600}>{t("stats.quotas.title")}</Text>
        {items.length === 0 ? (
          <Text size="sm" c="dimmed">
            {t("stats.quotas.empty")}
          </Text>
        ) : (
          <Table.ScrollContainer minWidth={900}>
            <Table striped highlightOnHover>
              <Table.Thead>
                <Table.Tr>
                  <Table.Th>{t("stats.quotas.columns.key")}</Table.Th>
                  <Table.Th>{t("stats.quotas.columns.kind")}</Table.Th>
                  <Table.Th>{t("stats.quotas.columns.runs")}</Table.Th>
                  <Table.Th>{t("stats.quotas.columns.tokens")}</Table.Th>
                  <Table.Th>{t("stats.quotas.columns.remaining")}</Table.Th>
                  <Table.Th>{t("stats.quotas.columns.rpm")}</Table.Th>
                  <Table.Th>{t("stats.quotas.columns.parallel")}</Table.Th>
                  <Table.Th>{t("stats.quotas.columns.reset")}</Table.Th>
                </Table.Tr>
              </Table.Thead>
              <Table.Tbody>
                {items.map((item) => {
                  const expiry = expiryBadge(item.expires_at);
                  return (
                    <Table.Tr key={`${item.kind}:${item.id}`}>
                      <Table.Td>
                        <Stack gap={2}>
                          <Text size="sm">{item.label}</Text>
                          <Text size="xs" c="dimmed">
                            {item.kind}:{item.id}
                          </Text>
                        </Stack>
                      </Table.Td>
                      <Table.Td>
                        <Stack gap={2}>
                          <Badge
                            size="xs"
                            variant="light"
                            color={item.enabled ? "green" : "red"}
                          >
                            {item.enabled
                              ? t("stats.quotas.enabled")
                              : t("stats.quotas.disabled")}
                          </Badge>
                          {expiry ? (
                            <Badge size="xs" variant="light" color={expiry.color}>
                              {expiry.label === "expired"
                                ? t("keyLimits.expired")
                                : t("keyLimits.expiresIn", {
                                    days: Number(expiry.label.replace("d", "")),
                                  })}
                            </Badge>
                          ) : null}
                        </Stack>
                      </Table.Td>
                      <Table.Td>
                        <Text size="sm">
                          {item.runs_today} / {limitText(item.daily_runs)}
                        </Text>
                      </Table.Td>
                      <Table.Td>
                        <Text size="sm">
                          {item.tokens_today} / {limitText(item.daily_tokens)}
                        </Text>
                      </Table.Td>
                      <Table.Td>
                        <Text size="sm">
                          {limitText(item.remaining_runs)} runs ·{" "}
                          {limitText(item.remaining_tokens)} tokens
                        </Text>
                      </Table.Td>
                      <Table.Td>{limitText(item.runs_per_minute)}</Table.Td>
                      <Table.Td>{limitText(item.max_concurrent)}</Table.Td>
                      <Table.Td>
                        <Text size="xs" c="dimmed" style={{ whiteSpace: "nowrap" }}>
                          {new Date(item.reset_at).toLocaleString()}
                        </Text>
                      </Table.Td>
                    </Table.Tr>
                  );
                })}
              </Table.Tbody>
            </Table>
          </Table.ScrollContainer>
        )}
      </Stack>
    </Card>
  );
}
