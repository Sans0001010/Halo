using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;
using Microsoft.UI.Xaml.Shapes;
using System.Text.Json.Nodes;
using Windows.Foundation;
using Windows.UI;

namespace Halo;
public sealed partial class MainWindow {
    static Color Ink(uint rgb)=>Color.FromArgb(255,(byte)(rgb>>16),(byte)(rgb>>8),(byte)rgb);
    static SolidColorBrush Paint(uint rgb)=>new(Ink(rgb));
    Brush Tint(uint dark,uint light)=>new Windows.UI.ViewManagement.AccessibilitySettings().HighContrast?
        BrushOf("TextFillColorPrimaryBrush"):Paint(Root.ActualTheme==ElementTheme.Dark?dark:light);
    static LinearGradientBrush Wash(uint left,uint right){
        var g=new LinearGradientBrush{StartPoint=new(0,0),EndPoint=new(1,.7)};
        g.GradientStops.Add(new(){Offset=0,Color=Ink(left)});
        g.GradientStops.Add(new(){Offset=1,Color=Ink(right)});return g;
    }
    Border Surface(UIElement body,int pad=20)=>new(){CornerRadius=new(16),BorderThickness=new(1),
        BorderBrush=BrushOf("CardStrokeColorDefaultBrush"),Background=BrushOf("CardBackgroundFillColorDefaultBrush"),
        Child=body,Padding=new(pad)};
    static Grid Across(params UIElement[] columns){
        var g=new Grid{ColumnSpacing=10};
        foreach(var el in columns){Grid.SetColumn((FrameworkElement)el,g.ColumnDefinitions.Count);g.ColumnDefinitions.Add(new());g.Children.Add(el);}
        return g;
    }
    static Grid Pair(UIElement first,UIElement second){
        var g=Across(first,second);g.ColumnSpacing=g.RowSpacing=14;
        g.RowDefinitions.Add(new(){Height=GridLength.Auto});g.RowDefinitions.Add(new(){Height=GridLength.Auto});
        g.SizeChanged+=(_,e)=>{
            bool compact=e.NewSize.Width<504;
            Grid.SetRow((FrameworkElement)second,compact?1:0);Grid.SetColumn((FrameworkElement)second,compact?0:1);
            g.ColumnDefinitions[1].Width=compact?new GridLength(0):new GridLength(1,GridUnitType.Star);
            g.ColumnSpacing=compact?0:14;g.RowSpacing=compact?14:0;
        };return g;
    }
    StackPanel Fact(string label,string value){
        var f=Column(4);f.Children.Add(Sub(label,13));f.Children.Add(Text(value,18,true));return f;
    }
    FrameworkElement Detail(string glyph,string label,string status,string detail){
        var layout=Column(7);var line=Row(12);
        line.Children.Add(new FontIcon{Glyph=glyph,FontSize=18});line.Children.Add(Text(label,15));
        var right=Row(10);right.Children.Add(Sub(status,13));
        var arrow=new FontIcon{Glyph="\uE70D",FontSize=11};right.Children.Add(arrow);
        var hint=Sub(detail,14);hint.Margin=new(38,0,10,12);hint.Visibility=Hide;
        var toggle=Btn("",()=>{hint.Visibility=hint.Visibility==Show?Hide:Show;
            arrow.Glyph=hint.Visibility==Show?"\uE70E":"\uE70D";if(hint.Visibility==Show)Enter(hint,3);});
        toggle.Content=Two(line,right);toggle.Style=(Style)Root.Resources["Nav"];toggle.MinHeight=46;
        toggle.HorizontalContentAlignment=HorizontalAlignment.Stretch;
        AutomationProperties.SetName(toggle,label+" · "+status+"，查看接入范围");
        layout.Children.Add(toggle);layout.Children.Add(hint);return layout;
    }
    static TextBlock White(string s,double size,bool bold=false){
        var t=Text(s,size,bold);t.Foreground=Paint(0xffffff);return t;
    }
    // Decorative scenery is drawn with native vector shapes, independent of any device feed.
    static Canvas Landscape(){
        var c=new Canvas{Width=680,Height=196,IsHitTestVisible=false};
        void Circle(double x,double y,double d,double alpha){
            var b=new Ellipse{Width=d,Height=d,Fill=Paint(0xfff9de),Opacity=alpha};
            Canvas.SetLeft(b,x);Canvas.SetTop(b,y);c.Children.Add(b);
        }
        for(int i=0;i<42;i++)Circle((i*79+52)%676,(i*i*17+27)%119,1+i%3*.55,.28+(i%5)*.13);
        Circle(486,12,112,.055);Circle(500,26,84,.09);Circle(517,43,50,.99);
        void Range(uint color,params Point[] points){
            var p=new Polygon{Fill=Paint(color)};
            foreach(var pt in points)p.Points.Add(pt);
            p.Points.Add(new(680,196));p.Points.Add(new(0,196));c.Children.Add(p);
        }
        Range(0x626991,new(0,130),new(110,118),new(267,146),new(384,99),new(465,128),new(559,90),new(613,113),new(680,99));
        Range(0x424c79,new(0,115),new(126,153),new(233,132),new(311,144),new(426,114),new(525,155),new(630,107),new(680,119));
        Range(0x283653,new(0,174),new(140,133),new(293,182),new(450,143),new(507,157),new(680,127));
        return c;
    }
    int sleepDay=-1;
    static string Duration(long minutes)=>$"{minutes/60} 小时 {minutes%60} 分";
    void SleepPage(){
        var nights=(Demo?state:sleepResult).Rows("nights").ToArray();
        int index=sleepDay>=0&&sleepDay<nights.Length?sleepDay:nights.Length-1;
        var night=index>=0?nights[index]:null;
        var hero=new Grid{Height=196,CornerRadius=new(18),Background=Wash(0x252d51,0x878bc6)};
        var view=new Viewbox{Child=Landscape(),Stretch=Stretch.Fill};
        hero.Children.Add(view);
        hero.Children.Add(new Border{Background=new LinearGradientBrush{
            StartPoint=new(0,0),EndPoint=new(.78,0),GradientStops={
                new GradientStop{Color=Color.FromArgb(218,32,39,69),Offset=0},
                new GradientStop{Color=Color.FromArgb(0,32,39,69),Offset=1}}}});
        var title=Column(10);title.VerticalAlignment=VerticalAlignment.Center;title.Margin=new(22,0,24,0);
        var ring=state["device_labels"].S("sleep");
        title.Children.Add(White(night==null?(ring==""?"睡眠记录":ring):night.S("day")+(Demo?"   ·   示例数据":"   ·   Oura"),14));
        title.Children.Add(White(night==null?(hasRing?"暂无主睡眠记录":"尚未连接设备"):Duration(night.N("minutes")),25,true));
        if(night!=null)title.Children.Add(White(night.S("start")+"  —  "+night.S("end"),16));
        hero.Children.Add(title);HubStack.Children.Add(hero);
        if(night!=null){
            var bars=Column(16);
            bars.Children.Add(Two(Text("近 7 天 · "+nights.Length+" 晚",16,true),Sub("平均 "+Duration((long)nights.Average(x=>x.N("minutes"))),13)));
            var band=Across();band.ColumnSpacing=2;
            for(int i=0;i<nights.Length;i++){
                int day=i;var n=nights[i];var column=Column(8);var mins=n.N("minutes");
                var strip=new Grid{Height=96,Width=16,VerticalAlignment=VerticalAlignment.Bottom};
                strip.Children.Add(new Border{Height=Math.Clamp(mins/6d,3,96),CornerRadius=new(6),
                    VerticalAlignment=VerticalAlignment.Bottom,Background=i==index?Tint(0xa9b8ff,0x555fa8):Tint(0x555d80,0xc3c8e4)});
                column.Children.Add(strip);
                var date=Text(n.S("day")[8..],12,i==index);date.HorizontalAlignment=HorizontalAlignment.Center;column.Children.Add(date);
                var b=Btn("",()=>{sleepDay=day;RefreshHub(true);});
                b.Content=column;b.Style=(Style)Root.Resources["Bare"];b.MinWidth=0;b.Padding=new(1,5,1,5);
                b.HorizontalAlignment=HorizontalAlignment.Stretch;
                AutomationProperties.SetName(b,n.S("day")+" "+Duration(mins));ToolTipService.SetToolTip(b,Duration(mins));
                band.ColumnDefinitions.Add(new());Grid.SetColumn(b,i);band.Children.Add(b);
            }
            bars.Children.Add(band);HubStack.Children.Add(Surface(bars));
        }
        if(!Demo&&night==null)HubStack.Children.Add(Sub(HealthMissing("sleep","daily"),14));
    }
    bool purifier,climate;
    Border CameraTile(string slot,string name){
        var stack=Column(9);
        var cam=state["sim"]?["senses"]?["cameras"]?[slot];
        bool example=Demo&&cam.B("enabled");
        var image=new Grid{Height=164,CornerRadius=new(12),Background=slot=="A"?Wash(0x30354a,0x505c74):Wash(0x243435,0x48615d)};
        var center=Column(12);center.VerticalAlignment=VerticalAlignment.Center;center.HorizontalAlignment=HorizontalAlignment.Center;
        center.Children.Add(new FontIcon{Glyph=example?"\uE714":"\uE72E",FontSize=24,Foreground=Paint(0xf5f6fb)});
        center.Children.Add(White(Demo?(example?"模拟通道 · "+cam.S("status"):"已暂停"):slot=="A"&&hasCamera?"查看画面":"尚未接入",13));
        if(slot=="A"&&streaming&&frame!=null){
            monitor=new Image{Source=frame,Stretch=Stretch.Uniform};image.Children.Add(monitor);
        }else image.Children.Add(center);
        stack.Children.Add(image);
        var label=name.Split(" · ",2,StringSplitOptions.TrimEntries);
        var caption=Column(4);
        caption.Children.Add(Text(label[0],16,true));
        caption.Children.Add(Sub(Demo?"摄像头 "+slot:label.Length==2?label[1]:"待核对型号",13));
        caption.Margin=new(6,3,6,6);stack.Children.Add(caption);
        var button=Btn("",()=>{if(Demo){OpenPage(name+"观察");return;}
            if(slot=="A"){
                if(previewOn)StopView();
                else if(hasCamera)_=DeviceRun("preview");
                else _=ConnectDevice(false);
                return;
            }
            StopView();
            var reason=label.Length==2?"还需核对设备的本地取流权限。":"请先核对机身型号和本地视频接口。";
            DeviceScope(name,reason+"\n\n仅计划在你打开画面时读取这一路本地视频。离开页面就断开，关闭音频，不录像，不上传给 GPT。当前没有连接。");});
        button.Style=(Style)Root.Resources["Bare"];button.Padding=new(0);button.Content=stack;
        button.HorizontalAlignment=button.HorizontalContentAlignment=HorizontalAlignment.Stretch;
        AutomationProperties.SetName(button,name+"摄像头 "+slot+(Demo?" · 模拟观察":slot=="A"?(previewOn?" · 停止预览":hasCamera?" · 查看画面":" · 连接"):" · 查看接入范围"));
        return Surface(button,9);
    }
    async void DeviceScope(string title,string message){
        if(!Active||modal!=null)return;
        modal=new ContentDialog{Title=title,Content=Text(message,15),XamlRoot=Root.XamlRoot,RequestedTheme=Root.ActualTheme,CloseButtonText="关闭"};
        try{await modal.ShowAsync();}finally{modal=null;}
    }
    void HousePage(){
        HubStack.Children.Add(Two(Text("摄像头",17,true),Sub(Demo?"模拟通道":streaming?"1 台预览中":hasCamera?"已配置 1 台":"0 台已连接",13)));
        var first=state["device_labels"].S("first");var second=state["device_labels"].S("second");
        HubStack.Children.Add(Pair(CameraTile("A",Demo?"卧室":first!=""?first:"摄像头 1"),
                                    CameraTile("B",Demo?"电脑房":second!=""?second:"摄像头 2")));
        DeviceActions(false);
        HubStack.Children.Add(Text("家居设备",17,true));
        var list=Column(1);
        if(Demo){
            void Example(string label,bool enabled,Action toggle){
                var b=Btn(enabled?"关闭":"开启",()=>{toggle();RefreshHub(true);});
                list.Children.Add(Two(Text(label+"  ·  "+(enabled?"已开启":"已关闭")),b));
            }
            Example("空气净化器",purifier,()=>purifier=!purifier);Example("空调",climate,()=>climate=!climate);
        }else{
            list.Children.Add(Detail("\uE9D9","空气净化器","未接入","需先核对品牌和网关。计划先显示工作状态与空气质量，控制权限单独授权。"));
            list.Children.Add(Detail("\uE9CA","空调","未接入","需先核对品牌和网关。计划先显示室温、模式与设定温度，控制权限单独授权。"));
        }
        HubStack.Children.Add(Surface(list,Demo?16:8));
    }
    void LeadPage(){
        var notes=state.Rows("leads").ToArray();
        if(notes.Length==0)Add(Sub("还没有留下线索。"));
        foreach(var item in notes){
            var card=Column(8);
            card.Children.Add(Sub(item.S("kind")+(item.B("owner")?" · 已更正":" · 来自对话"),12));
            var edit=new TextBox{Text=item.S("text"),MaxLength=88,TextWrapping=TextWrapping.Wrap};
            card.Children.Add(edit);
            async Task Save(string text){
                if(await Act("attention","edit_lead",new{id=item.S("id"),version=item.N("version"),text})&&section=="管理线索")Page(section);
            }
            var line=Row(6);
            var save=Btn("更正",async ()=>await Save(edit.Text.Trim()));
            save.IsEnabled=false;
            edit.TextChanged+=(_,_)=>save.IsEnabled=!string.IsNullOrWhiteSpace(edit.Text)&&edit.Text.Trim()!=item.S("text");
            line.Children.Add(save);
            line.Children.Add(Btn("忘记",async ()=>await Save("")));
            card.Children.Add(line);Add(card);
        }
    }
    void GrowthPage(){
        var notes=state.Rows("leads").ToList();
        if(!Demo&&(state["options"].B("learning")||notes.Count>0)){
            var topics=Column(12);
            topics.Children.Add(Two(Text("从对话中了解的你",17,true),Btn("管理线索",()=>OpenPage("管理线索"))));
            if(notes.Count==0)topics.Children.Add(Sub("聊到值得接着关心的事时，会在这里留下简短线索。",14));
            foreach(var n in notes.Take(5)){
                var row=Column(4);
                row.Children.Add(Sub(n.S("kind")+(n.B("owner")?" · 已更正":""),12));
                row.Children.Add(Text(n.S("text"),15));topics.Children.Add(row);
            }
            HubStack.Children.Add(Surface(topics,22));
        }
        var rhythm=state["rhythm"];var bars=rhythm.Rows("periods").ToList();
        long total=bars.Sum(x=>x.N("turns")), offers=bars.Sum(x=>x.N("offers")), replies=bars.Sum(x=>x.N("replies"));
        var top=bars.OrderByDescending(v=>v.N("turns")).FirstOrDefault();
        long high=top.N("turns");
        var card=Column(16);
        card.Children.Add(Two(Text("互动习惯",17,true),Sub("近 14 天",13)));
        if(total>0){
            bool clear=top.N("days")>=3&&bars.Count(x=>x.N("turns")==high)==1;
            card.Children.Add(Text(clear?$"你在{top.S("name")}找我聊天最多":$"有 {rhythm.N("days")} 天聊过天，共 {total} 轮",21,true));
            foreach(var period in bars){
                var turns=period.N("turns");var line=new Grid{ColumnSpacing=13};
                line.ColumnDefinitions.Add(new(){Width=new(36)});line.ColumnDefinitions.Add(new());line.ColumnDefinitions.Add(new(){Width=new(44)});
                line.Children.Add(Text(period.S("name")));
                var track=new Grid{Height=9,CornerRadius=new(5),Background=BrushOf("SubtleFillColorSecondaryBrush")};
                if(turns>0){
                    track.ColumnDefinitions.Add(new(){Width=new(turns,GridUnitType.Star)});
                    track.ColumnDefinitions.Add(new(){Width=new(high-turns,GridUnitType.Star)});
                    track.Children.Add(new Border{CornerRadius=new(5),Background=turns==high?Tint(0x85d5bf,0x337e71):Tint(0x578e83,0x9dcabd)});
                }
                Grid.SetColumn(track,1);line.Children.Add(track);
                var count=Sub(turns+" 轮",13);Grid.SetColumn(count,2);count.HorizontalAlignment=HorizontalAlignment.Right;line.Children.Add(count);
                card.Children.Add(line);
            }
            if(offers>0)card.Children.Add(Sub($"我主动联系了 {offers} 次，其中 {replies} 次你接着聊了。",14));
        }else{
            card.Children.Add(Text(rhythm==null?"暂无互动统计":"还在了解你的习惯",20,true));
            card.Children.Add(Sub(rhythm==null?"启用主动判断后，这里会显示互动时段和回应情况。":"有了足够的互动，我会展示你更常聊天的时段。",14));
        }
        HubStack.Children.Add(Surface(card,22));
        var memories=state.Rows("memories").ToList();
        var memory=Column(12);
        memory.Children.Add(Two(Text("记住的偏好",17,true),Btn("管理记忆",()=>OpenPage("记忆"))));
        if(memories.Count==0)memory.Children.Add(Sub("你可以直接告诉我，希望我记住什么。",14));
        foreach(var item in memories.Take(3))memory.Children.Add(Two(Text(item.S("text")),Sub(item.B("shared")?"与 GPT 共享":"仅本机")));
        HubStack.Children.Add(Surface(memory));
        var goals=state.Rows("tasks").Where(t=>t.B("supervised")).ToArray();
        if(goals.Length>0){
            var follow=Column();follow.Children.Add(Two(Text("正在跟进",17,true),Btn("管理",()=>OpenPage("待办"))));
            foreach(var goal in goals)follow.Children.Add(Text(goal.S("title"),15));
            HubStack.Children.Add(Surface(follow));
        }
    }
}
