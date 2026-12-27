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
assert len(identifiers) == len(re.findall(r"\b[A-F0-9]{24} = \{\s*isa = ", config))
assert identifiers == set(re.findall(r"\b[A-F0-9]{24}\b", config))
scheme = ElementTree.parse(project / "xcshareddata/xcschemes/Halo.xcscheme")
for node in scheme.iter("BuildableReference"):
    assert node.attrib["BlueprintIdentifier"] in identifiers
    assert node.attrib["BuildableName"] in {"Halo.app", "HaloUITests.xctest"}
testable = scheme.find(".//TestableReference")
assert testable is not None and testable.attrib["skipped"] == "NO"
assert testable.find("BuildableReference").attrib["BlueprintName"] == "HaloUITests"
assert 'SUPPORTED_PLATFORMS = iphonesimulator;' in config
assert 'TEST_TARGET_NAME = Halo;' in config
assert "PBXShellScriptBuildPhase" not in config
assert config.count("IPHONEOS_DEPLOYMENT_TARGET = 18.4;") == 2
assert config.count("INFOPLIST_FILE = Halo/Info.plist;") == 2

icon = src / "Assets.xcassets" / "AppIcon.appiconset"
item = json.loads((icon / "Contents.json").read_text(encoding="utf8"))["images"][0]
png = (icon / item["filename"]).read_bytes()
assert png[:8] == b"\x89PNG\r\n\x1a\n"
assert struct.unpack(">IIBB", png[16:26]) == (1024, 1024, 8, 2)
print("Info.plist, project references, shared Scheme and RGB app icon: OK")

ui = root / "HaloUITests"
swift = [*src.glob("*.swift"), *ui.glob("*.swift"), *root.glob("Checks/*.swift")]
assert len(swift) == 6
for filename in (*src.glob("*.swift"), *ui.glob("*.swift")):
    assert f"path = {filename.name};" in config
app = (src / "HaloApp.swift").read_text(encoding="utf8")
client = (src / "HaloClient.swift").read_text(encoding="utf8")
demo = (src / "HaloDemo.swift").read_text(encoding="utf8")
endpoint = (src / "HaloEndpoint.swift").read_text(encoding="utf8")
tests = (ui / "HaloUITests.swift").read_text(encoding="utf8")
for forbidden in ("WebKit", "WKWebView", "evaluateJavaScript", "loadHTMLString",
                  "URLCredential(", "useCredential", "openURL", "AVCapture", "AVAudio"):
    assert forbidden not in app + endpoint + client + demo
for required in ("performDefaultHandling", "cancelAuthenticationChallenge", "completionHandler(nil)",
                 "URLSessionConfiguration.ephemeral", "urlCache = nil", "httpCookieStorage = nil",
                 "urlCredentialStorage = nil", "allowsCellularAccess = false",
                 "invalidateAndCancel", "session.data(for: request)"):
    assert required in client
assert all(header in endpoint for header in ("Origin", "Authorization", "X-Control-Epoch", "X-Request-ID"))
assert set(re.findall(r'"(/v1/[^"]*)"', endpoint)) == {
    "/v1/pair", "/v1/state", "/v1/voice/preview", "/v1/playback/stop",
    "/v1/audio/volume", "/v1/audio/profiles/", "/v1/work/life"
}
assert demo.startswith("#if targetEnvironment(simulator)") and demo.strip().endswith("#endif")
assert all(word not in demo for word in ("URLSession", "URLRequest", "UserDefaults", "FileManager"))
assert "-HaloSimulatorDemo" in client and "-HaloSimulatorDemo" in tests
assert client.index("if let fixture") < client.index("URLSessionConfiguration.ephemeral")
assert "XCUIScreen.main.screenshot()" in tests and ".keepAlways" in tests
for name in re.findall(r'(?:press|checkLabel)\("([^"]+)"', tests):
    template = re.sub(r"^(userMessage|answer)-0$", r"\1-\\(i)", name)
    assert 'accessibilityIdentifier("' + template.removesuffix("lesson") + '"' in app, name
assert 'capture("07-Chat")' in tests and 'capture("08-Empty")' in tests
assert 'send(.chat(draft, shared.current, temporary))' in app
assert 'preferredColorScheme(.light)' not in app
print("Native SwiftUI, URLSession, simulator fixture and UI test source checks: OK")

try:
    from openstep_parser import OpenStepDecoder
except ImportError:
    print("Optional OpenStep parser unavailable")
else:
    graph = OpenStepDecoder.ParseFromString(config)
    objects = graph["objects"]
    assert set(objects) == identifiers
    targets = objects[graph["rootObject"]]["targets"]
    assert len(targets) == 2
    target_map = {objects[t]["name"]: t for t in targets}
    assert set(target_map) == {"Halo", "HaloUITests"}
    for node in scheme.iter("BuildableReference"):
        assert node.attrib["BlueprintIdentifier"] == target_map[node.attrib["BlueprintName"]]
    for name, folder in (("Halo", src), ("HaloUITests", ui)):
        phases = objects[target_map[name]]["buildPhases"]
        linked = {objects[objects[identifier]["fileRef"]]["path"]
                  for phase in phases for identifier in objects[phase]["files"]}
        expected = {file.name for file in folder.glob("*.swift")}
        if name == "Halo":
            expected.add("Assets.xcassets")
        assert linked == expected
    dependency, = objects[target_map["HaloUITests"]]["dependencies"]
    assert objects[dependency]["target"] == target_map["Halo"]
    print("OpenStep project graph, 2 targets and UI test dependency: OK")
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
    print(f"Swift syntax trees: OK ({len(swift)} files)")
print("No binary or device test performed. Build with the iOS SDK on macOS.")
