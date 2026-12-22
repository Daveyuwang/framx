"""A person and an agent take turns on one movie. The agent often writes the whole edit out again from memory."""
import asyncio
import json
from pathlib import Path
import urllib.request

from mcp import Client

from framx import app, review, runs, server, timeline_diff
from tests.helpers import IsolatedTestCase, make_music, make_video


class TestHandEdits(IsolatedTestCase):
    def setUp(self):
        super().setUp()
        self.app = app.App()
        self.port = self.app.start(0)
        self.addCleanup(self.app.server.server_close)
        self.addCleanup(self.app.server.shutdown)
        a, b, c = (str(make_video(self.media_dir / f"{name}.mp4", duration=4, size="320x180")) for name in "abc")
        song = str(make_music(self.media_dir / "song.wav", 12))
        self.trip = {"size": "320x180", "video": [{"source": a, "in": 0, "out": 2}, {"source": b, "in": 1, "out": 3.5},
                                                  {"source": c, "in": .5, "out": 2.5}],
                     "overlays": [{"text": "Day one", "start": 0, "end": 2, "position": "top"}],
                     "audio": [{"source": song, "role": "music", "gain": -12, "fade_out": 1}]}
        self.label = {"text": "Lisbon", "start": 2, "end": 3, "position": "top-left"}

    def agent(self, tool, **arguments):
        async def call():
            async with Client(server.mcp) as client:
                return await client.call_tool(tool, arguments)
        reply = asyncio.run(call())
        self.assertFalse(reply.is_error, reply.content[0])
        return reply.structured_content, reply.content[0].text

    def edit(self, name, **arguments):
        return self.agent("edit_video", output=str(self.root / name), **arguments)

    def studio(self, movie, **changes):
        """Open a movie in the app, change part of what the page sends and save it."""
        url = f"http://127.0.0.1:{self.port}/api/clips/{runs.uid(Path(movie))}"

        def http(path="", body=None):
            request = urllib.request.Request(url + path, json.dumps(body).encode() if body else None,
                                             {"X-Framx-Key": self.app.key, "Content-Type": "application/json"})
            with urllib.request.urlopen(request, timeout=60) as reply:
                return json.load(reply)

        now = http()
        settings = {**{k: now["settings"][k] for k in ("fit", "focus", "captions", "length", "caption_style")}, "size": "source"}
        return http("/save", {"version": now["version"], "note": "", "fixes": [], "settings": settings,
                              "clips": [{"i": i} for i in range(len(now["clips"]))], **changes})

    def test_an_agent_learns_which_changes_from_studio_its_new_edit_would_lose(self):
        trip = self.edit("Trip.mp4", timeline=self.trip)[0]["output"]
        self.assertNotIn("hand_edits", self.agent("prepare_edit", video=trip, pictures=False)[0])
        self.studio(trip, clips=[{"i": 0}, {"i": 1, "in": 1, "out": 2.6}],
                    overlays=[{"i": 0, "text": "Day 1", "start": 0, "end": 2, "position": [.5, .3]},
                              {"text": "The end", "start": 2.5, "end": 3.5, "position": "bottom"}],
                    audio=[{"i": 0, "gain": -18, "fade_out": 1}])
        by_hand = """/video/1 b.mp4 out 3.5 → 2.6
c.mp4 [0.5–2.5] removed, was /video/2
/overlays/0 text "Day one" → "Day 1", position top → [0.5, 0.3]
/overlays/1 "The end" added
/audio/0 song.wav gain -12 → -18
"""
        opened, text = self.agent("prepare_edit", video=trip, pictures=False)
        self.assertIn("The user changed this movie in Studio, 6 changes.\n" + by_hand, text)

        # “Label the second shot.” The agent adds it to the timeline it remembers from its first call.
        remembered = {**self.trip, "overlays": [*self.trip["overlays"], self.label]}
        plan, text = self.edit("Labelled.mp4", timeline=remembered, dry_run=True)
        self.assertIn("The user changed Trip.mp4 in Studio. This edit undoes 6 changes.\n" + by_hand
                      + f"To keep them, pass {trip} as video and make only the new change.", text)
        self.assertEqual(plan["hand_edits"], opened["hand_edits"])
        self.assertEqual(opened["hand_edits"]["version"], opened["version"])

        kept = self.edit("Labelled.mp4", video=trip, add_text=self.label)[0]
        self.assertNotIn("hand_edits", kept)
        before, after = (review.record(movie) for movie in (trip, kept["output"]))
        self.assertEqual(timeline_diff.as_text(timeline_diff.changes(before, after)), ['/overlays/2 "Lisbon" added'])

    def test_a_loss_is_reported_once_and_never_for_another_movie(self):
        trip = self.edit("Trip.mp4", timeline=self.trip)[0]["output"]
        self.studio(trip, clips=[{"i": 0}, {"i": 1, "in": 1, "out": 2.6}, {"i": 2}])
        plan = lambda **edit: self.edit("Next.mp4", dry_run=True, **edit)[0].get("hand_edits")
        video = self.trip["video"]
        self.assertIsNone(plan(timeline={**self.trip, "video": [video[0], {**video[1], "out": 2.6}, video[2]]}))
        self.assertIsNone(plan(timeline={"size": "320x180", "video": [{**video[1], "in": 0, "out": .9}]}))

        lost = self.edit("Again.mp4", timeline=self.trip)[0]
        self.assertEqual((lost["status"], lost["hand_edits"]["video"], lost["hand_edits"]["total_edits"]), ("needs_review", trip, 1))
        self.assertIsNone(plan(timeline=self.trip))  # the last cut left it out too, and said so
        self.edit("Kept.mp4", video=trip, add_text=self.label)
        self.assertEqual(plan(timeline=self.trip)["total_edits"], 1)  # now the last cut has it
