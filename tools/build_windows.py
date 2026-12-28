"""Build the Qt Windows client only. Use a new directory for every build."""
from datetime import datetime
from pathlib import Path
import os
import shutil
import subprocess
import sys
from uuid import uuid4

def build():
    base=Path(__file__).resolve().parents[1]
    label=datetime.now().strftime("%Y%m%d-%H%M%S")+"-"+uuid4().hex[:6]
    work=base/"build"/label
    work.mkdir(parents=True,exist_ok=False)
    dest=base/"release"/"HaloAssistant"
    if dest.exists():
        dest=dest.with_name("HaloAssistant-"+label)
    env=dict(os.environ,PYINSTALLER_CONFIG_DIR=str(work/"cache"),PYTHONDONTWRITEBYTECODE="1")
    cmd=[sys.executable,"-B","-m","PyInstaller","--windowed","--onedir","--name","Halo",
         "--specpath",str(work),"--workpath",str(work/"temp"),"--distpath",str(work/"dist"),
         "--icon",str(base/"web/halo.png"),"--noupx","--log-level","WARN"]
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
    print("Windows client ready",dest/"Halo.exe")

if __name__=="__main__":
    build()
