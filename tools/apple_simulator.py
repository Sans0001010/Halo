"""Select an existing, shut-down iPhone on an ephemeral GitHub macOS worker."""
import json
import os
import re
import subprocess
import uuid


def choose(devices):
    options=[]
    for runtime, entries in devices.items():
        match = re.fullmatch(r"com\.apple\.CoreSimulator\.SimRuntime\.iOS-([0-9-]+)", runtime)
        if not match:
            continue
        version = tuple(map(int, match[1].split("-")))
        if version < (18,4):
            continue
        for item in entries:
            name = item["name"]
            if (not item.get("isAvailable") or not name.startswith("iPhone ")
                    or item.get("state") != "Shutdown"):
                continue
            options.append((version, bool(re.fullmatch(r"iPhone \d+",name)), name,
                            str(uuid.UUID(item["udid"]))))
    if not options:
        raise SystemExit("No available iPhone simulator with iOS >= 18.4 on this runner.")
    return max(options)


if __name__ == "__main__":
    if os.environ.get("GITHUB_ACTIONS") != "true" or os.environ.get("RUNNER_OS") != "macOS":
        raise SystemExit("This selector is for hosted macOS CI. Use Xcode's run destination on a Mac.")
    data = subprocess.check_output(["xcrun","simctl","list","devices","available","-j"])
    version,_,name,device = choose(json.loads(data)["devices"])
    message = f"Halo · {name} · iOS {'.'.join(map(str,version))} Simulator"
    print(message)
    with open(os.environ["GITHUB_ENV"],"a") as f:
        print("HALO_SIMULATOR="+device.upper(),file=f)
    with open(os.environ["GITHUB_STEP_SUMMARY"],"a") as f:
        print("### "+message,file=f)
        print("Synthetic fixtures only. No home data, device connection or development team.", file=f)
