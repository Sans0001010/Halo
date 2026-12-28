using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Hosting;
using Microsoft.UI.Xaml.Shapes;
using System.Numerics;
using System.Text.Json.Nodes;
using System.Diagnostics;
namespace Halo;
public sealed partial class MainWindow{
    bool voiceOn;
#if PROOF
    // The isolated harness can drive focus changes without stealing the user's desktop.
    bool CallForeground;
#else
    bool CallForeground=>Hwnd==GetForegroundWindow();
#endif
    int session;
    async Task CallDeadline(int token){
        await Task.Delay(TimeSpan.FromMinutes(5));
        if(!ended&&voiceOn&&token==session)EndCall();
    }
    static long Cut(){
        try{return Core.Invoke(new{op="cut"}).GetValue<long>();}catch{return -1;}
    }
    void EndCall(){
        if(!voiceOn)return;
        voiceOn=false;session++;Cut();modal?.Hide();
        if(!ended)_=Act("playback","stop");
    }
    string RouteKey(){
        var a=state["audio"];if(!a.B("ready")||!a.B("saved")||a.N("volume")<=0)return "";
        return string.Join("|",state.S("device_id"),a.S("profile"),a.S("calibrated_at"),a.S("voice"),a.S("volume"));
    }
    async Task CallDialog(){
        if(!Active||modal!=null||pending!=null||voiceOn)return;
        if(hub!="")Navigate("主管家");
        if(Demo){await SilentCall();return;}
        if(!Cloud){OpenPage("GPT 与语音");return;}
        bool cloud=Cloud;string route=RouteKey();
        var stack=Column(15);var bars=Row(6);bars.Height=90;bars.HorizontalAlignment=HorizontalAlignment.Center;
        var animations=new List<Action>();
        for(int i=0;i<11;i++){
            var bar=new Rectangle{Width=5,Height=18+42*Math.Abs(Math.Sin(i*.65)),RadiusX=3,RadiusY=3,Fill=BrushOf("TextFillColorPrimaryBrush")};
            bars.Children.Add(bar);
            if(!windows.AnimationsEnabled)continue;
            var visual=ElementCompositionPreview.GetElementVisual(bar);visual.CenterPoint=new Vector3(2.5f,(float)bar.Height/2,0);
            var anim=visual.Compositor.CreateScalarKeyFrameAnimation();
            anim.InsertKeyFrame(0,.4f);anim.InsertKeyFrame(.5f,1);anim.InsertKeyFrame(1,.4f);
            anim.Duration=TimeSpan.FromMilliseconds(1010+i*115);anim.IterationBehavior=Microsoft.UI.Composition.AnimationIterationBehavior.Forever;
            animations.Add(()=>visual.StartAnimation("Scale.Y",anim));
        }
        stack.Children.Add(bars);
        var status=Text(cloud?"与 GPT 语音通话":"本机语音通话",22,true);
        status.HorizontalAlignment=HorizontalAlignment.Center;stack.Children.Add(status);
        var subtitle=Text(cloud?"OpenAI · "+ModelName("voice"):"仅用本机模型识别、问答。");
        subtitle.TextAlignment=TextAlignment.Center;stack.Children.Add(subtitle);
        var tip=Sub("通话时麦克风保持开启，直接说话即可打断。每句最多 8 秒，切走或满 5 分钟挂断。",13);
        tip.TextAlignment=TextAlignment.Center;
        var captions=new CheckBox{Content="只看字幕",IsChecked=route=="",IsEnabled=route!=""};
        captions.HorizontalAlignment=HorizontalAlignment.Center;
        if(route!="")stack.Children.Add(captions);
        stack.Children.Add(tip);
        var dlg=modal=new ContentDialog{XamlRoot=Root.XamlRoot,RequestedTheme=Root.ActualTheme,Content=stack,PrimaryButtonText="开始通话",CloseButtonText="取消"};
        if(route=="")tip.Text="暂无可用的音箱档，本次只显示字幕。\n"+tip.Text;
        if((cloud&&!state.B("voice_ready"))||(!cloud&&(!state["speech"].B("available")||!state["writer"].B("available")))||state.B("busy")||Playing){
            dlg.IsPrimaryButtonEnabled=false;
            tip.Text=state.B("busy")||Playing?"请先结束当前语音或问答。":cloud?state.S("reason"):"本机语音或问答尚未就绪。";
        }
        dlg.PrimaryButtonClick+=(sender,e)=>{
            e.Cancel=true;
            if(voiceOn||Cloud!=cloud||!CallForeground)return;
            bool silent=captions.IsChecked==true;
            dlg.PrimaryButtonText="";dlg.CloseButtonText="挂断";captions.Visibility=Hide;
            foreach(var animate in animations)animate();
            voiceOn=true;session++;_=CallDeadline(session);_=ConversationLoop(session,cloud,silent,silent?"":route,status,subtitle,tip);
        };
        dlg.Closing+=(_,_)=>{if(voiceOn){voiceOn=false;session++;Cut();_=Act("playback","stop");}};
        try{await dlg.ShowAsync();}finally{modal=null;InputFocus();}
    }
    async Task ConversationLoop(int turn,bool cloud,bool captions,string route,TextBlock status,TextBlock subtitle,TextBlock tip){
        var watch=Stopwatch.StartNew();string previous="",epoch="";
        var context=new List<object>();
        long serial=Cut();bool buffered=false;
        Task<JsonNode>? monitor=null;
        Task<JsonNode> Listen(string job){
            var input=new{op="overlap",serial,epoch,job,hwnd=Hwnd.ToInt64()};
            return Task.Run(()=>Core.Invoke(input));
        }
        void VerifyMic(){
            if(cloud&&state["job"]?["review"]!=null)return;
            if(monitor?.IsCompletedSuccessfully==true && !monitor.Result.B("buffered"))
                throw new InvalidOperationException(monitor.Result.S("issue"));
        }
        void Check(){
            if(!voiceOn||turn!=session||!Active||Cloud!=cloud||!CallForeground||
                watch.Elapsed.TotalMinutes>=5||(route!=""&&route!=RouteKey())||(epoch!=""&&epoch!=state.S("epoch")))throw new OperationCanceledException();
        }
        async Task Wait(Func<bool> busy,int seconds){
            var until=watch.Elapsed.TotalSeconds+seconds;
            while(busy()){
                Check();if(watch.Elapsed.TotalSeconds>until)throw new InvalidOperationException("等待响应超时，已结束通话。");
                await Task.Delay(190);Check();
                VerifyMic();
                tip.Text=watch.Elapsed.ToString(@"mm\:ss")+(status.Text=="在听"?"   ·   可以接着说":"   ·   可以直接插话");
            }
            Check();
        }
        try{
            while(true){
                Check();status.Text=buffered?"正在想…":"在听";subtitle.Text="";tip.Text="";
                monitor=null;
                if(serial<0)throw new InvalidOperationException("本机语音组件不可用。");
                var auth=await Request("speech","arm",cloud?(object)new{realtime=true,captions,previous}:new{});
                epoch=state.S("epoch");Check();string ticket=auth.S("ticket");
                if(ticket==""||!state["speech"].B("active"))throw new OperationCanceledException();
                if(!buffered)tip.Text="麦克风已开启  ·  停顿后自动发送";
                var args=new{op="capture",cloud,serial,ticket,epoch,buffered,hwnd=Hwnd.ToInt64()};
                JsonNode result=await Task.Run(()=>Core.Invoke(args));
                Check();
                if(result.S("issue")!="")throw new InvalidOperationException(result.S("issue"));
                tip.Text="可以直接插话";status.Text="正在想…";
                string q="语音提问",answer,playId="";
                bool interrupted=false;
                if(cloud){
                    string id=result["result"].S("id");
                    if(id=="")throw new OperationCanceledException();
                    monitor=Listen(id);
                    await Request();Check();
                    await Wait(()=>{
                        var job=state["job"];
                        if(job.S("id")!=id)throw new OperationCanceledException();
                        status.Text=job.B("interrupted")?"在听":Playing?"正在说":"正在想…";
                        subtitle.Text=job.S("text");return job.B("busy");
                    },50);
                    answer=state["job"].S("text");playId=state["job"].S("play_id");
                    interrupted=state["job"].B("interrupted");
                    if(!interrupted&&state["job"]?["review"] is JsonNode review){
                        // Host sealed the microphone grant with this one-time proposal.
                        // A general playback stop would invalidate the review epoch.
                        voiceOn=false;session++;Cut();modal?.Hide();
                        Append(new Turn(q,"voice_proposal"){Reply=review.S("preview"),Review=review,Shared=Shared()});
                        if(current==primary)await Act("gpt","archive_voice",new{id});
                        return;
                    }
                    if((!interrupted&&answer=="")||state["job"].S("error")!="")throw new InvalidOperationException(state["job"].S("error"));
                }else{
                    q=result.S("transcript").Trim();
                    if(q==""||q.TrimEnd('。','！') is "挂断" or "结束通话" or "停止")throw new OperationCanceledException();
                    subtitle.Text=q;
                    await Request("writer","ask",new{text=q,context=context.TakeLast(3).ToArray()});
                    var generation=state["writer"].N("generation");
                    monitor=Listen("local-"+generation);
                    await Wait(()=>state["writer"].B("busy"),100);
                    interrupted=state["writer"].S("interrupted")=="local-"+generation;
                    if(!interrupted&&generation!=state["writer"].N("generation"))throw new OperationCanceledException();
                    answer=state["writer"].S("answer");
                    if(!interrupted&&answer=="")throw new InvalidOperationException(state["writer"].S("error"));
                    if(!interrupted&&!captions){await Request("speech","answer",new{generation});playId=state["audio"]?["playback"].S("id")??"";}
                }
                Check();
                if(!interrupted){
                    subtitle.Text=answer;
                    if(captions||(cloud&&(state["job"].B("executed")||state["job"].B("needs_detail"))&&playId=="")){
                        if(playId!="")throw new OperationCanceledException();
                        status.Text="字幕";
                    }else{
                        status.Text="正在说";
                        await Wait(()=>Playing,38);
                        interrupted=cloud?state["job"].B("interrupted"):state["writer"].S("interrupted")!="";
                        if(!interrupted&&(playId==""||playId!=state["audio"]?["playback"].S("id")||state["audio"]?["playback"].S("state")!="completed"))
                            throw new OperationCanceledException();
                    }
                }
                // Never carry an unheard completion into the next turn.
                if(interrupted){subtitle.Text="";previous="";}
                else{
                    Append(new Turn(q,"voice"){Reply=answer});
                    if(cloud&&current==primary)await Act("gpt","archive_voice",new{id=state["job"].S("id")});
                    if(cloud)previous=state["job"].S("id");else context.Add(new{q,a=answer});
                }
                status.Text="在听";tip.Text="可以接着说，安静 25 秒后挂断";
                await Wait(()=>!monitor.IsCompleted,36);Check();
                var next=await monitor;
                if(!next.B("buffered"))throw new InvalidOperationException(next.S("issue"));
                buffered=true;
            }
        }catch(Exception e){
            if(turn==session&&voiceOn){
                EndCall();if(e is not OperationCanceledException&&Active)Toast(e.Message);
            }
        }
    }
}
