import { useCallback, useEffect, useId, useMemo, useRef, useState } from "react";

import type { EditorSection } from "../../app/routes";
import { t } from "../../i18n";
import { type IdentityDraftState, createIdentityDraftState, parseIdentityDraftState } from "../../identityControls";
import { type ProxyDraftState, createProxyDraftState, parseProxyDraftState } from "../../proxyControls";
import {
  applyProfileIdentityPreset,
  createProfile,
  getChromiumStatus,
  listIdentityPresets,
  listProfiles,
  normalizeSidecarError,
  updateProfile,
  updateProfileIdentity,
  updateProfileLaunch,
  updateProfileOrganization,
  updateProfileProxy,
} from "../../sidecar/client";
import type {
  IdentityWarning,
  ProfileIdentity,
  ProfileLaunchDraft,
  ProfileOrganizationDraft,
  ProfileRecord,
} from "../../sidecar/types";
import { FingerprintForm } from "./FingerprintForm";
import { GeneralForm } from "./GeneralForm";
import { ProfileTools } from "./ProfileTools";
import { ProxyForm } from "./ProxyForm";
import styles from "./ProfileEditor.module.css";

interface ProfileEditorProps {
  /** Null opens the create flow; a record opens the edit flow for it. */
  profileId: string | null;
  /** Whether this profile's browser is live, which several tools refuse to touch. */
  running?: boolean;
  onClose: () => void;
  onSaved: (id: string) => void;
}

const SECTIONS: Array<{ id: EditorSection; label: string }> = [
  { id: "general", label: "General" },
  { id: "proxy", label: "Proxy" },
  { id: "fingerprint", label: "Fingerprint" },
  { id: "extra", label: "Startup" },
  { id: "tools", label: "Tools" },
];

interface EditorDraft {
  name: string;
  organization: ProfileOrganizationDraft;
  launch: ProfileLaunchDraft;
  proxy: ProxyDraftState;
  identity: IdentityDraftState;
}

/** Structural comparison for sections that are plain data all the way down. */
function sameJson(left: unknown, right: unknown): boolean {
  return JSON.stringify(left) === JSON.stringify(right);
}

/**
 * Only the newest async request may write state, and nothing may write after
 * unmount. Used by `applyPreset` so a slow response to an earlier click cannot
 * overwrite a later preset or a different profile's draft.
 */
export function useLatestAsyncGuard() {
  const sequenceRef = useRef(0);
  const mountedRef = useRef(true);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      sequenceRef.current += 1;
    };
  }, []);

  return {
    begin: useCallback(() => ++sequenceRef.current, []),
    isCurrent: useCallback((sequence: number) => mountedRef.current && sequenceRef.current === sequence, []),
    invalidate: useCallback(() => {
      sequenceRef.current += 1;
    }, []),
  };
}

function parseLines(value: string): string[] {
  return value
    .split("\n")
    .map((line) => line.trim())
    .filter((line) => line.length > 0);
}

function draftFrom(profile: ProfileRecord | null): EditorDraft {
  return {
    name: profile?.name ?? "",
    organization:
      profile === null
        ? { folderId: null, tags: [], notes: "", favorite: false, color: null }
        : { ...profile.organization, tags: [...profile.organization.tags] },
    launch:
      profile === null
        ? { startupBehavior: "customUrls", startUrls: [], args: [] }
        : { ...profile.launch, startUrls: [...profile.launch.startUrls], args: [...profile.launch.args] },
    proxy: createProxyDraftState(profile?.proxy ?? null),
    identity: createIdentityDraftState(
      profile ?? {
        // A new profile starts on the real machine: a masked surface the user
        // never chose is a change they cannot explain later.
        identityVersion: 2,
        label: "Real device",
        presetId: null,
        browser: { mode: "real" },
        navigator: { mode: "real" },
        screen: { mode: "real" },
        locale: { mode: "real" },
        canvas: { mode: "real" },
        audio: { mode: "real" },
        webgl: { mode: "real" },
        webrtc: { mode: "real", policy: "real" },
        geolocation: { mode: "real", permission: "prompt" },
        mediaDevices: { mode: "real" },
        ports: { mode: "real" },
      },
    ),
  };
}

