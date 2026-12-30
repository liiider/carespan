"""进程收到停模信号到真正退出之间，不再发起下一道离线评测。"""
import threading
import unittest
from unittest.mock import Mock, patch

import qa_inference as local


class InferenceGuard(unittest.TestCase):
    def test_guard_stops_queuing_before_process_has_exited(self):
        server = Mock(pid=234)
        server.poll.return_value = None
        stop = threading.Event()
        current = local.LocalProcess(server, stop)
        self.assertEqual(current.pid, 234)
        current.ensure_running()
        seen = []
        server.terminate.side_effect = lambda: seen.append(stop.is_set())
        # 进程收到停止请求后，poll 暂时仍然是 None。
        with patch.object(stop, 'wait', return_value=False), patch.object(local, 'pressure', return_value=81), \
             patch.object(local, 'swap_mib', return_value=1700), patch('builtins.print'):
            local.watch_memory(server, 100, stop)
        self.assertEqual(seen, [True])
        with self.assertRaisesRegex(RuntimeError, '内存保护'):
            current.ensure_running()
        self.assertIsNone(server.poll())

    def test_unexpected_exit_and_memory_recovery_are_different(self):
        server = Mock()
        server.poll.return_value = None
        stop = threading.Event()
        current = local.LocalProcess(server, stop)
        with patch.object(stop, 'wait', side_effect=[False,False,False,True]), \
             patch.object(local,'pressure',side_effect=[3,4,35]), patch.object(local,'swap_mib',return_value=None):
            local.watch_memory(server,None,stop)
        self.assertFalse(stop.is_set())
        current.ensure_running()
        server.terminate.assert_not_called()
        server.poll.return_value = 1
        with self.assertRaisesRegex(RuntimeError,'进程已退出'):
            current.ensure_running()
