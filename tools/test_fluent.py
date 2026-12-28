"""Real WinUI + Rust + loopback host. Temporary profile, synthetic voice, weather and GPT.
Run with the same Cargo environment as build_windows.py. Never open recording hardware.
"""
from datetime import datetime
import os,sys,subprocess,shutil,tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from contextlib import ExitStack
import time
base=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(base))
from host import Host,Server
from playback import DemoAudio
from audio_adapter import LivePCM
import struct, math

class ProofSpeaker(DemoAudio):
    """A virtual renderer. Never constructs a real output endpoint."""
    def __init__(self):
        self.outcomes=[]

    def play(self, device_id, wav, reference, gain, stop, started):
        if not isinstance(wav, LivePCM):
            return super().play(device_id,wav,reference,gain,stop,started)
        assert device_id=="sim-speaker" and gain()==4
        started()
        end=time.monotonic()+4
        while not stop.wait(.01) and time.monotonic()<end:
            halo_core.render_reference(wav[:].tobytes(),24000)
            if wav.finished:break
        state="stopped" if stop.is_set() else "completed"
        self.outcomes.append(state)
        return state
from storage import Store
import halo_core

def run():
    dest=base/"evidence"/"chat"/datetime.now().strftime("fluent-%Y%m%d-%H%M%S")
    dest.mkdir(parents=True,exist_ok=False)
    print(dest,flush=True)
    with ExitStack() as stack:
        temp=Path(stack.enter_context(tempfile.TemporaryDirectory(dir=base/"build")))
        server=Server(port=0)
        speaker=ProofSpeaker()
        host=Host(temp/"profile",server.origin,active=lambda:True,adapter=speaker,
            voice=SimpleNamespace(name="无声",phrase="合成测试",clips={"preview":b"x"}))
        host.cloud.budget.save_key("sk-fake")
        host.cloud.budget.use_provider()
        host.cloud.has_ws=True
        host.attention.act("set",dict(key="weather",value=True))
        path=temp/"Halo"/"local";path.mkdir(parents=True)
        Store(path/"runtime.sqlite3").save(dict(desktop=host.desktop))
        server.start(host);stack.callback(server.end);stack.callback(host.revoke)
        other=Server(port=0)
        demo=Host(temp/"demo-profile",other.origin,demo=True,active=lambda:True,adapter=DemoAudio(),
            voice=SimpleNamespace(name="合成",phrase="测试",clips={"preview":b"x"}))
        demo_folder=temp/"Halo"/"demo"
        demo_folder.mkdir(parents=True)
        Store(demo_folder/"runtime.sqlite3").save(dict(desktop=demo.desktop))
        other.start(demo);stack.callback(other.end);stack.callback(demo.revoke)
        actual=halo_core.call
        def data(op,**fields):
            if op=="weather":
                return dict(facts="上海 7°C\nOpen-Meteo",card=dict(title="上海",condition="晴",temperature="7°",when="今天  12/28",
                         detail="最高 11°   最低 3°    降水概率 0%",updated="11:30"))
            return actual(op,**fields)
        def respond(key,body,emit):
            msg=("出门走走正好。早晚有点冷，带件挡风的外套，伞可以留在家里。" if "Open-Meteo" in str(body)
                 else "接着上轮的话题，先用一根线画出树干的走向。枝条从哪里分开，树冠又朝哪边长？" if len(body["input"])>1
                 else "先选一个眼前的东西，画五分钟就好。\n\n- **轮廓**　试着一笔画完。\n- **明暗**　找出最暗的那一块。")
            emit(msg[:5]);time.sleep(.12);return dict(text=msg,cost_micros=500)
        stack.enter_context(patch("halo_core.call",side_effect=data))
        stack.enter_context(patch("gpt_text.TextTurn.run",side_effect=respond))
        voice_calls=[]
        def fake_voice(client,key,pcm,output,*,context,on_text):
            voice_calls.append(len(pcm))
            if len(voice_calls)>=6:
                output(struct.pack("<2400h",*(int(650*math.sin(i*.022)) for i in range(2400))))
            if len(voice_calls) in (2,4,6):
                on_text("旧回复")
                if not client._interrupted.wait(6):
                    raise ValueError("interruption was not received")
                on_text("late")
                return dict(text="",interrupted=True,cost_micros=600)
            return dict(text="模拟回答",cost_micros=700)
        stack.enter_context(patch("gpt_realtime.RealtimeTurn.run",new=fake_voice))
        stack.enter_context(patch("attention_windows.sample_context",return_value={"kind":"normal","idle":15}))
        crate=temp/"probe";crate.mkdir()
        for f in ("Cargo.toml","Cargo.lock"):shutil.copyfile(base/"crates"/"halo-core"/f,crate/f)
        shutil.copytree(base/"crates"/"halo-core"/"src",crate/"src")
        def replace(file,old,new):
            p=crate/file
            s=p.read_text(encoding="utf8")
            assert old in s
            p.write_text(s.replace(old,new),encoding="utf8")
        for f in ("Cargo.lock","Cargo.toml"):replace(f,'name = "halo-core"','name = "halo-proof"')
        replace("src/lib.rs","Ok(json!(1))",'Ok(json!("isolated"))')
        replace("src/desktop.rs","127.0.0.1:8865",f"127.0.0.1:{server.server_port}")
        replace("src/desktop.rs",'"LOCALAPPDATA"','"HALO_PROOF_HOME"')
        replace("src/desktop.rs","127.0.0.1:8866",f"127.0.0.1:{other.server_port}")
        replace("src/capture.rs","record(v)?","simulated(v)?")
        with (crate/"src"/"capture.rs").open("a",encoding="utf8") as stub:
            stub.write("""
fn simulated(v:&Value)->Result<Vec<u8>,&'static str>{
    if v["op"]=="overlap" {
        static LISTENS: AtomicU64 = AtomicU64::new(0);
        let listen=LISTENS.fetch_add(1,SeqCst);
        if listen==3 { std::thread::sleep(Duration::from_millis(210)); }
        if listen==2 || listen>=4 {
            while v["serial"].as_u64()==Some(SERIAL.load(SeqCst)){
                std::thread::sleep(Duration::from_millis(10));
            }
            return Err(END);
        }
        let mut watch=super::desktop::Monitor::new(v)?;
        let frame:Vec<i16>=(0..960).map(|i|((i as f32*0.14).sin()*2200.) as i16).collect();
        let mut out=vec![];
        for _ in 0..6 { let (clean,_)=watch.filter(&frame)?; out.extend(clean.iter().flat_map(|x|x.to_le_bytes())); }
        return Ok(out)
    }
    Ok(vec![0u8;16000])
}
""")
        replace("src/capture.rs","fn valid(v: &Value) -> bool {","fn valid(_: &Value) -> bool { true }\nfn unused_check(v:&Value)->bool {")
        env=dict(os.environ,HALO_PROOF_HOME=str(temp),HALO_PROOF_DEST=str(dest),CARGO_TARGET_DIR=str(base/"build"/"halo-core"),
                 DOTNET_CLI_TELEMETRY_OPTOUT="1",DOTNET_NOLOGO="1")
        cargo_home=base/"build"/"toolchain-halo"/"cargo"
        if (cargo_home/"bin"/"cargo.exe").is_file():
            env.update(CARGO_HOME=str(cargo_home),RUSTUP_HOME=str(cargo_home.parent/"rustup"),
                       PATH=str(cargo_home/"bin")+os.pathsep+os.environ.get("PATH",""))
        cargo=shutil.which("cargo.exe",path=env["PATH"])
        if not cargo: raise FileNotFoundError("未找到 Cargo。")
        with (dest/"build.txt").open("wb") as log:
            def cmd(command,cwd):
                subprocess.run(command,cwd=cwd,check=True,env=env,stdout=log,stderr=subprocess.STDOUT)
            cmd([cargo,"build","--release","--locked","--offline"],crate)
            lib=base/"build"/"halo-core"/"release"/"halo_proof.dll"
            cmd(["dotnet","build","-c","Proof","--no-restore","-p:HaloCorePath="+str(lib)],base/"windows"/"Halo")
        exe=next((base/"windows"/"Halo"/"bin"/"Proof").rglob("Halo.exe"))
        for is_demo in (False,True):
            folder=dest/"demo" if is_demo else dest
            folder.mkdir(exist_ok=True)
            proc=subprocess.run([str(exe)]+(["--demo"] if is_demo else []),cwd=temp,env=dict(env,HALO_PROOF_DEST=str(folder)),timeout=65)
            result=folder/"result.txt";text=result.read_text(encoding="utf8") if result.exists() else ""
            print(proc.returncode,text[-1150:])
            assert proc.returncode==0 and text.rstrip().endswith("OK  finished")
        assert voice_calls==[16000,16000,11520,16000,11520,16000,11520],voice_calls
        assert speaker.outcomes==["stopped","completed"],speaker.outcomes
        assert host.sound.profiles.get("open") and not demo.sound.profiles
if __name__=="__main__":run()
