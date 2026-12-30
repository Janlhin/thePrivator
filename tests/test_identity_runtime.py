"""Tests for S02 identity-to-runtime launch artifact planning."""

import copy
import json
from pathlib import Path

import pytest

from theprivator_sidecar.identity import DEFAULT_REAL_IDENTITY, IDENTITY_VERSION, curated_preset, warnings_for_identity
from theprivator_sidecar.protocol import IDENTITY_EXTENSION_FAILED, IDENTITY_INVALID, SidecarError
from theprivator_sidecar import identity_extension
from theprivator_sidecar.identity_extension import (
    BACKGROUND_SCRIPT_NAME,
    CONFIG_GLOBAL_NAME,
    CONFIG_SCRIPT_NAME,
    PROTECTOR_SCRIPT_NAME,
    generate_identity_extension,
    validate_identity_extension,
)
from theprivator_sidecar.identity_runtime import RUNTIME_PLAN_SCHEMA_VERSION, build_identity_runtime_plan


FORBIDDEN_GENERATED_TEXT = (
    "DevToolsActivePort",
    "ws://",
    "--remote-debugging-port",
    "debugPort",
    "Traceback",
    "Identity Profile Should Not Leak",
    # The generated content script runs in the page's MAIN world, so its text is
    # part of what a site can reach. Naming the technique there tells a checker
    # what to look for, which is the opposite of the point.
    "fingerprint",
)


def assert_sidecar_error(exc_info: pytest.ExceptionInfo[SidecarError], code: str) -> SidecarError:
    error = exc_info.value
    assert error.code == code
    assert error.recoverable is True
    assert error.detail_ref.startswith("sidecar-")
    assert error.message
    assert "Traceback" not in error.message
    return error


def assert_json_safe(payload):
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True)
    assert "Traceback" not in encoded
    return encoded


def read_generated_files(extension_dir: Path) -> dict[str, str]:
    return {
        path.name: path.read_text(encoding="utf-8")
        for path in sorted(extension_dir.iterdir())
        if path.is_file()
    }


def test_curated_preset_maps_to_bounded_extension_cdp_and_webrtc_artifacts():
    identity = curated_preset("ubuntu-linux-chrome-120")
    assert warnings_for_identity(identity) == []

    plan = build_identity_runtime_plan(identity)

    assert plan.requires_extension is True
    assert plan.requires_cdp is True
    assert plan.extension_config == {
        "schemaVersion": RUNTIME_PLAN_SCHEMA_VERSION,
        "navigator": {
            "platform": "Linux x86_64",
            "hardwareConcurrency": 8,
            "deviceMemory": 8,
            "userAgentData": {
                "platform": "Linux",
                "platformVersion": "",
                "architecture": "x86",
                "mobile": False,
                "model": "",
                "bitness": "64",
                "brands": [
                    {"brand": "Chromium", "version": "120"},
                    {"brand": "Google Chrome", "version": "120"},
                    {"brand": "Not=A?Brand", "version": "99"},
                ],
                "fullVersionList": [
                    {"brand": "Chromium", "version": "120.0.0.0"},
                    {"brand": "Google Chrome", "version": "120.0.0.0"},
                    {"brand": "Not=A?Brand", "version": "99.0.0.0"},
                ],
                "fullVersion": "120.0.0.0",
                "wow64": False,
            },
        },
        "locale": {
            "locale": "en-US",
            "languages": ["en-US", "en"],
            "timezoneId": "America/New_York",
        },
        "screen": {
            "width": 1920,
            "height": 1080,
            "viewportWidth": 1920,
            "viewportHeight": 1032,
            "colorDepth": 24,
            "pixelRatio": 1.0,
        },
        "canvas": {"enabled": True, "noiseSeed": 120030},
        "audio": {"enabled": True, "noiseSeed": 120031},
        "webgl": {
            "enabled": True,
            "vendor": "Google Inc. (Intel)",
            "renderer": "ANGLE (Intel, Mesa Intel(R) UHD Graphics 620 (KBL GT2), OpenGL 4.6)",
            "noiseSeed": 120032,
        },
        "webrtc": {"policy": "disableNonProxiedUdp"},
    }
    assert plan.cdp_overrides["userAgent"] == {
        "userAgent": identity["browser"]["userAgent"],
        "acceptLanguage": "en-US,en",
        "platform": "Linux x86_64",
        "userAgentMetadata": {
            "platform": "Linux",
            "platformVersion": "",
            "architecture": "x86",
            "mobile": False,
            "model": "",
            "bitness": "64",
            "brands": [
                {"brand": "Chromium", "version": "120"},
                {"brand": "Google Chrome", "version": "120"},
                {"brand": "Not=A?Brand", "version": "99"},
            ],
            "fullVersionList": [
                {"brand": "Chromium", "version": "120.0.0.0"},
                {"brand": "Google Chrome", "version": "120.0.0.0"},
                {"brand": "Not=A?Brand", "version": "99.0.0.0"},
            ],
            "fullVersion": "120.0.0.0",
            "wow64": False,
        },
    }
    assert plan.extension_config["navigator"]["userAgentData"] == plan.cdp_overrides["userAgent"]["userAgentMetadata"]
    assert plan.cdp_overrides["locale"] == {"locale": "en-US"}
    assert plan.cdp_overrides["timezone"] == {"timezoneId": "America/New_York"}
    assert plan.cdp_overrides["deviceMetrics"] == {
        "width": 1920,
        "height": 1032,
        "deviceScaleFactor": 1.0,
        "mobile": False,
        "screenWidth": 1920,
        "screenHeight": 1080,
    }
    assert plan.launch_flags == [
        "--user-agent=Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "--lang=en-US",
        "--window-size=1920,1032",
        "--force-device-scale-factor=1.0",
        "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
    ]
    assert "label" not in plan.to_dict()
    assert_json_safe(plan.to_dict())


