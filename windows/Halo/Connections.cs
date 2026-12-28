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
    string deviceAction="",linkNote="",healthMode="full",healthTab="概览";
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
        if(clear){wakeView=null;wakeOpen=false;healthMode="full";healthTab="概览";sleepResult=null;hasRing=hasCamera=false;sleepDay=-1;}
    }
    void StopView(){
        if(!previewOn)return;
        StopConnection();if(Active&&hub=="家")RefreshHub(true);
    }
    async void LoadDeviceStatus(){
        if(Demo||!Active||hub is not ("家" or "健康")||connector!=null)return;
        var currentId=connectionId+1;
        await DeviceRun("status");
        if(Active&&currentId==connectionId&&hub=="健康"&&hasRing&&linkNote=="")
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
    async Task DeviceRun(string action,object? profile=null,string client="",string secret="",string mode="sleep"){
        if(Demo||!Active||connector!=null||hub is not ("家" or "健康"))return;
        var camera=action is "connect_camera" or "preview";
        if(action!="status"&&hub!=((camera||action=="forget_camera")?"家":"健康"))return;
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
            string packet=Seal(JsonSerializer.Serialize(new{epoch,action,client,secret,profile,mode,approved=action!="status",
                confirmed=action is "forget_oura" or "forget_camera" or "reconnect_oura"}));
            secret=client="";profile=null;
            connector=proc;deviceAction=action;previewOn=camera;linkNote="";
            RefreshHub(true);
            if(!proc.Start())throw new InvalidOperationException();
            // Never expose decoder errors (they can contain a device URL) in the window or logs.
            _=proc.StandardError.BaseStream.CopyToAsync(Stream.Null);
            await proc.StandardInput.WriteLineAsync(packet);await proc.StandardInput.FlushAsync();
            while(Live()){
                int timeout=action is "connect_oura" or "reconnect_oura"?395:camera?(streaming?8:21):action=="sleep"?90:30;
                var line=await proc.StandardOutput.ReadLineAsync().WaitAsync(TimeSpan.FromSeconds(timeout));
                if(!Live())return;
                if(string.IsNullOrEmpty(line)||line.Length>1300000)throw new InvalidDataException();
                var data=JsonNode.Parse(line)!;
                if(data["pixels"]!=null){Frame(data);continue;}
                if(data["oura"]!=null){
                    hasRing=data.B("oura");hasCamera=data.B("camera");
                    if(data.S("mode") is "health" or "full" or "sleep")healthMode=data.S("mode");
                    if(hub=="健康"&&data["wake"]!=null){
                        wakeView=data["wake"];data.AsObject().Remove("wake");
                    }
                    if(!hasRing){wakeView=null;wakeOpen=false;sleepResult=null;healthMode="full";healthTab="概览";}
                }
                if(data.S("error")!=""){
                    if(data["oura"]!=null&&(action is "connect_oura" or "reconnect_oura"))sleepResult=null;
                    linkNote=data.S("error");return;
                }
                if(data["nights"]!=null){
                    sleepResult=data;sleepDay=-1;
                    if(action is "connect_oura" or "reconnect_oura")healthTab="概览";
                    if(healthMode=="sleep"&&!data.Rows("nights").Any())linkNote="最近七天没有主睡眠记录。请打开 Oura App 同步后再试。";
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
            Content=Text(ring?"清除本机的 Oura 凭据、起床观察记录和窗口摘要。Oura 账户中的历史数据不受影响。":
            "清除本机保存的这台摄像机地址、账号和密码。设备和录像不受影响。"),
            PrimaryButtonText="确认断开",CloseButtonText="取消"};
        ContentDialogResult result;
        try{result=await box.ShowAsync();}finally{modal=null;}
        if(Active&&result==ContentDialogResult.Primary)await DeviceRun(ring?"forget_oura":"forget_camera");
    }
    static TextBox DeviceField(string hint,int max=256)=>new(){PlaceholderText=hint,MaxLength=max,IsSpellCheckEnabled=false};
    async Task ConnectDevice(bool ring,bool reauth=false){
        if(!Active||Demo||modal!=null||connector!=null||hub!=(ring?"健康":"家"))return;
        var items=Column(12);
        var choice=new ComboBox{HorizontalAlignment=HorizontalAlignment.Stretch,ItemsSource=new[]{
            "完整健康 · 11 项权限","健康指标与戒指 · 8 项权限","仅睡眠 · Daily"}};
        choice.SelectedIndex=healthMode=="sleep"?2:healthMode=="health"?1:0;
        AutomationProperties.SetName(choice,"读取范围");
        string Mode()=>choice.SelectedIndex==0?"full":choice.SelectedIndex==1?"health":"sleep";
        var who=DeviceField(ring?"Client ID":"摄像机本地账号",ring?256:128);
        var ip=DeviceField("摄像机 IPv4 地址",15);
        var pass=new PasswordBox{PlaceholderText=ring?"Client Secret":"摄像机本地密码",MaxLength=ring?512:128,PasswordRevealMode=PasswordRevealMode.Hidden};
        foreach(var x in new[]{ip,who})AutomationProperties.SetName(x,x.PlaceholderText);
        AutomationProperties.SetName(pass,pass.PlaceholderText);
        if(ring){
            items.Children.Add(choice);
            var summary=Text("",14);items.Children.Add(summary);
            void Scope(){
                summary.Text=Mode()=="sleep"?"近七晚睡眠。Daily 也涵盖活动和准备度。":
                    "近七天睡眠、准备度、活动、心率、压力、血氧、心血管年龄、有氧能力、运动、放松练习和戒指配置。"+
                    (Mode()=="full"?"另含标签数量、个人资料和掩码邮箱。":"");
            }
            choice.SelectionChanged+=(_,_)=>Scope();Scope();
            if(!reauth){
                items.Children.Add(Btn("打开 Oura 应用管理",()=>{
                    try{Process.Start(new ProcessStartInfo(PortalUrl){UseShellExecute=true});}
                    catch{Toast("请在浏览器打开 Oura 开发者页面。");}
                }));
                items.Children.Add(Sub("应用回调地址"));
                var uri=Text(CallbackUrl);uri.IsTextSelectionEnabled=true;items.Children.Add(uri);
            }
        }else{
            items.Children.Add(Text("仅预览你指定的 TP-LINK 局域网视频子码流。RTSP 传输未加密，请仅在可信家庭网络使用。切走即停止，无音频，不录像。"));
            items.Children.Add(ip);
        }
        if(!reauth){items.Children.Add(who);items.Children.Add(pass);}
        items.Children.Add(Sub(ring?"凭据由 Windows 加密保存。健康摘要仅在本机显示，后台观察须单独开启。"+
            (reauth?"重新授权成功后将清除原连接的起床观察记录并关闭观察。":""):
            "成功预览后由 Windows 加密保存这台设备的地址和凭据。使用设备密码，不填云账户或 Wi-Fi 密码。画面不发给 GPT。",13));
        var box=modal=new ContentDialog{Title=reauth?"重新授权 Oura":ring?"连接 Oura":"连接 TP-LINK",XamlRoot=Root.XamlRoot,RequestedTheme=Root.ActualTheme,
            Content=new ScrollViewer{Content=items,MaxHeight=Math.Clamp(Root.ActualHeight-205,150,510),HorizontalScrollBarVisibility=ScrollBarVisibility.Disabled},
            PrimaryButtonText=ring?"继续到 Oura 授权":"授权并预览",CloseButtonText="取消",IsPrimaryButtonEnabled=false};
        void Check()=>box.IsPrimaryButtonEnabled=reauth||who.Text.Trim()!=""&&pass.Password!=""&&(ring||ip.Text.Trim()!="");
        Check();
        who.TextChanged+=(_,_)=>Check();ip.TextChanged+=(_,_)=>Check();pass.PasswordChanged+=(_,_)=>Check();
        ContentDialogResult result;
        try{result=await box.ShowAsync();}finally{modal=null;}
        var password=pass.Password;pass.Password="";
        if(result!=ContentDialogResult.Primary||!Active||hub!=(ring?"健康":"家"))return;
        if(ring)await DeviceRun(reauth?"reconnect_oura":"connect_oura",client:who.Text.Trim(),secret:password.Trim(),mode:Mode());
        else await DeviceRun("connect_camera",new{ip=ip.Text.Trim(),user=who.Text.Trim(),password});
    }
    void DeviceActions(bool ring){
        if(Demo)return;
        var column=Column(10);
        if(linkNote!="")column.Children.Add(Text(linkNote));
        if(deviceAction!=""&&deviceAction!="status"){
            string note=previewOn?(streaming?"正在预览 · 无音频":"正在连接摄像机…"):
                deviceAction is "connect_oura" or "reconnect_oura"?"请在浏览器授权，随后自动同步…":"正在处理…";
            column.Children.Add(Two(Text(note),Btn(previewOn?"停止预览":"取消",()=>{StopConnection();RefreshHub(true);})));
        }else if(deviceAction=="status"){
            column.Children.Add(Sub("正在读取本机连接状态…",13));
        }else if(ring?hasRing:hasCamera){
            if(ring){
                var actions=Row(4);
                actions.Children.Add(Icon("\uE72C","同步健康",async()=>await DeviceRun("sleep")));
                var more=Icon("\uE712","管理 Oura 连接",()=>{});
                var menu=new MenuFlyout();
                var again=new MenuFlyoutItem{Text="重新授权"};
                again.Click+=async(_,_)=>{if(hub=="健康"&&hasRing)await ConnectDevice(true,true);};
                var forget=new MenuFlyoutItem{Text="断开连接"};
                forget.Click+=async(_,_)=>{if(hub=="健康"&&hasRing)await ForgetConnection(true);};
                menu.Items.Add(again);menu.Items.Add(forget);more.Flyout=menu;actions.Children.Add(more);
                var stamp=sleepResult.S("sync");
                column.Children.Add(Two(Sub(stamp==""?"Oura":"Oura  ·  更新于 "+stamp,13),actions));
            }else{
                var view=Btn("查看画面",async()=>await DeviceRun("preview"),true);
                column.Children.Add(Two(view,Btn("断开连接",async()=>await ForgetConnection(false))));
            }
        }else{
            column.Children.Add(Btn(ring?"连接 Oura":"连接 TP-LINK",async()=>await ConnectDevice(ring),true));
        }
        HubStack.Children.Add(column);
    }
}
