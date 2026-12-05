#!/usr/bin/env bash
set -euo pipefail
project_root=$(cd "$(dirname "$0")/../.." && pwd)
cd "$project_root"
builder=theprivator-linux-builder:jammy
container="theprivator-linux-build-$$"
output="$project_root/src-tauri/target/release/bundle/linux"
docker build -t "$builder" scripts/linux
docker create --name "$container" -v "$project_root:/source:ro" "$builder" bash -lc '
  set -euo pipefail
  cd /source
  tar --exclude=target --exclude=binaries --exclude=gen --exclude=__pycache__ \
    -cf - package.json package-lock.json index.html tsconfig.json vite.config.ts vitest.setup.ts \
    requirements.txt requirements-dev.txt src src-tauri public scripts theprivator_sidecar tests \
    README.md CHANGELOG.md LICENSE | tar -xf - -C /work
  cd /work
  uv venv --python 3.12 .venv
  uv pip install --python .venv/bin/python -r requirements.txt -r requirements-dev.txt
  npm ci
  npm run verify:release
  APPIMAGE_EXTRACT_AND_RUN=1 npm run tauri build -- --bundles deb,rpm,appimage
  npm run verify:sidecar
  mkdir -p /work/artifacts
  cp src-tauri/target/release/bundle/deb/*.deb src-tauri/target/release/bundle/rpm/*.rpm src-tauri/target/release/bundle/appimage/*.AppImage /work/artifacts/
  cd /work/artifacts
  sha256sum *.deb *.rpm *.AppImage > SHA256SUMS
'
trap 'docker rm -f "$container" >/dev/null' EXIT
# Under `pipefail` and `set -e` a failing build aborted here (and the trap deleted
# the container) before its exit code could be read, so the only diagnostics left
# were docker's own. Capture the result instead, then report and copy artifacts.
set +e
docker start -a "$container"
set -e
status=$(docker inspect --format '{{.State.ExitCode}}' "$container" 2>/dev/null || echo 1)
if [ "$status" != 0 ]; then
  echo "linux build failed (docker exit $status); last log lines:" >&2
  docker logs --tail 40 "$container" >&2 || true
  exit "$status"
fi
mkdir -p "$output"
docker cp "$container:/work/artifacts/." "$output/"
printf 'Linux packages: %s\n' "$output"
