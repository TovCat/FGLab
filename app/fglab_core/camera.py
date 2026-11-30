"""Backend-independent orthographic Arcball camera; coordinates remain in angstrom.

View state is intentionally separate from molecular coordinates and model poses.
Quaternions map world vectors to camera vectors (right, up, toward the viewer).
"""
import numpy as np


def _unit(v):
    v = np.asarray(v, float)
    length = np.linalg.norm(v)
    if not np.isfinite(length) or length < 1e-12:
        raise ValueError('Нулевой или некорректный вектор направления.')
    return v / length


def _multiply(a, b):
    w, v = a[0], a[1:]
    s, u = b[0], b[1:]
    return np.r_[w*s - v@u, w*u + s*v + np.cross(v, u)]


def _quaternion(matrix):
    # Eigenvector formulation also works at 180 degrees.
    m = np.asarray(matrix)
    k = np.array([[m[0,0]-m[1,1]-m[2,2], m[0,1]+m[1,0], m[0,2]+m[2,0], m[2,1]-m[1,2]],
                  [m[0,1]+m[1,0], m[1,1]-m[0,0]-m[2,2], m[1,2]+m[2,1], m[0,2]-m[2,0]],
                  [m[0,2]+m[2,0], m[1,2]+m[2,1], m[2,2]-m[0,0]-m[1,1], m[1,0]-m[0,1]],
                  [m[2,1]-m[1,2], m[0,2]-m[2,0], m[1,0]-m[0,1], np.trace(m)]]) / 3
    _, v = np.linalg.eigh(k)
    return np.roll(v[:, -1], 1)


