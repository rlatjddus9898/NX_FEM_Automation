"""Run the CAD approval and FEM transaction with an in-memory NX session."""
import importlib.util
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import Mock

SOURCE = Path(__file__).resolve().parents[1] / 'source' / 'NX_Module.py'


class Parts(list):
    def SetDisplay(self, doc, *args):
        if doc is not None and doc not in self:
            self.append(doc)
        self.Work = self.Display = self.BaseWork = self.BaseDisplay = doc


class Workflow(unittest.TestCase):
    def setUp(self):
        spec = importlib.util.spec_from_file_location('module_workflow', SOURCE)
        nx = self.nx = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(nx)
        no = NS(FalseValue=False)
        units = NS(Millimeters=1, Inches=2)
        nx.NXOpen = NS(Part=NS(Units=units),
                       BasePart=NS(Units=units, SaveComponents=no, CloseAfterSave=no,
                                   CloseWholeTree=no, CloseModified=NS(CloseModified=0)),
                       CAE=NS(FemPart=NS(UseBodiesOption=NS(SelectedBodies='selected')),
                              FemCreationOptions=NS(UseBodiesOption=NS(SelectedBodies='new selected')),
                              BaseFemPart=NS(AxisymAbstractionType=NS(NoneValue='none'))))

        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.source = Path(folder.name) / 'A' / 'A_ASSY.prt'
        self.source.parent.mkdir()
        self.source.write_bytes(b'master')
        _, ip, fem = nx.filenames(str(self.source))
        self.ipath, self.final = Path(ip), Path(fem)
        self.parts = Parts()
        self.session = NS(Parts=self.parts)
        self.parts.NewDisplay = Mock(side_effect=AssertionError('cannot use an unlinked PRT'))
        self.parts.OpenDisplay = Mock(side_effect=self.reopen_dummy)
        self.parts.NewBaseDisplay = Mock(side_effect=self.create_fem)
        self.parts.OpenBaseDisplay = Mock(side_effect=self.reopen)
        self.save_as = Mock(side_effect=self.linked_save)
        self.on_dummy_save = lambda: None
        self.master = self.document(1, str(self.source))
        self.original = NS(Tag=10, IsSolidBody=True, Name='BOX')
        self.master.Bodies = [self.original]
        self.parts.SetDisplay(self.master)
        self.uf = NS(Sf=NS(CreateFem=Mock(side_effect=self.create_idealized),
                           IsIdealizedPart=Mock(side_effect=lambda tag: tag in (2, 4)),
                           IdealizedPartAskMasterPart=Mock(return_value=self.master.Tag),
                           IsFem=lambda tag: tag in (3, 5)))

        # One solid box and an integral foot. Exercise the actual shared-node planner.
        axes = [(1, 0, 0), (0, 1, 0), (0, 0, 1)]
        self.grid = nx.grid_from_blocks(axes, [
            ('BOX', (0,0,0), (8,8,6)),
            ('FOOT', (-2,2,0), (0,6,2))])
        self.grid.gauges = (1.,0.)
        self.blocks = [NS(Tag=100+i, IsSolidBody=True, IsOccurrence=False, Name=name)
                       for i,(name,p,q) in enumerate(nx._split_paths(self.grid))]
        self.viewer = Mock(meta={})
        self.viewer.choose.side_effect = lambda rows, job, resume: None if resume else rows[0]
        self.viewer.approve.return_value = True
        self.report = nx.ModuleLog('', str(self.source))
        self.report.viewer = self.viewer
        nx.open_design = self.open_design
        nx.NXOpen.LoadOptions = NS(LoadMethod=NS(SearchDirectories='search'),
                                   LoadComponents=NS(All='all'), LoadOption=NS(FullyLoad='full'))
        load = self.parts.LoadOptions = NS(AllowSubstitution=True, AbortOnFailure=True,
                                          ComponentLoadMethod='saved', ComponentsToLoad='last',
                                          PartLoadOption='partial', folders=([], []))
        load.GetSearchDirectories = lambda: load.folders
        load.SetSearchDirectories = lambda paths, flags: setattr(load, 'folders', (paths, flags))
        nx.Runner = Mock()
        nx.Runner.return_value.rebuild.return_value = self.grid, 'Box + Foot'
        nx.replace_box = Mock(side_effect=self.rebuild)
        nx.read_box = Mock(return_value=self.grid)
        self.native_new=nx._space_new
        nx._space_new = lambda session,path,u,report: session.Parts.NewBaseDisplay(path,u)
        def generated(fem,plan,report):
            plan.update(actual=(len(plan['elements']),len(plan['points']),len(plan['foot_edges'])),mates=3)
        nx.write_mesh = Mock(side_effect=generated)
        nx.verify_mesh = Mock()
        self.revert_on_reopen = self.revert_on_save = False

    def linked_save(self, *args):
        # Simulate a master rewrite when SaveAs or SaveComponents=True is used.
        self.source.write_bytes(b'ASSY rewritten by linked save')

    def document(self, tag, path):
        part = NS(Tag=tag, FullPath=path, PartUnits=1, IsFullyLoaded=True,
                  ComponentAssembly=NS(RootComponent=None), Bodies=[])

        def save(components, close_after):
            if components:
                self.linked_save()
            self.assertEqual((components, close_after), (False, False))
            self.assertIn(tag, (2, 3))
            if tag == 2:
                self.on_dummy_save()
            elif self.revert_on_save:
                part.selected = [self.original]
            Path(part.FullPath).write_bytes(b'cad' if tag == 2 else b'fem')

        def close(*args):
            self.parts.remove(part)
            if self.parts.Work is part:
                self.parts.SetDisplay(self.master)

        part.SaveAs, part.Save, part.Close = self.save_as, Mock(side_effect=save), Mock(side_effect=close)
        return part

    def open_design(self, session, path, report):
        self.assertEqual(Path(path), self.source)
        self.parts.SetDisplay(self.master)
        return self.master

    def attach_master(self, ip):
        ref = NS(Tag=ip.Tag + 1000, Prototype=self.master, IsSuppressed=False,
                 FullPath=self.master.FullPath, Blank=Mock(), GetChildren=lambda: [])
        ip.ComponentAssembly.RootComponent = NS(GetChildren=lambda: [ref])
        return ref

    def create_idealized(self, path, tag, target, auto, count, tags, *args):
        self.assertEqual(args[:2],('NX SPACE SYSTEMS THERMAL','Thermal'))
        self.assertEqual((tag, Path(target), auto, count, list(tags)),
                         (self.master.Tag, self.ipath, False, 1, [10]))
        self.assertEqual(Path(path).parent, self.source.parent)
        self.assertEqual(Path(path).suffix, '.fem')
        self.assertNotEqual(Path(path), self.final)
        self.assertFalse(self.ipath.exists())
        self.ip = self.draft = self.document(2, target)
        self.reference = self.attach_master(self.ip)
        self.parts.append(self.ip)
        self.seed = self.document(5, path)
        self.seed.IdealizedPart = self.ip
        self.seed.AssociatedCadPart = self.master
        self.parts.SetDisplay(self.seed)
        return self.seed.Tag

    def reopen_dummy(self, path):
        self.assertEqual(Path(path), self.ipath)
        self.assertEqual(self.ipath.read_bytes(), b'cad')
        self.assertNotIn(self.draft, self.parts)
        # Reopening can assign new tags. Only these solids may reach the FEM.
        self.ip = self.document(4, path)
        self.attach_master(self.ip)
        self.blocks = [NS(Tag=200+i, Name=body.Name, IsOccurrence=False,
                          IsSolidBody=True, OwningPart=self.ip)
                       for i, body in enumerate(self.draft.Bodies)]
        self.ip.Bodies = self.blocks
        self.parts.SetDisplay(self.ip)
        return self.ip, None

    def create_fem(self, path, units):
        self.viewer.approve.assert_called()
        self.assertEqual((Path(path), units), (self.final, 1))
        self.assertFalse(self.final.exists())
        self.assertIn(self.ip, self.parts)
        self.assertEqual(self.ip.Tag, 4)
        fem = self.fem = self.document(3, path)
        opts = Mock()
        fem.NewFemCreationOptions = lambda: opts
        fem.NewFemSynchronizeOptions = lambda: NS(Dispose=Mock())

        def finalize(options):
            self.assertIs(options, opts)
            opts.SetAutoGenIdeal.assert_called_once_with(False)
            opts.SetCadData.assert_called_once_with(self.ip, '')
            opts.SetSolverOptions.assert_called_once_with('NX SPACE SYSTEMS THERMAL', 'Thermal', 'none')
            selection = opts.SetGeometryOptions.call_args.args
            self.assertEqual(selection[0], 'new selected')
            self.assertEqual(list(selection[1]), self.blocks)
            fem.selected = list(selection[1])
            fem.AssociatedCadPart = self.ip
            fem.FullPathForAssociatedCadPart = self.ip.FullPath
            fem.IdealizedPart = None

        fem.FinalizeCreation = Mock(side_effect=finalize)
        fem.SetGeometryData = Mock(side_effect=self.sync)
        fem.GetGeometryData = Mock(side_effect=lambda: ('selected', fem.selected, None))
        fem.BaseFEModel = NS(UpdateFemodel=Mock())
        self.parts.SetDisplay(fem)
        return fem

    def rebuild(self, session, part, old, grid, model, report):
        self.assertIs(part, self.ip)
        self.assertIs(grid, self.grid)
        self.assertEqual((list(old), part.Bodies), ([], []))
        self.assertIs(part.ComponentAssembly.RootComponent.GetChildren()[0].Prototype, self.master)
        self.assertNotIn(self.seed, self.parts)
        self.seed.Save.assert_not_called()
        # Real NX creates fresh local solids, never copies of the occurrences.
        self.blocks = [NS(Tag=100+i, Name=body.Name, IsOccurrence=False,
                          IsSolidBody=True, OwningPart=part)
                       for i, body in enumerate(self.blocks)]
        part.Bodies = self.blocks
        return self.blocks

    def sync(self, mode, bodies, options):
        self.viewer.approve.assert_called()
        self.assertTrue(self.ipath.is_file())
        self.assertEqual((mode, list(bodies)), ('selected', self.blocks))
        self.fem.selected = list(bodies)

    def reopen(self, path):
        self.assertEqual(Path(path), self.final)
        self.assertEqual(self.final.read_bytes(), b'fem')
        self.assertNotIn(self.fem, self.parts)
        if self.revert_on_reopen:
            self.fem.selected = [self.original]
        self.parts.SetDisplay(self.fem)
        return self.fem, None

    def execute(self):
        return self.nx.run_module(self.session, self.uf, NS(), str(self.source), self.report)['state']

    def test_metric_filenew_for_seed_and_final(self):
        nx=self.nx
        nx._space_new=self.native_new
        nx.NXOpen.Part.Units=NS(Millimeters=object())
        nx._metric_template=lambda:str(self.source.parent/nx._METRIC)
        created=[]
        def new():
            builder=NS(Destroy=Mock())
            def commit():
                path=builder.NewFileName
                created.append(path)
                self.assertEqual(builder.TemplateFileName,nx._METRIC)
                self.assertEqual(builder.ApplicationName,'FemTemplate')
                self.assertFalse(builder.UseBlankTemplate)
                self.assertIs(builder.Units,nx.NXOpen.Part.Units.Millimeters)
                if Path(path)==self.final:
                    return self.create_fem(path,self.ip.PartUnits)
                self.create_idealized(path,1,str(self.ipath),False,1,[10],nx._SPACE,'Thermal')
                opts=Mock()
                self.seed.NewFemCreationOptions=lambda:opts
                self.seed.NewFemSynchronizeOptions=lambda:NS(Dispose=Mock())
                self.seed.GetSolverAndAnalysisType=lambda:(nx._SPACE,'Thermal')
                def finalize(opt):
                    opt.SetSolverOptions.assert_called_once_with(nx._SPACE,'Thermal','none')
                    opt.SetCadData.assert_called_once_with(self.master,str(self.ipath))
                self.seed.FinalizeCreation=finalize
                return self.seed
            builder.Commit=commit
            return builder
        self.parts.FileNew=new
        self.assertEqual(self.execute(),'ok')
        self.assertEqual(len(created),2)
        self.assertEqual(Path(created[1]),self.final)
        self.parts.NewBaseDisplay.assert_not_called()
        self.uf.Sf.CreateFem.assert_not_called()

    def test_only_rebuilt_solids_are_approved_and_meshed(self):
        self.assertEqual(self.execute(), 'ok')
        self.assertEqual(self.nx.Runner.call_args.args[3], [self.original])
        self.assertEqual(self.viewer.after.call_args.args[2], self.blocks)
        self.fem.SetGeometryData.assert_called_once()
        self.fem.FinalizeCreation.assert_called_once()
        self.reference.Blank.assert_called_once()
        self.assertIs(self.ip.ComponentAssembly.RootComponent.GetChildren()[0].Prototype, self.master)
        for method in (self.uf.Sf.IsIdealizedPart, self.uf.Sf.IdealizedPartAskMasterPart):
            calls = {call.args[0] for call in method.call_args_list}
            self.assertTrue({self.draft.Tag, self.ip.Tag} <= calls)
        self.assertIs(self.fem.AssociatedCadPart, self.ip)
        self.assertIs(self.viewer.after.call_args.args[0], self.ip)
        self.draft.Save.assert_called_once_with(False, False)
        self.fem.Save.assert_called_once_with(False, False)
        self.parts.OpenDisplay.assert_called_once_with(str(self.ipath))
        self.parts.OpenBaseDisplay.assert_called_once_with(str(self.final))
        self.master.Save.assert_not_called()
        self.save_as.assert_not_called()
        self.uf.Sf.CreateFem.assert_called_once()
        self.seed.Close.assert_called_once()
        self.seed.Save.assert_not_called()
        self.parts.NewDisplay.assert_not_called()
        self.nx.write_mesh.assert_called_once()
        plan = self.nx.write_mesh.call_args.args[1]
        self.assertEqual(plan['volume'], self.grid.volume())
        self.assertIn((-2, 2, 0), plan['points'])
        self.assertEqual(set(plan['thickness']), {1.,2.})
        self.assertAlmostEqual(plan['area'],2*(8*8+2*8*6)+8)
        owners = {}
        for region, quad in zip(plan['regions'], plan['elements']):
            self.assertEqual(len(quad), 4)
            for a, b in zip(quad, quad[1:]+quad[:1]):
                owners.setdefault(tuple(sorted((a,b))), []).append(region)
        roots={e for e,r in owners.items() if sorted(r)==['BOX','BOX','FOOT']}
        self.assertCountEqual(plan['foot_edges'],roots)
        pad_length=0.
        for i,j in roots:
            p,q=plan['points'][i],plan['points'][j]
            self.assertEqual((p[0],q[0],p[2],q[2]),(0.,0.,0.,0.))
            pad_length+=abs(p[1]-q[1])
        self.assertAlmostEqual(pad_length, 4.)
        self.assertTrue(any(call.args[-1] for call in self.nx.verify_mesh.call_args_list))
        self.assertEqual(self.final.read_bytes(), b'fem')
        self.assertEqual(self.source.read_bytes(), b'master')
        self.assertFalse(list(self.source.parent.glob('nxmod_*')))

    def test_reset_before_generation_does_not_start_a_cad_or_fem_job(self):
        self.viewer.choose.side_effect=self.nx.ResetRequested
        self.nx.choose_interactive=Mock(return_value=None)
        result=self.nx._run_inputs(self.session,self.uf,NS(),str(self.source),self.report)
        self.assertEqual(result['state'],'cancel')
        self.viewer.clear.assert_called_once()
        self.parts.NewBaseDisplay.assert_not_called()
        self.nx.Runner.assert_not_called()
        self.nx.write_mesh.assert_not_called()
        self.assertEqual(self.source.read_bytes(),b'master')
        self.assertFalse(self.ipath.exists())
        self.assertFalse(self.final.exists())

    def test_reset_at_approval_keeps_cad_and_stops_before_meshing(self):
        self.viewer.approve.side_effect=self.nx.ResetRequested
        self.nx.choose_interactive=Mock(return_value=None)
        result=self.nx._run_inputs(self.session,self.uf,NS(),str(self.source),self.report)
        self.assertEqual(result['state'],'cancel')
        self.assertNotIn('ip',result)
        self.viewer.clear.assert_called_once()
        self.parts.NewBaseDisplay.assert_not_called()
        self.nx.write_mesh.assert_not_called()
        self.assertEqual(self.source.read_bytes(),b'master')
        self.assertEqual(self.ipath.read_bytes(),b'cad')
        self.assertFalse(self.final.exists())
        self.assertFalse(list(self.source.parent.glob('nxmod_*')))

    def test_prt_only_then_fresh_build_from_master(self):
        self.viewer.approve.return_value = False
        self.assertEqual(self.execute(), 'cad')
        self.nx.write_mesh.assert_not_called()
        self.parts.NewBaseDisplay.assert_not_called()
        self.uf.Sf.CreateFem.assert_called_once()
        self.seed.Close.assert_called_once()
        self.seed.Save.assert_not_called()
        self.parts.NewDisplay.assert_not_called()
        self.assertFalse(self.final.exists())
        self.assertEqual(self.ipath.read_bytes(), b'cad')
        self.viewer.approve.reset_mock()
        self.viewer.approve.return_value = True
        self.assertEqual(self.execute(), 'ok')
        self.assertEqual(self.nx.Runner.call_count, 2)
        self.assertEqual(self.nx.replace_box.call_count, 2)
        self.assertFalse(self.viewer.meta['resume'])
        self.assertFalse(self.viewer.choose.call_args.args[-1])
        self.assertFalse(list(self.source.parent.glob('*.bak')))
        self.nx.write_mesh.assert_called_once()
        plan = self.nx.write_mesh.call_args.args[1]
        self.assertEqual({len(e) for e in plan['elements']}, {4})
        self.assertEqual(set(plan['regions']), {'BOX', 'FOOT'})
        self.assertTrue(plan['foot_edges'])
        self.assertEqual(self.fem.selected, self.blocks)
        self.assertEqual(self.ipath.read_bytes(), b'cad')
        self.assertEqual(self.source.read_bytes(), b'master')

    def test_old_ip_is_never_opened_even_if_invalid_or_empty(self):
        for content in (b'wrong format', b''):
            self.ipath.write_bytes(content)
            self.nx.open_design = Mock(side_effect=self.open_design)
            self.viewer.approve.return_value = False
            self.assertEqual(self.execute(), 'cad')
            self.nx.open_design.assert_called_once_with(self.session, str(self.source), self.report)
            self.assertEqual(self.ipath.read_bytes(), b'cad')
            self.assertFalse(self.final.exists())
            self.assertFalse(list(self.source.parent.glob('*.bak')))

    def test_legacy_same_stem_preserves_old_pair(self):
        legacy=self.ipath.with_suffix('.fem')
        old=self.ipath
        old.write_bytes(b'ip')
        legacy.write_bytes(b'legacy')
        self.ipath=old.with_name('A_ASSY_002_i.prt')
        self.final=old.with_name('A_ASSY_002_i_thermal.fem')
        self.assertEqual(self.execute(),'ok')
        self.assertEqual(legacy.read_bytes(),b'legacy')
        self.assertEqual(old.read_bytes(),b'ip')
        self.assertEqual(self.final.read_bytes(),b'fem')

    def test_panel_reserved_stems(self):
        prefix=self.final.with_suffix('')
        paths=[Path(str(prefix)+ext) for ext in ('.PRT','_002.FEM','_003.sim','_004.afm','_005.fem.incomplete')]
        for p in paths:
            p.write_bytes(b'keep')
        self.parts.append(self.document(456,str(self.source.parent.parent/'A_ASSY_i_thermal_006.prt')))
        self.final=Path(str(prefix)+'_007.fem')
        self.assertEqual(self.execute(),'ok')
        self.assertTrue(all(p.read_bytes()==b'keep' for p in paths))
        self.assertEqual(self.final.read_bytes(),b'fem')

    def test_collision_after_approval(self):
        first=self.final
        def approve(*args):
            first.write_bytes(b'another session')
            return True
        self.viewer.approve.side_effect=approve
        self.final=first.with_name(first.stem+'_002.fem')
        self.assertEqual(self.execute(),'ok')
        self.assertEqual(first.read_bytes(),b'another session')

    def test_native_basename_retry(self):
        attempts=[]
        def create(path,units):
            attempts.append(path)
            self.assertNotEqual(Path(path).stem,self.ipath.stem)
            if len(attempts)==1:
                raise RuntimeError('A part file with the same base name already exist')
            self.assertNotEqual(path,attempts[0])
            self.final=Path(path)
            return self.create_fem(path,units)
        self.parts.NewBaseDisplay.side_effect=create
        self.assertEqual(self.execute(),'ok')
        self.assertEqual(len(attempts),2)
        self.assertEqual(self.final.read_bytes(),b'fem')
        self.assertEqual(self.uf.Sf.CreateFem.call_count,1)

    def test_storage_fault_does_not_retry_as_name(self):
        self.parts.NewBaseDisplay.side_effect=RuntimeError('NX 906 invalid trailer')
        with self.assertRaisesRegex(RuntimeError,'906'):
            self.execute()
        self.parts.NewBaseDisplay.assert_called_once()

    def seed_pair(self):
        self.ipath.write_bytes(b'previous CAD')
        self.previous=self.final
        self.previous.write_bytes(b'previous FEM')
        self.final=self.previous.with_name('A_ASSY_i_thermal_002.fem')

    def test_replaces_pair_after_approval_and_preserves_old_pair(self):
        self.seed_pair()
        self.assertEqual(self.execute(), 'ok')
        self.assertEqual(self.ipath.read_bytes(), b'cad')
        self.assertEqual(self.final.read_bytes(), b'fem')
        saves = list(self.source.parent.glob('*.bak'))
        self.assertCountEqual([p.read_bytes() for p in saves], [b'previous CAD'])
        self.assertEqual(len({p.name.split('.', 2)[2] for p in saves}), 1)
        self.assertEqual(self.source.read_bytes(), b'master')
        self.assertFalse(list(self.source.parent.glob('nxmod_*')))
        self.final=self.previous.with_name('A_ASSY_i_thermal_003.fem')
        self.assertEqual(self.execute(), 'ok')
        self.assertEqual(len(list(self.source.parent.glob('*.bak'))), 2)
        self.assertEqual(self.previous.read_bytes(),b'previous FEM')
        self.assertEqual(self.final.read_bytes(),b'fem')
        self.assertEqual(self.nx.write_mesh.call_count, 2)

    def test_cad_only_never_changes_fem(self):
        self.seed_pair()
        self.viewer.approve.return_value = False
        self.assertEqual(self.execute(), 'cad')
        self.parts.NewBaseDisplay.assert_not_called()
        self.assertEqual(self.ipath.read_bytes(), b'cad')
        self.assertEqual(self.previous.read_bytes(), b'previous FEM')
        self.assertEqual([p.read_bytes() for p in self.source.parent.glob('*.bak')], [b'previous CAD'])
        self.assertTrue(any('이전 FEM' in w for w in self.report.warnings))

    def test_cancel_before_rebuild_keeps_prior_pair(self):
        self.seed_pair()
        self.viewer.choose.side_effect = self.nx.StopRequested
        with self.assertRaises(self.nx.StopRequested):
            self.execute()
        self.assert_pair_restored()

    def assert_pair_restored(self):
        self.assertEqual(self.source.read_bytes(), b'master')
        self.assertEqual(self.ipath.read_bytes(), b'previous CAD')
        self.assertEqual(self.previous.read_bytes(), b'previous FEM')
        self.assertEqual(self.report.saved_ip, '')
        self.assertFalse(list(self.source.parent.glob('*.bak')))
        self.assertFalse(list(self.source.parent.glob('nxmod_*')))

    def test_failed_geometry_restores_prior_pair(self):
        self.seed_pair()
        self.nx.replace_box.side_effect = RuntimeError('bad geometry')
        with self.assertRaisesRegex(RuntimeError, 'bad geometry'):
            self.execute()
        self.assert_pair_restored()

    def test_failed_readback_restores_prior_pair(self):
        self.seed_pair()
        self.nx.read_box.side_effect = [self.grid, RuntimeError('bad saved solid')]
        with self.assertRaisesRegex(RuntimeError, 'bad saved solid'):
            self.execute()
        self.assert_pair_restored()

    def test_another_writer_claims_path_before_native_creation(self):
        self.seed_pair()
        def collision(path, tag, target, *args):
            self.ipath.write_bytes(b'changed by other process')
            raise FileExistsError(target)
        self.uf.Sf.CreateFem.side_effect = collision
        with self.assertRaises(FileExistsError):
            self.execute()
        self.assertEqual(self.ipath.read_bytes(), b'changed by other process')
        self.assertEqual([p.read_bytes() for p in self.source.parent.glob('*.bak')], [b'previous CAD'])
        self.assertEqual(self.previous.read_bytes(), b'previous FEM')
        self.assertTrue(any('.bak' in w for w in self.report.warnings))

    def test_failed_native_save_restores_prior_pair_after_partial_write(self):
        self.seed_pair()
        def partial():
            self.ipath.write_bytes(b'partial')
            raise RuntimeError('partial IP')
        self.on_dummy_save = partial
        with self.assertRaisesRegex(RuntimeError, 'partial IP'):
            self.execute()
        self.assert_pair_restored()

    def test_source_mtime_only_during_save_still_succeeds(self):
        when = self.source.stat().st_mtime_ns + 2_000_000_000
        self.on_dummy_save = lambda: os.utime(self.source, ns=(when, when))
        self.assertEqual(self.execute(), 'ok')
        self.assertEqual(self.source.read_bytes(), b'master')
        self.assertEqual(self.ipath.read_bytes(), b'cad')
        self.assertEqual(self.final.read_bytes(), b'fem')

    def test_true_source_content_change_during_save_still_stops(self):
        self.seed_pair()
        self.on_dummy_save = lambda: self.source.write_bytes(b'edited')
        with self.assertRaises(RuntimeError) as error:
            self.execute()
        self.assertIn(self.source.name, str(error.exception))
        self.assertEqual(self.source.read_bytes(), b'edited')
        self.assertEqual(self.ipath.read_bytes(), b'previous CAD')
        self.assertEqual(self.previous.read_bytes(), b'previous FEM')
        self.viewer.approve.assert_not_called()
        self.parts.NewBaseDisplay.assert_not_called()

    def test_failed_final_fem_verification_restores_prior_pair(self):
        self.seed_pair()
        self.revert_on_save = True
        with self.assertRaisesRegex(RuntimeError, '동기화 대상'):
            self.execute()
        self.assert_pair_restored()

    def test_failed_reopen_verification_restores_prior_pair(self):
        self.seed_pair()
        self.revert_on_reopen = True
        with self.assertRaisesRegex(RuntimeError, '동기화 대상'):
            self.execute()
        self.assert_pair_restored()

    def test_uf_creates_file_before_native_save(self):
        self.seed_pair()
        def create(*args):
            tag = self.create_idealized(*args)
            self.ipath.write_bytes(b'NX-generated initial part')
            return tag
        self.uf.Sf.CreateFem.side_effect = create
        self.assertEqual(self.execute(), 'ok')
        self.assertEqual(self.ipath.read_bytes(), b'cad')
        self.save_as.assert_not_called()

    def test_finalize_creates_initial_fem_before_mesh_save(self):
        self.seed_pair()
        initialize = self.nx.from_approved
        def materialize(fem, ip, bodies):
            initialize(fem, ip, bodies)
            self.final.write_bytes(b'initial FEM')
        self.nx.from_approved = materialize
        self.assertEqual(self.execute(), 'ok')
        self.assertEqual(self.final.read_bytes(), b'fem')
        self.assertEqual(self.source.read_bytes(), b'master')
        self.save_as.assert_not_called()

    def test_master_occurrence_ignored_when_reopening_the_ip(self):
        def reopen(path):
            ip, status = self.reopen_dummy(path)
            master_solid = NS(Tag=999, IsOccurrence=True, IsSolidBody=True, OwningPart=self.master)
            ip.Bodies = list(ip.Bodies) + [master_solid]
            return ip, status
        self.parts.OpenDisplay.side_effect = reopen
        self.assertEqual(self.execute(), 'ok')
        self.assertNotIn(999, [b.Tag for b in self.fem.selected])
        self.assertEqual(len(self.fem.selected), len(self.blocks))

    def test_lost_master_link_on_reopen_blocks_fem_and_restores_pair(self):
        self.seed_pair()
        self.uf.Sf.IdealizedPartAskMasterPart.side_effect = lambda tag: 99 if tag == 4 else 1
        with self.assertRaises(RuntimeError):
            self.execute()
        self.parts.NewBaseDisplay.assert_not_called()
        self.viewer.approve.assert_not_called()
        self.assert_pair_restored()

    def test_wrong_direct_master_on_reopen_blocks_fem_and_restores_pair(self):
        self.seed_pair()
        def reopen(path):
            ip, status = self.reopen_dummy(path)
            ip.ComponentAssembly.RootComponent.GetChildren()[0].Prototype = NS(Tag=99, FullPath='wrong')
            return ip, status
        self.parts.OpenDisplay.side_effect = reopen
        with self.assertRaises(RuntimeError):
            self.execute()
        self.parts.NewBaseDisplay.assert_not_called()
        self.viewer.approve.assert_not_called()
        self.assert_pair_restored()

    def test_external_write_before_staging_is_not_overwritten(self):
        self.seed_pair()
        def select(rows, job, resume):
            self.ipath.write_bytes(b'user edit during selection')
            return rows[0]
        self.viewer.choose.side_effect = select
        with self.assertRaisesRegex(RuntimeError, '처리 중'):
            self.execute()
        self.assertEqual(self.ipath.read_bytes(), b'user edit during selection')
        self.assertEqual(self.previous.read_bytes(), b'previous FEM')

    def test_active_ip_or_actual_member_cannot_be_overwritten(self):
        self.seed_pair()
        opened = self.document(50, str(self.ipath))
        opened.IsModified = True
        self.parts.append(opened)
        with self.assertRaisesRegex(RuntimeError, '사용 중'):
            self.execute()
        self.assertIn(opened, self.parts)
        self.parts.remove(opened)
        self.report.input_paths.add(self.nx._native_path(str(self.ipath)))
        with self.assertRaisesRegex(RuntimeError, '참조 부품'):
            self.execute()
        self.assert_pair_restored()

    def test_link_to_original_is_not_an_output(self):
        os.link(self.source, self.ipath)
        with self.assertRaisesRegex(RuntimeError, '일반 결과 파일'):
            self.execute()
        self.assertTrue(os.path.samefile(self.source, self.ipath))
        self.assertEqual(self.source.read_bytes(), b'master')

    def test_reopened_fem_pointing_at_original_is_flagged(self):
        self.revert_on_reopen = True
        with self.assertRaisesRegex(RuntimeError, '동기화 대상'):
            self.execute()
        self.assertTrue(Path(self.nx._failed_fem(str(self.final))).is_file())
        self.assertEqual(self.ipath.read_bytes(), b'cad')
        self.assertFalse(list(self.source.parent.glob('nxmod_*')))

    def test_native_save_reverting_to_source_marks_output_as_failed(self):
        self.revert_on_save = True
        with self.assertRaisesRegex(RuntimeError, '동기화 대상'):
            self.execute()
        self.assertTrue(Path(self.nx._failed_fem(str(self.final))).is_file())
        self.revert_on_save = False
        self.final=self.final.with_name('A_ASSY_i_thermal_002.fem')
        self.assertEqual(self.execute(), 'ok')
        self.assertEqual(self.final.read_bytes(), b'fem')
        self.assertEqual(self.source.read_bytes(), b'master')


if __name__ == '__main__':
    unittest.main()
