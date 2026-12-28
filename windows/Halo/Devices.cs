using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media.Imaging;
using Windows.Storage.Streams;
using System.Text.Json.Nodes;
namespace Halo;
public sealed partial class MainWindow{
    void Tuning(){
        var audio=state["audio"];var names=state.Rows("presets").Select(v=>v.ToString()).ToArray();
        var alias=new TextBox{Header="音箱名称",Text=audio.S("alias"),MaxLength=32};
        Add(alias);
        Add(Btn("使用此名称",()=>{var device=state.S("device_id");var name=alias.Text.Trim();
            Confirm("重新选择当前设备并命名为「"+name+"」？请核实为独立外放，未保存的调整可能失效。",async ()=>await Act("audio","select",new{device_id=device,alias=name,profile=audio.S("profile")}));
        }));
        if(names.Length>0){
            var preset=new ComboBox{Header="本机音色",ItemsSource=names,SelectedIndex=Array.IndexOf(names,audio.S("voice")),HorizontalAlignment=HorizontalAlignment.Stretch};
            Add(preset);Add(Btn("切换音色",()=>{if(preset.SelectedItem is string name)Confirm("切换为「"+name+"」后需要重新确认外放并试听。",async ()=>await Act("voice","preset",new{name}));}));
        }
        var cap=new NumberBox{Header="Halo 音量上限 (%)",Value=audio.N("limit"),Minimum=1,Maximum=60,SpinButtonPlacementMode=NumberBoxSpinButtonPlacementMode.Inline};
        Add(cap);Add(Btn("应用上限",()=>{
            if(!double.IsFinite(cap.Value))return;
            int limit=(int)cap.Value;
            Confirm("将当前档位的 Halo 音量上限设为 "+limit+"%？系统总音量不变。",async ()=>await Act("audio","limit",new{limit}));
        }));
        Add(Sub(audio.S("phrase")));
    }
    async Task LoadQR(Image image,string uri){
        if(!uri.StartsWith("data:image/png;base64,",StringComparison.Ordinal)||uri.Length>80000)return;
        try{
            using var stream=new InMemoryRandomAccessStream();
            using var writer=new DataWriter(stream);writer.WriteBytes(Convert.FromBase64String(uri.Split(',')[1]));
            await writer.StoreAsync();writer.DetachStream();stream.Seek(0);
            var bitmap=new BitmapImage();await bitmap.SetSourceAsync(stream);image.Source=bitmap;
        }catch{Toast("请使用上方地址。");}
    }
    void Pairing(){
        var pair=state["pair"];string check=pair.S("check"),code=pair.S("code"),url=pair.S("url");
        var connected=pair.B("connected");
        var status=Sub("",14);Add(status);
        if(url.StartsWith("https://")){
            var address=Text(url);address.IsTextSelectionEnabled=true;Add(address);
            if(pair.S("qr")!=""){var img=new Image{Height=150,Width=150};Add(img);_=LoadQR(img,pair.S("qr"));}
            var info=Text("公开根证书\n"+pair.S("certificate")+"\nSHA-256\n"+pair.S("digest"),13);
            info.IsTextSelectionEnabled=true;Add(info);Add(Sub("只传输公开的 .cer 文件。在可信设备核对指纹，不绕过证书警告。"));
            Add(Btn("关闭局域网并撤销配对",async ()=>{if(await Act("attention","lan_disable"))Page("手机配对");}));
        }else{
            Add(Sub("仅本机可用。没有手机时可用「声音与手机」中的延迟试听。",13));
            Add(Btn("选择家庭网络",async ()=>{
                try{
                    var choices=await Request("attention","lan_list");
                    if(section!="手机配对")return;
                    if(!choices.Rows("options").Any()){Toast("未找到可用的专用局域网 IPv4 地址。");return;}
                    foreach(var opt in choices.Rows("options")){
                        string ip=opt.S("ip"),subnet=opt.S("subnet");
                        Add(Btn(ip+"  ·  "+subnet,()=>Confirm($"在 {ip}:{(Demo?9866:9865)} 向 {subnet} 开放 30 分钟？将创建或复用本机 HTTPS 证书，撤销现有配对。不会自动安装证书或更改防火墙。",async ()=>await Act("attention","lan_enable",new{ip,subnet,confirmed=true}))));
                    }
                }catch(Exception e){Toast(e.Message);}
            }));
        }
        if(check!=""){
            Add(Text("核对号   "+check,24,true));
            var extra=new CheckBox{Content="同时允许本机指令和普通待办"};Add(extra);
            Add(Btn("两端一致，允许配对",async ()=>{
                if(await Act("pair","approve",new{check,companion=extra.IsChecked==true}))Page("手机配对");
            },true));
        }else if(code!="")Add(Text("配对码   "+code,24,true));
        else if(!connected)Add(Btn("生成一次性配对码",async ()=>{if(await Act("pair","start"))Page("手机配对");},true));
        if(code!=""||connected||check!="")Add(Btn("撤销并停止",async ()=>{if(await Act("pair","revoke"))Page("手机配对");}));
        updateModal=()=>{
            var p=state["pair"];
            if(url!=p.S("url")||check!=p.S("check")||code!=p.S("code")||connected!=p.B("connected")){Page("手机配对");return;}
            status.Text=connected?(p.B("companion")?"已连接 · 普通待办与本机指令":"已连接 · 仅试听控制"):p.N("expires")>0?"剩余 "+p.N("expires")+" 秒":"尚未配对";
        };updateModal();
    }
}
