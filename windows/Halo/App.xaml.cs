using Microsoft.UI.Xaml;

namespace Halo;

public partial class App : Application
{
    private Window? window;
    public App() {
#if PROOF
        UnhandledException+=(_,e)=>MainWindow.RecordFailure(e.Exception);
        AppDomain.CurrentDomain.UnhandledException+=(_,e)=>MainWindow.RecordFailure((Exception)e.ExceptionObject);
#endif
        InitializeComponent();
    }
    protected override void OnLaunched(LaunchActivatedEventArgs args)
    {
        if (!MainWindow.Primary()) { Exit(); return; }
        window = new MainWindow();
        window.Activate();
    }
}
