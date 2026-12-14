import { useEffect, useMemo, useRef, useState, type PointerEvent as ReactPointerEvent } from "react";
import {
  ActionIcon,
  Alert,
  Badge,
  Box,
  Button,
  Drawer,
  Group,
  Loader,
  Menu,
  ScrollArea,
  Stack,
  Text,
  Textarea,
  Tooltip,
} from "@mantine/core";
import { useTranslation } from "react-i18next";
import { notifySuccess } from "../notify";
import { apiFetch, jsonBody } from "../api";
import { NO_AUTOFILL } from "../formAttrs";
import { type AssistMode, useAssist } from "../assist";
import { CheckIcon, ChevronDownIcon, SendIcon, TrashIcon } from "./icons";

interface ChatMessage {
  role: "user" | "assistant";
  content: string;
  warnings?: string[];
  fields?: Record<string, unknown> | null;
}

interface ChatResponse {
  answer: string;
  fields: Record<string, unknown> | null;
  warnings: string[];
}

const MODE_VALUES: AssistMode[] = ["form", "advice", "review", "test"];

export function AssistPanel() {
  const { t } = useTranslation();
  const {
    form,
    opened,
    setOpened,
    draftMessage,
    setDraftMessage,
    preferredMode,
    setPreferredMode,
  } = useAssist();
  const [mode, setMode] = useState<AssistMode>("advice");
  const [message, setMessage] = useState("");
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [width, setWidth] = useState(460);
  const viewportRef = useRef<HTMLDivElement>(null);
  const savedScrollRef = useRef<number | null>(null);
  const nearBottomRef = useRef(true);

  useEffect(() => {
    if (!opened) {
      return;
    }
    if (draftMessage) {
      setMessage(draftMessage);
      setDraftMessage("");
    }
    if (preferredMode) {
      setMode(preferredMode);
      setPreferredMode(null);
    }
  }, [opened, draftMessage, preferredMode, setDraftMessage, setPreferredMode]);

  const target = form?.target ?? "general";
  const canFill = mode === "form" && form !== null;

  const modes = useMemo(
    () =>
      MODE_VALUES.map((value) => ({
        value,
        label: t(`assist.modes.${value}.label`),
        hint: t(`assist.modes.${value}.hint`),
      })),
    [t],
  );

  const closePanel = () => {
    const viewport = viewportRef.current;
    savedScrollRef.current = viewport ? viewport.scrollTop : null;
    setOpened(false);
    setMessage("");
  };

  const scrollToBottom = () => {
    const viewport = viewportRef.current;
    if (!viewport) return;
    viewport.scrollTop = viewport.scrollHeight;
    nearBottomRef.current = true;
  };

  useEffect(() => {
    if (!opened) return;
    let inner = 0;
    const frame = requestAnimationFrame(() => {
      inner = requestAnimationFrame(() => {
        const viewport = viewportRef.current;
        if (!viewport) return;
        viewport.scrollTop = savedScrollRef.current ?? viewport.scrollHeight;
        nearBottomRef.current =
          viewport.scrollHeight - viewport.scrollTop - viewport.clientHeight < 40;
      });
    });
    return () => {
      cancelAnimationFrame(frame);
      if (inner) cancelAnimationFrame(inner);
    };
  }, [opened]);

  useEffect(() => {
    if (!opened) return;
    if (nearBottomRef.current || savedScrollRef.current === null) {
      scrollToBottom();
    }
  }, [messages.length, opened]);

  useEffect(() => {
    const clampWidth = () =>
      setWidth((current) =>
        Math.min(Math.max(current, 460), Math.max(460, Math.floor(window.innerWidth / 2))),
      );
    clampWidth();
    window.addEventListener("resize", clampWidth);
    return () => window.removeEventListener("resize", clampWidth);
  }, []);

  const startResize = (event: ReactPointerEvent<HTMLDivElement>) => {
    event.preventDefault();
    const startX = event.clientX;
    const startWidth = width;
    const maxWidth = () => Math.max(460, Math.floor(window.innerWidth / 2));
    const move = (moveEvent: PointerEvent) => {
      setWidth(
        Math.min(Math.max(460, startWidth + startX - moveEvent.clientX), maxWidth()),
      );
    };
    const stop = () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", stop);
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", stop);
  };

  const clearHistory = () => {
    setMessages([]);
    setError(null);
  };

  const send = async () => {
    const text = message.trim();
    if (!text || busy) {
      return;
    }
    setBusy(true);
    setError(null);
    const history = messages.slice(-8).map((item) => ({
      role: item.role,
      content: item.content,
    }));
    setMessages((prev) => [...prev, { role: "user", content: text }]);
    setMessage("");
    requestAnimationFrame(scrollToBottom);
    try {
      const response = await apiFetch<ChatResponse>("/v1/assist/chat", {
        method: "POST",
        body: jsonBody({
          mode,
          target,
          message: text,
          current: form?.current ?? {},
          history,
        }),
      });
      setMessages((prev) => [
        ...prev,
        {
          role: "assistant",
          content: response.answer,
          warnings: response.warnings,
          fields: response.fields,
        },
      ]);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  const applyFields = (fields: Record<string, unknown>) => {
    if (form === null) {
      return;
    }
    const rest = { ...fields };
    const rawSearch = rest.page_search;
    delete rest.page_search;
    let searchApplied = false;
    if (typeof rawSearch === "string" && rawSearch.trim() && form.applyPageSearch) {
      const err = form.applyPageSearch(rawSearch.trim());
      if (err) {
        setError(err);
        return;
      }
      searchApplied = true;
    }
    if (Object.keys(rest).length === 0) {
      notifySuccess(
        searchApplied ? t("assist.pageSearchApplied") : t("assist.appliedNotice"),
      );
      return;
    }
    const problem = form.apply(rest);
    if (problem) {
      if (searchApplied) {
        setError(t("assist.unexpectedFields"));
        return;
      }
      setError(problem);
      return;
    }
    notifySuccess(
      searchApplied ? t("assist.pageSearchAndFieldsApplied") : t("assist.appliedNotice"),
    );
  };

  const targetLabel = t(`assist.targets.${target}`, { defaultValue: target });

  return (
    <>
      <Tooltip label={t("assist.title")} position="left">
        <ActionIcon
          size="xl"
          radius="xl"
          variant="filled"
          aria-label={t("assist.ariaLabel")}
          onClick={() => setOpened(true)}
          style={{ position: "fixed", right: 24, bottom: 24, zIndex: 200 }}
        >
          AI
        </ActionIcon>
      </Tooltip>

      <Drawer
        opened={opened}
        onClose={closePanel}
        position="right"
        size={width}
        title={t("assist.title")}
        padding="md"
        styles={{
          content: { height: "100dvh" },
          body: {
            height: "calc(100dvh - 60px)",
            display: "flex",
            flexDirection: "column",
            position: "relative",
          },
        }}
      >
        <Box
          onPointerDown={startResize}
          style={{
            position: "absolute",
            left: 0,
            top: 0,
            bottom: 0,
            width: 6,
            cursor: "col-resize",
            zIndex: 10,
          }}
        />
        <Stack gap="sm" h="100%" style={{ minHeight: 0 }}>
          <Text size="xs" c="dimmed">
            {t("assist.modelHint", { target: targetLabel })}
          </Text>

          {error ? (
            <Alert color="red" variant="light" withCloseButton onClose={() => setError(null)}>
              {error}
            </Alert>
          ) : null}

          <ScrollArea
            viewportRef={viewportRef}
            style={{ flex: 1, minHeight: 0 }}
            offsetScrollbars
            onScrollPositionChange={({ y }) => {
              const viewport = viewportRef.current;
              if (!viewport) return;
              savedScrollRef.current = y;
              nearBottomRef.current =
                viewport.scrollHeight - y - viewport.clientHeight < 40;
            }}
          >
            <Stack gap="xs">
              {messages.length === 0 ? (
                <Text size="sm" c="dimmed">
                  {t("assist.emptyHint")}
                </Text>
              ) : null}
              {messages.map((item, index) => (
                <Box
                  key={`${item.role}-${index}`}
                  p="xs"
                  style={{
                    borderRadius: 8,
                    background:
                      item.role === "user"
                        ? "var(--mantine-color-default-hover)"
                        : "var(--mantine-color-body)",
                    border: "1px solid var(--mantine-color-default-border)",
                  }}
                >
                  <Text size="xs" c="dimmed" mb={4}>
                    {item.role === "user" ? t("assist.you") : t("assist.assistant")}
                  </Text>
                  <Text size="sm" style={{ whiteSpace: "pre-wrap" }}>
                    {item.content}
                  </Text>
                  {item.warnings?.length ? (
                    <Stack gap={2} mt={6}>
                      {item.warnings.map((warning) => (
                        <Text key={warning} size="xs" c="orange">
                          • {warning}
                        </Text>
                      ))}
                    </Stack>
                  ) : null}
                  {item.fields && Object.keys(item.fields).length > 0 ? (
                    <Group gap="xs" mt={6}>
                      <Badge size="xs" variant="light">
                        {t("assist.fieldsCount", { count: Object.keys(item.fields).length })}
                      </Badge>
                      <Button
                        size="compact-xs"
                        variant="light"
                        onClick={() => applyFields(item.fields as Record<string, unknown>)}
                        disabled={form === null}
                      >
                        {t("assist.applyToForm")}
                      </Button>
                    </Group>
                  ) : null}
                </Box>
              ))}
              {busy ? (
                <Group gap="xs">
                  <Loader size="xs" />
                  <Text size="xs" c="dimmed">
                    {t("assist.thinking")}
                  </Text>
                </Group>
              ) : null}
            </Stack>
          </ScrollArea>

          <Box
            style={{
              border: "1px solid var(--mantine-color-default-border)",
              borderRadius: 12,
              padding: 8,
              background: "var(--mantine-color-body)",
            }}
          >
            <Textarea
              {...NO_AUTOFILL}
              variant="unstyled"
              placeholder={canFill ? t("assist.placeholderForm") : t("assist.placeholderAsk")}
              value={message}
              onChange={(event) => setMessage(event.currentTarget.value)}
              autosize
              minRows={1}
              maxRows={6}
              onKeyDown={(event) => {
                if (event.key === "Enter" && !event.shiftKey) {
                  event.preventDefault();
                  void send();
                }
              }}
            />
            <Group justify="space-between" align="center" mt={4} gap="xs">
              <Menu position="top-start" withArrow shadow="md" width={270}>
                <Menu.Target>
                  <Button
                    size="compact-xs"
                    variant="light"
                    rightSection={<ChevronDownIcon />}
                    title={t("assist.mode")}
                  >
                    {modes.find((item) => item.value === mode)?.label}
                  </Button>
                </Menu.Target>
                <Menu.Dropdown>
                  {modes.map((item) => (
                    <Menu.Item
                      key={item.value}
                      onClick={() => setMode(item.value)}
                      rightSection={
                        mode === item.value ? (
                          <CheckIcon />
                        ) : (
                          <Box style={{ width: 18 }} />
                        )
                      }
                    >
                      <Text size="sm">{item.label}</Text>
                      <Text size="xs" c="dimmed">
                        {item.hint}
                        {item.value === "form" && form === null
                          ? ` ${t("assist.formRequired")}`
                          : ""}
                      </Text>
                    </Menu.Item>
                  ))}
                </Menu.Dropdown>
              </Menu>
              <Group gap={4} wrap="nowrap">
                <Tooltip label={t("assist.clearHistory")}>
                  <ActionIcon
                    variant="subtle"
                    aria-label={t("assist.clearHistory")}
                    onClick={clearHistory}
                    disabled={messages.length === 0 || busy}
                  >
                    <TrashIcon />
                  </ActionIcon>
                </Tooltip>
                <Tooltip label={t("assist.ask")}>
                  <ActionIcon
                    variant="filled"
                    aria-label={t("assist.ask")}
                    onClick={() => void send()}
                    loading={busy}
                    disabled={!message.trim()}
                  >
                    <SendIcon />
                  </ActionIcon>
                </Tooltip>
              </Group>
            </Group>
          </Box>
        </Stack>
      </Drawer>
    </>
  );
}
