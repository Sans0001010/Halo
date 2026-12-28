#if PROOF
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media.Imaging;
using Windows.Graphics.Imaging;
using System.Runtime.InteropServices.WindowsRuntime;
using System.Text.Json.Nodes;
namespace Halo;
public sealed partial class MainWindow{
    static string Folder=>Environment.GetEnvironmentVariable("HALO_PROOF_DEST")!;
    public static void RecordFailure(Exception ex)=>File.AppendAllText(Path.Combine(Folder,"result.txt"),ex+"\n");
    static void Assert(bool ok,string name){
        if(!ok)throw new InvalidOperationException(name);
        File.AppendAllText(Path.Combine(Folder,"result.txt"),"OK  "+name+"\n");
    }
    async Task Shot(string name,UIElement? target=null){
        await Task.Delay(410);
        var img=new RenderTargetBitmap();await img.RenderAsync(target??Root);
        var pixels=await img.GetPixelsAsync();
        using var file=File.Open(Path.Combine(Folder,name+".png"),FileMode.CreateNew);
        using var random=file.AsRandomAccessStream();
        var enc=await BitmapEncoder.CreateAsync(BitmapEncoder.PngEncoderId,random);
        enc.SetPixelData(BitmapPixelFormat.Bgra8,BitmapAlphaMode.Premultiplied,(uint)img.PixelWidth,(uint)img.PixelHeight,96,96,pixels.ToArray());
        await enc.FlushAsync();
        if(hub!=""&&target==null){
            var x=HubStack.TransformToVisual(Body).TransformPoint(new(0,0)).X;
            Assert(x>=-1&&x+HubStack.ActualWidth<=Body.ActualWidth+1,name+" content bounds "+x+"/"+HubStack.ActualWidth+"/"+Body.ActualWidth);
        }
    }
    async Task TypeTest(string q,string mode){
        Entry.Text=q;await Submit();
        for(int i=0;i<45&&pending!=null;i++){await Task.Delay(100);await Request();}
        Assert(current.Turns.LastOrDefault() is {} t&&!t.Error&&t.Mode==mode&&pending==null&&t.Reply!="",mode+"  "+q+"  "+Notice.Message);
    }
    static Button? ButtonNamed(DependencyObject node,string label){
        if(node is Button b&&b.Content?.ToString()==label)return b;
        for(int i=0;i<Microsoft.UI.Xaml.Media.VisualTreeHelper.GetChildrenCount(node);i++)
            if(ButtonNamed(Microsoft.UI.Xaml.Media.VisualTreeHelper.GetChild(node,i),label) is Button found)return found;
        return null;
    }
    static void Press(Button button){
        var peer=new Microsoft.UI.Xaml.Automation.Peers.ButtonAutomationPeer(button);
        ((Microsoft.UI.Xaml.Automation.Provider.IInvokeProvider)peer.GetPattern(Microsoft.UI.Xaml.Automation.Peers.PatternInterface.Invoke)).Invoke();
    }
    async Task Proof(){
        try{
            Assert(Core.Invoke(new{op="version"}).ToString()=="isolated","isolated native library");
            Root.Background=new Microsoft.UI.Xaml.Media.SolidColorBrush(Microsoft.UI.Colors.WhiteSmoke);
            Root.RequestedTheme=ElementTheme.Light;
            if(Demo){
                await Request();Assert(Active&&state.B("demo")&&!Cloud,"isolated demo");
                OpenPage("演示中心");await Shot("lab",options);
                foreach(string n in new[]{"晨报演练","起床与情境","卧室观察","电脑房观察","技能与扩展","模拟预算","更新与核准"}){
                    Page(n);await Task.Delay(90);Assert(options!.Children.Count>3,n);
                }
                Page("生活与成长");Assert(state["library"].Rows("modules").Count()==14,"all 14 demo modules");
                foreach(var m in state["library"].Rows("modules"))Module(m);
                await Request("life","record",new{module="info",text="速写练习",source="测试样本",tag=""});
                Page("私人时间线");await Shot("timeline",options);
                Assert(state["library"].Rows("records").Any(),"demo timeline");
                await Request("events","trigger",new{kind="alarm"});
                await Request("events","trigger",new{kind="activity"});
                Page("晨报演练");
                Assert(!Playing&&state["sim"]?["morning"].B("can_replay")==true,"silent morning");
                await Request("senses","signal",new{kind="activity"});
                await Request("platform","guard");
                Assert(state["sim"]?["platform"].Rows("guard").Any()==true,"approval exercise");
                modal!.Hide();await Task.Delay(450);
                Navigate("健康");await Shot("demo-sleep");
                Assert(state.Rows("nights").Count()==7,"demo sleep through normalized records");
                sleepDay=2;RefreshHub(true);
                Assert(state.Rows("nights").ElementAt(2).N("minutes")==408,"select sleep day");
                Navigate("家");await Shot("demo-house");Press(ButtonNamed(HubStack,"开启")!);await Task.Delay(150);
                Assert(purifier&&!climate,"simulated controls independent");
                Navigate("主管家");
                await TypeTest("十分钟后提醒我做操","direct");
                var silent=CallDialog();await Task.Delay(500);
                Assert(modal!=null&&!voiceOn&&!state["speech"].B("active"),"no microphone");
                modal!.Hide();await silent;
                Assert(true,"finished");return;
            }
            await Request();Assert(Active&&Cloud&&state.B("ready"),"authenticated");
            var phase=Environment.GetEnvironmentVariable("HALO_PROOF_PHASE");
            if(phase is "resume" or "again"){
                Assert(current==primary&&children.Count==0&&Earlier.Visibility==Show,"reopened primary only");
                Assert(Feed.Children.Count<=32&&primary.Turns.All(t=>t.Review==null),"bounded visual page, no grants");
                if(phase=="resume"){
                    Assert(primary.Turns.Any(t=>t.Query=="监督我")&&primary.Turns.Any(t=>t.Mode=="voice"),"text and voice across process restart");
                    Assert(primary.Turns.Any(t=>t.Card!=null)&&primary.Turns.Any(t=>t.Query=="半小时后提醒我出门"&&t.Mode=="tool"),"restored weather and resolved action");
                    Press(Earlier);await Task.Delay(420);
                    Assert(Feed.Children.Count>32,"older messages");
                    await TypeTest("最后选了青绿","gpt");
                    Assert(primary.Summary.Contains("松林")&&primary.Summarized>0,"durable compaction");
                    CreateChild();await TypeTest("仅在子会话里画鲸鱼","gpt");
                }else{
                    Assert(primary.Summary.Contains("松林")&&primary.Turns.Last().Query=="最后选了青绿","restored summary and tail");
                    Assert(primary.Turns.All(t=>!t.Query.Contains("鲸鱼")),"no child in history");
                    Assert(primary.HasEarlier,"database page boundary");
                    Press(Earlier);await Task.Delay(650);
                    Assert(primary.Turns.Any(t=>t.Query=="监督我"),"older records across compaction");
                    await TypeTest("重新打开后继续画","gpt");
                    Assert(primary.Turns.Last().Reply=="继续用青绿画松林。","foreground remembers previous run");
                    await Shot("resumed");
                }
                Assert(!state.B("history_issue"),"durable writes");
                Assert(true,"finished");return;
            }
            await Shot("home");
            Assert(primary==current&&children.Count==0&&Heading.Text=="主管家","single primary");
            Entry.Text="保留草稿";Navigate("健康");await Shot("sleep");
            Assert(Entry.Text=="保留草稿"&&!state.Rows("nights").Any()&&Dialogue.Visibility==Hide,"sleep without access");
            async Task Linked(){
                for(int i=0;i<120&&connector!=null;i++)await Task.Delay(60);
                Assert(connector==null&&linkNote=="","device bridge complete "+linkNote);
            }
            await Linked();
            var scope=ConnectDevice(true);await Task.Delay(450);
            Assert(modal!=null&&!modal.IsPrimaryButtonEnabled,"Oura user must authorize");
            await Shot("connect-oura",modal!.Content as UIElement);
            modal.Hide();await scope;
            await DeviceRun("connect_oura",client:"example",secret:"dummy",mode:"full");
            Assert(hasRing&&sleepResult.Rows("nights").Count()==7,"authorized sleep in isolated window "+linkNote);
            Assert(HealthDays.Length==7&&HealthDays.Last().N("steps")==8536&&Granted("heart_health"),"all health sections");
            Assert(!sleepResult!.ToString().Contains("example.invalid")&&!sleepResult.ToString().Contains("never forward"),"redacted health");
            await Shot("health-overview");
            Assert(wakeView.B("available")&&!wakeView.B("enabled"),"observation requires separate consent");
            wakeOpen=true;await DeviceRun("wake_start");await DeviceRun("wake_status");
            Assert(wakeView.B("enabled")&&wakeView.N("samples")==1,"synthetic host observation");
            await Shot("wake");
            Press(ButtonNamed(HubStack,"还没起")!);await Task.Delay(130);await Linked();
            Assert(wakeView.N("falseCount")==1&&wakeView.N("reviewed")==1,"wake feedback");
            await DeviceRun("wake_pause");
            Assert(!wakeView.B("enabled")&&wakeView.N("falseCount")==1,"pause with feedback");
            await DeviceRun("wake_start");
            Assert(wakeView.B("enabled")&&wakeView.N("reviewed")==1,"resume with feedback");
            wakeOpen=false;RefreshHub(true);
            foreach(var tab in new[]{"睡眠","运动与放松","我的戒指"}){
                Press(ButtonNamed(HubStack,tab)!);await Task.Delay(180);
                Assert(healthTab==tab,"health "+tab);await Shot("health-"+tab);
            }
            var again=ConnectDevice(true,true);await Task.Delay(460);
            Assert(modal!=null&&modal.IsPrimaryButtonEnabled,"reconnect without credential reentry");modal!.Hide();await again;
            Navigate("成长");Assert(wakeView==null&&sleepResult==null,"no sleep data in growth");
            Navigate("健康");await Linked();
            Assert(hasRing&&sleepResult.Rows("nights").Count()==7,"authorized sync on open");
            await DeviceRun("reconnect_oura",mode:"sleep");
            Assert(!wakeView.B("started")&&healthMode=="sleep"&&HealthDays.Length==0&&sleepResult.Rows("nights").Count()==7,"narrow scope");
            await DeviceRun("forget_oura");Assert(!hasRing&&sleepResult==null,"ring disconnected");
            Navigate("家");await Linked();await Shot("house");
            var cameraScope=ConnectDevice(false);await Task.Delay(430);
            Assert(modal!=null&&!modal.IsPrimaryButtonEnabled,"camera needs separate approval");
            await Shot("connect-camera",modal!.Content as UIElement);
            modal.Hide();await cameraScope;
            var watching=DeviceRun("connect_camera",new{ip="10.0.0.50",user="demo",password="test-only"});
            for(int i=0;i<100&&!streaming;i++)await Task.Delay(65);
            Assert(hasCamera&&streaming&&monitor?.Source!=null,"synthetic stream rendered "+linkNote);
            await Shot("private-preview");
            Navigate("主管家");await watching.WaitAsync(TimeSpan.FromSeconds(4));
            Assert(connector==null&&!streaming&&monitor==null&&frame==null,"exit clears stream");
            Navigate("家");await Linked();Assert(hasCamera,"saved camera reopens idle");
            await DeviceRun("forget_camera");Assert(!hasCamera,"camera disconnected");
            Navigate("主管家");
            Assert(Entry.Text=="保留草稿"&&primary==current,"main draft survives navigation");Entry.Text="";
            await TypeTest("今天上海天气怎么样？想出去走走","weather");
            Assert(current.Turns.Last().Card!=null,"weather card");
            await TypeTest("半小时后提醒我出门","proposal");
            Assert(!state.Rows("tasks").Any(),"nothing before confirmation");
            Press(ButtonNamed(Feed,"确认")!);await Task.Delay(520);await Request();await Shot("chat");
            var q=(FrameworkElement)((StackPanel)Feed.Children[0]).Children[0];
            var edge=q.TransformToVisual(History).TransformPoint(new(q.ActualWidth,0));
            Assert(edge.X<=History.ActualWidth && edge.X>History.ActualWidth*.7,"right edge "+edge.X+"/"+History.ActualWidth);
            Assert(((Microsoft.UI.Xaml.Media.SolidColorBrush)Sub("日期").Foreground).Color.R<150,"light contrast");
            await TypeTest("明天上海会下雨吗？","weather");await TypeTest("后天呢","weather");
            Assert(current.Day==2&&current.City=="上海","weather follow-up");
            Assert(state.Rows("tasks").Count()==1,"task created");
            await Request("attention","set",new{key="direct_actions",value=true});
            Assert(state["options"].B("direct_actions"),"direct actions enabled");
            SwitchTo(primary=new());
            await TypeTest("提醒我今天把海报画完","tool");
            Assert(current.Turns.Last().Review==null&&state.Rows("tasks").Count()==2,"ordinary task without a form");
            await TypeTest("监督我","tool");
            Assert(current.Turns.Last().Review==null&&current.Turns.Last().Reply.Contains("海报")&&state.Rows("tasks").Count()==2,"direct supervision, no duplicate");
            await Shot("coach");
            var goal=state.Rows("tasks").Single(x=>x.B("supervised"));
            Assert(goal.S("title")=="把海报画完","approved target");
            OpenPage("待办");await Task.Delay(480);Press(ButtonNamed(modal!,"停止跟进")!);
            await Task.Delay(500);await Request();Assert(!state.Rows("tasks").Any(t=>t.B("supervised")),"stopped without deleting");
            modal!.Hide();await Task.Delay(410);
            SwitchTo(primary=new());
            await TypeTest("今天想学画画，从哪里开始？","gpt");
            await TypeTest("我想画树。","gpt");
            Assert(current.Turns.Last().Reply.Contains("上轮"),"GPT context");
            await Shot("reply");
            Navigate("成长");await Shot("growth");
            Assert(state["rhythm"].Rows("periods").Sum(p=>p.N("turns"))>0,"actual interaction counters");
            Navigate("主管家");
            var main=primary;
            Entry.Text="主会话草稿";CreateChild(primary.Turns.Last());
            Assert(children.Count==1&&current!=main&&current.Turns.Count==1&&current.Turns[0].Review==null&&current.Turns[0].Prompt==null&&current.Turns[0].Request=="","fork safe exchange only");
            Entry.Text="分支草稿";var child=current;await Shot("child");SwitchTo(primary);
            Assert(Entry.Text=="主会话草稿"&&current.Turns.Count==2,"main is isolated");CreateChild();
            Assert(children.Count==2&&current.Turns.Count==0&&Entry.Text=="","second child has independent history");
            SwitchTo(child);Assert(Entry.Text=="分支草稿","child draft restored");SwitchTo(primary);Entry.Text="";
            OpenPage("设置");await Shot("settings",options);
            Page("GPT 与语音");await Shot("models",options);
            Assert(Engine.Text=="GPT-5.4 mini"&&ModelName("voice")=="Realtime 2.1 mini","model names");
            async Task PickModel(int slot,string name,string kind){
                var picker=options!.Children.OfType<ComboBox>().ElementAt(slot);
                picker.SelectedItem=name;
                await Task.Delay(230);
                if(ButtonNamed(modal!,"确认") is Button confirm)Press(confirm);
                for(int j=0;j<30&&ModelName(kind)!=name;j++)await Task.Delay(80);
                Assert(ModelName(kind)==name&&Engine.Text==ModelName("text"),"selected "+name);
            }
            await PickModel(0,"GPT-5.5","text");
            await PickModel(0,"GPT-6.2 Sol","text");
            Page("模型目录");
            var searchPanel=(Grid)options!.Children[0];
            var modelSearch=searchPanel.Children.OfType<TextBox>().Single();
            modelSearch.Text="6.2-sol";
            await Shot("sol-search",options);
            Assert(options.Children.OfType<StackPanel>().Last().Children.OfType<Button>().Count()==2,"filtered Sol catalog");
            Page("GPT 与语音");
            await PickModel(1,"Realtime 2.1","voice");
            await PickModel(0,"GPT-5.4 mini","text");
            await PickModel(1,"Realtime 2.1 mini","voice");
            foreach(string name in new[]{"GPT 与语音","主动提醒与记忆","记忆","天气与位置","待办","权限与隐私","费用明细","提醒记录","手机配对","音色与音量上限","声音与手机"}){
                Page(name);await Task.Delay(120);
                Assert(options!.Children.Count>0,name);
            }
            await Shot("sound",options);
            await Request("pair","start");Page("手机配对");Assert(state["pair"].S("code")!="","local pairing grant");
            await Request("pair","revoke");Assert(state["pair"].S("code")=="","pairing revoked");modal!.Hide();await Task.Delay(430);
            var dialog=CallDialog();await Task.Delay(460);
            Assert(modal!=null&&!voiceOn&&modal.IsPrimaryButtonEnabled&&!state["speech"].B("active"),"voice consent");
            await Shot("voice",modal!.Content as UIElement);modal.Hide();await dialog;
            var arm=await Request("speech","arm",new{realtime=true,captions=true,previous=""});
            var response=await Task.Run(()=>Core.Invoke(new{op="capture",cloud=true,epoch=state.S("epoch"),ticket=arm.S("ticket")}));
            Assert(response["result"].S("id")!="","synthetic voice");
            await Task.Delay(240);await Request();
            Assert(state["job"].S("text")=="模拟回答"&&!Playing,"captions only");
            var second=await Request("speech","arm",new{realtime=true,captions=true,previous=""});
            var old=await Task.Run(()=>Core.Invoke(new{op="capture",cloud=true,epoch=state.S("epoch"),ticket=second.S("ticket")}));
            var next=await Task.Run(()=>Core.Invoke(new{op="overlap",cloud=true,epoch=state.S("epoch"),job=old["result"].S("id")}));
            Assert(next.B("buffered"),"interruption buffered "+next.S("issue"));
            await Task.Delay(240);await Request();
            Assert(state["job"].B("interrupted")&&!state.B("busy")&&state["job"].S("text")==""&&state["budget"].N("uncertain")==0,"old generation stopped and metered");
            var third=await Request("speech","arm",new{realtime=true,captions=true,previous=""});
            var resumed=await Task.Run(()=>Core.Invoke(new{op="capture",cloud=true,buffered=true,epoch=state.S("epoch"),ticket=third.S("ticket")}));
            await Task.Delay(230);await Request();
            Assert(resumed["result"].S("id")!=""&&state["job"].S("text")=="模拟回答","interruption resumed");
            // Exercise the actual foreground call loop and its primary and hang-up buttons.
            SwitchTo(primary=new());var foreground=CallDialog();await Task.Delay(560);
            CallForeground=true;
            Assert(true,GetForegroundWindow()==Hwnd?"foreground call":"simulated foreground call");
            var begin=ButtonNamed(modal!,"开始通话");
            Assert(begin!=null,"start control");
            timer.Interval=TimeSpan.FromMilliseconds(150);timer.Start();Press(begin!);
            for(int i=0;i<60&&current.Turns.Count==0;i++)await Task.Delay(90);
            Assert(voiceOn&&current.Turns.Count==1&&current.Turns[0].Reply=="模拟回答","continuous dialogue "+Notice.Message);
            var end=ButtonNamed(modal!,"挂断");
            Assert(end!=null,"hang up control");Press(end!);
            await foreground.WaitAsync(TimeSpan.FromSeconds(4));timer.Stop();
            await Task.Delay(360);await Request();
            Assert(!voiceOn&&!Playing&&!state["speech"].B("active")&&!state.B("busy"),"hung up and disarmed");
            await Request("audio","select",new{device_id="sim-speaker",profile="open",alias="模拟"});
            await Request("audio","volume",new{volume=4});
            await Request("voice","preview",new{delay=5});Assert(Playing,"delayed preview");
            await Request("playback","stop");await Task.Delay(270);await Request();Assert(!Playing,"stop");
            await Request("voice","preview",new{delay=0});await Task.Delay(2300);await Request();
            await Request("profiles","open");Assert(state["audio"].B("saved"),"save profile");
            await Request("playback","stop");
            await Task.Delay(250);await Request();
            Assert(RouteKey()!=""&&state.Rows("devices").First(d=>d.B("default")).S("kind")=="headphones","pinned speaker independent of system headphones");
            await Request("speech","replies",new{enabled=true});SwitchTo(primary=new());
            OpenPage("声音与手机");await Shot("fixed-speaker",modal!.Content as UIElement);
            Assert(state["audio"].B("read_replies"),"spoken replies enabled");modal!.Hide();await Task.Delay(350);
            await TypeTest("你好，给点绘画建议","gpt");
            for(int i=0;i<24&&state["chat"].S("play_id")=="";i++){await Task.Delay(80);await Request();}
            await Request();
            Assert(state["chat"].S("play_id")!=""&&state["chat"].S("play_id")==state["audio"]?["playback"].S("id")&&
                   state["audio"]?["playback"].S("state")=="completed","chat spoken through selected speaker");
            await Request("speech","replies",new{enabled=false});
            await TypeTest("这次只看文字","gpt");
            Assert(state["chat"].S("play_id")=="","read off");
            await Request("gpt","continuous",new{enabled=true,confirmed=true});
            Assert(state.B("continuous"),"continuous context granted");
            await Request("attention","set",new{key="learning",value=true});
            SwitchTo(primary=new());
            await TypeTest("这周想把森林插画改成水彩","gpt");
            await Request();
            Assert(state.Rows("leads").Any(x=>x.S("text").Contains("水彩")),"learn primary topic");
            Navigate("成长");await Shot("learned");
            OpenPage("管理线索");await Task.Delay(350);
            var editor=options!.Children.OfType<StackPanel>().First().Children.OfType<TextBox>().First();
            editor.Text="喜欢用水彩画雾气";
            for(int i=0;i<24&&ButtonNamed(modal!,"更正")?.IsEnabled!=true;i++)await Task.Delay(50);
            Assert(ButtonNamed(modal!,"更正")?.IsEnabled==true,"edit enabled");
            Press(ButtonNamed(modal!,"更正")!);await Task.Delay(450);await Request();
            Assert(state.Rows("leads").Any(x=>x.S("text").Contains("雾气")&&x.B("owner")),"correct topic");
            Press(ButtonNamed(modal!,"忘记")!);await Task.Delay(450);await Request();
            Assert(!state.Rows("leads").Any(),"forget topic");
            modal!.Hide();await Task.Delay(360);Navigate("主管家");
            SwitchTo(primary=new());
            for(int i=0;i<18;i++)current.Turns.Add(new Turn(i==0?"最初那幅画":"第"+i+"轮","gpt"){Reply="鹿",ModelContext="鹿"});
            await TypeTest("还记得最早那一轮吗","gpt");
            Assert(current.Turns.Last().Reply.Contains("一只鹿")&&current.Summary=="","no 3 or 12 turn cutoff");
            current.Turns.Add(new Turn("旧目标松林","gpt"){ModelContext="计划",Reply="计划"});
            current.Turns.Add(new Turn("查本机","tool"){Reply="私人结果不共享"});
            for(int i=0;i<27;i++)current.Turns.Add(new Turn("画布"+i,"gpt"){ModelContext=new string('画',190),Reply="色彩"});
            current.Turns.Add(new Turn("刚刚讨论的颜色","gpt"){ModelContext="青绿",Reply="青绿"});
            await TypeTest("接着说松林","gpt");
            Assert(current.Turns.Last().Reply.Contains("青绿")&&current.Summary.Contains("松林")&&
                   current.Summarized>0&&current.Turns.Count==50&&current.Turns.All(t=>t.Reply!="内部草稿"),
                   "compaction retains transcript, private results excluded, recent turn kept");
            var longSession=current;CreateChild();
            Assert(current!=longSession&&current.Summary==""&&current.Turns.Count==0,"independent child summary");
            SwitchTo(primary=new());var audible=CallDialog();await Task.Delay(540);
            timer.Interval=TimeSpan.FromMilliseconds(150);timer.Start();Press(ButtonNamed(modal!,"开始通话")!);
            for(int i=0;i<65&&current.Turns.Count==0;i++)await Task.Delay(90);
            Assert(voiceOn&&current.Turns.Count==1&&current.Turns[0].Reply=="模拟回答"&&
                state["audio"]?["playback"].S("state")=="completed","speaker interruption and next answer "+Notice.Message);
            CallForeground=false;
            await audible.WaitAsync(TimeSpan.FromSeconds(4));timer.Stop();
            await Task.Delay(300);await Request();Assert(!voiceOn&&!Playing&&!state["speech"].B("active"),"speaker stopped on simulated focus loss");
            CallForeground=true;SwitchTo(primary=new());var assistant=CallDialog();await Task.Delay(540);
            timer.Interval=TimeSpan.FromMilliseconds(150);timer.Start();Press(ButtonNamed(modal!,"开始通话")!);
            for(int i=0;i<65&&current.Turns.Count==0;i++)await Task.Delay(90);
            Assert(voiceOn&&current.Turns.Count>0&&current.Turns.Last().Review==null&&
                state.Rows("tasks").Any(x=>x.S("title")=="准备画纸"),"voice auto task while still listening");
            Press(ButtonNamed(modal!,"挂断")!);await assistant.WaitAsync(TimeSpan.FromSeconds(6));timer.Stop();
            await Task.Delay(350);await Request();
            Assert(!voiceOn&&!state["speech"].B("active"),"hangup after auto task");
            await Request("attention","set",new{key="weather",value=false});
            Assert(!state["options"].B("weather"),"revoke weather");
            await Request("senses","privacy",new{enabled=true});
            Assert(locked&&children.Count==0&&primary.Turns.Count==0&&Entry.Text==""&&HubStack.Children.Count==0,"privacy clears");
            await Request("senses","privacy",new{enabled=false});
            Assert(primary.Turns.Any(t=>t.Query=="监督我")&&primary.Turns.All(t=>t.Review==null),"unlock restores primary without replay");
            AppWindow.Resize(new(455,716));await Shot("narrow");
            Assert(!Shell.IsPaneOpen&&Dialogue.Visibility==Show,"narrow");
            Root.RequestedTheme=ElementTheme.Dark;Root.Background=new Microsoft.UI.Xaml.Media.SolidColorBrush(Microsoft.UI.Colors.Black);
            await Shot("dark");
            Assert(((Microsoft.UI.Xaml.Media.SolidColorBrush)Sub("日期").Foreground).Color.R>165,"dark contrast");
            Navigate("家");await Shot("dark-house");Navigate("健康");await Shot("dark-sleep");
            await Linked();
            await DeviceRun("connect_oura",client:"example",secret:"dummy",mode:"full");
            Assert(hasRing&&HealthDays.Length==7,"narrow dark health connected");
            await Shot("health-dark-narrow");
            await DeviceRun("forget_oura");
            Assert(true,"finished");
        }catch(Exception ex){RecordFailure(ex);}
        finally{Close();}
    }
}
#endif