class Camera:
    def __init__(self):
        self.center = np.zeros(3)
        self.pivot = np.zeros(3)
        self.half_height = 10.
        self.distance = 100.
        self._elev, self._azim = 28., -58.
        self._legacy_orientation()

    def _legacy_orientation(self):
        a, e = np.radians([self._azim, self._elev])
        c, s, ce, se = np.cos(a), np.sin(a), np.cos(e), np.sin(e)
        self.orientation = _quaternion([[-s,c,0],[-c*se,-s*se,ce],[c*ce,s*ce,se]])

    @property
    def elev(self):
        return float(np.degrees(np.arcsin(np.clip(self.rotation()[2,2], -1, 1))))

    @elev.setter
    def elev(self, value):
        self._elev = float(value)
        self._legacy_orientation()

    @property
    def azim(self):
        z = self.rotation()[2]
        return float(np.degrees(np.arctan2(z[1], z[0])))

    @azim.setter
    def azim(self, value):
        self._azim = float(value)
        self._legacy_orientation()

    def rotation(self):
        w, x, y, z = self.orientation
        return np.array([[1-2*(y*y+z*z),2*(x*y-z*w),2*(x*z+y*w)],
                         [2*(x*y+z*w),1-2*(x*x+z*z),2*(y*z-x*w)],
                         [2*(x*z-y*w),2*(y*z+x*w),1-2*(x*x+y*y)]])

    @staticmethod
    def _ball(point, width, height):
        radius = max(1., min(width, height) * .5)
        x, y = (point[0]-width*.5)/radius, (height*.5-point[1])/radius
        d = x*x+y*y
        # Hyperbolic sheet avoids a discontinuity at the sphere's rim.
        z = np.sqrt(1-d) if d <= .5 else .5/np.sqrt(d)
        return _unit([x, y, z])

    def arcball(self, previous, current, width, height):
        # Calibrated rolling trackball: one viewport width/height = 2π.
        # Incremental screen-space quaternions have no rim or polar lock and
        # remain continuous when the captured pointer leaves the viewport.
        dx=(current[0]-previous[0])/max(1.,width)
        dy=(current[1]-previous[1])/max(1.,height)
        length=float(np.hypot(dx,dy))
        if length:self._turn(np.array([dy,dx,0.])/length,2*np.pi*length)

    def _turn(self,axis,angle):
        q=np.r_[np.cos(angle*.5),np.asarray(axis)*np.sin(angle*.5)]
        old=self.rotation();self.orientation=_unit(_multiply(q,self.orientation))
        self.center=self.pivot+self.rotation().T@old@(self.center-self.pivot)

    def roll(self,dx,dy,width,height):
        self._turn([0,0,1],2*np.pi*(dx/max(width,1.)-dy/max(height,1.)))

    def rotate(self, dx, dy):
        self.arcball((200,200),(200+dx,200+dy),400,400)

    def set_pivot(self, point):
        point = np.asarray(point, float)
        if point.shape != (3,) or not np.isfinite(point).all():
            raise ValueError('Некорректный центр вращения.')
        self.pivot = point.copy()  # preserves framing until the next rotation

    def fit(self, xyz, aspect=1):
        xyz = np.asarray(xyz, float).reshape(-1,3)
        if not len(xyz):
            xyz = np.array([[-5,-5,-2],[5,5,8]])
        r = self.rotation()
        p = xyz @ r.T
        middle = (p.min(axis=0)+p.max(axis=0))*.5
        self.center = middle @ r
        self.pivot = (xyz.min(axis=0)+xyz.max(axis=0))*.5
        half = np.ptp(p, axis=0)*.5 + .65
        self.half_height = max(.5, half[1], half[0]/max(aspect,.01))*1.10
        self.update_depth(xyz)

    def ensure_visible(self, xyz, aspect=1):
        # Explicit opt-in; never used during resize or a geometry edit.
        xyz = np.asarray(xyz, float).reshape(-1,3)
        if not len(xyz):
            return
        p = (xyz-self.center)@self.rotation().T
        self.half_height = max(self.half_height, abs(p[:,1]).max()+.65,
                               (abs(p[:,0]).max()+.65)/max(aspect,.01))
        self.update_depth(xyz)

    def update_depth(self, bounds):
        bounds = np.asarray(bounds, float).reshape(-1,3)
        depth = np.max(abs((bounds-self.center)@self.rotation()[2])) if len(bounds) else 10.
        self.distance = max(20., float(depth)+10.)
        return .01, self.distance*2+10.

    def matrix(self):
        r = self.rotation()
        m = np.eye(4, dtype=np.float32)
        m[:3,:3], m[:3,3] = r, -r@self.center
        m[2,3] -= self.distance
        return m

    def project(self, xyz, width, height):
        p = (np.asarray(xyz, float).reshape(-1,3)-self.center)@self.rotation().T
        scale = max(height,1)/(2*self.half_height)
        return np.column_stack([width*.5+p[:,0]*scale, height*.5-p[:,1]*scale]), p[:,2]

    def pan(self, dx, dy, height):
        shift = self.rotation().T@np.array([-dx,dy,0.])*2*self.half_height/max(height,1)
        self.center += shift

    def zoom(self, steps):
        self.half_height = float(np.clip(self.half_height*np.exp(np.clip(-.14*steps,-50,50)),.05,1e6))

    def look_along(self, direction, up=(0,0,1)):
        z = _unit(direction)
        up = _unit(up)
        if abs(z@up) > .999:
            up = np.array([0.,1.,0.]) if abs(z[1]) < .999 else np.array([1.,0.,0.])
        x = _unit(np.cross(up,z))
        self.orientation = _quaternion(np.array([x,np.cross(z,x),z]))

    def snapshot(self):
        return {k:np.asarray(getattr(self,k)).copy().tolist() for k in
                ('center','pivot','orientation','half_height')}

    def restore(self, state):
        values = {k:np.asarray(state[k],float) for k in ('center','pivot','orientation','half_height')}
        if any(v.shape != shape or not np.isfinite(v).all() for v,shape in
               zip(values.values(),[(3,),(3,),(4,),()])) or float(values['half_height']) <= 0:
            raise ValueError('Некорректное состояние камеры.')
        self.center = values['center'].copy()
        self.pivot = values['pivot'].copy()
        self.orientation = _unit(values['orientation'])
        self.half_height = float(values['half_height'])


def bounds_corners(xyz):
    xyz = np.asarray(xyz, float).reshape(-1,3)
    if not len(xyz):
        return np.empty((0,3))
    lo, hi = xyz.min(axis=0), xyz.max(axis=0)
    return np.array([[x,y,z] for x in (lo[0],hi[0]) for y in (lo[1],hi[1]) for z in (lo[2],hi[2])])


def pick_atom(camera, xyz, x, y, width, height, radii=None):
    pixels, depth = camera.project(xyz, width, height)
    radii = np.full(len(pixels), .38) if radii is None else np.asarray(radii)
    size = np.maximum(8., radii*height/(2*camera.half_height)+3.)
    distance = np.linalg.norm(pixels-[x,y],axis=1)
    hits = np.flatnonzero(distance <= size)
    return int(hits[np.argmax(depth[hits])]) if len(hits) else None
