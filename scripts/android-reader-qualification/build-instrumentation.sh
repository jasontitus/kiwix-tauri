#!/bin/sh
set -eu
umask 077
test "$#" = 3 || { echo "Usage: $0 pinned-target.apk realfixture.zim private-output-directory" >&2; exit 64; }
target=$(cd "$(dirname "$1")" && pwd)/$(basename "$1")
fixture=$(cd "$(dirname "$2")" && pwd)/$(basename "$2")
artifacts=$(cd "$3" && pwd)
cd "$(dirname "$0")"
sdk=${ANDROID_HOME:?ANDROID_HOME must identify the installed SDK}; bt=$sdk/build-tools/36.0.0; api=$sdk/platforms/android-36/android.jar
out=$(mktemp -d "${TMPDIR:-/tmp}/kiwix-qa012-instrumentation.XXXXXXXX");trap 'rm -rf "$out"' EXIT
mkdir "$out/classes" "$out/dex"
# Compile the host's finite reason vocabulary into the instrumentation. No platform
# exception text, accessibility data or paths can pass through a pattern fallback.
python3 - "$out/SafeFailure.java" <<'PY'
import json, pathlib, re, runpy, sys
codes=sorted(runpy.run_path('run.py')['FAILURES'])
assert all(re.fullmatch(r'[A-Za-z0-9 ,/-]{1,100}', c) for c in codes)
pathlib.Path(sys.argv[1]).write_text('package org.kiwix.workbench.qa012.test;\nfinal class SafeFailure {static boolean known(String s){if(s==null)return false;switch(s){\n'+''.join('case '+json.dumps(c)+':\n' for c in codes)+'return true;default:return false;}}}\n')
PY
javac --release 8 -Xlint:-options -cp "$api" -d "$out/classes" "$out/SafeFailure.java" ReaderInstrumentation.java NativeTargetInput.java ScopedReader.java OwnedWindows.java PickerContact.java FixtureMarker.java FixtureDocumentsProvider.java
"$bt/d8" --min-api 35 --lib "$api" --output "$out/dex" "$out/classes/org/kiwix/workbench/qa012/test/"*.class
# Normalize the dex entry timestamp for a reproducible signed APK.
TZ=UTC touch -t 200001010000 "$out/dex/classes.dex"
"$bt/aapt2" link -I "$api" --manifest AndroidManifest.xml -o "$out/test-base.apk"
(cd "$out/dex" && TZ=UTC zip -Xq "$out/test-base.apk" classes.dex)
# Stream only authenticated archive bytes into a single stored member. The signed
# archive's asset slice, never a pathname from the provider client, serves every read.
python3 - "$fixture" "$out/test-base.apk" <<'PY'
import hashlib, runpy, sys, zipfile
source, apk = sys.argv[1:]
expected = runpy.run_path('run.py')['ZIM']
entry = zipfile.ZipInfo('assets/fixture.zim', (2000, 1, 1, 0, 0, 0))
entry.compress_type = zipfile.ZIP_STORED
digest, length = hashlib.sha256(), 0
with open(source, 'rb') as src, zipfile.ZipFile(apk, 'a') as out:
    if any(n.startswith('assets/') for n in out.namelist()):
        sys.exit('unexpected TEST assets')
    with out.open(entry, 'w') as asset:
        while block := src.read(1024 * 1024):
            length += len(block)
            if length > 333429922:
                sys.exit('incorrect fixture length')
            digest.update(block)
            asset.write(block)
if length != 333429922 or digest.hexdigest() != expected:
    sys.exit('incorrect fixture identity')
PY
"$bt/zipalign" -f 4 "$out/test-base.apk" "$out/test-aligned.apk"
"$bt/apksigner" sign --ks "$HOME/.android/debug.keystore" --ks-key-alias androiddebugkey --ks-pass env:ANDROID_DEBUG_STORE_PASSWORD --key-pass env:ANDROID_DEBUG_KEY_PASSWORD --v4-signing-enabled false --out "$out/reader-instrumentation.apk" "$out/test-aligned.apk"
cert(){
  "$bt/apksigner" verify --print-certs "$1" >"$out/certificate" || return 1
  awk '/^Signer #[0-9]+ certificate SHA-256 digest:/ {n++;print $NF} END {if(n!=1)exit 1}' "$out/certificate"
}
expected=$(cert "$target"); actual=$(cert "$out/reader-instrumentation.apk")
test -n "$expected"; test "$actual" = "$expected"; printf 'target and instrumentation signer SHA-256: %s\n' "$actual"
python3 - "$out/reader-instrumentation.apk" <<'PY'
import hashlib, runpy, sys, zipfile
with zipfile.ZipFile(sys.argv[1]) as apk:
    assets = [e for e in apk.infolist() if e.filename.startswith('assets/')]
    if len(assets) != 1 or assets[0].filename != 'assets/fixture.zim':
        sys.exit('unexpected signed TEST assets')
    asset = assets[0]
    if asset.compress_type != zipfile.ZIP_STORED or asset.file_size != 333429922 or asset.compress_size != asset.file_size:
        sys.exit('incorrect signed fixture storage')
    digest = hashlib.sha256()
    with apk.open(asset) as src:
        while block := src.read(1024 * 1024):
            digest.update(block)
    if digest.hexdigest() != runpy.run_path('run.py')['ZIM']:
        sys.exit('incorrect signed fixture identity')
PY
"$bt/aapt2" dump badging "$out/reader-instrumentation.apk" | grep -F "package: name='org.kiwix.workbench.qa012.test'"
mv "$out/reader-instrumentation.apk" "$artifacts/reader-instrumentation.apk"
shasum -a 256 "$artifacts/reader-instrumentation.apk"
