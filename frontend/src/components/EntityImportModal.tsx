import { useEffect, useRef, useState } from "react";
import {
  Alert,
  Button,
  Group,
  Modal,
  Stack,
  Text,
  Textarea,
  Title,
} from "@mantine/core";
import { useTranslation } from "react-i18next";

interface Props {
  opened: boolean;
  title: string;
  hint: string;
  busy: boolean;
  error: string | null;
  onClose: () => void;
  onSubmit: (data: unknown) => void;
}

/** Paste or pick a per-entity JSON export and submit the parsed object. */
export function EntityImportModal({
  opened,
  title,
  hint,
  busy,
  error,
  onClose,
  onSubmit,
}: Props) {
  const { t } = useTranslation();
  const [text, setText] = useState("");
  const [parseError, setParseError] = useState<string | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (opened) {
      setText("");
      setParseError(null);
    }
  }, [opened]);

  const submit = () => {
    try {
      const parsed = JSON.parse(text);
      setParseError(null);
      onSubmit(parsed);
    } catch {
      setParseError(t("common.importInvalidJson"));
    }
  };

  return (
    <Modal opened={opened} onClose={onClose} title={<Title order={4}>{title}</Title>} size="xl">
      <Stack gap="sm">
        <Text size="sm" c="dimmed">
          {hint}
        </Text>
        {error ? (
          <Alert color="red" title={t("common.error")}>
            {error}
          </Alert>
        ) : null}
        {parseError ? (
          <Alert color="red" title={t("common.importInvalidJson")}>
            {parseError}
          </Alert>
        ) : null}
        <Group gap="sm">
          <Button variant="light" onClick={() => fileRef.current?.click()}>
            {t("common.pickFile")}
          </Button>
          <input
            ref={fileRef}
            type="file"
            accept=".json,application/json"
            hidden
            onChange={(event) => {
              const file = event.currentTarget.files?.[0];
              if (!file) return;
              void file.text().then((value) => {
                setText(value);
                setParseError(null);
              });
            }}
          />
        </Group>
        <Textarea
          value={text}
          onChange={(event) => setText(event.currentTarget.value)}
          minRows={16}
          autosize
          maxRows={28}
          styles={{ input: { fontFamily: "monospace", fontSize: 12 } }}
          aria-label={title}
        />
        <Group justify="flex-end">
          <Button variant="default" onClick={onClose}>
            {t("common.cancel")}
          </Button>
          <Button onClick={submit} loading={busy} disabled={!text.trim()}>
            {t("common.import")}
          </Button>
        </Group>
      </Stack>
    </Modal>
  );
}
