using Microsoft.UI.Xaml;
using System.Text.Json.Nodes;

namespace Halo;
public sealed partial class MainWindow {
    // Only the desktop owner's unlocked profile can return a page. Read through the
    // existing authenticated bridge, never a second file path in the UI process.
    async Task<JsonNode> ReadPage(JsonNode snapshot,long before){
        var read=new{op="desktop",area="gpt",action="history",data=new{before},
                     id=Guid.NewGuid().ToString("N"),epoch=snapshot.S("epoch")};
        var page=await Task.Run(()=>Core.Invoke(read));
        if(ended)throw new OperationCanceledException();
        if(page.S("issue")!="")throw new InvalidOperationException(page.S("issue"));
        if(page.B("locked")||page.S("epoch")!=snapshot.S("epoch")||
           page.S("conversation")!=snapshot.S("conversation")||page["result"]?["rows"] is not JsonArray)
            throw new InvalidOperationException("个人档案已变化，稍后重新读取。");
        return page;
    }

    static HashSet<string> SavedShares(JsonNode item)=>item.Rows("shares").Select(x=>x.ToString()).ToHashSet();

    static Turn FromHistory(JsonNode r){
        var mode=r.S("mode");
        var t=new Turn(r.S("q"),mode){
            Request=r.S("id"),Restored=true,Reply=r.S("a"),Shared=SavedShares(r),
            Card=r["card"]?.DeepClone(),Forecast=r.S("forecast"),Error=mode=="error"
        };
        // Historical receipts have no command buttons or authority. Only restore
        // the model-safe part, never a local result, proposal ticket or recording.
        if(mode=="gpt")t.ModelContext=t.Reply;
        if(mode is "weather" or "tool")t.ModelContext=r.S("context");
        if(mode=="proposal"){t.NotApplied=true;t.Mode="tool";}
        if(mode=="prompt")t.Prompt=new JsonObject{["id"]=t.Request,["at"]=r.N("at"),["smart"]=r.B("smart")};
        return t;
    }

    static void PrependPage(Conversation c,JsonNode page){
        var rows=page.Rows("rows").ToArray();
        if(c.Oldest==0){
            c.Summary=page.S("summary");c.SummaryShares=SavedShares(page);c.Through=page.N("through");
        }
        c.HasEarlier=page.B("older");
        if(rows.Length==0){c.HasEarlier=false;return;}
        c.Oldest=rows[0].N("seq");
        c.Turns.InsertRange(0,rows.Select(FromHistory));
        c.Summarized+=rows.Count(r=>r.N("seq")<=c.Through);
    }

    async Task<JsonNode> RestorePrimary(JsonNode snapshot){
        var c=new Conversation();
        do{
            snapshot=await ReadPage(snapshot,c.Oldest);
            PrependPage(c,snapshot["result"]!);
            snapshot.AsObject().Remove("result");
        }while(c.HasEarlier&&c.Oldest>c.Through+1&&snapshot.B("continuous"));
        foreach(var t in c.Turns.Where(t=>t.Mode=="pending")){
            if(snapshot["chat"].S("id")==t.Request&&snapshot["chat"].B("busy")){
                t.Mode="gpt";pending=t;
            }else{
                t.Mode="error";t.Error=true;t.Reply="上次回复中断，未自动重发。";
            }
        }
        current=primary=c;
        return snapshot;
    }

    async void EarlierClick(object sender,RoutedEventArgs e){
        if(!Active||pending!=null||submitting||!Earlier.IsEnabled)return;
        var c=current;
        Earlier.IsEnabled=false;
        await gate.WaitAsync();
        try{
            if(!Active||current!=c||pending!=null||submitting)return;
            var height=History.ScrollableHeight;
            var offset=History.VerticalOffset;
            if(FirstVisible==0&&c.HasEarlier&&c==primary){
                var fresh=await ReadPage(state,c.Oldest);
                if(!Active||current!=c||pending!=null||submitting)return;
                PrependPage(c,fresh["result"]!);
                fresh.AsObject().Remove("result");
                Apply(fresh);
            }
            c.Visible=Math.Min(c.Visible+32,c.Turns.Count);
            Render(scroll:false);
            History.UpdateLayout();
            History.ChangeView(null,Math.Max(0,offset+History.ScrollableHeight-height),null,true);
        }catch(Exception ex){if(!ended)Protect(ex.Message);}
        finally{gate.Release();if(!ended)Earlier.IsEnabled=true;}
    }
}
