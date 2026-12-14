import { useEffect, useState } from "react";
import {
  Alert,
  Button,
  Group,
  Modal,
  Stack,
  Switch,
  Text,
  Title,
} from "@mantine/core";
import { useTranslation } from "react-i18next";

interface Props {
  opened: boolean;
  title: string;
  allowSecrets: boolean;
  busy: boolean;
  error: string | null;
  onClose: () => void;
  onConfirm: (includeSecrets: boolean) => void;
}

export function EntityExportModal({
  opened,
  title,
  allowSecrets,
  busy,
  error,
  onClose,
  onConfirm,
}: Props) {
  const { t } = useTranslation();
  const [includeSecrets, setIncludeSecrets] = useState(false);

  useEffect(() => {
    if (opened) setIncludeSecrets(false);
  }, [opened]);

  return (
    <Modal opened={opened} onClose={onClose} title={<Title order={4}>{title}</Title>} size="md">
      <Stack gap="sm">
        {allowSecrets ? (
          <>
            <Switch
              checked={includeSecrets}
              onChange={(event) => setIncludeSecrets(event.currentTarget.checked)}
              label={t("common.exportSecrets")}
              description={t("common.exportSecretsHint")}
            />
            <Text size="xs" c="dimmed">
              {t("common.exportSecretsWarning")}
            </Text>
          </>
        ) : null}
        {error ? (
          <Alert color="red" title={t("common.error")}>
            {error}
          </Alert>
        ) : null}
        <Group justify="flex-end">
          <Button variant="default" onClick={onClose}>
            {t("common.cancel")}
          </Button>
          <Button onClick={() => onConfirm(includeSecrets)} loading={busy}>
            {t("common.download")}
          </Button>
        </Group>
      </Stack>
    </Modal>
  );
}
