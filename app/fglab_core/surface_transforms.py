import numpy as np
def transform(crystal, source, target, shift=(0, 0, 0)):
    a = crystal.instances[source]
    b = crystal.instances[target]
    if a.species != b.species:
        raise ValueError('Нельзя копировать поверхность на другую независимую молекулу.')
    rotation = a.rotation.T @ b.rotation
    translation = b.xyz.mean(axis=0) + np.asarray(shift) @ crystal.cell - a.xyz.mean(axis=0) @ rotation
    return (rotation, translation)

def transformed_mesh(vertices, faces, normals, rotation, translation):
    faces = np.asarray(faces)
    if np.linalg.det(rotation) < 0:
        faces = faces[:, [0, 2, 1]]
    return (np.asarray(vertices) @ rotation + translation, faces, np.asarray(normals) @ rotation)
