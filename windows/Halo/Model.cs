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
    void ModelPicker(string kind,string label){
        var items=state["models"].Rows(kind).ToList();
        var previous=SelectedModel(kind);
        int index=items.FindIndex(x=>x.S("id")==state.S(kind+"_model"));
        var picker=new ComboBox{Header=label,HorizontalAlignment=HorizontalAlignment.Stretch,
            ItemsSource=items.Select(x=>x.S("name")).ToArray(),SelectedIndex=index,
            IsEnabled=items.Count>0&&pending==null&&!voiceOn&&!state.B("busy")};
        if(previous!=null)ToolTipService.SetToolTip(picker,previous.S("id"));
        picker.SelectionChanged+=async (_,_)=>{
            if(section!="GPT 与语音"||picker.SelectedIndex<0||picker.SelectedIndex==index||!picker.IsEnabled)return;
            var choice=items[picker.SelectedIndex];
            long reserve=choice.N("reserve");
            string model=choice.S("id");
            async Task<bool> Save()=>await Act("gpt","select_model",new{kind,model,reserve,confirmed=true});
            if(previous==null||reserve>previous.N("reserve")){
                Confirm($"将{label}切换到 {choice.S("name")}？\n\n每次请求最多预留 ${reserve/1e6:F2}，按实际用量结算。月上限不变。",Save);
                return;
            }
            picker.IsEnabled=false;
            if(await Save()){
                if(section=="GPT 与语音")Page(section);
            }else{picker.SelectedIndex=index;picker.IsEnabled=true;}
        };
        Add(picker);
    }
    void ModelPage(){
        var money=state["budget"];
        bool has=money.B("has_key");
        if(Cloud){
            ModelPicker("text","文字聊天");
            ModelPicker("voice","实时通话");
            Add(Sub("主动问候和前文摘要使用 GPT-5.4 mini",12));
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
