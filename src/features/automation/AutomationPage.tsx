import { useCallback, useEffect, useRef, useState } from "react";

import {
  copyAutomationApiToken,
  getAutomationApiStatus,
  normalizeSidecarError,
  startAutomationApi,
  stopAutomationApi,
} from "../../sidecar/client";
import type { AutomationApiStatusResult } from "../../sidecar/types";
import { writeToClipboard } from "../../clipboard";
import { t } from "../../i18n";
import styles from "./AutomationPage.module.css";

/**
 * The local automation endpoint.
 *
 * The access token is the whole security model of this feature, so it is never
 * rendered -- not in a field, not in a tooltip, not in an error message. The
 * only way it leaves this component is into the clipboard, and even the failure
 * path is careful: a clipboard error can quote what it was asked to write, so
 * the message from it is replaced rather than shown.
 */
export function AutomationPage() {
  const [status, setStatus] = useState<AutomationApiStatusResult | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [copyNote, setCopyNote] = useState<string | null>(null);
  const sequenceRef = useRef(0);
  const mountedRef = useRef(true);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      sequenceRef.current += 1;
    };
  }, []);

  const refresh = useCallback(async () => {
    const sequence = ++sequenceRef.current;
    try {
      const snapshot = await getAutomationApiStatus();
      if (!mountedRef.current || sequenceRef.current !== sequence) return;
      setStatus(snapshot);
      setError(null);
    } catch (caught) {
      if (mountedRef.current && sequenceRef.current === sequence) {
        setError(normalizeSidecarError(caught).message);
      }
    }
  }, []);

  useEffect(() => {
    // Mount loads the automation endpoint status from the sidecar; later
    // refreshes come from user actions. The effect is the initial external read.
    // oxlint-disable-next-line react/set-state-in-effect
    void refresh();
  }, [refresh]);

  const act = useCallback((label: string, work: () => Promise<AutomationApiStatusResult>) => {
    const sequence = ++sequenceRef.current;
    setBusy(label);
    setError(null);
    setCopyNote(null);
    void (async () => {
      try {
        const snapshot = await work();
        if (!mountedRef.current || sequenceRef.current !== sequence) return;
        setStatus(snapshot);
      } catch (caught) {
        if (mountedRef.current && sequenceRef.current === sequence) {
          setError(normalizeSidecarError(caught).message);
        }
      } finally {
        if (mountedRef.current && sequenceRef.current === sequence) setBusy(null);
      }
    })();
  }, []);

  const copyToken = useCallback(() => {
    setBusy("copying");
    setError(null);
    setCopyNote(null);
    void (async () => {
      try {
        const token = await copyAutomationApiToken();
        const copied = await writeToClipboard(token);
        setCopyNote(
          copied
            ? t("The access token is on the clipboard. Paste it into your script now.")
            : t("The clipboard is unavailable in this window."),
        );
      } catch {
        // The message is replaced rather than forwarded: a clipboard failure can
        // quote the value it was asked to write, and that value is the token.
        setError(t("The access token could not be copied."));
      } finally {
        setBusy(null);
      }
    })();
  }, []);

  const running = status?.running ?? false;
  const url = status?.api?.url ?? null;

  return (
    <div className={styles.page}>
      <header className={styles.header}>
        <h1>{t("Automation")}</h1>
        <p className={styles.lede}>
          {t(
            "A small HTTP endpoint on this machine that lets Selenium, Playwright or Puppeteer drive your profiles. It listens on loopback only and requires an access token.",
          )}
        </p>
      </header>

      {error !== null ? (
        <p className={styles.error} role="alert">
          {error}
        </p>
      ) : null}

      {/* Both labels are load-bearing: the packaged UI smoke test addresses this
          section and this list by name, so renaming either is a contract change
          rather than a cosmetic one. */}
      <section className={styles.card} aria-label={t("Automation endpoint")}>
        <dl className={styles.facts} aria-label={t("Automation endpoint status")}>
          <div>
            <dt>{t("State")}</dt>
            <dd>{status === null ? t("Not checked") : running ? t("Running") : t("Stopped")}</dd>
          </div>
          <div>
            <dt>{t("Address")}</dt>
            <dd className={styles.mono}>{url ?? t("Available once running")}</dd>
          </div>
          <div>
            <dt>{t("Reachable from")}</dt>
            <dd>{status?.api?.scope ?? t("This machine only")}</dd>
          </div>
          <div>
            <dt>{t("Started")}</dt>
            <dd>{formatMoment(status?.process?.startedAt ?? null)}</dd>
          </div>
        </dl>

        {status?.lastError != null ? (
          <p className={styles.warning} role="status">
            {status.lastError.message}
          </p>
        ) : null}

        <div className={styles.actions} aria-label={t("Automation endpoint actions")}>
          {running ? (
            <button
              type="button"
              className={styles.secondary}
              disabled={busy !== null}
              onClick={() => act("stopping", stopAutomationApi)}
            >
              {busy === "stopping" ? t("Stopping…") : t("Stop")}
            </button>
          ) : (
            <button
              type="button"
              className={styles.primary}
              disabled={busy !== null}
              onClick={() => act("starting", startAutomationApi)}
            >
              {busy === "starting" ? t("Starting…") : t("Start")}
            </button>
          )}

          <button
            type="button"
            className={styles.secondary}
            disabled={busy !== null || !running || !(status?.copyAvailable ?? false)}
            onClick={copyToken}
          >
            {busy === "copying" ? t("Copying…") : t("Copy access token")}
          </button>

          <button
            type="button"
            className={styles.secondary}
            disabled={busy !== null}
            onClick={() => act("refreshing", getAutomationApiStatus)}
          >
            {t("Refresh")}
          </button>
        </div>

        {copyNote !== null ? (
          <p className={styles.note} role="status">
            {copyNote}
          </p>
        ) : null}

        <p className={styles.hint}>
          {t("The token is never shown on screen. Copying it puts it on the clipboard and nowhere else.")}
        </p>
      </section>
    </div>
  );
}

function formatMoment(value: string | null): string {
  if (value === null) {
    return t("Not running");
  }
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime()) ? t("Unknown") : parsed.toLocaleString();
}
