using Microsoft.UI.Xaml;
using Microsoft.UI.Xaml.Automation;
using Microsoft.UI.Xaml.Controls;
using Microsoft.UI.Xaml.Media;

namespace Halo;
public sealed partial class MainWindow {
    string hub="", hubVersion="";
    MenuFlyout? threadFlyout;

    string ChildTitle(Conversation c){
        string title=c.Title.Trim();
        return title==""?"子会话 "+(children.IndexOf(c)+1):title.Length>26?title[..25]+"…":title;
    }
    void CreateChild(Turn? start=null){
        if(!Active||hub!=""||pending!=null||submitting||voiceOn)return;
        var child=new Conversation();
        if(start!=null){
            if(current!=primary||!primary.Turns.Contains(start)||start.Mode!="gpt"||start.Error||
               start.ModelContext==""||start.Review!=null||!start.Shared.IsSubsetOf(Shared()))return;
            // Copy just this exchange. No action ticket, local search result or desktop capability.
            child.Turns.Add(new Turn(start.Query,"fork"){
                Reply=start.ModelContext,ModelContext=start.ModelContext,Shared=new(start.Shared)});
        }
        children.Add(child);
        SwitchTo(child);
    }
    void ThreadsClick(object s,RoutedEventArgs e){
        if(!Active||hub!=""||pending!=null||voiceOn||submitting)return;
        var menu=threadFlyout=new MenuFlyout();
        void Item(string label,string glyph,Action action){
            var b=new MenuFlyoutItem{Text=label,Icon=new FontIcon{Glyph=glyph}};
            b.Click+=(_,_)=>{if(Active&&threadFlyout==menu)action();};menu.Items.Add(b);
        }
        if(current!=primary)Item("返回主管家","\uE72B",()=>SwitchTo(primary));
        Item("新建子会话","\uE710",()=>CreateChild());
        if(current==primary&&primary.Turns.LastOrDefault() is {Mode:"gpt",Error:false,ModelContext.Length:>0} last)
            Item("从上一轮创建子会话","\uE8C8",()=>CreateChild(last));
        if(children.Count>0){
            menu.Items.Add(new MenuFlyoutSeparator());
            foreach(var child in children.AsEnumerable().Reverse())
                Item(ChildTitle(child),current==child?"\uE73E":"\uE8A0",()=>SwitchTo(child));
        }
        menu.ShowAt(ThreadMenu);
    }
    void NavigateClick(object sender,RoutedEventArgs e){
        string target=((Button)sender).Tag.ToString()!;
        if(target=="主管家"&&current!=primary&&!submitting&&pending==null)SwitchTo(primary);
        else Navigate(target);
    }
    void ReturnClick(object sender,RoutedEventArgs e){
        if(hub!="")Navigate("主管家");else SwitchTo(primary);
    }
    void ResetHub(){
        StopConnection(true);
        hub=hubVersion="";HubStack.Children.Clear();HubScroll.Visibility=Hide;
        purifier=climate=false;threadFlyout=null;ThreadMenu.Visibility=ReturnMain.Visibility=Hide;
        sleepDay=-1;
    }
    void Navigate(string target,bool focus=true){
        if(!Active||voiceOn||modal!=null)return;
        if(narrow)Shell.IsPaneOpen=false;
        StopConnection(true);
        hub=target=="主管家"?"":target;
        Dialogue.Visibility=hub==""?Show:Hide;
        HubScroll.Visibility=hub==""?Hide:Show;
        UpdateNav();
        if(hub==""){
            HubStack.Children.Clear();hubVersion="";
            if(focus){Enter(Dialogue,5);InputFocus();}
        }else{
            RefreshHub(true);
            HubScroll.ChangeView(null,0,null,true);Enter(HubStack,8);LoadDeviceStatus();
        }
    }
    void UpdateNav(){
        string selected=hub==""?"主管家":hub;
        foreach(var button in new[]{PrimaryNav,HealthNav,HomeNav,GrowthNav}){
            bool on=selected==button.Tag.ToString();
            if(on)button.Background=BrushOf("SubtleFillColorSecondaryBrush");
            else button.ClearValue(Control.BackgroundProperty);
            var contents=(StackPanel)button.Content;
            ((TextBlock)contents.Children[1]).FontWeight=on?Microsoft.UI.Text.FontWeights.SemiBold:Microsoft.UI.Text.FontWeights.Normal;
            AutomationProperties.SetItemStatus(button,on?"已选择":"");
        }
        ThreadMenu.Visibility=hub==""?Show:Hide;
        ReturnMain.Visibility=hub!=""||current!=primary?Show:Hide;
        AutomationProperties.SetName(ReturnMain,hub!=""&&current!=primary?"返回子会话":"返回主管家");
        ToolTipService.SetToolTip(ReturnMain,hub!=""&&current!=primary?"返回子会话":"返回主管家");
    }
    void RefreshHub(bool force=false){
        if(force)UpdateNav();
        if(!Active||hub=="")return;
        var version=hub switch{
            "成长"=>state["rhythm"]?.ToString()+state["options"]?.ToString()+state["memories"]?.ToString()+state["tasks"]?.ToString()+state["leads"]?.ToString(),
            "家"=>state["sim"]?["senses"]?["cameras"]?.ToString()??"home",
            _=>state["nights"]?.ToString()??"sleep"
        };
        if(!force&&hubVersion==hub+version)return;
        hubVersion=hub+version;HubStack.Children.Clear();
        HubStack.Children.Add(Text(hub,29,true));
        switch(hub){
            case "健康":HealthPage();break;
            case "家":HousePage();break;
            case "成长":GrowthPage();break;
        }
    }
}
