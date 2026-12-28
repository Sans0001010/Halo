using Microsoft.UI.Xaml.Controls;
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
    void ModelPage(){
        var money=state["budget"];
        bool has=money.B("has_key");
        Add(Text(Cloud?"GPT":"连接 GPT",16,true));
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
