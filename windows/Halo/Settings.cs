using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using System.Text.Json.Nodes;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.RegularExpressions;
namespace Halo;
public sealed partial class MainWindow{
    TextBlock? errorLine;
    StackPanel? options;
    string section="";
    void TasksClick(object s,RoutedEventArgs e)=>OpenPage("待办");
    void SoundClick(object s,RoutedEventArgs e)=>OpenPage("声音与手机");
    void ModelClick(object s,RoutedEventArgs e)=>OpenPage(Demo?"演示中心":"GPT 与语音");
    void AttentionClick(object s,RoutedEventArgs e)=>OpenPage("主动提醒与记忆");
    void SettingsClick(object s,RoutedEventArgs e)=>OpenPage("设置");
    async void OpenPage(string name){
        if(!Active||modal!=null)return;
        if(narrow)Shell.IsPaneOpen=false;
        StopView();options=Column(10);options.MinWidth=260;
        errorLine=Sub("");errorLine.Visibility=Hide;
        var wrapper=Column();wrapper.Children.Add(errorLine);
        wrapper.Children.Add(new ScrollViewer{Content=options,MaxHeight=Math.Clamp(Root.ActualHeight-244,130,530),HorizontalScrollBarVisibility=ScrollBarVisibility.Disabled});
        modal=new ContentDialog{XamlRoot=Root.XamlRoot,RequestedTheme=Root.ActualTheme,CloseButtonText="完成",Content=wrapper};
        Page(name);
        try{await modal.ShowAsync();}
        finally{modal=null;errorLine=null;updateModal=null;options=null;section="";InputFocus();}
    }
    void Add(UIElement item)=>options!.Children.Add(item);
    void Page(string name){
        if(modal==null||!Active||name=="")return;
        if(!Demo&&(name is "生活与成长" or "私人时间线"))return;
        section=name;updateModal=null;options!.Children.Clear();errorLine!.Visibility=Hide;
        var title=Row(8);
        if(name!="设置"){
            var parent=name switch{
                "模型目录"=>"GPT 与语音",
                "生活与成长" or "私人时间线"=>"演示中心",
                "晨报演练" or "起床与情境" or "卧室观察" or "电脑房观察" or "技能与扩展" or "模拟预算" or "更新与核准"=>"演示中心",
                "手机配对" or "音色与音量上限"=>"声音与手机",
                "记忆"=>"主动提醒与记忆", _=>"设置"
            };
            title.Children.Add(Icon("\uE72B","返回"+parent,()=>Page(parent)));
        }
        title.Children.Add(Text(name,20,true));modal.Title=title;
        switch(name){
            case "设置":
                if(Demo)Link("\uE768","演示中心");
                else Link("\uE8BD","GPT 与语音",value:Cloud?ModelName("text"):"未连接");
                Link("\uEA8F","主动提醒与记忆");
                if(!Demo)Link("\uE9CA","天气与位置");
                Link("\uE767","声音与手机");
                Link("\uE72E","权限与隐私");
                Add(Sub("记录",13));
                Link("\uE823","提醒记录");
                if(!Demo)Link("\uE8A5","费用明细");break;
            case "GPT 与语音":ModelPage();break;
            case "模型目录":ModelDirectory();break;
            case "待办":TasksPage();break;
            case "声音与手机":AudioPage();break;
            case "天气与位置":
                Toggle("weather","在线天气","问天气时将指定城市发给 Open-Meteo 查询。");
                Toggle("location","使用大致位置","未指定城市时向 Open-Meteo 提供约 10 公里精度的位置。系统定位不可用时改用城市名。");
                break;
            case "主动提醒与记忆":
                Toggle("enabled","主动联系");Toggle("notifications","静音通知");
                Toggle("context","判断电脑状态","仅使用空闲程度、全屏状态与前台类别。");
                Toggle("checkins","主动聊天");
                Toggle("smart","由 GPT 决定时机与话题","根据使用状态、互动习惯和已授权目标判断。工作时只发文字。");
                if(!Demo)Toggle("learning","接续主会话","在本机加密保存未完话题、偏好和习惯线索，供 GPT 对话和主动联系使用。可在成长中管理。");
                Toggle("voice","语音播报主动提醒");Toggle("tools","允许 GPT 处理事项和使用共享记忆");
                if(!Demo&&state["options"].B("tools"))
                    Toggle("direct_actions","直接办理日常事项","按你的文字或语音创建待办、提醒，保存普通记忆。明确交代的监督目标和进展可供 GPT 跟进。敏感变更仍需核准。");
                Add(Sub(state.S("attention_reason"),13));Link("\uE8F1","记忆");break;
            case "记忆":
                if(!state.Rows("memories").Any())Add(Sub("在对话中说「记住我喜欢……」即可。",14));
                foreach(var m in state.Rows("memories")){
                    Add(Text(m.S("text")));var ops=Row();
                    ops.Children.Add(Btn(m.B("shared")?"停止共享":"允许 GPT 使用",async ()=>{
                        if(!m.B("shared"))Confirm("允许 GPT 在后续文字问答和主动联系判断中使用这条记忆？\n\n"+m.S("text"),async ()=>await Act("attention","share",new{id=m.S("id"),version=m.N("version"),enabled=true}));
                        else if(await Act("attention","share",new{id=m.S("id"),version=m.N("version"),enabled=false}))Page("记忆");}));
                    ops.Children.Add(Btn("移除…",async ()=>{
                        try{
                            var proof=await Request("attention","preview",new{id=m.S("id"),version=m.N("version")});
                            if(section=="记忆")Confirm(proof.S("reply"),async ()=>await Act("attention","forget",new{id=m.S("id"),version=m.N("version"),ticket=proof.S("ticket"),confirmed=true}));
                        }catch(Exception ex){Toast(ex.Message);}
                    }));Add(ops);
                }break;
            case "权限与隐私":
                Link("\uE72E","开启隐私模式",async ()=>await Act("senses","privacy",new{enabled=true}));
                Link("\uE716","进入访客模式",async ()=>await Act("senses","guest",new{enabled=true}));
                Link("\uE8EA","手机配对");break;
            case "生活与成长" when Demo:Library();break;
            case "私人时间线" when Demo:Timeline();break;
            case "提醒记录":ReminderLog();break;
            case "管理线索":LeadPage();break;
            case "费用明细":Billing();break;
            case "手机配对":Pairing();break;
            case "音色与音量上限":Tuning();break;
            default:if(Demo)DemoSection(name);break;
        }
        Enter(options,6);
    }
    void Confirm(string prompt,Func<Task<bool>> action){
        var from=section;updateModal=null;options!.Children.Clear();Add(Text(prompt));
        var b=Row();b.Children.Add(Btn("确认",async ()=>{b.IsHitTestVisible=false;if(await action())Page(from);else b.IsHitTestVisible=true;},true));
        b.Children.Add(Btn("取消",()=>Page(from)));Add(b);
    }
    void Link(string glyph,string text,Action? act=null,string value=""){
        var btn=Btn("",act??(()=>Page(text)));
        var left=Row(14);left.Children.Add(new FontIcon{Glyph=glyph,FontSize=17});left.Children.Add(Text(text));
        var right=Row();right.Children.Add(Sub(value));right.Children.Add(new FontIcon{Glyph="\uE76C",FontSize=12});
        btn.Content=Two(left,right);btn.HorizontalAlignment=HorizontalAlignment.Stretch;btn.HorizontalContentAlignment=HorizontalAlignment.Stretch;
        btn.MinHeight=49;Add(btn);
    }
    void Toggle(string key,string name,string? desc=null){
        var sw=new ToggleSwitch{IsOn=state["options"].B(key),OffContent="",OnContent="",MinWidth=54};
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(sw,name);
        var col=Column(2);col.Children.Add(Text(name,14,true));if(desc!=null)col.Children.Add(Sub(desc));
        Add(Two(col,sw));
        sw.Toggled+=async (_,_)=>{
            if(!sw.IsEnabled||!Active)return;
            sw.IsEnabled=false; var from=section;
            bool ok=await Act("attention","set",new{key,value=sw.IsOn});
            if(ok&&section==from)Page(from);
            else {sw.IsOn=state["options"].B(key);sw.IsEnabled=true;}
        };
    }
    async Task TaskAction(JsonNode task,string action){
        var id=task.S("task")!=""?task.S("task"):task.S("id");
        await Act("life","task",new{id,version=task.N("version"),state=action});
        if(section=="待办")Page(section);
    }
    void TasksPage(){
        var input=new TextBox{PlaceholderText="例如 明早九点提醒我拿快递",MaxLength=200};
        Add(Two(input,Btn("添加",async ()=>{
            if(input.Text.Trim()=="")return;
            if(!Demo){
                if(!Cloud){Page("GPT 与语音");return;}
                if(Entry.Text.Trim()!=""){Toast("聊天框里有草稿，请先保留草稿。");return;}
                Entry.Text="帮我安排待办，"+input.Text.Trim();
                modal?.Hide();
                if(hub!=""){
                    for(int i=0;i<30&&modal!=null;i++)await Task.Delay(30);
                    if(!Active||modal!=null)return;
                    Navigate("主管家");
                }
                await Submit();return;
            }
            try{
                var res=await Request("attention","say",new{text=input.Text.Contains("提醒我")?input.Text:"提醒我"+input.Text});
                if(section=="待办"){Page(section);Toast(res.S("reply"));}
            }catch(Exception ex){Toast(ex.Message);}
        },true)));
        if(!state.Rows("tasks").Any())Add(Sub("还没有待办。",14));
        foreach(var t in state.Rows("tasks")){
            var row=Column(2);row.Children.Add(Text(t.S("title"),15));row.Children.Add(Sub(t.S("due")));
            if(t.B("supervised")){
                row.Children.Add(Sub("跟进中 · 截至 "+t.S("coaching_end")));
                row.Children.Add(Btn("停止跟进",async ()=>{
                    if(await Act("attention","stop_coaching",new{id=t.S("id"),version=t.N("version")}))Page("待办");
                }));
            }
            var ops=Row();ops.Children.Add(Icon("\uE823","稍后 10 分钟",async ()=>await TaskAction(t,"later")));
            ops.Children.Add(Icon("\uE73E","完成",async ()=>await TaskAction(t,"done")));Add(Two(row,ops));
        }
        bool quiet=state.B("quiet");Add(Btn(quiet?"恢复提醒":"今天别催",async ()=>{
            if(await Act("life","quiet",new{enabled=!quiet}))Page("待办");
        }));
    }
}
