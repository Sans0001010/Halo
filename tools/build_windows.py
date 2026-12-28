"""Build one WinUI client and its shared Rust host and desktop library."""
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
    env=dict(os.environ,PYTHONDONTWRITEBYTECODE="1")
    cargo_home=base/"build"/"toolchain-halo"/"cargo"
    if (cargo_home/"bin"/"cargo.exe").is_file():
        env.update(CARGO_HOME=str(cargo_home),RUSTUP_HOME=str(cargo_home.parent/"rustup"),
                   PATH=str(cargo_home/"bin")+os.pathsep+os.environ.get("PATH",""))
    env["CARGO_TARGET_DIR"]=str(base/"build"/"halo-core")
    cargo = shutil.which("cargo.exe", path=env["PATH"])
    if not cargo:
        raise FileNotFoundError("需要 Rust MSVC 工具链，请核对本项目的 Cargo 路径。")
    subprocess.run([cargo,"build","--locked","--release","-j","6"],
                   cwd=base/"crates"/"halo-core",env=env,check=True)
    dll=base/"build"/"halo-core"/"release"/"halo_core.dll"
    from PIL import Image
    icon=work/"Halo.ico"
    with Image.open(base/"web"/"halo.png") as source:
        source.save(icon,format="ICO",sizes=[(n,n) for n in (16,24,32,48,64,128,256)])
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
    fluent=base/"release"/"HaloConnect"
    if fluent.exists(): fluent=fluent.with_name("HaloConnect-"+label)
    shutil.copytree(output,fluent)
    print("Windows client ready",fluent/"Halo.exe")

if __name__=="__main__":
    build()
