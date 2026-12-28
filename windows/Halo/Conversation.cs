using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Documents;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Media;
using System.Text.Json.Nodes;
using Windows.ApplicationModel.DataTransfer;
using Microsoft.UI.Text;
using System.Text.RegularExpressions;

namespace Halo;
public sealed partial class MainWindow {
    static TextBlock Text(string value,double size=14,bool bold=false)=>new(){
        Text=value,FontSize=size,TextWrapping=TextWrapping.Wrap,
        FontWeight=bold?FontWeights.SemiBold:FontWeights.Normal,VerticalAlignment=VerticalAlignment.Center};
    TextBlock Sub(string value,double size=12){var b=Text(value,size);b.Foreground=BrushOf("TextFillColorSecondaryBrush");return b;}
    static StackPanel Row(double gap=8)=>new(){Orientation=Orientation.Horizontal,Spacing=gap,VerticalAlignment=VerticalAlignment.Center};
    static StackPanel Column(double gap=10)=>new(){Spacing=gap};
    Button Btn(string text,Action act,bool primary=false){
        var b=new Button{Content=text,CornerRadius=new(8),Padding=new(14,7,14,7)};
        if(primary)b.Style=(Style)Application.Current.Resources["AccentButtonStyle"];
        b.Click+=(_,_)=>act();return b;
    }
    Button Icon(string glyph,string tip,Action act){
        var b=Btn("",act);
        b.Style=(Style)Root.Resources["Bare"];b.Padding=new(6);b.MinWidth=b.MinHeight=28;
        b.Content=new FontIcon{Glyph=glyph,FontSize=14,Foreground=BrushOf("TextFillColorSecondaryBrush")};
        AutomationProperties.SetName(b,tip); ToolTipService.SetToolTip(b,tip);return b;
    }
    void SwitchTo(Conversation next){
        if(!Active||pending!=null||submitting)return;
        current.Draft=Entry.Text;
        if(current.Draft.Trim()!=""&&!threads.Contains(current))threads.Insert(0,current);
        current=next;Entry.Text=next.Draft;Entry.SelectionStart=Entry.Text.Length;
        if(narrow)Shell.IsPaneOpen=false;
        Search.Text=""; Search.Visibility=Hide;Render();InputFocus();Enter(History.Visibility==Show?History:Welcome);if(Welcome.Visibility==Show)Breathe();
    }
    void ListThreads(){
        Threads.Children.Clear();
        string filter=Search.Text.Trim();
        foreach(var t in threads){
            if(filter!=""&&!t.Draft.Contains(filter,StringComparison.OrdinalIgnoreCase)&&
                !t.Turns.Any(x=>(x.Query+x.Reply).Contains(filter,StringComparison.OrdinalIgnoreCase)))continue;
            var b=new Button{Style=(Style)Root.Resources["Nav"],HorizontalContentAlignment=HorizontalAlignment.Stretch};
            var r=Two(Text(t.Title,13),Sub(t.Stamp.ToString("HH:mm")));
            var title=(TextBlock)r.Children[0];title.TextWrapping=TextWrapping.NoWrap;title.TextTrimming=TextTrimming.CharacterEllipsis;
            b.Content=r;b.Click+=(_,_)=>SwitchTo(t);
            if(current==t)b.Background=BrushOf("SubtleFillColorSecondaryBrush");
            Threads.Children.Add(b);
        }
        if(Threads.Children.Count==0&&filter!="")Threads.Children.Add(Sub("    没有匹配的对话"));
        Recents.Visibility=Threads.Children.Count==0?Hide:Show;
    }
    static Grid Two(UIElement left, UIElement right){
        var row=new Grid{ColumnSpacing=10};row.ColumnDefinitions.Add(new());row.ColumnDefinitions.Add(new(){Width=GridLength.Auto});
        row.Children.Add(left);Grid.SetColumn((FrameworkElement)right,1);row.Children.Add(right);return row;
    }
    void Append(Turn t){
        current.Turns.Add(t);current.Stamp=DateTime.Now;
        threads.Remove(current);threads.Insert(0,current);
        Render(true);
    }
    void Tail()=>DispatcherQueue.TryEnqueue(()=>{History.UpdateLayout();History.ChangeView(null,History.ScrollableHeight,null,true);});
    void Render(bool animate=false){
        bool empty=current.Turns.Count==0;
        Heading.Text=empty?"":current.Title;Welcome.Visibility=empty?Show:Hide;
        History.Visibility=empty?Hide:Show;Lower.Height=empty?new GridLength(1,GridUnitType.Star):new GridLength(0);
        Feed.Children.Clear(); ListThreads();
        foreach(var t in current.Turns)Feed.Children.Add(Message(t));
        if(!empty){if(animate)Enter(Feed.Children.Last());Tail();}
        Controls();
    }
    TextBlock? stream;
    FrameworkElement Message(Turn t){
        var panel=Column(17);
        if(t.Query!=""){
            var q=Text(t.Query,16);q.IsTextSelectionEnabled=true;
            panel.Children.Add(new Border{Child=q,HorizontalAlignment=HorizontalAlignment.Right,Background=BrushOf("SubtleFillColorSecondaryBrush"),Padding=new(17,10,17,10),MaxWidth=560,CornerRadius=new(18)});
        }
        var response=Column(6);panel.Children.Add(response);
        if(t.Prompt!=null)response.Children.Add(Sub("Halo   ·   "+DateTimeOffset.FromUnixTimeSeconds(t.Prompt.N("at")).LocalDateTime.ToString("HH:mm")));
        if(t==pending&&t.Reply==""){
            var p=Row(10);p.Children.Add(new ProgressRing{Width=18,Height=18,IsActive=true});
            p.Children.Add(Sub(t.Mode=="weather"?"正在查天气":"正在思考",14));response.Children.Add(p);return panel;
        }
        string body=t.Reply;
        if(t.Card!=null&&t.Forecast!=""&&body.EndsWith(t.Forecast,StringComparison.Ordinal))body=body[..^t.Forecast.Length].TrimEnd();
        var a=Text("",16);a.LineHeight=26;a.IsTextSelectionEnabled=true;
        if(t==pending){a.Text=body;stream=a;}
        else if(!t.Error&&t.Mode is "gpt" or "model" or "weather")Format(a,body);
        else a.Text=body;
        if(body!="")response.Children.Add(a);
        if(t.Card!=null)response.Children.Add(Weather(t.Card));
        if(pending==t)return panel;
        var ops=Row(4);
        if(t.Review!=null){
            foreach(bool allow in new[]{true,false})ops.Children.Add(Btn(allow?"确认":"不执行",async ()=>{
                if(t.Review==null)return;
                try{var res=await Request("attention","resolve",new{id=t.Review.S("id"),allow});
                    t.ModelContext=t.Mode=="voice_proposal"?"":t.Review.S("reply")+(allow?"（用户已核准，本机操作成功）":"（用户已拒绝）");
                    t.Reply=allow?t.Review.S("reply")+"\n\n"+res.S("reply"):res.S("reply");t.Review=null;t.Mode="tool";Render();}
                catch(Exception ex){Toast(ex.Message);}
            },allow));
        }else if(t.Prompt is {} prompt){
            bool task=prompt.S("task")!="";
            if(state.Rows("inbox").Any(r=>r.S("id")==prompt.S("id"))){
                if(task){
                    ops.Children.Add(Btn("完成",async ()=>await TaskAction(prompt,"done")));
                    ops.Children.Add(Btn("稍后 10 分钟",async ()=>await TaskAction(prompt,"later")));
                }else{
                    ops.Children.Add(Btn("聊一会儿",async ()=>{await Act("attention","respond",new{id=prompt.S("id")});InputFocus();}));
                    ops.Children.Add(Btn("先不了",async ()=>{await Act("attention","dismiss",new{id=prompt.S("id")});t.Mode="dismissed";}));
                }
                ops.Children.Add(Btn("今天别催",async ()=>await Act("life","quiet",new{enabled=true})));
            }
        }else{
            if(!t.Error)ops.Children.Add(Icon("\uE8C8","复制回复",()=>{
                try{var data=new DataPackage();data.SetText(t.Reply);Clipboard.SetContent(data);Toast("已复制");}catch{Toast("剪贴板暂不可用。");}
            }));
            if(t==current.Turns.LastOrDefault()&&t.Mode is "gpt" or "model")
                ops.Children.Add(Icon("\uE72C","重新生成",async ()=>{if(Entry.Text==""&&!submitting&&pending==null)await Submit(t);}));
        }
        response.Children.Add(ops);return panel;
    }
    static void Format(TextBlock b,string value){
        // Direct Runs only, never load HTML, images or links from generated text.
        bool code=false;int i=0;
        foreach(var raw in value.Split('\n')){
            if(raw.StartsWith("~~~")||raw.StartsWith("\u0060\u0060\u0060")){code=!code;continue;}
            if(i++>0)b.Inlines.Add(new LineBreak());
            bool title=!code&&Regex.IsMatch(raw,@"^#{1,5} ");
            string line=title?raw.TrimStart('#',' '):!code?Regex.Replace(raw,@"^[-*] ","•  "):raw;
            foreach(var s in Regex.Split(line,@"(\*\*[^*]+\*\*|\x60[^\x60]+\x60)")){
                bool bold=!code&&s.StartsWith("**")&&s.Length>=5;
                bool mono=!code&&s.StartsWith('\u0060')&&s.Length>=3;
                var run=new Run{Text=bold?s[2..^2]:mono?s[1..^1]:s};
                if(title||bold)run.FontWeight=FontWeights.SemiBold;
                if(title)run.FontSize=18;
                if(code||mono)run.FontFamily=new FontFamily("Consolas");
                b.Inlines.Add(run);
            }
        }
    }
    Border Weather(JsonNode card){
        var stack=Column(10);
        var left=Column(4);left.Children.Add(Text(card.S("title")+"   "+card.S("condition"),17,true));left.Children.Add(Sub(card.S("when"),13));
        stack.Children.Add(Two(left,Text(card.S("temperature"),32,true)));
        stack.Children.Add(Text(card.S("detail")));
        stack.Children.Add(Sub("Open-Meteo   ·   当地时间 "+card.S("updated")+" 更新"));
        var box=new Border{Padding=new(19,15,19,15),Background=BrushOf("CardBackgroundFillColorDefaultBrush"),Child=stack,
            BorderThickness=new(1),BorderBrush=BrushOf("CardStrokeColorDefaultBrush"),CornerRadius=new(15),Width=Math.Clamp(Body.ActualWidth-72,220,390),HorizontalAlignment=HorizontalAlignment.Left,Margin=new(0,6,0,0)};
        void Resize(object sender,SizeChangedEventArgs e)=>box.Width=Math.Clamp(Body.ActualWidth-72,200,390);
        box.Loaded+=(_,_)=>Body.SizeChanged+=Resize;
        box.Unloaded+=(_,_)=>Body.SizeChanged-=Resize;
        return box;
    }
}