export function ProfileEditor({ profileId, running: runningProp, onClose, onSaved }: ProfileEditorProps) {
  const [profile, setProfile] = useState<ProfileRecord | null>(null);
  const [draft, setDraft] = useState<EditorDraft>(() => draftFrom(null));
  const [section, setSection] = useState<EditorSection>("general");
  const [loading, setLoading] = useState(profileId !== null);
  const [saving, setSaving] = useState(false);
  // A plain message, not a SidecarClientError: "that profile is gone" is this
  // component's own conclusion, and dressing it up as a sidecar failure would
  // put a fabricated error code in front of the user.
  const [error, setError] = useState<string | null>(null);
  const [nameError, setNameError] = useState<string | null>(null);
  const [warnings, setWarnings] = useState<IdentityWarning[]>([]);
  // Asked for rather than assumed: several tools refuse to touch a profile whose
  // browser is live, and a stale "stopped" would let them corrupt it.
  const [runningHere, setRunningHere] = useState(false);
  const running = runningProp ?? runningHere;
  // Loaded when the fingerprint tab is first opened rather than on mount: most
  // visits to this editor never touch it, and the list costs a round trip.
  const [presets, setPresets] = useState<ProfileIdentity[] | null>(null);
  const [applyingPresetSequence, setApplyingPresetSequence] = useState<number | null>(null);
  const { begin, isCurrent, invalidate } = useLatestAsyncGuard();
  // Derived from the latest-async guard: invalidate() on a route change makes
  // any in-flight preset apply stale, so no effect-driven reset is needed.
  const applyingPreset = applyingPresetSequence !== null && isCurrent(applyingPresetSequence);

  useEffect(() => {
    invalidate();
    if (profileId === null) {
      // Route-param-driven loader: going to the create flow resets the editor to
      // its fresh defaults here, and the same effect owns cancelling the in-flight
      // fetch below. The reset follows the param, not a derived render value.
      // oxlint-disable-next-line react/set-state-in-effect
      setProfile(null);
      setDraft(draftFrom(null));
      setLoading(false);
      return;
    }

    let cancelled = false;
    setLoading(true);
    void (async () => {
      try {
        const snapshot = await listProfiles();
        if (cancelled) {
          return;
        }
        const found = snapshot.profiles.find((candidate) => candidate.id === profileId) ?? null;
        setProfile(found);
        setDraft(draftFrom(found));
        setError(found === null ? t("That profile no longer exists.") : null);
      } catch (caught) {
        if (!cancelled) {
          setError(normalizeSidecarError(caught).message);
        }
      } finally {
        if (!cancelled) {
          setLoading(false);
        }
      }
    })();

    return () => {
      cancelled = true;
    };
  }, [profileId, invalidate]);

  useEffect(() => {
    if (profileId === null || runningProp !== undefined) {
      return;
    }
    let cancelled = false;
    void (async () => {
      try {
        const status = await getChromiumStatus();
        if (!cancelled) {
          setRunningHere(status.profiles.some((entry) => entry.profileId === profileId));
        }
      } catch {
        // A status this could not read is not a reason to block the editor; the
        // sidecar refuses a busy profile on its own as the real guard.
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [profileId, runningProp]);

  useEffect(() => {
    if (section !== "fingerprint" || presets !== null) {
      return;
    }
    let cancelled = false;
    void (async () => {
      try {
        const snapshot = await listIdentityPresets();
        if (!cancelled) {
          setPresets(snapshot.presets);
        }
      } catch {
        // A preset list that will not load is not worth blocking the form for;
        // every surface can still be set by hand.
        if (!cancelled) {
          setPresets([]);
        }
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [section, presets]);

  const applyPreset = useCallback(
    (presetId: string) => {
      if (profile === null || applyingPreset) {
        return;
      }
      const sequence = begin();
      setApplyingPresetSequence(sequence);
      setError(null);
      void (async () => {
        try {
          const applied = await applyProfileIdentityPreset(profile.id, presetId);
          if (!isCurrent(sequence)) {
            return;
          }
          setProfile(applied.profile);
          setDraft((current) => ({ ...current, identity: createIdentityDraftState(applied.profile) }));
          setWarnings(applied.warnings);
        } catch (caught) {
          if (isCurrent(sequence)) {
            setError(normalizeSidecarError(caught).message);
          }
        } finally {
          if (isCurrent(sequence)) {
            setApplyingPresetSequence(null);
          }
        }
      })();
    },
    [applyingPreset, begin, isCurrent, profile],
  );

  const sectionErrorCount = useMemo(
    () => ({
      general: nameError === null ? 0 : 1,
      proxy: Object.keys(draft.proxy.errors).length,
      fingerprint: Object.keys(draft.identity.errors).length,
      extra: 0,
      tools: 0,
    }),
    [nameError, draft.proxy.errors, draft.identity.errors],
  );

  const save = useCallback(async () => {
    const trimmed = draft.name.trim();
    if (trimmed.length === 0) {
      setNameError(t("A profile needs a name."));
      setSection("general");
      return;
    }
    setNameError(null);

    const creating = profile === null;
    /**
     * Only touched sections are written.
     *
     * Two reasons, and both are load-bearing. A stored proxy password is never
     * loaded into the form, so the proxy draft cannot be turned back into a
     * payload at all until the user re-enters it -- writing it unconditionally
     * would make renaming such a profile impossible. And every section write
     * bumps the profile's sync revision, so saving all four on every edit would
     * manufacture conflicts between devices that changed nothing.
     */
    const changed = {
      name: creating || profile.name !== trimmed,
      organization: creating || !sameJson(profile.organization, draft.organization),
      launch: creating || !sameJson(profile.launch, draft.launch),
      proxy: creating || !sameJson(createProxyDraftState(profile.proxy), draft.proxy),
      identity: true as boolean,
    };

    // Everything is parsed before anything is written: saving section by section
    // and failing halfway would leave a profile carrying a new proxy and an old
    // fingerprint, with nothing on screen saying so.
    const proxyResult = changed.proxy ? parseProxyDraftState(draft.proxy) : null;
    if (proxyResult !== null && !proxyResult.ok) {
      setDraft((current) => ({ ...current, proxy: { ...current.proxy, errors: proxyResult.errors } }));
      setSection("proxy");
      return;
    }

    const identityResult = parseIdentityDraftState(draft.identity);
    if (!identityResult.ok) {
      setDraft((current) => ({ ...current, identity: { ...current.identity, errors: identityResult.errors } }));
      setSection("fingerprint");
      return;
    }
    changed.identity = creating || !sameJson(profile.identity, identityResult.identity);

    setSaving(true);
    setError(null);
    try {
      let id = profile?.id ?? null;
      if (id === null) {
        const created = await createProfile(trimmed);
        const createdProfile = created.profile;
        if (createdProfile === undefined) {
          throw new Error(t("The sidecar created a profile without returning it."));
        }
        id = createdProfile.id;
        // Backfill immediately: if a later section write fails, retrying must
        // update this profile rather than creating a second one with the same name.
        setProfile(createdProfile);
      } else if (changed.name) {
        await updateProfile(id, trimmed);
      }

      if (changed.organization) {
        await updateProfileOrganization(id, draft.organization);
      }
      if (changed.launch) {
        await updateProfileLaunch(id, draft.launch);
      }
      if (proxyResult !== null && proxyResult.ok) {
        await updateProfileProxy(id, proxyResult.proxy);
      }
      if (changed.identity) {
        const identitySaved = await updateProfileIdentity(id, identityResult.identity);
        setWarnings(identitySaved.warnings);
      }

      onSaved(id);
    } catch (caught) {
      setError(normalizeSidecarError(caught).message);
    } finally {
      setSaving(false);
    }
  }, [draft, profile, onSaved]);

  return (
    <div className={styles.editor}>
      <header className={styles.header}>
        <h1>{profileId === null ? t("New profile") : draft.name || t("Profile")}</h1>
        <span className={styles.spacer} />
        <button type="button" className={styles.secondary} onClick={onClose} disabled={saving}>
          {t("Cancel")}
        </button>
        <button type="button" className={styles.primary} onClick={() => void save()} disabled={saving || loading}>
          {saving ? t("Saving…") : t("Save")}
        </button>
      </header>

      {error !== null ? (
        <p className={styles.error} role="alert">
          {error}
        </p>
      ) : null}

      <nav className={styles.tabs} aria-label={t("Profile sections")}>
        {SECTIONS.map((entry) => (
          <button
            key={entry.id}
            type="button"
            role="tab"
            aria-selected={section === entry.id}
            className={styles.tab}
            onClick={() => setSection(entry.id)}
          >
            {t(entry.label)}
            {sectionErrorCount[entry.id] > 0 ? (
              // Errors are counted per section so a save blocked on a field two
              // tabs away says where to look instead of appearing to do nothing.
              <span
                className={styles.tabBadge}
                aria-label={t("{count} problems", { count: sectionErrorCount[entry.id] })}
              >
                {sectionErrorCount[entry.id]}
              </span>
            ) : null}
          </button>
        ))}
      </nav>

      <div className={styles.body}>
        {loading ? (
          <p className={styles.loading}>{t("Loading profile…")}</p>
        ) : section === "general" ? (
          <GeneralForm
            name={draft.name}
            nameError={nameError}
            organization={draft.organization}
            onNameChange={(name) => {
              setNameError(null);
              setDraft((current) => ({ ...current, name }));
            }}
            onOrganizationChange={(organization) => setDraft((current) => ({ ...current, organization }))}
          />
        ) : section === "proxy" ? (
          <ProxyForm draft={draft.proxy} onChange={(proxy) => setDraft((current) => ({ ...current, proxy }))} />
        ) : section === "fingerprint" ? (
          <FingerprintForm
            draft={draft.identity}
            warnings={warnings}
            presets={presets ?? undefined}
            engine={profile?.engine}
            applyingPreset={applyingPreset}
            onChange={(identity) => setDraft((current) => ({ ...current, identity }))}
            onApplyPreset={applyPreset}
          />
        ) : section === "extra" ? (
          <StartupForm launch={draft.launch} onChange={(launch) => setDraft((current) => ({ ...current, launch }))} />
        ) : (
          <ProfileTools profileId={profile?.id ?? null} running={running} identity={profile?.identity} />
        )}
      </div>
    </div>
  );
}

interface StartupFormProps {
  launch: ProfileLaunchDraft;
  onChange: (launch: ProfileLaunchDraft) => void;
}

function StartupForm({ launch, onChange }: StartupFormProps) {
  const urlsId = useId();
  const argsId = useId();
  // Keep the raw text locally so pressing Enter can leave a trailing empty line
  // in the textarea. The parent draft stores only trimmed, non-empty lines, so
  // deriving `value` from it would immediately eat the newline React just saw.
  // Sync external draft changes during render (React's "adjust state when a prop
  // changes" pattern) instead of in an effect; only overwrite when the raw text
  // no longer represents the same trimmed lines.
  const [urlsText, setUrlsText] = useState(() => launch.startUrls.join("\n"));
  const [argsText, setArgsText] = useState(() => launch.args.join("\n"));
  const expectedUrls = launch.startUrls.join("\n");
  const expectedArgs = launch.args.join("\n");
  if (parseLines(urlsText).join("\n") !== expectedUrls) {
    setUrlsText(expectedUrls);
  }
  if (parseLines(argsText).join("\n") !== expectedArgs) {
    setArgsText(expectedArgs);
  }

  return (
    <div className={styles.startup}>
      <fieldset className={styles.fieldset}>
        <legend>{t("On launch")}</legend>
        <label>
          <input
            type="radio"
            name="startupBehavior"
            checked={launch.startupBehavior === "customUrls"}
            onChange={() => onChange({ ...launch, startupBehavior: "customUrls" })}
          />
          {t("Open these pages")}
        </label>
        <label>
          <input
            type="radio"
            name="startupBehavior"
            checked={launch.startupBehavior === "restoreSession"}
            onChange={() => onChange({ ...launch, startupBehavior: "restoreSession" })}
          />
          {t("Restore the previous session")}
        </label>
      </fieldset>

      {/* The hint is described, not labelled: folding it into the label would
          make a screen reader announce the whole sentence as the field's name. */}
      <div className={styles.stacked}>
        <label htmlFor={urlsId}>{t("Start pages")}</label>
        <textarea
          id={urlsId}
          rows={4}
          aria-describedby={`${urlsId}-hint`}
          value={urlsText}
          placeholder={"https://example.com\nabout:blank"}
          onChange={(event) => {
            const value = event.target.value;
            setUrlsText(value);
            onChange({ ...launch, startUrls: parseLines(value) });
          }}
        />
        <span className={styles.hint} id={`${urlsId}-hint`}>
          {t("One address per line. Each must start with https:// or http://, or be about:blank.")}
        </span>
      </div>

      <div className={styles.stacked}>
        <label htmlFor={argsId}>{t("Command line switches")}</label>
        <textarea
          id={argsId}
          rows={3}
          aria-describedby={`${argsId}-hint`}
          value={argsText}
          placeholder="--disable-features=SomeFeature"
          onChange={(event) => {
            const value = event.target.value;
            setArgsText(value);
            onChange({ ...launch, args: parseLines(value) });
          }}
        />
        <span className={styles.hint} id={`${argsId}-hint`}>
          {t(
            "One switch per line, from the supported list. Anything that would undo the proxy or the fingerprint is refused when you save.",
          )}
        </span>
      </div>
    </div>
  );
}
