// NX compiles this journal independently of the desktop EXE. Some journal
// hosts only reference mscorlib and System.dll. Keep the small set of
// sequence operations used by the shared geometry code local to this file.
namespace PanelCore
{
internal static class JournalSeq
{
    public static IEnumerable<int> Range(int start, int count)
    {
        if (count < 0) throw new ArgumentOutOfRangeException("count");
        for (int i = 0; i < count; ++i) yield return start + i;
    }
    public static List<T> ToList<T>(this IEnumerable<T> items)
    {
        return new List<T>(items);
    }
    public static T[] ToArray<T>(this IEnumerable<T> items)
    {
        return new List<T>(items).ToArray();
    }
    public static IEnumerable<U> Select<T,U>(this IEnumerable<T> items, Func<T,U> map)
    {
        foreach (T item in items) yield return map(item);
    }
    public static IEnumerable<U> Select<T,U>(this IEnumerable<T> items, Func<T,int,U> map)
    {
        int index = 0;
        foreach (T item in items) yield return map(item, index++);
    }
    public static IEnumerable<U> SelectMany<T,U>(this IEnumerable<T> items, Func<T,IEnumerable<U>> map)
    {
        foreach (T item in items)
            foreach (U value in map(item)) yield return value;
    }
    public static IEnumerable<T> Where<T>(this IEnumerable<T> items, Func<T,bool> accept)
    {
        foreach (T item in items) if (accept(item)) yield return item;
    }
    public static bool All<T>(this IEnumerable<T> items, Func<T,bool> test)
    {
        foreach (T item in items) if (!test(item)) return false;
        return true;
    }
    public static bool Any<T>(this IEnumerable<T> items, Func<T,bool> test)
    {
        foreach (T item in items) if (test(item)) return true;
        return false;
    }
    public static T FirstOrDefault<T>(this IEnumerable<T> items, Func<T,bool> test)
    {
        foreach (T item in items) if (test(item)) return item;
        return default(T);
    }
    public static IEnumerable<T> Skip<T>(this IEnumerable<T> items, int n)
    {
        foreach (T item in items) if (n-- <= 0) yield return item;
    }
    public static IEnumerable<T> Take<T>(this IEnumerable<T> items, int n)
    {
        if (n <= 0) yield break;
        foreach (T item in items)
        {
            yield return item;
            if (--n == 0) yield break;
        }
    }
    public static IEnumerable<T> Concat<T>(this IEnumerable<T> first, IEnumerable<T> second)
    {
        foreach (T item in first) yield return item;
        foreach (T item in second) yield return item;
    }
    public static T First<T>(this IList<T> items) { return items[0]; }
    public static T Last<T>(this IList<T> items) { return items[items.Count-1]; }

    public static double Sum<T>(this IEnumerable<T> items, Func<T,double> project)
    {
        double sum = 0;
        foreach (T item in items) sum += project(item);
        return sum;
    }
    static double Extreme(IEnumerable<double> items, bool largest)
    {
        bool seen = false;
        double result = 0;
        foreach (double item in items)
        {
            if (!seen || (largest ? item > result : item < result)) result = item;
            seen = true;
        }
        if (!seen) throw new InvalidOperationException("빈 형상 목록");
        return result;
    }
    public static double Min(this IEnumerable<double> items) { return Extreme(items, false); }
    public static double Max(this IEnumerable<double> items) { return Extreme(items, true); }
    public static double Min<T>(this IEnumerable<T> items, Func<T,double> project) { return items.Select(project).Min(); }
    public static double Max<T>(this IEnumerable<T> items, Func<T,double> project) { return items.Select(project).Max(); }

    public static List<List<T>> GroupBy<T,K>(this IEnumerable<T> items, Func<T,K> keyOf)
    {
        var keys = new Dictionary<K,List<T>>();
        var groups = new List<List<T>>();
        foreach (T item in items)
        {
            K key = keyOf(item);
            List<T> group;
            if (!keys.TryGetValue(key, out group))
            {
                group = new List<T>();
                keys.Add(key, group);
                groups.Add(group);
            }
            group.Add(item);
        }
        return groups;
    }
    // Preserve source order for ties. Evaluate expensive NX measurements once.
    static List<T> SortBy<T>(IEnumerable<T> items, Func<T,double> keyOf, bool descending)
    {
        var values = new List<T>(items);
        var keys = values.ConvertAll(x => keyOf(x));
        var indices = Range(0, values.Count).ToList();
        indices.Sort(delegate(int i, int j) {
            int cmp = descending ? keys[j].CompareTo(keys[i]) : keys[i].CompareTo(keys[j]);
            return cmp == 0 ? i.CompareTo(j) : cmp;
        });
        return indices.ConvertAll(i => values[i]);
    }
    public static List<T> OrderBy<T>(this IEnumerable<T> items, Func<T,double> keyOf)
    {
        return SortBy(items, keyOf, false);
    }
    public static List<T> OrderByDescending<T>(this IEnumerable<T> items, Func<T,double> keyOf)
    {
        return SortBy(items, keyOf, true);
    }
}
}
