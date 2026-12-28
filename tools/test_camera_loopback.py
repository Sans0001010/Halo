"""Optional offline acceptance check. Localhost and generated video only, no physical inputs."""
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
import socket
import struct
import subprocess
import sys
import threading
import time
import re

import imageio_ffmpeg
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import device_links as bridge


def test():
    # Generate short baseline H.264 slices that fit single RTP packets.
    raw=subprocess.check_output([imageio_ffmpeg.get_ffmpeg_exe(),"-loglevel","error","-f","lavfi",
        "-i","color=c=blue:size=160x96:rate=12","-frames:v","60","-pix_fmt","yuv420p",
        "-c:v","libx264","-profile:v","baseline","-preset","ultrafast","-tune","zerolatency",
        "-g","6","-f","h264","pipe:1"],timeout=12)
    units=[x for x in re.split(rb"\x00\x00\x00?\x01",raw) if x]
    methods=[]
    with closing(socket.socket()) as local:
        local.bind(("127.0.0.1",0));local.listen(1);local.settimeout(10)
        url="rtsp://127.0.0.1:%d/stream2"%local.getsockname()[1]

        def server():
            try:
                with local.accept()[0] as peer:
                    peer.settimeout(5)
                    with peer.makefile("rb") as incoming:
                        while True:
                            line=incoming.readline()
                            if not line:return
                            op=line.split()[0].decode()
                            methods.append(op)
                            headers={}
                            while (row:=incoming.readline().strip()):
                                k,v=row.decode().split(":",1);headers[k.lower()]=v.strip()
                            body=""
                            extra=""
                            if op=="OPTIONS":
                                extra="Public: OPTIONS, DESCRIBE, SETUP, PLAY, TEARDOWN\r\n"
                            elif op=="DESCRIBE":
                                extra="Content-Type: application/sdp\r\nContent-Base: "+url+"/\r\n"
                                body=("v=0\r\no=- 0 0 IN IP4 127.0.0.1\r\ns=Halo\r\nt=0 0\r\na=control:*\r\n"
                                      "m=video 0 RTP/AVP 96\r\na=rtpmap:96 H264/90000\r\na=control:trackID=0\r\n")
                            elif op=="SETUP":
                                assert "TCP" in headers["transport"]
                                extra="Transport: RTP/AVP/TCP;unicast;interleaved=0-1\r\nSession: 1234\r\n"
                            elif op=="PLAY":
                                extra="Session: 1234\r\n"
                            else:return
                            peer.sendall(("RTSP/1.0 200 OK\r\nCSeq: "+headers["cseq"]+"\r\n"+extra+
                                          "Content-Length: "+str(len(body))+"\r\n\r\n"+body).encode())
                            if op=="PLAY":break
                        tick=90000
                        for i,unit in enumerate(units):
                            end=(unit[0]&31) in (1,5)
                            payload=struct.pack("!BBHII",128,224 if end else 96,i+1,tick,124)+unit
                            peer.sendall(b"$\x00"+struct.pack("!H",len(payload))+payload)
                            if end:
                                tick+=7500
                                time.sleep(.04)
            except (OSError,TimeoutError):
                return
        worker=threading.Thread(target=server,daemon=True)
        worker.start()
        ready=[];seen=[]
        class Complete(Exception):pass
        def collect(width,height,pixels):
            assert (width,height)==(160,96)
            data=bridge.base64.b64decode(pixels,validate=True)
            assert len(data)==width*height*4 and data[0]>210 and data[2]<20
            seen.append(1)
            if len(seen)==3:raise Complete()
        try:
            with patch.object(bridge,"camera_url",return_value=url):
                bridge.preview({},lambda:ready.append(1),collect)
        except Complete:
            pass
        worker.join(2)
        assert ready==[1] and len(seen)==3 and "PLAY" in methods
        print("OK: loopback RTSP/TCP synthetic H.264, three decoded blue BGRA frames, clean stop")

if __name__=="__main__":
    test()
