import { Button, Card, Group, NumberInput, Select, SimpleGrid, Stack, Switch, Text, Textarea, TextInput } from "@mantine/core";
import { useTranslation } from "react-i18next";
import { parseCommaList, parseKeyValueLines } from "./toolFormUtils";
import type { TransformConfig, TransformLevel } from "../../types";
import { NO_AUTOFILL } from "../../formAttrs";

const EMPTY_LEVEL: TransformLevel = {
  array_key: null,
  map_key_as: null,
  fields: {},
  dict_fields: {},
  recursive: false,
  children_key: "children",
  leaf_only: false,
};

function toText(value: Record<string, string>): string {
  return Object.entries(value)
    .map(([key, path]) => `${key}: ${path}`)
    .join("\n");
}

export function TransformEditor({
  value,
  onChange,
  disabled,
}: {
  value: TransformConfig;
  onChange: (value: TransformConfig) => void;
  disabled?: boolean;
}) {
  const { t } = useTranslation();
  const update = (patch: Partial<TransformConfig>) => onChange({ ...value, ...patch });
  const setLevel = (index: number, patch: Partial<TransformLevel>) => {
    const levels = value.levels.map((level, item) =>
      item === index ? { ...level, ...patch } : level,
    );
    update({ levels });
  };

  return (
    <Card withBorder>
      <Stack gap="sm">
        <Text fw={600}>{t("tools.transformTitle")}</Text>
        <Text size="xs" c="dimmed">
          {t("tools.transformHint")}
        </Text>
        <SimpleGrid cols={{ base: 1, sm: 2 }}>
          <Select
            label={t("tools.transformMode")}
            data={[
              { value: "raw", label: t("tools.transformRaw") },
              { value: "table", label: t("tools.transformTable") },
            ]}
            value={value.mode}
            onChange={(mode) =>
              update({ mode: (mode as TransformConfig["mode"] | null) ?? "raw" })
            }
            allowDeselect={false}
            disabled={disabled}
          />
          {value.mode === "table" ? (
            <Select
              label={t("tools.transformFormat")}
              data={[
                { value: "tsv", label: "TSV" },
                { value: "csv", label: "CSV" },
              ]}
              value={value.format}
              onChange={(format) =>
                update({ format: (format as TransformConfig["format"] | null) ?? "tsv" })
              }
              allowDeselect={false}
              disabled={disabled}
            />
          ) : null}
        </SimpleGrid>

        {value.mode === "table" ? (
          <>
            <SimpleGrid cols={{ base: 1, sm: 3 }}>
              <NumberInput
                {...NO_AUTOFILL}
                label={t("tools.transformMaxRows")}
                min={1}
                max={10000}
                value={value.max_rows}
                onChange={(rows) => update({ max_rows: Number(rows) || 2000 })}
                disabled={disabled}
              />
              <NumberInput
                {...NO_AUTOFILL}
                label={t("tools.transformMaxChars")}
                min={1000}
                max={500000}
                step={1000}
                value={value.max_chars}
                onChange={(chars) => update({ max_chars: Number(chars) || 40000 })}
                disabled={disabled}
              />
              <NumberInput
                {...NO_AUTOFILL}
                label={t("tools.transformCacheTtl")}
                min={0}
                max={86400}
                value={value.cache_ttl_seconds}
                onChange={(ttl) => update({ cache_ttl_seconds: Number(ttl) || 0 })}
                disabled={disabled}
              />
            </SimpleGrid>
            <Switch
              label={t("tools.transformDictionary")}
              checked={value.dictionary}
              onChange={(event) => update({ dictionary: event.currentTarget.checked })}
              disabled={disabled}
            />
            <TextInput
              label={t("tools.transformFilters")}
              value={value.filter_columns.join(", ")}
              onChange={(event) =>
                update({ filter_columns: parseCommaList(event.currentTarget.value) })
              }
              disabled={disabled}
            />

            <Group justify="space-between">
              <Text fw={600}>{t("tools.transformLevels")}</Text>
              <Button
                size="xs"
                variant="light"
                onClick={() => update({ levels: [...value.levels, { ...EMPTY_LEVEL }] })}
                disabled={disabled}
              >
                {t("tools.addLevel")}
              </Button>
            </Group>
            {value.levels.map((level, index) => (
              <Card key={index} withBorder padding="sm">
                <Stack gap="xs">
                  <SimpleGrid cols={{ base: 1, sm: 2 }}>
                    <TextInput
                      label={t("tools.arrayKey")}
                      value={level.array_key ?? ""}
                      onChange={(event) =>
                        setLevel(index, {
                          array_key: event.currentTarget.value.trim() || null,
                        })
                      }
                      disabled={disabled}
                    />
                    <TextInput
                      label={t("tools.mapKeyAs")}
                      value={level.map_key_as ?? ""}
                      onChange={(event) =>
                        setLevel(index, {
                          map_key_as: event.currentTarget.value.trim() || null,
                        })
                      }
                      disabled={disabled}
                    />
                  </SimpleGrid>
                  <SimpleGrid cols={{ base: 1, sm: 2 }}>
                    <TextInput
                      label={t("tools.childrenKey")}
                      value={level.children_key}
                      onChange={(event) =>
                        setLevel(index, { children_key: event.currentTarget.value })
                      }
                      disabled={disabled}
                    />
                    <Group mt="lg" gap="md">
                      <Switch
                        label={t("tools.recursive")}
                        checked={level.recursive}
                        onChange={(event) => {
                          const recursive = event.currentTarget.checked;
                          setLevel(index, {
                            recursive,
                            leaf_only: recursive ? level.leaf_only : false,
                          });
                        }}
                        disabled={disabled}
                      />
                      <Switch
                        label={t("tools.leafOnly")}
                        checked={level.leaf_only}
                        onChange={(event) =>
                          setLevel(index, { leaf_only: event.currentTarget.checked })
                        }
                        disabled={disabled || !level.recursive}
                      />
                    </Group>
                  </SimpleGrid>
                  <SimpleGrid cols={{ base: 1, sm: 2 }}>
                    <Textarea
                      label={t("tools.fieldsMap")}
                      value={toText(level.fields)}
                      onChange={(event) =>
                        setLevel(index, {
                          fields: parseKeyValueLines(event.currentTarget.value),
                        })
                      }
                      autosize
                      minRows={3}
                      ff="monospace"
                      disabled={disabled}
                    />
                    <Textarea
                      label={t("tools.dictFields")}
                      value={toText(level.dict_fields)}
                      onChange={(event) =>
                        setLevel(index, {
                          dict_fields: parseKeyValueLines(event.currentTarget.value),
                        })
                      }
                      autosize
                      minRows={3}
                      ff="monospace"
                      disabled={disabled}
                    />
                  </SimpleGrid>
                  <Group justify="flex-end">
                    <Button
                      size="xs"
                      variant="light"
                      color="red"
                      onClick={() =>
                        update({
                          levels: value.levels.filter((_item, item) => item !== index),
                        })
                      }
                      disabled={disabled}
                    >
                      {t("tools.removeLevel")}
                    </Button>
                  </Group>
                </Stack>
              </Card>
            ))}

            <Text fw={600}>{t("tools.transformAggregates")}</Text>
            <SimpleGrid cols={{ base: 1, sm: 2 }}>
              <TextInput
                label={t("tools.aggGroupBy")}
                value={value.agg_group_by.join(", ")}
                onChange={(event) =>
                  update({ agg_group_by: parseCommaList(event.currentTarget.value) })
                }
                disabled={disabled}
              />
              <TextInput
                label={t("tools.aggMetrics")}
                value={value.agg_metrics.join(", ")}
                onChange={(event) =>
                  update({ agg_metrics: parseCommaList(event.currentTarget.value) })
                }
                disabled={disabled}
              />
            </SimpleGrid>

            <Switch
              label={t("tools.transformRag")}
              checked={value.rag.enabled}
              onChange={(event) =>
                update({
                  rag: { ...value.rag, enabled: event.currentTarget.checked },
                })
              }
              disabled={disabled}
            />
            {value.rag.enabled ? (
              <SimpleGrid cols={{ base: 1, sm: 3 }}>
                <NumberInput
                  {...NO_AUTOFILL}
                  label={t("tools.ragTopK")}
                  min={1}
                  max={30}
                  value={value.rag.top_k}
                  onChange={(topK) =>
                    update({ rag: { ...value.rag, top_k: Number(topK) || 8 } })
                  }
                  disabled={disabled}
                />
                <NumberInput
                  {...NO_AUTOFILL}
                  label={t("tools.ragMaxChunks")}
                  min={1}
                  max={20000}
                  value={value.rag.max_chunks}
                  onChange={(maxChunks) =>
                    update({
                      rag: { ...value.rag, max_chunks: Number(maxChunks) || 5000 },
                    })
                  }
                  disabled={disabled}
                />
                <TextInput
                  label={t("tools.ragGroupBy")}
                  value={value.rag.group_by.join(", ")}
                  onChange={(event) =>
                    update({
                      rag: {
                        ...value.rag,
                        group_by: parseCommaList(event.currentTarget.value),
                      },
                    })
                  }
                  disabled={disabled}
                />
              </SimpleGrid>
            ) : null}
          </>
        ) : null}
      </Stack>
    </Card>
  );
}
