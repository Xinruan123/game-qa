import json
import socket
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from qa import service


class QueueTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.projects = []
        for tree, name in (("main", "Game"), ("feature", "Game"), ("other", "Other")):
            project = Path(temp.name) / tree
            folder = project / "Tools/QA"
            folder.mkdir(parents=True)
            (folder / "project.json").write_text(json.dumps({"name": name}))
            self.projects.append(str(project))
        with patch.object(service, "Engine"):
            self.worker = service.Worker(service.socket_path(self.projects[0]))
        self.worker.engine.editor = None
        self.worker.engine.run.return_value = {"verdict": "通过"}

    def send(self, op, **body):
        client, server = socket.socketpair()
        self.addCleanup(client.close)
        self.addCleanup(server.close)
        client.settimeout(1)
        self.worker.handle(server, dict(op=op, **body))
        return client

    def enqueue(self, job, tree=0):
        return self.send("run", job=job, name="demo", cold=False, project=self.projects[tree])

    def drain(self):
        self.worker.pending.put((None, {}))
        self.worker.execute()

    def test_worktrees_fifo_and_cancel(self):
        first = self.enqueue("a")
        second = self.enqueue("b", 1)
        third = self.enqueue("c", 1)
        status = json.loads(self.send("status").recv(4096))
        self.assertEqual([j["job"] for j in status["queue"]], ["a", "b", "c"])
        self.assertIn("error", json.loads(self.send("stop").recv(4096)))
        self.send("cancel", job="b")
        self.assertIn("error", json.loads(second.recv(4096)))
        self.drain()
        self.assertEqual([call.args[2] for call in self.worker.engine.run.call_args_list], ["a", "c"])
        for client in (first, third):
            self.assertEqual(json.loads(client.recv(4096))["verdict"], "通过")

    def test_disconnected_and_wrong_project(self):
        self.enqueue("gone").close()
        self.assertIn("error", json.loads(self.enqueue("wrong", 2).recv(4096)))
        self.drain()
        self.worker.engine.run.assert_not_called()

    def test_timeout_does_not_block_next(self):
        self.worker.engine.run.side_effect = [service.Cancelled(), {"verdict": "通过"}]
        first, second = self.enqueue("timeout"), self.enqueue("next")
        self.drain()
        self.assertIn("error", json.loads(first.recv(4096)))
        self.assertEqual(json.loads(second.recv(4096))["verdict"], "通过")
