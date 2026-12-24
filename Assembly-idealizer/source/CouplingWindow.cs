using System;
using System.Collections.Generic;
using System.Drawing;
using System.Linq;
using System.Windows.Forms;

namespace AssyIdealizer
{
    /// <summary>
    /// "Thermal Coupling 설정". Left: every coupling of the SIM, one row each. Right: the kind of the selected contacts and its values.
    /// The 3D page opens it, shows what is selected here and does the work in NX.
    /// </summary>
    class CouplingWindow : Form
    {
        static readonly Color Muted = Color.FromArgb(94, 110, 128), Accent = Color.FromArgb(0, 122, 112), Unset = Color.FromArgb(200, 30, 30);
        readonly ListView list;
        readonly ContactForm form;
        readonly Button assign, clear, alike, apply;
        readonly Label status;
        AfmModel model;
        ContactPlan plan;
        bool filling;

        /// <summary>The selected couplings, for the 3D view.</summary>
        public event Action<List<Coupling>> Picked = delegate { };
        /// <summary>The user has assigned or cleared something.</summary>
        public event Action Changed = delegate { };
        /// <summary>The user wants the choices in the SIM.</summary>
        public event Action Apply = delegate { };

        public CouplingWindow(AfmModel model, ContactPlan plan)
        {
            Text = "Thermal Coupling 설정";
            Font = new Font("Malgun Gothic", 9f);
            AutoScaleMode = AutoScaleMode.Dpi;
            AutoScaleDimensions = new SizeF(96, 96);
            ClientSize = new Size(1160, 600);
            MinimumSize = new Size(960, 520);
            StartPosition = FormStartPosition.CenterParent;
            BackColor = Color.White;
            const AnchorStyles Left = AnchorStyles.Left, Top = AnchorStyles.Top, Right = AnchorStyles.Right, Bottom = AnchorStyles.Bottom;

            Add(new Label { Text = "1. 커플링 선택 (Ctrl, Shift로 여러 개)", Bounds = new Rectangle(16, 14, 440, 22) });
            Add(new Label { Text = "빨강: 미지정, 초록: 반영 대기, 회색: 떨어져 있음", Bounds = new Rectangle(456, 14, 300, 22), Anchor = Top | Right, ForeColor = Muted, TextAlign = ContentAlignment.TopRight });
            list = Add(new ListView { Bounds = new Rectangle(16, 40, 740, 466), Anchor = Left | Top | Right | Bottom, View = View.Details, FullRowSelect = true,
                                      HideSelection = false, ShowItemToolTips = true });
            foreach (var column in new[] { Tuple.Create("번호", 60), Tuple.Create("Primary", 190), Tuple.Create("Secondary", 190), Tuple.Create("종류", 130), Tuple.Create("W/K", 72), Tuple.Create("상태", 76) })
                list.Columns.Add(column.Item1, column.Item2);

            Add(new Label { Text = "2. 종류와 값", Bounds = new Rectangle(776, 14, 368, 22), Anchor = Top | Right });
            form = Add(new ContactForm(new Rectangle(776, 40, 368, 300)) { Anchor = Top | Right });
            assign = AddButton("선택한 커플링에 지정", new Rectangle(776, 350, 368, 36), Top | Right, () => Assign());
            clear = AddButton("지정 해제", new Rectangle(776, 394, 178, 32), Top | Right, () => Set(null));
            alike = AddButton("같은 부품끼리 모두 선택", new Rectangle(962, 394, 182, 32), Top | Right, SelectAlike);
            apply = AddButton("", new Rectangle(776, 466, 368, 40), Bottom | Right, () => { if (!form.Touched || Selected.Count == 0 || Assign()) Apply(); });
            apply.BackColor = Accent;
            apply.ForeColor = Color.White;
            apply.FlatStyle = FlatStyle.Flat;
            status = Add(new Label { Bounds = new Rectangle(16, 516, 1128, 72), Anchor = Left | Right | Bottom, AutoEllipsis = true, UseMnemonic = false });

            list.Resize += (o, e) => FitNames();
            list.SelectedIndexChanged += (o, e) => { if (!filling) ShowSelected(); };
            Show(model, plan);
            ClientSize = new Size(1320, 640);
            Say(model.WhyNoContacts != "" ? model.WhyNoContacts.Replace("\n\n", " ") : "커플링을 고르고 종류와 값을 넣은 뒤 [지정]을 누르세요. 미지정 접촉으로는 열이 전달되지 않습니다.\n" + Boards.About(model.BoardNames));
        }

        /// <summary>The names of the parts share what the other columns leave.</summary>
        void FitNames()
        {
            int rest = list.ClientSize.Width - SystemInformation.VerticalScrollBarWidth - new[] { 0, 3, 4, 5 }.Sum(i => list.Columns[i].Width);
            list.Columns[1].Width = list.Columns[2].Width = Math.Max(120, rest / 2);
        }

        T Add<T>(T control) where T : Control
        {
            Controls.Add(control);
            return control;
        }

        Button AddButton(string text, Rectangle bounds, AnchorStyles anchor, Action click)
        {
            Button button = Add(new Button { Text = text, Bounds = bounds, Anchor = anchor });
            button.Click += (o, e) => click();
            return button;
        }

