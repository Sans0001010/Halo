using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Automation;
namespace Halo;
public sealed partial class MainWindow{
    void AudioPage(){
        const string name="声音与手机";
        string[] profiles=["open","closed","desk","night"];
        string[] names=["卧室开门","卧室关门","电脑前","夜间"];
        var a=state["audio"];
        var dev=state.Rows("devices").FirstOrDefault(d=>d.B("default"));
        string device=dev.S("id"),profile=a.S("profile");
        bool speaker=device!=""&&dev.S("kind")=="speaker"&&!dev.B("muted")&&dev.N("volume")>0;
        var select=new ComboBox{ItemsSource=names,SelectedIndex=Array.IndexOf(profiles,profile),MinWidth=130};
        AutomationProperties.SetName(select,"使用场景");
        Add(Two(Text("使用场景",15,true),select));
        var bind=Btn("确认外放",()=>{
            if(select.SelectedIndex<0)return;
            string p=profiles[select.SelectedIndex];
            Confirm($"确认「{dev.S("name")}」连接的是实体外放音箱，没有与耳机共用？将切换到「{names[select.SelectedIndex]}」，未保存的调节会失效。",async ()=>
                await Act("audio","select",new{profile=p,device_id=device,alias=a.S("alias")==""?"电脑房音箱":a.S("alias")}));
        });
        bind.IsEnabled=speaker;
        Add(Two(Text(device==""?"未检测到输出设备":dev.S("name")),bind));
        var volume=new Slider{Minimum=0,Maximum=Math.Max(1,a.N("limit")),Value=a.N("volume"),StepFrequency=1};
        AutomationProperties.SetName(volume,"Halo 音量");
        var level=Text(a.S("volume")+"%",16,true);
        Add(Two(Text("Halo 音量"),level));Add(volume);
        int[] delays=[0,5,15,30,45,60,90];
        var delay=new ComboBox{ItemsSource=delays.Select(v=>v==0?"立即播放":v+" 秒后").ToArray(),SelectedIndex=0,MinWidth=130};
        AutomationProperties.SetName(delay,"延迟试听");
        Add(Two(Text("延迟试听"),delay));
        var preview=Btn("试听",async ()=>{if(delay.SelectedIndex>=0)await Act("voice","preview",new{delay=delays[delay.SelectedIndex]});},true);
        var stop=Btn("停止",async ()=>await Act("playback","stop"));
        var save=Btn("保存当前档",()=>Confirm("确认刚才听到的音量适合这个场景？保存后会替换当前档位。",async ()=>await Act("profiles",profile)));
        var actions=Row();actions.Children.Add(preview);actions.Children.Add(stop);actions.Children.Add(save);Add(actions);
        var note=Sub("",13);Add(note);
        var morning=Btn("设为晨报默认档",async ()=>await Act("audio","default",new{profile}));Add(morning);
        Link("\uE8EA","手机配对");
        Link("\uE767","音色与音量上限");
        bool syncing=false,changing=false;int serial=0;
        updateModal=()=>{
            var now=state["audio"];var playback=now?["playback"];
            bool match=select.SelectedIndex>=0&&profiles[select.SelectedIndex]==profile&&now.S("profile")==profile;
            bool valid=match&&now.B("ready")&&state.S("device_id")==device&&speaker;
            bool enabled=valid&&!playback.B("morning");
            if(!changing){syncing=true;volume.Maximum=Math.Max(1,now.N("limit"));volume.Value=now.N("volume");level.Text=now.S("volume")+"%";syncing=false;}
            volume.IsEnabled=enabled;
            preview.IsEnabled=enabled&&!Playing&&!changing&&now.N("volume")>0;
            stop.IsEnabled=Playing;save.IsEnabled=enabled&&!changing&&!Playing&&!now.B("saved");
            morning.IsEnabled=enabled&&now.B("saved")&&!Playing&&!changing&&now.S("default_profile")!=profile;
            bind.IsEnabled=speaker&&!Playing&&state.Rows("devices").Any(d=>d.B("default")&&d.S("id")==device);
            note.Text=playback.S("state")=="queued"?"将在 "+playback.S("remaining")+" 秒后试听":
                !match?"请确认所选场景的外放音箱。":!valid?now.S("reason"):now.B("saved")?"当前档已保存":playback.S("message");
        };
        select.SelectionChanged+=(_,_)=>updateModal?.Invoke();
        volume.ValueChanged+=async (_,e)=>{
            if(syncing||!volume.IsEnabled)return;
            changing=true;int ticket=++serial;int value=(int)e.NewValue;
            level.Text=value+"%";updateModal?.Invoke();await Task.Delay(130);
            if(ticket!=serial||section!=name||!volume.IsLoaded)return;
            if(volume.IsEnabled&&profile==state["audio"].S("profile")&&device==state.S("device_id"))await Act("audio","volume",new{volume=value});
            if(ticket==serial){changing=false;updateModal?.Invoke();}
        };
        updateModal();
    }
}
