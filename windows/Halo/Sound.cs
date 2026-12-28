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
        var choices=state.Rows("devices").Where(d=>d.S("kind")=="speaker").ToArray();
        string profile=a.S("profile");
        int selected=Array.FindIndex(choices,d=>d.S("id")==state.S("device_id"));
        var output=new ComboBox{ItemsSource=choices.Select(d=>d.S("name")).ToArray(),
            SelectedIndex=selected,PlaceholderText=choices.Length==0?"未检测到可用外放":"选择外放音箱",
            HorizontalAlignment=HorizontalAlignment.Stretch,IsEnabled=choices.Length>0};
        AutomationProperties.SetName(output,"Halo 扬声器");
        string Device()=>output.SelectedIndex<0?"":choices[output.SelectedIndex].S("id");
        if(!Demo){
            var speak=new ToggleSwitch{IsOn=a.B("read_replies"),OffContent="",OnContent="",MinWidth=54};
            AutomationProperties.SetName(speak,"朗读回复");
            var title=Column(2);
            title.Children.Add(Text("朗读回复",15,true));
            title.Children.Add(Sub("使用下方保存的音箱和音量"));
            Add(Two(title,speak));
            speak.Toggled+=async (_,_)=>{
                if(!Active||!speak.IsEnabled)return;
                speak.IsEnabled=false;
                await Act("speech","replies",new{enabled=speak.IsOn});
                speak.IsOn=state["audio"].B("read_replies");speak.IsEnabled=true;
            };
        }
        Add(Text("Halo 扬声器",15,true));Add(output);
        var select=new ComboBox{ItemsSource=names,SelectedIndex=Array.IndexOf(profiles,profile),MinWidth=130};
        AutomationProperties.SetName(select,"使用场景");
        var bind=Btn("确认外放",()=>{
            if(select.SelectedIndex<0||output.SelectedIndex<0)return;
            string p=profiles[select.SelectedIndex],device=Device();
            var dev=choices[output.SelectedIndex];
            var alias=state.S("device_id")==device?a.S("alias"):dev.S("name");
            if(alias.Length>32)alias=alias[..32];
            Confirm($"确认「{dev.S("name")}」是独立外放，没有与耳机共用？将使用「{names[select.SelectedIndex]}」档，未保存的调节会失效。",async ()=>
                await Act("audio","select",new{profile=p,device_id=device,alias}));
        });
        Add(Two(select,bind));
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
            string device=Device();
            var dev=state.Rows("devices").FirstOrDefault(d=>d.S("id")==device&&d.S("kind")=="speaker");
            bool speaker=dev!=null&&!dev.B("muted")&&dev.N("volume")>0;
            bool bound=match&&device!=""&&state.S("device_id")==device;
            bool valid=bound&&now.B("ready")&&speaker;
            bool enabled=valid&&!playback.B("morning");
            if(!changing){syncing=true;volume.Maximum=Math.Max(1,now.N("limit"));volume.Value=now.N("volume");level.Text=now.S("volume")+"%";syncing=false;}
            volume.IsEnabled=enabled;
            preview.IsEnabled=enabled&&!Playing&&!changing&&now.N("volume")>0;
            stop.IsEnabled=Playing;save.IsEnabled=enabled&&!changing&&!Playing&&!now.B("saved");
            morning.IsEnabled=enabled&&now.B("saved")&&!Playing&&!changing&&now.S("default_profile")!=profile;
            bind.IsEnabled=speaker&&!Playing&&!changing&&(!bound||!now.B("ready"));
            output.IsEnabled=choices.Length>0&&!Playing&&!changing;
            select.IsEnabled=!Playing&&!changing;
            note.Text=playback.S("state")=="queued"?"将在 "+playback.S("remaining")+" 秒后试听":
                device==""?(state.S("device_id")==""?"选择外放音箱并试听，再保存音量。":"已选音箱不在线，暂时只显示文字。"):
                dev==null?"音箱连接已变化，请重新打开设置。":!speaker?"扬声器已静音或音量为零。":
                !bound?"请确认所选场景的外放音箱。":!valid?now.S("reason"):
                playback.S("state")=="failed"?playback.S("message"):now.B("saved")?"已保存 · 固定使用这台音箱":playback.S("message");
        };
        output.SelectionChanged+=(_,_)=>updateModal?.Invoke();
        select.SelectionChanged+=(_,_)=>updateModal?.Invoke();
        volume.ValueChanged+=async (_,e)=>{
            if(syncing||!volume.IsEnabled)return;
            changing=true;int ticket=++serial;int value=(int)e.NewValue;
            level.Text=value+"%";updateModal?.Invoke();await Task.Delay(130);
            if(ticket!=serial||section!=name||!volume.IsLoaded)return;
            if(volume.IsEnabled&&profile==state["audio"].S("profile")&&Device()==state.S("device_id"))await Act("audio","volume",new{volume=value});
            if(ticket==serial){changing=false;updateModal?.Invoke();}
        };
        updateModal();
    }
}
