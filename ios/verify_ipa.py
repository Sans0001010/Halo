"""Inspect a local Halo iPhone build without extracting or executing the app."""
import argparse
import hashlib
import plistlib
import stat
import struct
import zipfile
from pathlib import Path


def check(value, message):
    if not value:
        raise ValueError(message)


def inspect_ipa(file):
    with zipfile.ZipFile(file) as z:
        names = z.namelist()
        check(len(names) == len(set(names)) and len(names) < 1000, "Unexpected archive layout")
        check(sum(e.file_size for e in z.infolist()) < 70_000_000, "Unexpected size")
        for entry in z.infolist():
            name = entry.filename
            check((name == "Payload/" or name.startswith("Payload/Halo.app/"))
                  and ".." not in name and "\\" not in name
                  and not stat.S_ISLNK(entry.external_attr >> 16), "Unexpected path")
            check(not any(x in name for x in ("_CodeSignature", "embedded.mobileprovision",
                      ".p12", ".p8", ".cer", ".pem", ".sqlite", "/SC_Info/")), "Unexpected embedded data")
        check(z.testzip() is None, "IPA integrity check failed")
        base = "Payload/Halo.app/"
        info = plistlib.loads(z.read(base + "Info.plist"))
        check(info["CFBundleIdentifier"] == "local.halo.companion"
              and info["CFBundleExecutable"] == "Halo", "Wrong bundle")
        check(info["DTPlatformName"] == "iphoneos" and info["UIDeviceFamily"] == [1]
              and info["MinimumOSVersion"] == "18.4", "Wrong target")
        check(not set(info).intersection({"NSMicrophoneUsageDescription", "NSCameraUsageDescription",
              "NSLocationWhenInUseUsageDescription"}), "Review new permissions")
        check(z.getinfo(base + "Halo").external_attr >> 16 & stat.S_IXUSR, "Not executable")
        check(z.getinfo(base + "Assets.car").file_size > 0, "Missing resources")
        exe = z.read(base + "Halo")
        magic, cpu, _, kind, count, length, _, _ = struct.unpack_from("<8I", exe)
        check((magic, cpu, kind) == (0xfeedfacf, 0x100000c, 2), "Expected an arm64 executable")
        pos, platform = 32, None
        for _ in range(count):
            command, size = struct.unpack_from("<II", exe, pos)
            check(8 <= size <= len(exe) - pos, "Invalid Mach-O command")
            if command == 0x32:
                platform = struct.unpack_from("<I", exe, pos + 8)[0]
            check(command != 0x1d, "Unexpected code signature")
            pos += size
        check(pos == 32 + length and platform == 2, "Expected a physical iOS target")
        return info


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ipa", type=Path)
    parser.add_argument("--sha256", help="Compare with a SHA-256 digest from the build summary")
    args = parser.parse_args()
    with args.ipa.open("rb") as f:
        digest = hashlib.file_digest(f, "sha256").hexdigest()
        if args.sha256:
            check(digest == args.sha256.lower(), "Digest mismatch")
        f.seek(0)
        info = inspect_ipa(f)
    print("Halo", info["CFBundleShortVersionString"], "build", info["CFBundleVersion"],
          "arm64 iPhoneOS", info["MinimumOSVersion"], "SDK", info["DTSDKName"], "unsigned")
    print(digest, args.ipa.name)


if __name__ == "__main__":
    main()
