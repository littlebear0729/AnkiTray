from types import SimpleNamespace

from anki_tray.core.anki_adapter import SyncResponse
from anki_tray.core.sync_service import SyncService, classify_error


class FakeAdapter:
    def __init__(self, response=None, exc=None, full_exc=None):
        self.response = response
        self.exc = exc
        self.full_exc = full_exc
        self.full_calls = []
        self.full_usns = []
        self.last_auth = None

    def sync_collection(self, auth):
        self.last_auth = auth
        if self.exc:
            raise self.exc
        return self.response

    def full_sync(self, auth, upload, server_usn=None):
        self.full_calls.append(upload)
        self.full_usns.append(server_usn)
        if self.full_exc:
            raise self.full_exc


class FakeAuthError(Exception):
    def __init__(self, msg="auth failed"):
        super().__init__(msg)
        self.kind = SimpleNamespace(name="AUTH")


def make_auth():
    return SimpleNamespace(hkey="hkey", endpoint="https://sync.ankiweb.net/")


def test_normal_sync_ok():
    adapter = FakeAdapter(response=SyncResponse("normal_sync"))
    outcome = SyncService(adapter).sync(make_auth())
    assert outcome.status == "ok"
    assert adapter.full_calls == []


def test_no_changes_ok():
    outcome = SyncService(FakeAdapter(response=SyncResponse("no_changes"))).sync(make_auth())
    assert outcome.status == "ok"


def test_full_download_and_upload_auto():
    a = FakeAdapter(response=SyncResponse("full_download"))
    assert SyncService(a).sync(make_auth()).status == "ok"
    assert a.full_calls == [False]

    b = FakeAdapter(response=SyncResponse("full_upload"))
    assert SyncService(b).sync(make_auth()).status == "ok"
    assert b.full_calls == [True]


def test_full_sync_requires_choice():
    a = FakeAdapter(response=SyncResponse("full_sync"))
    outcome = SyncService(a).sync(make_auth())
    assert outcome.status == "fullsync_required"
    assert a.full_calls == []


def test_full_sync_choice_runs():
    a = FakeAdapter(response=SyncResponse("full_sync"))
    svc = SyncService(a)
    assert svc.full_sync(make_auth(), upload=True).status == "ok"
    assert a.full_calls == [True]


def test_auth_error_classification():
    outcome = SyncService(FakeAdapter(exc=FakeAuthError())).sync(make_auth())
    assert outcome.status == "auth"
    assert "重新登录" in outcome.message


def test_offline_classification():
    exc = Exception("error sending request for url (https://sync.ankiweb.net/)")
    assert classify_error(exc) == "offline"
    outcome = SyncService(FakeAdapter(exc=exc)).sync(make_auth())
    assert outcome.status == "offline"


def test_generic_error():
    outcome = SyncService(FakeAdapter(exc=RuntimeError("boom"))).sync(make_auth())
    assert outcome.status == "error"
    assert "boom" in outcome.message


def test_new_endpoint_propagated():
    auth = make_auth()
    adapter = FakeAdapter(response=SyncResponse("normal_sync", new_endpoint="https://sync.example.com/"))
    outcome = SyncService(adapter).sync(auth)
    assert outcome.status == "ok"
    assert auth.endpoint == "https://sync.example.com/"


def test_full_sync_passes_server_media_usn():
    a = FakeAdapter(response=SyncResponse("full_download", server_media_usn=4321))
    assert SyncService(a).sync(make_auth()).status == "ok"
    assert a.full_calls == [False]
    assert a.full_usns == [4321]

    b = FakeAdapter(response=SyncResponse("full_upload", server_media_usn=99))
    assert SyncService(b).sync(make_auth()).status == "ok"
    assert b.full_usns == [99]


def test_full_sync_without_media_usn_passes_none():
    a = FakeAdapter(response=SyncResponse("full_download", server_media_usn=0))
    assert SyncService(a).sync(make_auth()).status == "ok"
    assert a.full_usns == [None]


def test_full_sync_failure_maps_error():
    a = FakeAdapter(response=SyncResponse("full_download"), full_exc=RuntimeError("disk full"))
    outcome = SyncService(a).sync(make_auth())
    assert outcome.status == "error"
    assert "全量同步失败" in outcome.message


def test_format_media_progress_cleans_bidi_and_extracts_download_count():
    from anki_tray.core.anki_adapter import format_media_progress

    checked = "Checked: \u206819500\u2069"
    added = "Added: \u20680\u2069↑ \u2068725\u2069↓"
    removed = "Removed: \u20680\u2069↑ \u20680\u2069↓"
    assert format_media_progress(checked, added, removed) == "已下载 725"

    assert format_media_progress("Checked: \u206844418\u2069", "Added: \u20680\u2069↑ \u20680\u2069↓", "") == "检查 44418"
    assert format_media_progress("", "Added: \u20681\u2069↑ \u20680\u2069↓", "") == "已上传 1"
    assert format_media_progress("", "", "") == ""
