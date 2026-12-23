"""Mandatory hardware filter in both inventory passes and the saved CAD selection."""
from pathlib import Path
from types import SimpleNamespace as N
from unittest.mock import patch
import tempfile, json, unittest
from test_panel_save510 import n


class Hardware(unittest.TestCase):
    def setUp(self):
        d=tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.root=Path(d.name)/'WASHER'
        self.root.mkdir()
        self.path=self.root/'A_ASSY.prt'
        self.path.write_bytes(b'assembly')
        self.r=r=n.ModuleLog(str(self.root/'job'),str(self.path))
        r.desktop_scan=True
        r.scan_names={}
        r.uf=N()
        r.reference_mode='검색 폴더'
        r.catalog=([],{})
        self.children=[]
        self.master=N(Tag=1,Bodies=[],FullPath=str(self.path),IsFullyLoaded=True,
                      ComponentAssembly=N(RootComponent=N(GetChildren=lambda:self.children)))
    def child(self,tag,name,bodies=('Housing',),kids=(),suppressed=False):
        path=self.root/name
        path.write_bytes(b'prt')
        proto=N(Tag=tag+1000,FullPath=str(path),IsFullyLoaded=True,
                Bodies=[N(Tag=i+100,IsSolidBody=True,Name=b) for i,b in enumerate(bodies)])
        return N(Prototype=proto,Tag=tag,IsSuppressed=suppressed,DisplayName=name,GetChildren=lambda:list(kids))
    def scan(self):
        return n.box_candidates(self.r.uf,self.master,None,self.r)
    def test_metric_range(self):
        for k in range(1,13):
            for fmt in ['M%d.PRT','q_m%d_x.prt','m%dX10','A-M%d×20L','M %d x 1.25 x 10']:
                self.assertTrue(n._hardware_name(fmt%k),fmt%k)
        for name in ['M1.6x6','M2.5','M2,5*10','M11.5x20','M12.0','M3X10.prt.4']:
            self.assertTrue(n._hardware_name(name),name)
    def test_fastener_aliases(self):
        for word in ['INSERT','insertA','인서트','HsCs','CHCS','SHCS','CHCSM4x12','washer',
                     '와셔','와샤','평와셔','스프링와셔','FLAT_WASHER','BOLT','육각볼트',
                     'NUT','너트','CSK_SCREW','FASTENER','나사','HARDWARE']:
            self.assertTrue(n._hardware_name('X_'+word+'-001.prt'),word)
    def test_real_parts_and_non_tokens(self):
        for name in ['M0','M13','M20','M100','M120','M12.5','M2.5A','M20A','SYSTEM2',
                     'INSERTION','BOLT_HOLE','BOX_M3','HOUSING_M4','BKT_M2','PANEL_M2',
                     '인서트_브래킷','washer_plate','FRAME_M5','RIB','MODULE','FORM12','NUTRIENT']:
            self.assertFalse(n._hardware_name('D:/인서트/M2/WASHER/'+name+'.PRT'),name)
    def test_snapshot_uf_and_missing(self):
        self.children.extend([self.child(3,'washer.prt',suppressed=True),
                              N(Tag=4,Prototype=None,DisplayName='CHCS_01')])
        with patch.object(n,'_child_files',return_value=[r'D:\INSERT\FRAME.prt','INSERT_1.prt','M12.prt.2']):
            n._snapshot_members(self.master,self.r)
        parts=json.loads(Path(self.r.path+'.parts.json').read_text('utf8'))['parts']
        self.assertEqual([m['name'] for m in parts],['FRAME.prt'])
        self.assertEqual(list(self.r.scan_names),['frame.prt'])
    def test_nested_suppressed_missing_and_stale_inventory(self):
        box=self.child(6,'BOX.prt')
        box.DisplayName='M2'
        self.children.extend([self.child(2,'HSCS.prt'),self.child(3,'SUB.prt',(),[self.child(4,'M1.prt'),box]),
                              self.child(5,'INSERT.prt',suppressed=True),N(Tag=7,Prototype=None,DisplayName='CHCS')])
        self.r.scan_names={'nut.prt':'NUT.prt','other.prt':'OTHER.prt'}
        rows=self.scan()
        self.assertEqual([Path(row['file']).name for row in rows],['BOX.prt'])
        self.assertEqual([(m['id'],m['parent'],m['name']) for m in self.r.scan_members],
                         [(1,0,'SUB.prt'),(2,1,'BOX.prt'),(3,0,'OTHER.prt')])
        self.assertEqual(self.r.scan_members[1]['keys'],[n._component_key(rows[0])])
    def test_body_id_preserved_after_exclusion(self):
        self.children.append(self.child(4,'Module.prt',['BOLT','Housing','M4x6','WASHER']))
        rows=self.scan()
        self.assertEqual([n._component_name(r) for r in rows],['Module_B02'])
        self.assertEqual(rows[0]['bodies'][0].Name,'Housing')
    def test_missing_hardware_is_optional_but_other_errors_are_not(self):
        names=['M5_WASHER.prt','BOX.prt','M4.prt','M2_LINK.prt']
        status=N(NumberUnloadedParts=len(names),GetPartName=names.__getitem__,GetStatus=lambda i:906 if i==2 else 641044,
                 GetStatusDescription=lambda i:'Invalid trailer' if i==2 else 'File not found')
        status.Dispose=lambda:None
        rows=n.load_rows(status,self.r)
        self.assertEqual([r[0] for r in rows],names[1:])
        self.assertEqual(set(self.r.load_missing),{'box.prt','m2_link.prt'})
        self.assertRaises(RuntimeError,n.verify_rows,rows,'test',self.r)
    def test_unresolved_hardware_does_not_block_box(self):
        self.children.append(N(Tag=7,Prototype=None,DisplayName='CHCS'))
        n._check_references(self.master,str(self.root),{},self.r,{'chcs.prt':None})
        self.children.append(N(Tag=8,Prototype=None,DisplayName='HOUSING'))
        self.assertRaises(n.MissingPart,n._check_references,self.master,str(self.root),{},self.r,{})
