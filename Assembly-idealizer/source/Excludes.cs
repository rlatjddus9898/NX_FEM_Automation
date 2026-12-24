using System;
using System.Collections.Generic;
using System.Drawing;
using System.Linq;
using System.Text.RegularExpressions;
using System.Windows.Forms;

namespace AssyIdealizer
{
    /// <summary>One line of the exclusion list. Matching parts get no *_i.prt and no FEM.</summary>
    public class ExcludeRule
    {
        /// <summary>Texts to find in the file name, separated by commas. # is a digit and [con] a word of its own, see Idealize.py.</summary>
        public string Words { get; set; }
        public string Label { get; set; }
        public string Note { get; set; }
        public bool Fastener { get; set; }
        public bool On { get; set; }

        const string Added = "직접 추가", Skipped = "실행 중에 건너뛴 부품. 이름이 똑같을 때만";
        public bool CanRemove { get { return Note == Added || Note == Skipped; } }

        /// <summary>One part by its whole name. A comma would split the words, see Idealize.py.</summary>
        public static ExcludeRule Exact(string name)
        {
            return new ExcludeRule { Label = name, Words = "=" + name.Replace(',', '?'), Note = Skipped, On = true };
        }

        /// <summary>성연 wants all of these left out by default.</summary>
        public static List<ExcludeRule> Defaults()
        {
            return new List<ExcludeRule> {
                // The first four are DEFAULT_EXCLUDE of NX_Assy_37.py plus shcs.
                new ExcludeRule { Label = "M3 ~ M12", Words = "m3, m4, m5, m6, m7, m8, m9, m10, m11, m12", Note = "나사 크기. bolt_M4x10", Fastener = true, On = true },
                new ExcludeRule { Label = "Washer", Words = "washer", Note = "와셔", Fastener = true, On = true },
                new ExcludeRule { Label = "SHCS, HSCS", Words = "shcs, hscs", Note = "육각 홈 볼트. NAS1351_SHCS", Fastener = true, On = true },
                new ExcludeRule { Label = "Insert, 인서트", Words = "insert, 인서트", Note = "나사 인서트", Fastener = true, On = true },
                new ExcludeRule { Label = "Connector, 커넥터", Words = "connector, 커넥터", Note = "커넥터 제품", On = true },
                new ExcludeRule { Label = "CON, CONN", Words = "[con], [conn]", Note = "커넥터 약자. CON1, J_CON_2 (Converter는 남김)", On = true },
                new ExcludeRule { Label = "VRRAM", Words = "vrram", Note = "VRRAM 소자", On = true },
                new ExcludeRule { Label = "V####", Words = "V####", Note = "V + 숫자 4자리. V3004, V4501-125", On = true },
                new ExcludeRule { Label = "M####", Words = "M####", Note = "M + 숫자 4자리로 시작. M4104", On = true }
            };
        }

        /// <summary>Adds what 1.13.0 brought to the list of an older version.</summary>
        public static void Update(List<ExcludeRule> rules)
        {
            // Typed by hand it also left out converters.
            rules.RemoveAll(r => r.Note == Added && Regex.IsMatch(r.Words.Trim(), "^conn?$", RegexOptions.IgnoreCase));
            foreach (ExcludeRule rule in Defaults().Where(r => (r.Label == "CON, CONN" || r.Label == "VRRAM") && !rules.Any(old => old.Label == r.Label && !old.CanRemove)).ToList())
            {
                rules.RemoveAll(r => r.Note == Added && r.Words.Trim().Equals(rule.Words, StringComparison.OrdinalIgnoreCase));
                int at = rules.FindIndex(r => r.Label == "V####");
                rules.Insert(at < 0 ? rules.Count : at, rule);
            }
        }

        public static IEnumerable<ExcludeRule> Own(string names)
        {
            return Split(names).Select(w => new ExcludeRule { Label = w, Words = w, Note = Added, On = true });
        }

        public static IEnumerable<string> Split(string words)
        {
            return (words ?? "").Split(',').Select(w => w.Trim()).Where(w => w != "").Distinct(StringComparer.OrdinalIgnoreCase);
        }

        /// <summary>The words for exclude_text of the journal.</summary>
        public IEnumerable<string> Forms()
        {
            foreach (string word in Split(Words))
            {
                // V2004 is also written V 2004, V-2004 and V_2004. The journal reads M4 as a screw size.
                Match number = Regex.Match(word, @"^([A-Za-z]+)[ _-]?(\d+)$");
                if (!number.Success || Regex.IsMatch(word, @"^[mM]\d+$"))
                    yield return word;
                else
                    foreach (string between in new[] { "", " ", "-", "_" })
                        yield return number.Groups[1].Value + between + number.Groups[2].Value;
            }
        }
    }

