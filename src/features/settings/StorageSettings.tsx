import { useCallback, useEffect, useRef, useState } from "react";
import { t } from "../../i18n";
import { getStorageUsage, normalizeSidecarError, type StorageUsage } from "../../sidecar/client";
import styles from "./SettingsPage.module.css";
export function formatBytes(bytes: number) {
  if (bytes < 1024) return `${bytes} B`;
  const i = Math.min(3, Math.floor(Math.log(bytes) / Math.log(1024)));
  return `${(bytes / 1024 ** i).toFixed(1)} ${["B", "KiB", "MiB", "GiB"][i]}`;
}
export function StorageSettings() {
  const [usage, setUsage] = useState<StorageUsage | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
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
    setBusy(true);
    setError("");
    try {
      const snapshot = await getStorageUsage();
      if (!mountedRef.current || sequenceRef.current !== sequence) return;
      setUsage(snapshot);
    } catch (e) {
      if (mountedRef.current && sequenceRef.current === sequence) {
        setError(normalizeSidecarError(e).message);
      }
    } finally {
      if (mountedRef.current && sequenceRef.current === sequence) setBusy(false);
    }
  }, []);

  useEffect(() => {
    // Mount reads storage usage from the sidecar; no user event can trigger this
    // initial load, so the effect stays as the external-system synchronization.
    // oxlint-disable-next-line react/set-state-in-effect
    void refresh();
  }, [refresh]);
  return (
    <div className={styles.page}>
      <h1>{t("Disk usage")}</h1>
      <p>
        {t(
          "Allocated space in ThePrivator’s data folder, including browser caches and trash. External exports, synchronization copies and the application installation are not included.",
        )}
      </p>
      {error ? <p role="alert">{error}</p> : null}
      {usage ? (
        <section className={styles.card}>
          <h2>{t("{total} total", { total: formatBytes(usage.bytes) })}</h2>
          <dl>
            <dt>{t("Profiles, browser data and trash")}</dt>
            <dd>{formatBytes(usage.groups.profiles)}</dd>
            <dt>{t("Encrypted vault snapshots")}</dt>
            <dd>{formatBytes(usage.groups.vault)}</dd>
            <dt>{t("Settings, logs and other app data")}</dt>
            <dd>{formatBytes(usage.groups.other)}</dd>
          </dl>
          {usage.incomplete ? <p>{t("Some files could not be measured. This total is incomplete.")}</p> : null}
        </section>
      ) : null}
      <button className={styles.secondary} disabled={busy} onClick={() => void refresh()}>
        {busy ? t("Measuring…") : t("Refresh")}
      </button>
    </div>
  );
}
