using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Windows.Forms;

[assembly: AssemblyTitle("Assembly Idealizer")]
[assembly: AssemblyProduct("Assembly Idealizer")]
[assembly: AssemblyVersion("1.20.0.0")]

namespace AssyIdealizer
{
    static class Program
    {
        public static readonly string Version = typeof(Program).Assembly.GetName().Version.ToString(3);

        [STAThread]
        static int Main(string[] args)
        {
            if (args.Length > 0 && args[0] == "--run")
                return RunConsole(args);
            if (args.Length > 0 && args[0] == "--materials")
                return RunMaterials(args);
            if (args.Length > 0 && args[0] == "--heat")
                return RunHeat(args);
            if (args.Length > 1 && args[0] == "--test-save")
                return RunSaveTest(args);
            if (args.Length > 0 && args[0] == "--contacts")
                return RunContacts(args);
            try
            {
                ShowWindow(args.Length > 0 ? args[0] : null);
            }
            catch (Exception ex)
            {
                // Without this the program would just not open.
                MessageBox.Show(ex.ToString(), "조립품 일괄 이상화 오류", MessageBoxButtons.OK, MessageBoxIcon.Error);
                return 1;
            }
            return 0;
        }

        static void ShowWindow(string file)
        {
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            // Dropping an assembly on the EXE icon passes its path as the only argument.
            Application.Run(new MainWindow(file));
        }

        // --run <assembly.prt> [--out dir] [--nx run_journal.exe] [--hole mm] [--blend mm]
        //                      [--engraving mm] [--step mm] [--with-fasteners] [--exclude names]
        //                      [--no-fem] [--no-afm] [--no-coupling] [--element mm] [--workers 1-8]
        static int RunConsole(string[] args)
        {
            try
            {
                if (args.Length < 2)
                    throw new Exception("--run 뒤에 조립품 PRT를 지정하세요.");
                var settings = new Settings();
                string output = null;
                bool live = false; // prints what the 3D window would show
                for (int i = 2; i < args.Length; i++)
                {
                    string option = args[i];
                    if (option == "--with-fasteners")
                    {
                        settings.ExcludeRules.RemoveAll(r => r.Fastener);
                        continue;
                    }
                    if (option == "--live")
                    {
                        live = true;
                        continue;
                    }
                    if (option == "--no-coupling")
                    {
                        settings.MakeCoupling = false;
                        continue;
                    }
                    if (option == "--no-fem" || option == "--no-afm")
                    {
                        settings.MakeAfm = false;
                        if (option == "--no-fem")
                            settings.MakeFem = false;
                        continue;
                    }
                    if (++i >= args.Length)
                        throw new Exception(option + " 값이 없습니다.");
                    switch (option)
                    {
                        case "--exclude": 
                            // Instead of the connector rules.
                            settings.ExcludeRules.RemoveAll(r => !r.Fastener);
                            settings.ExcludeRules.AddRange(ExcludeRule.Own(args[i]));
                            break;
                        case "--out": output = args[i]; break;
                        case "--nx": settings.Runner = Path.GetFullPath(args[i]); break;
                        case "--hole": settings.Hole = Number(args[i]); break;
                        case "--blend": settings.Blend = Number(args[i]); break;
                        case "--engraving": settings.Engraving = Number(args[i]); break;
                        case "--step": settings.Step = Number(args[i]); break;
                        case "--workers": settings.Workers = (int)Number(args[i]); break;
                        case "--element": settings.ElementSize = Number(args[i]); break;
                        default: throw new Exception("지원하지 않는 옵션 " + option);
                    }
                }
                if (settings.Runner == "")
                    settings.Runner = Engine.FindRunner();
                var engine = new Engine();
                if (live)
                {
                    string last = "";
                    engine.Update = p => { string now = p.overall + "\t" + p.stage; if (now != last) Console.WriteLine("STAGE\t" + (last = now)); };
                }
                if (live)
                    engine.Live = e => Console.WriteLine("LIVE\t" + e.Kind + "\t" + e.Part + "\t" + e.Text + "\t" + (e.Shape != null ? e.Shape.Triangles : e.Places != null ? e.Places.Count : 0));
                engine.Run(args[1], output, settings);
                foreach (var part in engine.Parts)
                    Console.WriteLine(part.Status + "\t" + part.Source + "\t" + part.Output + "\t" + part.Fem + "\t" + part.FemInfo + part.FemError + "\t" + part.Detail);
                Console.WriteLine(engine.Result.message);
                if (engine.HoleInfo != "")
                    Console.WriteLine("홀\t" + engine.HoleInfo);
                if (engine.WorkerInfo != "")
                    Console.WriteLine("NX\t" + engine.WorkerInfo);
                Console.WriteLine("시간\t" + engine.Times.Short());
                if (engine.Doubtful != "")
                    Console.WriteLine("확인\t" + engine.Doubtful);
                if (engine.Afm != "")
                    Console.WriteLine("AFM\t" + engine.Afm + "\t" + engine.AfmInfo);
                if (engine.Sim != "")
                    Console.WriteLine("SIM\t" + engine.Sim + "\t" + engine.SimInfo);
                if (engine.FemError + engine.AfmError + engine.SimError != "")
                    Console.WriteLine("오류\t" + engine.FemError + engine.AfmError + engine.SimError);
                string status = engine.Result.status;
                return (status == "ok" || status == "unchanged") && !engine.FollowUpProblem ? 0 : status == "error" ? 1 : 2;
            }
            catch (Exception ex)
            {
                Console.Error.WriteLine(ex.Message);
                return 1;
            }
        }

