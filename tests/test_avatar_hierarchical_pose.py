# Copyright (C) 2026 FreeCAD Cloth contributors
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from freecad_cloth.avatar.AvatarModel import AvatarParameters
from freecad_cloth.avatar.HierarchicalPose import (
    _make_anny_rig_mapper,
    build_hierarchical_avatar_mesh,
)
from freecad_cloth.avatar.HumanoidMesh import (
    _bone_source_endpoints,
    _joint_point,
    load_makehuman_skeleton,
)


class AvatarHierarchicalPoseTests(unittest.TestCase):
    def test_joint_point_uses_authored_vertex_indices(self):
        vertices = ((0.0, 0.0, 0.0), (2.0, 4.0, 6.0))
        self.assertEqual(_joint_point(vertices, [0, 1]), (1.0, 2.0, 3.0))

    def test_joint_point_averages_without_numpy_for_small_joint_sets(self) -> None:
        vertices = ((0.0, 0.0, 0.0), (2.0, 4.0, 6.0))
        with patch(
            "freecad_cloth.avatar.HumanoidMesh.np.mean",
            side_effect=AssertionError("joint centroids must not allocate NumPy arrays"),
        ):
            self.assertEqual(_joint_point(vertices, [0, 1]), (1.0, 2.0, 3.0))

    def test_fitted_rig_mapper_reuses_singletons_without_numpy_means(self) -> None:
        source = ((0.0, 0.0, 0.0), (1.0, 1.0, 1.0))
        fitted = ((1.0, 2.0, 3.0), (3.0, 4.0, 5.0))
        skeleton = {"joints": {"joint": [0, 1]}}
        with patch(
            "freecad_cloth.avatar.HierarchicalPose.np.mean",
            side_effect=AssertionError("singleton mappings must not call NumPy mean"),
        ):
            mapper = _make_anny_rig_mapper(source, fitted, skeleton)
        self.assertEqual(mapper(source[0]), fitted[0])
        self.assertEqual(mapper((0.5, 0.5, 0.5)), (2.0, 3.0, 4.0))

    def test_joint_point_averages_fitted_vertices_for_nonlinear_maps(self) -> None:
        vertices = ((0.0, 0.0, 0.0), (2.0, 4.0, 6.0))

        def nonlinear_map(
            point: tuple[float, float, float],
        ) -> tuple[float, float, float]:
            return (point[0], point[1] ** 2, point[2])

        # Fitting the average source point would produce y=4. Fitting each
        # authored vertex before averaging correctly produces y=(0 + 16) / 2.
        self.assertEqual(
            _joint_point(vertices, [0, 1], mapper=nonlinear_map),
            (1.0, 8.0, 3.0),
        )

    def test_bone_endpoints_follow_authored_skeleton(self):
        vertices = ((0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (20.0, 0.0, 0.0))
        skeleton = {
            "bones": {"upperarm01.L": {"head": "h", "tail": "t"}},
            "joints": {"h": [0], "t": [1]},
        }
        self.assertEqual(
            _bone_source_endpoints(vertices, skeleton, "upperarm01.L"),
            ((0.0, 0.0, 0.0), (10.0, 0.0, 0.0)),
        )

    def test_pinned_makehuman_skeleton_has_wrist_child_of_forearm(self):
        skeleton = load_makehuman_skeleton()
        self.assertEqual(skeleton["bones"]["wrist.L"]["parent"], "lowerarm02.L")
        self.assertEqual(skeleton["bones"]["wrist.R"]["parent"], "lowerarm02.R")

    def test_hierarchical_builder_uses_real_mesh_provider(self):
        mesh = build_hierarchical_avatar_mesh(AvatarParameters(skin_offset=0))
        self.assertEqual(len(mesh.vertices), 13380)
        self.assertTrue(mesh.triangles)

    def test_weight_fixture_is_structurally_authored(self):
        payload = {
            "weights": {
                "upperarm01.L": [[0, 0.4]],
                "wrist.L": [[1, 0.6]],
                "finger2-1.L": [[1, 0.2]],
            }
        }
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "weights.mhw"
            path.write_text(json.dumps(payload), encoding="utf-8")
            from freecad_cloth.avatar.HumanoidMesh import load_makehuman_arm_weights

            left, right = load_makehuman_arm_weights(2, str(path))
        self.assertAlmostEqual(left[0], 0.4)
        self.assertAlmostEqual(left[1], 0.8)
        self.assertEqual(right, (0.0, 0.0))


if __name__ == "__main__":
    unittest.main()
