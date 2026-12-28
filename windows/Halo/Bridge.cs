using System.Runtime.InteropServices;
using System.Text.Json;
using System.Text.Json.Nodes;
using System.Text.Encodings.Web;
using System.Diagnostics;

namespace Halo;

internal static class Core {
    [DllImport("halo_core.dll", CallingConvention=CallingConvention.Cdecl)]
    [DefaultDllImportSearchPaths(DllImportSearchPath.AssemblyDirectory)]
    static extern nuint halo_dispatch(byte[] src, nuint n, [Out] byte[] output, nuint size);
    public static string S(this JsonNode? n,string key)=>n?[key]?.ToString()??"";
    public static bool B(this JsonNode? n,string key)=>n?[key] is JsonValue b && b.TryGetValue<bool>(out var flag) && flag;
    public static long N(this JsonNode? n,string key)=>long.TryParse(n.S(key),out var i)?i:0;
    public static IEnumerable<JsonNode> Rows(this JsonNode? n,string key)=>(n?[key] as JsonArray??new JsonArray()).OfType<JsonNode>();
    static readonly JsonSerializerOptions opts=new(){Encoder=JavaScriptEncoder.UnsafeRelaxedJsonEscaping};
    public static JsonNode Invoke(object obj){
        byte[] data=JsonSerializer.SerializeToUtf8Bytes(obj,opts), buf=new byte[524288];
        var n=halo_dispatch(data,(nuint)data.Length,buf,(nuint)buf.Length);
        if(n==0) throw new InvalidOperationException("本机核心没有返回结果。");
        var response=JsonNode.Parse(buf.AsSpan(0,(int)n))!;
        return response["result"]??new JsonObject {["issue"]=response.S("error")};
    }
    public static string Project=>Path.GetFullPath(Path.Combine(AppContext.BaseDirectory,"..",".."));
    public static void Start(string program,params string[] args){
        var p=new ProcessStartInfo(program){WorkingDirectory=Project,UseShellExecute=false,CreateNoWindow=true};
        foreach(string a in args)p.ArgumentList.Add(a);
        Process.Start(p);
    }
}
internal sealed class Conversation {
    public string Draft="", City="", Question="";
    public long Day;
    public bool Waiting, Follow;
    public List<Turn> Turns=new();
    public string Summary="";
    public int Summarized;
    public long Oldest,Through;
    public bool HasEarlier;
    public int Visible=32;
    public HashSet<string> SummaryShares=new();
    public DateTime Stamp=DateTime.Now;
    public string Title=>Turns.FirstOrDefault()?.Query is {Length:>0} q?q.Replace('\n',' '):Turns.Count>0?"Halo 的提醒":Draft;
}
internal sealed class Turn(string q,string mode){
    public string Query=q, Mode=mode, ModelContext="", Reply="", Request="", Forecast="";
    public JsonNode? Card, Prompt, Review;
    public bool Error,Compacting,Cancelled,NotApplied,Restored;
    public HashSet<string> Shared=new();
}
