public struct P
{
    public double x, y, z;
    public P(double x, double y, double z = 0)
    {
        this.x = x;
        this.y = y;
        this.z = z;
    }
    public static P operator +(P a, P b)
    {
        return new P(a.x + b.x, a.y + b.y, a.z + b.z);
    }
    public static P operator -(P a, P b)
    {
        return new P(a.x - b.x, a.y - b.y, a.z - b.z);
    }
    public static P operator *(P a, double b)
    {
        return new P(a.x * b, a.y * b, a.z * b);
    }
    public static P operator /(P a, double b)
    {
        return a * (1 / b);
    }
    public double Dot(P b)
    {
        return x * b.x + y * b.y + z * b.z;
    }
    public P Cross(P b)
    {
        return new P(y * b.z - z * b.y, z * b.x - x * b.z, x * b.y - y * b.x);
    }
    public double Det(P b)
    {
        return x * b.y - y * b.x;
    }
    public double Len
    {
        get {
            return Math.Sqrt(Dot(this));
        }
    }
    public P Unit
    {
        get {
            if (Len < 1e-10)
                throw new Exception("방향 벡터의 길이가 0입니다.");
            return this / Len;
        }
    }
    public P Flat
    {
        get {
            return new P(x, y);
        }
    }
    public P Canon
    {
        get {
            double a = Math.Abs(x), b = Math.Abs(y), c = Math.Abs(z);
            return (c >= b && c >= a ? z : b >= a ? y : x) < 0 ? this * (-1) : this;
        }
    }
    public string Key
    {
        get {
            return Math.Round(x * 1e5) + "," + Math.Round(y * 1e5) + "," + Math.Round(z * 1e5);
        }
    }
    public static P Parse(string s)
    {
        double[] a = s.Split(new[] { ',' }).Select(t => double.Parse(t, CultureInfo.InvariantCulture)).ToArray();
        return new P(a[0], a[1], a.Length > 2 ? a[2] : 0);
    }
    public override string ToString()
    {
        return String.Format(CultureInfo.InvariantCulture, "{0:G16},{1:G16},{2:G16}", x, y, z);
    }
    public double Dist(P a, P b)
    {
        P d = b - a;
        double l = d.Dot(d);
        return (this - a - d * (l < 1e-20 ? 0 : Math.Min(1, Math.Max(0, (this - a).Dot(d) / l)))).Len;
    }
}