def test_user_agent_metadata_prefers_browser_client_hints_and_falls_back_to_navigator_fields():
    identity = curated_preset("windows-10-chrome-120")
    identity["browser"]["clientHints"] = {
        "platform": "Windows",
        "platformVersion": "11.0.0",
        "mobile": False,
        "model": "",
    }

    plan = build_identity_runtime_plan(identity)

    expected_metadata = {
        "platform": "Windows",
        "platformVersion": "11.0.0",
        "architecture": "x86",
        "mobile": False,
        "model": "",
        "bitness": "64",
        "brands": [
            {"brand": "Chromium", "version": "120"},
            {"brand": "Google Chrome", "version": "120"},
            {"brand": "Not=A?Brand", "version": "99"},
        ],
        "fullVersionList": [
            {"brand": "Chromium", "version": "120.0.0.0"},
            {"brand": "Google Chrome", "version": "120.0.0.0"},
            {"brand": "Not=A?Brand", "version": "99.0.0.0"},
        ],
        "fullVersion": "120.0.0.0",
        "wow64": False,
    }
    assert plan.extension_config["navigator"]["userAgentData"] == expected_metadata
    assert plan.cdp_overrides["userAgent"]["userAgentMetadata"] == expected_metadata


def test_default_real_identity_maps_to_noop_runtime_plan():
    plan = build_identity_runtime_plan(DEFAULT_REAL_IDENTITY)

    assert plan.requires_extension is False
    assert plan.requires_cdp is False
    assert plan.extension_config == {}
    assert plan.cdp_overrides == {}
    assert plan.launch_flags == []
    assert plan.to_dict() == {
        "identityVersion": IDENTITY_VERSION,
        "presetId": None,
        "requiresExtension": False,
        "requiresCdp": False,
        "extensionConfig": {},
        "cdpOverrides": {},
        "launchFlags": [],
    }