    /// <summary>Chooses which names are left out of the idealization and the FEMs.</summary>
    class ExcludeWindow : Form
    {
        static readonly Color Muted = Color.FromArgb(94, 110, 128);
        readonly ListView list;
        readonly TextBox name;
        readonly Button add, remove;

        public ExcludeWindow(IEnumerable<ExcludeRule> rules)
        {
            Text = "제외 목록";
            Font = new Font("Malgun Gothic", 9f);
            AutoScaleMode = AutoScaleMode.Dpi;
            AutoScaleDimensions = new SizeF(96, 96);
            ClientSize = new Size(520, 430);
            FormBorderStyle = FormBorderStyle.FixedDialog;
            MaximizeBox = MinimizeBox = ShowInTaskbar = false;
            StartPosition = FormStartPosition.CenterParent;
            BackColor = Color.White;

            Add(new Label { Text = "체크한 이름의 부품은 _i.prt와 FEM을 만들지 않습니다. 하위 부품도 함께 제외합니다.", Bounds = new Rectangle(16, 14, 488, 20) });
            list = Add(new ListView { Bounds = new Rectangle(16, 40, 488, 250), View = View.Details, CheckBoxes = true, FullRowSelect = true,
                                      HideSelection = false, MultiSelect = false, HeaderStyle = ColumnHeaderStyle.Nonclickable });
            list.Columns.Add("제외할 이름", 170);
            list.Columns.Add("설명", 290);
            foreach (ExcludeRule rule in rules)
                Show(rule);
            Add(new Label { Text = "이름 추가", Bounds = new Rectangle(16, 307, 66, 20) });
            name = Add(new TextBox { Bounds = new Rectangle(84, 303, 232, 26) });
            add = AddButton("추가", 324, 86);
            remove = AddButton("삭제", 416, 88);
            add.Click += (o, e) => AddNames();
            remove.Click += (o, e) => list.SelectedItems[0].Remove();
            list.SelectedIndexChanged += (o, e) => RefreshState();
            name.TextChanged += (o, e) => RefreshState();
            // Enter in the box adds the name instead of closing the window.
            name.Enter += (o, e) => AcceptButton = add;
            Add(new Label { Text = "이름에 있으면 제외합니다. #은 숫자 한 자리, [CON]은 독립된 단어입니다.\n삭제는 직접 추가하거나 건너뛴 이름만 됩니다. 기본 항목은 체크를 끄세요.",
                            Bounds = new Rectangle(16, 336, 488, 40), ForeColor = Muted });
            var ok = Add(new Button { Text = "확인", Bounds = new Rectangle(308, 386, 94, 30), DialogResult = DialogResult.OK });
            CancelButton = Add(new Button { Text = "취소", Bounds = new Rectangle(410, 386, 94, 30), DialogResult = DialogResult.Cancel });
            name.Leave += (o, e) => AcceptButton = ok;
            AcceptButton = ok;
            // A name typed without pressing the button is meant too.
            ok.Click += (o, e) => AddNames();
            RefreshState();
        }

        public List<ExcludeRule> Rules
        {
            get
            {
                return list.Items.Cast<ListViewItem>().Select(item => {
                    var rule = (ExcludeRule)item.Tag;
                    return new ExcludeRule { Label = rule.Label, Words = rule.Words, Note = rule.Note, Fastener = rule.Fastener, On = item.Checked };
                }).ToList();
            }
        }

        T Add<T>(T control) where T : Control
        {
            Controls.Add(control);
            return control;
        }

        Button AddButton(string text, int x, int width)
        {
            return Add(new Button { Text = text, Bounds = new Rectangle(x, 301, width, 30) });
        }

        void Show(ExcludeRule rule)
        {
            list.Items.Add(new ListViewItem(new[] { rule.Label, rule.Note }) { Tag = rule, Checked = rule.On });
        }

        void AddNames()
        {
            foreach (ExcludeRule rule in ExcludeRule.Own(name.Text))
            {
                ListViewItem known = list.Items.Cast<ListViewItem>().FirstOrDefault(i => ExcludeRule.Split(((ExcludeRule)i.Tag).Words).Select(w => w.Trim('[', ']')).Contains(rule.Words.Trim('[', ']'), StringComparer.OrdinalIgnoreCase));
                if (known != null)
                    known.Checked = true;
                else
                    Show(rule);
            }
            name.Text = "";
        }

        void RefreshState()
        {
            add.Enabled = name.Text.Trim() != "";
            remove.Enabled = list.SelectedItems.Count > 0 && ((ExcludeRule)list.SelectedItems[0].Tag).CanRemove;
        }
    }
}
