from datetime import timedelta

from pyggy.context import open_demo_context
from pyggy.storage.db import utcnow
from pyggy.storage.repos import chats


def test_chats_save_search_delete_undo_purge():
    ctx = open_demo_context()
    db = ctx.open_db()
    try:
        cid = chats.new_chat(db, "What if VTI fell?")
        chats.add_message(db, cid, "user", "What if VTI fell?")
        chats.add_message(db, cid, "assistant", "It would be lower.", {"lookups": []}, 1, "qwen")
        assert [c.id for c in chats.list_chats(db, "lower")] == [cid]
        msgs = chats.messages(db, cid)
        assert msgs[1].answer == {"lookups": []} and msgs[1].person == 1
        chats.delete(db, cid)
        assert chats.list_chats(db) == []
        chats.undo_delete(db, cid)
        assert len(chats.list_chats(db)) == 1
        chats.purge(db, "30 days", utcnow() + timedelta(days=31))
        assert chats.list_chats(db) == []
    finally:
        db.close()
        ctx.close()
