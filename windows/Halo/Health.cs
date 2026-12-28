using System.Text.Json.Nodes;
using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;
using Microsoft.UI.Xaml.Shapes;
using Windows.Foundation;

namespace Halo;
public sealed partial class MainWindow {
    static readonly (string route,string label)[] HealthRoutes={
        ("sleep","睡眠"),("daily_sleep","睡眠评分"),("daily_activity","活动"),("daily_readiness","准备度"),
        ("heartrate","心率"),("daily_stress","压力"),("daily_spo2","血氧"),("daily_cardiovascular_age","心血管年龄"),
        ("vO2_max","有氧能力"),("workout","运动"),("session","放松练习"),("enhanced_tag","标签"),
        ("ring_configuration","戒指"),("personal_info","个人资料")
    };
    JsonNode[] HealthDays=>sleepResult.Rows("days").ToArray();
    bool Granted(string scope)=>sleepResult.Rows("scopes").Any(n=>n.ToString()==scope);
    string HealthMissing(string route,string scope){
        var error=sleepResult?["errors"].S(route)??"";
        if(error!="")return error;
        if(!Granted(scope)&&!(scope=="daily"&&healthMode=="sleep"))return "未授权";
        return "近 7 天暂无记录";
    }
    void HealthPage(){
        if(Demo){SleepPage();return;}
        if(!hasRing){
            var card=Column(12);
            card.Children.Add(Sub("OURA    /    健康",13));
            card.Children.Add(Text("了解最近一周的身体状态",23,true));
            card.Children.Add(Sub("在同一处查看睡眠、活动、心率和恢复。",15));
            HubStack.Children.Add(Surface(card,24));
            DeviceActions(true);
            return;
        }
        DeviceActions(true);
        if(sleepResult==null){WakePanel();return;}
        if(healthMode=="sleep"){WakePanel();SleepPage();return;}
        var strip=Across();strip.ColumnSpacing=4;
        foreach(var name in new[]{"概览","睡眠","运动与放松","我的戒指"}){
            var selected=name==healthTab;
            var tab=Btn(name,()=>{
                if(healthTab==name)return;
                healthTab=name;RefreshHub(true);HubScroll.ChangeView(null,0,null,true);Enter(HubStack,4);
            });
            tab.Style=(Style)Root.Resources["Bare"];tab.HorizontalAlignment=HorizontalAlignment.Stretch;
            tab.Padding=new(2,7,2,7);tab.FontSize=14;
            if(selected){
                tab.Background=BrushOf("SubtleFillColorSecondaryBrush");
                tab.FontWeight=Microsoft.UI.Text.FontWeights.SemiBold;
                AutomationProperties.SetItemStatus(tab,"已选择");
            }
            Grid.SetColumn(tab,strip.ColumnDefinitions.Count);strip.ColumnDefinitions.Add(new());strip.Children.Add(tab);
        }
        HubStack.Children.Add(strip);
        if(healthTab is "概览" or "睡眠")WakePanel();
        switch(healthTab){
            case "睡眠":SleepPage();break;
            case "运动与放松":ActivityWeek();break;
            case "我的戒指":RingDetails();break;
            default:HealthOverview();break;
        }
        var issues=sleepResult["errors"] as JsonObject;
        if(issues?.Count>0){
            var details=HealthRoutes.Where(pair=>issues.S(pair.route)!="")
                .Select(pair=>pair.label+" · "+issues.S(pair.route));
            HubStack.Children.Add(Detail("\uE946","部分项目未同步",issues.Count+" 项",string.Join("\n",details)));
        }
    }
    static string ShortDay(JsonNode? day){
        var date=day.S("day");
        return date.Length==10?date[5..].Replace('-','/'):"";
    }
    StackPanel Score(string title,string key,string route,Brush accent){
        var day=HealthDays.LastOrDefault(d=>d[key]!=null);
        var col=Column(6);col.HorizontalAlignment=HorizontalAlignment.Center;
        var ring=new Grid{Width=84,Height=84};
        ring.Children.Add(new Ellipse{Stroke=accent,Opacity=.14,StrokeThickness=7,Margin=new(2)});
        var arc=new Polyline{Stroke=accent,StrokeThickness=7,StrokeStartLineCap=PenLineCap.Round,StrokeEndLineCap=PenLineCap.Round};
        if(day!=null){
            int count=(int)Math.Clamp(day.N(key),0,100);
            for(int j=0;j<=count;j++){
                double a=j*Math.PI/50;
                arc.Points.Add(new Point(42+36.5*Math.Sin(a),42-36.5*Math.Cos(a)));
            }
            ring.Children.Add(arc);
        }
        void Center(TextBlock t,Panel parent){
            t.HorizontalAlignment=HorizontalAlignment.Center;parent.Children.Add(t);
        }
        Center(Text(day==null?"—":day.S(key),23,true),ring);col.Children.Add(ring);
        Center(Text(title,14,true),col);
        Center(Sub(day==null?HealthMissing(route,"daily"):ShortDay(day),12),col);
        return col;
    }
    FrameworkElement HealthMetric(string title,string key,string unit,string route,string scope,Brush accent,
                                    Func<JsonNode,string>? detail=null){
        var days=HealthDays;
        var last=days.LastOrDefault(d=>d[key]!=null);
        var body=Column(9);
        body.Children.Add(Two(Text(title,15,true),Sub(ShortDay(last))));
        if(last==null){
            body.Children.Add(Sub(HealthMissing(route,scope),14));return Surface(body,17);
        }
        var line=Row(6);line.Children.Add(Text(last.S(key),24,true));line.Children.Add(Sub(unit,13));
        body.Children.Add(line);
        var band=Across();band.ColumnSpacing=5;
        var top=Math.Max(1,days.Max(d=>double.TryParse(d.S(key),System.Globalization.NumberStyles.Float,
            System.Globalization.CultureInfo.InvariantCulture,out var n)?n:0));
        foreach(var day in days){
            var value=day.S(key);
            double.TryParse(value,System.Globalization.NumberStyles.Float,System.Globalization.CultureInfo.InvariantCulture,out var v);
            var fill=new Border{CornerRadius=new(3),Background=accent,Opacity=value==""?.12:day==last?1:.47,
                Height=value==""?2:Math.Max(3,32*v/top),VerticalAlignment=VerticalAlignment.Bottom};
            var tip=day.S("day")+"  "+(value==""?"无记录":value+" "+unit);
            AutomationProperties.SetName(fill,tip);ToolTipService.SetToolTip(fill,tip);
            Grid.SetColumn(fill,band.ColumnDefinitions.Count);band.ColumnDefinitions.Add(new());band.Children.Add(fill);
        }
        body.Children.Add(band);
        if(detail!=null)body.Children.Add(Sub(detail(last),13));
        return Surface(body,17);
    }
    void HealthOverview(){
        var blue=Tint(0xa2b8ff,0x5364bc);var coral=Tint(0xffabb7,0xc84261);
        var green=Tint(0x58d6bf,0x138572);var gold=Tint(0xfbc284,0xb76a18);
        var scores=Column(16);
        scores.Children.Add(Two(Text("近期评分",16,true),Sub("最近一次记录 · 满分 100",13)));
        scores.Children.Add(Across(Score("睡眠","sleepScore","daily_sleep",blue),
            Score("准备度","readinessScore","daily_readiness",green),
            Score("活动","activityScore","daily_activity",gold)));
        HubStack.Children.Add(Surface(scores));
        HubStack.Children.Add(Text("近 7 天",17,true));
        HubStack.Children.Add(Pair(
            HealthMetric("最近心率","pulse","次 / 分","heartrate","heartrate",coral,
                d=>d.S("pulseTime")+(d.N("pulseLow")==d.N("pulseHigh")?"":"  ·  当天 "+d.S("pulseLow")+" – "+d.S("pulseHigh"))),
            HealthMetric("步数","steps","步","daily_activity","daily",gold,
                d=>d["calories"]!=null?"活动消耗 "+d.S("calories")+" 千卡":"无活动热量记录")));
        HubStack.Children.Add(Pair(
            HealthMetric("高压力时长","stress","分钟","daily_stress","stress",gold),
            HealthMetric("深度恢复时长","recovery","分钟","daily_stress","stress",green)));
        HubStack.Children.Add(Pair(
            HealthMetric("夜间平均血氧","spo2","%","daily_spo2","spo2",blue),
            HealthMetric("心血管年龄","vascular","岁","daily_cardiovascular_age","heart_health",coral)));
        HubStack.Children.Add(HealthMetric("最大摄氧量","vo2","mL/kg/min","vO2_max","heart_health",green));
    }
    void ActivityWeek(){
        var days=HealthDays;
        void Sessions(string key,string title){
            var box=Column(12);var count=days.Sum(d=>d.N(key+"Count"));
            box.Children.Add(Two(Text(title,16,true),Sub(count>0?"近 7 天 · "+count+" 次":"近 7 天",13)));
            if(count==0)box.Children.Add(Sub(HealthMissing(key,key),14));
            foreach(var day in days.Reverse().Where(d=>d[key+"Count"]!=null)){
                var mins=day.N(key+"Seconds")/60;
                box.Children.Add(Two(Sub(ShortDay(day),14),Text(day.N(key+"Count")+" 次   ·   "+(mins==0?"不到 1 分钟":Duration(mins)))));
            }
            HubStack.Children.Add(Surface(box));
        }
        Sessions("workout","运动");Sessions("session","放松练习");
        if(healthMode=="full")
            HubStack.Children.Add(HealthMetric("记录的标签","tags","个","enhanced_tag","tag",Tint(0xafbcff,0x5969bc)));
    }
    void RingDetails(){
        var info=sleepResult?["profile"];
        var ring=Column(12);ring.Children.Add(Text(info.S("ring")==""?"Oura Ring":info.S("ring"),20,true));
        void Line(StackPanel box,string key,string label,string suffix=""){
            if(info.S(key)!="")box.Children.Add(Two(Sub(label,14),Text(info.S(key)+suffix,15)));
        }
        Line(ring,"size","尺寸"," 号");Line(ring,"firmware","固件");
        if(ring.Children.Count==1&&info.S("ring")=="")ring.Children.Add(Sub(HealthMissing("ring_configuration","ring_configuration")));
        HubStack.Children.Add(Surface(ring));
        if(healthMode=="full"){
            var me=Column(12);me.Children.Add(Text("个人资料",16,true));
            Line(me,"age","年龄"," 岁");Line(me,"height","身高"," cm");Line(me,"weight","体重"," kg");Line(me,"email","邮箱");
            if(me.Children.Count==1)me.Children.Add(Sub(HealthMissing("personal_info","personal")));
            HubStack.Children.Add(Surface(me));
        }
        HubStack.Children.Add(Sub("仅在本机显示。你可以重新授权以调整范围。",13));
    }
}
