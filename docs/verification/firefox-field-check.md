# Firefox field check

Date: 2026-11-29. Host: Windows 11, Firefox Nightly 163.0a1 installed at
`C:\Program Files\Firefox Nightly\firefox.exe` — a nightly build in a non-standard
directory, which is why the earlier probe, which only looked at the two default
install locations, reported Firefox as absent.

T-027 carried three criteria. This note records what was measured for each, on the
machine that actually has the browser, rather than on the adapter tests alone.

## Criterion 1 — launches with exit code 0

`theprivator_sidecar.firefox.build_firefox_launch_args` produced exactly:

    firefox.exe -profile <temp-dir> -no-remote

Running that command directly against the installed build:

| Run | Observation |
| --- | --- |
| plain | Process exited with code 0 within three seconds, after writing 24 entries into the fresh profile directory, including `prefs.js` and `cookies.sqlite` |
| `-headless` appended | Process still alive after eight seconds, then terminated by the check |

The plain run returning 0 without any stderr is not a crash: Firefox hands the
window to a separate process and the launcher exits. The headless run is what
proves the same argument template can hold a live browser for a sustained period,
so both runs are needed to state this honestly.

## Criterion 2 — fingerprint controls unavailable

Covered by the component assertion shipped with the adapter change: under a
Firefox profile the fingerprint form's comboboxes, text boxes and checkboxes, and
the refresh control, all render disabled. The reason is carried by the capability
matrix, not written into the component, so the wording cannot drift between the
two.

## Criterion 3 — README table matches the code matrix

`capability_matrix_rows()` serializes five capability fields (`executable`,
`launch`, `cookies`, `fingerprint`, `automation`) plus `engine`/`label`, and the
"Engine capability differences" table was read side by side. All six rows agree;
the matrix has no proxy dimension (proxy authentication lives in
`theprivator_sidecar/proxy_runtime.py`):

| Row | Matrix | README |
| --- | --- | --- |
| Executable discovery | env override, then name probe | same |
| Profile directory | `-profile`, separate token | same |
| Remote debugging and extensions | `false` for Firefox | "Not exposed" |
| Cookie store | `cookies.sqlite` | same |
| Fingerprint | unavailable, with reason | same wording |
| Automation | unavailable, with reason | same wording |

## What remains unproven

The profile directory started from an empty temporary directory, not from a
profile created through the application. A launch through the full store —
profile record, runtime registry, stop path — was not exercised here, because
that path needs a populated store and it is covered by the sidecar suite rather
than by this field note.

The cookie read and write path was verified by its unit tests against a real
`cookies.sqlite`, not against the profile this run created.
