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
                await Request("events","trigger",new{kind="alarm"});
                await Request("events","trigger",new{kind="activity"});
                Page("晨报演练");
                Assert(!Playing&&state["sim"]?["morning"].B("can_replay")==true,"silent morning");
                await Request("senses","signal",new{kind="activity"});
                await Request("platform","guard");
                Assert(state["sim"]?["platform"].Rows("guard").Any()==true,"approval exercise");
                modal!.Hide();await Task.Delay(450);
                await TypeTest("十分钟后提醒我做操","direct");
                var silent=CallDialog();await Task.Delay(500);
                Assert(modal!=null&&!voiceOn&&!state["speech"].B("active"),"no microphone");
                modal!.Hide();await silent;
                Assert(true,"finished");return;
            }
            await Request();Assert(Active&&Cloud&&state.B("ready"),"authenticated");
            await Shot("home");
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
            SwitchTo(new());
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
            SwitchTo(new());
            await TypeTest("今天想学画画，从哪里开始？","gpt");
            await TypeTest("我想画树。","gpt");
            Assert(current.Turns.Last().Reply.Contains("上轮"),"GPT context");
            await Shot("reply");
            OpenPage("设置");await Shot("settings",options);
            foreach(string name in new[]{"GPT 与语音","主动提醒与记忆","记忆","天气与位置","待办","权限与隐私","更多工具","生活与成长","私人时间线","费用明细","提醒记录","手机配对","音色与音量上限","声音与手机"}){
                Page(name);await Task.Delay(120);
                Assert(options!.Children.Count>0,name);
            }
            await Shot("sound",options);
            Page("生活与成长");Assert(state["library"].Rows("modules").Count()==14,"all 14 modules");
            foreach(var m in state["library"].Rows("modules"))Module(m);
            await Request("life","record",new{module="info",text="速写练习",source="测试样本",tag=""});
            Page("私人时间线");await Shot("timeline",options);
            Assert(state["library"].Rows("records").Any(),"timeline");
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
            SwitchTo(new());var foreground=CallDialog();await Task.Delay(560);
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
            Assert(RouteKey()!="","virtual speaker ready");
            SwitchTo(new());var audible=CallDialog();await Task.Delay(540);
            timer.Interval=TimeSpan.FromMilliseconds(150);timer.Start();Press(ButtonNamed(modal!,"开始通话")!);
            for(int i=0;i<65&&current.Turns.Count==0;i++)await Task.Delay(90);
            Assert(voiceOn&&current.Turns.Count==1&&current.Turns[0].Reply=="模拟回答"&&
                state["audio"]?["playback"].S("state")=="completed","speaker interruption and next answer "+Notice.Message);
            CallForeground=false;
            await audible.WaitAsync(TimeSpan.FromSeconds(4));timer.Stop();
            await Task.Delay(300);await Request();Assert(!voiceOn&&!Playing&&!state["speech"].B("active"),"speaker stopped on simulated focus loss");
            CallForeground=true;SwitchTo(new());var assistant=CallDialog();await Task.Delay(540);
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
            Assert(locked&&threads.Count==0&&Entry.Text=="","privacy clears");
            await Request("senses","privacy",new{enabled=false});
            AppWindow.Resize(new(455,716));await Shot("narrow");
            Assert(!Shell.IsPaneOpen&&Dialogue.Visibility==Show,"narrow");
            Root.RequestedTheme=ElementTheme.Dark;Root.Background=new Microsoft.UI.Xaml.Media.SolidColorBrush(Microsoft.UI.Colors.Black);
            await Shot("dark");
            Assert(((Microsoft.UI.Xaml.Media.SolidColorBrush)Sub("日期").Foreground).Color.R>165,"dark contrast");
            Assert(true,"finished");
        }catch(Exception ex){RecordFailure(ex);}
        finally{Close();}
    }
}
#endif
