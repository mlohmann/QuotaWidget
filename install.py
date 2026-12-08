"""Build and install Quota Monitor for the current macOS user."""
import argparse
import os
import platform
import plistlib
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

SOURCE = Path(__file__).resolve().parent
APP_ID = "local.randomai.QuotaMonitor"
WIDGET_ID = APP_ID + ".Widget"
DEST = Path.home() / "Applications/Quota Monitor.app"
LABEL = APP_ID + ".refresh"


def plist(path, values):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(plistlib.dumps(values))


def run(*args):
    subprocess.run(args, check=True)


def build_app(stage):
    app = stage / DEST.name
    widget = app / "Contents/PlugIns/QuotaWidget.appex"
    for bundle, identifier, executable, kind in ((app, APP_ID, "QuotaMonitor", "APPL"), (widget, WIDGET_ID, "QuotaWidget", "XPC!")):
        info = dict(CFBundleIdentifier=identifier, CFBundleExecutable=executable, CFBundleName="Quota Monitor",
                    CFBundleDisplayName="Quota Monitor", CFBundleVersion="1", CFBundleShortVersionString="1.0",
                    CFBundlePackageType=kind, CFBundleInfoDictionaryVersion="6.0", LSMinimumSystemVersion="14.0")
        options = []
        if bundle == widget:
            info["NSExtension"] = {"NSExtensionPointIdentifier": "com.apple.widgetkit-extension"}
            options = ["-application-extension", "-Xlinker", "-e", "-Xlinker", "_NSExtensionMain"]
        plist(bundle / "Contents/Info.plist", info)
        binary = bundle / "Contents/MacOS" / executable
        binary.parent.mkdir(parents=True)
        run("xcrun", "swiftc", "-parse-as-library", "-target", platform.machine() + "-apple-macos14.0",
            SOURCE / "Shared.swift", SOURCE / ("Widget.swift" if bundle == widget else "App.swift"), *options, "-o", binary)
    resources = app / "Contents/Resources"
    resources.mkdir()
    shutil.copy2(SOURCE / "refresh.py", resources)
    entitlements = stage / "widget.plist"
    plist(entitlements, {"com.apple.security.app-sandbox": True,
                         "com.apple.security.temporary-exception.files.home-relative-path.read-only": ["/Library/Application Support/QuotaWidget/"]})
    run("codesign", "--force", "--sign", "-", "--entitlements", entitlements, widget)
    run("codesign", "--force", "--sign", "-", app)
    run("codesign", "--verify", "--deep", "--strict", app)
    return app


def main(argv=None):
    parser = argparse.ArgumentParser(description="Build and install Quota Monitor for macOS.")
    parser.add_argument("--setup", action="store_true", help="Run the interactive service setup walkthrough before installing.")
    parser.add_argument("--build-only", action="store_true", help="Build and verify the bundle in a temporary directory without installing.")
    args = parser.parse_args(argv)

    if args.setup:
        import setup
        if setup.run_setup() is None:
            return 1

    with tempfile.TemporaryDirectory() as directory:
        app = build_app(Path(directory))
        if args.build_only:
            print("Build and codesign verification succeeded.")
            return 0
        DEST.parent.mkdir(exist_ok=True)
        if DEST.exists():
            current = plistlib.loads((DEST / "Contents/Info.plist").read_bytes())
            if current.get("CFBundleIdentifier") != APP_ID:
                raise SystemExit("An unrelated app already uses this name.")
            subprocess.run(["pkill", "-x", "QuotaMonitor"], stderr=subprocess.DEVNULL)
            shutil.rmtree(DEST)
        shutil.copytree(app, DEST)
        run("codesign", "--verify", "--deep", "--strict", DEST)

    agent = Path.home() / "Library/LaunchAgents" / (LABEL + ".plist")
    plist(agent, {"Label": LABEL, "ProgramArguments": [str(DEST / "Contents/MacOS/QuotaMonitor"), "--refresh"],
                  "StartInterval": 900, "RunAtLoad": True})
    domain = "gui/" + str(os.getuid())
    subprocess.run(["launchctl", "bootout", domain + "/" + LABEL], stderr=subprocess.DEVNULL)
    run("launchctl", "bootstrap", domain, agent)
    run("open", DEST)
    return 0


if __name__ == "__main__":
    sys.exit(main())
