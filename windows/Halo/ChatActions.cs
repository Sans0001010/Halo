using Microsoft.UI.Xaml;
using System.Text.Json.Nodes;
using System.Runtime.InteropServices;
namespace Halo;
public sealed partial class MainWindow{
    HashSet<string> visibleIds=new();
    [DllImport("user32")]static extern nint GetForegroundWindow();
    nint Hwnd=>WinRT.Interop.WindowNative.GetWindowHandle(this);
    void ViewInbox(object s,RoutedEventArgs e){
        if(Active&&visibleIds.Count>0)SwitchTo(primary);
    }
    bool marking;
    void SyncInbox(){
        if(pending!=null||submitting||modal!=null||!Active)return;
        var inbox=state.Rows("inbox").ToList();
        var ids=inbox.Select(r=>r.S("id")).ToHashSet();
        bool stale=visibleIds.Except(ids).Any();visibleIds=ids;
        foreach(var row in inbox){
            if(!primary.Turns.Any(x=>x.Prompt.S("id")==row.S("id"))){
                var prompt=new Turn("","prompt"){Prompt=row,Reply=row.S("text")};
                if(current==primary)Append(prompt);else primary.Turns.Add(prompt);
            }
        }
        if(stale)Render();
        Inbox.Visibility=inbox.Any(r=>!r.B("seen"))?Show:Hide;
        if(marking||hub!=""||current!=primary||Hwnd!=GetForegroundWindow())return;
        for(int i=0;i<current.Turns.Count&&i<Feed.Children.Count;i++){
            string id=current.Turns[i].Prompt.S("id");
            if(!inbox.Any(r=>r.S("id")==id&&!r.B("seen")))continue;
            var item=(FrameworkElement)Feed.Children[i];
            var y=item.TransformToVisual(History).TransformPoint(new(0,0)).Y;
            if(item.IsLoaded&&item.ActualHeight>0&&y>=0&&y<History.ActualHeight-32){
                _=Mark(id);break;
            }
        }
    }
    async Task Mark(string id){
        marking=true;try{await Act("attention","seen",new{id});}finally{marking=false;}
    }
    async Task Submit(Turn? retry=null){
        string q=retry?.Query??Entry.Text.Trim();
        if(q==""||!Active||hub!=""||pending!=null||submitting)return;
        submitting=true;Controls();
        long rev=revision;bool cloud=Cloud;var c=current;
        try{
            for(int i=0;state.B("assessing")&&i<42;i++){
                await Task.Delay(300);if(!Active||rev!=revision)return;
            }
            if(!Active||rev!=revision)return;
            if(state.B("busy")||state["writer"].B("busy")){Toast("正在处理上一轮，输入已保留。");return;}
            if(!cloud&&!Demo){OpenPage("GPT 与语音");return;}
            var last=c.City;var day=c.Day;var waiting=c.Waiting;var follow=c.Follow;
            var plan=await Request("gpt","plan",new{text=q,last,day,waiting,follow,question=c.Question,cloud});
            if(!Active||rev!=revision)return;
            string mode=plan.S("mode");
            if(mode=="paused"){Toast(state.S("reason"));return;}
            if(mode=="protected"){Toast("这条消息可能包含私人凭据，请先移除。");return;}
            if(!Demo&&mode!="gpt"){Toast("当前 GPT 暂不可用，消息未发送。");return;}
            if(mode=="weather"&&!state["options"].B("weather")){Toast("可在设置中开启在线天气。");return;}
            if(mode=="model"&&!state["writer"].B("available")){Toast("本地模型还未就绪。");return;}
            if(mode is not ("gpt" or "weather" or "direct" or "task" or "model")){Toast("请检查本机主机版本。");return;}
            if(retry!=null)c.Turns.Remove(retry);
            var localContext=c.Turns.Where(t=>mode=="model"&&!t.Error&&t.Query!=""&&
                t.Mode=="model"&&t.Reply!="").TakeLast(3).Select(t=>new{q=t.Query,a=t.Reply}).ToArray();
            var lastPrompt=c.Turns.LastOrDefault();
            string? opener=lastPrompt?.Mode=="prompt"&&lastPrompt.Prompt.B("smart")?lastPrompt.Prompt.S("id"):null;
            var t=pending=new Turn(q,mode){Shared=Shared()};stream=null;Append(t);
            if(retry==null&&Entry.Text.Trim()==q)Entry.Text="";
            if(!Active)return;
            c.Follow=c.Waiting=false;
            JsonNode answer;
            if(mode=="weather"){
                var p=plan["plan"];c.City=p.S("city");c.Day=p.N("day");
                if(p.S("error")!=""){c.Waiting=p.B("waiting");Finish(p.S("error"));return;}
                answer=await Request("gpt","weather",new{text=q,last,day,waiting,follow});
            }else if(mode=="direct"){
                answer=await Request("attention","say",plan.B("use_question")?new{text=q,question=c.Question}:(object)new{text=q});
                c.Question=answer.S("question");Finish(answer.S("reply"));return;
            }else if(mode=="task"){
                c.Question="";
                var tasks=state.Rows("tasks");
                var task=tasks.FirstOrDefault(x=>x.S("id")==state.S("target"))??tasks.FirstOrDefault();
                answer=await Request("life","chat",task!=null?new{text=q,@private=false,target=task.S("id"),version=task.N("version")}:(object)new{text=q,@private=false});
                Finish(answer.S("reply"));return;
            }else{
                var data=new Dictionary<string,object>{{"text",q}};
                if(mode=="gpt"){
                    data["primary"]=c==primary;
                    await PrepareContext(c,t,data);
                }
                else if(localContext.Length>0)data["context"]=localContext;
                if(!Active||pending!=t||revision!=rev)return;
                if(mode=="gpt"&&opener!=null)data["opener"]=opener;
                answer=await Request(cloud?"gpt":"writer","ask",data);
            }
            if(!Active||rev!=revision)return;
            t.Request=mode=="model"?state["writer"].S("generation"):answer.S("id");
            if(t.Request==""){Finish("无法确认本轮请求。",true);return;}
            if(opener!=null&&state.Rows("inbox").Any(r=>r.S("id")==opener))await Act("attention","respond",new{id=opener});
            Collect();timer.Interval=TimeSpan.FromMilliseconds(180);
        }catch(Exception ex){
            if(Active&&rev==revision){
                if(pending!=null){Finish(ex.Message,true);if(Entry.Text=="")Entry.Text=q;}
                else Toast(ex.Message);
            }
        }finally{submitting=false;Controls();InputFocus();}
    }
    void Collect(){
        if(pending is not {} t||t.Request==""||t.Compacting)return;
        bool local=t.Mode=="model";var job=state[local?"writer":"chat"];
        if(job.S(local?"generation":"id")!=t.Request){Finish("本轮已结束。",true);return;}
        string response=job.S(local?"answer":"text");
        if(job.B("busy")){
            if(!local&&response!=""&&response!=t.Reply){
                bool tail=History.ScrollableHeight-History.VerticalOffset<44;t.Reply=response;
                if(stream==null)Render();else stream.Text=response;
                if(tail)Tail();
            }
            return;
        }
        if(job.B("weather")){
            current.City=job.S("city");current.Day=job.N("day");t.Mode="weather";
        }
        if(t.Mode=="weather"){
            t.Card=job?["card"];t.Forecast=job.S("forecast");
            current.Follow=t.Forecast!="";current.Waiting=job.B("waiting_city");
        }
        if(job?["review"]!=null){t.Mode="proposal";t.Review=job["review"];t.ModelContext=t.Review.S("reply")+"（仅提议，尚未确认）";}
        else if(job.B("executed")){t.Mode="tool";t.ModelContext=job.S("spoken");}
        else if(job.B("local_only")){
            t.Mode="tool";t.NotApplied=true;
            if(job.B("clarification"))t.ModelContext=response+"（本轮没有执行操作）";
        }
        else if(t.Mode=="gpt"){
            t.ModelContext=response;
            if(current==primary)t.Shared.UnionWith(Shared());
        }
        else if(t.Mode=="weather")t.ModelContext="天气查询，日期偏移 "+current.Day+" 天。";
        Finish(response!=""?response:job.S("error"),response=="");
        if(!local&&!Demo&&Active&&!voiceOn&&response!=""&&t.Review==null&&
            state["audio"].B("read_replies")&&RouteKey()!="")_=ReadReply(t.Request);
    }
    async Task ReadReply(string request){
        try{await Request("speech","read",new{id=request});}
        catch(Exception ex){if(Active)Toast(ex.Message);}
    }
    void Finish(string text,bool error=false){
        if(pending is not {} t)return;
        t.Reply=string.IsNullOrEmpty(text)?"没有收到回复。":text;t.Error=error;
        pending=null;stream=null;Render();
        if(Feed.Children.LastOrDefault() is Microsoft.UI.Xaml.Controls.StackPanel row)Enter(row.Children.Last(),5);
    }
}
