import asyncio
import tempfile
import unittest
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import discord
from PIL import Image

from cogs import eventorganiser as eo, mapspin
from league_storage import save_state


class MapSpinTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(patch.object(mapspin, "DRAW_PATH", Path(tmp.name) / "round_maps"))
        self.enterContext(patch.object(eo, "STATE_PATH", Path(tmp.name) / "organiser"))

    def test_exclusions_apply_to_all_frames(self):
        blocked = {"Stalingrad", "Driel", "Remagen", "Smolensk", "Tobruk", "El Alamein"}
        self.assertEqual(set(eo.MAP_POOL), set(mapspin.MIDPOINTS_BY_MAP) - blocked)
        with patch.object(mapspin, "_frames") as frames:
            for heading in ("TEST", "ROUND 1"):
                mapspin._map_reel(heading, "Foy")
                self.assertEqual(set(frames.call_args.args[0]), set(eo.MAP_POOL) - {"Foy"})

    async def test_reset_and_last_winner(self):
        cog = SimpleNamespace(_map_locks={1: asyncio.Lock()})
        interaction = SimpleNamespace(id=100, user=SimpleNamespace(id=10, guild_permissions=SimpleNamespace(administrator=True)),
                                      response=AsyncMock(), followup=AsyncMock(), edit_original_response=AsyncMock())
        mapspin.save_draw(2, {"map": "Kursk", "published": {}})
        mapspin.save_draw(1, {"map": "Foy", "published": {}, "id": "99"})
        mapspin.save_draw(2, {"map": "Kursk", "published": {"4": "YAMKI"}})
        reset = eo.EventOrganiser.mapspinreset.callback
        await reset(cog, interaction, 1, False)
        self.assertEqual(mapspin.round_draw(1)["map"], "Foy")
        await reset(cog, interaction, 1, True)
        self.assertFalse(mapspin.round_draw(1))
        self.assertEqual(mapspin.round_draw(2)["published"], {"4": "YAMKI"})
        with patch.object(mapspin, "render_spin", return_value=("Mortain", BytesIO(), BytesIO())) as render, patch.object(asyncio, "sleep"):
            await eo.EventOrganiser.mapspin_command.callback(cog, interaction, 1, True)
            render.assert_called_once_with(1, "Foy")
        self.assertEqual(mapspin.last_map(), "Mortain")

    def test_real_images_and_deceleration(self):
        self.assertEqual(20, len(mapspin.MIDPOINTS_BY_MAP))
        self.assertNotIn("Lake Balaton", mapspin.MIDPOINTS_BY_MAP)
        for name, mids in mapspin.MIDPOINTS_BY_MAP.items():
            self.assertEqual(len(set(mids)), 3)
            with Image.open(mapspin.image_path(name)) as picture:
                picture.load()
        name, reel, result = mapspin.render_spin(1)
        self.assertIn(name, mapspin.MIDPOINTS_BY_MAP)
        with Image.open(reel) as gif, Image.open(result) as still:
            durations = []
            for i in range(gif.n_frames):
                gif.seek(i)
                durations.append(gif.info["duration"])
            self.assertEqual(durations[:-1], list(mapspin.FRAME_MS))
            self.assertEqual(sorted(durations), durations)
            self.assertEqual(gif.size, still.size)

    async def test_preview_both_spins_in_one_message_without_saving(self):
        interaction = SimpleNamespace(id=99, user=SimpleNamespace(guild_permissions=SimpleNamespace(administrator=True)),
                                      response=AsyncMock(), edit_original_response=AsyncMock())
        with patch.object(asyncio, "sleep"), patch.object(mapspin, "save_draw") as save:
            cog = SimpleNamespace(_last_preview="Foy")
            await eo.EventOrganiser.mapspintest.callback(cog, interaction, True)
        save.assert_not_called()
        start, finish = interaction.edit_original_response.call_args_list
        with Image.open(start.kwargs["attachments"][0].fp) as gif:
            self.assertEqual(gif.n_frames, 2 * (len(mapspin.FRAME_MS) + 1))
            gif.seek(len(mapspin.FRAME_MS))
            self.assertEqual(gif.info["duration"], mapspin.MAP_HOLD_MS)
        _, name, mid = finish.kwargs["content"].split(" • ")
        self.assertNotEqual(name, "Foy")
        self.assertEqual(cog._last_preview, name)
        self.assertIn(mid.strip("*"), mapspin.MIDPOINTS_BY_MAP[name])

    async def test_spin_private_prompt_decline_and_resume(self):
        cog = SimpleNamespace(_map_locks={1: asyncio.Lock()})
        interaction = SimpleNamespace(id=99, user=SimpleNamespace(id=10, guild_permissions=SimpleNamespace(administrator=True)),
                                      response=AsyncMock(), followup=AsyncMock(), edit_original_response=AsyncMock())
        spin = eo.EventOrganiser.mapspin_command.callback
        with patch.object(mapspin, "render_spin", return_value=("Foy", BytesIO(), BytesIO())) as render, patch.object(asyncio, "sleep"):
            await spin(cog, interaction, 1)
            prompt = interaction.followup.send.call_args.kwargs
            self.assertTrue(prompt["ephemeral"])
            await prompt["view"].children[1].callback(interaction)
            self.assertEqual(mapspin.round_draw(1), {"map": "Foy", "published": {}, "id": "99"})
            await spin(cog, interaction, 1)
            self.assertTrue(interaction.response.send_message.call_args.kwargs["ephemeral"])
            render.assert_called_once()
            self.assertFalse(mapspin.round_draw(2))

    async def test_open_threads_only_and_retry(self):
        threads = {str(i): {"round_no": 2 if i == 6 else 1} for i in range(1, 8)}
        threads["7"]["clan_b"] = eo.TEST_CLAN_NAME
        save_state(eo.STATE_PATH, {"threads": threads})
        mapspin.save_draw(1, {"map": "Foy", "published": {}, "id": "99"})
        channels = {i: SimpleNamespace(guild=SimpleNamespace(id=eo.GUILD_ID), archived=i == 3,
                                       locked=i == 4, mention=str(i), send=AsyncMock()) for i in range(1, 8)}
        channels[1].send.side_effect = discord.Forbidden(Mock(status=403), "No access")
        with patch.object(eo, "_get_thread_channel", side_effect=lambda client, i: channels[i]), patch.object(eo, "_refresh_thread"):
            await eo._publish_midpoints(None, 1)
            self.assertEqual(set(mapspin.round_draw(1)["published"]), {"2", "5"})
            channels[1].send.side_effect = None
            await eo._publish_midpoints(None, 1)
        state = eo._load_state()["threads"]
        for i in (1, 2, 5):
            mid = state[str(i)]["current_midpoint"]
            self.assertIn(mid, mapspin.MIDPOINTS_BY_MAP["Foy"])
            self.assertIn(mid, channels[i].send.call_args.kwargs["embed"].fields[0].value)
        channels[2].send.assert_awaited_once()
        for i in (3, 4, 6, 7):
            channels[i].send.assert_not_awaited()
