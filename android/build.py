"""Reproducible tool inputs. Supply a local JDK 17, Android SDK 35, and optionally --fetch."""
import argparse, hashlib, os, re, shutil, subprocess, tempfile, urllib.request, zipfile
from pathlib import Path
from xml.etree import ElementTree

HERE = Path(__file__).resolve().parent
BUILD = HERE.parent / "build"
CACHE = BUILD / "android-tools"
APP_VERSION = ElementTree.parse(HERE/"AndroidManifest.xml").getroot().attrib["{http://schemas.android.com/apk/res/android}versionName"]
if not re.fullmatch(r"[0-9]+(?:\.[0-9]+){1,3}", APP_VERSION):
    raise SystemExit("Invalid Android versionName")
RELEASE = BUILD / "releases" / "android" / APP_VERSION
ACCEPTANCE = BUILD / "acceptance" / "android" / APP_VERSION
VERSION = "2.11.38"
ABI = {
    "arm64-v8a": "8bb175599698c65590a16f58a0398e9ceef7c356a9cc6ba6b75edca007ea72ca",
    "x86_64": "24880b9b776097e2c302c41b05d56d8c629a688fb103de1615eaa929dc46ef4d",
}
GEO = ("geosite.dat", "geoip.metadb", "ASN.mmdb")
EXT = ".exe" if os.name == "nt" else ""

def run(*args):
    subprocess.run([str(s) for s in args], check=True)

def dependency(name, url, checksum, fetch):
    dest = CACHE / name
    if not dest.exists() and fetch:
        tmp = dest.with_suffix(".part")
        with urllib.request.urlopen(url, timeout=90) as r, tmp.open("wb") as out:
            shutil.copyfileobj(r, out)
        if hashlib.sha256(tmp.read_bytes()).hexdigest() != checksum:
            raise SystemExit(f"SHA-256 mismatch: {name}")
        tmp.replace(dest)
    if not dest.exists():
        raise SystemExit(f"Missing {dest}. Use --fetch or provide {url}")
    if hashlib.sha256(dest.read_bytes()).hexdigest() != checksum:
        raise SystemExit(f"SHA-256 mismatch: {name}")
    return dest

