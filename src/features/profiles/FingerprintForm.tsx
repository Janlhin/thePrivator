import { type ReactNode, useId, useLayoutEffect, useRef, useState } from "react";
import { t } from "../../i18n";
import { fetchRandomUserAgent, inferUserAgentOs } from "../../userAgentApi";

import {
  type IdentityDraftFieldDescriptor,
  type IdentityDraftState,
  getIdentitySurfaceControls,
  updateIdentityDraftField,
  updateIdentityDraftLabel,
  updateIdentityDraftSurfaceMode,
} from "../../identityControls";
import { fingerprintChannelAvailable } from "../../sidecar/engineCapabilities";
import type { EngineId, IdentityWarning, ProfileIdentity } from "../../sidecar/types";
import styles from "./FingerprintForm.module.css";
import { IdentityPresetPicker } from "./IdentityPresetPicker";

interface FingerprintFormProps {
  draft: IdentityDraftState;
  warnings: readonly IdentityWarning[];
  /** Internal OS-matched templates for fresh API choices; never listed directly. */
  presets?: readonly ProfileIdentity[] | undefined;
  /** Browser engine this profile runs under; absent reads back as Chromium. */
  engine?: EngineId | undefined;
  /** A curated preset request is in flight; preset selection is disabled until it lands. */
  applyingPreset?: boolean | undefined;
  onChange: (draft: IdentityDraftState) => void;
  onApplyPreset?: (presetId: string) => void;
}

/**
 * The fingerprint editor.
 *
 * Every control here is generated from the surface descriptors, so a new surface
 * appears as soon as the descriptor list grows -- previously adding one meant
 * edits in six places, and forgetting any of them shipped a surface the user
 * could not see or set.
 */
export function FingerprintForm({ draft, warnings, presets, engine, applyingPreset, onChange }: FingerprintFormProps) {
  const controls = getIdentitySurfaceControls(draft.identity);
  const fingerprintDisabled = !fingerprintChannelAvailable(engine);
  const labelId = useId();

  const warningsBySurface = new Map<string, IdentityWarning[]>();
  for (const warning of warnings) {
    const existing = warningsBySurface.get(warning.surface);
    if (existing === undefined) {
      warningsBySurface.set(warning.surface, [warning]);
    } else {
      existing.push(warning);
    }
  }

  return (
    <div className={styles.form}>
      {fingerprintDisabled ? (
        <p className={styles.warning} role="status">
          {t(
            "Firefox does not expose a channel for ThePrivator's fingerprint injection; identity surfaces stay on the real host values.",
          )}
        </p>
      ) : null}

      <IdentityPresetPicker
        draft={draft}
        presets={presets ?? []}
        disabled={fingerprintDisabled || applyingPreset === true}
        onChange={onChange}
      />

      <div className={styles.labelRow}>
        <label htmlFor={labelId}>{t("Identity label")}</label>
        <input
          id={labelId}
          type="text"
          value={draft.values.label}
          disabled={fingerprintDisabled}
          aria-invalid={draft.errors.label !== undefined}
          aria-describedby={draft.errors.label === undefined ? undefined : `${labelId}-error`}
          onChange={(event) => onChange(updateIdentityDraftLabel(draft, event.target.value))}
        />
        {draft.errors.label === undefined ? null : (
          <p className={styles.error} id={`${labelId}-error`} role="alert">
            {t(draft.errors.label)}
          </p>
        )}
      </div>

      {controls.map((control) => {
        const modeError = draft.errors[`${control.surface}.mode`];
        const surfaceWarnings = warningsBySurface.get(control.surface) ?? [];

        return (
          <section className={styles.surface} key={control.surface} aria-labelledby={`surface-${control.surface}`}>
            <div className={styles.surfaceHead}>
              <h3 id={`surface-${control.surface}`}>{t(control.label)}</h3>
              <label className={styles.modeSelect}>
                <span className={styles.srOnly}>{t("{label} mode", { label: t(control.label) })}</span>
                <select
                  value={control.mode}
                  disabled={fingerprintDisabled}
                  aria-invalid={modeError !== undefined}
                  onChange={(event) =>
                    onChange(updateIdentityDraftSurfaceMode(draft, control.surface, event.target.value))
                  }
                >
                  {control.options.map((option) => (
                    <option key={option.value} value={option.value}>
                      {t(option.label)}
                    </option>
                  ))}
                </select>
              </label>
            </div>

            <p className={styles.surfaceHint}>
              {t(control.options.find((option) => option.value === control.mode)?.description ?? "")}
            </p>

            {modeError === undefined ? null : (
              <p className={styles.error} role="alert">
                {t(modeError)}
              </p>
            )}

            {surfaceWarnings.map((warning) => (
              // Warnings come from the sidecar's cross-surface consistency check.
              // An inconsistent mask makes a profile more identifiable, not less,
              // so they belong beside the control that caused them.
              <p className={styles.warning} key={warning.code} role="status">
                {warning.message}
              </p>
            ))}

            {control.fields.length === 0 ? null : (
              <div className={styles.fields}>
                {control.fields.map((field) =>
                  field.path === "browser.userAgent" && control.mode === "custom" ? (
                    <UserAgentField
                      key={field.path}
                      field={field}
                      draft={draft}
                      disabled={fingerprintDisabled}
                      onChange={onChange}
                    />
                  ) : (
                    <Field
                      key={field.path}
                      field={field}
                      value={draft.values[field.path] ?? ""}
                      error={draft.errors[field.path]}
                      disabled={fingerprintDisabled}
                      onChange={(value) => onChange(updateIdentityDraftField(draft, field.path, value))}
                    />
                  ),
                )}
              </div>
            )}
          </section>
        );
      })}
    </div>
  );
}

