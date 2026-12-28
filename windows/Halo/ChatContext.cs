using System.Text;
using System.Text.Json.Nodes;

namespace Halo;

public sealed partial class MainWindow {
    // The text allowance is below the transport and accounting ceilings. Include
    // per-message framing so even very short exchanges fit the same envelope.
    static int TurnBytes(Turn t)=>48+Encoding.UTF8.GetByteCount(t.Query)+Encoding.UTF8.GetByteCount(t.ModelContext);
    static object PairForModel(Turn t)=>new{q=t.Query,a=t.ModelContext};

    async Task PrepareContext(Conversation c,Turn pendingTurn,Dictionary<string,object> data){
        var shared=Shared();
        bool continuous=state.B("continuous");
        var turns=c.Turns.Skip(continuous?c.Summarized:0)
            .Where(t=>!t.Error&&t.Query!=""&&t.ModelContext!=""&&t.Mode!="revoked"&&t.Shared.IsSubsetOf(shared))
            .ToList();
        if(!continuous){
            // Older installations have only granted access to three previous turns.
            if(turns.Count>3)turns.RemoveRange(0,turns.Count-3);
        }else if(Encoding.UTF8.GetByteCount(c.Summary)+turns.Sum(TurnBytes)>16000){
            int tail=turns.Sum(TurnBytes),count=0,size=Encoding.UTF8.GetByteCount(c.Summary);
            while(count<turns.Count&&tail>7000){
                int bytes=TurnBytes(turns[count]);
                if(size+bytes>22000)break;
                size+=bytes;tail-=bytes;count++;
            }
            if(count==0||tail>11904)throw new InvalidOperationException("这段前文过长，原对话已保留。");
            var prefix=turns.GetRange(0,count);
            string epoch=state.S("epoch");
            pendingTurn.Compacting=true;Render();
            try{
                var compact=new Dictionary<string,object>{{"summary",c.Summary},{"context",prefix.Select(PairForModel).ToArray()}};
                if(c==primary&&prefix[^1].Request.Length==32)compact["through"]=prefix[^1].Request;
                var start=await Request("gpt","compact",compact);
                string id=start.S("id");
                if(id=="")throw new InvalidOperationException("未取得整理请求编号。");
                pendingTurn.Request=id;
                if(pendingTurn.Cancelled&&pending==pendingTurn)await Act("gpt","cancel");
                for(int i=0;;i++){
                    var job=state["chat"];
                    if(!Active||pending!=pendingTurn||current!=c||pendingTurn.Cancelled||!state.B("continuous")||
                       state.S("epoch")!=epoch||job.S("id")!=id||!job.B("compacting")||
                       !shared.SetEquals(Shared())||i>200)
                        throw new InvalidOperationException("整理已停止，原对话已保留。");
                    if(!job.B("busy")){
                        if(job.S("error")!="")throw new InvalidOperationException(job.S("error"));
                        string text=job.S("text");
                        if(string.IsNullOrWhiteSpace(text)||Encoding.UTF8.GetByteCount(text)>4096)
                            throw new InvalidOperationException("未取得有效摘要，原对话已保留。");
                        c.Summary=text;
                        foreach(var old in prefix)c.SummaryShares.UnionWith(old.Shared);
                        c.Summarized=c.Turns.IndexOf(prefix[^1])+1;
                        turns.RemoveRange(0,count);
                        break;
                    }
                    await Task.Delay(220);await Request();
                }
            }finally{
                pendingTurn.Compacting=false;pendingTurn.Request="";
                if(Active&&pending==pendingTurn)Render();
            }
        }
        if(continuous&&c.Summary!="")data["summary"]=c.Summary;
        if(turns.Count>0)data["context"]=turns.Select(PairForModel).ToArray();
    }
}
