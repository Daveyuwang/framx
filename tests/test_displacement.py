"""Rules must measure the output rather than trusting a proposed crop or a requested position."""
import asyncio
from copy import deepcopy
from unittest import mock

import numpy as np

from framx import displacement, headless, media, revision, verify
from tests.helpers import IsolatedTestCase


class TestMovement(IsolatedTestCase):
    def setUp(self):
        super().setUp()
        self.rule = {"op":"move_region", "frame":4, "region":[.1, .25, .2, .25], "by":[.1,-.125]}
        self.rules = {"version":1, "require":[self.rule]}

    def test_non_unique_flat_weak_and_missing_are_inconclusive(self):
        rng = np.random.default_rng(121)
        logo = rng.integers(0, 255, (40,40), dtype=np.uint8)
        empty = np.full((160,200), 64, np.uint8)
        def scene(x,y,repeat=False):
            result = empty.copy()
            result[y:y+40, x:x+40] = logo
            if repeat:
                result[100:140,120:160] = logo
            return result
        a, b = scene(20,40), scene(40,20)
        match = lambda x,y: displacement.match(x,y,self.rule)
        self.assertEqual(match(a,b)["state"], "pass")
        self.assertEqual(match(a,b)["measurement"]["shift_px"], [20,-20])
        self.assertEqual(match(a,scene(36,21))["state"], "fail")
        self.assertEqual(match(a,scene(39,21))["state"], "pass")
        self.assertEqual(match(a,a)["state"], "fail")
        weak = empty+(a%4)
        for left,right in [(empty,b),(a,empty),(weak,b),(scene(20,40,True),b),(a,scene(40,20,True))]:
            verdict = match(left,right)
            self.assertEqual(verdict["state"], "unknown")
            self.assertNotIn("shift_px", verdict["measurement"])
        tiny = {**self.rule, "region":[.1, .25, .04, .07]}
        self.assertEqual(displacement.match(a,b,tiny)["state"], "unknown")

    def test_invalid_geometry_scope_and_impossible_preservation(self):
        for fragment in ({"op":"move"}, {"frame":True}, {"frame":-1}, {"track":"mix"}, {"frame":5.5},
                         {"region":[.2,.3,.4,1]}, {"region":[0,0,.1,.1]}, {"region":[0,.5,.3,0]},
                         {"by":[1,1]}, {"by":0}, {"by":[0,float("nan")]}, {"by":[False,0]},
                         {"tolerance_px": .2}, {"tolerance_px":-1}, {"tolerance":1}, {"at":2}):
            with self.subTest(fragment=fragment), self.assertRaises(verify.InvalidRules):
                verify.parse({"version":1,"require":[{**self.rule, **fragment}]})
        with self.assertRaisesRegex(verify.InvalidRules, "preserve"):
            verify.parse({**self.rules, "preserve":[{"track":"picture"}]})
        with self.assertRaisesRegex(verify.InvalidRules, "eight"):
            verify.parse({"version":1,"require":[self.rule]*9})

    def test_missing_frame_clock_or_different_shape_is_unknown(self):
        plan = {"size":"320x180", "video":[{"color":"#00ff00","duration":.3}], "captions":False}
        a = self.root/"a.mp4"
        headless.edit_video(a,timeline=plan,check="media")
        for i, updates in enumerate(({"fps":10}, {"size":"180x320"}, {})):
            b = self.root/f"other-{i}.mp4"
            headless.edit_video(b,timeline={**plan, **updates},check="media")
            with mock.patch.object(media, "output_frame", side_effect=AssertionError):
                r = revision.compare(a,b,{"version":1,"require":[{**self.rule,"frame":400}]})
            self.assertEqual(r["verification"], "unknown")
            self.assertIn("Frame 400" if not updates else "clock",r["rules"][0]["reason"])

    def test_real_revision_returns_shift_and_reopens_in_a_new_client(self):
        from mcp import Client
        from framx import server
        a,b,c = (self.root/name for name in ("first.mp4","second.mp4","unchanged.mp4"))
        plan = {"size":"800x400","fps":"30000/1001","captions":False,
                "video":[{"color":"#141414","duration":.5}],
                "overlays":[{"text":"Signal","size":.12,"position":[.25,.5]}]}
        version = headless.edit_video(a,timeline=plan,check="media")["version"]
        # At this position the text fits comfortably inside the patch.
        rule = dict(self.rule,frame=5,region=[.1,.35,.3,.3],tolerance_px=1)
        rules = {"version":1,"require":[rule,{**rule,"id":"again","frame":9}]}
        original_rules = deepcopy(rules)
        args = dict(base=a, version=version, rules=rules, check="media")
        changed = headless.edit_video(b, **args, replace={"/overlays/0/position":[.35,.375]})
        expected = changed["comparison"]["rules"]
        self.assertEqual(changed["status"], "decoded", expected)
        self.assertEqual(changed["comparison"]["verification"], "pass")
        self.assertEqual(rules,original_rules)
        self.assertEqual(expected[0]["measurement"]["shift_px"], [80,-50])
        unchanged = headless.edit_video(c, **args)
        self.assertEqual(unchanged["status"], "needs_review")
        self.assertEqual(unchanged["comparison"]["verification"], "fail")
        self.assertIn("patch moved",headless.summary(unchanged))
        async def check():
            async with Client(server.mcp) as client:
                saved = await client.call_tool("prepare_edit", {"video":str(b),"pictures":False})
                self.assertEqual(saved.structured_content["revision"]["rules"],expected)
                measured = await client.call_tool("diff_video", {"before":str(a),"after":str(b),"rules":rules})
                self.assertEqual(measured.structured_content["rules"],expected)
        asyncio.run(check())
