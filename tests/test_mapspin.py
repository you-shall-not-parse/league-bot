import asyncio
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import discord
from PIL import Image

from cogs import eventorganiser as eo, eventscalendar, mapspin
from league_config import LEAGUE_TIME
from league_storage import save_state, load_state, draw_key


class MapSpinTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for key in ("DRAW_PATH", "LEGACY_ROUNDS", "STATE_PATH"):
            self.enterContext(patch.object(eo, key, str(Path(tmp.name) / key)))
        self.enterContext(patch.object(eo, "draw_opens_at", return_value=datetime(2020,1,1,tzinfo=LEAGUE_TIME)))
        self.a = eo.FixtureState(101, "7DR", "RMC", 1)
        self.b = eo.FixtureState(102, "ZFG", "SoV", 1)
        self.other = eo.FixtureState(103, "SoV", "7DR", 2)
        save_state(eo.STATE_PATH, {"threads": {s.key: eo._state_to_dict(s) for s in (self.a, self.b, self.other)}})

    def interaction(self, tid):
        thread = Mock(spec=discord.Thread)
        thread.guild = SimpleNamespace(id=eo.GUILD_ID)
        thread.archived = thread.locked = False
        thread.id = tid
        thread.send = AsyncMock(return_value=SimpleNamespace(edit=AsyncMock()))
        return SimpleNamespace(channel_id=tid, channel=thread, guild=thread.guild, client=Mock(),
                user=SimpleNamespace(guild_permissions=SimpleNamespace(administrator=True)),
                response=AsyncMock(), edit_original_response=AsyncMock())

    def test_real_reel_and_result(self):
        sides = ("7DR","RMC","RMC")
        self.assertEqual(len(mapspin.MAP_POOL), 14)
        name, mid, reel, result = mapspin.render_fixture("ROUND 1", sides, set(mapspin.MAP_POOL)-{"Foy","Carentan"})
        self.assertIn(name, ("Foy","Carentan"))
        self.assertIn(mid, mapspin.MIDPOINTS_BY_MAP[name])
        with Image.open(reel) as gif, Image.open(result) as still:
            self.assertEqual(gif.n_frames, 2 * (len(mapspin.FRAME_MS) + 1))
            durations = []
            for i in range(gif.n_frames):
                gif.seek(i)
                durations.append(gif.info["duration"])
            self.assertEqual(durations, [*mapspin.FRAME_MS, mapspin.MAP_HOLD_MS, *mapspin.FRAME_MS, 2000])
            self.assertEqual(gif.size, still.size)

    async def test_draw_per_fixture_history_reset_and_replacement(self):
        a = self.interaction(101)
        b = self.interaction(102)
        other = self.interaction(103)
        with patch.object(eo, "_refresh_thread"), patch.object(eo, "_auto_sync_event") as sync, patch.object(
                asyncio, "sleep"), patch.object(mapspin, "render_fixture", side_effect=[
                    (name,mid,BytesIO(),BytesIO()) for name,mid in [
                        ("Foy","WEST BEND"),("Carentan","TOWN CENTER"),("Kursk","YAMKI")]]) as render:
            await eo._run_draw(a, "7DR")
            a.channel.send.assert_awaited_once()
            a.channel.send.return_value.edit.assert_awaited_once()
            sync.assert_awaited_once_with(a.client,a.guild,101)
            self.assertIsNone(eo._load_state()["threads"]["102"]["current_map"])
            await eo._run_draw(a, "RMC")
            self.assertEqual(render.call_count, 1)
            await eo._run_draw(b, "SoV")
            self.assertEqual(render.call_args.args[2], set())
            state = eo._load_state()
            del state["threads"]["102"]
            eo._save_state(state)
            await eo._run_draw(other, "7DR")
            self.assertEqual(render.call_args.args[2], {"Foy","Carentan"})
            self.assertEqual(render.call_args.args[4], {"WEST BEND","TOWN CENTER"})
            state = eo._load_state()
            state["threads"]["104"] = eo._state_to_dict(eo.FixtureState(104,"RMC","7DR",1))
            eo._save_state(state)
            self.assertEqual(eo._load_state()["threads"]["104"]["current_map"],"Foy")
            await eo._run_draw(a,"Admin",reset=True)
            saved=eo._load_state()["threads"]
            for key in eo._DRAW_FIELDS:
                self.assertIsNone(saved["101"][key])
            self.assertEqual(saved["103"]["current_map"],"Kursk")
            self.assertEqual(len({saved["103"]["sides_allies"],saved["103"]["sides_axis"]}),2)

    async def test_opening_gate_and_lock(self):
        a=self.interaction(101)
        now=datetime.now(LEAGUE_TIME)
        eo.draw_opens_at.return_value=now+timedelta(hours=1)
        self.assertTrue(eo.FixtureThreadView(101,round_no=1).fixture_draw.disabled)
        await eo._run_draw(a,"7DR")
        a.channel.send.assert_not_awaited()
        self.assertIn("opens",a.response.send_message.call_args.args[0])
        eo.draw_opens_at.return_value=now
        view=eo.FixtureThreadView(101,round_no=1)
        self.assertFalse(view.fixture_draw.disabled)
        self.assertTrue(view.is_persistent())
        self.assertTrue(eo.FixtureThreadView(101,round_no=1,drawn=True).fixture_draw.disabled)
        async with eo._DRAW_LOCKS.setdefault(eo.fixture_identity_name("7DR"),asyncio.Lock()):
            await eo._run_draw(a,"7DR")
        a.channel.send.assert_not_awaited()
        self.assertIn("already",a.response.send_message.call_args.args[0])

    async def test_legacy_and_preview(self):
        save_state(eo.LEGACY_ROUNDS, {"1": {"map":"Foy","published":{"101":"WEST BEND"}}})
        state=eo._load_state()["threads"]
        self.assertEqual(state["101"]["current_midpoint"], "WEST BEND")
        self.assertIsNone(state["102"]["current_map"])
        a=self.interaction(101)
        with patch.object(asyncio, "sleep"), patch.object(mapspin, "render_fixture",
                return_value=("Carentan","TOWN CENTER",BytesIO(),BytesIO())) as render:
            await eo.EventOrganiser.mapspintest.callback(SimpleNamespace(_last_preview="Foy"), a, True)
            self.assertEqual(render.call_args.args[2],{"Foy"})
        self.assertFalse(load_state(eo.DRAW_PATH))

    async def test_legacy_draw_retained_on_cleanup(self):
        save_state(eo.LEGACY_ROUNDS, {"1": {"map":"Foy","published":{"101":"WEST BEND"}}})
        self.a.sides_allies, self.a.sides_axis, self.a.server_host = "7DR", "RMC", "7DR"
        save_state(eo.STATE_PATH, {"threads": {self.a.key: eo._state_to_dict(self.a)}})
        with patch.object(eo, "_fixture_expired", return_value=False):
            await eo._prune_expired_fixture_state(Mock())
        draw = load_state(eo.DRAW_PATH)[draw_key(1,"RMC","7DR")]
        self.assertEqual(draw["current_midpoint"], "WEST BEND")
        self.assertEqual(draw["server_host"], "7DR")

    async def test_calendar_and_event_sync(self):
        s=self.a
        s.agreed_team_size=40
        s.agreed_streamer=False
        start=datetime.now(timezone.utc)+timedelta(days=3)
        s.agreed_datetime_utc=start.isoformat()
        s.scheduled_event_id=555
        draw=dict(current_map="Foy",current_midpoint="WEST BEND",sides_allies="7DR",sides_axis="RMC",server_host="RMC")
        save_state(eo.DRAW_PATH,{draw_key(1,"RMC","7DR"):draw})
        save_state(eo.STATE_PATH,{"threads":{s.key:eo._state_to_dict(s)}})
        event=SimpleNamespace(id=555,status=discord.EventStatus.scheduled,entity_type=discord.EntityType.external,
                description="Keep this note",name="Fixture",start_time=start,end_time=start+timedelta(hours=2),
                location="TBD Server", edit=AsyncMock(),url="https://discord.com/events/1/555")
        guild=SimpleNamespace(id=eo.GUILD_ID,fetch_scheduled_event=AsyncMock(return_value=event))
        client=Mock()
        with patch.object(eo,"_maybe_notify_streamer"),patch.object(eo,"_refresh_thread"):
            self.assertTrue(await eo._auto_sync_event(client,guild,101))
            await asyncio.sleep(0)
        changes=event.edit.call_args.kwargs
        self.assertEqual(changes["location"],"RMC Server")
        for text in ("Keep this note","Map: Foy","Midpoint: WEST BEND","Allies: 7DR","Axis: RMC","Server host: RMC Server"):
            self.assertIn(text,changes["description"])
        self.assertEqual(eo._append_sides_server_section(changes["description"],s),"Keep this note")
        client.get_cog.return_value.request_events_refresh.assert_called_once()
        fixture=dict(eo._state_to_dict(s),status="planned",division="Axis Division")
        cal=eventscalendar.EventDisplayCog.__new__(eventscalendar.EventDisplayCog)
        with patch.object(eventscalendar,"list_fixture_views",return_value=[fixture]),patch.object(
                eventscalendar,"data_path",return_value=eo.DRAW_PATH),patch.object(cal,"_format_event_title",return_value="Fixture"):
            embed=await cal.create_events_embed(guild,[event])
        self.assertIn("WEST BEND",embed.fields[0].value)
        self.assertIn("Host:** RMC",embed.fields[0].value)

    async def test_calendar_before_agreement(self):
        fixture = dict(eo._state_to_dict(self.a), status="planning", division="Axis Division")
        cal = eventscalendar.EventDisplayCog.__new__(eventscalendar.EventDisplayCog)
        opens = datetime.now(LEAGUE_TIME) + timedelta(days=2)
        with patch.object(eventscalendar, "list_fixture_views", return_value=[fixture]), patch.object(
                eventscalendar, "data_path", return_value=eo.DRAW_PATH), patch.object(
                eventscalendar, "draw_opens_at", return_value=opens), patch.object(
                cal, "_format_event_title", return_value="Fixture"):
            embed = await cal.create_events_embed(Mock(), [])
            self.assertIn("TBC", embed.fields[0].value)
            self.assertIn(f"opens <t:{int(opens.timestamp())}:R>", embed.fields[0].value)
            save_state(eo.DRAW_PATH, {draw_key(1, "7DR", "RMC"): dict(
                current_map="Foy", current_midpoint="WEST BEND", sides_allies="7DR",
                sides_axis="RMC", server_host="7DR")})
            embed = await cal.create_events_embed(Mock(), [])
            self.assertIn("WEST BEND", embed.fields[0].value)
            self.assertIn("TBC", embed.fields[0].value)
