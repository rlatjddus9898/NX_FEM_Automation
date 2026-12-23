using System;
using System.Drawing;
using System.Globalization;
using System.Windows.Forms;

namespace PanelCore
{
internal sealed class MaterialForm : Form
{
    readonly Settings geometry;
    readonly bool needThickness;
    readonly TextBox upper, lower, up, down, rhoU, rhoL, cpU, cpL, ku, kl;
    readonly TextBox rho, cp, angle, kx, ky, kz;
    public Settings Result { get; private set; }

    public MaterialForm(Settings geometry, Settings defaults, string femName)
    {
        this.geometry = geometry.Copy();
        needThickness = geometry.Up == 0 && geometry.Down == 0;
        Text = "Panel Lab  |  물성 입력";
        StartPosition = FormStartPosition.CenterParent;
        FormBorderStyle = FormBorderStyle.FixedDialog;
        MinimizeBox = MaximizeBox = ShowInTaskbar = false;
        Font = Home.Ft(9);
        BackColor = Color.White;
        ForeColor = Home.Ink;
        AutoScaleDimensions = new SizeF(96, 96);
        AutoScaleMode = AutoScaleMode.Dpi;
        AutoScroll = true;
        ClientSize = new Size(646, 528);

        var header = new Panel { BackColor = Home.Navy, Bounds = new Rectangle(0, 0, 646, 52) };
        Controls.Add(header);
        Home.L(header, "물성 입력", 18, 5, 120, 42, Home.Ft(13, true), Color.White);
        var file = Home.L(header, femName, 148, 5, 478, 42, Home.Ft(9), Color.FromArgb(190, 218, 236));
        file.TextAlign = ContentAlignment.MiddleRight;
        file.UseMnemonic = false;

        Home.L(this, "표피  ·  Facesheet", 18, 60, 188, 30, Home.Ft(10, true), Home.Teal);
        Home.L(this, "상부", 222, 60, 150, 30, Home.Ft(9, true), Home.Ink);
        Home.L(this, "하부", 428, 60, 44, 30, Home.Ft(9, true), Home.Ink);
        string[] labels = { "재료명", "밀도  (kg/m³)", "비열  (J/kg·K)", "열전도율  (W/m·K)", "두께  (mm)" };
        for (int i = 0; i < labels.Length; ++i)
            Caption(labels[i], 18, 97 + i * 33);
        upper = Field("상부 재료명", 222, 97, defaults.Upper);
        rhoU = Field("상부 밀도", 222, 130, Number(defaults.RhoU));
        cpU = Field("상부 비열", 222, 163, Number(defaults.CpU));
        ku = Field("상부 열전도율", 222, 196, Number(defaults.Ku));
        up = Field("상부 두께", 222, 229, Number(needThickness ? defaults.Up : geometry.Up), !needThickness);
        Home.B(this, "상부 물성 → 하부", 480, 61, 146, CopyUpper, null, 28);
        lower = Field("하부 재료명", 428, 97, defaults.Lower);
        rhoL = Field("하부 밀도", 428, 130, Number(defaults.RhoL));
        cpL = Field("하부 비열", 428, 163, Number(defaults.CpL));
        kl = Field("하부 열전도율", 428, 196, Number(defaults.Kl));
        down = Field("하부 두께", 428, 229, Number(needThickness ? defaults.Down : geometry.Down), !needThickness);

        string note = needThickness && geometry.Core<=0
            ? "저장할 때 실제 패널 두께와 입력한 상·하부 두께를 대조합니다."
            : needThickness
            ? "전체 두께 " + Number(geometry.Core) + " mm에서 상·하부 두께를 빼고 코어를 다시 계산합니다."
            : "형상에서 확인한 상·하부 두께를 사용합니다. 코어 두께 " + Number(geometry.Core) + " mm";
        Home.L(this, note, 18, 256, 608, 26, Home.Ft(9), Home.Muted);
        Controls.Add(new Panel { BackColor = Home.Line, Bounds = new Rectangle(18, 289, 608, 1) });
        Home.L(this, "코어  ·  등가 물성", 18, 296, 198, 27, Home.Ft(10, true), Home.Teal);
        Home.L(this, "열전도율 단위 W/m·K   ·   리본 각도는 0°도 입력하세요.",
               222, 296, 404, 27, Home.Ft(9), Home.Muted);
        Caption("밀도  (kg/m³)", 18, 326);
        Caption("비열  (J/kg·K)", 222, 326);
        Caption("리본 각도  (°)", 428, 326);
        rho = Field("코어 밀도", 18, 352, Number(defaults.Rho));
        cp = Field("코어 비열", 222, 352, Number(defaults.Cp));
        angle = Field("리본 각도", 428, 352, defaults.Angle);
        Caption("Kx  ·  리본 방향", 18, 384);
        Caption("Ky  ·  횡 방향", 222, 384);
        Caption("Kz  ·  두께 방향", 428, 384);
        kx = Field("코어 Kx", 18, 410, Number(defaults.Kx));
        ky = Field("코어 Ky", 222, 410, Number(defaults.Ky));
        kz = Field("코어 Kz", 428, 410, Number(defaults.Kz));

        var footer = new Panel { BackColor = Home.Paper, Bounds = new Rectangle(0, 458, 646, 70) };
        Controls.Add(footer);
        Home.L(footer, "BDF를 별도 저장하고 기존 FEM은 유지합니다.", 18, 16, 320, 38, Home.Ft(9), Home.Muted);
        CancelButton = Home.B(footer, "취소", 360, 16, 82, () => DialogResult = DialogResult.Cancel, null, 38);
        AcceptButton = Home.B(footer, "열해석 BDF 저장", 452, 16, 174, Submit, Home.Teal, 38);
        ActiveControl = upper;
    }