        /// <summary>The result folder as it is now, with the same rows selected.</summary>
        public void Show(AfmModel model, ContactPlan plan)
        {
            var pairs = new HashSet<string>(Selected.Select(c => c.Pair));
            this.model = model;
            this.plan = plan;
            filling = true;
            list.Items.Clear();
            foreach (Coupling c in model.Couplings.Where(c => c.Drawn))
                list.Items.Add(new ListViewItem(new[] { c.Pair, c.Primary, c.Secondary, "", "", "" }) { Tag = c, Selected = pairs.Contains(c.Pair) });
            filling = false;
            Mark();
            ShowSelected();
        }

        List<Coupling> Selected
        {
            get { return list == null ? new List<Coupling>() : list.SelectedItems.Cast<ListViewItem>().Select(i => (Coupling)i.Tag).ToList(); }
        }

        /// <summary>Kind, value and state of every row.</summary>
        void Mark()
        {
            var jobs = plan.Jobs(model.Couplings);
            foreach (ListViewItem item in list.Items)
            {
                var c = (Coupling)item.Tag;
                ContactType type;
                bool waits = jobs.TryGetValue(c, out type);
                bool digits = c.Value != "" && Char.IsDigit(c.Value[0]);
                item.SubItems[3].Text = !c.Bond ? "볼트 " + c.Size + " x " + c.Count : waits ? (type == null ? "지우기" : type.Name) : c.Made ? c.Size : c.Near ? "떨어져 있음" : "미지정";
                item.SubItems[4].Text = waits ? (type == null ? "" : type.Shown(c.Area)) : digits ? c.Value : "";
                item.SubItems[5].Text = waits ? "반영 대기" : c.Open ? "미지정" : c.Apart ? "커플링 없음" : "반영됨";
                item.ForeColor = waits ? Accent : c.Open ? Unset : c.Apart ? Muted : list.ForeColor;
                item.ToolTipText = c.Name + "\n" + c.About;
            }
            apply.Text = "3. SIM에 반영" + (jobs.Count == 0 ? "" : " (" + jobs.Count + "곳)");
        }

        void ShowSelected()
        {
            var selected = Selected;
            var contacts = selected.Where(c => c.Contact).ToList();
            ContactType type = null;
            if (contacts.Count == 1)
                plan.Decided(contacts[0], out type);
            form.Fill(type);
            form.Enabled = assign.Enabled = clear.Enabled = contacts.Count > 0;
            alike.Enabled = selected.Count > 0;
            if (selected.Count > 0 && contacts.Count == 0)
                Say(selected[0].Bond ? "이 접촉은 종류를 바꿀 수 없습니다. 1.10.0 이후 버전으로 다시 실행하세요." : "볼트 커플링입니다. 값은 볼트 규격과 개수로 정하므로 여기서 바꾸지 않습니다.");
            else if (selected.Count > 0)
                Say(selected.Count == 1 ? selected[0].Name + (selected[0].Area > 0 ? (selected[0].Near ? ", 마주 보는 넓이 " : ", 맞닿은 넓이 ") + ContactType.Text(selected[0].Area) + " mm²" : "") +
                                          (selected[0].Apart ? "\n" + selected[0].Note + ". 모델링하지 않은 Thermal pad 같은 연결이 있으면 종류를 지정하세요. 그대로 두면 커플링을 만들지 않습니다." : "")
                                        : selected.Count + "개 선택" + (contacts.Count < selected.Count ? ", 볼트 커플링 " + (selected.Count - contacts.Count) + "개는 바뀌지 않습니다." : ""));
            Picked(selected);
        }

        /// <summary>From the 3D page.</summary>
        public void Choose(Coupling wanted)
        {
            filling = true;
            foreach (ListViewItem item in list.Items)
            {
                item.Selected = item.Tag == wanted;
                if (item.Selected)
                    item.EnsureVisible();
            }
            filling = false;
            ShowSelected();
        }

        void SelectAlike()
        {
            var pairs = new HashSet<string>(Selected.Select(c => c.PartPair), StringComparer.OrdinalIgnoreCase);
            filling = true;
            foreach (ListViewItem item in list.Items)
                item.Selected = pairs.Contains(((Coupling)item.Tag).PartPair);
            filling = false;
            ShowSelected();
            list.Focus();
        }

        bool Assign()
        {
            ContactType type = form.Entered();
            string problem = type.Problem();
            if (problem == "")
                return Set(type);
            Say(problem);
            return false;
        }

        bool Set(ContactType type)
        {
            var contacts = Selected.Where(c => c.Contact).ToList();
            if (contacts.Count == 0)
                return false;
            string problem = plan.Set(contacts, type, model.Couplings);
            form.Fill(type);
            Mark();
            Changed();
            Say(contacts.Count + "곳" + (type == null ? "의 지정을 해제" : "에 " + type.Name + (type.Name.EndsWith("ing") || type.Name == ContactType.Unmodelled ? "을" : "를") + " 지정") + "했습니다. " +
                (problem != "" ? problem : "[SIM에 반영]을 누르면 NX의 SIM에 들어갑니다. 여러 곳을 지정한 뒤 한 번에 반영해도 됩니다."));
            return true;
        }

        public void Say(string text) { status.Text = text; }

        /// <summary>NX changes the SIM.</summary>
        public void SetBusy(bool on)
        {
            list.Enabled = apply.Enabled = !on;
            form.Enabled = assign.Enabled = clear.Enabled = alike.Enabled = false;
            if (!on)
                ShowSelected();
        }
    }
}
