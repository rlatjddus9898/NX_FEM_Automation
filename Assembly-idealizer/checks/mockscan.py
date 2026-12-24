"""NXOpen/__init__.py for the stand-in in Thermo-coupling/tests/fake_nx, which came to the repository without it."""
import itertools

_tags = itertools.count(1000)


class NXException(Exception):
    pass


class TaggedObject(object):
    def __init__(self, name=None):
        self.Tag, self.Name = next(_tags), name


class Point3d(object):
    def __init__(self, x=0., y=0., z=0.):
        self.X, self.Y, self.Z = x, y, z


Vertex = Point3d


class Matrix3x3(object):
    def __init__(self, columns=((1., 0., 0.), (0., 1., 0.), (0., 0., 1.))):
        for name, column in zip('XYZ', columns):
            for axis, value in zip('xyz', column):
                setattr(self, name + axis, value)


class Edge(TaggedObject):
    def __init__(self, vertices, length=None):
        TaggedObject.__init__(self)
        self.vertices, self.length = list(vertices), length

    def GetVertices(self):
        return list(self.vertices)

    def GetLength(self):
        if self.length is None:
            raise NXException('length')
        return self.length


class Face(TaggedObject):
    def __init__(self, edges, face_type=None):
        TaggedObject.__init__(self)
        self.edges, self.SolidFaceType = list(edges), face_type

    def GetEdges(self):
        return list(self.edges)


class Body(TaggedObject):
    def __init__(self, name=None, edges=(), faces=()):
        TaggedObject.__init__(self, name)
        self.edges, self.faces, self.IsBlanked = list(edges), list(faces), False

    def GetEdges(self):
        return list(self.edges)

    def GetFaces(self):
        return list(self.faces)


class LoadedPart(TaggedObject):
    def __init__(self, name, bodies):
        TaggedObject.__init__(self, name)
        self.Bodies, self.FullPath, self.Leaf = list(bodies), '/design/%s.prt' % name, name


class UnloadedPart(TaggedObject):
    pass


class ExpressionCollection(object):
    pass


class UnitCollection(object):
    pass


class AssemblyPart(TaggedObject):
    def __init__(self, path, root, constraints=None):
        from .Assemblies import ComponentAssembly
        TaggedObject.__init__(self, path)
        self.FullPath = path
        if root is not None:
            self.ComponentAssembly = ComponentAssembly(root, None)


class PartCollection(list):
    @property
    def Display(self):
        return self[0]
    Work = Display


class ListingWindow(object):
    def Open(self):
        pass

    def WriteLine(self, text):
        pass


class Session(object):
    one = None

    def __init__(self):
        self.ListingWindow = ListingWindow()

    @classmethod
    def GetSession(cls):
        cls.one = cls.one or cls()
        return cls.one
