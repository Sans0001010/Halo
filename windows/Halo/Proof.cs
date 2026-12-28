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
    async Task Proof(){
        try{
            Assert(Core.Invoke(new{op="version"}).ToString()=="isolated","isolated native library");
            Root.Background=new Microsoft.UI.Xaml.Media.SolidColorBrush(Microsoft.UI.Colors.WhiteSmoke);
            Root.RequestedTheme=ElementTheme.Light;
            await Request();Assert(Active&&Cloud&&state.B("ready"),"authenticated");
            await Shot("home");
            await TypeTest("今天上海天气怎么样？想出去走走","weather");
            Assert(current.Turns.Last().Card!=null,"weather card");
            await TypeTest("半小时后提醒我出门","direct");await Shot("chat");
            var q=(FrameworkElement)((StackPanel)Feed.Children[0]).Children[0];
            var edge=q.TransformToVisual(History).TransformPoint(new(q.ActualWidth,0));
            Assert(edge.X<=History.ActualWidth && edge.X>History.ActualWidth*.7,"right edge "+edge.X+"/"+History.ActualWidth);
            Assert(((Microsoft.UI.Xaml.Media.SolidColorBrush)Sub("日期").Foreground).Color.R<150,"light contrast");
            await TypeTest("明天上海会下雨吗？","weather");await TypeTest("后天呢","weather");
            Assert(current.Day==2&&current.City=="上海","weather follow-up");
            Assert(state.Rows("tasks").Count()==1,"task created");
            SwitchTo(new());
            await TypeTest("今天想学画画，从哪里开始？","gpt");
            await TypeTest("我想画树。","gpt");
            Assert(current.Turns.Last().Reply.Contains("上轮"),"GPT context");
            await Shot("reply");
            OpenPage("设置");await Shot("settings",options);
            foreach(string name in new[]{"GPT 与语音","主动提醒与记忆","记忆","天气与位置","待办","权限与隐私","更多工具","声音与手机"}){
                Page(name);await Task.Delay(120);
                Assert(options!.Children.Count>0,name);
            }
            await Shot("sound",options);modal!.Hide();await Task.Delay(430);
            var dialog=CallDialog();await Task.Delay(460);
            Assert(modal!=null&&!voiceOn&&modal.IsPrimaryButtonEnabled&&!state["speech"].B("active"),"voice consent");
            await Shot("voice",modal!.Content as UIElement);modal.Hide();await dialog;
            var arm=await Request("speech","arm",new{realtime=true,captions=true,previous=""});
            var response=await Task.Run(()=>Core.Invoke(new{op="capture",cloud=true,epoch=state.S("epoch"),ticket=arm.S("ticket")}));
            Assert(response["result"].S("id")!="","synthetic voice");
            await Task.Delay(240);await Request();
            Assert(state["job"].S("text")=="模拟回答"&&!Playing,"captions only");
            await Request("audio","select",new{device_id="sim-speaker",profile="open",alias="模拟"});
            await Request("audio","volume",new{volume=4});
            await Request("voice","preview",new{delay=5});Assert(Playing,"delayed preview");
            await Request("playback","stop");await Task.Delay(270);await Request();Assert(!Playing,"stop");
            await Request("voice","preview",new{delay=0});await Task.Delay(2300);await Request();
            await Request("profiles","open");Assert(state["audio"].B("saved"),"save profile");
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
