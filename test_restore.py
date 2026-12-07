import asyncio
import queue
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import jan_gui

FAKE = "</tool_call>\n<function=load_conversation_path>\n<parameter=path>\nmessage_14.html"


class RestoreTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.app = jan_gui.AnalystApp.__new__(jan_gui.AnalystApp)
        self.app.session = object()
        self.app._restored_chat = True
        self.app._stop_requested = False
        self.app._active_record = lambda: None
        self.app.q = queue.Queue()
        self.app._attempt = AsyncMock()

    async def test_requests_without_source_stay_local(self):
        for message in ("Find anomalies in message_14 to message_10", "continue", "is it working?"):
            await self.app._turn(message)
        self.app._attempt.assert_not_called()
        self.assertEqual(sum("Choose files" in item[2] for item in self.app.q.queue if item[0] == "chat"), 3)

    async def test_fake_tool_markup_never_published(self):
        self.app._attempt.return_value = SimpleNamespace(text=FAKE)
        with patch.object(jan_gui.jan_chat.agents, "Completed", SimpleNamespace):
            await self.app._turn("Can you help?")
        self.app._attempt.assert_awaited_once()
        self.assertEqual(self.app._attempt.await_args.kwargs["on_event"], self.app._verified_event)
        self.assertTrue(any("did not run" in item[2] for item in self.app.q.queue if item[0] == "chat"))
        self.assertFalse(any(FAKE in item for item in self.app.q.queue))
        self.assertEqual(self.app._restored_reply("assistant", FAKE)[0], "system")
        self.assertEqual(self.app._restored_reply("user", FAKE), ("user", FAKE))


if __name__ == "__main__":
    unittest.main()
