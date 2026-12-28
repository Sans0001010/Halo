using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using System.Text.Json.Nodes;
namespace Halo;
public sealed partial class MainWindow{
    void Details(string label,string text){
        if(!string.IsNullOrWhiteSpace(text))Add(Two(Text(label),Sub(text,13)));
    }
    void Library(){
        var lib=state["library"];
        if(Demo)Add(Btn("添加演练样本",async ()=>{if(await Act("life","sample"))Page("生活与成长");}));
        foreach(var m in lib.Rows("modules")){
            var name=m.S("name");
            Link("\uE8A5",name,()=>Module(m),m.B("paused")?"暂停":"");
        }
    }
    void Module(JsonNode m){
        options!.Children.Clear();errorLine!.Visibility=Hide;
        string key=m.S("id");bool paused=m.B("paused");
        Add(Text(m.S("name"),20,true));Add(Sub(m.S("intro"),14));Add(Text(m.S("summary")));
        Add(Btn(paused?"恢复记录":"暂停模块",()=>Confirm(paused?"恢复此模块的记录功能？":"暂停此模块以及相关任务和提醒？",async ()=>await Act("life","pause",new{module=key,paused=!paused}))));
        if(!paused){
            var source=new TextBox{PlaceholderText="资料来源",MaxLength=120};
            if(key=="info")Add(source);
            var entry=new TextBox{PlaceholderText=m.S("example"),MaxLength=key=="agenda"?100:240};
            Add(entry);
            var tags=m.Rows("tags").Select(t=>t.ToString()).ToList();
            if(key is not ("agenda" or "growth"))tags.Insert(0,"保存记录");
            var kind=new ComboBox{ItemsSource=tags,SelectedIndex=0,HorizontalAlignment=HorizontalAlignment.Stretch};
            Add(Two(kind,Btn("记录",async ()=>{
                var tag=kind.SelectedItem?.ToString();
                if(!string.IsNullOrWhiteSpace(tag)&&await Act("life","record",new{module=key,text=entry.Text.Trim(),source=source.Text.Trim(),tag=tag=="保存记录"?"":tag}))
                    RefreshModule(key);
            },true)));
            if(key=="info"){
                var search=new TextBox{PlaceholderText="搜索近 30 天的资料",MaxLength=60};
                var hits=Column();
                Add(Two(search,Btn("搜索",async ()=>{
                    try{var result=await Request("life","research",new{query=search.Text.Trim()});
                        hits.Children.Clear();var ids=result.Rows("matches").Select(s=>s.ToString());
                        foreach(var r in state["library"].Rows("records").Where(r=>ids.Contains(r.S("id"))))
                            hits.Children.Add(Text(r.S("text")+"\n"+r.S("source")));
                        if(hits.Children.Count==0)hits.Children.Add(Sub("未找到匹配项"));
                    }catch(Exception e){Toast(e.Message);}
                })));Add(hits);
            }
            if(key=="work"&&state["library"]?["virtual"] is {} desk){
                Add(Text(desk.S("window"),15,true));
                foreach(var (title,index) in new[]{"已确认保存进度","已记录遗留问题","已安排下次第一步"}.Select((x,i)=>(x,i))){
                    var b=Btn(title,async ()=>{if(await Act("life","desk",new{op="check",step=index,version=desk.N("version")}))RefreshModule(key);});
                    b.IsEnabled=!desk.Rows("checked").Any(x=>x.ToString()==index.ToString());Add(b);
                }
                Add(Btn("关闭清单",async ()=>{if(await Act("life","desk",new{op="close",version=desk.N("version")}))RefreshModule(key);}));
            }
        }
        Add(Btn("返回全部模块",()=>Page("生活与成长")));Enter(options);
    }
    void RefreshModule(string key){
        if(section=="生活与成长"&&state["library"].Rows("modules").FirstOrDefault(x=>x.S("id")==key) is {} item)Module(item);
    }
    void Timeline(){
        var search=new TextBox{PlaceholderText="搜索内容、模块或来源",MaxLength=80};
        var rows=Column(15);Add(search);Add(rows);
        void Filter(){
            rows.Children.Clear();var lib=state["library"];
            var names=lib.Rows("modules").ToDictionary(x=>x.S("id"),x=>x.S("name"));
            var found=lib.Rows("records").Where(r=>(r.S("text")+r.S("source")+r.S("tag")+names.GetValueOrDefault(r.S("module"))).Contains(search.Text.Trim(),StringComparison.OrdinalIgnoreCase));
            foreach(var r in found){
                string body=r.S("text"),id=r.S("id");long version=r.N("version");
                var detail=Column(4);detail.Children.Add(Text(body==""?r.S("tag"):body));
                detail.Children.Add(Sub(names.GetValueOrDefault(r.S("module"))+"  ·  "+r.S("at")+"  "+r.S("source")));
                var commands=Row(3);
                if(r.S("tag")==""&&r["task_id"]==null)commands.Children.Add(Icon("\uE70F","更正",()=>{
                    var input=new TextBox{Text=body,MaxLength=240};
                    detail.Children.Add(input);detail.Children.Add(Btn("核对更正",()=>{
                        string revised=input.Text.Trim();
                        Confirm("将下列记录更正为新内容？\n\n"+body+"\n→ "+revised,async ()=>await Act("life","correct",new{id,version,text=revised,confirmed=true}));
                    }));
                }));
                commands.Children.Add(Icon("\uE74D","查看遗忘范围",async ()=>{
                    try{var p=await Request("life","preview",new{id,version});
                        if(p.S("ticket")==""){Toast(p.S("reply"));return;}
                        if(section=="私人时间线")Confirm(p.S("reply")+"\n\n"+body,async ()=>await Act("life","forget",new{id,version,ticket=p.S("ticket"),confirmation="遗忘演练样本"}));
                    }catch(Exception e){Toast(e.Message);}
                }));
                rows.Children.Add(Two(detail,commands));
            }
            if(rows.Children.Count==0)rows.Children.Add(Sub("没有匹配的记录。",14));
        }
        search.TextChanged+=(_,_)=>Filter();Filter();
    }
    void ReminderLog(){
        Add(Text(state.S("situation"),16,true));Add(Sub(state.S("attention_reason"),13));
        foreach(var x in state.Rows("log"))Add(Two(Text(x.S("detail")),Sub(x.S("at"))));
        if(state["options"].B("notifications"))Add(Btn("测试一次静音通知",async ()=>{
            if(await Act("attention","test_notice"))Toast("已请求系统显示静音通知。");
        }));
    }
    void Billing(){
        var b=state["budget"];var d=state["bills"];
        Add(Text(d.S("month")+"    美元",16,true));
        foreach(var (key,title) in new[]{("limit","本月上限"),("spent","已结算"),("reserved","预留"),("uncertain","待核实"),("remaining","剩余预算")})
            Details(title,(b.N(key)/1e6).ToString("0.00####"));
        Details("文字及主动判断",(d?["by_kind"].N("text")/1e6)?.ToString("0.00####")??"");
        Details("语音",(d?["by_kind"].N("voice")/1e6)?.ToString("0.00####")??"");
        Add(Sub(b.B("provider")?"沿用平台额度设置，不自动充值。":"当前没有使用平台额度模式。",13));
        var amount=new NumberBox{Header="可选 · 手动核对余额（美元）",Minimum=0,Maximum=100000};
        Add(amount);Add(Btn("改用手动核对",()=>{
            if(!double.IsFinite(amount.Value)){Toast("请先填写已核实余额。");return;}
            long balance=(long)Math.Floor(amount.Value*1000000);
            Confirm($"使用已核实的 {balance/1e6:0.00####} 美元作为本次可用上限？仅有效 10 分钟。",async ()=>await Act("gpt","confirm",new{balance,confirmed=true}));
        }));
    }
}
