using System.Text.Json.Nodes;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Shapes;
using Microsoft.UI.Xaml.Hosting;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Input;
using Microsoft.UI.Windowing;
using Windows.System;
using Windows.UI.Core;
using Windows.UI.ViewManagement;
using Windows.Graphics;
using System.Numerics;
using System.Diagnostics;
using Path=System.IO.Path;

namespace Halo;
public sealed partial class MainWindow : Window {
    const Visibility Show=Visibility.Visible, Hide=Visibility.Collapsed;
    static bool Demo=>Environment.GetCommandLineArgs().Contains("--demo");
    static readonly string[] Panels={"attention","gpt","listen","today","controls","memory","life","call"};
    static readonly Dictionary<string,EventWaitHandle> panelSignals=new();
    void OpenPanel(string id){
        if(id=="call"){_=CallDialog();return;}
        OpenPage(id switch{
            "attention"=>"主动提醒与记忆", "gpt"=>Demo?"演示中心":"GPT 与语音",
            "listen" or "controls"=>"声音与手机", "today"=>"待办", "memory"=>"私人时间线",
            "life"=>"生活与成长", _=>"设置"});
    }
    static bool WantsPair=>Environment.GetCommandLineArgs().Contains("--pair");
    static readonly string Channel=@"Local\Halo.Duplex.3"+(Demo?".demo":"");
    static EventWaitHandle? pairSignal=null;
    static EventWaitHandle? wake=null, reminderSignal=null;
    static bool WantsInbox=>Environment.GetCommandLineArgs().Contains("--reminders");
    #if !PROOF
    static Mutex? instance;
    #endif
    RegisteredWaitHandle? activation;
    public static bool Primary(){
#if PROOF
        return true;
#else
        wake=new EventWaitHandle(false,EventResetMode.AutoReset,Channel+".wake");
        reminderSignal=new EventWaitHandle(false,EventResetMode.AutoReset,Channel+".inbox");
        pairSignal=new EventWaitHandle(false,EventResetMode.AutoReset,Channel+".pair");
        foreach(var id in Panels)panelSignals[id]=new EventWaitHandle(false,EventResetMode.AutoReset,Channel+"."+id);
        instance=new Mutex(true,Channel,out bool first);
        if(!first){
            foreach(var id in Panels)if(Environment.GetCommandLineArgs().Contains("--panel="+id))panelSignals[id].Set();
            if(WantsPair)pairSignal.Set();if(WantsInbox)reminderSignal.Set();wake.Set();}
        return first;
#endif
    }
    readonly DispatcherTimer timer=new(), toastTimer=new(){Interval=TimeSpan.FromSeconds(5)};
    readonly UISettings windows=new();
    readonly SemaphoreSlim gate=new(1,1);
    JsonNode state=new JsonObject();
    bool locked=true, ended, polling, submitting, composing, narrow;
    Conversation current=new();
    List<Conversation> threads=new();
    Turn? pending;
    ContentDialog? modal;
    Action? updateModal;
    long revision;
    bool Cloud=>state.B("cloud");
    bool Playing=>state["audio"]?["playback"].S("state") is "queued" or "starting" or "playing";
    bool Active=>!locked&&!ended;
    Brush BrushOf(string k){
        if(new AccessibilitySettings().HighContrast)return (Brush)Application.Current.Resources[k];
        bool dark=Root.ActualTheme==ElementTheme.Dark;
        uint color=k switch{
            "TextFillColorPrimaryBrush"=>dark?0xfff2f2f4u:0xff1d1e22u,
            "TextFillColorSecondaryBrush"=>dark?0xffb7b9c1u:0xff666970u,
            "CardBackgroundFillColorDefaultBrush"=>dark?0xff292a2du:0xfff6f7f9u,
            "SubtleFillColorSecondaryBrush"=>dark?0x16ffffffu:0x0e000000u,
            "ApplicationPageBackgroundThemeBrush"=>dark?0xff202023u:0xfff7f7f8u,
            "ControlStrokeColorSecondaryBrush"=>dark?0x66ffffffu:0x39000000u,
            _=>dark?0x24ffffffu:0x1e000000u
        };
        return new SolidColorBrush(Windows.UI.Color.FromArgb((byte)(color>>24),(byte)(color>>16),(byte)(color>>8),(byte)color));
    }
    public MainWindow(){
        InitializeComponent();
        ExtendsContentIntoTitleBar=true;
        SetTitleBar(Drag);
        Title=Demo?"Halo · 无声演示":"Halo";
        if(Demo)BrandText.Text=Title;
        var work=DisplayArea.GetFromWindowId(AppWindow.Id,DisplayAreaFallback.Primary).WorkArea;
        int width=Math.Min(1120,work.Width-16),height=Math.Min(780,work.Height-20);
        AppWindow.MoveAndResize(new RectInt32(work.X+(work.Width-width)/2,work.Y+(work.Height-height)/2,width,height));
        var icon=Path.Combine(AppContext.BaseDirectory,"Halo.ico");
        if(File.Exists(icon))AppWindow.SetIcon(icon);
        OrbitLogo(Brand,24); OrbitLogo(Orbit,66);
        Root.ActualThemeChanged+=(_,_)=>DispatcherQueue.TryEnqueue(()=>{
            OrbitLogo(Brand,24); OrbitLogo(Orbit,66);
            if(Active)Render();
            if(narrow)Shell.PaneBackground=BrushOf("ApplicationPageBackgroundThemeBrush");
        });
        Root.SizeChanged+=(_,e)=>{
            bool small=e.NewSize.Width<850;
            if(small!=narrow){
                narrow=small; Shell.IsPaneOpen=!small;
                Shell.DisplayMode=small?SplitViewDisplayMode.Overlay:SplitViewDisplayMode.Inline;
                Shell.PaneBackground=small?BrushOf("ApplicationPageBackgroundThemeBrush"):new SolidColorBrush(Microsoft.UI.Colors.Transparent);
            }
            Welcome.Spacing=e.NewSize.Height<480?5:18;
            Orbit.Visibility=e.NewSize.Height<450?Hide:Show;
        };
        Entry.TextCompositionStarted+=(_,_)=>composing=true;
        Entry.TextCompositionEnded+=(_,_)=>composing=false;
        Root.PreviewKeyDown+=(_,e)=>{
            if(modal!=null||!Down(VirtualKey.Control))return;
            if(e.Key==VirtualKey.N){NewClick(this,e);e.Handled=true;}
            if(e.Key==VirtualKey.B){ToggleSide(this,e);e.Handled=true;}
            if(e.Key==VirtualKey.K){SearchClick(this,e);e.Handled=true;}
        };
        toastTimer.Tick+=(_,_)=>{Notice.IsOpen=false;toastTimer.Stop();};
        timer.Tick+=async (_,_)=>await Poll();
        if(wake!=null)activation=ThreadPool.RegisterWaitForSingleObject(wake,(_,_)=>DispatcherQueue.TryEnqueue(()=>{
            if(AppWindow.Presenter is OverlappedPresenter p && p.State==OverlappedPresenterState.Minimized)p.Restore();
            Activate();InputFocus();
            foreach(var id in Panels)if(panelSignals[id].WaitOne(0))OpenPanel(id);
            if(pairSignal?.WaitOne(0)==true)OpenPage("手机配对");
            if(reminderSignal?.WaitOne(0)==true)OpenInbox();
        }),null,-1,false);
        Activated+=(_,e)=>{
            if(e.WindowActivationState==WindowActivationState.Deactivated && voiceOn) EndCall();
        };
        Closed+=(_,_)=>{
            ended=true;activation?.Unregister(null);timer.Stop();toastTimer.Stop();Cut();
            if(voiceOn) { try{Core.Invoke(new{op="desktop",area="playback",action="stop",data=new{},id=Guid.NewGuid().ToString("N"),epoch=state.S("epoch")});}catch{} }
        };
        Root.Loaded+=async (_,_)=>{
#if PROOF
            await Proof();
#else
            try{
                if(!Environment.GetCommandLineArgs().Contains("--attached") && File.Exists(Path.Combine(Core.Project,"house.py")))
                    Core.Start("pythonw.exe",new[]{"-B","-X","utf8",Path.Combine(Core.Project,"house.py"),"start","--quiet"}.Concat(Demo?new[]{"--demo"}:Array.Empty<string>()).ToArray());
            } catch {GuardText.Text="主机未启动，请检查 Python 环境。";}
            await Poll();timer.Start();
#endif
        };
    }
    void OrbitLogo(Canvas c,double size){
        c.Children.Clear();
        for(int i=0;i<10;i++){
            var el=new Ellipse{Width=size*.62, Height=size*.89, Stroke=BrushOf("TextFillColorPrimaryBrush"),StrokeThickness=size<40?.9:1.55,Opacity=.84,
                RenderTransformOrigin=new Windows.Foundation.Point(.5,.5),RenderTransform=new RotateTransform{Angle=i*18.0}};
            Canvas.SetLeft(el,size*.19); Canvas.SetTop(el,size*.055);c.Children.Add(el);
        }
    }
    void Breathe(){
        if(!windows.AnimationsEnabled)return;
        var visual=ElementCompositionPreview.GetElementVisual(Orbit);
        visual.CenterPoint=new Vector3(33,33,0);
        var spin=visual.Compositor.CreateScalarKeyFrameAnimation();
        spin.InsertKeyFrame(0,-28);spin.InsertKeyFrame(1,0,visual.Compositor.CreateCubicBezierEasingFunction(new(.15f,.8f),new(.32f,1)));
        spin.Duration=TimeSpan.FromMilliseconds(930);visual.StartAnimation("RotationAngleInDegrees",spin);
    }
    void Enter(UIElement el,float rise=9){
        if(!windows.AnimationsEnabled)return;
        var visual=ElementCompositionPreview.GetElementVisual(el);
        var f=visual.Compositor.CreateScalarKeyFrameAnimation();
        f.InsertKeyFrame(0,0); f.InsertKeyFrame(1,1); f.Duration=TimeSpan.FromMilliseconds(205);
        visual.StartAnimation("Opacity",f);
        ElementCompositionPreview.SetIsTranslationEnabled(el,true);
        var slide=visual.Compositor.CreateVector3KeyFrameAnimation();
        var ease=visual.Compositor.CreateCubicBezierEasingFunction(new Vector2(.12f,.82f),new Vector2(.32f,1));
        slide.InsertKeyFrame(0,new Vector3(0,rise,0));slide.InsertKeyFrame(1,Vector3.Zero,ease);
        slide.Duration=TimeSpan.FromMilliseconds(265);visual.StartAnimation("Translation",slide);
    }
    void Toast(string text){
        if(ended||string.IsNullOrEmpty(text))return;
        if(modal!=null && errorLine!=null){errorLine.Text=text;errorLine.Visibility=Show;return;}
        Notice.Message=text;Notice.IsOpen=true;toastTimer.Stop();toastTimer.Start();
    }
    async Task<JsonNode> Request(string area="state",string action="",object? data=null){
        await gate.WaitAsync();
        try{
            if(ended)throw new OperationCanceledException();
            var obj=new{op="desktop",area,action,data=data??new{},id=Guid.NewGuid().ToString("N"),epoch=state.S("epoch")};
            JsonNode d;
            try{d=await Task.Run(()=>Core.Invoke(obj));}
            catch{throw new InvalidOperationException("无法连接本机核心，请检查 Halo 安装目录。");}
            if(ended)throw new OperationCanceledException();
            if(d.S("issue")!="")throw new InvalidOperationException(d.S("issue"));
            Apply(d);return d["result"]??new JsonObject();
        }finally{gate.Release();}
    }
    async Task<bool> Act(string area,string action,object? data=null){
        try{await Request(area,action,data);return true;}
        catch(Exception ex){Toast(ex.Message);return false;}
    }
    async Task Poll(){
        if(polling||ended)return;
        polling=true;
        try{await Request();}catch(Exception ex){Protect(ex.Message);}
        finally{
            timer.Interval=TimeSpan.FromMilliseconds(pending!=null||voiceOn?195:Playing?340:1080);
            polling=false;
        }
    }
    void Protect(string reason){
        if(!locked){
            if(voiceOn)EndCall();
            modal?.Hide();revision++;pending=null;current=new();threads.Clear();
            Entry.Text="";Search.Text="";Search.Visibility=Hide;Feed.Children.Clear();Threads.Children.Clear();
            Notice.IsOpen=false;Heading.Text=Count.Text="";Recents.Visibility=Hide;
            Inbox.Visibility=Hide;StopAudio.Visibility=Hide;
        }
        locked=true;Dialogue.Visibility=Hide;Guard.Visibility=Show;GuardText.Text=reason;
        Unlock.Visibility=state.B("locked")?Show:Hide;
    }
    void Apply(JsonNode d){
        var old=state;state=d;
        if(d.B("locked")){Protect(d.B("guest")?"访客模式":"隐私模式");return;}
        if(d.S("epoch")=="")throw new InvalidOperationException("主机状态异常。");
        bool first=locked;locked=false;Guard.Visibility=Hide;Dialogue.Visibility=Show;
        if(voiceOn && (old.B("cloud")!=Cloud || !d.B("voice_ready")&&Cloud&&!d.B("busy")))EndCall();
        var sharing=Shared();
        foreach(var t in threads.SelectMany(t=>t.Turns))
            if(t.ModelContext!=""&&!t.Shared.IsSubsetOf(sharing)){t.Mode="revoked";t.ModelContext="";t.Review=null;}
        Engine.Text=Demo?"无声演示":Cloud?"GPT":"连接 GPT";
        int n=d.Rows("tasks").Count();Count.Text=n>0?n.ToString():"";
        StopAudio.Visibility=Playing?Show:Hide;
        if(first){Render();Enter(Welcome,12);Breathe();InputFocus();}
        Collect();SyncInbox();updateModal?.Invoke();Controls();
        if(first)foreach(var id in Panels)if(Environment.GetCommandLineArgs().Contains("--panel="+id))OpenPanel(id);
        if(first&&WantsInbox)OpenInbox();
        if(first&&WantsPair)OpenPage("手机配对");
    }
    async void OpenInbox(){
        if(!Active||pending!=null||modal!=null)return;
        await Poll();
        if(!Active)return;
        if(visibleIds.Count>0)ViewInbox(this,new RoutedEventArgs());
        else OpenPage("待办");
    }
    HashSet<string> Shared()=>state["options"].B("tools")?state.Rows("shared").Select(m=>m.ToString()).ToHashSet():new();
    static bool Down(VirtualKey key)=>(InputKeyboardSource.GetKeyStateForCurrentThread(key)&CoreVirtualKeyStates.Down)!=0;
    void InputFocus(){if(Active&&modal==null)Entry.Focus(FocusState.Programmatic);}
    void ToggleSide(object sender,RoutedEventArgs e)=>Shell.IsPaneOpen=!Shell.IsPaneOpen;
    void NewClick(object sender,RoutedEventArgs e)=>SwitchTo(new());
    void SearchClick(object sender,RoutedEventArgs e){
        if(!Active)return;
        Shell.IsPaneOpen=true;
        if(Search.Visibility==Show && Search.FocusState!=FocusState.Unfocused){Search.Text="";Search.Visibility=Hide;return;}
        Search.Visibility=Show;Search.Focus(FocusState.Programmatic);Enter(Search,4);
    }
    void Filter(object s,TextChangedEventArgs e){if(Threads!=null)ListThreads();}
    void EntryChanged(object s,TextChangedEventArgs e){if(Hint!=null)Hint.Visibility=Entry.Text.Length==0?Show:Hide;if(Send!=null)Controls();}
    void EntryKey(object s,KeyRoutedEventArgs e){
        if(e.Key!=VirtualKey.Enter||composing||Down(VirtualKey.Shift))return;
        e.Handled=true;
        if(!e.KeyStatus.WasKeyDown && pending==null && Entry.Text.Trim().Length!=0) _=Submit();
    }
    void FocusEntry(object s,RoutedEventArgs e)=>Composer.BorderBrush=BrushOf("ControlStrokeColorSecondaryBrush");
    void BlurEntry(object s,RoutedEventArgs e)=>Composer.BorderBrush=BrushOf("ControlStrokeColorDefaultBrush");
    async void PrivacyClick(object s,RoutedEventArgs e){if(Active)await Act("senses","privacy",new{enabled=true});}
    async void UnlockClick(object s,RoutedEventArgs e)=>await Act("senses",state.B("guest")?"guest":"privacy",new{enabled=false});
    async void StopSound(object s,RoutedEventArgs e)=>await Act("playback","stop");
    void Controls(){
        bool busy=pending!=null, voice=!busy&&Entry.Text.Trim().Length==0;
        Wave.Visibility=voice?Show:Hide;Arrow.Visibility=voice?Hide:Show;Arrow.Glyph=busy?"\uE71A":"\uE74A";
        string name=voice?"语音通话":busy?"停止生成":"发送";
        AutomationProperties.SetName(Send,name);
        ToolTipService.SetToolTip(Send,name);Send.IsEnabled=Active&&!submitting;
    }
    async void SendClick(object s,RoutedEventArgs e){
        if(pending!=null){
            if(pending.Request!="")await Act(pending.Mode=="model"?"writer":"gpt","cancel");
        }else if(string.IsNullOrWhiteSpace(Entry.Text))await CallDialog();
        else await Submit();
    }
}
