/** Разрез запусков/токенов по принципалам или парам «ключ + агент». */

import { Card, Stack, Table, Text } from "@mantine/core";
import { useTranslation } from "react-i18next";
import type { StatsUsage } from "../../types";

function ms(value: number | null): string {
  if (value === null || value === undefined) return "—";
  return value >= 1000 ? `${(value / 1000).toFixed(1)} s` : `${value} ms`;
}

type Props = {
  title: string;
  data: StatsUsage | null;
  showPrincipal: boolean;
};

export function UsageBreakdownTable({ title, data, showPrincipal }: Props) {
  const { t } = useTranslation();
  const buckets = data?.buckets ?? [];
  return (
    <Card withBorder>
      <Stack gap="xs">
        <Text fw={600}>{title}</Text>
        {buckets.length === 0 ? (
          <Text size="sm" c="dimmed">
            {t("stats.quotas.empty")}
          </Text>
        ) : (
          <Table.ScrollContainer minWidth={640}>
            <Table striped highlightOnHover>
              <Table.Thead>
                <Table.Tr>
                  <Table.Th>{t("stats.usageColumns.principal")}</Table.Th>
                  {showPrincipal ? (
                    <Table.Th>{t("stats.usageColumns.kind")}</Table.Th>
                  ) : null}
                  <Table.Th>{t("stats.usageColumns.runs")}</Table.Th>
                  <Table.Th>{t("stats.usageColumns.failed")}</Table.Th>
                  <Table.Th>{t("stats.usageColumns.tokens")}</Table.Th>
                  <Table.Th>{t("stats.usageColumns.avgTime")}</Table.Th>
                </Table.Tr>
              </Table.Thead>
              <Table.Tbody>
                {buckets.map((bucket) => (
                  <Table.Tr key={bucket.key}>
                    <Table.Td>
                      <Text size="sm">{bucket.label}</Text>
                    </Table.Td>
                    {showPrincipal ? (
                      <Table.Td>
                        <Text size="xs" c="dimmed">
                          {bucket.principal_kind ?? "—"}
                        </Text>
                      </Table.Td>
                    ) : null}
                    <Table.Td>{bucket.runs}</Table.Td>
                    <Table.Td c={bucket.failed > 0 ? "red.6" : undefined}>
                      {bucket.failed}
                    </Table.Td>
                    <Table.Td>{bucket.tokens}</Table.Td>
                    <Table.Td>{ms(bucket.avg_duration_ms)}</Table.Td>
                  </Table.Tr>
                ))}
              </Table.Tbody>
            </Table>
          </Table.ScrollContainer>
        )}
        {data ? (
          <Text size="xs" c="dimmed">
            {t("stats.usageTotals", {
              runs: data.totals.runs,
              failed: data.totals.failed,
              tokens: data.totals.tokens,
            })}
          </Text>
        ) : null}
      </Stack>
    </Card>
  );
}