def test_extension_generation_writes_main_world_document_start_config_before_protector(tmp_path):
    plan = build_identity_runtime_plan(curated_preset("ubuntu-linux-chrome-120"))

    artifact = generate_identity_extension(tmp_path, "profile/../id", plan)

    assert artifact.extension_dir.is_dir()
    assert artifact.profile_key.startswith("profile-")
    assert "/" not in artifact.profile_key
    assert artifact.files == ["manifest.json", CONFIG_SCRIPT_NAME, PROTECTOR_SCRIPT_NAME, BACKGROUND_SCRIPT_NAME]
    manifest = json.loads((artifact.extension_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["manifest_version"] == 3
    assert manifest["background"] == {"service_worker": BACKGROUND_SCRIPT_NAME}
    assert {"scripting", "webNavigation", "tabs"}.issubset(manifest["permissions"])
    assert manifest["host_permissions"] == ["<all_urls>"]
    content_script = manifest["content_scripts"][0]
    assert content_script["js"] == [CONFIG_SCRIPT_NAME, PROTECTOR_SCRIPT_NAME]
    assert content_script["run_at"] == "document_start"
    assert content_script["world"] == "MAIN"
    assert content_script["all_frames"] is True
    assert content_script["match_about_blank"] is True

    generated = read_generated_files(artifact.extension_dir)
    assert "fetch(" not in generated[CONFIG_SCRIPT_NAME]
    assert "config.json" not in generated[CONFIG_SCRIPT_NAME]
    assert CONFIG_GLOBAL_NAME not in "\n".join(generated.values())
    assert "configurable: false" not in generated[PROTECTOR_SCRIPT_NAME]
    assert "const config = Object.freeze(" in generated[PROTECTOR_SCRIPT_NAME]
    assert "Navigator.prototype" in generated[PROTECTOR_SCRIPT_NAME]
    assert "Screen.prototype" in generated[PROTECTOR_SCRIPT_NAME]
    assert "RTCPeerConnection" in generated[PROTECTOR_SCRIPT_NAME]
    assert "getHighEntropyValues" in generated[PROTECTOR_SCRIPT_NAME]
    assert "fullVersionList" in generated[PROTECTOR_SCRIPT_NAME]
    assert "uaFullVersion" in generated[PROTECTOR_SCRIPT_NAME]
    assert "getFloatFrequencyData" in generated[PROTECTOR_SCRIPT_NAME]
    assert "getByteTimeDomainData" in generated[PROTECTOR_SCRIPT_NAME]
    assert "toBlob" in generated[PROTECTOR_SCRIPT_NAME]
    assert "convertToBlob" in generated[PROTECTOR_SCRIPT_NAME]
    assert "chrome.scripting.executeScript" in generated[BACKGROUND_SCRIPT_NAME]
    combined = "\n".join(generated.values())
    for forbidden in FORBIDDEN_GENERATED_TEXT:
        assert forbidden not in combined
    assert str(tmp_path) not in combined
    validate_identity_extension(artifact.extension_dir)


def test_extension_generation_uses_versioned_sibling_when_old_dir_is_locked(tmp_path, monkeypatch):
    """A running browser holding the old extension dir must not break regeneration."""
    plan = build_identity_runtime_plan(curated_preset("windows-10-chrome-120"))
    first = generate_identity_extension(tmp_path, "profile-id", plan)
    original_remove = identity_extension._remove_path

    def refuse_target_removal(path):
        if path == first.extension_dir:
            return False
        return original_remove(path)

    monkeypatch.setattr(identity_extension, "_remove_path", refuse_target_removal)

    second = generate_identity_extension(tmp_path, "profile-id", plan)

    assert second.extension_dir != first.extension_dir
    assert second.extension_dir.is_dir()
    assert first.extension_dir.is_dir()
    validate_identity_extension(second.extension_dir)


def test_extension_generation_replaces_stale_profile_directory_and_keeps_errors_redacted(tmp_path):
    plan = build_identity_runtime_plan(curated_preset("windows-10-chrome-120"))
    first = generate_identity_extension(tmp_path, "profile-id", plan)
    stale = first.extension_dir / "stale.txt"
    stale.write_text("stale", encoding="utf-8")

    second = generate_identity_extension(tmp_path, "profile-id", plan)

    assert second.extension_dir == first.extension_dir
    assert not stale.exists()

    occupied_root = tmp_path / "not-a-directory"
    occupied_root.write_text("file", encoding="utf-8")
    with pytest.raises(SidecarError) as exc_info:
        generate_identity_extension(occupied_root, "profile-id", plan)

    error = assert_sidecar_error(exc_info, IDENTITY_EXTENSION_FAILED)
    assert error.message == "Identity extension could not be prepared."
    assert str(occupied_root) not in error.message
    assert "profile-id" not in error.message


def test_extension_validation_rejects_missing_files_invalid_manifest_and_unsafe_config(tmp_path):
    plan = build_identity_runtime_plan(curated_preset("macos-ventura-chrome-120"))
    artifact = generate_identity_extension(tmp_path, "profile-id", plan)

    (artifact.extension_dir / PROTECTOR_SCRIPT_NAME).unlink()
    with pytest.raises(SidecarError) as missing_exc:
        validate_identity_extension(artifact.extension_dir)
    assert_sidecar_error(missing_exc, IDENTITY_EXTENSION_FAILED)

    artifact = generate_identity_extension(tmp_path, "profile-id", plan)
    (artifact.extension_dir / "manifest.json").write_text("{not-json", encoding="utf-8")
    with pytest.raises(SidecarError) as manifest_exc:
        validate_identity_extension(artifact.extension_dir)
    assert_sidecar_error(manifest_exc, IDENTITY_EXTENSION_FAILED)

    unsafe_config = copy.deepcopy(plan.extension_config)
    unsafe_config["debugPort"] = 9222
    with pytest.raises(SidecarError) as unsafe_exc:
        generate_identity_extension(tmp_path, "profile-id", unsafe_config)
    error = assert_sidecar_error(unsafe_exc, IDENTITY_EXTENSION_FAILED)
    assert "debugPort" not in error.message
    assert "9222" not in error.message

    invalid_seed = copy.deepcopy(plan.extension_config)
    invalid_seed["audio"]["noiseSeed"] = "not-a-number"
    with pytest.raises(SidecarError) as seed_exc:
        generate_identity_extension(tmp_path, "profile-id", invalid_seed)
    assert_sidecar_error(seed_exc, IDENTITY_EXTENSION_FAILED)

    invalid_webrtc = copy.deepcopy(plan.extension_config)
    invalid_webrtc["webrtc"]["policy"] = "leakLocalIps"
    with pytest.raises(SidecarError) as webrtc_exc:
        generate_identity_extension(tmp_path, "profile-id", invalid_webrtc)
    assert_sidecar_error(webrtc_exc, IDENTITY_EXTENSION_FAILED)

    invalid_uadata = copy.deepcopy(plan.extension_config)
    invalid_uadata["navigator"]["userAgentData"]["brands"] = [{"brand": "Chromium"}]
    with pytest.raises(SidecarError) as uadata_exc:
        generate_identity_extension(tmp_path, "profile-id", invalid_uadata)
    assert_sidecar_error(uadata_exc, IDENTITY_EXTENSION_FAILED)


def test_runtime_mapping_rejects_invalid_identity_before_artifact_planning():
    invalid_identity = copy.deepcopy(DEFAULT_REAL_IDENTITY)
    invalid_identity["browser"] = {"mode": "masked", "userAgent": "bad\x00ua"}

    with pytest.raises(SidecarError) as exc_info:
        build_identity_runtime_plan(invalid_identity)

    assert_sidecar_error(exc_info, IDENTITY_INVALID)


def test_runtime_and_extension_modules_do_not_import_legacy_fingerprint_dataclasses():
    """These modules must not couple to the legacy GUI package.

    The check is on imports and the legacy type names, not on the word
    "fingerprint" appearing anywhere. Banning the word bans it from comments too,
    and these are the fingerprinting modules -- a comment explaining why a local
    page probing its own host is not a fingerprinting attempt is exactly the kind
    of prose that belongs here.
    """
    for relative in ("theprivator_sidecar/identity_runtime.py", "theprivator_sidecar/identity_extension.py"):
        source = Path(relative).read_text(encoding="utf-8")
        assert "ChromiumProfile" not in source
        assert "FingerprintConfig" not in source
        assert "profile_manager" not in source
        assert "from theprivator." not in source
        assert "import theprivator." not in source
        assert "theprivator.core" not in source
        assert "theprivator.utils" not in source


def test_webrtc_only_policy_uses_native_flag_without_identity_injection():
    import copy
    from theprivator_sidecar.identity import DEFAULT_REAL_IDENTITY
    identity = copy.deepcopy(DEFAULT_REAL_IDENTITY)
    identity['webrtc'] = {'mode': 'masked', 'policy': 'disableNonProxiedUdp'}
    plan = build_identity_runtime_plan(identity)
    assert not plan.requires_cdp
    assert not plan.requires_extension
    assert plan.launch_flags == ['--force-webrtc-ip-handling-policy=disable_non_proxied_udp']


# --- Functional JS behavior checks against a real Chromium runtime ---------
# These execute the generated extension scripts in Playwright Chromium rather
# than asserting on implementation constants, so the checks fail when a hook
# is broken, accumulates noise, or leaks config into the page global.

PROTECTOR_JS_HARNESS = r"""
const { chromium } = require('playwright');
const fs = require('fs');

const PAGE_HTML = 'data:text/html,<html><body>identity harness</body></html>';

const COLLECT = async () => {
  const canvasSignature = () => {
    const canvas = document.createElement('canvas');
    canvas.width = 32;
    canvas.height = 16;
    const ctx = canvas.getContext('2d');
    ctx.fillStyle = '#123456';
    ctx.fillRect(0, 0, 32, 16);
    ctx.fillStyle = '#abcdef';
    ctx.font = '12px sans-serif';
    ctx.fillText('tp', 2, 12);
    const before = Array.from(ctx.getImageData(0, 0, 2, 2).data);
    const first = canvas.toDataURL();
    const second = canvas.toDataURL();
    const third = canvas.toDataURL();
    const after = Array.from(ctx.getImageData(0, 0, 2, 2).data);
    return { first, second, third, before, after,
      stable: first === second && second === third,
      untouched: before.join(',') === after.join(',') };
  };
  const blobHash = async () => {
    const canvas = document.createElement('canvas');
    canvas.width = 32;
    canvas.height = 16;
    const ctx = canvas.getContext('2d');
    ctx.fillStyle = '#123456';
    ctx.fillRect(0, 0, 32, 16);
    const hash = async () => {
      const blob = await new Promise((resolve) => canvas.toBlob(resolve, 'image/png'));
      const bytes = new Uint8Array(await blob.arrayBuffer());
      let h = 2166136261;
      for (const b of bytes) h = Math.imul(h ^ b, 16777619) >>> 0;
      return h.toString(16);
    };
    const first = await hash();
    const second = await hash();
    const pixels = Array.from(ctx.getImageData(0, 0, 1, 1).data);
    return { first, second, stable: first === second, pixels };
  };
  const offscreenHash = async () => {
    if (typeof OffscreenCanvas !== 'function') return null;
    const offscreen = new OffscreenCanvas(32, 16);
    const ctx = offscreen.getContext('2d');
    ctx.fillStyle = '#123456';
    ctx.fillRect(0, 0, 32, 16);
    const toHex = async (blob) => {
      const bytes = new Uint8Array(await blob.arrayBuffer());
      let h = 2166136261;
      for (const b of bytes) h = Math.imul(h ^ b, 16777619) >>> 0;
      return h.toString(16);
    };
    const first = await toHex(await offscreen.convertToBlob());
    const second = await toHex(await offscreen.convertToBlob());
    return { first, second, stable: first === second };
  };
  const imageBitmapHash = async () => {
    if (typeof createImageBitmap !== 'function') return null;
    const canvas = document.createElement('canvas');
    canvas.width = 32;
    canvas.height = 16;
    const ctx = canvas.getContext('2d');
    ctx.fillStyle = '#123456';
    ctx.fillRect(0, 0, 32, 16);
    const bitmap = await createImageBitmap(canvas);
    const copy = document.createElement('canvas');
    copy.width = bitmap.width;
    copy.height = bitmap.height;
    copy.getContext('2d').drawImage(bitmap, 0, 0);
    return Array.from(copy.getContext('2d').getImageData(0, 0, 1, 1).data);
  };
  const audio = async () => {
    const Context = globalThis.OfflineAudioContext || globalThis.webkitOfflineAudioContext;
    if (!Context) return null;
    const context = new Context(1, 128, 44100);
    const oscillator = context.createOscillator();
    const analyser = context.createAnalyser();
    analyser.fftSize = 32;
    oscillator.type = 'triangle';
    oscillator.frequency.value = 440;
    oscillator.connect(analyser);
    analyser.connect(context.destination);
    oscillator.start(0);
    oscillator.stop(128 / 44100);
    await context.startRendering();
    const first = new Uint8Array(8);
    const second = new Uint8Array(8);
    analyser.getByteTimeDomainData(first);
    analyser.getByteTimeDomainData(second);
    return { first: Array.from(first), second: Array.from(second),
      stable: first.join(',') === second.join(',') };
  };
  const webgl = () => {
    const canvas = document.createElement('canvas');
    canvas.width = 2;
    canvas.height = 2;
    const gl = canvas.getContext('webgl');
    if (!gl) return null;
    gl.clearColor(0.25, 0.5, 0.75, 1);
    gl.clear(gl.COLOR_BUFFER_BIT);
    const first = new Uint8Array(4);
    const second = new Uint8Array(4);
    gl.readPixels(0, 0, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, first);
    gl.readPixels(0, 0, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, second);
    return { first: Array.from(first), second: Array.from(second),
      stable: first.join(',') === second.join(',') };
  };
  const rtc = () => {
    const Constructor = globalThis.RTCPeerConnection;
    if (!Constructor) return null;
    let policy = null;
    try {
      const peer = new Constructor();
      policy = peer.getConfiguration ? peer.getConfiguration().iceTransportPolicy : null;
      peer.close();
    } catch (error) {
      policy = 'blocked:' + error.name;
    }
    return {
      policy,
      protoCreateOffer: typeof Constructor.prototype.createOffer,
      staticGenerateCertificate: typeof Constructor.generateCertificate,
    };
  };
  const permissions = await (async () => {
    if (!navigator.permissions || !navigator.permissions.query) return null;
    const status = await navigator.permissions.query({ name: 'geolocation' });
    let listenerRegistered = false;
    try {
      status.addEventListener('change', () => {});
      listenerRegistered = true;
    } catch (_) {}
    return {
      state: status.state,
      isEventTarget: status instanceof EventTarget,
      hasDispatch: typeof status.dispatchEvent === 'function',
      listenerRegistered,
    };
  })();
  return {
    configGlobal: Object.getOwnPropertyNames(globalThis).filter((key) => key.includes('THEPRIVATOR')),
    configInGlobal: '__THEPRIVATOR_IDENTITY_CONFIG__' in globalThis,
    locale: {
      language: navigator.language,
      languages: Array.from(navigator.languages || []),
      timezone: Intl.DateTimeFormat().resolvedOptions().timeZone,
      timezoneOffset: new Date(0).getTimezoneOffset(),
      numberFormatLocale: Intl.NumberFormat().resolvedOptions().locale,
      tzName: new Intl.DateTimeFormat('en-US', { timeZoneName: 'short' }).formatToParts(new Date(0))
        .find((part) => part.type === 'timeZoneName').value,
    },
    canvas: canvasSignature(),
    blob: await blobHash(),
    offscreen: await offscreenHash(),
    imageBitmap: await imageBitmapHash(),
    audio: await audio(),
    webgl: webgl(),
    rtc: rtc(),
    permissions,
    platform: navigator.platform,
  };
};

async function main() {
  const [configA, protectorA, configB, protectorB] = process.argv.slice(2);
  const browser = await chromium.launch({ headless: true });
  const output = {};
  try {
    const open = async (cfg, prot, initBefore = []) => {
      const context = await browser.newContext();
      const page = await context.newPage();
      const warnings = [];
      const errors = [];
      page.on('console', (msg) => {
        if (msg.type() === 'warning' || msg.type() === 'error') warnings.push(msg.text());
      });
      page.on('pageerror', (err) => errors.push(err.message));
      for (const content of initBefore) await page.addInitScript({ content });
      await page.addInitScript({ content: fs.readFileSync(cfg, 'utf8') });
      await page.addInitScript({ content: fs.readFileSync(prot, 'utf8') });
      await page.goto(PAGE_HTML);
      return { context, page, warnings, errors };
    };

    const rawContext = await browser.newContext();
    const rawPage = await rawContext.newPage();
    await rawPage.goto(PAGE_HTML);
    output.raw = await rawPage.evaluate(COLLECT);
    await rawContext.close();

    const a = await open(configA, protectorA);
    output.a = await a.page.evaluate(COLLECT);
    output.aErrors = a.errors;

    await a.page.addInitScript({ content: fs.readFileSync(configB, 'utf8') });
    await a.page.addInitScript({ content: fs.readFileSync(protectorB, 'utf8') });
    await a.page.reload();
    output.updated = await a.page.evaluate(COLLECT);
    output.updatedErrors = a.errors;
    await a.context.close();

    const b = await open(configB, protectorB);
    output.b = await b.page.evaluate(COLLECT);
    await b.context.close();

    const frozen = await open(configA, protectorA, [
      'Object.freeze(HTMLCanvasElement.prototype);',
      'Object.freeze(RTCPeerConnection.prototype);',
    ]);
    output.frozen = await frozen.page.evaluate(COLLECT);
    output.frozenWarnings = frozen.warnings;
    output.frozenErrors = frozen.errors;
    await frozen.context.close();
  } finally {
    await browser.close();
  }
  process.stdout.write(JSON.stringify(output));
}

main().catch((error) => {
  process.stderr.write(String((error && error.stack) || error));
  process.exit(1);
});
"""

BACKGROUND_JS_HARNESS = r"""
const fs = require('fs');
const calls = [];
const listeners = {};
global.chrome = {
  scripting: { executeScript: (params, cb) => { calls.push(params); if (cb) cb(); } },
  runtime: { lastError: null },
  webNavigation: {
    onCommitted: { addListener: (fn) => { listeners.committed = fn; } },
    onBeforeNavigate: { addListener: () => {} },
  },
  tabs: {
    onUpdated: { addListener: (fn) => { listeners.updated = fn; } },
    onRemoved: { addListener: () => {} },
  },
};
eval(fs.readFileSync(process.argv[2], 'utf8'));
listeners.committed({ tabId: 7, frameId: 0, url: 'about:blank' });
listeners.committed({ tabId: 7, frameId: 0, url: 'about:blank' });
listeners.committed({ tabId: 8, frameId: 0, url: 'data:text/html,hello' });
listeners.committed({ tabId: 9, frameId: 0, url: 'https://example.com/' });
listeners.updated(10, { url: 'about:blank' }, { url: 'about:blank' });
process.stdout.write(JSON.stringify(calls));
"""


def _extension_configs_for_behavior() -> tuple[dict, dict]:
    base = build_identity_runtime_plan(curated_preset("ubuntu-linux-chrome-120")).extension_config
    first = copy.deepcopy(base)
    first["locale"] = {"locale": "en-US", "languages": ["en-US", "en"], "timezoneId": "America/Chicago"}
    first["webrtc"] = {"policy": "disableNonProxiedUdp"}
    second = copy.deepcopy(first)
    second["canvas"]["noiseSeed"] = 222224
    second["audio"]["noiseSeed"] = 222225
    second["webgl"]["noiseSeed"] = 222226
    second["locale"]["timezoneId"] = "Asia/Tokyo"
    second["webrtc"] = {"policy": "block"}
    return first, second


@pytest.fixture(scope="module")
def protector_behavior(tmp_path_factory):
    import os
    import shutil
    import subprocess

    root = Path(__file__).resolve().parents[1]
    node = shutil.which("node")
    if not node or not (root / "node_modules" / "playwright").is_dir():
        pytest.skip("Node + Playwright are required for generated JS behavior tests")
    tmp_path = tmp_path_factory.mktemp("identity-protector-behavior")
    first_config, second_config = _extension_configs_for_behavior()
    first = generate_identity_extension(tmp_path / "profile-a", "profile-a", first_config)
    second = generate_identity_extension(tmp_path / "profile-b", "profile-b", second_config)
    harness = tmp_path / "harness.cjs"
    harness.write_text(PROTECTOR_JS_HARNESS, encoding="utf-8")
    environment = os.environ.copy()
    environment["NODE_PATH"] = str(root / "node_modules")
    completed = subprocess.run(
        [
            node, str(harness),
            str(first.extension_dir / CONFIG_SCRIPT_NAME),
            str(first.extension_dir / PROTECTOR_SCRIPT_NAME),
            str(second.extension_dir / CONFIG_SCRIPT_NAME),
            str(second.extension_dir / PROTECTOR_SCRIPT_NAME),
        ],
        cwd=str(root), env=environment, capture_output=True, text=True, timeout=90,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    return json.loads(completed.stdout), first_config, second_config, first.extension_dir


def test_generated_protector_binds_config_privately_and_updates_idempotently(protector_behavior):
    behavior, _first_config, _second_config, _extension_dir = protector_behavior

    for key in ("raw", "a", "b", "updated", "frozen"):
        assert behavior[key]["configGlobal"] == []
        assert behavior[key]["configInGlobal"] is False
    assert behavior["aErrors"] == []
    assert behavior["updatedErrors"] == []
    for surface in ("canvas", "blob", "audio", "webgl", "locale", "rtc"):
        assert behavior["updated"][surface] == behavior["b"][surface]
    assert behavior["a"]["locale"]["timezone"] != behavior["b"]["locale"]["timezone"]


def test_generated_canvas_exports_are_stable_and_do_not_mutate_visible_canvas(protector_behavior):
    behavior, _first_config, _second_config, _extension_dir = protector_behavior
    raw, a, b = behavior["raw"], behavior["a"], behavior["b"]

    assert a["canvas"]["stable"] is True
    assert a["canvas"]["untouched"] is True
    assert a["canvas"]["before"] == raw["canvas"]["before"]
    assert a["canvas"]["first"] != raw["canvas"]["first"]
    assert a["blob"]["stable"] is True
    assert a["blob"]["first"] == a["offscreen"]["first"]
    assert a["blob"]["first"] != raw["blob"]["first"]
    assert a["offscreen"]["stable"] is True
    assert a["blob"]["pixels"] == raw["blob"]["pixels"]
    assert a["imageBitmap"] != raw["imageBitmap"]
    assert a["blob"]["first"] != b["blob"]["first"]


def test_generated_audio_webgl_and_webrtc_hooks_cover_expected_surfaces(protector_behavior):
    behavior, _first_config, _second_config, _extension_dir = protector_behavior
    raw, a, b = behavior["raw"], behavior["a"], behavior["b"]

    assert a["audio"]["stable"] is True
    assert a["audio"]["first"] != raw["audio"]["first"]
    assert a["audio"]["first"] != b["audio"]["first"]
    assert a["webgl"]["stable"] is True
    assert a["webgl"]["first"] != raw["webgl"]["first"]
    assert a["webgl"]["first"] != b["webgl"]["first"]
    assert a["webgl"]["first"][1:3] != raw["webgl"]["first"][1:3]
    assert a["webgl"]["first"][2] != b["webgl"]["first"][2]
    assert a["rtc"]["policy"] == "relay"
    assert b["rtc"]["policy"] == "blocked:NotAllowedError"
    assert a["rtc"]["protoCreateOffer"] == raw["rtc"]["protoCreateOffer"] == "function"
    assert b["rtc"]["protoCreateOffer"] == "function"
    assert a["rtc"]["staticGenerateCertificate"] == raw["rtc"]["staticGenerateCertificate"] == "function"


def test_generated_permission_status_and_locale_stay_consistent_without_cdp(protector_behavior):
    behavior, first_config, second_config, _extension_dir = protector_behavior
    raw, a, b = behavior["raw"], behavior["a"], behavior["b"]

    for observation in (raw, a, b):
        assert observation["permissions"]["isEventTarget"] is True
        assert observation["permissions"]["hasDispatch"] is True
        assert observation["permissions"]["listenerRegistered"] is True
    assert a["locale"]["language"] == first_config["locale"]["languages"][0]
    assert a["locale"]["timezone"] == first_config["locale"]["timezoneId"]
    assert a["locale"]["numberFormatLocale"] == first_config["locale"]["locale"]
    assert a["locale"]["timezoneOffset"] == 360
    assert a["locale"]["tzName"] == "CST"
    assert b["locale"]["timezone"] == second_config["locale"]["timezoneId"]
    assert b["locale"]["timezoneOffset"] == -540
    assert raw["locale"]["timezoneOffset"] == -480


def test_frozen_prototype_reports_restricted_diagnostics_without_exposing_config(protector_behavior):
    behavior, first_config, _second_config, _extension_dir = protector_behavior
    warnings = "\n".join(behavior["frozenWarnings"])

    assert behavior["frozenErrors"] == []
    assert "[theprivator] identity hook unavailable: canvas.toDataURL" in warnings
    assert "[theprivator] identity hook unavailable: canvas.toBlob" in warnings
    assert str(first_config["canvas"]["noiseSeed"]) not in warnings
    assert str(first_config["audio"]["noiseSeed"]) not in warnings
    assert first_config["locale"]["timezoneId"] not in warnings


def test_background_script_injects_top_level_blank_and_data_urls(tmp_path):
    import shutil
    import subprocess

    root = Path(__file__).resolve().parents[1]
    node = shutil.which("node")
    if not node:
        pytest.skip("Node is required for background script behavior tests")
    plan = build_identity_runtime_plan(curated_preset("ubuntu-linux-chrome-120"))
    artifact = generate_identity_extension(tmp_path, "profile-id", plan)
    harness = tmp_path / "background_harness.cjs"
    harness.write_text(BACKGROUND_JS_HARNESS, encoding="utf-8")
    completed = subprocess.run(
        [node, str(harness), str(artifact.extension_dir / BACKGROUND_SCRIPT_NAME)],
        cwd=str(root), capture_output=True, text=True, timeout=30,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    calls = json.loads(completed.stdout)

    assert len(calls) == 3
    assert all(call["world"] == "MAIN" for call in calls)
    assert all(call["files"] == [CONFIG_SCRIPT_NAME, PROTECTOR_SCRIPT_NAME] for call in calls)
    assert [call["target"] for call in calls] == [
        {"tabId": 7, "frameIds": [0]},
        {"tabId": 8, "frameIds": [0]},
        {"tabId": 10, "frameIds": [0]},
    ]