function UserAgentField({
  field,
  draft,
  disabled,
  onChange,
}: Pick<FingerprintFormProps, "draft" | "onChange"> & {
  field: IdentityDraftFieldDescriptor;
  disabled?: boolean;
}) {
  const hintId = useId();
  const request = useRef<AbortController | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [failed, setFailed] = useState(false);
  const [lastDraft, setLastDraft] = useState(draft);
  // Any controlled draft replacement invalidates the snapshot, including edits
  // to unrelated fields, presets, and profile switches. Reset the fetch status
  // during render; the cleanup-only effect below aborts the queued request
  // before its completion can overwrite that edit.
  if (lastDraft !== draft) {
    setLastDraft(draft);
    setBusy(false);
    setMessage((current) => (current === t("Fetching from randomapi.dev…") ? "" : current));
  }
  useLayoutEffect(() => {
    return () => {
      request.current?.abort();
      request.current = null;
    };
  }, [draft]);
  const os = inferUserAgentOs(
    draft.identity.navigator.mode === "real" ? undefined : draft.values["navigator.platform"],
    draft.values["browser.userAgent"],
  );

  async function refresh() {
    if (request.current) return;
    const controller = new AbortController();
    request.current = controller;
    setBusy(true);
    setFailed(false);
    setMessage(t("Fetching from randomapi.dev…"));
    try {
      const userAgent = await fetchRandomUserAgent(os, controller.signal);
      if (request.current !== controller || controller.signal.aborted || draft.identity.browser.mode === "real") return;
      // Unlike the generic manual-edit helper, preserve every other draft field,
      // including label, preset metadata, invalid edits and client hints.
      const errors = { ...draft.errors };
      delete errors["browser.userAgent"];
      onChange({
        ...draft,
        identity: { ...draft.identity, browser: { ...draft.identity.browser, userAgent } },
        values: { ...draft.values, "browser.userAgent": userAgent },
        errors,
      });
      setMessage(t("User agent updated in draft. Review it, then Save to apply."));
    } catch {
      if (request.current !== controller || controller.signal.aborted) return;
      // Never render network errors or provider response text (possibly hostile).
      setFailed(true);
      setMessage(
        t(
          "Could not fetch a valid user agent from randomapi.dev. Draft unchanged. Check your connection or try again.",
        ),
      );
    } finally {
      if (request.current === controller) {
        request.current = null;
        setBusy(false);
      }
    }
  }

  return (
    <Field
      field={field}
      value={draft.values["browser.userAgent"] ?? ""}
      error={draft.errors["browser.userAgent"]}
      disabled={disabled}
      onChange={(value) => onChange(updateIdentityDraftField(draft, "browser.userAgent", value))}
      action={
        <button
          type="button"
          className={styles.refreshButton}
          disabled={busy || disabled}
          aria-describedby={hintId}
          onClick={() => void refresh()}
        >
          <span aria-hidden="true">↻</span> {t("Refresh")}
        </button>
      }
      footer={
        <>
          <p className={styles.hint} id={hintId}>
            {t(
              "randomapi.dev: direct app connection, not the profile proxy. Sends the OS filter ({os}), no profile cookies or configuration; the provider sees your connection IP. Chrome desktop only; explicit navigator.platform takes priority over the existing UA; unknown OS defaults to Linux.",
              { os },
            )}
          </p>
          <p className={styles.hint}>
            {t(
              "Only the UA changes. It may mismatch the Chromium version and other UA-CH fields; review consistency warnings before saving.",
            )}
          </p>
          <p className={failed ? styles.error : styles.hint} role={failed ? "alert" : "status"}>
            {message}
          </p>
        </>
      }
    />
  );
}

