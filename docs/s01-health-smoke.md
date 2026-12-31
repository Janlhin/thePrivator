# S01 Tauri sidecar health smoke

This runbook is for a fresh local contributor who wants to prove the rewrite spine on their current OS. After following it, you should be able to run the dev shell, build a packaged Tauri artifact, open it, and see the same sidecar health and recoverable error states without manually starting a Python service.

S01 is a health-spine guardrail, not the final packaged product-loop proof. After S01 passes, use the [packaged first profile loop runbook](packaged-first-profile-loop.md) and `npm run verify:s06` to prove profile creation, real Chromium launch/stop, restart persistence, legacy import presence, and packaged diagnostics through the bundled sidecar.

## What this smoke proves

- The React UI invokes typed Tauri commands rather than calling the sidecar directly.
- The Rust bridge resolves the bundled Python sidecar through Tauri `externalBin` configuration.
- The PyInstaller-built sidecar responds to `health.status` with redacted product, protocol, runtime, platform, and build metadata.
- The deliberate diagnostic failure is asserted by the automated built-binary smoke (`DIAGNOSTIC_FAILURE` with a `detailRef`); it has no dedicated UI trigger.
- Invalid NDJSON input remains a typed recoverable `INVALID_REQUEST` response instead of a traceback.

## Prerequisites

Install the normal toolchains before running the smoke:

- Node.js `^22.18 || ^24.11 || >=26` (CI uses Node 24; see `engines.node`).
- Python 3.11 or 3.12 with the dev requirements installed.
- Rust 1.95+ with Cargo available on `PATH` (`src-tauri/Cargo.toml` `rust-version`).
- Tauri system dependencies for your OS.

Linux packaging may require WebKitGTK, AppIndicator, librsvg, `dpkg`, `rpm`, `appimagetool`/`linuxdeploy`, or equivalent distro packages depending on which Tauri bundle targets are selected. The default `bundle.targets` is `["deb", "rpm"]`; the release pipeline passes `--bundles deb,rpm,appimage`. If `npm run tauri build` fails while compiling or bundling native dependencies, install the missing system package named by the Tauri output and rerun the same command.

## One-time setup

```bash
npm ci
python -m pip install -r requirements-dev.txt
```

If you use a virtual environment, activate it before installing the Python requirements. The sidecar build helper automatically prefers `.venv` when it exists; otherwise it uses `PYTHON`, `python3`, or `python` depending on the platform.

## Automated S01 verification

Run the full automated slice smoke:

```bash
npm run verify:s01
```

The command runs the frontend tests, production frontend build, PyInstaller sidecar build, Tauri sidecar configuration checks, built-binary NDJSON smoke checks, and Rust bridge tests. It prints JSON lines with `event`, `step`, `status`, and `durationMs` so a future agent can identify the exact failing boundary.

Expected successful checkpoints include:

- `node-tests`
- `frontend-build`
- `sidecar-build`
- `tauri-sidecar-config`
- `target-binary`
- `built-sidecar-smoke`
- `rust-command-tests`

The built-binary smoke checks the healthy envelope, deliberate `DIAGNOSTIC_FAILURE`, invalid JSON `INVALID_REQUEST`, executable target-triple binary naming, and redacted stderr diagnostics. Stderr diagnostics must contain request metadata and `detailRef` when relevant, but they must not include request params, environment variables, tokens, profile paths, or full command lines.

## Development shell smoke

Start the Tauri dev shell:

```bash
npm run tauri dev
```

Tauri runs the sidecar build before launching the Vite dev server. Open **Settings → Diagnostics** and verify the **Sidecar** card:

1. **Status** settles on `ok` (not `Checking…`) and no error alert is shown.
2. **Version**, **Protocol**, and **Round trip** are populated with the built sidecar's version, protocol version, and bridge duration in ms.
3. Click **Check again** and confirm the values refresh without an error alert.
4. Optionally paste a `detailRef` from the diagnostics log into **Look up a reference** and click **Look up** to inspect recorded diagnostic entries.

There is deliberately no UI control for the `sidecar_diagnostic_failure` probe: that client-side failure path is exercised by `npm run verify:s01` (`built-sidecar-smoke`), not by a page button. Do not start `python -m theprivator_sidecar` separately for the Tauri UI. The Rust command bridge starts the configured sidecar for each invoke.

## Packaged artifact smoke

Build the current-OS Tauri artifact:

```bash
npm run tauri build
```

The Tauri config runs the frontend build and sidecar build before packaging. With the default Linux `bundle.targets`, `npm run tauri build` produces `.deb` and `.rpm` artifacts; pass `--bundles deb,rpm,appimage` (or `--bundles app,dmg` / `msi,nsis` on other OSes) to match the release matrix. Install and run the generated package for your platform, or run the release executable that Tauri reports if you are only doing a local smoke on the build machine.

Then repeat the same **Settings → Diagnostics → Sidecar** checks from the development shell smoke: `Status` is `ok`, version/protocol/round-trip are populated, and **Check again** succeeds.

To mechanically assert that a current-OS build artifact exists after packaging, run:

```bash
npm run verify:s01:packaged
```

That check does not rebuild the package. It verifies that the expected current-OS bundle types (`.deb` and `.rpm` on Linux, `.dmg` on macOS, `.msi` or `.nsis.zip` on Windows) exist and are not stale relative to the source tree.

## Direct sidecar inspection

For low-level protocol debugging, you can inspect the source sidecar without Tauri:

```bash
printf '{"id":"manual-health","method":"health.status","params":{}}\n' | python -m theprivator_sidecar
```

This should write one NDJSON response line to stdout and one redacted structured diagnostic line to stderr. The packaged smoke still depends on the PyInstaller-built target-triple binary, so direct source inspection is diagnostic only and does not replace `npm run verify:s01`.

## Failure guide

- **`sidecar-build` fails:** install Python dev requirements in the environment used by the build helper, then rerun `npm run verify:s01`. The helper copies over the Tauri sidecar binary only after PyInstaller succeeds.
- **`target-binary` fails:** rebuild with `npm run sidecar:build`; on Unix, ensure the generated sidecar is executable.
- **`built-sidecar-smoke` fails:** compare the expected and actual envelope named in the JSON failure line. Protocol failures intentionally report line counts or parse status, not raw request params.
- **`tauri-sidecar-config` fails:** confirm Tauri `externalBin`, shell capabilities, and the package icon still name the fixed sidecar binary and square bundle icon.
- **`rust-command-tests` fails:** the typed bridge no longer maps sidecar process, timeout, or protocol failures as expected.
- **`npm run tauri build` fails:** resolve the native Tauri/package dependency printed by Tauri, then rerun the build and `npm run verify:s01:packaged`. For AppImage builds, ensure `appimagetool`/`linuxdeploy` and FUSE are available on the build host.
