import unittest
from unittest.mock import MagicMock, patch

from backend.app import workflow


class WorkflowAudioTests(unittest.TestCase):
    def test_unknown_card_never_opens_gate(self):
        conn = MagicMock()
        conn.execute.return_value.fetchone.return_value = None
        with patch.object(workflow, 'enqueue') as send:
            workflow.card_scan(conn, 'gate-01', 'ABCD')
        send.assert_called_once_with(conn, 'gate-01', 'notice',
                                    {'text': 'Invalid card', 'audio': '/card_error.mp3'})

    def test_uncertain_plate_warns_without_opening(self):
        conn = MagicMock()
        conn.execute.return_value.fetchone.return_value = {
            'id': 1, 'status': 'awaiting_exit_capture', 'gate_device_id': 'gate-01'}
        capture = {'session_id': 1, 'direction': 'exit'}
        with patch.object(workflow, 'enqueue') as send, patch.object(workflow, 'gate_allowed') as gate:
            workflow.capture_result(conn, capture, None, False)
        gate.assert_not_called()
        self.assertEqual(send.call_args.args[3]['audio'], '/warning.mp3')

    def test_missing_qr_reports_failure(self):
        conn = MagicMock()
        conn.execute.return_value.fetchone.return_value = None
        with patch.object(workflow.config, 'VIETQR_BANK_BIN', ''), patch.object(workflow, 'enqueue') as send:
            workflow.show_payment(conn, {'id': 1, 'gate_device_id': 'gate-01'})
        self.assertEqual(send.call_args.args[3]['audio'], '/payment_failed.mp3')

    def test_expired_payment_releases_session_and_notifies_gate(self):
        conn = MagicMock()
        conn.execute.return_value.fetchall.return_value = [
            {'id': 10, 'session_id': 1, 'gate_device_id': 'gate-01'}]
        with patch.object(workflow, 'enqueue') as send:
            workflow.expire_payments(conn)
        send.assert_called_once_with(conn, 'gate-01', 'payment-expired', {'session_id': 1})
        self.assertEqual(conn.execute.call_count, 3)

    def test_capture_uses_distinct_camera_and_gate_destinations(self):
        conn = MagicMock()
        with patch.object(workflow, 'enqueue') as send:
            workflow.request_capture(conn, {'id': 1, 'gate_device_id': 'gate-01'}, 'entry')
        self.assertEqual(send.call_args_list[0].args[2], 'capture')
        self.assertEqual(send.call_args_list[1].args[3]['audio'], '/card_success.mp3')


if __name__ == '__main__':
    unittest.main()
