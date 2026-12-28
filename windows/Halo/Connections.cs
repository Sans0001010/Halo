using System.Diagnostics;
using System.Text.Json;
using System.Text.Json.Nodes;
using System.Runtime.InteropServices.WindowsRuntime;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;
using Microsoft.UI.Xaml.Media.Imaging;
using Microsoft.UI.Xaml.Automation;
namespace Halo;

public sealed partial class MainWindow {
    const string CallbackUrl="http://localhost:8879/oura/callback";
    const string PortalUrl="https://cloud.ouraring.com/oauth/applications";
    Process? connector;
    bool hasRing,hasCamera,previewOn,streaming;
    JsonNode? sleepResult;
    string deviceAction="",linkNote="";
    WriteableBitmap? frame;
    Image? monitor;
    long connectionId;
    void BlankVideo(){
        if(monitor!=null)monitor.Source=null;
        monitor=null;frame=null;previewOn=streaming=false;
    }
    static void Terminate(Process? p){
        if(p==null)return;
        try{p.StandardInput.Close();}catch{}
        try{if(!p.HasExited)p.Kill();}catch{}
    }
    void StopConnection(bool clear=false){
        connectionId++;var worker=connector;connector=null;deviceAction="";linkNote="";
        BlankVideo();Terminate(worker);
        if(clear){sleepResult=null;hasRing=hasCamera=false;sleepDay=-1;}
    }
    void StopView(){
        if(!previewOn)return;
        StopConnection();if(Active&&hub=="家")RefreshHub(true);
    }
    async void LoadDeviceStatus(){
        if(Demo||!Active||hub is not ("家" or "睡眠")||connector!=null)return;
        var currentId=connectionId+1;
        await DeviceRun("status");
        if(Active&&currentId==connectionId&&hub=="睡眠"&&hasRing&&linkNote=="")
            await DeviceRun("sleep");
    }
    void Frame(JsonNode data){
        var w=(int)data.N("width");var h=(int)data.N("height");
        if(w is <1 or >640||h is <1 or >360||!previewOn||hub!="家")throw new InvalidDataException();
        var bytes=Convert.FromBase64String(data.S("pixels"));
        if(bytes.Length!=w*h*4)throw new InvalidDataException();
        if(frame==null||frame.PixelWidth!=w||frame.PixelHeight!=h)
            frame=new WriteableBitmap(w,h);
        using(var stream=frame.PixelBuffer.AsStream())stream.Write(bytes);
        frame.Invalidate();
        if(!streaming){streaming=true;RefreshHub(true);}
        if(monitor!=null&&monitor.Source!=frame)monitor.Source=frame;
    }
    async Task DeviceRun(string action,object? profile=null,string client="",string secret=""){
        if(Demo||!Active||connector!=null||hub is not ("家" or "睡眠"))return;
        var camera=action is "connect_camera" or "preview";
        if(camera&&hub!="家")return;
        var epoch=state.S("epoch");long id=++connectionId;
        bool Live()=>id==connectionId&&Active&&state.S("epoch")==epoch;
        var file=System.IO.Path.Combine(Core.Project,"device_links.py");
#if PROOF
        file=System.IO.Path.Combine(Folder,"fixture.py");
#endif
        using var proc=new Process{StartInfo=new ProcessStartInfo("python.exe"){
            UseShellExecute=false,CreateNoWindow=true,WorkingDirectory=Core.Project,
            RedirectStandardInput=true,RedirectStandardOutput=true,RedirectStandardError=true,
            ArgumentList={"-B","-X","utf8",file}
        }};
        try{
            if(!System.IO.File.Exists(file))throw new InvalidOperationException();
            string packet=Seal(JsonSerializer.Serialize(new{epoch,action,client,secret,profile,approved=action!="status",
                confirmed=action is "forget_oura" or "forget_camera"}));
            secret=client="";profile=null;
            connector=proc;deviceAction=action;previewOn=camera;linkNote="";
            RefreshHub(true);
            if(!proc.Start())throw new InvalidOperationException();
            // Never expose decoder errors (they can contain a device URL) in the window or logs.
            _=proc.StandardError.BaseStream.CopyToAsync(Stream.Null);
            await proc.StandardInput.WriteLineAsync(packet);await proc.StandardInput.FlushAsync();
            while(Live()){
                int timeout=action=="connect_oura"?360:camera?(streaming?8:21):action=="sleep"?70:12;
                var line=await proc.StandardOutput.ReadLineAsync().WaitAsync(TimeSpan.FromSeconds(timeout));
                if(!Live())return;
                if(string.IsNullOrEmpty(line)||line.Length>1300000)throw new InvalidDataException();
                var data=JsonNode.Parse(line)!;
                if(data["pixels"]!=null){Frame(data);continue;}
                if(data["oura"]!=null){
                    hasRing=data.B("oura");hasCamera=data.B("camera");
                    if(!hasRing)sleepResult=null;
                }
                if(data.S("error")!=""){linkNote=data.S("error");return;}
                if(data["nights"]!=null){
                    sleepResult=data;sleepDay=-1;
                    if(!data.Rows("nights").Any())linkNote="最近七天没有主睡眠记录。请打开 Oura App 同步后再试。";
                }
                if(data.B("stream")&&camera)continue;
                if(action=="forget_oura")linkNote="已清除本机授权。若要撤销云端授权，请在 Oura 账户中移除 Halo。";
                return;
            }
        }catch(Exception){
            if(Live())linkNote=camera?"预览已停止，请检查摄像机及网络。":"连接未完成，请检查网络与本机主机。";
        }finally{
            Terminate(proc);
            if(connectionId==id){
                connector=null;deviceAction="";BlankVideo();
                if(Active&&hub!="")RefreshHub(true);
            }
        }
    }
    async Task ForgetConnection(bool ring){
        if(!Active||Demo||connector!=null||modal!=null)return;
        string what=ring?"Oura":"TP-LINK";
        var box=modal=new ContentDialog{Title="断开 "+what+"？",XamlRoot=Root.XamlRoot,RequestedTheme=Root.ActualTheme,
            Content=Text(ring?"清除本机保存的 Oura 应用凭据、令牌和本窗口睡眠摘要。Oura 账户中的历史数据不受影响。":
            "清除本机保存的这台摄像机地址、账号和密码。设备和录像不受影响。"),
            PrimaryButtonText="确认断开",CloseButtonText="取消"};
        ContentDialogResult result;
        try{result=await box.ShowAsync();}finally{modal=null;}
        if(Active&&result==ContentDialogResult.Primary)await DeviceRun(ring?"forget_oura":"forget_camera");
    }
    static TextBox DeviceField(string hint,int max=256)=>new(){PlaceholderText=hint,MaxLength=max,IsSpellCheckEnabled=false};
    async Task ConnectDevice(bool ring){
        if(!Active||Demo||modal!=null||connector!=null||hub!=(ring?"睡眠":"家"))return;
        var items=Column(12);
        var who=DeviceField(ring?"Client ID":"摄像机本地账号",ring?256:128);
        var ip=DeviceField("摄像机 IPv4 地址",15);
        var pass=new PasswordBox{PlaceholderText=ring?"Client Secret":"摄像机本地密码",MaxLength=ring?512:128,PasswordRevealMode=PasswordRevealMode.Hidden};
        foreach(var x in new[]{ip,who})AutomationProperties.SetName(x,x.PlaceholderText);
        AutomationProperties.SetName(pass,pass.PlaceholderText);
        if(ring){
            items.Children.Add(Text("授权后，每次打开睡眠页会向 Oura 同步近七晚睡眠。daily 权限还涵盖活动和准备度。睡眠记录可能含心率等附加字段，Halo 只显示日期、起止时间和时长。"));
            items.Children.Add(Btn("打开 Oura 应用管理",()=>{
                try{Process.Start(new ProcessStartInfo(PortalUrl){UseShellExecute=true});}
                catch{Toast("请在浏览器打开 Oura 开发者页面。");}
            }));
            items.Children.Add(Sub("仅勾选 Daily，回调地址填写"));
            var uri=Text(CallbackUrl);uri.IsTextSelectionEnabled=true;items.Children.Add(uri);
        }else{
            items.Children.Add(Text("仅预览你指定的 TP-LINK 局域网视频子码流。RTSP 传输未加密，请仅在可信家庭网络使用。切走即停止，无音频，不录像。"));
            items.Children.Add(ip);
        }
        items.Children.Add(who);items.Children.Add(pass);
        items.Children.Add(Sub(ring?"使用应用凭据，不填 Oura 登录密码。凭据和令牌由 Windows 加密保存在本机。睡眠详情不落盘，不发给 GPT。":
            "成功预览后由 Windows 加密保存这台设备的地址和凭据。使用设备密码，不填云账户或 Wi-Fi 密码。画面不发给 GPT。",13));
        var box=modal=new ContentDialog{Title=ring?"连接 Oura":"连接 TP-LINK",XamlRoot=Root.XamlRoot,RequestedTheme=Root.ActualTheme,
            Content=new ScrollViewer{Content=items,MaxHeight=Math.Clamp(Root.ActualHeight-205,150,510),HorizontalScrollBarVisibility=ScrollBarVisibility.Disabled},
            PrimaryButtonText=ring?"继续到 Oura 授权":"授权并预览",CloseButtonText="取消",IsPrimaryButtonEnabled=false};
        void Check()=>box.IsPrimaryButtonEnabled=who.Text.Trim()!=""&&pass.Password!=""&&(ring||ip.Text.Trim()!="");
        who.TextChanged+=(_,_)=>Check();ip.TextChanged+=(_,_)=>Check();pass.PasswordChanged+=(_,_)=>Check();
        ContentDialogResult result;
        try{result=await box.ShowAsync();}finally{modal=null;}
        var password=pass.Password;pass.Password="";
        if(result!=ContentDialogResult.Primary||!Active||hub!=(ring?"睡眠":"家"))return;
        if(ring)await DeviceRun("connect_oura",client:who.Text.Trim(),secret:password.Trim());
        else await DeviceRun("connect_camera",new{ip=ip.Text.Trim(),user=who.Text.Trim(),password});
    }
    void DeviceActions(bool ring){
        if(Demo)return;
        var column=Column(10);
        if(linkNote!="")column.Children.Add(Text(linkNote));
        if(deviceAction!=""&&deviceAction!="status"){
            string note=previewOn?(streaming?"正在预览 · 无音频":"正在连接摄像机…"):
                deviceAction=="connect_oura"?"请在浏览器完成授权…":"正在处理…";
            column.Children.Add(Two(Text(note),Btn(previewOn?"停止预览":"取消",()=>{StopConnection();RefreshHub(true);})));
        }else if(deviceAction=="status"){
            column.Children.Add(Sub("正在读取本机连接状态…",13));
        }else if(ring?hasRing:hasCamera){
            var view=Btn(ring?"同步睡眠":"查看画面",async()=>await DeviceRun(ring?"sleep":"preview"),true);
            column.Children.Add(Two(view,Btn("断开连接",async()=>await ForgetConnection(ring))));
        }else{
            column.Children.Add(Btn(ring?"连接 Oura":"连接 TP-LINK",async()=>await ConnectDevice(ring),true));
        }
        HubStack.Children.Add(column);
    }
}