def build_fixture(name, source, manifest, t, tools, platform, jar, classes, java, javac, keystore):
    folder=t/name
    folder.mkdir()
    code=folder/"classes"
    code.mkdir()
    shutil.copyfile(HERE/"test"/manifest,folder/"AndroidManifest.xml")
    run(tools/("aapt2"+EXT),"link","-o",folder/"base.apk","--manifest",folder/"AndroidManifest.xml","-I",platform)
    run(javac,"-encoding","UTF-8","--release","8","-cp",os.pathsep.join(map(str,[classes,platform,jar])),
        "-d",code,HERE/"test"/source)
    run(java.with_name("jar"+EXT),"cf",folder/"code.jar","-C",code,".")
    run(java,"-cp",tools/"lib/d8.jar","com.android.tools.r8.D8","--min-api","29","--lib",platform,
        "--classpath",classes,"--output",folder,folder/"code.jar")
    with zipfile.ZipFile(folder/"base.apk","a") as z:
        z.write(folder/"classes.dex","classes.dex")
    run(tools/("zipalign"+EXT),"-f","4",folder/"base.apk",folder/"aligned.apk")
    apk=ACCEPTANCE/(name+".apk")
    run(java,"-jar",tools/"lib/apksigner.jar","sign","--ks",keystore,"--ks-pass","pass:android","--out",apk,folder/"aligned.apk")
    run(java,"-jar",tools/"lib/apksigner.jar","verify",apk)

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--fetch", action="store_true", help="Fetch missing, pinned dependencies")
    parser.add_argument("--abi", choices=[*ABI, "all"], default="arm64-v8a")
    parser.add_argument("--test-apks", action="store_true", help="Also build the separate emulator probe and instrumentation")
    opt = parser.parse_args()
    CACHE.mkdir(parents=True, exist_ok=True)
    ACCEPTANCE.mkdir(parents=True, exist_ok=True)
    sdk = Path(os.environ.get("ANDROID_SDK_ROOT") or os.environ.get("ANDROID_HOME") or CACHE)
    platform = sdk / "platforms/android-35/android.jar"
    tools = sdk / "build-tools/35.0.0"
    if sdk == CACHE:
        platform = CACHE / "android-35/android.jar"
        tools = CACHE / "android-15"
    jdk = os.environ.get("JAVA_HOME") or next(CACHE.glob("jdk-17*"), None)
    if not jdk or not platform.is_file() or not tools.is_dir():
        raise SystemExit("Set JAVA_HOME (JDK 17) and ANDROID_HOME (platform 35, build-tools 35.0.0)")
    java = Path(jdk) / "bin" / ("java"+EXT)
    javac = java.with_name("javac"+EXT)
    jar = dependency("snakeyaml.jar","https://repo.maven.apache.org/maven2/org/yaml/snakeyaml/2.4/snakeyaml-2.4.jar",
        "ef779af5d29a9dde8cc70ce0341f5c6f7735e23edff9685ceaa9d35359b7bb7f",opt.fetch)
    abis = list(ABI) if opt.abi == "all" else [opt.abi]
    deps = {}
    for abi in abis:
        name = f"cmfa-{VERSION}-meta-{abi}-release.apk"
        url = f"https://github.com/MetaCubeX/ClashMetaForAndroid/releases/download/v{VERSION}/{name}"
        deps[abi] = dependency(name, url, ABI[abi], opt.fetch)
    keystore = CACHE / "relayharbor-debug.jks"
    if not keystore.is_file():
        run(java.with_name("keytool"+EXT),"-genkeypair","-keystore",keystore,"-alias","androiddebugkey",
            "-storepass","android","-keypass","android","-dname","CN=RelayHarbor Local Debug","-keyalg","RSA",
            "-keysize","3072","-validity","3650")
    with tempfile.TemporaryDirectory(dir=ACCEPTANCE) as temp:
        t=Path(temp)
        classes=t/"classes"
        classes.mkdir()
        aapt=tools/("aapt2"+EXT)
        run(aapt,"compile","--dir",HERE/"res","-o",t/"res.zip")
        run(aapt,"link","-o",t/"base.apk","--manifest",HERE/"AndroidManifest.xml",
            "-I",platform,"--java",t/"gen",t/"res.zip")
        sources=sorted((HERE/"src").rglob("*.java"))+list((t/"gen").rglob("*.java"))
        run(javac,"-J-Duser.language=en","-encoding","UTF-8","--release","8",
            "-cp",os.pathsep.join(map(str,[platform,jar])),"-d",classes,*sources)
        run(java.with_name("jar"+EXT),"cf",t/"app.jar","-C",classes,".")
        run(javac,"-encoding","UTF-8","-cp",os.pathsep.join(map(str,[jar,classes])),
            "-d",classes,HERE/"test/PolicyTest.java",HERE/"test/ImportTest.java",HERE/"test/WatchTest.java")
        run(java,"-ea","-cp",os.pathsep.join(map(str,[jar,classes])),"io.relayharbor.app.PolicyTest")
        run(java,"-ea","-cp",os.pathsep.join(map(str,[jar,classes])),"io.relayharbor.app.ImportTest")
        run(java,"-ea","-cp",os.pathsep.join(map(str,[jar,classes])),"io.relayharbor.app.WatchTest")
        run(java,"-cp",tools/"lib/d8.jar","com.android.tools.r8.D8","--min-api","29","--lib",platform,
            "--output",t,t/"app.jar",jar)
        if opt.test_apks:
            build_fixture("probe","Probe.java","Probe.xml",t,tools,platform,jar,classes,java,javac,keystore)
            build_fixture("check","DeviceTest.java","AndroidManifest.xml",t,tools,platform,jar,classes,java,javac,keystore)
        out = RELEASE if opt.abi == "all" else ACCEPTANCE
        packages = []
        for abi, source in deps.items():
            apk=t/f"RelayHarbor-{APP_VERSION}-{abi}.apk"
            shutil.copyfile(t/"base.apk",t/"raw.apk")
            with zipfile.ZipFile(source) as src,zipfile.ZipFile(t/"raw.apk","a",zipfile.ZIP_DEFLATED) as z:
                for item in t.glob("classes*.dex"):
                    z.write(item,item.name)
                for name in ("libbridge.so","libclash.so"):
                    path=f"lib/{abi}/{name}"
                    z.writestr(path,src.read(path))
                for name in GEO:
                    path="assets/"+name
                    z.writestr(path,src.read(path))
                z.write(HERE/"NOTICE.md","assets/NOTICE.md")
                z.write(HERE/"COPYING","assets/COPYING")
                z.write(HERE/"Apache-2.0.txt","assets/Apache-2.0.txt")
            run(tools/("zipalign"+EXT),"-f","4",t/"raw.apk",t/"aligned.apk")
            sign=[java,"-jar",tools/"lib/apksigner.jar"]
            run(*sign,"sign","--v4-signing-enabled","false","--ks",keystore,"--ks-pass","pass:android","--out",apk,t/"aligned.apk")
            run(*sign,"verify","--min-sdk-version","29",apk)
            packages.append((apk,hashlib.sha256(apk.read_bytes()).hexdigest()))
        out.mkdir(parents=True,exist_ok=True)
        sums=t/"SHA256SUMS.txt"
        sums.write_bytes("".join(f"{digest}  {apk.name}\n" for apk,digest in packages).encode("ascii"))
        for apk,digest in packages:
            apk.replace(out/apk.name)
            print(out/apk.name,digest)
        sums.replace(out/sums.name)

if __name__=="__main__":
    main()
