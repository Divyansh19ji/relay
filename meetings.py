"""Import deliberately tagged meeting chat questions from configured meetings."""
import hashlib
import hmac
import json
import os
import time
from html.parser import HTMLParser

import httpx
from urllib.parse import quote

import server
from storage import Postgres, event_schema, select_schema, write_lock, notify


def signature(secret, text):
    return hmac.new(secret.encode(),text,hashlib.sha256).hexdigest()


def verify_zoom(secret,raw,timestamp,sig):
    try:
        return bool(secret and abs(time.time()-int(timestamp))<=300 and
            hmac.compare_digest(sig,"v0="+signature(secret,b"v0:"+timestamp.encode()+b":"+raw)))
    except (TypeError,ValueError):
        return False


def zoom_message(data,mapping):
    if data.get("event")!="meeting.chat_message_sent":
        return None
    payload=data["payload"]
    obj=payload["object"]
    chat=obj["chat_message"]
    if chat.get("recipient_type")!="everyone" or chat.get("recipient_context")!="meeting" or chat.get("sender_context")!="meeting":
        return None
    slug=mapping.get(payload["account_id"]+":"+obj["uuid"])
    if slug:
        return slug,payload["account_id"]+":"+obj["uuid"]+":"+chat["message_id"],chat["message_content"]


class PlainText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts=[]
    def handle_data(self,data):
        self.parts.append(data)


def teams_message(data):
    if data.get("messageType")!="message" or data.get("deletedDateTime") or not (data.get("from") or {}).get("user"):
        return None
    body=data.get("body",{})
    text=body.get("content","")
    if body.get("contentType")=="html":
        parser=PlainText()
        parser.feed(text)
        text=" ".join(parser.parts)
    return data["id"],text


def ingest(conn,provider,slug,message_id,text,ai=False):
    if not isinstance(text,str) or not text.lstrip().lower().startswith("!relay "):
        return False
    body=text.lstrip()[7:].strip()
    if not body or len(body)>500:
        return False
    marker=hashlib.sha256(str(message_id).encode()).hexdigest()
    with conn.transaction():
        select_schema(conn,event_schema(conn,slug))
        write_lock(conn)
        if conn.execute("SELECT expired FROM runtime").fetchone()[0] or conn.execute("SELECT paused FROM settings").fetchone()[0]:
            return False
        if not conn.execute("INSERT INTO requests VALUES(%s,%s) ON CONFLICT DO NOTHING",(provider,marker)).rowcount:
            return False
        server.dispatch(Postgres(conn),dict(op="ask",visitor=provider,body=body,mode="Virtual",name="Anonymous",aiNotice=ai),False,ai,"")
        notify(conn)
        return True


def poll_teams(conn):
    mapping=json.loads(os.getenv("TEAMS_CHAT_MAP","{}"))
    if not mapping:
        return
    tenant=os.environ["TEAMS_TENANT_ID"]
    if not all(c.isalnum() or c=="-" for c in tenant):
        raise ValueError("Invalid Teams tenant")
    with httpx.Client(timeout=15) as client:
        token=client.post("https://login.microsoftonline.com/"+tenant+"/oauth2/v2.0/token",data={
            "client_id":os.environ["TEAMS_CLIENT_ID"],"client_secret":os.environ["TEAMS_CLIENT_SECRET"],
            "scope":"https://graph.microsoft.com/.default","grant_type":"client_credentials"})
        token.raise_for_status()
        headers={"Authorization":"Bearer "+token.json()["access_token"]}
        for chat,slug in mapping.items():
            response=client.get("https://graph.microsoft.com/v1.0/chats/"+quote(chat,safe="")+"/messages",
                                headers=headers,params={"$top":50})
            response.raise_for_status()
            for item in response.json()["value"]:
                message=teams_message(item)
                if message:
                    ingest(conn,"teams",slug,chat+":"+str(message[0]),message[1],ai=os.getenv("MEETING_AI")=="1")
