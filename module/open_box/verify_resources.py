import ast
from pathlib import Path
source=Path('source/NX_Module.py').read_text('utf8')
tree=ast.parse(source,feature_version=(3,8))
compile(source,'NX_Module.py','exec')
coat=next(ast.literal_eval(n.value) for n in tree.body if isinstance(n,ast.Assign) and getattr(n.targets[0],'id','')=='_PANEL_COAT')
assert coat==Path('source/ModuleCoat.cs').read_text('utf8')

thermal=next(ast.literal_eval(n.value) for n in tree.body if isinstance(n,ast.Assign) and getattr(n.targets[0],'id','')=='_PANEL_THERMAL')
assert thermal==Path('source/PanelThermal.cs').read_text('utf8')

# Keep the compiled drop handler and the embedded NX journal in step.
desk=Path('source/PanelDesk.cs').read_text('utf8')
for key in ('Hardware','Structure'):
    pattern=next(ast.literal_eval(node.value) for node in tree.body if isinstance(node,ast.Assign)
                 and getattr(node.targets[0],'id','')=='_'+key.upper()+'_PATTERN')
    assert 'const string '+key+'Pattern=@"'+pattern+'";' in desk, key+' pattern mismatch'
