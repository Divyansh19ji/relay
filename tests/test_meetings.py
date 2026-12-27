import json
import time
import unittest
import meetings

class MeetingTest(unittest.TestCase):
    def test_zoom_signature_and_public_only(self):
        data={"event":"meeting.chat_message_sent","payload":{"account_id":"a","object":{"uuid":"m","chat_message":{"recipient_type":"everyone","recipient_context":"meeting","sender_context":"meeting","message_id":"x","message_content":"!relay question"}}}}
        raw=json.dumps(data).encode()
        ts=str(int(time.time()))
        sig="v0="+meetings.signature("secret",b"v0:"+ts.encode()+b":"+raw)
        self.assertTrue(meetings.verify_zoom("secret",raw,ts,sig))
        self.assertFalse(meetings.verify_zoom("secret",raw+b"x",ts,sig))
        self.assertEqual(meetings.zoom_message(data,{"a:m":"event"}),("event","a:m:x","!relay question"))
        data["payload"]["object"]["chat_message"]["recipient_type"]="host"
        self.assertIsNone(meetings.zoom_message(data,{"a:m":"event"}))

    def test_teams_html(self):
        self.assertEqual(meetings.teams_message({"id":"1","messageType":"message","from":{"user":{"id":"u"}},"body":{"contentType":"html","content":"<p>!relay Where are slides?</p>"}}),("1","!relay Where are slides?"))
