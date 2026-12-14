import { Badge, Box, Button, SegmentedControl, Select, Switch, Table } from "@mantine/core";
import { useTranslation } from "react-i18next";

/** Общие элементы списков агентов/инструментов/навыков. */

export type CatalogScope = "mine" | "shared" | "all";
export type CatalogSort = "name" | "created" | "updated";
export type CatalogOrder = "asc" | "desc";

export function ScopeControl({
  value,
  onChange,
  options,
}: {
  value: string;
  onChange: (value: string) => void;
  options: { label: string; value: string }[];
}) {
  return <SegmentedControl value={value} onChange={onChange} data={options} />;
}

export function SortSelect({
  sort,
  onChange,
  fields = ["name", "updated", "created"],
}: {
  sort: CatalogSort;
  onChange: (sort: CatalogSort) => void;
  fields?: CatalogSort[];
}) {
  const { t } = useTranslation();
  const options = fields.map((field) => ({
    value: field,
    label:
      field === "name"
        ? t("common.sortName")
        : field === "updated"
          ? t("common.sortUpdated")
          : t("common.sortCreated"),
  }));
  return (
    <Select
      size="xs"
      w={150}
      allowDeselect={false}
      aria-label={t("common.sort")}
      data={options}
      value={sort}
      onChange={(value) => {
        if (value) onChange(value as CatalogSort);
      }}
    />
  );
}

export function SortDirectionButton({
  order,
  onToggle,
}: {
  order: CatalogOrder;
  onToggle: () => void;
}) {
  const { t } = useTranslation();
  return (
    <Button
      size="compact-sm"
      variant="default"
      onClick={onToggle}
      aria-label={order === "asc" ? t("common.sortAsc") : t("common.sortDesc")}
      title={order === "asc" ? t("common.sortAsc") : t("common.sortDesc")}
    >
      {order === "asc" ? "↑" : "↓"}
    </Button>
  );
}

export function EnabledFilter({
  value,
  onChange,
}: {
  value: "all" | "enabled" | "disabled";
  onChange: (value: "all" | "enabled" | "disabled") => void;
}) {
  const { t } = useTranslation();
  return (
    <Select
      size="xs"
      w={170}
      allowDeselect={false}
      aria-label={t("common.status")}
      value={value}
      onChange={(next) => {
        if (next) onChange(next as "all" | "enabled" | "disabled");
      }}
      data={[
        { value: "all", label: t("common.statusAll") },
        { value: "enabled", label: t("common.statusEnabled") },
        { value: "disabled", label: t("common.statusDisabled") },
      ]}
    />
  );
}

export function StatusFilter({
  value,
  onChange,
}: {
  value: "all" | "published" | "draft";
  onChange: (value: "all" | "published" | "draft") => void;
}) {
  const { t } = useTranslation();
  return (
    <Select
      size="xs"
      w={170}
      allowDeselect={false}
      aria-label={t("common.status")}
      value={value}
      onChange={(next) => {
        if (next) onChange(next as "all" | "published" | "draft");
      }}
      data={[
        { value: "all", label: t("common.statusAll") },
        { value: "published", label: t("common.publishedTitle") },
        { value: "draft", label: t("common.draftTitle") },
      ]}
    />
  );
}

export function SortableTh({
  field,
  label,
  sort,
  order,
  onSort,
}: {
  field: CatalogSort;
  label: string;
  sort: CatalogSort;
  order: CatalogOrder;
  onSort: (field: CatalogSort) => void;
}) {
  const active = sort === field;
  return (
    <Table.Th
      onClick={() => onSort(field)}
      style={{ cursor: "pointer", userSelect: "none" }}
    >
      {label}
      {active ? (order === "asc" ? " ▲" : " ▼") : ""}
    </Table.Th>
  );
}

export function StatusBadge({ status }: { status: string }) {
  const { t } = useTranslation();
  if (status === "published") {
    return (
      <Badge size="sm" color="green" variant="light">
        {t("common.publishedTitle")}
      </Badge>
    );
  }
  if (status === "archived") {
    return (
      <Badge size="sm" color="gray" variant="light">
        {t("common.archivedTitle")}
      </Badge>
    );
  }
  return (
    <Badge size="sm" color="gray" variant="light">
      {t("common.draftTitle")}
    </Badge>
  );
}

export function VisibilityBadge({ visibility }: { visibility: string }) {
  const { t } = useTranslation();
  return (
    <Badge size="sm" variant="outline">
      {visibility === "shared" ? t("common.commonVisibility") : t("common.personal")}
    </Badge>
  );
}

export function PublishSwitch({
  published,
  disabled = false,
  busy = false,
  onChange,
}: {
  published: boolean;
  disabled?: boolean;
  busy?: boolean;
  onChange: () => void;
}) {
  const { t } = useTranslation();
  return (
    <Box
      onClick={(event) => event.stopPropagation()}
      onMouseDown={(event) => event.stopPropagation()}
      style={{ display: "inline-flex" }}
    >
      <Switch
        size="xs"
        checked={published}
        disabled={disabled || busy}
        onChange={onChange}
        label={published ? t("common.publishedTitle") : t("common.draftTitle")}
      />
    </Box>
  );
}