        // --materials <result folder> [--nx run_journal.exe] <FEM name>=<material>:<kg/m3>:<J/kgK>:<W/mK> ...
        static int RunMaterials(string[] args)
        {
            try
            {
                string runner = Engine.FindRunner();
                var jobs = new List<MaterialJob>();
                for (int i = 2; i < args.Length; i++)
                {
                    if (args[i] == "--nx")
                    {
                        runner = Path.GetFullPath(args[++i]);
                        continue;
                    }
                    string[] pair = args[i].Split('='), v = pair[1].Split(':');
                    jobs.Add(new MaterialJob { Fem = Path.Combine(Path.GetFullPath(args[1]), pair[0]),
                                               Material = new Material { Name = v[0], Density = Number(v[1]), Heat = Number(v[2]), Conductivity = Number(v[3]) } });
                }
                new Engine().ApplyMaterials(jobs, runner);
                foreach (var job in jobs)
                    Console.WriteLine((job.Applied ? "입력됨" : "실패") + "\t" + job.Fem + "\t" + job.Material.Name + "\t" + job.Error);
                return jobs.All(j => j.Applied) ? 0 : 2;
            }
            catch (Exception ex)
            {
                Console.Error.WriteLine(ex.Message);
                return 1;
            }
        }

        // --heat <result folder> [--nx run_journal.exe]   uses heat_loads.json of that folder
        static int RunHeat(string[] args)
        {
            try
            {
                string folder = args[1], runner = args.Length > 3 && args[2] == "--nx" ? Path.GetFullPath(args[3]) : Engine.FindRunner();
                Console.WriteLine(new Engine().ApplyHeat(folder, HeatPlan.Read(Path.Combine(folder, HeatPlan.FileName)), runner));
                return 0;
            }
            catch (Exception ex)
            {
                Console.Error.WriteLine(ex.Message);
                return 1;
            }
        }

        // --test-save <result folder> [--nx run_journal.exe]
        static int RunSaveTest(string[] args)
        {
            try
            {
                Console.WriteLine(new Engine().TestSave(args[1], args.Length > 3 && args[2] == "--nx" ? Path.GetFullPath(args[3]) : Engine.FindRunner()));
                return 0;
            }
            catch (Exception ex)
            {
                Console.Error.WriteLine(ex.Message);
                return 1;
            }
        }

        // --contacts <result folder> [--nx run_journal.exe] "<part>|<part>::<kind>::<key>=<value>,..." ...   nothing after the parts = removes the coupling
        static int RunContacts(string[] args)
        {
            try
            {
                string runner = Engine.FindRunner();
                var all = AfmModel.Read(args[1]).Couplings.Where(c => c.Contact).ToList();
                var jobs = new Dictionary<Coupling, ContactType>();
                for (int i = 2; i < args.Length; i++)
                {
                    if (args[i] == "--nx")
                    {
                        runner = Path.GetFullPath(args[++i]);
                        continue;
                    }
                    string[] v = args[i].Split(new[] { "::" }, StringSplitOptions.None);
                    string pair = String.Join("|", v[0].Split('|').OrderBy(n => n, StringComparer.OrdinalIgnoreCase));
                    var found = all.Where(c => c.PartPair.Equals(pair, StringComparison.OrdinalIgnoreCase)).ToList();
                    if (found.Count == 0)
                        throw new Exception("볼트 없이 맞닿거나 마주 보는 부품이 아닙니다. " + pair);
                    var type = v.Length == 1 ? null : new ContactType { Name = v[1], Values = ContactType.Fields(v[1]).Where(f => f.Default != null).ToDictionary(f => f.Key, f => f.Default.Value) };
                    foreach (string value in v.Skip(2).Where(t => t != "").SelectMany(t => t.Split(',')))
                        type.Values[value.Split('=')[0]] = Number(value.Split('=')[1]);
                    foreach (Coupling c in found)
                        jobs[c] = type;
                }
                Console.WriteLine(new Engine().ApplyContacts(args[1], jobs, runner));
                return 0;
            }
            catch (Exception ex)
            {
                Console.Error.WriteLine(ex.Message);
                return 1;
            }
        }

        static double Number(string text)
        {
            return Double.Parse(text, CultureInfo.InvariantCulture);
        }
    }
}
