using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;

namespace AssyIdealizer
{
    /// <summary>A material category. SI units. A value that is not entered yet stays null and is never guessed.</summary>
    public class Material
    {
        public const string Pad = "Thermal pad";
        public string Name { get; set; }
        public double? Density { get; set; }
        public double? Heat { get; set; }
        public double? Conductivity { get; set; }

        public static List<Material> Defaults()
        {
            return new List<Material> {
                new Material { Name = "PCB" },
                new Material { Name = "General_EEE" },
                // AL6061-T6, the same values as module/open_box/source/PanelDesk.cs.
                new Material { Name = "Aluminium", Density = 2700, Heat = 896, Conductivity = 167 },
                new Material { Name = Pad }
            };
        }

        public string Problem()
        {
            if (String.IsNullOrWhiteSpace(Name) || Name.IndexOfAny("\t\r\n\"|=:".ToCharArray()) >= 0)
                return "재료 이름을 확인하세요.";
            foreach (double? value in new[] { Density, Heat, Conductivity })
                if (value == null || !(value > 0) || Double.IsInfinity(value.Value))
                    return Name + "의 밀도, 비열, 열전도율을 0보다 크게 입력하세요.";
            return "";
        }

        public string Values
        {
            get
            {
                return String.Join("\t", new[] { Name, Text(Density), Text(Heat), Text(Conductivity) });
            }
        }

        static string Text(double? value)
        {
            return value == null ? "" : value.Value.ToString("R", CultureInfo.InvariantCulture);
        }
    }

    public class MaterialJob
    {
        public string Fem, Error = "";
        public Material Material;
        public bool Applied;
    }

    public partial class Engine
    {
        /// <summary>Writes the material into each FEM file. A FEM that fails is restored from its backup.</summary>
        public void ApplyMaterials(IList<MaterialJob> jobs, string runner)
        {
            if (jobs.Count == 0)
                throw new Exception("재료를 지정한 FEM이 없습니다.");
            string problem = jobs.Select(j => j.Material.Problem()).FirstOrDefault(p => p != "");
            if (problem != null)
                throw new Exception(problem);
            if (!IsRunner(runner))
                throw new Exception("NX의 run_journal.exe를 찾지 못했습니다.");
            foreach (MaterialJob job in jobs)
                if (!File.Exists(job.Fem))
                    throw new Exception("FEM 파일이 없습니다. " + job.Fem);
            NewRun();
            string[] backups = jobs.Select((j, i) => At("before_" + (i + 1).ToString("0000") + ".fem")).ToArray();
            for (int i = 0; i < jobs.Count; i++)
                File.Copy(jobs[i].Fem, backups[i]);
            try
            {
                var setup = new[] { "0" }.Concat(jobs.Select(j => Path.GetDirectoryName(Path.GetFullPath(j.Fem)))).ToArray();
                RunBatch("material", "재료 입력", runner, setup, jobs.Select(j => j.Fem + "\t" + j.Material.Values).ToArray(), (index, c) => {
                    jobs[index].Applied = c[1] == "OK";
                    jobs[index].Error = jobs[index].Applied ? "" : c[5];
                });
            }
            finally
            {
                for (int i = 0; i < jobs.Count; i++)
                    if (!jobs[i].Applied && !SameContent(backups[i], jobs[i].Fem))
                        File.Copy(backups[i], jobs[i].Fem, true);
            }
        }
    }
}
