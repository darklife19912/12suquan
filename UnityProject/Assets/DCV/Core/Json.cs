using System;
using System.Collections;
using System.Collections.Generic;
using System.Globalization;
using System.Text;

namespace DCV.Core
{
    /// <summary>JSON tối giản, không phụ thuộc thư viện ngoài (object → Dictionary, mảng → List, số → double).</summary>
    public static class Json
    {
        public static object Parse(string s)
        {
            int i = 0; object v = Value(s, ref i); Skip(s, ref i);
            if (i != s.Length) throw new FormatException("JSON thừa ký tự tại " + i);
            return v;
        }
        static void Skip(string s, ref int i) { while (i < s.Length && (char.IsWhiteSpace(s[i]) || s[i] == '\uFEFF')) i++; }
        static object Value(string s, ref int i)
        {
            Skip(s, ref i);
            if (i >= s.Length) throw new FormatException("JSON bị cắt");
            char c = s[i];
            if (c == '{')
            {
                var d = new Dictionary<string, object>(); i++; Skip(s, ref i);
                if (s[i] == '}') { i++; return d; }
                while (true)
                {
                    Skip(s, ref i); string k = Str(s, ref i); Skip(s, ref i); Expect(s, ref i, ':'); d[k] = Value(s, ref i); Skip(s, ref i);
                    if (s[i] == ',') { i++; continue; }
                    Expect(s, ref i, '}'); return d;
                }
            }
            if (c == '[')
            {
                var l = new List<object>(); i++; Skip(s, ref i);
                if (s[i] == ']') { i++; return l; }
                while (true)
                {
                    l.Add(Value(s, ref i)); Skip(s, ref i);
                    if (s[i] == ',') { i++; continue; }
                    Expect(s, ref i, ']'); return l;
                }
            }
            if (c == '"') return Str(s, ref i);
            if (string.CompareOrdinal(s, i, "true", 0, 4) == 0) { i += 4; return true; }
            if (string.CompareOrdinal(s, i, "false", 0, 5) == 0) { i += 5; return false; }
            if (string.CompareOrdinal(s, i, "null", 0, 4) == 0) { i += 4; return null; }
            int start = i; while (i < s.Length && "+-0123456789.eE".IndexOf(s[i]) >= 0) i++;
            return double.Parse(s.Substring(start, i - start), CultureInfo.InvariantCulture);
        }
        static void Expect(string s, ref int i, char c) { if (i >= s.Length || s[i] != c) throw new FormatException("JSON thiếu '" + c + "' tại " + i); i++; }
        static string Str(string s, ref int i)
        {
            Expect(s, ref i, '"'); var b = new StringBuilder();
            while (true)
            {
                if (i >= s.Length) throw new FormatException("Chuỗi JSON bị cắt");
                char c = s[i++];
                if (c == '"') return b.ToString();
                if (c != '\\') { b.Append(c); continue; }
                char e = s[i++];
                if (e == 'n') b.Append('\n'); else if (e == 't') b.Append('\t'); else if (e == 'r') b.Append('\r');
                else if (e == 'b') b.Append('\b'); else if (e == 'f') b.Append('\f');
                else if (e == 'u') { b.Append((char)Convert.ToInt32(s.Substring(i, 4), 16)); i += 4; }
                else b.Append(e);
            }
        }
        public static string Write(object v) { var b = new StringBuilder(); Write(v, b); return b.ToString(); }
        static void Write(object v, StringBuilder b)
        {
            if (v == null) b.Append("null");
            else if (v is bool bo) b.Append(bo ? "true" : "false");
            else if (v is string s)
            {
                b.Append('"');
                foreach (char c in s) { if (c == '"' || c == '\\') b.Append('\\').Append(c); else if (c < ' ') b.Append("\\u").Append(((int)c).ToString("x4")); else b.Append(c); }
                b.Append('"');
            }
            else if (v is IDictionary d)
            {
                b.Append('{'); bool first = true;
                foreach (DictionaryEntry e in d) { if (!first) b.Append(','); first = false; Write((string)e.Key, b); b.Append(':'); Write(e.Value, b); }
                b.Append('}');
            }
            else if (v is IEnumerable en)
            {
                b.Append('['); bool first = true;
                foreach (var x in en) { if (!first) b.Append(','); first = false; Write(x, b); }
                b.Append(']');
            }
            else b.Append(Convert.ToString(v, CultureInfo.InvariantCulture));
        }
        public static Dictionary<string, object> Obj(object o) => (Dictionary<string, object>)o;
        public static List<object> Arr(object o) => (List<object>)o;
        public static int Int(Dictionary<string, object> d, string k, int def = 0) => d.TryGetValue(k, out var v) && v is double x ? (int)x : def;
        public static double Num(Dictionary<string, object> d, string k, double def = 0) => d.TryGetValue(k, out var v) && v is double x ? x : def;
        public static string Text(Dictionary<string, object> d, string k, string def = null) => d.TryGetValue(k, out var v) && v is string x ? x : def;
    }
}
