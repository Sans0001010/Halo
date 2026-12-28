"""Build WinUI, its Rust bridge and the optional Qt utility windows side by side."""
from datetime import datetime
from pathlib import Path
import os
import shutil
import subprocess
import sys
from uuid import uuid4

def ensure_xaml(base, output):
    # Unpackaged publish can omit the PRI and compiled XAML in this SDK.
    compiled=base/"windows"/"Halo"/"bin"/"Release"/"net8.0-windows10.0.22621.0"/"win-x64"
    if (compiled/"Halo.dll").read_bytes()!=(output/"Halo.dll").read_bytes():
        raise RuntimeError("Mismatched WinUI assembly")
    for name in ("App.xbf","MainWindow.xbf","Halo.pri"):
        origin, dest=compiled/name, output/name
        if not dest.exists():
            with dest.open("xb") as file: file.write(origin.read_bytes())
        if not dest.stat().st_size or dest.read_bytes()!=origin.read_bytes():
            raise RuntimeError("Missing or invalid "+name)

def build():
    base=Path(__file__).resolve().parents[1]
    label=datetime.now().strftime("%Y%m%d-%H%M%S")+"-"+uuid4().hex[:6]
    work=base/"build"/label
    work.mkdir(parents=True,exist_ok=False)
    dest=base/"release"/"HaloCompanion"
    if dest.exists():
        dest=dest.with_name("HaloCompanion-"+label)
    env=dict(os.environ,PYINSTALLER_CONFIG_DIR=str(work/"cache"),PYTHONDONTWRITEBYTECODE="1")
    cargo_home=base/"build"/"toolchain-halo"/"cargo"
    if (cargo_home/"bin"/"cargo.exe").is_file():
        env.update(CARGO_HOME=str(cargo_home),RUSTUP_HOME=str(cargo_home.parent/"rustup"),
                   PATH=str(cargo_home/"bin")+os.pathsep+os.environ.get("PATH",""))
    env["CARGO_TARGET_DIR"]=str(base/"build"/"halo-core")
    subprocess.run(["cargo","build","--locked","--release","-j","6"],
                   cwd=base/"crates"/"halo-core",env=env,check=True)
    dll=base/"build"/"halo-core"/"release"/"halo_core.dll"
    from PyInstaller.building.icon import normalize_icon_type
    icon=Path(normalize_icon_type(str(base/"web"/"halo.png"),("ico",),"ico",str(work)))
    output=work/"fluent"
    env.update(DOTNET_CLI_TELEMETRY_OPTOUT="1",DOTNET_NOLOGO="1")
    dotnet=["dotnet","publish","-c","Release","--no-self-contained","-o",str(output),
            "-p:ApplicationIcon="+str(icon)]
    if "--no-restore" in sys.argv: dotnet.append("--no-restore")
    subprocess.run(dotnet,cwd=base/"windows"/"Halo",env=env,check=True)
    ensure_xaml(base,output)
    shutil.copyfile(icon,output/"Halo.ico")
    if (output/"halo_core.dll").read_bytes()!=dll.read_bytes():
        raise RuntimeError("Unexpected WinUI Rust bridge")
    fluent=base/"release"/"HaloFluent"
    if fluent.exists(): fluent=fluent.with_name("HaloFluent-"+label)
    cmd=[sys.executable,"-B","-m","PyInstaller","--windowed","--onedir","--name","Halo",
         "--specpath",str(work),"--workpath",str(work/"temp"),"--distpath",str(work/"dist"),
         "--icon",str(base/"web/halo.png"),"--noupx","--log-level","WARN"]
    cmd.extend(["--add-binary",str(dll)+";."])
    for asset in ("halo.png","valley.svg"):
        cmd.extend(["--add-data",str(base/"web"/asset)+";web"])
    for module in ("torch","onnxruntime","scipy","matplotlib","cv2","pandas","PySide6.QtWebEngineWidgets",
                   "PySide6.QtWebEngineCore","PySide6.QtWebEngineQuick","playwright","IPython","pytest"):
        cmd.extend(["--exclude-module",module])
    cmd.append(str(base/"HaloApp.py"))
    subprocess.run(cmd,cwd=base,env=env,check=True)
    bundle=work/"dist"/"Halo"
    for f in bundle.rglob("*"):
        if f.suffix in (".html",".js",".sqlite3",".key",".onnx",".safetensors") or "webengine" in f.name.lower():
            raise ValueError("Unexpected bundle content: "+f.name)
    shutil.copytree(bundle,dest)
    shutil.copytree(output,fluent)
    print("Windows client ready",fluent/"Halo.exe","and utilities",dest/"Halo.exe")

if __name__=="__main__":
    build()
