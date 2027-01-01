import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
import main


class RouteAPI(unittest.TestCase):
    def test_confirmation(self):
        with tempfile.TemporaryDirectory() as root:
            with patch.multiple(main,DB=Path(root)/"hub.db",REPORTS=Path(root)/"reports",
                                PASSWORD="x"*24),patch.object(main,"target",return_value=""),TestClient(main.app) as c:
                self.assertEqual(c.get("/api/notify").status_code,401)
                token=c.post("/api/login",json=dict(password=main.PASSWORD)).json()["token"]
                c.headers["Authorization"]="Bearer "+token
                payload=dict(target=2,revision="c"*64,confirm=True)
                url="/api/notify/test"
                self.assertEqual(c.post(url,json=payload).status_code,403)
                c.headers["Origin"]=main.accounts.origin()
                self.assertEqual(c.post(url,json={**payload,"confirm":False}).status_code,403)
                with patch.object(main,"agent_request") as call:
                    call.side_effect=[{"version":main.VERSION},{"job":17}]
                    self.assertEqual(c.post(url,json=payload).json()["job"],17)
                    call.assert_called_with("notify",action="test",targets=[2],revision="c"*64)

    def test_activity(self):
        with tempfile.TemporaryDirectory() as root:
            with patch.multiple(main,DB=Path(root)/"hub.db",REPORTS=Path(root)/"reports",
                                PASSWORD="x"*24),patch.object(main,"target",return_value=""),TestClient(main.app) as c:
                url="/api/notify/routes/monitor"
                self.assertEqual(c.get(url).status_code,401)
                token=c.post("/api/login",json=dict(password=main.PASSWORD)).json()["token"]
                c.headers["Authorization"]="Bearer "+token
                payload=dict(action="retry",id=4,revision="d"*64,enabled=True,confirm=True)
                self.assertEqual(c.post(url,json=payload).status_code,403)
                c.headers["Origin"]=main.accounts.origin()
                self.assertEqual(c.post(url,json={**payload,"confirm":False}).status_code,403)
                self.assertEqual(c.get("/api/notify/routes/cms").status_code,404)
                with patch.object(main,"agent_request") as call:
                    call.side_effect=[{"version":main.VERSION},{"code":"ok"}]
                    self.assertEqual(c.post(url,json=payload).json()["code"],"ok")
                    self.assertEqual(call.call_args.kwargs["change"]["id"],4)
