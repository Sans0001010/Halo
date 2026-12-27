"""Read-only Windows/macOS source checks. Does not compile or sign an iOS app."""
import json
from pathlib import Path
import plistlib
import re
import struct
from xml.etree import ElementTree

root = Path(__file__).resolve().parent
src = root / "Halo"
project = root / "Halo.xcodeproj"
config = (project / "project.pbxproj").read_text(encoding="utf8")
plist = plistlib.loads((src / "Info.plist").read_bytes())
assert plist["NSLocalNetworkUsageDescription"]
for flag in ("NSAppTransportSecurity", "NSMicrophoneUsageDescription", "NSCameraUsageDescription",
             "NSPhotoLibraryUsageDescription", "NSBluetoothAlwaysUsageDescription", "UIBackgroundModes"):
    assert flag not in plist
assert plist["CFBundleDisplayName"] == "Halo"
identifiers = set(re.findall(r"\b([A-F0-9]{24}) = \{\s*isa = ", config))
assert len(identifiers) == 24 and identifiers == set(re.findall(r"\b[A-F0-9]{24}\b", config))
scheme = ElementTree.parse(project / "xcshareddata/xcschemes/Halo.xcscheme")
for node in scheme.iter("BuildableReference"):
    assert node.attrib["BlueprintIdentifier"] in identifiers
    assert node.attrib["BuildableName"] == "Halo.app"
assert "PBXShellScriptBuildPhase" not in config
assert config.count("IPHONEOS_DEPLOYMENT_TARGET = 18.4;") == 2
assert config.count("INFOPLIST_FILE = Halo/Info.plist;") == 2

icon = src / "Assets.xcassets" / "AppIcon.appiconset"
item = json.loads((icon / "Contents.json").read_text(encoding="utf8"))["images"][0]
png = (icon / item["filename"]).read_bytes()
assert png[:8] == b"\x89PNG\r\n\x1a\n"
assert struct.unpack(">IIBB", png[16:26]) == (1024, 1024, 8, 2)
print("Info.plist, project references, shared Scheme and RGB app icon: OK")

swift = sorted(root.rglob("*.swift"))
assert len(swift) == 4
for filename in src.glob("*.swift"):
    assert f"path = {filename.name};" in config
web = (src / "HaloWebView.swift").read_text(encoding="utf8")
assert "performDefaultHandling" in web and "cancelAuthenticationChallenge" in web
assert ".nonPersistent()" in web and "decisionHandler(.deny)" in web
assert "runOpenPanelWith" in web and "completionHandler(nil)" in web
for forbidden in ("loadFileURL", "evaluateJavaScript", "WKUserScript", "WKScriptMessage",
                  "URLCredential(", "useCredential", "openURL", "loadHTMLString"):
    assert forbidden not in web
endpoint = (src / "HaloEndpoint.swift").read_text(encoding="utf8")
assert "v1/work/speech" not in endpoint
if (root.parent / "web/phone.html").exists():
    page = (root.parent / "web/phone.html").read_text(encoding="utf8")
    for href in re.findall(r'(?:src|href)="/([^"]+)"', page):
        assert f'"{href}"' in endpoint, href
    assert (root.parent / "web/halo.png").read_bytes() == png
    print("Shared phone asset allowlist: OK")
print("Native policy source checks: OK")

try:
    from openstep_parser import OpenStepDecoder
except ImportError:
    print("Optional OpenStep parser unavailable")
else:
    graph = OpenStepDecoder.ParseFromString(config)
    objects = graph["objects"]
    assert set(objects) == identifiers
    targets = objects[graph["rootObject"]]["targets"]
    assert len(targets) == 1
    assert targets[0] == scheme.find(".//BuildableReference").attrib["BlueprintIdentifier"]
    phases = objects[targets[0]]["buildPhases"]
    linked = {objects[objects[identifier]["fileRef"]]["path"]
              for phase in phases for identifier in objects[phase]["files"]}
    assert linked == {file.name for file in src.glob("*.swift")} | {"Assets.xcassets"}
    print("OpenStep project graph: OK")
try:
    from tree_sitter import Language, Parser
    import tree_sitter_swift
except ImportError:
    print("Optional Swift syntax parser unavailable")
else:
    parser = Parser(Language(tree_sitter_swift.language()))
    for file in swift:
        ast = parser.parse(file.read_bytes())
        assert not ast.root_node.has_error, file
    print("Swift syntax trees: OK (4 files)")
print("No binary or device test performed. Build with the iOS SDK on macOS.")
