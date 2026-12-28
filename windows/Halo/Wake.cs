using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using System.Text.Json.Nodes;

namespace Halo;
public sealed partial class MainWindow {
    JsonNode? wakeView;
    bool wakeOpen;
    static string DelayText(long seconds)=>seconds switch {
        <60=>$"{seconds} 秒",
        <3600=>$"{seconds/60} 分 {seconds%60} 秒",
        _=>$"{seconds/3600} 小时 {seconds%3600/60} 分"
    };
    void WakePanel(){
        if(wakeView==null)return;
        var enabled=wakeView.B("enabled");
        var issue=wakeView.S("issue");
        var stamp=wakeView.S("checked");
        var status=issue!=""?issue:!enabled?(wakeView.B("started")?"已暂停":"未开启"):
            stamp==""?"等待首次检查":"静默观察中";
        var panel=Column(10);
        var head=Btn("",async()=>{
            wakeOpen=!wakeOpen;
            RefreshHub(true);
            if(wakeOpen)await DeviceRun("wake_status");
        });
        head.Style=(Style)Root.Resources["Bare"];
        head.HorizontalAlignment=HorizontalAlignment.Stretch;
        head.HorizontalContentAlignment=HorizontalAlignment.Stretch;
        head.Padding=new(3,5,3,5);
        var right=Row(12);
        right.Children.Add(Sub(status,13));
        right.Children.Add(new FontIcon{Glyph=wakeOpen?"\uE70E":"\uE70D",FontSize=11});
        head.Content=Two(Text("起床观察",15,true),right);
        AutomationProperties.SetName(head,"起床观察，"+status+(wakeOpen?"，收起":"，展开"));
        panel.Children.Add(head);
        if(wakeOpen){
            var actions=Row(4);
            actions.Children.Add(Icon("\uE72C","刷新观察记录",async()=>await DeviceRun("wake_status")));
            if(wakeView.B("available")){
                var toggle=Btn(enabled?"暂停观察":wakeView.B("started")?"继续观察":"开启观察",
                    async()=>await DeviceRun(enabled?"wake_pause":"wake_start"));
                toggle.IsEnabled=connector==null;
                actions.Children.Add(toggle);
            }
            panel.Children.Add(Two(Sub(stamp==""?"尚未完成后台检查":"上次检查  "+stamp,13),actions));
            panel.Children.Add(Sub("06:00–14:00 每 2 分钟检查主睡眠，其他时段每 30 分钟。锁屏、隐私或访客模式暂停。",13));
            panel.Children.Add(Sub("仅本机加密保留 14 天，静默观察，不触发晨报。",13));
            var rows=wakeView.Rows("rows").ToArray();
            var samples=rows.Where(r=>r.S("kind") is "possible" or "late").Select(r=>r.N("delay")).Order().ToArray();
            if(samples.Length>0){
                var median=(samples[(samples.Length-1)/2]+samples[samples.Length/2])/2;
                panel.Children.Add(Text($"近 14 天  ·  {samples.Length} 次有效观测  ·  延迟中位数 {DelayText(median)}",14,true));
                var count=wakeView.N("reviewed");
                var candidates=rows.Count(r=>r.S("kind")=="possible");
                var revised=rows.Count(r=>r.S("kind")=="possible"&&r.B("revised")&&r.S("review")=="");
                if(revised>0)panel.Children.Add(Sub($"有 {revised} 次判断后睡眠记录发生变化，尚未核对。",13));
                panel.Children.Add(Sub($"可能已醒 {candidates} 次  ·  "+(count==0?"尚无反馈":$"已核对 {count} 次，其中误判 {wakeView.N("falseCount")} 次"),13));
            }else if(enabled&&stamp!=""){
                panel.Children.Add(Sub("等待新的晨间睡眠记录。首次同步和观察中断期间的记录不计入延迟。",13));
            }
            foreach(var row in rows)panel.Children.Add(WakeRow(row));
        }
        HubStack.Children.Add(Surface(panel,14));
    }
    StackPanel WakeRow(JsonNode row){
        var kind=row.S("kind");
        var verdict=kind switch{
            "possible"=>"可能已醒", "late"=>"收到较晚", "gap"=>"观察中断", _=>"晨间以外"
        };
        var block=Column(6);
        block.Margin=new(0,6,0,2);
        var title=row.S("day")+"    "+verdict;
        if(row.B("revised"))title+="  ·  睡眠记录有变化";
        block.Children.Add(Two(Text(title,14,true),Sub(kind is "possible" or "late"?
            "延迟 "+DelayText(row.N("delay")):"未计入",13)));
        block.Children.Add(Sub("睡眠结束 "+row.S("end")+"    ·    Halo 首次看到 "+row.S("seen"),13));
        if(kind=="possible"){
            var choice=row.S("review");
            var feedback=Row(8);
            foreach(var (key,label) in new[]{("yes","当时已起"),("no","还没起")}){
                var selected=choice==key;
                var button=Btn((selected?"✓  ":"")+label,async()=>await DeviceRun(
                    selected?"wake_clear":"wake_"+key,row.S("key")),selected);
                button.IsEnabled=connector==null;
                AutomationProperties.SetName(button,row.S("day")+" "+(selected?"撤销反馈，":"")+label);
                feedback.Children.Add(button);
            }
            block.Children.Add(feedback);
        }
        return block;
    }
}
