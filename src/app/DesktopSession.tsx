import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import {
  getMachineInfo,
  getPreferences,
  vaultOperation,
  normalizeSidecarError,
  type MachineInfo,
  type VaultStatus,
  type Preferences,
  saveInterfacePreferences,
} from "../sidecar/client";
import { useDocumentLanguage, useT } from "../i18n";
import { subscribeToSidecarEvent } from "../sidecarEvents";
import styles from "../features/settings/SettingsPage.module.css";

const PreferencesContext = createContext<{
  preferences: Preferences;
  save: (patch: Pick<Preferences, "tableLayout" | "sidebarCollapsed">) => void;
} | null>(null);
export const usePreferences = () => useContext(PreferencesContext);
const MachineContext = createContext<MachineInfo | null>(null);
export const useMachineInfo = () => useContext(MachineContext);
export const VAULT_CHANGED = "theprivator-vault-changed";
export function notifyVaultChanged() {
  window.dispatchEvent(new Event(VAULT_CHANGED));
}
export function applyTheme(theme: "system" | "light" | "dark") {
  if (theme === "system") document.documentElement.removeAttribute("data-theme");
  else document.documentElement.setAttribute("data-theme", theme);
}

export function DesktopSession({ children }: { children: ReactNode }) {
  const t = useT();
  useDocumentLanguage();
  const [preferences, setPreferences] = useState<Preferences>({ theme: "system" });
  const [vault, setVault] = useState<VaultStatus | null>(null);
  const [machine, setMachine] = useState<MachineInfo | null>(null);
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  // Bootstrap, vault-changed and unlock can all be in flight together. Only the
  // latest request may land, so a slow bootstrap cannot unlock the screen after
  // the user locked it.
  const sequenceRef = useRef(0);
  const mountedRef = useRef(true);
  const refresh = useCallback(async () => {
    const sequence = ++sequenceRef.current;
    try {
      const [preferences, status] = await Promise.all([getPreferences(), vaultOperation("status")]);
      if (!mountedRef.current || sequenceRef.current !== sequence) {
        return;
      }
      applyTheme(preferences.theme);
      setPreferences(preferences);
      setVault(status);
    } catch (caught) {
      if (mountedRef.current && sequenceRef.current === sequence) {
        setError(normalizeSidecarError(caught).message);
      }
    }
  }, []);
  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      sequenceRef.current += 1;
    };
  }, []);
  useEffect(() => {
    // Session bootstrap: the effect loads preferences/vault state and machine
    // info, then subscribes to the window vault-changed event and the sidecar
    // vault-close-failed event. These are external-system bindings with no
    // triggering user event, so the effect stays.
    // oxlint-disable-next-line react/set-state-in-effect
    void refresh();
    void getMachineInfo()
      .then((info) => {
        if (mountedRef.current) setMachine(info);
      })
      .catch(() => {});
    const changed = () => {
      void refresh();
    };
    window.addEventListener(VAULT_CHANGED, changed);
    const off = subscribeToSidecarEvent("theprivator://vault-close-failed", () => {
      setError(t("The vault could not be locked. The app remains open. Check free space and retry locking."));
      void refresh();
    });
    return () => {
      window.removeEventListener(VAULT_CHANGED, changed);
      off();
    };
  }, [refresh, t]);
  const save = useCallback((patch: Pick<Preferences, "tableLayout" | "sidebarCollapsed">) => {
    setPreferences((current) => ({ ...current, ...patch }));
    void saveInterfacePreferences(patch).catch((caught) => setError(normalizeSidecarError(caught).message));
  }, []);
  if (vault && !vault.locked)
    return (
      <PreferencesContext.Provider value={{ preferences, save }}>
        <MachineContext.Provider value={machine}>
          {error ? (
            <p role="alert">
              {error} <button onClick={() => setError("")}>{t("Dismiss")}</button>
            </p>
          ) : null}
          {children}
        </MachineContext.Provider>
      </PreferencesContext.Provider>
    );
  return (
    <main className={styles.page} style={{ maxWidth: 480, margin: "12vh auto" }}>
      <h1>{vault ? t("Unlock ThePrivator") : t("Opening ThePrivator…")}</h1>
      {error ? (
        <p role="alert" className={styles.error}>
          {error}
        </p>
      ) : null}
      {vault?.recoveryRequired ? (
        <p>
          {t(
            "The previous session did not finish locking. Enter your password to recover its latest data, then lock again to protect it.",
          )}
        </p>
      ) : null}
      {vault ? (
        <form
          onSubmit={(event) => {
            event.preventDefault();
            setBusy(true);
            setError("");
            const value = password;
            setPassword("");
            const sequence = ++sequenceRef.current;
            void vaultOperation("unlock", value)
              .then((status) => {
                if (mountedRef.current && sequenceRef.current === sequence) {
                  setVault(status);
                }
              })
              .catch((caught) => {
                if (mountedRef.current && sequenceRef.current === sequence) {
                  setError(normalizeSidecarError(caught).message);
                }
              })
              .finally(() => {
                if (mountedRef.current && sequenceRef.current === sequence) {
                  setBusy(false);
                }
              });
          }}
        >
          <label>
            {t("PIN or password")}{" "}
            <input
              autoFocus
              type="password"
              autoComplete="current-password"
              value={password}
              onChange={(event) => setPassword(event.target.value)}
              disabled={busy}
            />
          </label>
          <button className={styles.primary} disabled={busy || !password}>
            {busy ? t("Unlocking…") : t("Unlock")}
          </button>
        </form>
      ) : error ? (
        <button
          onClick={() => {
            setError("");
            void refresh();
          }}
        >
          {t("Retry")}
        </button>
      ) : null}
    </main>
  );
}
