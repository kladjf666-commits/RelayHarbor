"""Build an isolated x86_64 upgrade source for the 1.1.1 installer regression."""
from pathlib import Path
import shutil
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import build

if __name__ == "__main__":
    if build.APP_VERSION != "1.1.1":
        raise SystemExit("Use the 1.1.1 source tree for this regression")
    stage = build.ACCEPTANCE / "installer-test"
    stage.mkdir(parents=True, exist_ok=True)
    apk = "RelayHarbor-1.1.1-x86_64.apk"
    shutil.copyfile(build.RELEASE / apk, stage / apk)
    with tempfile.TemporaryDirectory(dir=stage) as scratch:
        build.HERE = shutil.copytree(build.HERE, Path(scratch) / "android")
        build.ACCEPTANCE = stage
        build.APP_VERSION = "1.1.0"
        manifest = build.HERE / "AndroidManifest.xml"
        manifest.write_text(manifest.read_text().replace('"13"', '"12"').replace('"1.1.1"', '"1.1.0"'))
        # Only redirect the emulator's three fixture requests, after release and CDN validation.
        src = build.HERE / "src/io/relayharbor/app/ProbeClient.java"
        marker = "                URI u=URI.create(url);"
        code = src.read_text(encoding="utf8")
        assert code.count(marker) == 1
        src.write_text(code.replace(marker, '''                if(url.contains("/releases/tags/android-1.1.1"))url="http://10.0.2.2:39193/apk-meta";
                if(url.contains("/releases/download/android-1.1.1/"))url="http://10.0.2.2:39193/apk-redirect";
                if(url.equals("https://release-assets.githubusercontent.com/fixture"))url="http://10.0.2.2:39193/apk-data";
''' + marker), encoding="utf8")
        sys.argv = ["build.py", "--abi", "x86_64"]
        build.main()
    (stage / "RelayHarbor-1.1.0-x86_64.apk").replace(stage / "emulator-source-only.apk")