interface FieldProps {
  action?: ReactNode;
  footer?: ReactNode;
  field: IdentityDraftFieldDescriptor;
  value: string;
  error: string | undefined;
  disabled?: boolean | undefined;
  onChange: (value: string) => void;
}

const WEBRTC_POLICY_OPTIONS = [
  { value: "real", label: "Report the real addresses" },
  { value: "disableNonProxiedUdp", label: "Disable non-proxied UDP" },
  { value: "block", label: "Block WebRTC" },
];

const GEOLOCATION_PERMISSION_OPTIONS = [
  { value: "prompt", label: "Ask each time" },
  { value: "allow", label: "Always allow" },
  { value: "block", label: "Always block" },
];

function Field({ field, value, error, disabled, onChange, action, footer }: FieldProps) {
  const id = useId();
  const errorId = `${id}-error`;
  const hintId = `${id}-hint`;
  const describedBy = [field.description ? hintId : null, error !== undefined ? errorId : null]
    .filter((entry): entry is string => entry !== null)
    .join(" ");

  const shared = {
    id,
    disabled,
    "aria-invalid": error !== undefined,
    "aria-describedby": describedBy.length > 0 ? describedBy : undefined,
  };

  return (
    <div className={styles.field}>
      <label htmlFor={id}>{t(field.label)}</label>

      {field.kind === "boolean" ? (
        <input
          {...shared}
          type="checkbox"
          checked={value === "true"}
          onChange={(event) => onChange(event.target.checked ? "true" : "false")}
        />
      ) : field.kind === "textarea" || field.kind === "language-list" || field.kind === "port-list" ? (
        action ? (
          <div className={styles.inputAction}>
            <textarea {...shared} rows={2} value={value} onChange={(event) => onChange(event.target.value)} />
            {action}
          </div>
        ) : (
          <textarea {...shared} rows={2} value={value} onChange={(event) => onChange(event.target.value)} />
        )
      ) : field.kind === "webrtc-policy" || field.kind === "geolocation-permission" ? (
        <select {...shared} value={value} onChange={(event) => onChange(event.target.value)}>
          {(field.kind === "webrtc-policy" ? WEBRTC_POLICY_OPTIONS : GEOLOCATION_PERMISSION_OPTIONS).map((option) => (
            <option key={option.value} value={option.value}>
              {t(option.label)}
            </option>
          ))}
        </select>
      ) : (
        <input
          {...shared}
          // Numeric fields stay text inputs on purpose: type=number silently
          // discards what it cannot parse, so a typo would clear the field
          // instead of producing the message that explains the mistake.
          type="text"
          inputMode={field.kind === "integer" || field.kind === "number" ? "numeric" : undefined}
          value={value}
          onChange={(event) => onChange(event.target.value)}
        />
      )}

      {footer}
      {field.description ? (
        <p className={styles.hint} id={hintId}>
          {t(field.description)}
        </p>
      ) : null}
      {error === undefined ? null : (
        <p className={styles.error} id={errorId} role="alert">
          {t(error)}
        </p>
      )}
    </div>
  );
}
