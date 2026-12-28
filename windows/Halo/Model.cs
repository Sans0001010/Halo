using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml;
using System.Text.Json.Nodes;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.RegularExpressions;
namespace Halo;
public sealed partial class MainWindow{
    [StructLayout(LayoutKind.Sequential)] struct Blob {public int Size;public nint Pointer;}
    [DllImport("crypt32.dll",SetLastError=true)]static extern bool CryptProtectData(ref Blob input,nint desc,nint entropy,nint reserved,nint prompt,uint flags,out Blob output);
    [DllImport("kernel32.dll")]static extern nint LocalFree(nint pointer);
    static string Seal(string key){
        var bytes=Encoding.ASCII.GetBytes(key);
        var pin=GCHandle.Alloc(bytes,GCHandleType.Pinned);
        try{
            var blob=new Blob{Size=bytes.Length,Pointer=pin.AddrOfPinnedObject()};
            if(!CryptProtectData(ref blob,0,0,0,0,1,out var output))throw new InvalidOperationException();
            try{var enc=new byte[output.Size];Marshal.Copy(output.Pointer,enc,0,enc.Length);return Convert.ToBase64String(enc);}
            finally{LocalFree(output.Pointer);}
        }finally{Array.Clear(bytes);pin.Free();}
    }
    JsonNode? SelectedModel(string kind)=>state["models"].Rows(kind)
        .FirstOrDefault(x=>x.S("id")==state.S(kind+"_model"));
    string ModelName(string kind)=>SelectedModel(kind)?.S("name")??"选择型号";
    static int ModelOrder(JsonNode item)=>item.S("family") switch {
        "gpt-6.2-sol"=>0,"gpt-6.1-terra"=>1,"gpt-6-luna"=>2,"gpt-6.3-astra"=>3,
        _ when item.S("id").EndsWith("-healthcare")=>9,
        _ when item.S("family").StartsWith("gpt-6")=>4,
        _ when item.S("family").StartsWith("gpt-5.6")=>5,
        _=>6
    };
    static string Rate(JsonNode item,string kind){
        double divisor=kind=="voice"?10.0:1000.0;
        return $"输入 ${item.N("input_rate")/divisor:0.###}   输出 ${item.N("output_rate")/divisor:0.###}";
    }
    async Task ChooseModel(string kind,JsonNode choice){
        string id=choice.S("id"),page=section;
        if(id==state.S(kind+"_model"))return;
        var previous=SelectedModel(kind);
        long reserve=choice.N("reserve");
        async Task<bool> Save()=>await Act("gpt","select_model",new{kind,model=id,reserve,confirmed=true});
        if(previous==null||reserve>previous.N("reserve")){
            string unit=kind=="text"?"文字":"音频";
            Confirm($"切换到 {choice.S("name")}？\n\n每百万{unit} token\n{Rate(choice,kind)}\n\n每次请求预留 ${reserve/1e6:F2}，按用量结算。月上限不变。",Save);
            return;
        }
        bool ok=await Save();
        if(page==section&&ok)Page(page);
    }
    void ModelPicker(string kind,string label){
        var items=state["models"].Rows(kind).OrderBy(ModelOrder)
            .GroupBy(x=>x.S("family")).Select(g=>g.FirstOrDefault(x=>x.S("id")==state.S(kind+"_model"))??g.First()).ToList();
        var previous=SelectedModel(kind);
        int index=items.FindIndex(x=>x.S("id")==state.S(kind+"_model"));
        var picker=new ComboBox{Header=label,HorizontalAlignment=HorizontalAlignment.Stretch,
            ItemsSource=items.Select(x=>x.S("name")).ToArray(),SelectedIndex=index,
            IsEnabled=items.Count>0&&pending==null&&!voiceOn&&!state.B("busy")};
        if(previous!=null)ToolTipService.SetToolTip(picker,previous.S("id"));
        picker.SelectionChanged+=async (_,_)=>{
            if(section!="GPT 与语音"||picker.SelectedIndex<0||picker.SelectedIndex==index||!picker.IsEnabled)return;
            var choice=items[picker.SelectedIndex];
            picker.IsEnabled=false;
            await ChooseModel(kind,choice);
            picker.SelectedIndex=index;picker.IsEnabled=true;
        };
        Add(picker);
    }
    static string OtherUse(string id){
        if(id.Contains("translat"))return "翻译";
        if(id.Contains("transcrib")||id.Contains("whisper"))return "语音转写";
        if(id.Contains("tts"))return "语音合成";
        if(id.Contains("image"))return "图像生成";
        if(id.Contains("embedding"))return "向量";
        if(id.Contains("moderation"))return "审核";
        if(id.Contains("search"))return "搜索接口";
        if(id.Contains("live"))return "Live 接口";
        if(id.Contains("audio"))return "音频接口";
        return "未适配";
    }
    void ModelDirectory(){
        var models=state["models"];
        var search=new TextBox{PlaceholderText="搜索型号或版本",MaxLength=120};
        var refresh=Icon("\uE72C","从 OpenAI 刷新模型列表",async ()=>{
            if(await Act("gpt","refresh_models",new{confirmed=true})&&section=="模型目录")Page(section);
        });
        Add(Two(search,refresh));
        bool loading=models.B("refreshing");
        refresh.IsEnabled=!loading;
        if(loading)Add(Sub("正在读取 OpenAI 项目…",12));
        else if(models.S("issue")!="")Add(Sub(models.S("issue"),12));
        else if(models.N("updated")==0)Add(Sub("当前为内置目录。刷新可查看项目型号。",12));
        var rows=Column(4);Add(rows);
        void ListModels(){
            rows.Children.Clear();
            string q=search.Text.Trim();
            bool Match(string s)=>s.Contains(q,StringComparison.OrdinalIgnoreCase);
            foreach(string kind in new[]{"text","voice","other"}){
                var group=models.Rows(kind).Where(x=>kind=="other"?Match(x.ToString())||Match(OtherUse(x.ToString())):
                    Match(x.S("name"))||Match(x.S("id"))).OrderBy(x=>kind=="other"?0:ModelOrder(x)).ToArray();
                if(group.Length==0)continue;
                string label=kind=="text"?"文字聊天":kind=="voice"?"实时通话":"其他用途 · 仅查看";
                rows.Children.Add(Sub($"{label}   {group.Length}",13));
                foreach(var m in group){
                    if(kind=="other"){
                        rows.Children.Add(Two(Text(m.ToString(),12),Sub(OtherUse(m.ToString()),12)));
                        continue;
                    }
                    var btn=Btn("",async ()=>await ChooseModel(kind,m));
                    bool picked=state.S(kind+"_model")==m.S("id");
                    btn.IsEnabled=!picked&&!voiceOn&&pending==null&&!state.B("busy");
                    btn.HorizontalAlignment=btn.HorizontalContentAlignment=HorizontalAlignment.Stretch;
                    var copy=Column(2);
                    copy.Children.Add(Text(m.S("id"),13,true));
                    copy.Children.Add(Sub(Rate(m,kind)+(kind=="text"?" / 百万文字 token":" / 百万音频 token"),11));
                    btn.Content=Two(copy,Text(picked?"✓":"",14));
                    rows.Children.Add(btn);
                }
            }
            if(rows.Children.Count==0)rows.Children.Add(Sub("没有找到匹配的型号。",13));
        }
        ListModels();search.TextChanged+=(_,_)=>ListModels();
        updateModal=()=>{if(loading&&!state["models"].B("refreshing"))Page("模型目录");};
    }
    void ModelPage(){
        var money=state["budget"];
        bool has=money.B("has_key");
        if(Cloud){
            ModelPicker("text","文字聊天");
            ModelPicker("voice","实时通话");
            var models=state["models"];
            int count=new[]{"text","voice","other"}.Sum(key=>models.Rows(key).Count());
            Link("\uE8F1","模型目录",value:models.N("updated")>0?count+" 个":"");
            var automatic=state["options"].B("learning")&&state.S("text_model")=="gpt-6.2-sol"?"GPT-6.2 Sol":"GPT-5.4 mini";
            Add(Sub($"主动判断用 {automatic}，摘要用 GPT-5.4 mini",12));
        }else Add(Text("连接 GPT",16,true));
        if(Cloud&&!state.B("ready"))Add(Sub(state.S("reason"),13));
        if(money?["limit"]!=null)Add(Sub($"本月已用 {money.N("spent")/1e6:F4} 美元    预留 {money.N("reserved")/1e6:F2}    上限 {money.N("limit")/1e6:F0}",13));
        if(has&&(!Cloud||!money.B("provider")||!state.B("ready"))){
            Add(Btn("使用 GPT",()=>Confirm("把你发送的对话（含提醒、任务和记忆请求）及已授权的上下文发给 OpenAI。沿用 Halo 月上限，无需手动核对余额，不自动充值。未核实的费用仍会预留。",async ()=>await Act("gpt","use_provider",new{confirmed=true})),true));
        }
        if(Cloud){
            bool continuous=state.B("continuous");
            Add(Btn(continuous?"关闭连续对话":"开启连续对话",()=>Confirm(continuous?
                "停止自动整理前文。之后仅带最近三轮问答。":
                "按内容长度保留同一会话的 GPT 问答，接近上限时由 GPT 压缩早期内容。每次压缩最多预留 0.03 美元，计入原月预算。摘要只在当前会话使用。",
                async()=>await Act("gpt","continuous",new{enabled=!continuous,confirmed=true}))));
        }
        if(Cloud)Add(Btn("停用 GPT",async ()=>{if(await Act("gpt","close"))Page(section);}));
        var box=new PasswordBox{PlaceholderText=has?"已保存项目密钥":"OpenAI API Key",MaxLength=4096,PasswordRevealMode=PasswordRevealMode.Hidden};
        Add(Two(box,Btn(has?"更换":"保存",()=>{
            string k=box.Password;box.Password="";
            if(!Regex.IsMatch(k,@"\Ask-[a-zA-Z0-9_-]{1,4093}\z")){Toast("请核对项目密钥。");return;}
            try{var enc=Seal(k);Confirm(has?"更换本机保存的密钥？原密钥将被覆盖。":"仅用本机 Windows 账户加密保存此密钥。",async ()=>await Act("gpt","save_key",new{@sealed=enc}));}
            catch{Toast("密钥未保存，Windows 加密失败。");}
        })));
        Link("\uE767","声音与手机");
        Link("\uE8A5","费用明细");
    }
}
