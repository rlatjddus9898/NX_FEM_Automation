"""NX-shaped Thermal, polygon face, mating and native QUAD4 doubles."""
from pathlib import Path
import os
from types import SimpleNamespace as NS
import tempfile
import unittest
from unittest.mock import Mock,patch
from test_silhouette import nx,model,fake_body
from test_plan_outline import FLAT,PADS
from test_rough import rebuild


class Selection(list):
    Add=list.append
    Size=property(len)


class Mate:
    pass


class Thermal(unittest.TestCase):
    def setUp(self):
        self.report=nx.ModuleLog('','test.prt')
        self.grid,_=rebuild(FLAT+PADS,holes=[],solid=True)
        g=self.grid
        self.plan=plan=nx.plan_mesh(g,8.,None)
        self.faces={}
        self.tags={}
        self.edges={}
        self.boundaries={}
        self.reverse=Mock(side_effect=RuntimeError('NX 1105064 Tag is not of the correct type'))
        self.cad=[]
        self.bodies=[]
        m=model()
        for i,(name,p,q) in enumerate(nx._split_paths(g)):
            body=fake_body(m,[(p,q)],convert=g.world)
            body.Name=name
            self.cad.append(body)
            tags=[]
            for face in body.GetFaces():
                tag=face.Tag+20000
                tags.append(tag)
                self.faces[tag]=NS(Tag=tag,cad=face,GetUgfaces=self.reverse)
                self.boundaries[tag]=[]
                for e in face.GetEdges():
                    key=id(e)
                    self.edges[key]=tuple(nx.as_xyz(v) for v in e.GetVertices())
                    self.boundaries[tag].append(key)
            self.tags[i]=tags
            self.bodies.append(NS(Tag=i,IsSheetBody=False))
        sf=NS(BodyAskFaces=lambda tag:(len(self.tags[tag]),self.tags[tag]))
        sf.FaceAskEdges=lambda tag:(len(self.boundaries[tag]),self.boundaries[tag])
        sf.EdgeAskEndPoints=lambda tag:self.edges[tag]+((0,0,0),(0,0,0))
        plan.update(sf=sf,grid=g,bodies=self.cad,size=8.)
        cae=NS(MeshMate=Mate,MMCCreateBuilder=NS(Types=NS(AutoCreate='auto'),
               MeshMatingType=NS(GlueCoincident='glue'),FaceSearchType=NS(AllPairs='all')),
               ElementTypeBuilder=NS(ElementType=NS(QuadShell='quad'),ElementOrderType=NS(Linear=1)),
               ElementTypes=NS(Shape=NS(Quad='Quad')))
        api=NS(Part=NS(Units=NS(Millimeters=object())),BasePart=nx.NXOpen.BasePart,CAE=cae,TaggedObjectManager=NS(GetTaggedObject=self.faces.get))
        patcher=patch.object(nx,'NXOpen',api)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.mates=[]
        self.mmc=NS(AutoSelection=Selection(),DistTolerance=NS(),Destroy=Mock())
        def mate():
            self.mates.append(Mate())
            return self.mates,True
        self.mmc.CommitMmcsAndReturnStatus=Mock(side_effect=mate)
        controls=NS(CreateMmcCreateBuilder=lambda _:self.mmc,ToArray=lambda:self.mates)
        table=NS(GetPropertyCount=lambda:1,GetPropertyNameByIndex=lambda i:'element size',
                 SetBaseScalarWithDataPropertyValue=Mock(),GetBaseScalarWithDataPropertyValue=lambda k:(8.,'mm'))
        self.builder=b=NS(SelectionList=Selection(),PropertyTable=table,Validate=lambda:True,
             Destroy=Mock(),ElementType=NS(GetElementTypeNames=lambda:['TRI3','QUAD4'],
             ElementTypeName='TRI3',DestinationCollector=NS()),CommitMesh=Mock(return_value=[1]))
        self.cells={}
        nodes=[NS(Label=i+10,Coordinates=NS(X=x,Y=y,Z=z)) for i,(x,y,z) in enumerate(plan['points'])]
        for i,quad in enumerate(plan['elements']):
            self.cells[(i+1)*2]=NS(Shape='Quad',GetNodes=lambda q=quad:[nodes[j] for j in q])
        labelmap=NS(NumElements=len(self.cells),AskNextElementLabel=lambda i:i+2,
                    GetElement=self.cells.get,Dispose=Mock())
        fe=NS(MeshControls=controls,MeshManager=NS(CreateMesh2dBuilder=lambda _:b),
              UpdateFemodel=Mock(),FeelementLabelMap=labelmap)
        self.fem=NS(BaseFEModel=fe,PartUnits=1,Bodies=self.bodies,UnitCollection=NS(GetBase=lambda _:'mm'),
                    GetSolverAndAnalysisType=lambda:('NX SPACE SYSTEMS THERMAL','Thermal'))

    def run_mesh(self):
        nx.write_mesh(self.fem,self.plan,self.report)
        nx.verify_mesh(self.fem,None,self.plan,self.report,False)

    def test_split_and_bottom_only(self):
        self.run_mesh()
        self.reverse.assert_not_called()
        self.assertEqual(self.mmc.AutoSelection,self.bodies)
        self.assertEqual(self.mmc.MeshMatingOption,'glue')
        self.assertEqual(self.mmc.FaceSearchOption,'all')
        self.assertEqual(self.mmc.DistTolerance.RightHandSide,'0.0001')
        self.assertEqual(self.builder.ElementType.ElementTypeName,'QUAD4')
        self.builder.CommitMesh.assert_called_once()
        self.builder.PropertyTable.SetBaseScalarWithDataPropertyValue.assert_called_once_with('element size',8.,'mm')
        area=0
        for f in self.builder.SelectionList:
            pts=[nx.as_xyz(v) for e in f.cad.GetEdges() for v in e.GetVertices()]
            l,h=nx.bounds_of(pts)
            x,y,z=nx.delta(h,l)
            area+=x*y+y*z+x*z
        self.assertAlmostEqual(area,16536.)
        self.assertEqual(len(self.builder.SelectionList),50)
        nx.verify_mesh(self.fem,None,self.plan,self.report,True)

    def test_template_filename_and_retry(self):
        with tempfile.TemporaryDirectory() as root,patch.dict(os.environ,{'UGII_BASE_DIR':root}):
            folder=Path(root)/'simulation'/'templates'
            folder.mkdir(parents=True)
            path=folder/nx._METRIC
            path.write_bytes(b'template')
            seen=[]
            class FileNew(NS):
                def __setattr__(self,key,value):
                    if key=='Units' and value is not nx.NXOpen.Part.Units.Millimeters:
                        raise TypeError('expecting NXOpen.Part.Units, found BasePart unit')
                    super().__setattr__(key,value)
            def new():
                builder=FileNew(Destroy=Mock())
                def commit():
                    self.fem.FullPath=builder.NewFileName
                    seen.append(builder.TemplateFileName)
                    self.assertFalse(builder.UseBlankTemplate)
                    self.assertIs(builder.Units,nx.NXOpen.Part.Units.Millimeters)
                    if len(seen)==1:
                        raise ValueError('selected template')
                    return self.fem
                builder.Commit=commit
                return builder
            class Parts(list):
                FileNew=staticmethod(new)
            self.assertIs(nx._space_new(NS(Parts=Parts()),str(folder/'new.fem'),1,self.report),self.fem)
            self.assertEqual(seen,[nx._METRIC,str(path)])

    def test_inch_input_is_not_relabelled_mm(self):
        parts=NS(FileNew=Mock())
        with self.assertRaisesRegex(RuntimeError,'mm'):
            nx._space_new(NS(Parts=parts),'new.fem',nx.NXOpen.BasePart.Units.Inches,self.report)
        parts.FileNew.assert_not_called()

    def test_metric_catalog_label(self):
        with tempfile.TemporaryDirectory() as root:
            p=Path(root)/'file.pax'
            p.write_text('<PaletteEntry><Filename>'+nx._METRIC+'</Filename><Units>Metric</Units>'
                         '<Presentation name="Space Systems Thermal"/></PaletteEntry>')
            self.assertEqual(nx._palette(str(p)),'Space Systems Thermal')

    def test_no_structural_fallback(self):
        self.fem.GetSolverAndAnalysisType=lambda:('NX NASTRAN','Structural')
        with self.assertRaisesRegex(RuntimeError,'Thermal'):
            self.run_mesh()
        self.builder.CommitMesh.assert_not_called()

    def test_skipped_mate_stops_before_mesh(self):
        self.mmc.CommitMmcsAndReturnStatus=Mock(return_value=([Mate()],False))
        with self.assertRaisesRegex(RuntimeError,'누락'):
            self.run_mesh()
        self.builder.CommitMesh.assert_not_called()
        self.mmc.Destroy.assert_called_once()

    def test_lost_mates_on_reopen(self):
        self.run_mesh()
        self.mates.clear()
        with self.assertRaisesRegex(RuntimeError,'Mating'):
            nx.verify_mesh(self.fem,None,self.plan,self.report,True)

    def test_reject_triangle(self):
        self.cells[2].Shape='Tri'
        with self.assertRaisesRegex(RuntimeError,'QUAD4'):
            self.run_mesh()

    def test_no_empty_commit(self):
        self.builder.CommitMesh.return_value=[]
        with self.assertRaisesRegex(RuntimeError,'결과 없음'):
            self.run_mesh()
        self.builder.Destroy.assert_called_once()

    def test_wrong_foot_height(self):
        self.run_mesh()
        i=self.plan['regions'].index('FOOT')
        self.cells[2*(i+1)].GetNodes=lambda:[NS(Label=j,Coordinates=NS(X=x,Y=y,Z=4.))
                                            for j,(x,y) in enumerate([(-16,0),(0,0),(0,12),(-16,12)])]
        with self.assertRaisesRegex(RuntimeError,'Foot'):
            nx.verify_mesh(self.fem,None,self.plan,self.report,True)

    def auto_fixture(self,limit):
        nx.NXOpen.Session=NS(MarkVisibility=NS(Invisible=0))
        fe=self.fem.BaseFEModel
        labels=fe.FeelementLabelMap
        labels.NumElements=0
        session=Mock()
        session.UndoToMark.side_effect=lambda *args:setattr(labels,'NumElements',0)
        self.plan.update(size=0.,session=session)
        sizes=[]
        def commit():
            size=self.plan['size']
            sizes.append(size)
            labels.NumElements=len(self.cells)
            self.cells[2].Shape='Tri' if size>limit else 'Quad'
            return [1]
        self.builder.CommitMesh.side_effect=commit
        self.builder.PropertyTable.GetBaseScalarWithDataPropertyValue=lambda k:(self.plan['size'],'mm')
        def builder(_):
            self.builder.SelectionList=Selection()
            return self.builder
        fe.MeshManager.CreateMesh2dBuilder=builder
        return sizes,session

    def test_auto_upper_accepted_once(self):
        sizes,s=self.auto_fixture(float('inf'))
        nx.write_mesh(self.fem,self.plan,self.report)
        self.assertEqual(sizes,[nx._upper_size(self.grid)])
        s.UndoToMark.assert_not_called()
        s.DeleteUndoMark.assert_called_once()

    def test_auto_triangle_rejected_then_refine_and_rebuild(self):
        sizes,s=self.auto_fixture(13.7)
        nx.write_mesh(self.fem,self.plan,self.report)
        self.assertGreater(sizes[0],13.7)
        self.assertEqual(sizes[-1],max(x for x in sizes[:-1] if x<=13.7))
        self.assertAlmostEqual(sizes[-1],13.7,delta=.007)
        self.assertEqual(s.UndoToMark.call_count,len(sizes)-1)
        self.assertEqual(s.DeleteUndoMark.call_count,len(sizes))
        self.mmc.CommitMmcsAndReturnStatus.assert_called_once()
        nx.verify_mesh(self.fem,None,self.plan,self.report,True)

    def test_auto_exhaustion_cleans_all_trials(self):
        sizes,s=self.auto_fixture(0)
        with self.assertRaisesRegex(RuntimeError,'QUAD4'):
            nx.write_mesh(self.fem,self.plan,self.report)
        self.assertEqual(len(sizes),11)
        self.assertEqual(s.UndoToMark.call_count,11)
        self.assertEqual(self.fem.BaseFEModel.FeelementLabelMap.NumElements,0)

    def test_auto_does_not_stack_trials(self):
        sizes,s=self.auto_fixture(0)
        s.UndoToMark.side_effect=None
        with self.assertRaisesRegex(RuntimeError,'원복'):
            nx.write_mesh(self.fem,self.plan,self.report)
        self.assertEqual(len(sizes),1)

    def test_manual_never_retries(self):
        sizes,s=self.auto_fixture(5.)
        self.plan['size']=8.
        with self.assertRaisesRegex(RuntimeError,'QUAD4'):
            nx.write_mesh(self.fem,self.plan,self.report)
        self.assertEqual(sizes,[8.])
        s.SetUndoMark.assert_not_called()

    def test_panel_unsupported_queries_still_verify_quads(self):
        error=RuntimeError('NOT YET IMPLEMENTED')
        error.ErrorCode=3520035
        self.builder.ElementType.ElementTypeName='QUAD4'
        self.builder.ElementType.GetElementTypeNames=Mock(side_effect=error)
        self.builder.Validate=Mock(side_effect=error)
        self.cells[2].Shape='Tri'
        with self.assertRaisesRegex(RuntimeError,'QUAD4'):
            nx.write_mesh(self.fem,self.plan,self.report)
        self.builder.CommitMesh.assert_called_once()

    def test_panel_unsupported_type_list_never_accepts_tri(self):
        error=RuntimeError('NOT YET IMPLEMENTED')
        error.ErrorCode=3520035
        self.builder.ElementType.GetElementTypeNames=Mock(side_effect=error)
        with self.assertRaisesRegex(RuntimeError,'IMPLEMENTED'):
            nx.write_mesh(self.fem,self.plan,self.report)
        self.builder.CommitMesh.assert_not_called()

    def test_panel_commit_not_implemented_does_not_shrink(self):
        sizes,session=self.auto_fixture(5.)
        error=RuntimeError('NOT YET IMPLEMENTED')
        error.ErrorCode=3520035
        self.builder.CommitMesh.side_effect=error
        with self.assertRaisesRegex(RuntimeError,'IMPLEMENTED'):
            nx.write_mesh(self.fem,self.plan,self.report)
        self.builder.CommitMesh.assert_called_once()
        session.UndoToMark.assert_called_once()

    def test_rotated_polygon_reordered_bodies_without_cad_link(self):
        def rotate(v):
            x,y,z=v
            return (.8*x-.6*y,.6*x+.8*y,z)
        sf=self.plan['sf']
        ref={f.Tag for f in nx._skin_faces(self.fem,sf,self.plan)}
        self.grid.axes=tuple(map(rotate,self.grid.axes))
        self.bodies.reverse()
        self.edges={e:tuple(map(rotate,ends)) for e,ends in self.edges.items()}
        actual={f.Tag for f in nx._skin_faces(self.fem,sf,self.plan)}
        self.assertEqual(ref,actual)
        self.assertEqual(len(actual),50)
        self.reverse.assert_not_called()

    def test_shared_polygon_tag_has_one_owner_in_selection(self):
        by_bounds={}
        duplicates=0
        for tags in self.tags.values():
            for i,tag in enumerate(tags):
                key=nx.bounds_of(p for e in self.boundaries[tag] for p in self.edges[e])
                if key in by_bounds:
                    duplicates+=1
                    tags[i]=by_bounds[key]
                by_bounds[key]=tags[i]
        self.assertGreater(duplicates,0)
        self.test_split_and_bottom_only()

    def test_writable_uf_coordinates(self):
        def endpoints(e,a,b,u,v):
            a[:],b[:]=self.edges[e]
        self.plan['sf'].EdgeAskEndPoints=endpoints
        self.test_split_and_bottom_only()

    def test_aligned_uf_box_fallback(self):
        sf=self.plan['sf']
        sf.FaceAskEdges=Mock(side_effect=RuntimeError('unsupported'))
        def box(tag):
            a,b=nx.bounds_of(p for e in self.boundaries[tag] for p in self.edges[e])
            return a+b
        sf.FaceAskBoundingBox=box
        self.test_split_and_bottom_only()

    def test_polygon_error_does_not_retry_sizes(self):
        sizes,session=self.auto_fixture(8)
        sf=self.plan['sf']
        sf.BodyAskFaces=Mock(side_effect=RuntimeError('bad body'))
        with self.assertRaisesRegex(nx._SkinError,'bad body'):
            nx.write_mesh(self.fem,self.plan,self.report)
        sf.BodyAskFaces.assert_called_once()
        session.UndoToMark.assert_called_once()
        self.builder.CommitMesh.assert_not_called()

    def test_nx_quad_overall_edge_size(self):
        names=['automatic size option bool','quad mesh overall edge size',
               'mesh size variation','successful element size','element size on cylinder height',
               'split poor quads bool','midnodes','automatic sizing bool','element size']
        calls=[]
        def put(key,x,u):
            if not isinstance(x,str):
                raise TypeError('expected string')
            calls.append((key,float(x),u))
        table=self.builder.PropertyTable
        table.GetPropertyCount=lambda:len(names)
        table.GetPropertyNameByIndex=names.__getitem__
        table.SetBooleanPropertyValue=lambda k,v:calls.append((k,v))
        table.SetIntegerPropertyValue=lambda k,v:calls.append((k,v))
        table.GetBasePropertyType=lambda k:'Integer' if k in ('midnodes','automatic sizing bool') else 'Boolean'
        table.SetBaseScalarWithDataPropertyValue=put
        table.GetBaseScalarWithDataPropertyValue=lambda k:calls[-1][1:]
        self.run_mesh()
        self.assertEqual(calls[-1],(names[1],8.,'mm'))
        self.assertCountEqual(calls[:-1],[(names[0],False),(names[5],False),(names[6],0),(names[7],0)])

    def test_nx_quad_size_only(self):
        table=self.builder.PropertyTable
        table.GetPropertyNameByIndex=lambda i:'quad mesh overall edge size'
        self.run_mesh()
        table.SetBaseScalarWithDataPropertyValue.assert_called_once_with('quad mesh overall edge size',8.,'mm')

    def test_no_guess_from_output_or_local_size(self):
        sizes,s=self.auto_fixture(100.)
        self.builder.PropertyTable.GetPropertyNameByIndex=lambda i:'successful element size'
        with self.assertRaisesRegex(RuntimeError,'successful element size'):
            self.run_mesh()
        s.SetUndoMark.assert_called_once()
        self.builder.CommitMesh.assert_not_called()

    def test_mismatching_size_unit(self):
        self.builder.PropertyTable.GetBaseScalarWithDataPropertyValue=lambda k:(8.,'inch')
        with self.assertRaisesRegex(RuntimeError,'단위'):
            self.run_mesh()
        self.builder.CommitMesh.assert_not_called()

    def test_commit_missing_or_invalid_entry(self):
        self.builder.CommitMesh.return_value=[None]
        with self.assertRaisesRegex(RuntimeError,'누락'):
            self.run_mesh()

    def test_invalid_mesh_property(self):
        self.builder.CommitMesh.return_value=[NS(IsValid=False)]
        with self.assertRaisesRegex(RuntimeError,'유효'):
            self.run_mesh()

    def test_invalid_element_label(self):
        self.fem.BaseFEModel.FeelementLabelMap.AskNextElementLabel=lambda i:2
        with self.assertRaisesRegex(RuntimeError,'요소 번호'):
            self.run_mesh()

    def test_reopen_detects_same_count_different_labels(self):
        self.run_mesh()
        nodes={n.Label:n for c in self.cells.values() for n in c.GetNodes()}
        for node in nodes.values():
            node.Label+=2000
        with self.assertRaisesRegex(RuntimeError,'좌표 또는 요소 연결'):
            nx.verify_mesh(self.fem,None,self.plan,self.report,True)

    def test_nx_legacy_scalar_method(self):
        table=self.builder.PropertyTable
        table.GetPropertyNameByIndex=lambda i:'overall edge size'
        table.SetBaseScalarWithDataPropertyValue=None
        table.SetScalarWithDataPropertyValue=Mock()
        table.GetScalarWithDataPropertyValue=lambda k:(8.,'mm')
        self.run_mesh()
        table.SetScalarWithDataPropertyValue.assert_called_once_with('overall edge size',8.,'mm')

    def test_mating_quad_save_close_and_reopen(self):
        import json
        from test_workflow import Parts
        parts=Parts()
        session=NS(Parts=parts)
        no=NS(FalseValue=False)
        nx.NXOpen.BasePart=NS(Units=nx.NXOpen.BasePart.Units,SaveComponents=no,
            CloseAfterSave=no,CloseWholeTree=no,CloseModified=NS(CloseModified=0))
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'box_i_thermal.fem'
            fem=self.fem
            fem.Tag=800
            fem.FullPath=str(path)
            fem.Close=lambda *_:parts.SetDisplay(None) or parts.remove(fem)
            status=NS(NumberUnsavedParts=0,NumberUnsavedObjects=0,Dispose=Mock())
            def save(components,close):
                self.assertFalse(components or close)
                rows=[[i,[[n.Label,*nx.as_xyz(n.Coordinates)] for n in cell.GetNodes()]]
                      for i,cell in self.cells.items()]
                path.write_text(json.dumps(rows))
                return status
            fem.Save=save
            parts.SetDisplay(fem)
            slot=nx._ResultSlot(str(path),'.bak')
            slot.bind(fem,set())
            self.builder.PropertyTable.GetPropertyNameByIndex=lambda i:'quad mesh overall edge size'
            nx.write_mesh(fem,self.plan,self.report)
            slot.save(session)
            status.Dispose.assert_called_once()
            def reopen(filename):
                self.assertFalse(parts)
                self.cells.clear()
                for label,row in json.loads(Path(filename).read_text()):
                    ns=[NS(Label=n,Coordinates=NS(X=x,Y=y,Z=z)) for n,x,y,z in row]
                    self.cells[label]=NS(Label=label,Shape='Quad',GetNodes=lambda a=ns:a[1:]+a[:1])
                fem.Tag=801
                parts.SetDisplay(fem)
                return fem,None
            reopened=slot.reopen(session,self.report,reopen)
            nx.verify_mesh(reopened,None,self.plan,self.report,True)
            self.assertEqual(self.plan['actual'],(342,354,8))
