using System;
using System.IO;
using System.Linq;
using System.Text;

namespace PanelCore
{
public partial class Flow
{
    internal static bool SameBaseNameError(string text)
    {
        string message=(text??"").ToLowerInvariant();
        return message.Contains("same base name") || message.Contains("same basename") ||
               message.Contains("동일한 기본 이름") || message.Contains("같은 기본 이름");
    }
    internal static bool StorageTrailer(string text)
    {
        string why = (text ?? "").ToLowerInvariant();
        return System.Text.RegularExpressions.Regex.IsMatch(why, @"(?<![a-z0-9])nx[ \t]*906(?![a-z0-9])") ||
               why.Contains("invalid trailer") || why.Contains("storage manager block") ||
               why.Contains("storage manger block") ||
               (why.Contains("트레일러") && (why.Contains("저장") || why.Contains("스토리지")));
    }
    internal static bool InvalidCoatObject(string text)
    {
        if(String.IsNullOrEmpty(text))return false;
        string s=new string(text.Where(Char.IsLetterOrDigit).ToArray()).ToUpperInvariant();
        return s.Contains("INVALIDOMDATASTRUCTURE") || s.Contains("OM데이터구조") &&
               (s.Contains("잘못") || s.Contains("유효하지") || s.Contains("올바르지"));
    }
    internal static bool SignatureError(string message)
    {
        return message!=null && message.IndexOf("invalid signature",StringComparison.OrdinalIgnoreCase)>=0;
    }
    internal static string FailureDetail(string folder, string act, int exit)
    {
        string path = Path.Combine(folder,act+".stdout.txt");
        string message = act+" 확인 실패 · "+exit;
        string stage = Path.Combine(folder,act+".stage");
        if (exit==906 && File.Exists(stage)) message += " · NX 906";
        string last = ReadStage(stage);
        if (last.Length>0) message += " · "+last;
        if (File.Exists(path))
        {
            string error = File.ReadLines(path).FirstOrDefault(line=>SignatureError(line) || StorageTrailer(line) || SameBaseNameError(line) ||
                (act=="coat"||act=="coatcheck") && InvalidCoatObject(line));
            if (SignatureError(error) && !File.Exists(stage))message+=" · 저널 시작 단계 기록 없음";
            if (error != null) message += " · "+error;
        }
        return message+" · "+path;
    }
    void RetainFailure(string file)
    {
        if (!File.Exists(file)) return;
        // Only the unique, newly allocated output belongs to this attempt.
        // An unverified file must not look like a usable FEM to the operator.
        try { File.Move(file,file+".incomplete"); }
        catch (Exception ex) { log("미검증 파일 격리 실패 · "+file+" · "+ex.Message); }
    }
    static string ReadMatingStatus(string run, bool enabled, out string state)
    {
        string path = Path.Combine(run,"nx-mating.txt");
        if (!File.Exists(path)) throw new InvalidDataException("NX Mesh Mating 검증 기록 없음 · "+path);
        string[] fields = File.ReadAllText(path, Encoding.UTF8).Trim().Split(new[]{'|'},3);
        int n;
        if (fields.Length != 3 || !int.TryParse(fields[1],out n) || n < 0)
            throw new InvalidDataException("NX Mesh Mating 기록 오류 · "+path);
        state = fields[0];
        if (enabled && state=="VERIFIED" && n>0) return "NX Mesh Mating "+n+"개 재확인 · "+fields[2];
        if (n==0 && enabled && state=="SINGLE") return "NX Mesh Mating 접촉 쌍 없음 · "+fields[2];
        if (state=="FALLBACK") throw new InvalidDataException("NX Mesh Mating 실패 · "+fields[2]);
        if (n==0 && !enabled && state=="DISABLED") return "NX Mesh Mating 해제";
        throw new InvalidDataException("NX Mesh Mating 재확인 실패 · "+path);
    }
}
}
