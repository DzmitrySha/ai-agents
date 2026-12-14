import { Anchor, Breadcrumbs, Text } from "@mantine/core";
import { Link } from "react-router-dom";

export type PageCrumb = { label: string; to?: string };

/** Единые хлебные крошки для страниц редактирования. */
export function PageBreadcrumbs({ items }: { items: PageCrumb[] }) {
  return (
    <Breadcrumbs separator="→" fz="sm">
      {items.map((item, index) =>
        item.to ? (
          <Anchor key={`${item.label}-${index}`} component={Link} to={item.to}>
            {item.label}
          </Anchor>
        ) : (
          <Text key={`${item.label}-${index}`}>{item.label}</Text>
        ),
      )}
    </Breadcrumbs>
  );
}
