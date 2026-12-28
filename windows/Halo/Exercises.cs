using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using System.Text.Json.Nodes;
namespace Halo;
public sealed partial class MainWindow{
    async Task SilentCall(){
        var pane=Column(14);var part=Text("我今天有什么安排？",18,true);
        pane.Children.Add(Text("无声演示 · 不启用麦克风"));pane.Children.Add(part);
        var call=modal=new ContentDialog{XamlRoot=Root.XamlRoot,Title="语音通话",Content=pane,PrimaryButtonText="模拟回应",CloseButtonText="结束"};
        int index=0;
        string[] lines={"今天先完成最重要的一件事，其他事情留到下午。","能再具体一点吗？","可以先留出二十分钟，写下第一步。"};
        call.PrimaryButtonClick+=(s,e)=>{
            e.Cancel=true;part.Text=lines[index++];Enter(part);call.PrimaryButtonText=index==3?"":index==1?"模拟追问":"模拟回应";
        };
        try{await call.ShowAsync();}finally{modal=null;}
    }
    ComboBox Pick(string title,string values,int selected=0){
        var combo=new ComboBox{Header=title,ItemsSource=values.Split('|'),SelectedIndex=selected,HorizontalAlignment=HorizontalAlignment.Stretch};
        Add(combo);return combo;
    }
    NumberBox Number(string name,double value,double min=0,double max=100){
        var box=new NumberBox{Header=name,Minimum=min,Maximum=max,Value=value,SpinButtonPlacementMode=NumberBoxSpinButtonPlacementMode.Inline};
        Add(box);return box;
    }
    async Task RunDemo(string area,string action,object? payload=null){
        if(!Demo||!Active)return;
        string from=section;
        try{
            var res=await Request(area,action,payload);
            if(section==from){Page(from);Toast(res.S("message")+res.S("reply"));}
        }catch(Exception e){Toast(e.Message);}
    }
    void DemoSection(string name){
        var senses=state["sim"]?["senses"];var p=state["sim"]?["platform"];
        if(senses==null||p==null)return;
        var m=state["sim"]?["morning"];
        Add(Sub("仅使用合成数据，不操作真实设备。",13));
        switch(name){
            case "演示中心":
                foreach(var item in new[]{"生活与成长","私人时间线","晨报演练","起床与情境","卧室观察","电脑房观察","技能与扩展","模拟预算","更新与核准"})
                    Link("\uE768",item);
                break;
            case "晨报演练":
                Add(Text(m.S("state"),17,true));Add(Sub(m.S("reason"),14));Add(Text(m.S("text")));
                var choices=Pick("晨间事件","闹钟停止|持续离床两分钟|确认起床|稍后提醒|猫经过|回到床上|午睡|睡眠数据迟到|推进 11 分钟|跨过午夜|新主睡眠周期");
                Add(Btn("应用事件",async ()=>await RunDemo("events","trigger",new{kind="alarm activity awake snooze cat back_to_bed nap late_sync advance midnight new_cycle".Split()[choices.SelectedIndex]}),true));
                Add(Btn("重播",async ()=>await RunDemo("morning","replay")));
                Add(Btn("停止",async ()=>await RunDemo("playback","stop")));break;
            case "起床与情境":
                Add(Text(senses.S("state"),17,true));Add(Sub(senses.S("reason"),14));
                void Choice(string title,string labels,string ids,string method){
                    var keys=ids.Split();var index=Array.IndexOf(keys,senses.S(method));
                    var picker=Pick(title,labels,Math.Max(0,index));
                    Add(Btn("应用"+title,async ()=>await RunDemo("senses",method,new Dictionary<string,string>{{method=="signal"?"kind":"value",keys[picker.SelectedIndex]}})));
                }
                Choice("情境","空闲|会议|游戏|创作|访客|安静|锁屏|启动|注销|切换用户|休眠","idle meeting game work visitor quiet locked boot logged_out switched sleep","scene");
                Choice("位置","在家|离家|未知","home away unknown","home");
                Choice("信号","闹钟|离床|本人操作|确认起床|稍后|躺下|猫经过|自动解锁|主睡眠结束|重复记录|迟到数据|午睡|跳过|天气|旧天气|日程|推进时间|跨午夜|深夜活动|新周期|断网|恢复|到期提醒","alarm activity interaction awake snooze returned pet unlock sleep_end health_copy late_sync nap skip weather old_weather calendar advance midnight night next network_loss network_back reminder","signal");
                var start=new TextBox{Header="开始",Text=senses.S("start")};Add(start);
                var end=new TextBox{Header="结束",Text=senses.S("end")};Add(end);
                var late=new TextBox{Header="深夜",Text=senses.S("late")};Add(late);
                var days=Pick("日程","每天|工作日",senses.S("schedule")=="weekday"?1:0);
                Add(Btn("保存时段",async ()=>await RunDemo("senses","window",new{start=start.Text,end=end.Text,late=late.Text,schedule=days.SelectedIndex==0?"daily":"weekday"})));
                foreach(var src in senses.Rows("sources"))Add(Sub(string.Join("  ·  ",src.AsArray().Select(x=>x?.ToString()))));
                break;
            case "卧室观察":case "电脑房观察":
                string slot=name=="卧室观察"?"A":"B";
                var cam=senses["cameras"]?[slot];
                Add(Text(cam.S("status")+"    "+cam.S("result"),17,true));Add(Sub(cam.S("activity")+"   "+cam.S("reason"),14));
                Add(Btn(cam.B("enabled")?"暂停":"恢复",async ()=>await RunDemo("senses","channel",new{slot,enabled=!cam.B("enabled")})));
                var room=Pick("房间活动",slot=="A"?"有人|无人|离床|回床":"有人|无人");
                Add(Btn("模拟活动",async ()=>await RunDemo("senses","room",new{slot,sample="person clear bed_exit returned".Split()[room.SelectedIndex]})));
                var scene=Pick("食盆与画面","空碗|偏少|足量|遮挡|移动|冻结|反光|切换模式|断线");
                Add(Btn("应用样本",async ()=>await RunDemo("senses","sample",new{slot,sample="empty low full covered move freeze glare switch offline".Split()[scene.SelectedIndex]})));
                var light=Pick("光线","白天|夜间",cam.S("light")=="day"?0:1);
                foreach(var mode in new[]{"light","calibrate"})Add(Btn(mode=="light"?"切换光线":"校准",async ()=>await RunDemo("senses",mode,new{slot,light=light.SelectedIndex==0?"day":"night"})));
                TextBox Zone(string label,string key){
                    var t=new TextBox{Header=label+" · 左、上、宽、高 (%)",Text=string.Join(",",cam.Rows(key))};Add(t);return t;
                }
                var area=Zone("食盆","area");var mask=Zone("遮挡","mask");var activity=Zone("活动","room_area");
                int[] ToArea(TextBox t)=>t.Text.Split(',', '，').Select(x=>int.TryParse(x,out int n)?n:-1).ToArray();
                Add(Btn("保存区域",async ()=>await RunDemo("senses","zone",new{slot,area=ToArea(area),mask=ToArea(mask),room_area=ToArea(activity)})));break;
            case "技能与扩展":Skills(p);break;
            case "模拟预算":DemoBudget(p["budget"]!);break;
            case "更新与核准":
                Add(Btn("运行核准自检",async ()=>await RunDemo("platform","guard")));
                foreach(var log in p.Rows("guard"))Add(Sub(log.ToString()));
                var candidate=Pick("演练规则","取消重复提醒|启动失败|恢复失败|超范围授权|已知缺陷");
                Add(Btn("检查候选",async ()=>await RunDemo("platform","release_check",new{candidate="fixed broken lost_task expanded regress".Split()[candidate.SelectedIndex]})));
                Add(Sub(p["latest"].S("reason"),14));
                if(p["review"] is {} review){
                    var data=new{ticket=review.S("ticket"),fingerprint=review.S("fingerprint")};
                    Add(Btn("拒绝",async ()=>await RunDemo("platform","release_reject",data)));
                    Add(Btn("批准演练切换",async ()=>await RunDemo("platform","release_approve",data)));
                }
                if(p["previous"]!=null)Add(Btn("回退演练规则",async ()=>await RunDemo("platform","release_rollback",new{current=p.S("current")})));break;
        }

    }
    void Skills(JsonNode p){
        foreach(var ext in p.Rows("catalog")){
            string id=ext.S("id");var saved=ext["entry"];
            var versions=ext.Rows("versions").ToList();if(versions.Count==0)continue;
            var picker=Pick(versions[0].S("name"),string.Join("|",versions.Select(v=>v.S("version")+"  "+v.S("engine"))));
            Add(Btn("登记所选演练版本",async ()=>await RunDemo("platform","extension_install",new{id,key=versions[picker.SelectedIndex].S("key")})));
            if(saved==null)continue;
            foreach(var op in new[]{"uninstall","revoke",saved.B("enabled")?"disable":"enable","rollback"}){
                if(op=="rollback"&&!ext.B("can_revert"))continue;
                string label=op switch{"uninstall"=>"撤销登记","revoke"=>"撤权","disable"=>"停用","enable"=>"启用","rollback"=>"回退",_=>""};
                Add(Btn(label,async ()=>await RunDemo("platform","extension_"+op,new{id})));
            }
            if(saved.B("enabled")){
                bool food=versions.FirstOrDefault(v=>v.S("key")==saved.S("key")).S("engine")=="food-tile.v1";
                var sample=Pick("测试样本",food?"少量|空碗|足量|遮挡|冻结|移位|离线":"心跳");
                Add(Btn("运行样例",async ()=>await RunDemo("platform","extension_test",new{id,scene=food?"low empty full occluded frozen shifted offline".Split()[sample.SelectedIndex]:"tick"})));
                if(food){var n=Number("偏少阈值",saved.N("threshold"),10,60);Add(Btn("设置阈值",async ()=>await RunDemo("platform","extension_configure",new{id,threshold=(int)n.Value})));}
                if(saved["result"]!=null)Add(Sub(saved.S("result")));
            }
        }
        var engine=Pick("触发","食盆|时钟");var threshold=Number("连续次数",3,1,5);var cooldown=Pick("冷却","30 秒|90 秒|5 分钟");
        var effect=Pick("效果","提醒|时间线");var cancel=Pick("取消条件","访客|离线");
        Add(Btn("保存并演练",async ()=>await RunDemo("platform","skill",new{engine=engine.SelectedIndex==0?"food-tile.v1":"pulse.v1",threshold=(int)threshold.Value,cooldown=new[]{30,90,300}[cooldown.SelectedIndex],effect=effect.SelectedIndex==0?"card":"marker",cancel=cancel.SelectedIndex==0?"guest":"offline"})));
        Add(Btn("恢复上个技能",async ()=>await RunDemo("platform","skill_back")));
        foreach(var line in p.Rows("trace"))Add(Sub(line.ToString()));
    }
    void DemoBudget(JsonNode b){
        var balance=Number("周余额 %",b["remaining"]==null?68:b.N("remaining")/100.0);
        var dev=Number("开发 %",10);var research=Number("研究 %",5);
        var month=Number("每月美元",50,0,99999);
        var fresh=Pick("数据","最新|已过期");var paused=Pick("状态","允许试算|本周暂停");
        int Amount(NumberBox n)=>(int)Math.Round(n.Value*100);
        Add(Btn("保存试算",async ()=>await RunDemo("platform","budget_setup",new{remaining=Amount(balance),development=Amount(dev),research=Amount(research),month_limit=Amount(month),fresh=fresh.SelectedIndex==0,paused=paused.SelectedIndex==1})));
        var kinds=new[]{"week.development","week.research"}.Concat(b["spent"]!.AsObject().Select(x=>"api."+x.Key)).ToArray();
        var pick=Pick("类别",string.Join("|",kinds));var estimate=Number("预计份额或金额",1);
        Add(Btn("试算预留",async ()=>{var pair=kinds[pick.SelectedIndex].Split('.');await RunDemo("platform","budget_reserve",new{provider=pair[0],kind=pair[1],estimate=Amount(estimate)});}));
        foreach(var item in b["pending"]!.AsObject()){
            Add(Btn("按预估结算",async ()=>await RunDemo("platform","budget_settle",new{key=item.Key,actual=item.Value.N("estimate")})));
            Add(Btn("取消预留",async ()=>await RunDemo("platform","budget_settle",new{key=item.Key,actual=0})));
        }
        Add(Btn("暂存下周分配",async ()=>await RunDemo("platform","budget_schedule",new{development=Amount(dev),research=Amount(research)})));
        Add(Btn("进入下一窗口",async ()=>await RunDemo("platform","budget_advance")));
    }
}
