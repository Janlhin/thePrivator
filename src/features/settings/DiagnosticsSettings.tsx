import { useCallback, useEffect, useRef, useState } from "react";

import { t } from "../../i18n";
import { getSidecarHealth, lookupDiagnosticDetail, normalizeSidecarError } from "../../sidecar/client";
import type { DiagnosticLookupResult, SidecarHealthSnapshot } from "../../sidecar/types";
import styles from "./SettingsPage.module.css";

/**
 * Health and the diagnostic-reference lookup.
 *
 * Errors in this app carry an opaque reference instead of a message full of
 * paths and command lines. This is where that reference is exchanged for the
 * detail behind it -- which is the whole reason the redaction is affordable:
 * the information is not destroyed, only kept out of the UI until asked for.
 */
export function DiagnosticsSettings() {
  const [health, setHealth] = useState<SidecarHealthSnapshot | null>(null);
  const [healthError, setHealthError] = useState<string | null>(null);
  const [reference, setReference] = useState("");
  const [lookup, setLookup] = useState<DiagnosticLookupResult | null>(null);
  const [lookupError, setLookupError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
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
    try {
      setHealth(await getSidecarHealth());
      setHealthError(null);
    } catch (caught) {
      setHealthError(normalizeSidecarError(caught).message);
    }
  }, []);

  useEffect(() => {
    // Mount loads sidecar health; the only other trigger is the refresh button,
    // which calls refresh directly. The effect is the external-system read.
    // oxlint-disable-next-line react/set-state-in-effect
    void refresh();
  }, [refresh]);

  const look = useCallback(() => {
    const trimmed = reference.trim();
    if (trimmed.length === 0 || busy) {
      return;
    }
    const sequence = ++sequenceRef.current;
    setBusy(true);
    setLookupError(null);
    void (async () => {
      try {
        const result = await lookupDiagnosticDetail(trimmed);
        if (!mountedRef.current || sequenceRef.current !== sequence) return;
        setLookup(result);
      } catch (caught) {
        if (!mountedRef.current || sequenceRef.current !== sequence) return;
        setLookup(null);
        setLookupError(normalizeSidecarError(caught).message);
      } finally {
        if (mountedRef.current && sequenceRef.current === sequence) setBusy(false);
      }
    })();
  }, [busy, reference]);

  return (
    <div className={styles.page}>
      <header className={styles.header}>
        <h1>{t("Diagnostics")}</h1>
        <p className={styles.lede}>
          {t(
            "When something fails, ThePrivator shows a short reference instead of the full detail. Paste one here to see what was recorded.",
          )}
        </p>
      </header>

      <section className={styles.card} aria-labelledby="health-heading">
        <h2 id="health-heading">{t("Sidecar")}</h2>

        {healthError !== null ? (
          <p className={styles.error} role="alert">
            {healthError}
          </p>
        ) : (
          <dl className={styles.facts}>
            <div>
              <dt>{t("Status")}</dt>
              <dd>{health?.health.status ?? t("Checking…")}</dd>
            </div>
            <div>
              <dt>{t("Version")}</dt>
              <dd>{health?.health.product.version ?? "—"}</dd>
            </div>
            <div>
              <dt>{t("Protocol")}</dt>
              <dd>{health?.protocolVersion ?? "—"}</dd>
            </div>
            <div>
              <dt>{t("Round trip")}</dt>
              <dd>{health === null ? "—" : `${Math.round(health.bridgeDurationMs)} ms`}</dd>
            </div>
          </dl>
        )}

        <div className={styles.actions}>
          <button type="button" className={styles.secondary} onClick={() => void refresh()}>
            {t("Check again")}
          </button>
        </div>
      </section>

      <section className={styles.card} aria-labelledby="lookup-heading">
        <h2 id="lookup-heading">{t("Look up a reference")}</h2>

        <div className={styles.inline}>
          <label className={styles.field}>
            <span>{t("Diagnostic reference")}</span>
            <input
              type="text"
              value={reference}
              disabled={busy}
              placeholder="sidecar-0a1b2c3d4e5f"
              onChange={(event) => setReference(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === "Enter" && !busy) {
                  event.preventDefault();
                  look();
                }
              }}
            />
          </label>
          <button
            type="button"
            className={styles.primary}
            disabled={busy || reference.trim().length === 0}
            onClick={look}
          >
            {busy ? t("Looking up…") : t("Look up")}
          </button>
        </div>

        {lookupError !== null ? (
          <p className={styles.error} role="alert">
            {lookupError}
          </p>
        ) : null}

        {lookup !== null ? (
          lookup.entries.length === 0 ? (
            <p className={styles.hint}>{t("Nothing was recorded under that reference.")}</p>
          ) : (
            <ul className={styles.list} aria-label={t("Diagnostic entries")}>
              {lookup.entries.map((entry, index) => (
                <li key={`${entry.detailRef}-${index}`}>
                  <strong>{entry.errorCode}</strong>
                  <span className={styles.hint}>
                    {entry.method ?? t("no method")} · {entry.event} · {entry.status}
                  </span>
                  <span className={styles.mono}>{entry.ts}</span>
                </li>
              ))}
            </ul>
          )
        ) : null}
      </section>
    </div>
  );
}