    void Caption(string text, int x, int y)
    {
        Home.L(this, text, x, y, 198, 25, Font, Home.Ink);
    }

    TextBox Field(string label, int x, int y, string value, bool locked = false)
    {
        var box = new TextBox { Bounds = new Rectangle(x, y, 198, 26), Text = value, AccessibleName = label,
                                ReadOnly = locked, TabStop = !locked, ForeColor = Home.Ink,
                                BackColor = locked ? Home.Paper : Color.White };
        Controls.Add(box);
        return box;
    }

    void CopyUpper()
    {
        lower.Text = upper.Text;
        rhoL.Text = rhoU.Text;
        cpL.Text = cpU.Text;
        kl.Text = ku.Text;
        if (needThickness)
            down.Focus();
    }

    static string Number(double value)
    {
        return value > 0 ? value.ToString("R", CultureInfo.InvariantCulture) : "";
    }

    static Exception Invalid(TextBox field, string message)
    {
        field.Focus();
        field.SelectAll();
        return new FormatException(message);
    }

    static double ReadNumber(TextBox field, bool degrees = false)
    {
        double value;
        if (!Double.TryParse(field.Text, NumberStyles.Float, CultureInfo.InvariantCulture, out value) ||
            Double.IsNaN(value) || Double.IsInfinity(value) || (!degrees && value <= 0))
            throw Invalid(field, field.AccessibleName + " 항목에 " +
                          (degrees ? "각도를 숫자로 입력하세요." : "0보다 큰 수를 입력하세요."));
        return value;
    }

    void Submit()
    {
        Settings cfg = geometry.Copy();
        cfg.Upper = upper.Text.Trim();
        cfg.Lower = lower.Text.Trim();
        if (cfg.Upper.Length == 0)
            throw Invalid(upper, "상부 재료명을 입력하세요.");
        cfg.RhoU = ReadNumber(rhoU);
        cfg.CpU = ReadNumber(cpU);
        cfg.Ku = ReadNumber(ku);
        if (cfg.Lower.Length == 0)
            throw Invalid(lower, "하부 재료명을 입력하세요.");
        cfg.RhoL = ReadNumber(rhoL);
        cfg.CpL = ReadNumber(cpL);
        cfg.Kl = ReadNumber(kl);
        if (needThickness)
        {
            cfg.Up = ReadNumber(up);
            cfg.Down = ReadNumber(down);
            if (geometry.Core>0 && cfg.Up + cfg.Down >= geometry.Core)
                throw Invalid(down, "상·하부 두께의 합은 전체 두께 " + Number(geometry.Core) + " mm보다 작아야 합니다.");
            cfg.Core = 0; // Recompute with the entered skin thicknesses when the panel is read again.
        }
        cfg.Rho = ReadNumber(rho);
        cfg.Cp = ReadNumber(cp);
        cfg.Angle = ReadNumber(angle, true).ToString("R", CultureInfo.InvariantCulture);
        cfg.Kx = ReadNumber(kx);
        cfg.Ky = ReadNumber(ky);
        cfg.Kz = ReadNumber(kz);
        cfg.CheckMaterials();
        Result = cfg;
        DialogResult = DialogResult.OK;
    }
}
}
