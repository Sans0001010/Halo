"""Local answers from the current question and explicitly supplied, transient Q/A pairs."""
from importlib.util import find_spec
from pathlib import Path
import json
import os
import secrets
import subprocess
import sys
import threading

from tools.text_files import FOLDER, FILES
from local_qwen import validate_context


class LocalWriter:
    def __init__(self):
        self.proc = None
        self.lock = threading.Lock()
        self.answer = self.error = ""
        # A short-lived identifier survives polling, but never an app restart.
        # Stay within the exact integer range of clients using JSON numbers.
        self.generation = secrets.randbits(48)
        self.completed_generation = None
        try:
            self.available = bool(find_spec("torch") and find_spec("local_qwen") and
                                  all((FOLDER/n).stat().st_size == size for n,(size,_) in FILES.items()))
        except OSError:
            self.available = False

    def view(self):
        with self.lock:
            return dict(available=self.available, supports_context=True, busy=self.proc is not None,
                        generation=self.generation, answer=self.answer, error=self.error)

    def answer_for_speech(self, generation):
        with self.lock:
            if (type(generation) is not int or generation != self.generation or
                    generation != self.completed_generation or self.proc is not None or
                    self.error or not self.answer.strip()):
                raise ValueError("当前回答已变化、已停止或尚未完成。")
            return self.answer

    def stop(self, clear=False):
        with self.lock:
            self.generation += 1
            self.completed_generation = None
            job, self.proc = self.proc, None
            if job is not None:
                try:
                    job.terminate()
                except OSError:
                    pass
                self.error = "本次生成已停止。"
            if clear:
                self.answer = self.error = ""

    def ask(self, prompt, context=None):
        if type(prompt) is not str or not 1 <= len(prompt.strip()) <= 160 or len(prompt)>160:
            raise ValueError("请输入 1 到 160 个字。")
        # Snapshot the caller's exact selection. No references to the Life store or to past jobs.
        request = {"text": prompt.strip(), "context": validate_context(context)}
        payload = json.dumps(request, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        with self.lock:
            if self.proc is not None:
                raise ValueError("请先停止上一次生成。")
            if not self.available:
                raise ValueError("未找到本地模型。你仍可在今天页使用指令。")
            try:
                exe = Path(sys.executable).with_name("python.exe")
                job = subprocess.Popen([str(exe),"-B","-E","-X","utf8",str(Path(__file__).resolve()),"--worker"],
                                       cwd=Path(__file__).parent, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                       stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW,
                                       env={k:v for k,v in os.environ.items() if k.upper() in
                                            {"SYSTEMROOT","WINDIR","TEMP","TMP","LOCALAPPDATA","APPDATA","USERPROFILE",
                                             "PROGRAMFILES","PATH","SYSTEMDRIVE","HOMEDRIVE","HOMEPATH"}})
            except OSError:
                raise ValueError("本机无法启动问答。请使用今天页的指令。") from None
            self.proc = job
            self.generation += 1
            self.completed_generation = None
            self.answer = self.error = ""
            threading.Thread(target=self._collect, args=(job, payload), daemon=True).start()

    def _collect(self, job, payload):
        answer, error = "", "模型未能完成，请检查文件或换一句短问题。"
        try:
            out,_ = job.communicate(payload, timeout=95)
            if job.returncode==0:
                response = json.loads(out)
                if isinstance(response,str) and response.strip():
                    answer,error=response.strip()[:1600],""
        except subprocess.TimeoutExpired:
            job.kill()
            job.communicate()
            error="本机生成超时，请缩短问题后再试。"
        except (ValueError, OSError, subprocess.SubprocessError):
            pass
        finally:
            with self.lock:
                if self.proc is job:
                    self.proc = None
                    self.answer,self.error=answer,error
                    self.completed_generation = self.generation if answer and not error else None


def worker():
    from tools.text_files import check
    raw = sys.stdin.buffer.read(65537)
    if len(raw) > 65536:
        raise ValueError("输入过长。")
    request = json.loads(raw)
    if type(request) is str:  # A host started before this upgrade may still send a string.
        request = {"text": request, "context": []}
    if (type(request) is not dict or set(request) != {"text", "context"} or
            type(request["text"]) is not str or not 1 <= len(request["text"]) <= 160):
        raise ValueError("问答输入无效。")
    context = validate_context(request["context"])
    for name in FILES:
        check(name, FOLDER/name)
    from local_qwen import Brain
    result=Brain(FOLDER).answer(request["text"], lambda: False, context=context)
    print(json.dumps(result.split("</think>")[-1].split("<think>")[0].strip()))


if __name__ == "__main__" and sys.argv[1:] == ["--worker"]:
    worker()
